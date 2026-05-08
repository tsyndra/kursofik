from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path


@dataclass
class DedupStore:
    path: Path

    def __post_init__(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(self.path) as conn:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS sent (fingerprint TEXT PRIMARY KEY, created_at TEXT NOT NULL)"
            )
            conn.commit()

    def seen(self, fingerprint: str) -> bool:
        with sqlite3.connect(self.path) as conn:
            row = conn.execute("SELECT 1 FROM sent WHERE fingerprint = ?", (fingerprint,)).fetchone()
            return row is not None

    def mark(self, fingerprint: str) -> None:
        now = datetime.now(timezone.utc).isoformat()
        with sqlite3.connect(self.path) as conn:
            conn.execute(
                "INSERT OR IGNORE INTO sent (fingerprint, created_at) VALUES (?, ?)",
                (fingerprint, now),
            )
            conn.commit()


def watermark_path(data_dir: Path) -> Path:
    return data_dir / "watermark.json"


def read_watermark(data_dir: Path) -> str | None:
    p = watermark_path(data_dir)
    if not p.is_file():
        return None
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return data.get("last_to_time")
    except (json.JSONDecodeError, OSError):
        return None


def write_watermark(data_dir: Path, last_to_time: str) -> None:
    p = watermark_path(data_dir)
    p.write_text(json.dumps({"last_to_time": last_to_time}, indent=2), encoding="utf-8")


def fingerprint_violation(order_num: int, v_prev_id: str, v_curr_id: str) -> str:
    return f"viol:{order_num}:{v_prev_id}:{v_curr_id}"
