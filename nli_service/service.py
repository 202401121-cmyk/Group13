"""The citation check as a service of its own (US-22, D-93, P-49): the backend's model, on a second free Render host.

    POST /check   at most 16 premise and hypothesis pairs, each text at most 2,000 characters; the model's three
                  probabilities per pair, in the order of `labels`. Needs the X-NLI-Secret header.
    GET  /health  200 while the service runs; says whether the model is ready, and the process's memory.

- **The secret.** Every /check needs X-NLI-Secret equal to NLI_SECRET, compared in constant time, before its body is
  read; wrong or missing gives 401. A secret shorter than MIN_SECRET characters counts as none, so no /check passes.
- **No text is kept.** A premise or hypothesis is scored in memory and dropped: never logged, never stored, never in
  an error. A refused body gets one plain sentence, not what was sent (D-91: the backend sends only public quotes and
  evidence sentences).
- **The model** loads in a thread of its own when the service starts, so /health answers at once (Render's health
  check). Until it is ready, /check gives 503 and the backend falls back. A failed load is tried again after
  RETRY_AFTER_S. One batch is scored at a time, so two requests never hold the memory of two.

Run, from nli_service/:  python model.py  (once: the pinned files)  then  uvicorn service:app --port $PORT
with NLI_SECRET set (and NLI_CACHE_DIR, if the files are not in .model-cache/).
"""

from __future__ import annotations

import hmac
import logging
import os
import threading
import time
from collections.abc import AsyncGenerator, Awaitable, Callable, Mapping
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from memory import memory_mb
from model import LABELS, ModelUnavailable, Scorer, cache_dir_from, load_scorer

log = logging.getLogger("nli_service")

# The most pairs one call may carry: the worst input (pairs of 2,000 characters a side) stayed at or under the free
# host's 450 MB line in four runs in a row at 16 (440.3-442.7 MB, citation-service.json); at 64 one run in four
# reached 452 MB (S5-4c).
MAX_PAIRS = 16
MAX_CHARS = 2000
MAX_BODY_BYTES = MAX_PAIRS * 17_200  # each full pair as JSON, with room for escapes: anything bigger is not a check
MIN_SECRET = 32
HEADER = "X-NLI-Secret"
RETRY_AFTER_S = 600.0


class PairIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    premise: str = Field(min_length=1, max_length=MAX_CHARS)
    hypothesis: str = Field(min_length=1, max_length=MAX_CHARS)


class CheckIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    pairs: list[PairIn] = Field(min_length=1, max_length=MAX_PAIRS)


class CheckOut(BaseModel):
    labels: list[str]
    probabilities: list[list[float]]


class ModelHolder:
    """The one scorer of this process, loaded in the background; after a failure, tried again after RETRY_AFTER_S."""

    def __init__(
        self,
        load: Callable[[], Scorer],
        *,
        retry_after_s: float = RETRY_AFTER_S,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._load_with = load
        self._retry_after_s = retry_after_s
        self._clock = clock
        self._lock = threading.Lock()
        self.scoring = threading.Lock()  # one batch at a time
        self._scorer: Scorer | None = None
        self._loading = False
        self._reason = "the model has not started loading"
        self._failed_at: float | None = None

    @property
    def state(self) -> str:
        with self._lock:
            if self._scorer is not None:
                return "ready"
            return "loading" if self._loading else "failed" if self._failed_at is not None else "not started"

    def start(self) -> None:
        with self._lock:
            if self._scorer is not None or self._loading:
                return
            if self._failed_at is not None and self._clock() - self._failed_at < self._retry_after_s:
                return
            self._loading = True
        threading.Thread(target=self._load, name="nli-load", daemon=True).start()

    def get(self) -> Scorer:
        self.start()
        with self._lock:
            if self._scorer is not None:
                return self._scorer
            raise ModelUnavailable("the model is still loading" if self._loading else self._reason)

    def _load(self) -> None:
        started = time.monotonic()
        scorer: Scorer | None = None
        try:
            scorer = self._load_with()
            reason = ""
        except ModelUnavailable as exc:
            reason = str(exc)
        except Exception as exc:  # a library's bug must not stop the service
            reason = f"the model could not be loaded ({type(exc).__name__})"
        with self._lock:
            self._scorer, self._loading = scorer, False
            self._reason = reason or self._reason
            self._failed_at = None if scorer is not None else self._clock()
        if scorer is not None:
            log.info("nli: the model is ready (%.1f s)", time.monotonic() - started)
        else:
            log.warning("nli: the model is not available: %s", reason)


def secret_from(env: Mapping[str, str]) -> str:
    """NLI_SECRET, or "" (no /check passes) when it is unset or shorter than MIN_SECRET."""
    secret = env.get("NLI_SECRET", "").strip()
    if len(secret) < MIN_SECRET:
        log.warning("nli: NLI_SECRET is unset or shorter than %d characters; every /check is refused", MIN_SECRET)
        return ""
    return secret


def default_load(env: Mapping[str, str]) -> Callable[[], Scorer]:
    cache = cache_dir_from(env)
    return lambda: load_scorer(cache)


def create_app(
    *, env: Mapping[str, str] | None = None, load: Callable[[], Scorer] | None = None, holder: ModelHolder | None = None
) -> FastAPI:
    values = os.environ if env is None else env
    secret = secret_from(values)
    model = holder if holder is not None else ModelHolder(load if load is not None else default_load(values))

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncGenerator[None, None]:
        model.start()  # the load overlaps the first requests; /health answers at once
        yield

    app = FastAPI(title="ShopSense citation check", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    app.state.model = model

    @app.middleware("http")
    async def guard(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        if request.url.path != "/check":
            return await call_next(request)
        given = request.headers.get(HEADER, "")
        if not secret or not hmac.compare_digest(given.encode("utf-8"), secret.encode("utf-8")):
            return JSONResponse(status_code=401, content={"detail": f"A valid {HEADER} header is needed."})
        length = request.headers.get("content-length", "")
        if not length:  # a body sent in chunks would be read whole before any limit applied
            return JSONResponse(status_code=411, content={"detail": "A Content-Length header is needed."})
        if not length.isdigit() or int(length) > MAX_BODY_BYTES:
            return JSONResponse(status_code=413, content={"detail": "The body is too large."})
        return await call_next(request)

    @app.exception_handler(RequestValidationError)
    async def refused(_: Request, __: RequestValidationError) -> JSONResponse:
        return JSONResponse(  # never what was sent: it would echo a quote back
            status_code=422,
            content={
                "detail": f"Send 1 to {MAX_PAIRS} pairs, each premise and hypothesis 1 to {MAX_CHARS} characters."
            },
        )

    @app.get("/health")
    def health() -> dict[str, object]:
        model.start()
        return {"status": "ok", "model": model.state, **memory_mb()}

    @app.post("/check", response_model=CheckOut)
    def check(body: CheckIn) -> CheckOut | JSONResponse:
        try:
            scorer = model.get()
        except ModelUnavailable as exc:
            return JSONResponse(status_code=503, content={"detail": str(exc)})
        try:
            with model.scoring:
                found = scorer.probabilities([(p.premise, p.hypothesis) for p in body.pairs])
        except Exception as exc:  # the type only: an error never carries a text
            log.warning("nli: a check failed (%s)", type(exc).__name__)
            return JSONResponse(status_code=500, content={"detail": "The check failed."})
        return CheckOut(labels=list(LABELS[: scorer.pinned.labels]), probabilities=found)

    return app


app = create_app()
