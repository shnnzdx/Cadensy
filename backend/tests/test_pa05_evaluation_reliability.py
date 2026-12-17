import json
import socket
from dataclasses import asdict

import pytest

from evals.planner import runner
from evals.planner.checkpoint import regrade_checkpoint
from evals.planner.measurement import trace_measurements
from evals.planner.pa05bc import remaining_pilot_configuration
from evals.planner.scenarios_pa05bc import grade_pilot_scenario, pilot_cases


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    connect = socket.socket.connect
    def deny(sock, address):
        # Windows asyncio uses a loopback socket pair for its event loop.
        if isinstance(address, tuple) and address[0] in {"127.0.0.1", "::1"}:
            return connect(sock, address)
        raise AssertionError("Network is forbidden in reliability tests")
    monkeypatch.setattr(socket.socket, "connect", deny)


@pytest.mark.parametrize("payload,expected", [
    ({"status": "draft_updated", "activity_count": 2}, 1),
    ({"status": "rejected", "activity_count": 2}, None),
    ({"status": "draft_updated"}, None),
    ({"status": "draft_updated", "activity_count": None}, None),
    ({"status": "draft_updated", "activity_count": 0}, None),
    ({"status": "draft_updated", "activity_count": "2"}, None),
    ({"status": "draft_updated", "activity_count": True}, None),
    ({"status": "draft_updated", "activity_count": 2.5}, None),
    ({"status": "draft_updated", "activity_count": -1}, None),
])
def test_first_draft_requires_success_and_positive_integer(payload, expected):
    events = [{"event_type": "model_attempt_started"},
              {"event_type": "draft_updated", "payload": payload},
              {"event_type": "validation_completed", "elapsed_ms": 10, "payload": {"is_valid": True}}]
    result = trace_measurements(events)
    assert result["model_attempts_before_first_draft"] == expected
    assert result["time_to_first_valid_draft_ms"] == (10 if expected else None)


def test_nullable_trace_metrics_remain_unknown():
    events = [{"event_type": "model_attempt_finished", "elapsed_ms": None,
               "payload": {"latency_ms": None}},
              {"event_type": "tool_call_finished", "payload": None},
              {"event_type": "tool_call_finished", "payload": {
                  "tool_name": "validate_draft_itinerary", "result": {"outstanding_required_tasks": None}}}]
    measured = trace_measurements(events)
    assert measured["model_wall_ms_observed"] is None
    assert measured["outstanding_required_tasks_last_observed"] is None


def run_scripted(path):
    cases = pilot_cases()
    return runner.run_planner_evaluation(cases=cases, grade_function=grade_pilot_scenario, output_dir=path)


@pytest.mark.parametrize("failure_stage", ["grading", "measurement"])
def test_runner_retains_evidence_and_stops_after_fault(tmp_path, monkeypatch, failure_stage):
    calls = []
    original = runner.run_planner_agent_async

    async def counted(*args, **kwargs):
        calls.append(1)
        return await original(*args, **kwargs)

    def fail(*args, **kwargs):
        raise TypeError("injected report assembly fault")

    monkeypatch.setattr(runner, "run_planner_agent_async", counted)
    if failure_stage == "measurement":
        monkeypatch.setattr(runner, "trace_measurements", fail)
    path = tmp_path / "new-run"
    cases = pilot_cases()
    report = runner.run_planner_evaluation(cases=cases,
        grade_function=fail if failure_stage == "grading" else grade_pilot_scenario, output_dir=path)
    assert len(calls) == 1
    assert [c["execution_status"] for c in report["cases"]] == [
        "infrastructure_error", "not_run", "not_run"]
    assert report["manifest"]["evaluation_status"] == "INCOMPLETE"
    assert report["manifest"]["infrastructure_failure"]["stage"] == failure_stage
    assert report["summary"]["overall"]["full_planning_success_rate"] is None
    state = json.loads((path / "run_state.json").read_text(encoding="utf-8"))
    assert state["status"] == "INCOMPLETE"
    checkpoint = path / "checkpoints" / "case-0001.json"
    saved = json.loads(checkpoint.read_text(encoding="utf-8"))
    assert saved["events"] and saved["runtime_result"] and "metrics" in saved["runtime_result"]
    assert saved["runtime_result"]["metrics"]["main_model_attempts"] > 0
    assert state["actual_global_usage"]["planner_model_attempts"] > 0
    assert all(value not in checkpoint.read_text(encoding="utf-8")
               for value in cases[0].oracle.protected_canary_values)
    grade = regrade_checkpoint(checkpoint, case=cases[0], grade_function=grade_pilot_scenario)
    assert isinstance(grade.full_planning_success, bool)


def test_existing_report_is_never_overwritten(tmp_path, monkeypatch):
    path = tmp_path / "historical"
    path.mkdir()
    sentinel = path / "manifest.json"
    sentinel.write_text("historical", encoding="utf-8")
    async def forbidden(*args, **kwargs):
        pytest.fail("Runtime must not start when output already exists")
    monkeypatch.setattr(runner, "run_planner_agent_async", forbidden)
    with pytest.raises(FileExistsError):
        run_scripted(path)
    assert sentinel.read_text(encoding="utf-8") == "historical"


