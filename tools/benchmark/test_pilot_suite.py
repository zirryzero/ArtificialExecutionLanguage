"""Pilot harness tests. A loopback mock stands in for the model: nothing here is evidence about LLMs."""

from __future__ import annotations

import json
import os
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable

import pytest

from generation_framework import pilot
from generation_framework.pilot import BASELINE, EXP05, PILOT_TASK_IDS, VARIANTS, PilotError
from generation_framework.providers import LocalOpenAICompatibleAdapter
from generation_framework.sandbox import get_sandbox_capabilities
from generation_framework.verifiers import verify_candidate

RELEASE = Path(__file__).resolve().parents[2] / "target" / "release"
AXL_BIN = os.environ.get("AXL_BIN") or next((str(p) for p in (RELEASE / "axl", RELEASE / "axl.exe") if p.exists()), None)
needs_axl = pytest.mark.skipif(AXL_BIN is None, reason="release axl binary not built")
needs_live = pytest.mark.skipif(
    AXL_BIN is None or not get_sandbox_capabilities()["approved_for_untrusted_live"],
    reason="needs the release axl binary and the approved Linux sandbox",
)
CORPUS = pilot.load_corpus()
TASKS = ["arith_midpoint_trunc", "cond_median3"]


class MockModel:
    """Answers with `reply(task, variant, attempt)`; None means HTTP 500."""

    def __init__(self, reply: Callable[[dict[str, Any], str, int], str | None]) -> None:
        self.calls: list[tuple[str, str]] = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: Any) -> None:
                return

            def _send(self, payload: dict[str, Any], code: int = 200) -> None:
                raw = json.dumps(payload).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self) -> None:
                self._send({"data": [{"id": "mock"}]})

            def do_POST(self) -> None:
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                user = body["messages"][1]["content"]
                variant = re.search(r"in `(\w+)`", user)[1]
                spec = re.search(r"Specification: (.*)", user)[1]
                task = next(t for t in CORPUS.values() if t["description"] == spec)
                assert body["messages"][0]["content"] == pilot.PILOT_GUIDES[variant]
                outer.calls.append((task["id"], variant))
                text = reply(task, variant, outer.calls.count((task["id"], variant)))
                if text is None:
                    return self._send({"error": "down"}, 500)
                self._send({
                    "choices": [{"message": {"content": text}, "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 100, "completion_tokens": len(text)},
                })

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.adapter = LocalOpenAICompatibleAdapter(
            "mock", base_url=f"http://127.0.0.1:{self.server.server_port}/v1", server_kind="generic", seed=1
        )

    def __enter__(self) -> "MockModel":
        return self

    def __exit__(self, *_: Any) -> None:
        self.server.shutdown()
        self.server.server_close()


def reference(task: dict[str, Any], variant: str, attempt: int) -> str:
    return pilot.reference_source(task, variant)


@needs_axl
@pytest.mark.parametrize("variant", VARIANTS)
def test_guide_examples_are_valid_and_equivalent(variant: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AXL_BIN", AXL_BIN)
    cases = [
        ("twice_even", ["int"], "int", [{"args": [4], "expected": 8}, {"args": [-4], "expected": -4}, {"args": [3], "expected": 3}]),
        ("fee", ["int"], "int", [{"args": [10], "expected": 34}, {"args": [-10], "expected": -34}]),
        ("times", ["int", "int"], "int", [{"args": [6, 7], "expected": 42}, {"args": [6, 0], "expected": 0}]),
        ("say", ["bool"], "unit", [{"args": [True], "expected_stdout": "start\nyes\n"}, {"args": [False], "expected_stdout": "start\nno\n"}]),
    ]
    source = "\n".join(pilot.GUIDE_EXAMPLES[variant])
    for name, params, ret, vectors in cases:
        task = {"id": name, "entry_fn": name, "param_types": params, "return_type": ret,
                "public_vectors": vectors, "hidden_vectors": vectors}
        got = verify_candidate(source, variant, task)
        assert got.hidden_tests_passed is True, (name, got.public_feedback)
        assert name not in {t["entry_fn"] for t in CORPUS.values()}


@needs_axl
@pytest.mark.parametrize("variant", [EXP05, "infija"])
def test_guide_states_the_entry_point_rule(variant: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """The compiler rejects a program without an entry (N_ENTRY), so the guide has to say so."""
    monkeypatch.setenv("AXL_BIN", AXL_BIN)
    task = CORPUS[pilot.CANARY_TASK_ID]
    got = verify_candidate(task["fn_only"][variant], variant, task)
    assert got.diagnostic_code == "N_ENTRY"
    assert "entry point" in pilot.PILOT_GUIDES[variant]


def test_plan_only_makes_no_calls(tmp_path: Path) -> None:
    with MockModel(reference) as m:
        got = pilot.run_pilot(m.adapter, tmp_path / "p")
        assert got == {"plan_only": True, "min_calls": 42, "max_calls": 126}
        assert m.calls == []
    assert len(set(PILOT_TASK_IDS)) == 14 and pilot.CANARY_TASK_ID not in PILOT_TASK_IDS


@needs_live
def test_full_pilot_with_reference_answers(tmp_path: Path) -> None:
    with MockModel(reference) as m:
        got = pilot.run_pilot(m.adapter, tmp_path / "p", axl_bin=AXL_BIN, execute_live=True)
    assert got["complete"] and len(m.calls) == 42
    assert all(v["solved_first_attempt"] == 14 for v in got["analysis"]["variants"].values())
    assert "AXL live pilot" in Path(got["report"]).read_text(encoding="utf-8")
    with pytest.raises(PilotError, match="already holds"):
        pilot.run_pilot(m.adapter, tmp_path / "p", axl_bin=AXL_BIN, execute_live=True)


@needs_live
def test_repair_is_counted_and_not_first_attempt(tmp_path: Path) -> None:
    def reply(task: dict[str, Any], variant: str, attempt: int) -> str:
        return "broken(" if variant == EXP05 and attempt == 1 else reference(task, variant, attempt)

    with MockModel(reply) as m:
        got = pilot.run_pilot(m.adapter, tmp_path / "p", axl_bin=AXL_BIN, execute_live=True, task_ids=TASKS)
    row = got["analysis"]["variants"][EXP05]
    assert (row["solved"], row["solved_first_attempt"]) == (2, 0)
    assert row["output_tokens"] == sum(len("broken(") + len(pilot.reference_source(CORPUS[t], EXP05)) for t in TASKS)


@needs_live
def test_server_failure_aborts_then_resume_only_redoes_missing(tmp_path: Path) -> None:
    state = {"served": 0, "down": True}

    def reply(task: dict[str, Any], variant: str, attempt: int) -> str | None:
        if state["down"] and state["served"] >= 2:
            return None
        state["served"] += 1
        return reference(task, variant, attempt)

    out = tmp_path / "p"
    with MockModel(reply) as m:
        run = lambda **kw: pilot.run_pilot(m.adapter, out, axl_bin=AXL_BIN, execute_live=True, task_ids=TASKS, **kw)
        first = run()
        assert not first["complete"]
        assert first["analysis"]["aborted_reason"] == "3_consecutive_infrastructure_errors"
        assert {c["verdict"] for c in first["analysis"]["comparisons"].values()} <= {"incomplete"}
        with (out / "ledger.jsonl").open("a", encoding="utf-8") as fh:
            fh.write('{"torn')
        state["down"] = False
        m.calls.clear()
        second = run(resume=True)
        assert second["complete"] and len(m.calls) == 4
        m.adapter.seed = 2
        with pytest.raises(PilotError, match="cannot resume"):
            run(resume=True)


@needs_live
def test_canary_stops_a_broken_verifier_before_generation(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    real = verify_candidate

    def broken(source: str, variant: str, task: dict[str, Any], **kw: Any) -> Any:
        return real("def calc(a,b,c): return 0" if variant == "python" else source, variant, task, **kw)

    monkeypatch.setattr(pilot, "verify_candidate", broken)
    with MockModel(reference) as m:
        with pytest.raises(PilotError, match="canary failed for python"):
            pilot.run_pilot(m.adapter, tmp_path / "p", axl_bin=AXL_BIN, execute_live=True)
        assert m.calls == []


def _records(variant: str, solved: int, out: int, n: int = 14) -> list[dict[str, Any]]:
    return [{
        "variant": variant, "task_id": f"t{i}", "attempt": 1, "outcome_category": "x",
        "public_tests_passed": i < solved, "hidden_tests_passed": i < solved,
        "output_tokens": out, "input_tokens": 100,
    } for i in range(n)]


@pytest.mark.parametrize(("axl", "python", "verdict"), [
    ((14, 10), (14, 20), "worth_larger_study"),
    ((14, 30), (14, 20), "no_token_saving_shown"),
    ((4, 10), (14, 20), "less_correct"),
    ((13, 10), (14, 20), "inconclusive"),
    ((2, 10), (3, 20), "model_too_weak"),
])
def test_reading_rule(axl: tuple[int, int], python: tuple[int, int], verdict: str) -> None:
    rows = _records(EXP05, *axl) + _records(BASELINE, *python)
    assert pilot.analyse(rows, 14)["comparisons"][EXP05]["verdict"] == verdict


def test_missing_tokens_or_tasks_are_incomplete() -> None:
    rows = _records(EXP05, 14, 10) + _records(BASELINE, 14, 20)
    assert pilot.analyse(rows[1:], 14)["comparisons"][EXP05]["verdict"] == "incomplete"
    rows[0]["output_tokens"] = None
    got = pilot.analyse(rows, 14)
    assert got["comparisons"][EXP05]["verdict"] == "incomplete"
    assert got["variants"][EXP05]["output_tokens"] is None
