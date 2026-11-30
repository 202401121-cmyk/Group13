"""The citation check through its own service (US-22, S5-4c, D-93, P-49): NLI=remote.

A host without the memory for the model (staging's 512 MB, P-10) sends the check's pairs to nli_service/, which runs
the same pinned model at full quality. Explain calls it through the one interface the model has
(nli.sentence_probabilities), so nothing else changes.

- **What is sent:** only the pairs explain's check builds (check.py): each cited public quote and an evidence
  sentence with code's numbers taken out (D-91). Never the shopper's request, a criterion's name or Reddit or video
  comment text: those never reach the check at all. The secret goes in the X-NLI-Secret header only.
- **Each call** carries at most MAX_PAIRS pairs and waits at most CALL_TIMEOUT_S seconds in all. The service down,
  slow, refusing or answering in any other shape raises NliUnavailable, and explain falls back exactly as when the
  model is missing: one log line, the 6-word rule (check.py). This module logs nothing itself.
- **A quote is one premise.** A quote is at most 600 characters (Claim.quote) and the service reads 512 tokens, so
  no quote is split here (in-process, only one over `premise_tokens` tokens is, nli.chunks).
- **Waking the service:** a free host sleeps after 15 minutes. Each search builds explain, which calls start(): one
  GET /health in a thread of its own, never waited for, so the service is up again by the time explain runs. One per
  search (S6-9, #182): early research builds the search's stages during the interview and the confirm builds them
  again, so start() sends nothing while a wake is on its way or the service answered one less than WAKE_EVERY_S ago.
  A wake that failed, or that the host answered with anything but 2xx, doesn't count: the next search tries again.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout

import httpx
from pydantic import BaseModel, ConfigDict, ValidationError

from .nli import NliHolder, NliUnavailable, Pair
from .nli_settings import NliSettings

MAX_PAIRS = 16  # the service's own limits (nli_service/service.py): its largest batch stays under 450 MB
MAX_CHARS = 2000
CALL_TIMEOUT_S = 2.0
WAKE_TIMEOUT_S = 60.0  # long enough for a sleeping free host to start; nobody waits for it
# The host sleeps after 15 minutes with no request. An answer this recent means it is up, and stays up for a whole
# search (150 s at most) begun now.
WAKE_EVERY_S = 10 * 60.0
HEADER = "X-NLI-Secret"

_calls = ThreadPoolExecutor(max_workers=4, thread_name_prefix="nli-remote")


class _Answer(BaseModel):
    model_config = ConfigDict(extra="ignore")

    labels: list[str]
    probabilities: list[list[float]]


class RemoteNli:
    """A PairScorer whose model is the citation service's."""

    def __init__(
        self, settings: NliSettings, client: httpx.Client | None = None, *, timeout_s: float = CALL_TIMEOUT_S
    ) -> None:
        self.settings = settings
        self.http = client if client is not None else httpx.Client()
        self.timeout_s = timeout_s

    def premises(self, quote: str) -> list[str]:
        return [quote]

    def entailment(self, pairs: Sequence[Pair]) -> list[float]:
        found: list[float] = []
        for start in range(0, len(pairs), MAX_PAIRS):
            found += self._call(pairs[start : start + MAX_PAIRS])
        return found

    def _call(self, batch: Sequence[Pair]) -> list[float]:
        if any(len(premise) > MAX_CHARS or len(hypothesis) > MAX_CHARS for premise, hypothesis in batch):
            raise NliUnavailable(f"a text is longer than the citation service reads ({MAX_CHARS} characters)")
        body = {"pairs": [{"premise": premise, "hypothesis": hypothesis} for premise, hypothesis in batch]}
        future = _calls.submit(self._post, body)
        try:
            response = future.result(timeout=self.timeout_s)
        except FutureTimeout:
            future.cancel()  # a call still waiting for a worker is never sent after the check has fallen back
            raise NliUnavailable(f"the citation service took longer than {self.timeout_s:g} s") from None
        return self._read(response, len(batch))

    def _post(self, body: dict[str, list[dict[str, str]]]) -> httpx.Response:
        try:
            return self.http.post(
                f"{self.settings.remote_url}/check",
                json=body,
                headers={HEADER: self.settings.remote_secret.get_secret_value()},
                timeout=self.timeout_s,
            )
        except httpx.HTTPError as exc:
            raise NliUnavailable(f"the citation service could not be reached ({type(exc).__name__})") from exc

    def _read(self, response: httpx.Response, count: int) -> list[float]:
        if response.status_code != 200:
            raise NliUnavailable(f"the citation service answered HTTP {response.status_code}")
        try:
            answer = _Answer.model_validate_json(response.content)
        except ValidationError:
            raise NliUnavailable("the citation service's answer was not probabilities per pair") from None
        labels, index = self.settings.labels, self.settings.entailment_index
        if len(answer.labels) != labels or answer.labels[index] != "entailment":
            raise NliUnavailable("the citation service's labels are not the model's")
        rows = answer.probabilities
        if len(rows) != count or any(len(row) != labels or not all(0.0 <= p <= 1.0 for p in row) for row in rows):
            raise NliUnavailable("the citation service's answer was not probabilities per pair")
        return [row[index] for row in rows]


class RemoteHolder(NliHolder):
    """The citation service in place of a model in this process: always ready, and woken once per search."""

    def __init__(
        self,
        settings: NliSettings,
        client: httpx.Client | None = None,
        *,
        wake_timeout_s: float = WAKE_TIMEOUT_S,
        wake_every_s: float = WAKE_EVERY_S,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        super().__init__(settings, clock=clock)
        self.scorer = RemoteNli(settings, client)
        self.wake_timeout_s = wake_timeout_s
        self.wake_every_s = wake_every_s
        self._waking = False
        self._answered_at: float | None = None

    def start(self) -> None:
        """One GET /health, in a thread of its own: fired and forgotten, so a search never waits for it. None while one
        is on its way, or when the service answered one less than `wake_every_s` ago."""
        with self._lock:
            recent = self._answered_at is not None and self._clock() - self._answered_at < self.wake_every_s
            if self._waking or recent:
                return
            self._waking = True
        try:
            threading.Thread(target=self._wake, name="nli-wake", daemon=True).start()
        except Exception:  # no thread to be had: the check itself still runs, or falls back; the next search tries
            with self._lock:
                self._waking = False

    def get(self, timeout: float) -> RemoteNli:
        return self.scorer

    def _wake(self) -> None:
        answered = False
        try:
            response = self.scorer.http.get(f"{self.settings.remote_url}/health", timeout=self.wake_timeout_s)
            answered = response.is_success  # a 502 or 503 from the host while it starts or redeploys is not "up"
        except Exception:  # asleep, down or slow: the check finds out within its own time
            pass
        with self._lock:
            self._waking = False
            if answered:
                self._answered_at = self._clock()
