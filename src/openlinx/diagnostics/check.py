"""Define the measured result shared by Doctor checks."""

from dataclasses import dataclass
from typing import Literal

from openlinx.naming import PACKAGE_NAME

type CheckStatus = Literal["ok", "warn", "fail"]

REINSTALL_HINT = f"uv tool install --python 3.14 --reinstall {PACKAGE_NAME}"


@dataclass(frozen=True, kw_only=True)
class Check:
    id: str
    status: CheckStatus
    message: str
    hint: str | None
    details: dict[str, object]
