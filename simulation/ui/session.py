"""Persist TUI session choices (optimum / manually chosen M) across menu actions."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

Source = Literal["manual", "from_m_sweep"]

_SESSION_PATH = Path(__file__).resolve().parents[1] / "outputs" / ".session.json"


def session_path() -> Path:
    return _SESSION_PATH


def load_session() -> dict[str, Any]:
    path = session_path()
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeError):
        return {}
    return data if isinstance(data, dict) else {}


def get_chosen_m() -> int | None:
    data = load_session()
    raw = data.get("chosen_m")
    if raw is None:
        return None
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return None
    return value if value >= 1 else None


def save_chosen_m(
    m: int,
    source: Source,
    *,
    sweep_dir: Path | str | None = None,
    extra: dict[str, Any] | None = None,
) -> Path:
    if int(m) < 1:
        raise ValueError(f"chosen_m must be >= 1, got {m}")
    payload: dict[str, Any] = {
        **load_session(),
        "chosen_m": int(m),
        "source": source,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    if sweep_dir is not None:
        payload["sweep_dir"] = str(sweep_dir)
    if extra:
        payload.update(extra)
    path = session_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return path
