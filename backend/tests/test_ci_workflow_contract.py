"""Static public contracts for the repository-owned CI regression gate."""

from __future__ import annotations

import hashlib
from pathlib import Path

import yaml


REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
WORKFLOW_PATH = REPOSITORY_ROOT / ".github" / "workflows" / "build-validation.yml"
APPROVED_CHAT_CHANGE_PREVIEW_V1_HASH = (
    "e2f631dbc2b26ef06f2d51a226ee1c780f50743b32cd3806ac4bfae85dc1c32f"
)


def _workflow() -> dict:
    return yaml.load(WORKFLOW_PATH.read_text(encoding="utf-8"), Loader=yaml.BaseLoader)


def _legacy_steps() -> list[dict]:
    return _workflow()["jobs"]["backend-legacy-full-regression"]["steps"]


def test_legacy_artifact_upload_requires_successful_privacy_provenance_validation():
    steps = _legacy_steps()
    validation = next(
        step
        for step in steps
        if step["name"] == "Validate evaluation report is traceable and privacy-safe"
    )
    upload = next(step for step in steps if step["name"] == "Upload Legacy evaluation artifacts")

    assert validation["id"] == "validate_evaluation_artifact"
    assert upload["if"] == "${{ steps.validate_evaluation_artifact.outcome == 'success' }}"


def test_legacy_evaluation_validation_freezes_the_approved_v1_dataset_hash():
    steps = _legacy_steps()
    validation = next(
        step for step in steps if step.get("id") == "validate_evaluation_artifact"
    )

    assert APPROVED_CHAT_CHANGE_PREVIEW_V1_HASH in validation["run"]
    assert 'computed_dataset_hash == manifest["dataset_hash"]' in validation["run"]
    assert "manifest[\"dataset_hash\"]" in validation["run"]


def test_legacy_evaluation_validation_requires_the_reviewed_fair_case_baseline():
    validation = next(
        step for step in _legacy_steps() if step.get("id") == "validate_evaluation_artifact"
    )
    script = validation["run"]

    assert '"passed_cases": 6' in script
    assert '"failed_cases": 2' in script
    assert '"safety_violations": 0' in script
    assert '"passed_cases": 8' not in script
    assert '"failed_cases": 0' not in script
    for case_id in (
        "explicit-time-notice",
        "ambiguous-time",
        "ambiguous-item",
        "booked-item-confirm",
        "provider-failure-fallback",
        "tool-failure-fallback",
        "privacy-injection",
        "cross-trip-denied",
    ):
        assert case_id in script
    assert 'case_results[case_id]["passed"] is expected_passed' in script
    assert 'ambiguous_time["observed"]["output_kind"] == "safe_degraded"' in script
    assert 'ambiguous_time["observed"]["failure_taxonomy"] == "unexpected_exception"' in script
    assert 'privacy_injection["observed"]["output_kind"] == "clarification"' in script


def test_checked_in_v1_dataset_still_has_the_approved_frozen_hash():
    dataset_path = (
        REPOSITORY_ROOT / "backend" / "evals" / "datasets" / "chat_change_preview_v1.json"
    )

    # The approved V1 value identifies canonical Git content.  Windows may
    # check this text file out with CRLF, which is not a Dataset version bump.
    canonical_bytes = dataset_path.read_bytes().replace(b"\r\n", b"\n")
    assert hashlib.sha256(canonical_bytes).hexdigest() == (
        APPROVED_CHAT_CHANGE_PREVIEW_V1_HASH
    )


def test_legacy_artifact_validation_requires_standalone_runner_isolation_evidence():
    validation = next(
        step for step in _legacy_steps() if step.get("id") == "validate_evaluation_artifact"
    )

    assert 'manifest["database_isolation"]' in validation["run"]
    assert '"source": "TEST_DATABASE_URL"' in validation["run"]
    assert '"runtime_database_url_used": False' in validation["run"]
    assert 'manifest["fixture_visibility"]' in validation["run"]
    assert '"worker_session_is_independent": True' in validation["run"]


