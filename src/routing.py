"""Deterministic routing: which regulator supervises the firm in the scenario?

First rule of the "certain pool": the compliance officer's first question is "who
licensed this firm". We answer it with explicit keyword rules (auditable, testable)
instead of asking an LLM, and return None when the scenario does not say.
"""

from __future__ import annotations

# Order matters: an explicit regulator name beats an inferred business type.
_RULES: list[tuple[str, tuple[str, ...]]] = [
    ("SFC", ("证监会", "SFC", "持牌法团", "licensed corporation")),
    ("HKMA", ("金管局", "HKMA", "认可机构", "authorized institution", "银行")),
    ("SFC", ("券商", "资管", "资产管理", "基金经理", "broker", "asset manager")),
]


def detect_firm_regulator(scenario: str) -> str | None:
    """Return "SFC" / "HKMA" for the firm being screened, or None if not stated."""
    text = scenario.lower()
    for regulator, keywords in _RULES:
        if any(k.lower() in text for k in keywords):
            return regulator
    return None


def regulator_weights(firm_regulator: str | None, mode: str) -> dict[str, float]:
    """Score multipliers per document regulator.

    mode "hard": other banking/securities regulators' documents are removed (weight 0).
    mode "soft": they are down-weighted (0.3) but can still surface, e.g. HKMA rules
    that apply conditionally when a bank is the distributor.
    Public / cross-border material is never down-weighted.
    """
    if firm_regulator is None or mode == "none":
        return {}
    other = {"SFC": "HKMA", "HKMA": "SFC"}[firm_regulator]
    return {other: 0.0 if mode == "hard" else 0.3}
