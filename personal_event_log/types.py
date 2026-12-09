"""Public literal type aliases of the Personal Event Log contract (§4)."""

from typing import Literal

Actor = Literal["user", "agent", "unknown"]
Basis = Literal["measured", "declared"]
Category = Literal["development", "review", "automation", "other"]

__all__ = ["Actor", "Basis", "Category"]
