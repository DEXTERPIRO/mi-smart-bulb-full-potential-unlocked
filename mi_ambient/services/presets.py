"""SQLite-backed lighting presets with 8 built-in defaults (create, rename, delete)."""

from __future__ import annotations

from contextlib import closing
from dataclasses import dataclass
import os
from pathlib import Path
import sqlite3

from mi_ambient.device.types import TESTED_LIMITS, clamp_rgb, rgb_to_hex


def default_db_path() -> Path:
    base = os.environ.get("APPDATA") or str(Path.home())
    return Path(base) / "MiAmbient" / "mi_ambient.db"


@dataclass(frozen=True)
class Preset:
    id: int
    name: str
    mode: str  # "ct" | "rgb"
    brightness: int
    color_temp: int
    rgb: tuple[int, int, int]

    @property
    def hex_color(self) -> str:
        return rgb_to_hex(self.rgb)


DEFAULT_PRESETS: tuple[tuple[str, str, int, int, int, int, int], ...] = (
    ("Focus Daylight", "ct", 100, 5500, 255, 250, 240),
    ("Warm Relax", "ct", 55, 2700, 255, 200, 140),
    ("Reading", "ct", 85, 4000, 255, 236, 200),
    ("Night Light", "ct", 10, 1700, 255, 130, 50),
    ("Sunset Glow", "rgb", 65, 2700, 255, 107, 53),
    ("Ocean Calm", "rgb", 55, 5000, 30, 136, 229),
    ("Movie Night", "rgb", 20, 2700, 74, 20, 140),
    ("Forest", "rgb", 60, 4000, 46, 125, 50),
)


class PresetStore:
    """Thread-safe SQLite preset repository (creates fresh connection per call)."""

    def __init__(self, db_path: Path | None = None) -> None:
        self._db_path = db_path or default_db_path()
        self._init_db()

    @property
    def db_path(self) -> Path:
        return self._db_path

    def _connect(self) -> sqlite3.Connection:
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self._db_path))
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with closing(self._connect()) as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS presets (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL UNIQUE,
                    mode TEXT NOT NULL CHECK (mode IN ('ct', 'rgb')),
                    brightness INTEGER NOT NULL,
                    color_temp INTEGER NOT NULL,
                    r INTEGER NOT NULL,
                    g INTEGER NOT NULL,
                    b INTEGER NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS meta (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                )
                """
            )
            seeded = conn.execute("SELECT value FROM meta WHERE key = 'defaults_seeded'").fetchone()
            if seeded is None:
                count = conn.execute("SELECT COUNT(*) FROM presets").fetchone()[0]
                if count == 0:
                    conn.executemany(
                        """
                        INSERT INTO presets (name, mode, brightness, color_temp, r, g, b)
                        VALUES (?, ?, ?, ?, ?, ?, ?)
                        """,
                        DEFAULT_PRESETS,
                    )
                conn.execute(
                    "INSERT OR REPLACE INTO meta (key, value) VALUES ('defaults_seeded', '1')"
                )
            conn.commit()

    def _row_to_preset(self, row: sqlite3.Row) -> Preset:
        return Preset(
            id=int(row["id"]),
            name=str(row["name"]),
            mode=str(row["mode"]),
            brightness=int(row["brightness"]),
            color_temp=int(row["color_temp"]),
            rgb=(int(row["r"]), int(row["g"]), int(row["b"])),
        )

    def list_presets(self) -> list[Preset]:
        with closing(self._connect()) as conn:
            rows = conn.execute("SELECT * FROM presets ORDER BY id ASC").fetchall()
            return [self._row_to_preset(r) for r in rows]

    def create_preset(
        self,
        name: str,
        mode: str,
        brightness: int,
        color_temp: int,
        rgb: tuple[int, int, int],
    ) -> Preset:
        cleaned = name.strip()
        if not cleaned:
            raise ValueError("Preset name cannot be empty.")
        if mode not in ("ct", "rgb"):
            raise ValueError("Preset mode must be 'ct' or 'rgb'.")
        bri = max(TESTED_LIMITS.min_brightness, min(TESTED_LIMITS.max_brightness, int(brightness)))
        ct = max(TESTED_LIMITS.min_color_temp, min(TESTED_LIMITS.max_color_temp, int(color_temp)))
        r, g, b = clamp_rgb(rgb)

        try:
            with closing(self._connect()) as conn:
                cur = conn.execute(
                    """
                    INSERT INTO presets (name, mode, brightness, color_temp, r, g, b)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (cleaned, mode, bri, ct, r, g, b),
                )
                preset_id = int(cur.lastrowid)
                conn.commit()
        except sqlite3.IntegrityError as exc:
            raise ValueError(f"A preset named {cleaned!r} already exists.") from exc

        return Preset(id=preset_id, name=cleaned, mode=mode, brightness=bri, color_temp=ct, rgb=(r, g, b))

    def rename_preset(self, preset_id: int, new_name: str) -> None:
        cleaned = new_name.strip()
        if not cleaned:
            raise ValueError("Preset name cannot be empty.")
        try:
            with closing(self._connect()) as conn:
                cur = conn.execute(
                    "UPDATE presets SET name = ? WHERE id = ?",
                    (cleaned, int(preset_id)),
                )
                conn.commit()
                if cur.rowcount == 0:
                    raise ValueError("Preset not found.")
        except sqlite3.IntegrityError as exc:
            raise ValueError(f"A preset named {cleaned!r} already exists.") from exc

    def delete_preset(self, preset_id: int) -> None:
        with closing(self._connect()) as conn:
            cur = conn.execute("DELETE FROM presets WHERE id = ?", (int(preset_id),))
            conn.commit()
            if cur.rowcount == 0:
                raise ValueError("Preset not found.")
