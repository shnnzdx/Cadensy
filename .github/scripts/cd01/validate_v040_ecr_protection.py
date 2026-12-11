"""Validate and plan idempotent ECR keep-* protection before V040 release mutations.

The live ECR lifecycle policy caps ``keep-*`` tagged images at 20.  Checking the
count *before* adding candidate tags is insufficient when multiple candidates
are protected in one release.  This helper validates the complete post-change
unique-digest set (current production, rollback, candidate, migration runner,
cross-schema recovery, and referenced OCI child manifests), fails closed if any
required digest is missing or if post-change ``keep-*`` count reaches/exceeds
the lifecycle cap, and outputs only the idempotent ``(digest, tag)`` pairs that
still need tagging.
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any


DIGEST_RE = re.compile(r"^sha256:[0-9a-f]{64}$")
KEEP_TAG_RE = re.compile(r"^keep-[A-Za-z0-9._-]{1,120}$")
DEFAULT_KEEP_LIFECYCLE_LIMIT = 20


class EcrProtectionError(ValueError):
    """Required ECR images cannot be safely protected under the lifecycle cap."""


def _fail(message: str) -> None:
    raise EcrProtectionError(message)


def _extract_child_digests(manifest_payload: dict[str, Any] | None) -> set[str]:
    """Return referenced OCI index / Docker manifest-list child digests, if any."""
    if not isinstance(manifest_payload, dict):
        return set()
    manifests = manifest_payload.get("manifests")
    if not isinstance(manifests, list):
        return set()
    children: set[str] = set()
    for entry in manifests:
        if isinstance(entry, dict):
            digest = entry.get("digest")
            if isinstance(digest, str) and DIGEST_RE.fullmatch(digest):
                children.add(digest)
    return children


def _extract_keep_limit_from_policy(policy_payload: dict[str, Any] | None, default_limit: int) -> int:
    """Read the live keep-* countNumber cap from aws ecr get-lifecycle-policy output."""
    if not isinstance(policy_payload, dict):
        return default_limit
    raw_text = policy_payload.get("lifecyclePolicyText")
    if not isinstance(raw_text, str) or not raw_text.strip():
        _fail("ECR lifecycle policy payload is missing lifecyclePolicyText.")
    parsed = json.loads(raw_text)
    rules = parsed.get("rules")
    if not isinstance(rules, list):
        _fail("ECR lifecycle policy has no rules array.")
    for rule in rules:
        if not isinstance(rule, dict):
            continue
        selection = rule.get("selection") or {}
        prefixes = selection.get("tagPrefixList") or []
        if "keep-" in prefixes:
            count = selection.get("countNumber")
            if not isinstance(count, int) or count < 1:
                _fail("ECR keep-* lifecycle rule has an invalid countNumber.")
            return count
    _fail("ECR lifecycle policy does not contain the expected 'keep-' protection rule.")
    return default_limit


def _verify_not_in_lifecycle_preview(
    preview_payload: dict[str, Any] | None,
    protected_digests: set[str],
    *,
    expected_repository: str | None = None,
    expected_policy_text: str | None = None,
) -> None:
    """Fail closed if lifecycle preview is incomplete, mismatched, or expires required digests."""
    if not isinstance(preview_payload, dict):
        return
    status = preview_payload.get("status")
    if status != "COMPLETE":
        _fail(
            f"ECR lifecycle policy preview must have status 'COMPLETE' (found {status!r}); "
            "refusing to proceed without a completed preview."
        )
    if expected_repository and preview_payload.get("repositoryName") != expected_repository:
        _fail("ECR lifecycle policy preview repositoryName does not match the target repository.")
    if expected_policy_text is not None:
        preview_policy = preview_payload.get("lifecyclePolicyText")
        if not isinstance(preview_policy, str) or json.loads(preview_policy) != json.loads(
            expected_policy_text
        ):
            _fail("ECR lifecycle policy preview does not match the live repository lifecycle policy.")
    results = preview_payload.get("previewResults")
    if not isinstance(results, list):
        _fail("ECR lifecycle policy preview payload is missing previewResults.")
    expiring_required = sorted(
        entry.get("imageDigest")
        for entry in results
        if isinstance(entry, dict)
        and entry.get("action", {}).get("type") == "expire"
        and entry.get("imageDigest") in protected_digests
    )
    if expiring_required:
        _fail(
            "Required digest(s) are marked as ECR lifecycle expiration candidates: "
            + ", ".join(expiring_required)
        )


def plan_ecr_protection(
    *,
    describe_images_payload: dict[str, Any],
    candidate_tags: dict[str, str],
    required_existing_digests: set[str] | None = None,
    candidate_manifests: dict[str, dict[str, Any]] | None = None,
    lifecycle_policy_payload: dict[str, Any] | None = None,
    lifecycle_preview_payload: dict[str, Any] | None = None,
    expected_repository: str | None = None,
    lifecycle_keep_limit: int = DEFAULT_KEEP_LIFECYCLE_LIMIT,
) -> dict[str, Any]:
    """Validate post-change keep-* protection and compute idempotent tag writes.

    Args:
        describe_images_payload: Output of ``aws ecr describe-images``.
        candidate_tags: Mapping of ``digest -> keep-* tag`` to ensure exist.
        required_existing_digests: Additional digests (current production,
            rollback, recovery) that MUST exist in ECR and MUST carry a
            ``keep-*`` tag or be in ``candidate_tags``.
        candidate_manifests: Optional mapping ``digest -> parsed manifest JSON``
            for OCI image indexes; any referenced child digest must also exist
            in ECR.
        lifecycle_keep_limit: Configured lifecycle rule cap for ``keep-*``.
    """
    details = describe_images_payload.get("imageDetails")
    if not isinstance(details, list):
        _fail("ECR describe-images payload is missing imageDetails.")

    by_digest: dict[str, set[str]] = {}
    for item in details:
        if not isinstance(item, dict):
            continue
        digest = item.get("imageDigest")
        if not isinstance(digest, str) or not DIGEST_RE.fullmatch(digest):
            continue
        raw_tags = item.get("imageTags") or []
        by_digest[digest] = {t for t in raw_tags if isinstance(t, str)}

    for digest, tag in candidate_tags.items():
        if not DIGEST_RE.fullmatch(digest):
            _fail(f"Invalid candidate digest format: {digest!r}.")
        if not KEEP_TAG_RE.fullmatch(tag):
            _fail(f"Protection tag must start with 'keep-': {tag!r}.")
        if digest not in by_digest:
            _fail(f"Candidate digest is missing from ECR: {digest}.")

    required_existing = set(required_existing_digests or set())
    for digest in sorted(required_existing):
        if not DIGEST_RE.fullmatch(digest):
            _fail(f"Invalid required digest format: {digest!r}.")
        if digest not in by_digest:
            _fail(f"Required production/rollback/recovery digest is missing from ECR: {digest}.")

    # Verify any referenced OCI child manifests exist in ECR as well.
    child_digests: set[str] = set()
    for parent_digest, manifest in (candidate_manifests or {}).items():
        for child in _extract_child_digests(manifest):
            child_digests.add(child)
            if child not in by_digest:
                _fail(
                    f"Referenced OCI child manifest {child} for {parent_digest} is missing from ECR."
                )

    # Simulate post-change tag state idempotently.
    post_tags_by_digest: dict[str, set[str]] = {
        digest: set(tags) for digest, tags in by_digest.items()
    }
    tags_to_apply: list[dict[str, str]] = []
    for digest, tag in sorted(candidate_tags.items()):
        # Ensure the same keep-* tag isn't already pointing to a *different* digest.
        conflicting = [
            other for other, tags in by_digest.items() if tag in tags and other != digest
        ]
        if conflicting:
            _fail(
                f"Protection tag {tag!r} already points to a different digest ({conflicting[0]})."
            )
        if tag not in post_tags_by_digest[digest]:
            post_tags_by_digest[digest].add(tag)
            tags_to_apply.append({"digest": digest, "tag": tag})

    # Verify every required digest is protected by at least one keep-* tag post-change.
    unprotected = sorted(
        digest
        for digest in (required_existing | set(candidate_tags))
        if not any(t.startswith("keep-") for t in post_tags_by_digest.get(digest, set()))
    )
    if unprotected:
        _fail(
            "Required digest(s) lack a keep-* protection tag and could expire under lifecycle rules: "
            + ", ".join(unprotected)
        )

    effective_limit = _extract_keep_limit_from_policy(lifecycle_policy_payload, lifecycle_keep_limit)

    # ECR countNumber on tagPrefixList=["keep-"] counts matching images (unique digests
    # carrying at least one keep-* tag), while keeping strictly below the cap when required.
    post_keep_digests = sorted(
        digest
        for digest, tags in post_tags_by_digest.items()
        if any(t.startswith("keep-") for t in tags)
    )
    if len(post_keep_digests) >= effective_limit:
        _fail(
            f"Post-change keep-* protected digest count ({len(post_keep_digests)}) is not strictly "
            f"below lifecycle cap ({effective_limit}); retire obsolete protection tags first."
        )

    _verify_not_in_lifecycle_preview(
        lifecycle_preview_payload,
        required_existing | set(candidate_tags) | child_digests,
        expected_repository=expected_repository,
        expected_policy_text=(
            lifecycle_policy_payload.get("lifecyclePolicyText")
            if isinstance(lifecycle_policy_payload, dict)
            else None
        ),
    )

    return {
        "post_keep_digest_count": len(post_keep_digests),
        "lifecycle_keep_limit": effective_limit,
        "tags_to_apply": tags_to_apply,
        "protected_digests": post_keep_digests,
        "verified_child_digests": sorted(child_digests),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--images-json", type=Path, required=True)
    parser.add_argument(
        "--protect",
        action="append",
        default=[],
        help="digest=keep-tag pair to ensure protected (repeatable)",
    )
    parser.add_argument(
        "--require-digest",
        action="append",
        default=[],
        help="existing production/rollback/recovery digest that must remain protected",
    )
    parser.add_argument(
        "--candidate-manifest-json",
        action="append",
        default=[],
        help="digest=/path/to/manifest.json for OCI index child verification (repeatable)",
    )
    parser.add_argument("--lifecycle-policy-json", type=Path, required=True)
    parser.add_argument("--lifecycle-preview-json", type=Path, required=True)
    parser.add_argument("--expected-repository")
    parser.add_argument("--lifecycle-limit", type=int, default=DEFAULT_KEEP_LIFECYCLE_LIMIT)
    args = parser.parse_args()

    candidate_tags: dict[str, str] = {}
    for pair in args.protect:
        if "=" not in pair:
            raise SystemExit("ECR protection failed: --protect expects digest=keep-tag")
        digest, tag = pair.split("=", 1)
        candidate_tags[digest.strip()] = tag.strip()

    candidate_manifests: dict[str, dict[str, Any]] = {}
    for pair in args.candidate_manifest_json:
        if "=" not in pair:
            raise SystemExit("ECR protection failed: --candidate-manifest-json expects digest=path")
        digest, manifest_path = pair.split("=", 1)
        candidate_manifests[digest.strip()] = json.loads(
            Path(manifest_path.strip()).read_text(encoding="utf-8")
        )

    try:
        payload = json.loads(args.images_json.read_text(encoding="utf-8"))
        policy_payload = json.loads(args.lifecycle_policy_json.read_text(encoding="utf-8"))
        preview_payload = json.loads(args.lifecycle_preview_json.read_text(encoding="utf-8"))
        plan = plan_ecr_protection(
            describe_images_payload=payload,
            candidate_tags=candidate_tags,
            required_existing_digests={d.strip() for d in args.require_digest if d.strip()},
            candidate_manifests=candidate_manifests,
            lifecycle_policy_payload=policy_payload,
            lifecycle_preview_payload=preview_payload,
            expected_repository=args.expected_repository,
            lifecycle_keep_limit=args.lifecycle_limit,
        )
    except (OSError, json.JSONDecodeError, EcrProtectionError) as exc:
        raise SystemExit(f"V040 ECR protection failed: {exc}") from exc

    print(json.dumps(plan, sort_keys=True))


if __name__ == "__main__":
    main()
