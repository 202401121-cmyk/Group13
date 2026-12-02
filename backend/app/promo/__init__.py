"""Promotional comment risk (US-36, S6-17): community comments that look promotional or copied count for less."""

from .risk import LABEL, Verdict, score_comments, weigh_claims, weight_for

__all__ = ["LABEL", "Verdict", "score_comments", "weigh_claims", "weight_for"]