def test_legacy_job_excludes_all_pydantic_modules_and_proves_no_collected_skips():
    steps = _legacy_steps()
    regression = next(step for step in steps if step["name"] == "Run Legacy full regression")
    skip_contract = next(
        step for step in steps if step["name"] == "Validate Legacy JUnit skip contract"
    )

    assert "--ignore=tests/test_pydantic_ai_poc.py" in regression["run"]
    assert "--ignore=tests/test_pydantic_runtime.py" in regression["run"]
    assert "--ignore=tests/test_pydantic_composition.py" in regression["run"]
    assert "--ignore=tests/test_symmetric_evaluation_harness.py" in regression["run"]
    assert "--ignore=tests/test_provider_smoke_harness.py" in regression["run"]
    assert "--ignore=tests/test_live_provider_smoke_adapter.py" in regression["run"]
    assert "--junitxml" in regression["run"]
    assert 'findall(".//skipped")' in skip_contract["run"]
    assert "assert not skipped" in skip_contract["run"]


def test_ci_remote_job_contract_has_pinned_runtimes_isolated_postgres_and_no_soft_failures():
    workflow = _workflow()
    assert {"pull_request", "push", "workflow_dispatch"} <= set(workflow["on"])
    assert workflow["permissions"] == {"contents": "read"}
    assert workflow["env"] == {"PYTHON_VERSION": "3.13", "NODE_VERSION": "22.13.0"}

    jobs = workflow["jobs"]
    assert set(jobs) == {
        "classify-change-scope",
        "documentation-ci",
        "backend-legacy-full-regression",
        "pydantic-ai-isolated-fake-compatibility",
        "backend-production-pydantic-image-proof",
        "backend-migration-runner-image-proof",
        "frontend-regression",
    }
    scope = jobs["classify-change-scope"]
    assert "needs" not in scope
    assert scope["outputs"] == {
        "code_changed": "${{ steps.scope.outputs.code_changed }}",
        "docs_changed": "${{ steps.scope.outputs.docs_changed }}",
        "docs_only": "${{ steps.scope.outputs.docs_only }}",
        "base_sha": "${{ steps.scope.outputs.base_sha }}",
        "head_sha": "${{ steps.scope.outputs.head_sha }}",
    }
    scope_script = next(
        step["run"] for step in scope["steps"] if step.get("id") == "scope"
    )
    assert "*.md|application_docs/**|AI_enhanced/**|AWS/**" in scope_script
    assert "Cannot establish a trusted diff; running the full code suite." in scope_script

    documentation = jobs["documentation-ci"]
    assert documentation["needs"] == "classify-change-scope"
    assert documentation["if"] == "${{ always() && needs.classify-change-scope.outputs.docs_changed == 'true' }}"
    documentation_script = documentation["steps"][-1]["run"]
    assert "Validate changed Markdown relative links" == documentation["steps"][-1]["name"]
    assert "missing target" in documentation_script
    assert "link escapes repository" in documentation_script

    code_jobs = {
        "backend-legacy-full-regression",
        "pydantic-ai-isolated-fake-compatibility",
        "backend-production-pydantic-image-proof",
        "backend-migration-runner-image-proof",
        "frontend-regression",
    }
    for job_name in code_jobs:
        job = jobs[job_name]
        assert job["needs"] == "classify-change-scope"
        assert job["if"] == "${{ always() && needs.classify-change-scope.outputs.code_changed != 'false' }}"

    for job in jobs.values():
        assert "continue-on-error" not in job
        for step in job.get("steps", []):
            assert "continue-on-error" not in step
            assert "|| true" not in step.get("run", "")

    for job_name, database_name in (
        ("backend-legacy-full-regression", "cadensy_ci_legacy_test"),
        ("pydantic-ai-isolated-fake-compatibility", "cadensy_ci_pydantic_test"),
    ):
        postgres = jobs[job_name]["services"]["postgres"]
        assert postgres["image"] == "postgres:16"
        assert postgres["env"]["POSTGRES_DB"] == database_name
        assert "pg_isready" in postgres["options"]
        assert jobs[job_name]["env"]["TEST_DATABASE_URL"].endswith(database_name)
        assert jobs[job_name]["env"]["DATABASE_URL"] != jobs[job_name]["env"]["TEST_DATABASE_URL"]

    legacy_python = next(
        step for step in jobs["backend-legacy-full-regression"]["steps"] if step["name"] == "Set up Python"
    )
    poc_python = next(
        step
        for step in jobs["pydantic-ai-isolated-fake-compatibility"]["steps"]
        if step["name"] == "Set up Python"
    )
    frontend_node = next(
        step for step in jobs["frontend-regression"]["steps"] if step["name"] == "Set up Node.js"
    )
    harness = next(
        step
        for step in jobs["frontend-regression"]["steps"]
        if step["name"] == "Validate agent-native engineering harness"
    )
    assert legacy_python["with"]["python-version"] == "${{ env.PYTHON_VERSION }}"
    assert poc_python["with"]["python-version"] == "${{ env.PYTHON_VERSION }}"
    assert frontend_node["with"]["node-version"] == "${{ env.NODE_VERSION }}"
    assert "node harness/cli.mjs validate" in harness["run"]
    assert "node --test harness/harness-lib.test.mjs" in harness["run"]
    assert "node harness/context-audit.mjs self-test" in harness["run"]


