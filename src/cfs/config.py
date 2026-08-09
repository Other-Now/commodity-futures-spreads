"""Configuration objects for roll rules and price adjustment.

These are plain dataclasses so they serialise cleanly and are easy to
construct from a CLI, a YAML file, or a notebook.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

RollMethod = Literal["calendar", "oi"]
AdjustMethod = Literal["none", "difference", "ratio"]


@dataclass(frozen=True)
class RollConfig:
    """How to roll from the front contract to the next.

    Parameters
    ----------
    method:
        ``"calendar"`` rolls a fixed number of calendar days before the
        front contract's expiry. ``"oi"`` rolls when the second month's
        open interest overtakes the front month's (open-interest
        crossover) — the rule that matches how liquidity actually
        migrates down the curve.
    offset_days:
        Only used by ``"calendar"``. Roll once the front contract has
        ``<= offset_days`` days left to expiry.
    min_oi_ratio:
        Only used by ``"oi"``. The second month's OI must exceed the
        front's by at least this factor before rolling (``1.0`` = a
        plain crossover). A small buffer avoids whipsawing on days when
        the two contracts have near-equal OI.
    """

    method: RollMethod = "calendar"
    offset_days: int = 5
    min_oi_ratio: float = 1.0

    def __post_init__(self) -> None:
        if self.method not in ("calendar", "oi"):
            raise ValueError(f"unknown roll method: {self.method!r}")
        if self.offset_days < 0:
            raise ValueError("offset_days must be >= 0")
        if self.min_oi_ratio <= 0:
            raise ValueError("min_oi_ratio must be > 0")


@dataclass(frozen=True)
class AdjustConfig:
    """How to remove the price gap at each roll.

    ``"difference"`` (Panama / back-adjustment) subtracts the seam gap
    from all prior history, keeping absolute price *changes* honest — use
    it for spreads and anything additive. ``"ratio"`` scales prior
    history, keeping percentage *returns* honest — use it for
    return-series and vol estimates. ``"none"`` stitches the raw active
    contract with visible jumps at each roll.
    """

    method: AdjustMethod = "difference"

    def __post_init__(self) -> None:
        if self.method not in ("none", "difference", "ratio"):
            raise ValueError(f"unknown adjust method: {self.method!r}")
