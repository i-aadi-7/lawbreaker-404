"""Persistent local save data for Campaign, Impossible Mode, Heatmap, and Settings."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
import json
import os
from pathlib import Path
import sys


def default_save_path() -> Path:
    """Uses %LOCALAPPDATA%/Lawbreaker404 when frozen as .exe, or repo root in dev."""
    if getattr(sys, "frozen", False):
        base = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Lawbreaker404"
        return base / "save_stats.json"
    return Path(__file__).resolve().parents[2] / "save_stats.json"


@dataclass
class LevelRecord:
    cleared: bool = False
    best_time: float | None = None
    fewest_deaths: int | None = None


@dataclass
class SaveData:
    highest_unlocked: int = 0
    last_level: int = 0
    total_deaths: int = 0
    campaign_time: float = 0.0
    muted: bool = False
    music_volume: float = 0.75
    sfx_volume: float = 1.0
    shake_scale: float = 1.0
    fullscreen: bool = False
    show_ghost: bool = True
    jump_with_up: bool = False
    game_speed: float = 1.0
    extra_air_dash: bool = False
    levels: dict[str, LevelRecord] = field(default_factory=dict)

    # Impossible Mode state
    impossible_highest: int = 0
    impossible_last_level: int = 0
    impossible_deaths: int = 0
    impossible_time: float = 0.0
    impossible_levels: dict[str, LevelRecord] = field(default_factory=dict)
    death_heatmap: dict[str, list[list[float]]] = field(default_factory=dict)

    save_path: Path = field(default_factory=default_save_path, repr=False, compare=False)

    @classmethod
    def _parse_records(cls, raw_dict: dict) -> dict[str, LevelRecord]:
        return {
            k: LevelRecord(
                cleared=bool(v.get("cleared", False)),
                best_time=v.get("best_time"),
                fewest_deaths=v.get("fewest_deaths"),
            )
            for k, v in raw_dict.items()
        }

    @classmethod
    def load(cls, save_path: Path | None = None) -> SaveData:
        path = save_path or default_save_path()
        if not path.exists():
            return cls(save_path=path)
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            highest = max(0, int(raw.get("highest_unlocked", 0)))
            last_lvl = max(0, int(raw.get("last_level", highest)))
            imp_highest = max(0, int(raw.get("impossible_highest", 0)))
            imp_last = max(0, int(raw.get("impossible_last_level", imp_highest)))
            raw_heat = raw.get("death_heatmap", {})
            heatmap = {
                str(k): [[float(pt[0]), float(pt[1])] for pt in pts[-250:] if len(pt) >= 2]
                for k, pts in raw_heat.items()
                if isinstance(pts, list)
            }
            return cls(
                highest_unlocked=highest,
                last_level=last_lvl,
                total_deaths=max(0, int(raw.get("total_deaths", 0))),
                campaign_time=max(0.0, float(raw.get("campaign_time", 0.0))),
                muted=bool(raw.get("muted", False)),
                music_volume=max(0.0, min(1.0, float(raw.get("music_volume", 0.75)))),
                sfx_volume=max(0.0, min(1.0, float(raw.get("sfx_volume", 1.0)))),
                shake_scale=max(0.0, min(1.0, float(raw.get("shake_scale", 1.0)))),
                fullscreen=bool(raw.get("fullscreen", False)),
                show_ghost=bool(raw.get("show_ghost", True)),
                jump_with_up=bool(raw.get("jump_with_up", False)),
                game_speed=max(0.6, min(1.0, round(float(raw.get("game_speed", 1.0)), 2))),
                extra_air_dash=bool(raw.get("extra_air_dash", False)),
                levels=cls._parse_records(raw.get("levels", {})),
                impossible_highest=imp_highest,
                impossible_last_level=imp_last,
                impossible_deaths=max(0, int(raw.get("impossible_deaths", 0))),
                impossible_time=max(0.0, float(raw.get("impossible_time", 0.0))),
                impossible_levels=cls._parse_records(raw.get("impossible_levels", {})),
                death_heatmap=heatmap,
                save_path=path,
            )
        except (OSError, ValueError, TypeError):
            return cls(save_path=path)

    def save(self) -> None:
        payload = {
            "highest_unlocked": self.highest_unlocked,
            "last_level": self.last_level,
            "total_deaths": self.total_deaths,
            "campaign_time": round(self.campaign_time, 3),
            "muted": self.muted,
            "music_volume": round(self.music_volume, 2),
            "sfx_volume": round(self.sfx_volume, 2),
            "shake_scale": round(self.shake_scale, 2),
            "fullscreen": self.fullscreen,
            "show_ghost": self.show_ghost,
            "jump_with_up": self.jump_with_up,
            "game_speed": round(self.game_speed, 2),
            "extra_air_dash": self.extra_air_dash,
            "levels": {k: asdict(v) for k, v in self.levels.items()},
            "impossible_highest": self.impossible_highest,
            "impossible_last_level": self.impossible_last_level,
            "impossible_deaths": self.impossible_deaths,
            "impossible_time": round(self.impossible_time, 3),
            "impossible_levels": {k: asdict(v) for k, v in self.impossible_levels.items()},
            "death_heatmap": self.death_heatmap,
        }
        tmp_path = self.save_path.with_suffix(".tmp")
        try:
            self.save_path.parent.mkdir(parents=True, exist_ok=True)
            tmp_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
            os.replace(tmp_path, self.save_path)
        except OSError:
            pass

    def record_heatmap_death(self, level_idx: int, x: float, y: float) -> None:
        key = str(level_idx)
        pts = self.death_heatmap.setdefault(key, [])
        pts.append([round(x, 1), round(y, 1)])
        if len(pts) > 250:
            del pts[:-250]

    def record_clear(
        self,
        level_idx: int,
        level_time: float,
        level_deaths: int,
        total_levels: int,
        campaign_time: float,
        impossible: bool = False,
    ) -> None:
        key = str(level_idx)
        table = self.impossible_levels if impossible else self.levels
        rec = table.get(key, LevelRecord())
        rec.cleared = True
        if rec.best_time is None or level_time < rec.best_time:
            rec.best_time = round(level_time, 3)
        if rec.fewest_deaths is None or level_deaths < rec.fewest_deaths:
            rec.fewest_deaths = level_deaths
        table[key] = rec

        if impossible:
            if level_idx + 1 < total_levels:
                self.impossible_highest = max(self.impossible_highest, level_idx + 1)
                self.impossible_last_level = level_idx + 1
            else:
                self.impossible_last_level = level_idx
            self.impossible_time = campaign_time
        else:
            if level_idx + 1 < total_levels:
                self.highest_unlocked = max(self.highest_unlocked, level_idx + 1)
                self.last_level = level_idx + 1
            else:
                self.last_level = level_idx
            self.campaign_time = campaign_time
        self.save()