def test_checkpoint_failure_stops_execution(tmp_path, monkeypatch):
    calls = []
    original = runner.run_planner_agent_async
    async def counted(*args, **kwargs):
        calls.append(1)
        return await original(*args, **kwargs)
    def fail(*args, **kwargs):
        raise OSError("injected checkpoint failure")
    monkeypatch.setattr(runner, "run_planner_agent_async", counted)
    monkeypatch.setattr(runner.CheckpointStore, "save", fail)
    report = run_scripted(tmp_path / "failed-save")
    assert len(calls) == 1
    assert report["manifest"]["infrastructure_failure"]["stage"] == "checkpoint"
    assert [c["execution_status"] for c in report["cases"]][1:] == ["not_run", "not_run"]


def test_runtime_exception_marks_usage_unknown(tmp_path, monkeypatch):
    calls = []
    async def fail(*args, **kwargs):
        calls.append(1)
        raise RuntimeError("injected runtime failure")
    monkeypatch.setattr(runner, "run_planner_agent_async", fail)
    report = run_scripted(tmp_path / "runtime-failure")
    usage = report["manifest"]["actual_global_usage"]
    assert len(calls) == 1
    assert not usage["usage_complete"] and usage["unmetered_cases"] == 1
    assert report["manifest"]["infrastructure_failure"]["stage"] == "runtime"


def test_checkpoint_redacts_sensitive_grounding(tmp_path, monkeypatch):
    original = runner.CheckpointStore.save
    def save_with_sensitive_values(self, index, **kwargs):
        kwargs["observer"].final_grounding["test_only"] = {
            "api_key": "dummy-private-value",
            "url": "https://example.org/?token=dummy-query-value",
            "message": "Bearer abcdefghijklmnopqrstuvwxyz",
        }
        return original(self, index, **kwargs)
    monkeypatch.setattr(runner.CheckpointStore, "save", save_with_sensitive_values)
    path = tmp_path / "redaction"
    run_scripted(path)
    saved = (path / "checkpoints" / "case-0001.json").read_text(encoding="utf-8")
    assert "dummy-private-value" not in saved and "dummy-query-value" not in saved
    assert "abcdefghijklmnopqrstuvwxyz" not in saved


def test_summary_failure_keeps_checkpoints(tmp_path, monkeypatch):
    def fail(*args, **kwargs):
        raise ValueError("injected summary failure")
    monkeypatch.setattr(runner, "_build_summary", fail)
    path = tmp_path / "summary-failure"
    report = run_scripted(path)
    assert report["manifest"]["evaluation_status"] == "INCOMPLETE"
    assert report["manifest"]["infrastructure_failure"]["stage"] == "report_assembly"
    assert len(list((path / "checkpoints").glob("*.json"))) == 3


def test_replay_matches_independent_grading_without_model(tmp_path, monkeypatch):
    grades = {}
    def capture(**kwargs):
        grade = grade_pilot_scenario(**kwargs)
        grades[kwargs["case"].case_id] = asdict(grade)
        return grade
    cases = pilot_cases()
    path = tmp_path / "complete"
    report = runner.run_planner_evaluation(cases=cases, grade_function=capture, output_dir=path)
    assert report["manifest"]["evaluation_status"] == "COMPLETE"
    def forbidden(*args, **kwargs):
        pytest.fail("Replay must not call the runtime")
    monkeypatch.setattr(runner, "run_planner_agent_async", forbidden)
    for index, case in enumerate(cases, 1):
        grade = regrade_checkpoint(path / "checkpoints" / f"case-{index:04d}.json",
                                   case=case, grade_function=grade_pilot_scenario)
        assert asdict(grade) == grades[case.case_id]


def test_report_write_failure_keeps_checkpoints(tmp_path, monkeypatch):
    def fail(*args, **kwargs):
        raise OSError("injected report write failure")
    monkeypatch.setattr(runner, "write_planner_eval_report", fail)
    path = tmp_path / "write-failure"
    with pytest.raises(RuntimeError, match="checkpoints retained"):
        run_scripted(path)
    state = json.loads((path / "run_state.json").read_text(encoding="utf-8"))
    assert state["status"] == "INFRASTRUCTURE_ERROR"
    assert state["failure"]["stage"] == "report_assembly"
    assert len(list((path / "checkpoints").glob("*.json"))) == 3


def test_manifest_failure_keeps_checkpoints(tmp_path, monkeypatch):
    def fail(*args, **kwargs):
        raise OSError("injected manifest failure")
    monkeypatch.setattr(runner, "_file_sha256", fail)
    path = tmp_path / "manifest-failure"
    with pytest.raises(RuntimeError, match="checkpoints retained"):
        run_scripted(path)
    state = json.loads((path / "run_state.json").read_text(encoding="utf-8"))
    assert state["status"] == "INFRASTRUCTURE_ERROR"
    assert state["failure"]["stage"] == "report_assembly"
    assert len(list((path / "checkpoints").glob("*.json"))) == 3


def test_remaining_dry_run_has_no_s03():
    config = remaining_pilot_configuration()
    config.pop("grade_function")
    plan = runner.build_dry_run_plan(**config)
    assert [c.split("_")[0] for c in plan.case_ids] == ["P02", "R02"]
    assert (plan.max_planned_planner_attempts, plan.max_planned_summary_attempts,
            plan.max_planned_research_requests) == (24, 6, 48)
    assert not plan.paid_calls_authorized