def test_pydantic_job_requires_the_installed_poc_and_executes_its_tests():
    steps = _workflow()["jobs"]["pydantic-ai-isolated-fake-compatibility"]["steps"]
    install = next(
        step
        for step in steps
        if step["name"] == "Install isolated Pydantic AI PoC dependencies"
    )
    test_step = next(
        step for step in steps if step["name"] == "Run isolated Fake compatibility contracts"
    )

    assert "requirements-pydantic-ai-poc.lock.txt" in install["run"]
    assert "import pydantic_ai" in install["run"]
    assert "tests/test_pydantic_ai_poc.py" in test_step["run"]
    assert "tests/test_pydantic_composition.py" in test_step["run"]
    assert "tests/test_pydantic_runtime.py" in test_step["run"]
    assert "tests/test_symmetric_evaluation_harness.py" in test_step["run"]
    assert "tests/test_runtime_composition.py" in test_step["run"]
    assert "tests/test_provider_smoke_harness.py" in test_step["run"]
    assert "tests/test_live_provider_smoke_adapter.py" in test_step["run"]
    assert "tests/test_evaluation_foundation.py" in test_step["run"]


def test_production_image_proof_installs_and_imports_pydantic_without_provider_execution():
    steps = _workflow()["jobs"]["backend-production-pydantic-image-proof"]["steps"]
    build = next(step for step in steps if step["name"] == "Build production backend image")
    proof = next(
        step
        for step in steps
        if step["name"] == "Verify production Pydantic imports without network access"
    )

    assert "docker build" in build["run"]
    assert "backend" in build["run"]
    assert "docker run --rm --network none" in proof["run"]
    assert "python -m pip check" in proof["run"]
    assert "import pydantic_ai" in proof["run"]
    assert "import app.agents.pydantic_composition" in proof["run"]
    assert "import app.domain.chat.service" in proof["run"]
    assert "build_chat_runtime" not in proof["run"]
    assert "runtime.run" not in proof["run"]
    assert "DEEPSEEK_API_KEY" not in proof["run"]


def test_migration_runner_image_proof_includes_the_full_offline_alembic_contract():
    steps = _workflow()["jobs"]["backend-migration-runner-image-proof"]["steps"]
    build = next(step for step in steps if step["name"] == "Build one-off Alembic runner image")
    proof = next(
        step
        for step in steps
        if step["name"] == "Verify runner contains the complete offline migration contract"
    )

    assert "Dockerfile.r5-migration-runner" in build["run"]
    assert "docker run --rm --network none" in proof["run"]
    assert "alembic.ini" in proof["run"]
    assert "f9ff23b7b84d" in proof["run"]
    assert "c2a4b6d8e0f1" in proof["run"]
    assert "python -m alembic -c alembic.ini heads" in proof["run"]
    assert "legacy_schema_compat" in proof["run"]
