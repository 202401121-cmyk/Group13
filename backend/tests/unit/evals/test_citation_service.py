"""S5-4c item 5: the citation service's measure. Each part with fakes: no process starts, no model loads, nothing
leaves the machine. The real run is `python -m evals.citation.service` (evals/results/citation-service.json)."""

from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from pydantic import BaseModel

from app.contracts import DataClass, Difficulty, LLMTask
from app.explain.nli_remote import HEADER
from app.explain.parsing import Draft
from evals.citation import service as svc
from tests.unit.explain.build import every_claim, nova
from tests.unit.explain.test_stage import _settings

SECRET = "s" * 40  # made up


@dataclass
class FakeStages:
    """Just enough of SearchStages for dataclasses.replace."""

    explain: Any = None


def test_the_16_longest_pairs_are_taken_and_repeated_when_there_are_fewer() -> None:
    batches = [[("short", "s"), ("a longer quote", "and its sentence")], [("short", "s"), ("mid quote", "mid")]]
    found = svc.longest_pairs(batches, n=5)
    assert found[:3] == [("a longer quote", "and its sentence"), ("mid quote", "mid"), ("short", "s")]
    assert found[3:] == found[:2]  # three distinct pairs, repeated in turn
    assert len(svc.longest_pairs(batches)) == svc.MAX_PAIRS == 16
    with pytest.raises(SystemExit, match="no pairs"):
        svc.longest_pairs([[]])


