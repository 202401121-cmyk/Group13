"""Promotional comment risk's settings (US-36, S6-17): config/promo.yaml.

A file that can't be read gives the defaults with no promotional phrases, so the rules still see links and near-copies,
with one log line (build rule 9).
"""

from __future__ import annotations

import logging
from functools import lru_cache
from pathlib import Path

import yaml  # type: ignore[import-untyped]  # PyYAML ships no type stubs
from pydantic import BaseModel, ConfigDict, Field, ValidationError

log = logging.getLogger(__name__)

CONFIG_DIR = Path(__file__).resolve().parents[2] / "config"
DEFAULT_CONFIG_PATH = CONFIG_DIR / "promo.yaml"


class PromoSettings(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    model_file: str = "promo_risk_model.json"  # in config/
    model_sha256: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")  # set: any other file is refused
    min_weight: float = Field(default=0.1, ge=0.0, le=1.0)
    near_duplicate_at: float = Field(default=0.9, gt=0.0, le=1.0)
    max_comments: int = Field(default=400, ge=1)
    time_share_s: float = Field(default=2.0, gt=0.0, le=10.0)
    promo_phrases: tuple[str, ...] = ()
    # H1 (S6-17 review): the weight's p is moved from the calibration's prevalence to this one; None leaves p as it is.
    weight_prior: float | None = Field(default=0.05, gt=0.0, lt=1.0)
    # H1: a comment longer than the model's training range (its length_p99) gets no promotional weight cut.
    length_guard: bool = True
    # M3: shorter texts are never near-copies of each other (two short recommendations differ in one character).
    near_copy_min_chars: int = Field(default=40, ge=0)
    near_copy_min_words: int = Field(default=8, ge=0)


def load_promo_settings(path: Path | str | None = None) -> PromoSettings:
    return _load(str(path) if path is not None else str(DEFAULT_CONFIG_PATH))


@lru_cache(maxsize=4)
def _load(path: str) -> PromoSettings:
    try:
        values = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
        if not isinstance(values, dict):
            raise ValueError("not a mapping")
        return PromoSettings.model_validate(values)
    except (OSError, ValueError, yaml.YAMLError, ValidationError) as exc:
        log.warning("promo: %s could not be read (%s); the defaults are used", Path(path).name, type(exc).__name__)
        return PromoSettings()
