"""Stage B entry. Default invocation never starts a browser or consumes a marker."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import socket
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
EVIDENCE = ROOT / "backend/evals/reports/pa05h2_stage_b"
MANIFEST = EVIDENCE / "manifest.frozen.json"
MARKER = EVIDENCE / ".live-started"


def verify_manifest(authorized):
    raw = MANIFEST.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if not authorized or authorized != digest:
        raise ValueError("Owner authorization must match the frozen manifest SHA-256")
    manifest = json.loads(raw)
    if manifest["authorization"] != "FROZEN_PENDING_OWNER_AUTHORIZATION":
        raise ValueError("Invalid manifest authorization state")
    execution = manifest["execution_sha"]
    subprocess.run(["git", "merge-base", "--is-ancestor", execution, "HEAD"], cwd=ROOT, check=True)
    for name, expected in manifest["executable_sha256"].items():
        path = ROOT / name
        if not path.resolve().is_relative_to(ROOT):
            raise ValueError("Invalid source path")
        # Git may check out text with CRLF on Windows.
        actual = hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
        blob = subprocess.check_output(["git", "show", execution + ":" + name], cwd=ROOT)
        if actual != expected or hashlib.sha256(blob).hexdigest() != expected:
            raise ValueError("Executable source differs from the frozen manifest")
    changed = subprocess.check_output(
        ["git", "diff", "--name-only", execution, "--"], cwd=ROOT, text=True).splitlines()
    allowed = set(manifest["post_execution_documentation"])
    if set(changed) - allowed:
        raise ValueError("Tracked files changed after the execution commit")
    return digest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--offline", action="store_true", help="Run with in-memory providers only")
    mode.add_argument("--authorize-sha256", help="Exact manifest hash explicitly authorized by Owner")
    mode.add_argument("--consume-marker", help=argparse.SUPPRESS)
    parser.add_argument("--database-port", type=int, required=True)
    args = parser.parse_args()
    if not 1 <= args.database_port <= 65535 or not os.environ.get("PGPASSWORD"):
        parser.error("A local disposable PostgreSQL port and PGPASSWORD are required")
    if args.consume_marker:
        digest = verify_manifest(args.consume_marker)
        EVIDENCE.mkdir(parents=True, exist_ok=True)
        from evals.planner.pa05h2_stage_a import consume_marker
        consume_marker(MARKER, args.consume_marker, digest)
        return 0
    env = os.environ.copy()
    env["PA05H2_MODE"] = "offline" if args.offline else "live"
    env.pop("PA05H2_AUTHORIZED_SHA256", None)
    if not args.offline:
        digest = verify_manifest(args.authorize_sha256)
        if MARKER.exists():
            raise ValueError("The one-time execution marker has already been consumed")
        from dotenv import dotenv_values
        values = dotenv_values(ROOT / "backend/.env")
        if not (env.get("GEOAPIFY_API_KEY0") or values.get("GEOAPIFY_API_KEY0")) or not (
                env.get("DEEPSEEK_API_KEY") or values.get("DEEPSEEK_API_KEY")):
            raise ValueError("Evaluation credentials missing")
        env["PA05H2_AUTHORIZED_SHA256"] = digest
    # Check local prerequisites before consuming the one-time marker.
    with socket.create_connection(("127.0.0.1", args.database_port), timeout=5):
        pass
    for port in (8000, 4499):
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", port))
    command = ["powershell.exe", "-NoProfile", "-File",
               str(ROOT / "frontend/tests/pa05h2-stage-b-local.ps1"),
               "-DatabasePort", str(args.database_port)]
    # The local runner consumes the marker immediately before starting the API/worker.
    return subprocess.run(command, cwd=ROOT, env=env, check=False).returncode


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, OSError, subprocess.CalledProcessError) as exc:
        # Do not print exception details that might contain local configuration.
        print("Stage B launch refused or local prerequisite failed.", file=sys.stderr)
        sys.exit(1)
