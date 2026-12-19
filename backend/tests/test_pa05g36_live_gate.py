"""Offline checks for the G.3.6 one-shot execution boundary."""
import pytest

from evals.planner import pa05g36_eval as g
from evals.planner.pa05e21_graph import network_fence


def test_manifest_rejects_budget_and_source_drift():
    manifest = g.build_manifest()
    g.verify_manifest(manifest)
    with pytest.raises(RuntimeError, match="live_budget"):
        g.verify_manifest(manifest, budget={**g.shared.LIVE_BUDGET, "max_main_model_calls_per_case": 4})
    with pytest.raises(RuntimeError, match="runtime_source_sha256"):
        g.verify_manifest({**manifest, "runtime_source_sha256": "changed"})


def test_mock_cannot_write_live_directory():
    with pytest.raises(ValueError, match="Mock execution"):
        g.execute(owner_authorized=True, mocked=True)


def test_unauthorized_and_existing_output_never_dispatch(tmp_path):
    with network_fence() as blocked:
        with pytest.raises(PermissionError):
            g.execute(owner_authorized=False, output_dir=tmp_path / "new", mocked=True)
        with pytest.raises(FileExistsError):
            g.execute(owner_authorized=True, output_dir=tmp_path, mocked=True)
    assert not blocked