def test_the_recorded_batches_are_the_checks_own_pairs(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.explain.facts import facts_for

    facts = facts_for(nova(), every_claim())
    draft = Draft(facts.top[0].key, "It lasts a whole made-up day.", facts.top[0].claim_ids, ("Quote one.", "Two."))

    class Counter:
        def encode(self, text: str, add_special_tokens: bool = False) -> Any:
            return SimpleNamespace(offsets=[(0, len(text))])

    monkeypatch.setattr(svc, "pinned_files", lambda settings: (Path("m"), Path("t")))
    monkeypatch.setattr(svc, "pair_tokenizer", lambda path, length: Counter())
    monkeypatch.setattr(svc, "evidence_batches", lambda: [("run_a", facts, [draft])])
    ((first, second),) = svc.recorded_batches(_settings())
    assert [first[0], second[0]] == ["Quote one.", "Two."]
    assert first[1] == second[1] == svc.hypothesis(draft.text, facts, draft.key)


def test_a_free_port_is_a_number_this_machine_can_bind() -> None:
    assert 0 < svc.free_port() < 65536


def test_the_service_starts_as_render_starts_it_on_this_machine_only(monkeypatch: pytest.MonkeyPatch) -> None:
    started: list[dict[str, Any]] = []

    def popen(command: list[str], **kwargs: Any) -> str:
        started.append({"command": command, **kwargs})
        return "process"

    monkeypatch.setattr(svc.subprocess, "Popen", popen)
    assert svc.start_service(8123, SECRET, Path("cache")) == "process"
    ((run,),) = [started]
    assert run["command"][1:] == ["-m", "uvicorn", "service:app", "--host", "127.0.0.1", "--port", "8123"]
    assert run["cwd"] == svc.SERVICE_DIR and (svc.SERVICE_DIR / "service.py").is_file()
    assert run["env"]["NLI_SECRET"] == SECRET and run["env"]["NLI_CACHE_DIR"] == "cache"
    assert run["stdout"] is subprocess.DEVNULL and run["stderr"] is subprocess.DEVNULL


def _client(answers: list[Any]) -> httpx.Client:
    def handle(request: httpx.Request) -> httpx.Response:
        answer = answers.pop(0) if len(answers) > 1 else answers[0]
        if isinstance(answer, Exception):
            raise answer
        return (
            httpx.Response(200, json=answer) if not isinstance(answer, bytes) else httpx.Response(200, content=answer)
        )

    return httpx.Client(transport=httpx.MockTransport(handle))


def test_the_service_is_waited_for_until_its_model_is_ready() -> None:
    answers: list[Any] = [
        httpx.ConnectError("not yet"),
        b"not json",
        {"model": "loading"},
        {"model": "ready", "peak_mb": 9},
    ]
    now = [0.0]
    found = svc.wait_ready(
        _client(answers), "http://127.0.0.1:1", sleep=lambda s: now.__setitem__(0, now[0] + s), clock=lambda: now[0]
    )
    assert found == {"model": "ready", "peak_mb": 9, "ready_after_s": 1.5}


def test_a_service_whose_model_fails_or_never_loads_stops_the_measure() -> None:
    with pytest.raises(SystemExit, match="could not load"):
        svc.wait_ready(_client([{"model": "failed"}]), "http://x", sleep=lambda s: None)
    now = [0.0]
    with pytest.raises(SystemExit, match="not ready within 2 s"):
        svc.wait_ready(
            _client([{"model": "loading"}]),
            "http://x",
            2.0,
            sleep=lambda s: now.__setitem__(0, now[0] + s),
            clock=lambda: now[0],
        )


def test_each_round_sends_the_whole_batch_with_the_secret() -> None:
    sent: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        rows = [[0.1, 0.7, 0.2]] * len(json.loads(request.content)["pairs"])
        return httpx.Response(200, json={"labels": ["contradiction", "entailment", "neutral"], "probabilities": rows})

    client = httpx.Client(transport=httpx.MockTransport(handle))
    seconds, found = svc.time_batches(client, "http://127.0.0.1:1", SECRET, [("q", "s")] * 3, rounds=2)
    assert len(seconds) == 2 and all(s >= 0 for s in seconds)
    assert found == [0.7] * 3
    assert [r.headers[HEADER] for r in sent] == [SECRET, SECRET]


class _Answer(BaseModel):
    text: str


class _Inner:
    def __init__(self) -> None:
        self.calls = 0

    def complete(self, task: Any, system: str, user: str, schema: type[Any], **kwargs: Any) -> Any:
        self.calls += 1
        return _Answer(text=f"answer {self.calls}")


def test_the_remembered_llm_asks_once_per_prompt() -> None:
    inner = _Inner()
    llm = svc.Remembered(inner)  # type: ignore[arg-type]
    ask = {"data_class": DataClass.PUBLIC, "difficulty": Difficulty.MEDIUM}
    first = llm.complete(LLMTask.WRITE_EVIDENCE, "system", "user one", _Answer, **ask)  # type: ignore[arg-type]
    again = llm.complete(LLMTask.WRITE_EVIDENCE, "system", "user one", _Answer, **ask)  # type: ignore[arg-type]
    other = llm.complete(LLMTask.WRITE_EVIDENCE, "system", "user two", _Answer, **ask)  # type: ignore[arg-type]
    assert first is again and other.text == "answer 2"
    assert inner.calls == llm.calls == 2


def _result(methods: list[str], explain: bool = True) -> Any:
    report = SimpleNamespace(stage=SimpleNamespace(value="explain"), status=SimpleNamespace(value="ok"), duration_ms=5)
    sentence = SimpleNamespace(text="A made-up sentence.", supported=True)
    return SimpleNamespace(
        stage_reports=[report] if explain else [],
        explanations=[SimpleNamespace(method=m, sentences=[sentence]) for m in methods],
    )


def test_one_search_runs_through_the_service_then_in_this_process_on_the_same_answers() -> None:
    runs: list[Any] = []

    def replay(folder: Path, adjust: Any) -> Any:
        stages = adjust(FakeStages())
        runs.append(stages.explain)
        return SimpleNamespace(result=_result(["llm_checked", "template"]))

    holder = SimpleNamespace(start=lambda: None)
    found = svc.one_search(
        Path("gate_x"),
        _Inner(),
        _settings(),
        _settings(),
        replay=replay,
        holder=holder,
        local_holder=holder,  # type: ignore[arg-type]
    )
    assert found["run"] == "gate_x" and found["checked_by_service"] == 1 and found["same_sentences_kept"]
    assert found["through_service"]["methods"] == ["llm_checked", "template"]
    assert found["through_service"]["explain_status"] == "ok"
    assert len(runs) == 2 and runs[0] is not runs[1]


def test_a_search_without_an_explain_report_says_so() -> None:
    assert svc._explained(_result([], explain=False))["explain_status"] is None


def test_one_search_defaults_to_the_gates_replay_and_a_holder_for_the_service(monkeypatch: pytest.MonkeyPatch) -> None:
    import evals.gate as gate

    seen: list[Any] = []

    def replay(folder: Path, adjust: Any) -> Any:
        seen.append(adjust(FakeStages()).explain)
        return SimpleNamespace(result=_result(["template"]))

    monkeypatch.setattr(gate, "replay", replay)
    remote = _settings(remote_url="http://127.0.0.1:1", remote_secret=SECRET)
    svc.one_search(Path("gate_x"), _Inner(), remote, _settings(enabled=False))  # type: ignore[arg-type]
    assert isinstance(seen[0]._nli, svc.RemoteHolder)


@pytest.mark.parametrize("stuck", [False, True])
def test_the_service_process_is_stopped_after_the_block(monkeypatch: pytest.MonkeyPatch, stuck: bool) -> None:
    done: list[str] = []

    class Process:
        def terminate(self) -> None:
            done.append("terminate")

        def wait(self, timeout: float) -> None:
            done.append("wait")
            if stuck:
                raise subprocess.TimeoutExpired("uvicorn", timeout)

        def kill(self) -> None:
            done.append("kill")

    monkeypatch.setattr(svc, "start_service", lambda port, secret, cache: Process())
    with svc.running_service() as (url, secret):
        assert url.startswith("http://127.0.0.1:") and len(secret) == 64
    assert done == (["terminate", "wait", "kill"] if stuck else ["terminate", "wait"])


def test_the_measure_puts_every_part_in_one_record(monkeypatch: pytest.MonkeyPatch) -> None:
    from contextlib import contextmanager

    @contextmanager
    def running(cache: Path = svc.CACHE_DIR) -> Any:
        yield "http://127.0.0.1:1", SECRET

    health = [{"peak_mb": 400.0}, {"peak_mb": 430.0}, *({"peak_mb": p} for p in (441.0, 443.5, 440.0, 442.0))]
    # the batches, the search, then the worst case in each of WORST_RUNS fresh services
    monkeypatch.setattr(svc, "load_nli_settings", lambda env: _settings())
    monkeypatch.setattr(svc, "recorded_batches", lambda settings: [[("quote", "sentence")]])
    monkeypatch.setattr(svc, "load_nli", lambda settings: SimpleNamespace(entailment=lambda pairs: [0.5] * len(pairs)))
    monkeypatch.setattr(svc, "running_service", running)
    monkeypatch.setattr(svc, "wait_ready", lambda client, url: {"ready_after_s": 3.0, "peak_mb": 380.0})
    monkeypatch.setattr(
        svc, "time_batches", lambda c, u, s, pairs, **kw: ([1.0, 0.9][: kw.get("rounds", 2)], [0.5] * len(pairs))
    )
    monkeypatch.setattr(svc.httpx.Client, "get", lambda self, url, timeout: SimpleNamespace(json=lambda: health.pop(0)))
    monkeypatch.setattr(svc, "one_search", lambda folder, llm, remote, local: {"run": folder.name})
    record = svc.measure(_Inner())  # type: ignore[arg-type]
    assert record["batch"] == {"pairs": 16, "distinct": 1, "longest_chars": 13}
    assert record["peak_mb"] == 430.0 and record["fits"] and record["limit_mb"] == 450.0
    assert record["worst_case"] == {
        "pairs": 16,
        "chars_each_side": 2000,
        "runs": 4,
        "seconds": [1.0, 1.0, 1.0, 1.0],
        "peak_mb_each_run": [441.0, 443.5, 440.0, 442.0],
        "peak_mb": 443.5,
        "fits": True,
    }
    assert health == []
    assert record["same_as_in_process"] == 0.0 and record["search"] == {"run": svc.SEARCH_RUN}
    assert record["seconds_per_batch"] == [1.0, 0.9]


def test_the_measure_needs_a_pinned_model(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(svc, "load_nli_settings", lambda env: _settings(revision="main"))
    with pytest.raises(SystemExit, match="does not pin"):
        svc.measure()


def test_the_measure_asks_the_apps_own_llm_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    import app.presearch

    monkeypatch.setattr(app.presearch, "default_llm", lambda: "the app's llm")
    monkeypatch.setattr(svc, "load_nli_settings", lambda env: _settings())
    monkeypatch.setattr(svc, "recorded_batches", lambda settings: [[("quote", "sentence")]])
    monkeypatch.setattr(svc, "load_nli", lambda settings: SimpleNamespace(entailment=lambda pairs: [0.5] * len(pairs)))

    def stop(cache: Path = svc.CACHE_DIR) -> Any:
        raise RuntimeError("stop here")

    monkeypatch.setattr(svc, "running_service", stop)
    with pytest.raises(RuntimeError, match="stop here"):
        svc.measure()


@pytest.mark.parametrize("fits", [True, False])
def test_main_writes_the_record_and_fails_over_the_line(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, fits: bool
) -> None:
    out = tmp_path / "citation-service.json"
    monkeypatch.setattr(svc, "SERVICE_OUT", out)
    monkeypatch.setattr(svc, "measure", lambda: {"runner": "x", "fits": fits, "peak_mb": 1.0})
    assert svc.main() == (0 if fits else 1)
    assert json.loads(out.read_text(encoding="utf-8"))["fits"] is fits


def test_run_as_a_module_it_measures(monkeypatch: pytest.MonkeyPatch) -> None:
    import runpy
    import warnings

    import app.explain.nli_settings as nli_settings

    monkeypatch.setattr(nli_settings, "load_nli_settings", lambda env: _settings(revision="main"))
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)  # runpy: the module is already imported
        with pytest.raises(SystemExit, match="does not pin"):
            runpy.run_module("evals.citation.service", run_name="__main__")


def test_the_worst_case_is_16_pairs_of_2000_characters_a_side() -> None:
    pairs = svc.worst_pairs()
    assert len(pairs) == 16 and all(len(p) == len(h) == 2000 for p, h in pairs)


def test_one_worst_run_over_the_line_and_the_worst_case_does_not_fit(monkeypatch: pytest.MonkeyPatch) -> None:
    from contextlib import contextmanager

    @contextmanager
    def running(cache: Path = svc.CACHE_DIR) -> Any:
        yield "http://127.0.0.1:1", SECRET

    health = [{"peak_mb": 400.0}, {"peak_mb": 430.0}, *({"peak_mb": p} for p in (441.0, 452.0, 440.0, 442.0))]
    monkeypatch.setattr(svc, "load_nli_settings", lambda env: _settings())
    monkeypatch.setattr(svc, "recorded_batches", lambda settings: [[("quote", "sentence")]])
    monkeypatch.setattr(svc, "load_nli", lambda settings: SimpleNamespace(entailment=lambda pairs: [0.5] * len(pairs)))
    monkeypatch.setattr(svc, "running_service", running)
    monkeypatch.setattr(svc, "wait_ready", lambda client, url: {"ready_after_s": 3.0, "peak_mb": 380.0})
    monkeypatch.setattr(svc, "time_batches", lambda c, u, s, pairs, **kw: ([1.0], [0.5] * len(pairs)))
    monkeypatch.setattr(svc.httpx.Client, "get", lambda self, url, timeout: SimpleNamespace(json=lambda: health.pop(0)))
    monkeypatch.setattr(svc, "one_search", lambda folder, llm, remote, local: {"run": folder.name})
    record = svc.measure(_Inner())  # type: ignore[arg-type]
    assert record["worst_case"]["peak_mb"] == 452.0 and record["worst_case"]["fits"] is False
    assert record["fits"] is False  # the line holds only if the worst the service accepts stays under it
