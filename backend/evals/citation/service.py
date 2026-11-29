"""S5-4c item 5 (D-93, P-49): the citation service, measured on this machine with the real pinned model.

Run from backend/:  python -m evals.citation.service      (writes evals/results/citation-service.json)

1. The service (nli_service/) starts in a process of its own, the way Render runs it (uvicorn, one process), with a
   fresh random secret that is never printed, reading the model from backend/.cache/nli/ (python -m
   evals.citation.model_check downloads it).
2. A 16-pair batch, the most one call may carry (MAX_PAIRS): the longest pairs the recorded runs give the check (each
   sentence without code's numbers against each chunk of a cited quote; run.evidence_batches), repeated to 16 when
   there are fewer. Sent ROUNDS times: the time of each, and the service's peak memory after, from its /health,
   beside LIMIT_MB. The same pairs in this process, through the model the backend loads with NLI=on: the largest
   difference. Then the worst the service accepts: 16 pairs of made-up text, 2,000 characters a side (each cut to the
   model's 512 tokens), in each of WORST_RUNS fresh services, since a process's peak only ever rises. `fits` holds
   only if the recorded batches, the search and every worst-case run stay at or under the 450 MB line.
3. One search through the remote path, in this process: a recorded run replayed offline (evals/gate.py), with the
   real explain stage, its evidence calls on the public route, and NLI=remote to the service. Then the same search
   with the model in this process, on the same evidence answers: the two must keep the same sentences.

Nothing but the public quotes and evidence sentences of the recorded runs reaches the service (D-91), and it runs on
127.0.0.1 only. Step 3 makes one public LLM call for each of the run's top products (3 at most).
"""

from __future__ import annotations

import dataclasses
import json
import os
import secrets
import socket
import subprocess
import sys
import time
from collections.abc import Callable, Generator, Sequence
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, TypeVar

import httpx
from pydantic import BaseModel

from app.contracts import DataClass, Difficulty, LLMClient, LLMTask
from app.explain import ExplainStage
from app.explain.check import hypothesis
from app.explain.nli import CACHE_DIR, chunks, load_nli, pair_tokenizer, pinned_files
from app.explain.nli_remote import HEADER, MAX_CHARS, MAX_PAIRS, RemoteHolder
from app.explain.nli_settings import NliSettings, load_nli_settings

from ..gate import RECORDED
from ..run_baselines import BACKEND, RESULTS_DIR
from .run import evidence_batches

SERVICE_DIR = BACKEND.parent / "nli_service"
SERVICE_OUT = RESULTS_DIR / "citation-service.json"
LIMIT_MB = 450.0
ROUNDS = 5
WORST_RUNS = 4  # the worst input in this many fresh services in a row, each at or under LIMIT_MB
READY_WITHIN_S = 300.0
WORST_WORDS = "the made-up blender's motor kept a steady speed through thick smoothies and crushed ice "
SEARCH_RUN = "gate_smartphone"  # the recorded run whose top products cite the most public quotes (citation-memory.json)

Pair = tuple[str, str]
T = TypeVar("T", bound=BaseModel)


def longest_pairs(batches: Sequence[Sequence[Pair]], n: int = MAX_PAIRS) -> list[Pair]:
    """The `n` longest pairs of all the batches, repeated in turn when there are fewer."""
    pool = sorted({pair for batch in batches for pair in batch}, key=lambda p: (-len(p[0]) - len(p[1]), p))
    if not pool:
        raise SystemExit("the recorded runs gave no pairs to check")
    return [pool[i % len(pool)] for i in range(n)]


def worst_pairs(n: int = MAX_PAIRS) -> list[Pair]:
    """`n` pairs as long as the service takes: made-up words, 2,000 characters a side."""
    text = WORST_WORDS * (MAX_CHARS // len(WORST_WORDS) + 2)
    return [(text[:MAX_CHARS], text[1 : MAX_CHARS + 1])] * n


def recorded_batches(settings: NliSettings) -> list[list[Pair]]:
    """Each recorded product's batch as the check builds it: every chunk of every cited quote, against its sentence."""
    _, tokenizer_path = pinned_files(settings)
    counter = pair_tokenizer(tokenizer_path, None)

    def premises(quote: str) -> list[str]:
        offsets = list(counter.encode(quote, add_special_tokens=False).offsets)
        return chunks(quote, offsets, settings.premise_tokens, settings.premise_overlap)

    return [
        [
            (premise, hypothesis(d.text, facts, d.key))
            for d in drafts
            for quote in d.quotes
            for premise in premises(quote)
        ]
        for _, facts, drafts in evidence_batches()
    ]


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def start_service(port: int, secret: str, cache: Path = CACHE_DIR) -> subprocess.Popen[bytes]:
    """The service in a process of its own, as Render starts it, on this machine only."""
    env = {**os.environ, "NLI_SECRET": secret, "NLI_CACHE_DIR": str(cache), "PYTHONUTF8": "1"}
    command = [sys.executable, "-m", "uvicorn", "service:app", "--host", "127.0.0.1", "--port", str(port)]
    return subprocess.Popen(command, cwd=SERVICE_DIR, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def wait_ready(
    client: httpx.Client,
    url: str,
    within_s: float = READY_WITHIN_S,
    *,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> dict[str, Any]:
    """The service's /health once its model is ready, and how long that took."""
    started = clock()
    while clock() - started < within_s:
        try:
            health = client.get(f"{url}/health", timeout=5.0).json()
        except (httpx.HTTPError, ValueError):
            health = {}
        if health.get("model") == "ready":
            return {**health, "ready_after_s": round(clock() - started, 1)}
        if health.get("model") == "failed":
            raise SystemExit("the service could not load the model (see nli_service's log)")
        sleep(0.5)
    raise SystemExit(f"the service's model was not ready within {within_s:g} s")


def time_batches(
    client: httpx.Client, url: str, secret: str, pairs: Sequence[Pair], rounds: int = ROUNDS, timeout_s: float = 120.0
) -> tuple[list[float], list[float]]:
    """Each round's seconds for the whole batch, and the entailment probabilities of the last round."""
    body = {"pairs": [{"premise": p, "hypothesis": h} for p, h in pairs]}
    seconds: list[float] = []
    found: list[float] = []
    for _ in range(rounds):
        started = time.perf_counter()
        response = client.post(f"{url}/check", json=body, headers={HEADER: secret}, timeout=timeout_s)
        seconds.append(round(time.perf_counter() - started, 3))
        response.raise_for_status()
        answer = response.json()
        index = answer["labels"].index("entailment")
        found = [row[index] for row in answer["probabilities"]]
    return seconds, found


class Remembered:
    """An LLMClient that asks the real one once per prompt and gives the same answer again, so two runs of explain
    can differ only in the check."""

    def __init__(self, inner: LLMClient) -> None:
        self.inner = inner
        self.answers: dict[tuple[str, str], BaseModel] = {}
        self.calls = 0

    def complete(
        self,
        task: LLMTask,
        system: str,
        user: str,
        schema: type[T],
        *,
        data_class: DataClass,
        difficulty: Difficulty,
        search_id: str | None = None,
        max_output_tokens: int = 1024,
    ) -> T:
        key = (system, user)
        if key not in self.answers:
            self.calls += 1
            self.answers[key] = self.inner.complete(
                task,
                system,
                user,
                schema,
                data_class=data_class,
                difficulty=difficulty,
                search_id=search_id,
                max_output_tokens=max_output_tokens,
            )
        found = self.answers[key]
        assert isinstance(found, schema)
        return found


def _explained(result: Any) -> dict[str, Any]:
    report = next((r for r in result.stage_reports if r.stage.value == "explain"), None)
    return {
        "explain_status": None if report is None else report.status.value,
        "explain_ms": None if report is None else report.duration_ms,
        "methods": [e.method for e in result.explanations],
        "sentences": [[(s.text, s.supported) for s in e.sentences] for e in result.explanations],
    }


def one_search(
    folder: Path,
    llm: LLMClient,
    remote: NliSettings,
    local: NliSettings,
    *,
    replay: Callable[..., Any] | None = None,
    holder: RemoteHolder | None = None,
    local_holder: Any = None,
) -> dict[str, Any]:
    """The recorded run with the real explain stage: through the service, then with the model in this process."""
    if replay is None:
        from ..gate import replay as replay_run

        replay = replay_run
    remembered = Remembered(llm)
    via = holder if holder is not None else RemoteHolder(remote)

    def explain_with(settings: NliSettings, nli: Any) -> Callable[[Any], Any]:
        return lambda stages: dataclasses.replace(stages, explain=ExplainStage(remembered, settings=settings, nli=nli))

    started = time.monotonic()
    through_service = _explained(replay(folder, explain_with(remote, via)).result)
    seconds = round(time.monotonic() - started, 1)
    in_process = _explained(replay(folder, explain_with(local, local_holder)).result)
    return {
        "run": folder.name,
        "seconds": seconds,
        "evidence_calls": remembered.calls,
        "through_service": {k: v for k, v in through_service.items() if k != "sentences"},
        "in_process": {k: v for k, v in in_process.items() if k != "sentences"},
        "checked_by_service": through_service["methods"].count("llm_checked"),
        "same_sentences_kept": through_service["sentences"] == in_process["sentences"],
    }


@contextmanager
def running_service(cache: Path = CACHE_DIR) -> Generator[tuple[str, str], None, None]:
    """The service's address and its secret, for the length of the block."""
    port, secret = free_port(), secrets.token_hex(32)
    process = start_service(port, secret, cache)
    try:
        yield f"http://127.0.0.1:{port}", secret
    finally:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()


def measure(llm: LLMClient | None = None) -> dict[str, Any]:
    local = load_nli_settings(env={})
    if not local.pinned:
        raise SystemExit("config/nli.yaml does not pin the model")
    pairs = longest_pairs(recorded_batches(local))
    in_process = load_nli(local).entailment(pairs)
    if llm is None:
        from app.presearch import default_llm

        llm = default_llm()
    with running_service() as (url, secret), httpx.Client() as client:
        loaded = wait_ready(client, url)
        seconds, found = time_batches(client, url, secret, pairs)
        after = client.get(f"{url}/health", timeout=5.0).json()
        remote = load_nli_settings(env={"NLI": "remote", "NLI_URL": url, "NLI_SECRET": secret})
        search = one_search(RECORDED / SEARCH_RUN, llm, remote, local)
        after_search = client.get(f"{url}/health", timeout=5.0).json()
    worst_seconds: list[float] = []
    worst_peaks: list[float] = []
    for _ in range(WORST_RUNS):
        with running_service() as (url, secret), httpx.Client() as client:
            wait_ready(client, url)
            took, _ = time_batches(client, url, secret, worst_pairs(), rounds=1, timeout_s=1800.0)
            worst_seconds += took
            worst_peaks.append(float(client.get(f"{url}/health", timeout=5.0).json().get("peak_mb", 0.0)))
    peak = max(float(h.get("peak_mb", 0.0)) for h in (after, after_search))  # what the backend sends
    worst = max(worst_peaks)
    return {
        "generated": datetime.now(UTC).date().isoformat(),
        "runner": "python -m evals.citation.service (the service on 127.0.0.1, the model from backend/.cache/nli/)",
        "model": {"revision": local.revision, "file": local.model_file},
        "batch": {
            "pairs": len(pairs),
            "distinct": len(set(pairs)),
            "longest_chars": max(len(p) + len(h) for p, h in pairs),
        },
        "ready_after_s": loaded["ready_after_s"],
        "memory_mb": {
            "loaded_peak": loaded.get("peak_mb"),
            "after_batches_peak": after.get("peak_mb"),
            "after_search_peak": after_search.get("peak_mb"),
        },
        "worst_case": {
            "pairs": MAX_PAIRS,
            "chars_each_side": MAX_CHARS,
            "runs": WORST_RUNS,
            "seconds": worst_seconds,
            "peak_mb_each_run": worst_peaks,
            "peak_mb": worst,
            "fits": worst <= LIMIT_MB,
        },
        "peak_mb": peak,
        "limit_mb": LIMIT_MB,
        "fits": peak <= LIMIT_MB and worst <= LIMIT_MB,
        "seconds_per_batch": seconds,
        "same_as_in_process": max(abs(a - b) for a, b in zip(found, in_process, strict=True)),
        "search": search,
    }


def main() -> int:
    record = measure()
    SERVICE_OUT.parent.mkdir(parents=True, exist_ok=True)
    SERVICE_OUT.write_bytes((json.dumps(record, indent=2) + "\n").encode("utf-8"))
    print(json.dumps({k: v for k, v in record.items() if k not in ("runner",)}, indent=2))
    print(f"Written: {SERVICE_OUT.as_posix()}")
    return 0 if record["fits"] else 1


if __name__ == "__main__":
    sys.exit(main())
