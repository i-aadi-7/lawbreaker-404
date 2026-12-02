"""Main game loop: 240Hz simulation, Campaign/Impossible/Sandbox, Ragebait Traps, Mouse UI, and GPU pipeline."""

from __future__ import annotations

from dataclasses import dataclass
import ctypes
from ctypes import wintypes
import math
from pathlib import Path
import random
import sys
import time

import numpy as np
import pygame

from break_physics import __version__, resource_path
from break_physics.audio import SoundBank
from break_physics.boss import CompilerBoss
from break_physics.levels import ImpossibleOverlay, LevelDef, build_impossible_overlays, build_levels
from break_physics.particles import (
    GPUParticleSystem,
    KIND_PERSISTENT_CORPSE,
    KIND_SPARK,
    MAX_PARTICLES,
)
from break_physics.physics_traps import PhysicsWorld
from break_physics.player import Player, PlayerInput
from break_physics.renderer import GLRenderer
from break_physics.save_data import SaveData
from break_physics.updater import UpdateManager


WIDTH = 1280
HEIGHT = 720
SIM_DT = 1.0 / 240.0
PARTICLE_DT = 1.0 / 120.0

DEATH_MILESTONES = {
    5: "DEATH #5: TRUST NOTHING.",
    10: "DEATH #10: HAVE YOU TRIED JUMPING?",
    25: "DEATH #25: GRAVITY SENDS ITS REGARDS.",
    50: "DEATH #50: CERTIFIED CORPSE ARCHITECT.",
    100: "DEATH #100: PYTHON REFUSES TO CRASH.",
}


@dataclass
class RuntimePlatform:
    x: float
    y: float
    w: float
    h: float
    orig_x: float
    orig_y: float
    kind: str
    color: tuple[float, float, float, float]
    move_dx: float = 0.0
    move_dy: float = 0.0
    speed: float = 1.0
    delay: float = 0.14
    triggered: bool = False
    timer: float = 0.0
    broken: bool = False
    phase: float = 0.0
    dx: float = 0.0
    dy: float = 0.0
    bounce_count: int = 0


class _WindowsStickyKeysGuard:
    """Suppresses Windows Sticky Keys 5x-Shift popup while focused, restoring exact OS state on unfocus/exit."""

    SPI_GETSTICKYKEYS = 0x003A
    SPI_SETSTICKYKEYS = 0x003B
    SKF_STICKYKEYSON = 0x00000001
    SKF_HOTKEYACTIVE = 0x00000004
    SKF_CONFIRMHOTKEY = 0x00000008

    class _STICKYKEYS(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.UINT), ("dwFlags", wintypes.DWORD)]

    def __init__(self) -> None:
        self._active = False
        self._orig_flags = 0
        if sys.platform != "win32":
            return
        try:
            sk = self._STICKYKEYS(cbSize=ctypes.sizeof(self._STICKYKEYS))
            ok = ctypes.windll.user32.SystemParametersInfoW(self.SPI_GETSTICKYKEYS, sk.cbSize, ctypes.byref(sk), 0)
            if ok and (sk.dwFlags & self.SKF_STICKYKEYSON) == 0:
                self._orig_flags = sk.dwFlags
                self._active = True
        except Exception:
            self._active = False

    def suppress(self) -> None:
        if not self._active:
            return
        try:
            sk = self._STICKYKEYS(
                cbSize=ctypes.sizeof(self._STICKYKEYS),
                dwFlags=self._orig_flags & ~(self.SKF_HOTKEYACTIVE | self.SKF_CONFIRMHOTKEY),
            )
            ctypes.windll.user32.SystemParametersInfoW(self.SPI_SETSTICKYKEYS, sk.cbSize, ctypes.byref(sk), 0)
        except Exception:
            pass

    def restore(self) -> None:
        if not self._active:
            return
        try:
            sk = self._STICKYKEYS(cbSize=ctypes.sizeof(self._STICKYKEYS), dwFlags=self._orig_flags)
            ctypes.windll.user32.SystemParametersInfoW(self.SPI_SETSTICKYKEYS, sk.cbSize, ctypes.byref(sk), 0)
        except Exception:
            pass


class BreakPhysicsGame:
    """Orchestrates 240Hz player controls, GPU particles/shadows, Impossible ragebait, Boss, and UI."""

    def __init__(self, save_path: Path | None = None) -> None:
        if sys.platform == "win32":
            try:
                ctypes.windll.user32.SetProcessDPIAware()
            except Exception:
                pass
        pygame.init()
        pygame.display.gl_set_attribute(pygame.GL_CONTEXT_MAJOR_VERSION, 4)
        pygame.display.gl_set_attribute(pygame.GL_CONTEXT_MINOR_VERSION, 3)
        pygame.display.gl_set_attribute(pygame.GL_CONTEXT_PROFILE_MASK, pygame.GL_CONTEXT_PROFILE_CORE)
        pygame.display.gl_set_attribute(pygame.GL_DOUBLEBUFFER, 1)

        icon_file = resource_path("assets/icon.png")
        if icon_file.exists():
            try:
                pygame.display.set_icon(pygame.image.load(str(icon_file)))
            except Exception:
                pass

        try:
            self.screen = pygame.display.set_mode((WIDTH, HEIGHT), pygame.OPENGL | pygame.DOUBLEBUF)
        except pygame.error as exc:
            raise RuntimeError(
                "Could not initialize an OpenGL 4.3+ window.\n"
                "LAWBREAKER // 404 requires a GPU with OpenGL 4.3+ compute shader support.\n"
                "Please update your NVIDIA/AMD/Intel graphics driver.\n\n"
                f"Details: {exc}"
            ) from exc
        pygame.display.set_caption(f"LAWBREAKER // 404 v{__version__} — Physics-Breaking Rage Platformer")

        self.window = None
        self.home_win_pos: tuple[int, int] | None = None
        self._sticky_guard = _WindowsStickyKeysGuard()
        try:
            self.window = pygame.Window.from_display_module()
            self.home_win_pos = tuple(self.window.position)
        except Exception:
            self.window = None

        self.joysticks: list[pygame.joystick.JoystickType] = []
        try:
            pygame.joystick.init()
            for jid in range(pygame.joystick.get_count()):
                js = pygame.joystick.Joystick(jid)
                js.init()
                self.joysticks.append(js)
        except pygame.error:
            pass

        self.clock = pygame.time.Clock()
        self.renderer = GLRenderer(WIDTH, HEIGHT)
        self.particles = GPUParticleSystem(self.renderer.ctx, MAX_PARTICLES)
        self.physics = PhysicsWorld()
        self.save_data = SaveData.load(save_path)
        self.audio = SoundBank(
            muted=self.save_data.muted,
            music_volume=self.save_data.music_volume,
            sfx_volume=self.save_data.sfx_volume,
        )
        self.audio.start_music()

        self.hud_surface = pygame.Surface((WIDTH, HEIGHT), pygame.SRCALPHA)
        self.font_hero = pygame.font.SysFont("consolas", 52, bold=True)
        self.font_title = pygame.font.SysFont("consolas", 24, bold=True)
        self.font_sub = pygame.font.SysFont("consolas", 15)
        self.font_hud = pygame.font.SysFont("consolas", 16, bold=True)
        self.font_banner = pygame.font.SysFont("consolas", 34, bold=True)
        self.font_block = pygame.font.SysFont("consolas", 17, bold=True)
        self.font_proj = pygame.font.SysFont("consolas", 13, bold=True)

        self.levels: list[LevelDef] = build_levels()
        self.impossible_overlays: dict[int, ImpossibleOverlay] = build_impossible_overlays()

        self.mode = "title"  # "title" | "level_select" | "settings" | "playing" | "paused" | "victory"
        self.menu_cursor = 0
        self.pause_cursor = 0
        self._settings_return_mode = "title"
        self.level_select_cursor = min(self.save_data.last_level, len(self.levels) - 1)
        self.level_select_impossible = False
        self.settings_cursor = 0
        self._menu_hitboxes: list[tuple[pygame.Rect, int]] = []
        self._update_hitboxes: list[tuple[pygame.Rect, str]] = []
        self.updater = UpdateManager()
        self.updater.start_check_async(manual=False)

        self.impossible_mode = False
        self.sandbox_mode = False
        self.fake_easy_mode = self.save_data.fake_easy_mode

        self.level_idx = min(self.save_data.last_level, len(self.levels) - 1)
        self.deaths = self.save_data.total_deaths
        self.run_deaths = 0
        self.level_deaths = 0
        self.level_time = 0.0
        self.total_time = self.save_data.campaign_time

        self.show_telemetry = False
        self.show_ghost = self.save_data.show_ghost
        self.show_heatmap = False
        self.jump_with_up = self.save_data.jump_with_up
        self.shake_scale = self.save_data.shake_scale
        self.fullscreen = self.save_data.fullscreen
        self._win_shake_accum = 0.0
        self._crush_sync_accum = 0.0
        self._last_horiz_dir = 1
        self._last_vert_dir = -1

        self.rage_level = 0.0
        self._recent_death_times: list[float] = []
        self._rage_steam_cd = 0.0
        self._quit_dodged = False
        self._quit_dodge_offset = 0

        if self.fullscreen:
            self._apply_fullscreen(True)

        self.platforms: list[RuntimePlatform] = []
        self.hud_triggered: list[bool] = []
        self.mimic_triggered = False
        self.rewind_timer = 0.0
        self.scrambled_active = False
        self.fake_crash_triggered = False
        self.fake_crash_timer = 0.0

        # Impossible Mode runtime trap state
        self.active_goal: tuple[float, float, float, float] = (1140.0, 410.0, 42.0, 56.0)
        self.goal_shy_moved = False
        self.fake_cp_triggered = False
        self.fake_cp_timer = 0.0
        self.fake_cp_spike_dropped = False
        self.mirror_active = False
        self.mirror_blend = 0.0
        self._vortex_pulse_cd = 0.0

        self.boss = CompilerBoss()
        self.player = Player(80.0, 520.0)
        self.respawn_timer = 0.0
        self.hitstop_timer = 0.0
        self.shake_mag = 0.0
        self.glitch_mag = 0.0
        self.warp_pulse = 0.0
        self.tilt_rad = 0.0
        self.target_tilt_rad = 0.0

        self.prev_ghost: list[tuple[float, float]] = []
        self.curr_ghost: list[tuple[float, float]] = []
        self.ghost_frame_idx = 0

        self.toast_text = ""
        self.toast_timer = 0.0
        self._rng = random.Random(404)
        self._load_level(0, clear_corpses=True)

    def _current_overlay(self) -> ImpossibleOverlay | None:
        if not self.impossible_mode:
            return None
        return self.impossible_overlays.get(self.level_idx)

    def _apply_fullscreen(self, enable: bool) -> None:
        self.fullscreen = enable
        if self.window is None:
            return
        try:
            if enable:
                self.window.set_fullscreen(desktop=True)
            else:
                self.window.set_windowed()
                self._restore_window_pos()
        except Exception:
            pass

    def _restore_window_pos(self) -> None:
        self._sticky_guard.restore()
        if not self.fullscreen and self.window is not None and self.home_win_pos is not None:
            try:
                self.window.position = self.home_win_pos
            except Exception:
                pass

    def _to_hud_coords(self, pos: tuple[int, int]) -> tuple[int, int]:
        try:
            ww, wh = pygame.display.get_window_size()
            if ww > 0 and wh > 0:
                return (int(pos[0] * WIDTH / ww), int(pos[1] * HEIGHT / wh))
        except pygame.error:
            pass
        return pos

    def _compute_rank(self, lvl: LevelDef) -> str:
        if self.level_time <= lvl.par_time and self.level_deaths == 0:
            return "S"
        if self.level_time <= lvl.par_time * 1.6 and self.level_deaths <= lvl.par_deaths:
            return "A"
        if self.level_deaths <= lvl.par_deaths * 2 + 2:
            return "B"
        return "C"

    def _load_level(self, idx: int, clear_corpses: bool = False) -> None:
        self._restore_window_pos()
        self.level_idx = idx % len(self.levels)
        lvl = self.levels[self.level_idx]
        overlay = self._current_overlay()

        if clear_corpses:
            self.particles.clear_all()
            self.prev_ghost = []
            self.level_deaths = 0
            self.level_time = 0.0
        else:
            self.particles.clear_transient_only()
            if len(self.curr_ghost) > 10:
                self.prev_ghost = self.curr_ghost

        self.curr_ghost = []
        self.ghost_frame_idx = 0
        self._crush_sync_accum = 0.0

        self.platforms = [
            RuntimePlatform(
                x=p.x,
                y=p.y,
                w=p.w,
                h=p.h,
                orig_x=p.x,
                orig_y=p.y,
                kind=p.kind,
                color=p.color,
                move_dx=p.move_dx,
                move_dy=p.move_dy,
                speed=p.speed,
                delay=p.delay,
            )
            for p in lvl.platforms
        ]
        if overlay is not None:
            for tidx in overlay.trampoline_platform_indices:
                if 0 <= tidx < len(self.platforms):
                    self.platforms[tidx].kind = "trampoline_bait"

        self.hud_triggered = [False] * len(lvl.hud_traps)
        self.mimic_triggered = False
        self.rewind_timer = 0.0
        self.scrambled_active = False
        self.fake_crash_triggered = False
        self.fake_crash_timer = 0.0

        self.active_goal = lvl.goal
        self.goal_shy_moved = False
        self.fake_cp_triggered = False
        self.fake_cp_timer = 0.0
        self.fake_cp_spike_dropped = False
        self.mirror_active = False
        self.mirror_blend = 0.0
        self._vortex_pulse_cd = 0.0

        self.player = Player(lvl.spawn[0], lvl.spawn[1], gravity_sign=lvl.initial_gravity_sign)
        self.respawn_timer = 0.0
        self.hitstop_timer = 0.0
        self.tilt_rad = 0.0
        self.target_tilt_rad = 0.0

        static_rects = [(p.x, p.y, p.w, p.h) for p in self.platforms if not p.broken]
        self.physics.reset(static_rects, gravity=(0.0, 1100.0 * lvl.initial_gravity_sign))
        for sw in lvl.seesaws:
            self.physics.add_seesaw(sw.pivot_x, sw.pivot_y, sw.length)

        if lvl.is_boss:
            self.boss.reset()
        else:
            self.boss.active = False

        if self.mode == "playing":
            if not self.sandbox_mode:
                if self.impossible_mode:
                    self.save_data.impossible_last_level = self.level_idx
                    self.save_data.impossible_highest = max(self.save_data.impossible_highest, self.level_idx)
                    self.save_data.impossible_time = self.total_time
                else:
                    self.save_data.last_level = self.level_idx
                    self.save_data.highest_unlocked = max(self.save_data.highest_unlocked, self.level_idx)
                    self.save_data.campaign_time = self.total_time
                self.save_data.save()
            prefix = "IMPOSSIBLE // " if self.impossible_mode else ""
            self._show_toast(prefix + lvl.name, 1.8)

    def _title_menu_items(self) -> list[tuple[str, str]]:
        items: list[tuple[str, str]] = []
        if self.save_data.last_level > 0 or self.save_data.highest_unlocked > 0:
            st = min(self.save_data.last_level, len(self.levels) - 1) + 1
            items.append(("continue", f"CONTINUE CAMPAIGN (STAGE {st})"))
            items.append(("new_game", "NEW CAMPAIGN (STAGE 1)"))
        else:
            items.append(("new_game", "PLAY CAMPAIGN (10 LEVELS)"))

        if self.save_data.impossible_last_level > 0 or self.save_data.impossible_highest > 0:
            ist = min(self.save_data.impossible_last_level, len(self.levels) - 1) + 1
            items.append(("continue_impossible", f"CONTINUE IMPOSSIBLE (STAGE {ist})"))
            items.append(("new_impossible", "IMPOSSIBLE MODE (NEW RUN)"))
        else:
            items.append(("new_impossible", "IMPOSSIBLE MODE (TRYHARD ONLY)"))

        items.append(("level_select", "LEVEL SELECT"))
        items.append(("sandbox", "PARTICLE SANDBOX (60K GPU STRESS)"))
        items.append(("settings", "SETTINGS"))
        items.append(("quit", "QUIT"))
        return items

    def _pause_menu_items(self) -> list[tuple[str, str]]:
        return [
            ("resume", "RESUME GAME (ESC)"),
            ("restart", "RESTART STAGE (R)"),
            ("settings", "SETTINGS"),
            ("title", "SAVE & EXIT TO TITLE"),
        ]

    def _activate_pause_item(self, idx: int) -> None:
        items = self._pause_menu_items()
        action, _ = items[idx % len(items)]
        if action == "resume":
            self.mode = "playing"
        elif action == "restart":
            self.mode = "playing"
            self._load_level(self.level_idx, clear_corpses=False)
        elif action == "settings":
            self._settings_return_mode = "paused"
            self.settings_cursor = 0
            self.mode = "settings"
        elif action == "title":
            self._exit_playing_to_title()

    def _exit_playing_to_title(self) -> None:
        self._restore_window_pos()
        if not self.sandbox_mode:
            if self.impossible_mode:
                self.save_data.impossible_last_level = self.level_idx
                self.save_data.impossible_time = self.total_time
            else:
                self.save_data.last_level = self.level_idx
                self.save_data.campaign_time = self.total_time
            self.save_data.save()
        self.mode = "title"

    def _settings_items(self) -> list[tuple[str, str]]:
        return [
            ("music_vol", f"MUSIC VOLUME: {int(round(self.audio.music_volume * 100))}%"),
            ("sfx_vol", f"SFX VOLUME:   {int(round(self.audio.sfx_volume * 100))}%"),
            ("shake", f"SCREEN SHAKE: {int(round(self.shake_scale * 100))}%"),
            ("ghost", f"GHOST REPLAY: {'ON' if self.show_ghost else 'OFF'}"),
            ("jump_up", f"W/UP KEY JUMPS: {'ON (CLASSIC)' if self.jump_with_up else 'OFF (PRO AIM)'}"),
            ("fullscreen", f"FULLSCREEN (F11): {'ON' if self.fullscreen else 'OFF'}"),
            ("fake_easy", f"EASY MODE: {'ON (FOR SPIKES)' if self.fake_easy_mode else 'OFF'}"),
            ("back", "BACK TO MENU"),
        ]

    def _show_toast(self, text: str, duration: float = 1.6) -> None:
        self.toast_text = text
        self.toast_timer = duration

    def _kill_player(self, reason: str) -> None:
        if not self.player.alive:
            return
        cx, cy = self.player.center()
        self.player.alive = False
        self.run_deaths += 1
        self.level_deaths += 1

        now = time.perf_counter()
        self._recent_death_times.append(now)
        self._recent_death_times = [t for t in self._recent_death_times if now - t <= 60.0]
        self.rage_level = min(1.0, len(self._recent_death_times) / 7.0)

        if not self.sandbox_mode:
            if self.impossible_mode:
                self.save_data.impossible_deaths += 1
                self.deaths = self.save_data.impossible_deaths
                self.save_data.record_heatmap_death(self.level_idx, cx, cy)
            else:
                self.deaths += 1
                self.save_data.total_deaths = self.deaths
            self.save_data.save()

        self.respawn_timer = 0.34
        self.hitstop_timer = 0.045
        self.shake_mag = 14.0
        self.glitch_mag = 1.0
        self.audio.play("death")

        # Near-miss humiliation roast in Impossible Mode!
        gx, gy, gw, gh = self.active_goal
        dist_to_goal = math.hypot(cx - (gx + gw * 0.5), cy - (gy + gh * 0.5))
        if self.impossible_mode and dist_to_goal < 75.0:
            msg = f"DIED {int(dist_to_goal)} PX FROM EXIT. TRYHARD?"
        else:
            milestone = DEATH_MILESTONES.get(self.deaths)
            msg = milestone if (milestone and not self.sandbox_mode) else reason
        self._show_toast(msg, 1.5)

        self.physics.spawn_ragdoll(cx, cy, vx=self.player.vx * 0.6, vy=self.player.vy * 0.4 - 160.0)
        self.particles.spawn_burst(
            cx,
            cy,
            count=480,
            speed_min=90.0,
            speed_max=560.0,
            color_a=(1.0, 0.14, 0.25, 1.0),
            color_b=(1.0, 0.65, 0.15, 1.0),
            size_range=(3.2, 7.5),
            life_range=(99.0, 99.0),
            kind=KIND_PERSISTENT_CORPSE,
            spread_xy=(8.0, 10.0),
            up_bias=-120.0 * self.player.gravity_sign,
        )

    def _active_black_holes(self, lvl: LevelDef, elapsed: float) -> list[tuple[float, float, float, float]]:
        holes: list[tuple[float, float, float, float]] = []
        for bh in lvl.black_holes:
            if bh.active_after_x >= 0.0 and self.player.x < bh.active_after_x:
                continue
            hx = bh.x + math.cos(elapsed * bh.orbit_speed) * bh.orbit_rx
            hy = bh.y + math.sin(elapsed * bh.orbit_speed * 1.3) * bh.orbit_ry
            holes.append((hx, hy, bh.strength, bh.radius))

        overlay = self._current_overlay()
        if overlay is not None and overlay.extra_black_hole is not None:
            bh = overlay.extra_black_hole
            if bh.active_after_x < 0.0 or self.player.x >= bh.active_after_x:
                hx = bh.x + math.cos(elapsed * bh.orbit_speed) * bh.orbit_rx
                hy = bh.y + math.sin(elapsed * bh.orbit_speed * 1.3) * bh.orbit_ry
                holes.append((hx, hy, bh.strength, bh.radius))

        if self.fake_easy_mode and self.mode == "playing":
            hx = 640.0 + math.cos(elapsed * 0.9) * 240.0
            hy = 260.0 + math.sin(elapsed * 1.3) * 90.0
            holes.append((hx, hy, 560_000.0, 22.0))

        if lvl.is_boss and self.boss.active and not self.boss.defeated and self.boss.phase >= 3:
            bx_h = 640.0 + math.sin(elapsed * 0.9) * 140.0
            holes.append((bx_h, 175.0, 380_000.0, 22.0))
        return holes

    def _step_traps_and_platforms(self, dt: float, lvl: LevelDef) -> None:
        px, py = self.player.center()
        overlay = self._current_overlay()
        sync_needed = False

        for p in self.platforms:
            p.dx = 0.0
            p.dy = 0.0
            if p.broken:
                continue

            if p.kind == "crush_wall":
                p.dx = p.move_dx * dt
                p.x += p.dx
                self._crush_sync_accum += dt
                if self._crush_sync_accum >= 0.05:
                    self._crush_sync_accum = 0.0
                    sync_needed = True

            elif p.kind == "rewind":
                spd_mult = overlay.rewind_speed_mult if overlay is not None else 1.0
                p.phase += dt * p.speed * spd_mult
                t = 0.5 - 0.5 * math.cos(p.phase * math.pi)
                new_x = p.orig_x + p.move_dx * t
                new_y = p.orig_y + p.move_dy * t
                p.dx = new_x - p.x
                p.dy = new_y - p.y
                p.x = new_x
                p.y = new_y

            elif p.kind == "dodge" and not p.triggered:
                if abs(px - (p.x + p.w * 0.5)) < 145.0 and abs(py - p.y) < 120.0 and not self.player.on_ground:
                    p.triggered = True
                    p.timer = 0.14
                    self.audio.play("warp")
                    self.particles.spawn_burst(
                        p.x + p.w * 0.5,
                        p.y + p.h * 0.5,
                        count=90,
                        speed_min=60.0,
                        speed_max=260.0,
                        color_a=(0.70, 0.40, 1.0, 1.0),
                        color_b=(0.30, 0.90, 1.0, 1.0),
                    )
            elif p.kind == "dodge" and p.triggered and p.timer > 0.0:
                step_frac = min(dt, p.timer) / 0.14
                p.timer = max(0.0, p.timer - dt)
                p.dx = p.move_dx * step_frac
                p.dy = p.move_dy * step_frac
                p.x += p.dx
                p.y += p.dy
                if p.timer <= 0.0:
                    sync_needed = True

            elif p.kind in ("shatter", "melt") and p.triggered:
                p.timer -= dt
                if p.timer <= 0.0:
                    p.broken = True
                    sync_needed = True
                    self.audio.play("shatter")
                    self.shake_mag = max(self.shake_mag, 7.5)
                    if p.kind == "shatter":
                        self.physics.fracture_rect(p.x, p.y, p.w, p.h, cols=7, rows=2, color=p.color)
                        self.particles.spawn_burst(
                            p.x + p.w * 0.5,
                            p.y + p.h * 0.5,
                            count=200,
                            speed_min=80.0,
                            speed_max=340.0,
                            color_a=(0.35, 0.85, 1.0, 1.0),
                            color_b=(0.90, 0.98, 1.0, 1.0),
                        )
                    else:
                        self.particles.spawn_rect_melt(p.x, p.y, p.w, p.h, count=3500)
                        self._show_toast("FLOOR MELTED INTO LAVA!", 1.0)

        if lvl.rewind_interval > 0.0:
            interval = lvl.rewind_interval * (0.78 if self.fake_easy_mode else 1.0)
            self.rewind_timer += dt
            if self.rewind_timer >= interval:
                self.rewind_timer = 0.0
                self.glitch_mag = 0.95
                self.warp_pulse = 1.0
                self.shake_mag = max(self.shake_mag, 8.0)
                self.audio.play("warp")
                self._show_toast("TEMPORAL REWIND!", 0.85)
                for p in self.platforms:
                    if p.kind == "rewind":
                        p.phase = 0.0
                        p.x = p.orig_x
                        p.y = p.orig_y
                        p.dx = 0.0
                        p.dy = 0.0
                        if (
                            self.player.x < p.x + p.w
                            and self.player.x + Player.WIDTH > p.x
                            and self.player.y < p.y + p.h
                            and self.player.y + Player.HEIGHT > p.y
                        ):
                            if self.player.gravity_sign >= 0.0:
                                self.player.y = p.y - Player.HEIGHT
                            else:
                                self.player.y = p.y + p.h
                            self.player.vy = 0.0
                sync_needed = True

        for i, trap in enumerate(lvl.hud_traps):
            if not self.hud_triggered[i] and self.player.x >= trap.trigger_x:
                self.hud_triggered[i] = True
                self.physics.spawn_hud_block(
                    trap.cx,
                    trap.cy,
                    trap.w,
                    trap.h,
                    label=trap.label,
                    color=trap.color,
                    vx=trap.vx,
                    vy=trap.vy,
                )
                self.audio.play("slam")
                self.shake_mag = max(self.shake_mag, 9.0)
                self._show_toast(f"UI DETACHED: {trap.label}", 1.1)

        if lvl.fake_crash_x > 0.0 and not self.fake_crash_triggered and self.player.x >= lvl.fake_crash_x:
            self.fake_crash_triggered = True
            self.fake_crash_timer = 0.72
            self.glitch_mag = 1.0
            self.audio.play("slam")

        # Impossible Mode: Fake Checkpoint trap, Shy Exit Portal, Mirror Zone, Corpse Vortex
        if overlay is not None:
            if overlay.fake_checkpoint is not None:
                fx, fy = overlay.fake_checkpoint
                if not self.fake_cp_triggered:
                    if abs(px - (fx + 13.0)) < 24.0 and abs(py - (fy + 22.0)) < 32.0:
                        self.fake_cp_triggered = True
                        self.fake_cp_timer = 0.42
                        self.audio.play("win")
                        self._show_toast("CHECKPOINT SAVED!", 0.9)
                elif not self.fake_cp_spike_dropped:
                    self.fake_cp_timer -= dt
                    if self.fake_cp_timer <= 0.0:
                        self.fake_cp_spike_dropped = True
                        self.physics.spawn_boss_projectile(
                            fx + 13.0,
                            fy - 160.0,
                            vx=0.0,
                            vy=520.0,
                            w=28.0,
                            h=28.0,
                            label="SAVED?",
                            color=(1.0, 0.18, 0.34, 1.0),
                            ttl=2.8,
                        )
                        self.audio.play("slam")
                        self._show_toast("SAVED? JK.", 0.9)

            if overlay.shy_goal_target is not None and not self.goal_shy_moved:
                if not (lvl.is_boss and not self.boss.defeated):
                    gx, gy, gw, gh = self.active_goal
                    if math.hypot(px - (gx + gw * 0.5), py - (gy + gh * 0.5)) < 68.0:
                        self.goal_shy_moved = True
                        self.particles.spawn_burst(gx + gw * 0.5, gy + gh * 0.5, count=140, speed_min=60.0, speed_max=280.0, color_a=(0.2, 1.0, 0.7, 1.0), color_b=(1.0, 1.0, 1.0, 1.0))
                        self.active_goal = overlay.shy_goal_target
                        nx, ny, nw, nh = self.active_goal
                        self.particles.spawn_burst(nx + nw * 0.5, ny + nh * 0.5, count=140, speed_min=60.0, speed_max=280.0, color_a=(0.2, 1.0, 0.7, 1.0), color_b=(1.0, 1.0, 1.0, 1.0))
                        self.warp_pulse = 0.85
                        self.audio.play("warp")
                        self._show_toast("PORTAL IS SHY!", 1.3)

            if overlay.mirror_zone is not None:
                mx, my, mw, mh = overlay.mirror_zone
                in_m = (px >= mx) and (px <= mx + mw) and (py >= my) and (py <= my + mh)
                if in_m != self.mirror_active:
                    self.mirror_active = in_m
                    self.audio.play("warp")
                    self._show_toast("MIRROR ZONE ACTIVE!" if in_m else "DISPLAY NORMAL", 1.1)

        now_scrambled = False
        for sz in lvl.scramble_zones:
            if (px >= sz.x) and (px <= sz.x + sz.w) and (py >= sz.y) and (py <= sz.y + sz.h):
                now_scrambled = True
        if now_scrambled != self.scrambled_active:
            self.scrambled_active = now_scrambled
            self.glitch_mag = max(self.glitch_mag, 0.55)
            self.audio.play("warp")
            self._show_toast("CONTROLS INVERTED (A<->D)!" if now_scrambled else "CONTROLS NORMAL", 0.9)

        new_g_sign = lvl.initial_gravity_sign
        for gz in lvl.gravity_zones:
            if (px >= gz.x) and (px <= gz.x + gz.w) and (py >= gz.y) and (py <= gz.y + gz.h):
                new_g_sign = gz.target_g_sign

        if new_g_sign != self.player.gravity_sign:
            self.player.gravity_sign = new_g_sign
            self.physics.set_gravity(0.0, 1100.0 * new_g_sign)
            self.target_tilt_rad = -0.045 if new_g_sign < 0.0 else 0.0
            self.warp_pulse = 0.95
            self.audio.play("warp")
            self._show_toast("GRAVITY INVERTED!" if new_g_sign < 0.0 else "GRAVITY RESTORED", 1.1)

        for sw in self.physics.seesaws:
            p_torque = self.particles.sample_weight_torque(sw.pivot_x, sw.pivot_y, sw.half_len())
            sw.external_torque += p_torque

        if sync_needed:
            self.physics.sync_static_rects([(p.x, p.y, p.w, p.h) for p in self.platforms if not p.broken])

    def _check_hazards_and_goals(
        self,
        lvl: LevelDef,
        holes: list[tuple[float, float, float, float]],
        rideables: list[tuple[float, float, float, float, object]],
        prev_on_ground: bool = True,
    ) -> bool:
        if not self.player.alive:
            return False

        px, py, pw, ph = self.player.rect()
        cx, cy = self.player.center()
        overlay = self._current_overlay()

        # Landing triggers (shatter / melt / 2nd-step trampoline bait)
        if self.player.landed_platform_idx is not None:
            active_plats = [p for p in self.platforms if not p.broken]
            if self.player.landed_platform_idx < len(active_plats):
                plat = active_plats[self.player.landed_platform_idx]
                if plat.kind in ("shatter", "melt") and not plat.triggered:
                    plat.triggered = True
                    plat.timer = plat.delay
                elif plat.kind == "trampoline_bait" and not prev_on_ground:
                    plat.bounce_count += 1
                    if plat.bounce_count >= 2:
                        self.player.bounce(920.0)
                        self.audio.play("warp")
                        self.shake_mag = max(self.shake_mag, 9.0)
                        self.particles.spawn_burst(
                            cx,
                            py + ph,
                            count=120,
                            speed_min=80.0,
                            speed_max=340.0,
                            color_a=(1.0, 0.25, 0.85, 1.0),
                            color_b=(0.35, 0.95, 1.0, 1.0),
                        )
                        self._show_toast("TRAMPOLINE ACTIVATED!", 1.1)

        for rx, ry, rw, rh, rp in rideables:
            if getattr(rp, "lethal_on_fast_fall", False) and rp.vy > 260.0:
                if (px < rx + rw - 4) and (px + pw > rx + 4) and (py < ry + rh) and (py + 12 > ry + rh - 10):
                    self._kill_player("CRUSHED BY YOUR OWN UI")
                    return False

        for rp in self.physics.dynamic_polys:
            if rp.lethal_projectile:
                ax, ay, aw, ah = rp.aabb()
                if (px < ax + aw - 4) and (px + pw > ax + 4) and (py < ay + ah - 4) and (py + ph > ay + 4):
                    self._kill_player(f"HIT BY {rp.label}")
                    return False

        if lvl.is_boss:
            boss_hit = self.boss.check_player_hazard(px, py, pw, ph)
            if boss_hit is not None:
                self._kill_player(boss_hit)
                return False

        if self.particles.is_in_lava(px, py, pw, ph):
            self._kill_player("MELTED IN GPU LAVA")
            return False

        crush_walls = [p for p in self.platforms if p.kind == "crush_wall"]
        if len(crush_walls) == 2 and crush_walls[0].x + crush_walls[0].w + 26.0 >= crush_walls[1].x:
            self._kill_player("CRUSHED BY THE WINDOW")
            return False

        all_spikes = list(lvl.spikes) + (list(overlay.phantom_spikes) if overlay is not None else [])
        for sp in all_spikes:
            sx, sy, sw, sh = sp.x + 4.0, sp.y + 4.0, max(4.0, sp.w - 8.0), max(4.0, sp.h - 6.0)
            if (px < sx + sw) and (px + pw > sx) and (py < sy + sh) and (py + ph > sy):
                self._kill_player("PHANTOM SPIKED!" if (overlay and sp in overlay.phantom_spikes) else "IMPALED")
                return False

        for hx, hy, _, hr in holes:
            if math.hypot(cx - hx, cy - hy) < hr * 0.80:
                self._kill_player("SPAGHETTIFIED")
                return False

        if py > HEIGHT + 40.0 or py < -80.0:
            self._kill_player("LOST IN THE VOID")
            return False

        if lvl.mimic_goal is not None and not self.mimic_triggered:
            gx, gy, gw, gh = lvl.mimic_goal
            if (px < gx + gw) and (px + pw > gx) and (py < gy + gh) and (py + ph > gy):
                self.mimic_triggered = True
                self.physics.spawn_confetti_blast(gx + gw * 0.5, gy + gh * 0.5, count=36)
                self.player.vx = -520.0
                self.player.vy = -320.0 * self.player.gravity_sign
                self.shake_mag = 14.0
                self.glitch_mag = 0.85
                self.audio.play("shatter")
                self._show_toast("MIMIC FLAG! NICE TRY!", 1.8)
                return False

        if not (lvl.is_boss and not self.boss.defeated):
            gx, gy, gw, gh = self.active_goal
            if (px < gx + gw) and (px + pw > gx) and (py < gy + gh) and (py + ph > gy):
                self.audio.play("win")
                self.particles.spawn_burst(
                    gx + gw * 0.5,
                    gy + gh * 0.5,
                    count=700,
                    speed_min=100.0,
                    speed_max=560.0,
                    color_a=(0.15, 1.0, 0.65, 1.0),
                    color_b=(0.35, 0.85, 1.0, 1.0),
                    life_range=(0.7, 1.6),
                    kind=KIND_SPARK,
                )
                if self.sandbox_mode:
                    if self.level_idx + 1 >= len(self.levels):
                        self.mode = "victory"
                        self._restore_window_pos()
                        self._show_toast("SANDBOX RUN COMPLETE! (Campaign untouched)", 4.0)
                    else:
                        self._load_level(self.level_idx + 1, clear_corpses=True)
                        self._show_toast(
                            f"SANDBOX CLEAR -> {self.levels[self.level_idx].name} (Campaign untouched)",
                            2.0,
                        )
                    return True

                rank = self._compute_rank(lvl)
                clear_t = self.level_time
                clear_d = self.level_deaths
                self.save_data.record_clear(
                    self.level_idx,
                    clear_t,
                    clear_d,
                    len(self.levels),
                    self.total_time,
                    impossible=self.impossible_mode,
                )
                if self.level_idx + 1 >= len(self.levels):
                    self.mode = "victory"
                    self._restore_window_pos()
                    tag = "IMPOSSIBLE CLEARED!!" if self.impossible_mode else "SYSTEM ESCAPED!"
                    self._show_toast(f"RANK {rank} // {tag}", 5.0)
                else:
                    self._load_level(self.level_idx + 1, clear_corpses=True)
                    self._show_toast(
                        f"RANK {rank} ({clear_t:.1f}s | {clear_d}D) -> {self.levels[self.level_idx].name}",
                        2.3,
                    )
                return True
        return False

    def _draw_world(
        self,
        lvl: LevelDef,
        elapsed: float,
        holes: list[tuple[float, float, float, float]],
        rideables: list[tuple[float, float, float, float, object]],
    ) -> None:
        r = self.renderer
        r.begin_batch()
        overlay = self._current_overlay()
        pcx, pcy = self.player.center()

        for gz in lvl.gravity_zones:
            pulse = 0.08 + 0.04 * math.sin(elapsed * 5.0)
            r.push_rect(gz.x, gz.y, gz.w, gz.h, (0.05, 0.72, 0.95, pulse))
            r.push_rect(gz.x, gz.y, 4.0, gz.h, (0.20, 0.90, 1.0, 0.55))

        for sz in lvl.scramble_zones:
            pulse = 0.09 + 0.04 * math.sin(elapsed * 8.0)
            r.push_rect(sz.x, sz.y, sz.w, sz.h, (0.95, 0.15, 0.78, pulse))
            r.push_rect(sz.x, sz.y, 4.0, sz.h, (1.0, 0.25, 0.85, 0.6))
            r.push_rect(sz.x + sz.w - 4.0, sz.y, 4.0, sz.h, (1.0, 0.25, 0.85, 0.6))

        if overlay is not None and overlay.mirror_zone is not None:
            mx, my, mw, mh = overlay.mirror_zone
            r.push_rect(mx, my, 4.0, mh, (1.0, 0.75, 0.15, 0.65))
            r.push_rect(mx, my, mw, mh, (1.0, 0.65, 0.15, 0.05))

        for cx, cy, cw, ch in self.particles.corpse_rects:
            r.push_rect(cx, cy, cw, ch, (0.78, 0.16, 0.30, 0.75))
            r.push_rect(cx, cy, cw, 2.0, (1.0, 0.55, 0.65, 0.9))

        for p in self.platforms:
            if p.broken:
                continue
            col = p.color
            ox, oy = 0.0, 0.0
            if p.triggered and p.kind in ("shatter", "melt"):
                ox = self._rng.uniform(-2.5, 2.5)
                oy = self._rng.uniform(-2.5, 2.5)
                col = (1.0, 0.32, 0.05, 1.0) if p.kind == "melt" else (0.95, 0.98, 1.0, 1.0)
            elif p.kind == "trampoline_bait" and p.bounce_count >= 2:
                col = (0.95, 0.25, 0.82, 1.0)
            r.push_rect(p.x + ox, p.y + oy, p.w, p.h, col)
            r.push_rect(
                p.x + ox,
                p.y + oy,
                p.w,
                3.0,
                (min(1.0, col[0] + 0.25), min(1.0, col[1] + 0.25), min(1.0, col[2] + 0.25), 0.9),
            )

        for sw in self.physics.seesaws:
            r.push_triangle(
                (sw.pivot_x - 16.0, sw.pivot_y + 24.0),
                (sw.pivot_x, sw.pivot_y),
                (sw.pivot_x + 16.0, sw.pivot_y + 24.0),
                (0.75, 0.85, 0.95, 0.95),
            )

        # Normal spikes
        for sp in lvl.spikes:
            step = 16.0
            count = max(1, int(sp.w / step))
            sw = sp.w / count
            for i in range(count):
                x0 = sp.x + i * sw
                x1 = x0 + sw
                xm = (x0 + x1) * 0.5
                if sp.orientation == "up":
                    r.push_triangle((x0, sp.y + sp.h), (xm, sp.y), (x1, sp.y + sp.h), (1.0, 0.18, 0.34, 1.0))
                else:
                    r.push_triangle((x0, sp.y), (x1, sp.y), (xm, sp.y + sp.h), (1.0, 0.18, 0.34, 1.0))

        # Impossible Mode: Phantom Light-Only Spikes
        if overlay is not None:
            for sp in overlay.phantom_spikes:
                sx_c = sp.x + sp.w * 0.5
                sy_c = sp.y + sp.h * 0.5
                dist = math.hypot(pcx - sx_c, pcy - sy_c)
                alpha = max(0.0, min(1.0, (195.0 - dist) / 75.0))
                if alpha <= 0.02:
                    continue
                step = 16.0
                count = max(1, int(sp.w / step))
                sw = sp.w / count
                for i in range(count):
                    x0 = sp.x + i * sw
                    x1 = x0 + sw
                    xm = (x0 + x1) * 0.5
                    col_p = (0.95, 0.25, 0.95, alpha)
                    if sp.orientation == "up":
                        r.push_triangle((x0, sp.y + sp.h), (xm, sp.y), (x1, sp.y + sp.h), col_p)
                    else:
                        r.push_triangle((x0, sp.y), (x1, sp.y), (xm, sp.y + sp.h), col_p)

            # Fake checkpoint flag
            if overlay.fake_checkpoint is not None:
                fx, fy = overlay.fake_checkpoint
                r.push_rect(fx + 3.0, fy, 4.0, 46.0, (0.85, 0.90, 0.95, 1.0))
                cp_col = (1.0, 0.20, 0.35, 1.0) if self.fake_cp_triggered else (0.18, 0.96, 0.52, 1.0)
                r.push_triangle((fx + 7.0, fy), (fx + 30.0, fy + 10.0), (fx + 7.0, fy + 22.0), cp_col)

            # Corpse-spitting vortex indicator
            if overlay.corpse_vortex_pit is not None:
                vx, vy = overlay.corpse_vortex_pit
                r.push_circle(vx, vy, 20.0 + 4.0 * math.sin(elapsed * 10.0), (1.0, 0.22, 0.45, 0.32), segments=20)

        if lvl.rewind_interval > 0.0:
            rem = lvl.rewind_interval - self.rewind_timer
            if rem < 0.75:
                alpha = (0.75 - rem) / 0.75 * 0.35
                r.push_circle(pcx, pcy, 45.0 + rem * 90.0, (0.72, 0.28, 1.0, alpha), segments=28)

        if lvl.mimic_goal is not None and not self.mimic_triggered:
            gx, gy, gw, gh = lvl.mimic_goal
            bob = math.sin(elapsed * 5.0) * 3.0
            r.push_rect(gx + 4.0, gy, 5.0, gh, (0.85, 0.85, 0.90, 1.0))
            r.push_triangle((gx + 9.0, gy + bob), (gx + gw, gy + 14.0 + bob), (gx + 9.0, gy + 28.0 + bob), (1.0, 0.84, 0.15, 1.0))

        gx, gy, gw, gh = self.active_goal
        portal_unlocked = not (lvl.is_boss and not self.boss.defeated)
        if portal_unlocked:
            glow = 0.75 + 0.25 * math.sin(elapsed * 6.0)
            r.push_rect(gx - 4.0, gy - 4.0, gw + 8.0, gh + 8.0, (0.10, 0.95, 0.65, 0.25 * glow))
            r.push_rect(gx, gy, gw, gh, (0.12, 0.95, 0.70, 0.88))
            r.push_rect(gx + 7.0, gy + 7.0, gw - 14.0, gh - 14.0, (0.85, 1.0, 0.95, 0.95))
        else:
            r.push_rect(gx, gy, gw, gh, (0.35, 0.25, 0.35, 0.45))

        for hx, hy, _, hr in holes:
            r.push_circle(hx, hy, hr * 1.45, (0.55, 0.20, 1.0, 0.24), segments=32)
            r.push_circle(hx, hy, hr * 0.85, (0.02, 0.0, 0.05, 1.0), segments=28)

        if lvl.is_boss and self.boss.active and not self.boss.defeated:
            if self.boss.laser_state in ("charge", "fire"):
                x0, y0, x1, y1 = self.boss.laser_segment()
                ang = self.boss.laser_angle
                nx = -math.sin(ang)
                ny = math.cos(ang)
                if self.boss.laser_state == "charge":
                    hw = 2.0 + 1.5 * math.sin(elapsed * 26.0)
                    p0, p1 = (x0 + nx * hw, y0 + ny * hw), (x1 + nx * hw, y1 + ny * hw)
                    p2, p3 = (x1 - nx * hw, y1 - ny * hw), (x0 - nx * hw, y0 - ny * hw)
                    r.push_triangle(p0, p1, p2, (1.0, 0.78, 0.14, 0.78))
                    r.push_triangle(p0, p2, p3, (1.0, 0.78, 0.14, 0.78))
                    r.push_circle(self.boss.x, self.boss.y, 48.0, (1.0, 0.78, 0.14, 0.35), segments=24)
                else:
                    for hw, col in ((15.0, (1.0, 0.12, 0.32, 0.88)), (5.5, (1.0, 0.96, 0.98, 1.0))):
                        p0, p1 = (x0 + nx * hw, y0 + ny * hw), (x1 + nx * hw, y1 + ny * hw)
                        p2, p3 = (x1 - nx * hw, y1 - ny * hw), (x0 - nx * hw, y0 - ny * hw)
                        r.push_triangle(p0, p1, p2, col)
                        r.push_triangle(p0, p2, p3, col)

            bcol = (1.0, 0.95, 0.95, 1.0) if self.boss.hit_flash > 0.0 else (0.98, 0.18, 0.42, 0.95)
            r.push_circle(self.boss.x, self.boss.y, 44.0, (0.65, 0.18, 1.0, 0.28), segments=28)
            r.push_circle(self.boss.x, self.boss.y, 32.0, bcol, segments=24)
            r.push_circle(self.boss.x, self.boss.y, 14.0, (0.05, 0.02, 0.08, 1.0), segments=18)

            for node in self.boss.nodes:
                if not node.alive:
                    continue
                pulse = 1.0 + 0.15 * math.sin(elapsed * 7.0 + node.phase)
                r.push_circle(node.x, node.y, node.radius * 1.35 * pulse, (0.15, 1.0, 0.70, 0.28), segments=24)
                r.push_circle(node.x, node.y, node.radius * pulse, (0.20, 1.0, 0.75, 0.95), segments=22)

            if self.boss.club_active:
                v0, v1, v2, v3 = self.boss.club_quad()
                r.push_triangle(v0, v1, v2, (1.0, 0.20, 0.35, 0.96))
                r.push_triangle(v0, v2, v3, (1.0, 0.20, 0.35, 0.96))

        poly_verts = self.physics.export_triangle_vertices()
        if poly_verts.shape[0] > 0:
            r.push_raw_triangles(poly_verts)

        # Death Heatmap Overlay (H toggle or Impossible Victory)
        if (self.show_heatmap or (self.mode == "victory" and self.impossible_mode)):
            pts = self.save_data.death_heatmap.get(str(self.level_idx), [])
            for dx_p, dy_p in pts:
                r.push_rect(dx_p - 5.0, dy_p - 1.5, 10.0, 3.0, (1.0, 0.15, 0.25, 0.75))
                r.push_rect(dx_p - 1.5, dy_p - 5.0, 3.0, 10.0, (1.0, 0.15, 0.25, 0.75))

        if self.show_ghost and self.mode == "playing" and self.prev_ghost:
            gidx = min(self.ghost_frame_idx, len(self.prev_ghost) - 1)
            gx_p, gy_p = self.prev_ghost[gidx]
            r.push_rect(gx_p, gy_p, Player.WIDTH, Player.HEIGHT, (0.55, 0.75, 1.0, 0.26))

        if self.mode == "playing" and self.player.alive:
            for tx, ty, ta in self.player.trail:
                r.push_rect(tx, ty, Player.WIDTH, Player.HEIGHT, (0.20, 0.92, 1.0, ta * 0.45))

            pw = Player.WIDTH * self.player.scale_x
            ph = Player.HEIGHT * self.player.scale_y
            px = self.player.x + (Player.WIDTH - pw) * 0.5
            py = self.player.y + (Player.HEIGHT - ph) * (1.0 if self.player.gravity_sign >= 0.0 else 0.0)
            if self.player.can_dash:
                # Tint hotter red as Rage Meter rises
                rl = self.rage_level if self.impossible_mode else 0.0
                p_col = (0.25 + 0.75 * rl, 0.95 - 0.65 * rl, 1.0 - 0.80 * rl, 1.0)
            else:
                p_col = (0.98, 0.36, 0.56, 1.0)
            r.push_rect(px, py, pw, ph, p_col)

            eye_y = py + (6.0 if self.player.gravity_sign >= 0.0 else ph - 11.0)
            eye_off = 5.0 if self.player.facing > 0 else -5.0
            ecx = px + pw * 0.5 + eye_off * 0.5
            r.push_rect(ecx - 5.0, eye_y, 4.0, 5.0, (0.04, 0.06, 0.10, 1.0))
            r.push_rect(ecx + 2.0, eye_y, 4.0, 5.0, (0.04, 0.06, 0.10, 1.0))

    def _build_lights(
        self,
        lvl: LevelDef,
        holes: list[tuple[float, float, float, float]],
    ) -> list[tuple[float, float, float, float, float, float, float]]:
        lights: list[tuple[float, float, float, float, float, float, float]] = []
        if self.mode == "playing" and self.player.alive:
            cx, cy = self.player.center()
            if self.player.dash_timer > 0.0:
                lights.append((cx, cy, 420.0, 1.35, 0.30, 0.95, 1.0))
            else:
                lights.append((cx, cy, 340.0, 0.95, 0.35, 0.85, 1.0))
        else:
            lights.append((WIDTH * 0.5, HEIGHT * 0.45, 560.0, 0.95, 0.35, 0.78, 1.0))

        gx, gy, gw, gh = self.active_goal
        lights.append((gx + gw * 0.5, gy + gh * 0.5, 360.0, 1.05, 0.15, 1.0, 0.65))

        for hx, hy, _, _ in holes[:2]:
            lights.append((hx, hy, 350.0, 0.95, 0.65, 0.25, 1.0))

        if lvl.is_boss and self.boss.active and not self.boss.defeated:
            lights.append((self.boss.x, self.boss.y, 420.0, 1.15, 1.0, 0.25, 0.48))

        return lights[:6]

    def _draw_hud(
        self,
        lvl: LevelDef,
        fps: float,
        frame_ms: float,
        rideables: list[tuple[float, float, float, float, object]],
    ) -> None:
        surf = self.hud_surface
        surf.fill((0, 0, 0, 0))
        self._menu_hitboxes = []
        self._update_hitboxes = []

        if self.mode == "title":
            t_main = self.font_hero.render("LAWBREAKER // 404", True, (240, 248, 255))
            t_sub = self.font_title.render("UNFAIR GPU PHYSICS-BREAKING RAGE PLATFORMER", True, (110, 240, 210))
            surf.blit(t_main, (WIDTH * 0.5 - t_main.get_width() * 0.5, 76))
            surf.blit(t_sub, (WIDTH * 0.5 - t_sub.get_width() * 0.5, 140))

            items = self._title_menu_items()
            self.menu_cursor = self.menu_cursor % len(items)
            for i, (action, label) in enumerate(items):
                sel = i == self.menu_cursor
                is_imp = "impossible" in action
                if sel:
                    col = (255, 100, 145) if is_imp else (95, 255, 210)
                else:
                    col = (235, 150, 175) if is_imp else (185, 200, 225)
                prefix = "> " if sel else "  "
                txt = self.font_title.render(prefix + label, True, col)
                x = int(WIDTH * 0.5 - txt.get_width() * 0.5)
                if action == "quit":
                    x += self._quit_dodge_offset
                y = 215 + i * 48
                surf.blit(txt, (x, y))
                self._menu_hitboxes.append((pygame.Rect(x - 16, y - 4, txt.get_width() + 32, txt.get_height() + 8), i))

            foot = self.font_sub.render(
                f"Campaign Stage {min(self.save_data.last_level + 1, len(self.levels))}  |  Impossible Stage {min(self.save_data.impossible_last_level + 1, len(self.levels))} ({self.save_data.impossible_deaths}D)  |  Mouse / Keys",
                True,
                (145, 165, 195),
            )
            surf.blit(foot, (WIDTH * 0.5 - foot.get_width() * 0.5, HEIGHT - 42))

            ver_lbl = self.font_sub.render(f"v{__version__}", True, (110, 145, 180))
            surf.blit(ver_lbl, (28, HEIGHT - 42))

            u_state, u_rel, u_prog, u_msg, u_dismissed = self.updater.snapshot()
            if u_state == "available" and u_rel is not None and not u_dismissed:
                card = pygame.Rect(WIDTH - 418, HEIGHT - 178, 390, 118)
                pygame.draw.rect(surf, (16, 24, 38, 240), card, border_radius=8)
                pygame.draw.rect(surf, (90, 255, 195, 235), card, width=2, border_radius=8)
                u_hdr = self.font_hud.render(f"UPDATE AVAILABLE: {u_rel.tag_name}", True, (95, 255, 205))
                u_note = self.font_proj.render(u_rel.notes[:44], True, (185, 205, 230))
                surf.blit(u_hdr, (card.x + 14, card.y + 12))
                surf.blit(u_note, (card.x + 14, card.y + 38))
                btn_upd = pygame.Rect(card.x + 14, card.y + 70, 190, 32)
                btn_lat = pygame.Rect(card.x + 216, card.y + 70, 96, 32)
                pygame.draw.rect(surf, (30, 165, 125, 235), btn_upd, border_radius=5)
                pygame.draw.rect(surf, (55, 68, 92, 220), btn_lat, border_radius=5)
                t_upd = self.font_proj.render("UPDATE & RESTART", True, (255, 255, 255))
                t_lat = self.font_proj.render("LATER", True, (220, 230, 245))
                surf.blit(t_upd, (btn_upd.centerx - t_upd.get_width() // 2, btn_upd.centery - t_upd.get_height() // 2))
                surf.blit(t_lat, (btn_lat.centerx - t_lat.get_width() // 2, btn_lat.centery - t_lat.get_height() // 2))
                self._update_hitboxes.append((btn_upd, "update"))
                self._update_hitboxes.append((btn_lat, "later"))
            elif u_state == "downloading" and u_rel is not None:
                box = pygame.Rect(WIDTH - 360, HEIGHT - 98, 332, 54)
                pygame.draw.rect(surf, (16, 24, 38, 235), box, border_radius=6)
                pygame.draw.rect(surf, (90, 235, 255, 220), box, width=2, border_radius=6)
                dl_t = self.font_proj.render(f"DOWNLOADING {u_rel.tag_name}: {int(u_prog * 100)}%", True, (225, 245, 255))
                surf.blit(dl_t, (box.x + 12, box.y + 8))
                pygame.draw.rect(surf, (40, 52, 72, 220), (box.x + 12, box.y + 32, box.w - 24, 10), border_radius=3)
                pygame.draw.rect(surf, (65, 235, 200, 245), (box.x + 12, box.y + 32, int((box.w - 24) * u_prog), 10), border_radius=3)
            else:
                chk_rect = pygame.Rect(WIDTH - 168, HEIGHT - 48, 144, 28)
                pygame.draw.rect(surf, (24, 32, 48, 210), chk_rect, border_radius=5)
                pygame.draw.rect(surf, (95, 165, 215, 180), chk_rect, width=1, border_radius=5)
                chk_t = self.font_proj.render("CHECK UPDATES", True, (170, 215, 250))
                surf.blit(chk_t, (chk_rect.centerx - chk_t.get_width() // 2, chk_rect.centery - chk_t.get_height() // 2))
                self._update_hitboxes.append((chk_rect, "check"))
                if u_msg:
                    m_col = (255, 145, 160) if u_state == "error" else (145, 225, 195)
                    ms = self.font_proj.render(u_msg[:56], True, m_col)
                    surf.blit(ms, (WIDTH - ms.get_width() - 24, HEIGHT - 70))

            if self.toast_timer > 0.0 and self.toast_text:
                bt = self.font_title.render(self.toast_text, True, (255, 145, 165))
                surf.blit(bt, (WIDTH * 0.5 - bt.get_width() * 0.5, HEIGHT - 82))
            return

        if self.mode == "level_select":
            mode_lbl = "IMPOSSIBLE" if self.level_select_impossible else "CAMPAIGN"
            hdr = self.font_banner.render(
                f"SELECT LEVEL [{mode_lbl}]  (Tab: Switch | U: Unlock | Esc: Back)",
                True,
                (255, 110, 155) if self.level_select_impossible else (110, 245, 210),
            )
            surf.blit(hdr, (WIDTH * 0.5 - hdr.get_width() * 0.5, 38))
            unlocked_cap = self.save_data.impossible_highest if self.level_select_impossible else self.save_data.highest_unlocked
            rec_map = self.save_data.impossible_levels if self.level_select_impossible else self.save_data.levels
            for i, lv in enumerate(self.levels):
                unlocked = i <= unlocked_cap
                sel = i == self.level_select_cursor
                rec = rec_map.get(str(i))
                stat = ""
                if rec and rec.cleared and rec.best_time is not None:
                    stat = f"  [BEST {rec.best_time:.2f}s | {rec.fewest_deaths}D]"
                elif not unlocked:
                    stat = "  [LOCKED]"
                col = (95, 255, 210) if sel else ((225, 235, 250) if unlocked else (110, 120, 140))
                prefix = "> " if sel else "  "
                line = self.font_title.render(prefix + lv.name + stat, True, col)
                x, y = 140, 114 + i * 50
                surf.blit(line, (x, y))
                self._menu_hitboxes.append((pygame.Rect(x - 12, y - 4, line.get_width() + 24, line.get_height() + 8), i))
            if self.toast_timer > 0.0 and self.toast_text:
                bt = self.font_title.render(self.toast_text, True, (255, 145, 165))
                surf.blit(bt, (WIDTH * 0.5 - bt.get_width() * 0.5, HEIGHT - 54))
            return

        if self.mode == "settings":
            hdr = self.font_banner.render("SETTINGS  (Left/Right or Click | Esc: Back)", True, (110, 245, 210))
            surf.blit(hdr, (WIDTH * 0.5 - hdr.get_width() * 0.5, 64))
            items = self._settings_items()
            self.settings_cursor = self.settings_cursor % len(items)
            for i, (key, label) in enumerate(items):
                sel = i == self.settings_cursor
                col = (255, 125, 165) if (key == "fake_easy" and sel) else ((95, 255, 210) if sel else (200, 215, 240))
                prefix = "> " if sel else "  "
                txt = self.font_banner.render(prefix + label, True, col)
                x = int(WIDTH * 0.5 - txt.get_width() * 0.5)
                y = 165 + i * 58
                surf.blit(txt, (x, y))
                self._menu_hitboxes.append((pygame.Rect(x - 16, y - 4, txt.get_width() + 32, txt.get_height() + 8), i))
            if self.toast_timer > 0.0 and self.toast_text:
                bt = self.font_title.render(self.toast_text, True, (255, 185, 115))
                surf.blit(bt, (WIDTH * 0.5 - bt.get_width() * 0.5, HEIGHT - 54))
            return

        # Playing / Victory HUD
        tag = " [SANDBOX]" if self.sandbox_mode else (" [IMPOSSIBLE]" if self.impossible_mode else "")
        t1 = self.font_title.render(lvl.name + tag, True, (255, 130, 165) if self.impossible_mode else (240, 246, 255))
        t2 = self.font_sub.render(lvl.subtitle, True, (155, 175, 210))
        surf.blit(t1, (32, 26))
        surf.blit(t2, (32, 54))

        stats_str = f"DEATHS: {self.deaths}   TIME: {self.total_time:06.2f}s"
        st = self.font_title.render(stats_str, True, (255, 105, 130))
        surf.blit(st, (WIDTH - st.get_width() - 32, 26))

        if self.impossible_mode:
            r_pct = int(round(self.rage_level * 100))
            r_col = (255, max(45, 210 - r_pct * 2), 95)
            r_txt = self.font_hud.render(f"RAGE: {r_pct:3d}%  |  H: HEATMAP {'ON' if self.show_heatmap else 'OFF'}", True, r_col)
            surf.blit(r_txt, (WIDTH - r_txt.get_width() - 32, 58))

        if self.sandbox_mode:
            ht = self.font_sub.render("SANDBOX: F2 Next Stage | F5 +15k Particles | F3 Telemetry | Esc Menu", True, (150, 170, 200))
            surf.blit(ht, (32, HEIGHT - 24))
        elif lvl.hint:
            ht = self.font_sub.render(lvl.hint, True, (150, 170, 200))
            surf.blit(ht, (32, HEIGHT - 24))

        if lvl.rewind_interval > 0.0:
            rem = max(0.0, lvl.rewind_interval * (0.78 if self.fake_easy_mode else 1.0) - self.rewind_timer)
            rw_txt = self.font_hud.render(f"REWIND IN {rem:.1f}s", True, (215, 140, 255))
            surf.blit(rw_txt, (WIDTH - rw_txt.get_width() - 32, 82 if self.impossible_mode else 58))

        overlay = self._current_overlay()
        if overlay is not None:
            for lx, ly, lmsg in overlay.lying_hints:
                lh = self.font_hud.render(lmsg, True, (90, 255, 165))
                surf.blit(lh, (lx, ly))

        if lvl.is_boss and self.boss.active and not self.boss.defeated:
            bar_w = 380
            bx = WIDTH // 2 - bar_w // 2
            by = 80
            pygame.draw.rect(surf, (45, 20, 35, 220), (bx, by, bar_w, 24), border_radius=4)
            fill_w = int(bar_w * (self.boss.hp / self.boss.max_hp))
            pygame.draw.rect(surf, (255, 55, 105, 240), (bx + 2, by + 2, max(0, fill_w - 4), 20), border_radius=3)
            b_lbl = self.font_hud.render(
                f"THE COMPILER [P{self.boss.phase}/3]  HP: {self.boss.hp}/{self.boss.max_hp}",
                True,
                (255, 245, 250),
            )
            surf.blit(b_lbl, (WIDTH // 2 - b_lbl.get_width() // 2, by + 4))

            if self.boss.club_active:
                v0, v1, v2, v3 = self.boss.club_quad()
                cx_c = (v0[0] + v2[0]) * 0.5
                cy_c = (v0[1] + v2[1]) * 0.5
                lbl = self.font_block.render("WARNING!", True, (255, 255, 255))
                rot = pygame.transform.rotate(lbl, -math.degrees(self.boss.club_angle))
                surf.blit(rot, (cx_c - rot.get_width() * 0.5, cy_c - rot.get_height() * 0.5))

            for node in self.boss.nodes:
                if node.alive:
                    ntxt = self.font_sub.render("REFACTOR", True, (180, 255, 220))
                    surf.blit(ntxt, (node.x - ntxt.get_width() * 0.5, node.y - 38))

        for rp in self.physics.dynamic_polys:
            if rp.label and math.isfinite(rp.x) and math.isfinite(rp.y) and math.isfinite(rp.angle):
                ang_deg = -math.degrees(rp.angle)
                font = self.font_proj if rp.lethal_projectile else self.font_block
                txt_surf = font.render(rp.label, True, (255, 255, 255))
                rot = pygame.transform.rotate(txt_surf, ang_deg)
                surf.blit(rot, (rp.x - rot.get_width() * 0.5, rp.y - rot.get_height() * 0.5))

        if self.show_telemetry:
            corpses_n = len(self.particles.corpse_rects)
            tel = (
                f"FPS:{fps:5.1f} ({frame_ms:4.1f}ms) | "
                f"GPU Particles:{self.particles.active_count:,}/{MAX_PARTICLES:,} | "
                f"Bodies:{len(self.physics.dynamic_polys)} | "
                f"CorpseCells:{corpses_n} | 240Hz"
            )
            badge = self.font_hud.render(tel, True, (110, 245, 200))
            tel_y = 112 if (lvl.is_boss and self.boss.active and not self.boss.defeated) else 80
            surf.blit(badge, (32, tel_y))

        if self.fake_crash_timer > 0.0:
            box = pygame.Rect(WIDTH // 2 - 220, 96, 440, 128)
            pygame.draw.rect(surf, (238, 238, 242, 240), box, border_radius=6)
            pygame.draw.rect(surf, (180, 40, 60, 255), box, width=3, border_radius=6)
            c1 = self.font_title.render("LAWBREAKER // 404 is not responding", True, (25, 25, 35))
            c2 = self.font_sub.render("Just kidding. Keep jumping!", True, (90, 30, 45))
            surf.blit(c1, (box.centerx - c1.get_width() // 2, box.y + 28))
            surf.blit(c2, (box.centerx - c2.get_width() // 2, box.y + 72))

        if self.mode == "paused":
            dim = pygame.Surface((WIDTH, HEIGHT), pygame.SRCALPHA)
            dim.fill((8, 12, 22, 185))
            surf.blit(dim, (0, 0))
            panel = pygame.Rect(WIDTH // 2 - 260, 170, 520, 360)
            pygame.draw.rect(surf, (18, 24, 38, 240), panel, border_radius=10)
            pygame.draw.rect(surf, (95, 255, 210, 230), panel, width=2, border_radius=10)
            phdr = self.font_banner.render("PAUSED", True, (95, 255, 210))
            psub = self.font_sub.render(lvl.name, True, (165, 185, 220))
            surf.blit(phdr, (panel.centerx - phdr.get_width() // 2, panel.y + 26))
            surf.blit(psub, (panel.centerx - psub.get_width() // 2, panel.y + 72))
            pitems = self._pause_menu_items()
            self.pause_cursor = self.pause_cursor % len(pitems)
            for i, (_act, label) in enumerate(pitems):
                sel = i == self.pause_cursor
                col = (95, 255, 210) if sel else (210, 222, 245)
                prefix = "> " if sel else "  "
                txt = self.font_title.render(prefix + label, True, col)
                tx = int(panel.centerx - txt.get_width() * 0.5)
                ty = panel.y + 124 + i * 52
                surf.blit(txt, (tx, ty))
                self._menu_hitboxes.append((pygame.Rect(tx - 16, ty - 4, txt.get_width() + 32, txt.get_height() + 8), i))
            return

        if self.mode == "victory":
            dim = pygame.Surface((WIDTH, HEIGHT), pygame.SRCALPHA)
            dim.fill((6, 10, 18, 175))
            surf.blit(dim, (0, 0))
            card = pygame.Rect(WIDTH // 2 - 330, 150, 660, 390)
            border_col = (255, 105, 155, 240) if self.impossible_mode else (90, 255, 185, 240)
            pygame.draw.rect(surf, (15, 21, 34, 242), card, border_radius=12)
            pygame.draw.rect(surf, border_col, card, width=3, border_radius=12)

            if self.sandbox_mode:
                mode_tag = "PARTICLE SANDBOX"
                hdr_txt = "SANDBOX RUN COMPLETE!"
            elif self.impossible_mode:
                mode_tag = "IMPOSSIBLE MODE"
                hdr_txt = "IMPOSSIBLE MODE CONQUERED!!"
            else:
                mode_tag = "STANDARD CAMPAIGN"
                hdr_txt = "200 OK // COMPILER DEFEATED!"

            overall_rank = "S" if self.run_deaths == 0 else ("A" if self.run_deaths <= 8 else ("B" if self.run_deaths <= 25 else "C"))
            v1 = self.font_banner.render(hdr_txt, True, (90, 255, 185) if not self.impossible_mode else (255, 115, 165))
            v_mode = self.font_hud.render(f"MODE: {mode_tag}   |   STAGES: {len(self.levels)}/{len(self.levels)}", True, (165, 190, 225))
            v_rank = self.font_hero.render(f"RANK {overall_rank}", True, (255, 220, 95))
            v_stats = self.font_title.render(
                f"CLEAR TIME: {self.total_time:.2f}s   |   RUN DEATHS: {self.run_deaths}",
                True,
                (240, 248, 255),
            )
            v_tot = self.font_sub.render(
                f"Career Deaths ({mode_tag}): {self.deaths}",
                True,
                (170, 185, 215),
            )
            v_foot = self.font_hud.render("R: Play Again   |   Esc: Title Screen   |   Screenshot to Share!", True, (110, 245, 210))
            surf.blit(v1, (card.centerx - v1.get_width() // 2, card.y + 32))
            surf.blit(v_mode, (card.centerx - v_mode.get_width() // 2, card.y + 84))
            surf.blit(v_rank, (card.centerx - v_rank.get_width() // 2, card.y + 132))
            surf.blit(v_stats, (card.centerx - v_stats.get_width() // 2, card.y + 216))
            surf.blit(v_tot, (card.centerx - v_tot.get_width() // 2, card.y + 266))
            surf.blit(v_foot, (card.centerx - v_foot.get_width() // 2, card.y + 332))
        elif self.toast_timer > 0.0 and self.toast_text:
            alpha = int(min(1.0, self.toast_timer * 2.5) * 255)
            bt = self.font_banner.render(self.toast_text, True, (255, 240, 245))
            bt.set_alpha(alpha)
            surf.blit(bt, (WIDTH * 0.5 - bt.get_width() * 0.5, 114))

    def _activate_title_item(self, idx: int) -> bool:
        items = self._title_menu_items()
        action, _ = items[idx % len(items)]
        if action == "continue":
            self.impossible_mode = False
            self.sandbox_mode = False
            self.run_deaths = 0
            self.deaths = self.save_data.total_deaths
            self.mode = "playing"
            target_lvl = min(self.save_data.last_level, len(self.levels) - 1)
            self.total_time = self.save_data.campaign_time
            self._load_level(target_lvl, clear_corpses=True)
        elif action == "new_game":
            self.impossible_mode = False
            self.sandbox_mode = False
            self.run_deaths = 0
            self.deaths = self.save_data.total_deaths
            self.mode = "playing"
            self.total_time = 0.0
            self.save_data.last_level = 0
            self.save_data.campaign_time = 0.0
            self.save_data.save()
            self._load_level(0, clear_corpses=True)
        elif action == "continue_impossible":
            self.impossible_mode = True
            self.sandbox_mode = False
            self.run_deaths = 0
            self.deaths = self.save_data.impossible_deaths
            self.mode = "playing"
            target_lvl = min(self.save_data.impossible_last_level, len(self.levels) - 1)
            self.total_time = self.save_data.impossible_time
            self._load_level(target_lvl, clear_corpses=True)
        elif action == "new_impossible":
            self.impossible_mode = True
            self.sandbox_mode = False
            self.run_deaths = 0
            self.deaths = self.save_data.impossible_deaths
            self.mode = "playing"
            self.total_time = 0.0
            self.save_data.impossible_last_level = 0
            self.save_data.impossible_time = 0.0
            self.save_data.save()
            self._load_level(0, clear_corpses=True)
        elif action == "level_select":
            self.sandbox_mode = False
            self.level_select_impossible = self.impossible_mode
            cur_last = self.save_data.impossible_last_level if self.level_select_impossible else self.save_data.last_level
            self.level_select_cursor = min(cur_last, len(self.levels) - 1)
            self.mode = "level_select"
        elif action == "sandbox":
            self.impossible_mode = False
            self.sandbox_mode = True
            self.run_deaths = 0
            self.mode = "playing"
            self._load_level(0, clear_corpses=True)
            self.particles.spawn_burst(
                640.0,
                220.0,
                count=25_000,
                speed_min=60.0,
                speed_max=580.0,
                color_a=(0.25, 0.90, 1.0, 1.0),
                color_b=(1.0, 0.25, 0.65, 1.0),
                life_range=(99.0, 99.0),
                kind=KIND_PERSISTENT_CORPSE,
                spread_xy=(280.0, 50.0),
            )
            self._show_toast("SANDBOX: 25,000 GPU PARTICLES!", 1.8)
        elif action == "settings":
            self._settings_return_mode = "title"
            self.mode = "settings"
        elif action == "quit":
            return False
        return True

    def _adjust_setting(self, idx: int, delta: int) -> None:
        items = self._settings_items()
        key, _ = items[idx % len(items)]
        if key == "music_vol":
            new_v = round((self.audio.music_volume + 0.1 * delta) % 1.1, 1) if delta > 0 else max(0.0, round(self.audio.music_volume - 0.1, 1))
            self.audio.set_volumes(new_v, self.audio.sfx_volume)
            self.save_data.music_volume = self.audio.music_volume
        elif key == "sfx_vol":
            new_v = round((self.audio.sfx_volume + 0.1 * delta) % 1.1, 1) if delta > 0 else max(0.0, round(self.audio.sfx_volume - 0.1, 1))
            self.audio.set_volumes(self.audio.music_volume, new_v)
            self.save_data.sfx_volume = self.audio.sfx_volume
            self.audio.play("jump")
        elif key == "shake":
            steps = [0.0, 0.5, 1.0]
            cur_i = min(range(len(steps)), key=lambda i: abs(steps[i] - self.shake_scale))
            self.shake_scale = steps[(cur_i + delta) % len(steps)]
            self.save_data.shake_scale = self.shake_scale
        elif key == "ghost":
            self.show_ghost = not self.show_ghost
            self.save_data.show_ghost = self.show_ghost
        elif key == "jump_up":
            self.jump_with_up = not self.jump_with_up
            self.save_data.jump_with_up = self.jump_with_up
        elif key == "fullscreen":
            self._apply_fullscreen(not self.fullscreen)
            self.save_data.fullscreen = self.fullscreen
        elif key == "fake_easy":
            self.fake_easy_mode = not self.fake_easy_mode
            self.save_data.fake_easy_mode = self.fake_easy_mode
            if self.fake_easy_mode:
                self.audio.play("win")
                self._show_toast("EASY MODE ENABLED (FOR THE SPIKES)!", 1.8)
            else:
                self._show_toast("EASY MODE DISABLED", 1.0)
        elif key == "back":
            self.mode = self._settings_return_mode
        self.save_data.save()

    def _read_gamepad(self) -> tuple[float, float, bool]:
        if not self.joysticks:
            return (0.0, 0.0, False)
        js = self.joysticks[0]
        try:
            ax = js.get_axis(0) if js.get_numaxes() > 0 else 0.0
            ay = js.get_axis(1) if js.get_numaxes() > 1 else 0.0
            if abs(ax) < 0.22:
                ax = 0.0
            if abs(ay) < 0.22:
                ay = 0.0
            if js.get_numhats() > 0:
                hx, hy = js.get_hat(0)
                if hx != 0:
                    ax = float(hx)
                if hy != 0:
                    ay = float(-hy)
            jump_h = bool(js.get_numbuttons() > 0 and js.get_button(0))
            return (ax, ay, jump_h)
        except pygame.error:
            return (0.0, 0.0, False)

    def run(self) -> None:
        running = True
        sim_accum = 0.0
        part_accum = 0.0
        elapsed = 0.0
        prev_t = time.perf_counter()
        self._sticky_guard.suppress()

        while running:
            if self.updater.launch_swap_and_should_exit():
                running = False
                break
            now = time.perf_counter()
            raw_dt = min(0.05, now - prev_t)
            prev_t = now

            jump_pressed = False
            dash_pressed = False

            for event in pygame.event.get():
                if event.type == pygame.QUIT:
                    running = False
                elif event.type == pygame.WINDOWFOCUSGAINED:
                    self._sticky_guard.suppress()
                elif event.type == pygame.WINDOWFOCUSLOST:
                    self._sticky_guard.restore()
                elif event.type == pygame.JOYBUTTONDOWN:
                    if self.mode == "playing":
                        if event.button in (0, 2):
                            jump_pressed = True
                        elif event.button in (1, 3, 4, 5):
                            dash_pressed = True
                elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 3:
                    if self.mode == "playing":
                        dash_pressed = True
                elif event.type == pygame.MOUSEMOTION:
                    hx, hy = self._to_hud_coords(event.pos)
                    for rect, idx in self._menu_hitboxes:
                        if rect.collidepoint(hx, hy):
                            if self.mode == "title":
                                items = self._title_menu_items()
                                act, _ = items[idx % len(items)]
                                if act == "quit" and self.save_data.impossible_deaths >= 10 and not self._quit_dodged:
                                    self._quit_dodged = True
                                    self._quit_dodge_offset = 210
                                    self.audio.play("warp")
                                    self._show_toast("NICE TRY — NO ESCAPE!", 1.3)
                                else:
                                    self.menu_cursor = idx
                            elif self.mode == "level_select":
                                self.level_select_cursor = idx
                            elif self.mode == "settings":
                                self.settings_cursor = idx
                            elif self.mode == "paused":
                                self.pause_cursor = idx
                elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                    hx, hy = self._to_hud_coords(event.pos)
                    handled_upd = False
                    if self.mode == "title":
                        for urect, uact in self._update_hitboxes:
                            if urect.collidepoint(hx, hy):
                                handled_upd = True
                                if uact == "update":
                                    self.updater.start_download_and_stage()
                                elif uact == "later":
                                    self.updater.dismiss()
                                elif uact == "check":
                                    self.updater.start_check_async(manual=True)
                                break
                    if handled_upd:
                        continue
                    for rect, idx in self._menu_hitboxes:
                        if rect.collidepoint(hx, hy):
                            if self.mode == "title":
                                self.menu_cursor = idx
                                if not self._activate_title_item(idx):
                                    running = False
                            elif self.mode == "level_select":
                                self.level_select_cursor = idx
                                cap = self.save_data.impossible_highest if self.level_select_impossible else self.save_data.highest_unlocked
                                if idx <= cap:
                                    self.impossible_mode = self.level_select_impossible
                                    self.deaths = self.save_data.impossible_deaths if self.impossible_mode else self.save_data.total_deaths
                                    self.mode = "playing"
                                    self._load_level(idx, clear_corpses=True)
                                else:
                                    self.audio.play("hit")
                                    self._show_toast("LOCKED — Press U to Unlock All", 1.5)
                            elif self.mode == "settings":
                                self.settings_cursor = idx
                                self._adjust_setting(idx, 1)
                            elif self.mode == "paused":
                                self.pause_cursor = idx
                                self._activate_pause_item(idx)
                            break
                elif event.type == pygame.KEYDOWN:
                    if event.key == pygame.K_F11:
                        self._apply_fullscreen(not self.fullscreen)
                        self.save_data.fullscreen = self.fullscreen
                        self.save_data.save()
                    elif event.key == pygame.K_m:
                        muted = self.audio.toggle_mute()
                        self.save_data.muted = muted
                        self.save_data.save()
                        self._show_toast("MUTED" if muted else "AUDIO ON", 0.9)
                    elif self.mode == "title":
                        items = self._title_menu_items()
                        if event.key in (pygame.K_UP, pygame.K_w):
                            self.menu_cursor = (self.menu_cursor - 1) % len(items)
                        elif event.key in (pygame.K_DOWN, pygame.K_s):
                            self.menu_cursor = (self.menu_cursor + 1) % len(items)
                        elif event.key in (pygame.K_RETURN, pygame.K_SPACE):
                            if not self._activate_title_item(self.menu_cursor):
                                running = False
                        elif event.key == pygame.K_ESCAPE:
                            running = False
                    elif self.mode == "level_select":
                        if event.key == pygame.K_TAB:
                            self.level_select_impossible = not self.level_select_impossible
                        elif event.key in (pygame.K_UP, pygame.K_w):
                            self.level_select_cursor = (self.level_select_cursor - 1) % len(self.levels)
                        elif event.key in (pygame.K_DOWN, pygame.K_s):
                            self.level_select_cursor = (self.level_select_cursor + 1) % len(self.levels)
                        elif event.key == pygame.K_u:
                            if self.level_select_impossible:
                                self.save_data.impossible_highest = len(self.levels) - 1
                            else:
                                self.save_data.highest_unlocked = len(self.levels) - 1
                            self.save_data.save()
                            self.audio.play("win")
                            self._show_toast("ALL 10 STAGES UNLOCKED!", 1.4)
                        elif event.key in (pygame.K_RETURN, pygame.K_SPACE):
                            cap = self.save_data.impossible_highest if self.level_select_impossible else self.save_data.highest_unlocked
                            if self.level_select_cursor <= cap:
                                self.impossible_mode = self.level_select_impossible
                                self.deaths = self.save_data.impossible_deaths if self.impossible_mode else self.save_data.total_deaths
                                self.mode = "playing"
                                self._load_level(self.level_select_cursor, clear_corpses=True)
                            else:
                                self.audio.play("hit")
                                self._show_toast("LOCKED — Press U to Unlock All", 1.5)
                        elif event.key == pygame.K_ESCAPE:
                            self.mode = "title"
                    elif self.mode == "settings":
                        items = self._settings_items()
                        if event.key in (pygame.K_UP, pygame.K_w):
                            self.settings_cursor = (self.settings_cursor - 1) % len(items)
                        elif event.key in (pygame.K_DOWN, pygame.K_s):
                            self.settings_cursor = (self.settings_cursor + 1) % len(items)
                        elif event.key in (pygame.K_RIGHT, pygame.K_d, pygame.K_RETURN, pygame.K_SPACE):
                            self._adjust_setting(self.settings_cursor, 1)
                        elif event.key in (pygame.K_LEFT, pygame.K_a):
                            self._adjust_setting(self.settings_cursor, -1)
                        elif event.key == pygame.K_ESCAPE:
                            self.mode = self._settings_return_mode
                    elif self.mode == "paused":
                        pitems = self._pause_menu_items()
                        if event.key in (pygame.K_UP, pygame.K_w):
                            self.pause_cursor = (self.pause_cursor - 1) % len(pitems)
                        elif event.key in (pygame.K_DOWN, pygame.K_s):
                            self.pause_cursor = (self.pause_cursor + 1) % len(pitems)
                        elif event.key in (pygame.K_RETURN, pygame.K_SPACE):
                            self._activate_pause_item(self.pause_cursor)
                        elif event.key == pygame.K_r:
                            self.mode = "playing"
                            self._load_level(self.level_idx, clear_corpses=False)
                        elif event.key == pygame.K_ESCAPE:
                            self.mode = "playing"
                    else:
                        if event.key in (pygame.K_a, pygame.K_LEFT):
                            self._last_horiz_dir = -1
                        elif event.key in (pygame.K_d, pygame.K_RIGHT):
                            self._last_horiz_dir = 1
                        if event.key in (pygame.K_w, pygame.K_UP):
                            self._last_vert_dir = -1
                        elif event.key in (pygame.K_s, pygame.K_DOWN):
                            self._last_vert_dir = 1

                        if event.key == pygame.K_ESCAPE:
                            if self.mode == "victory":
                                self._exit_playing_to_title()
                            else:
                                self._restore_window_pos()
                                self.pause_cursor = 0
                                self.mode = "paused"
                        elif event.key in (pygame.K_SPACE, pygame.K_z) or (self.jump_with_up and event.key in (pygame.K_w, pygame.K_UP)):
                            jump_pressed = True
                        elif event.key in (pygame.K_LSHIFT, pygame.K_RSHIFT, pygame.K_e, pygame.K_j, pygame.K_x, pygame.K_k):
                            dash_pressed = True
                        elif event.key == pygame.K_h and self.impossible_mode:
                            self.show_heatmap = not self.show_heatmap
                            self._show_toast("DEATH HEATMAP ON" if self.show_heatmap else "DEATH HEATMAP OFF", 0.9)
                        elif event.key == pygame.K_r:
                            if self.mode == "victory":
                                self.mode = "playing"
                                self.run_deaths = 0
                                self.total_time = 0.0
                                if not self.sandbox_mode:
                                    if self.impossible_mode:
                                        self.save_data.impossible_last_level = 0
                                        self.save_data.impossible_time = 0.0
                                    else:
                                        self.save_data.last_level = 0
                                        self.save_data.campaign_time = 0.0
                                    self.save_data.save()
                                self._load_level(0, clear_corpses=True)
                            else:
                                self._load_level(self.level_idx, clear_corpses=False)
                        elif event.key == pygame.K_F2:
                            if self.sandbox_mode:
                                self.mode = "playing"
                                self._load_level(self.level_idx + 1, clear_corpses=True)
                            else:
                                self._show_toast("Stage Skip is only in Particle Sandbox!", 1.3)
                        elif event.key == pygame.K_F3:
                            self.show_telemetry = not self.show_telemetry
                        elif event.key == pygame.K_g:
                            self.show_ghost = not self.show_ghost
                            self.save_data.show_ghost = self.show_ghost
                            self.save_data.save()
                        elif event.key == pygame.K_F5:
                            if self.sandbox_mode:
                                self.particles.spawn_burst(
                                    WIDTH * 0.5,
                                    HEIGHT * 0.25,
                                    count=15_000,
                                    speed_min=80.0,
                                    speed_max=640.0,
                                    color_a=(0.25, 0.90, 1.0, 1.0),
                                    color_b=(1.0, 0.25, 0.65, 1.0),
                                    size_range=(2.5, 5.5),
                                    life_range=(99.0, 99.0),
                                    kind=KIND_PERSISTENT_CORPSE,
                                    spread_xy=(220.0, 40.0),
                                    up_bias=0.0,
                                )
                                self._show_toast("+15,000 COLLIDING GPU PARTICLES!", 1.3)
                            else:
                                self._show_toast("Particle Burst is only in Particle Sandbox!", 1.3)

            keys = pygame.key.get_pressed()
            left_h = bool(keys[pygame.K_a] or keys[pygame.K_LEFT])
            right_h = bool(keys[pygame.K_d] or keys[pygame.K_RIGHT])
            if left_h and right_h:
                move_x = float(self._last_horiz_dir)
            else:
                move_x = float(right_h) - float(left_h)

            up_h = bool(keys[pygame.K_w] or keys[pygame.K_UP])
            down_h = bool(keys[pygame.K_s] or keys[pygame.K_DOWN])
            if up_h and down_h:
                move_y = float(self._last_vert_dir)
            else:
                move_y = float(down_h) - float(up_h)

            jump_held = bool(keys[pygame.K_SPACE] or keys[pygame.K_z] or (self.jump_with_up and up_h))

            g_ax, g_ay, g_jh = self._read_gamepad()
            if abs(g_ax) > 0.1:
                move_x = g_ax
            if abs(g_ay) > 0.1:
                move_y = g_ay
            jump_held = jump_held or g_jh

            if self.scrambled_active:
                move_x = -move_x

            lvl = self.levels[self.level_idx]
            if self.mode == "playing":
                self.total_time += raw_dt
                self.level_time += raw_dt

            is_paused_overlay = self.mode == "paused" or (self.mode == "settings" and self._settings_return_mode == "paused")
            if self.hitstop_timer > 0.0:
                self.hitstop_timer -= raw_dt
                dt_eff = 0.0
            elif is_paused_overlay:
                dt_eff = 0.0
            else:
                dt_eff = raw_dt

            elapsed += dt_eff
            self.toast_timer = max(0.0, self.toast_timer - raw_dt)
            self.fake_crash_timer = max(0.0, self.fake_crash_timer - raw_dt)
            self.shake_mag = max(0.0, self.shake_mag - raw_dt * 38.0)
            self.glitch_mag = max(0.0, self.glitch_mag - raw_dt * 2.8)
            self.warp_pulse = max(0.0, self.warp_pulse - raw_dt * 2.2)
            self.tilt_rad += (self.target_tilt_rad - self.tilt_rad) * min(1.0, raw_dt * 6.0)
            target_mirror = 1.0 if (self.impossible_mode and self.mirror_active and self.mode == "playing") else 0.0
            self.mirror_blend += (target_mirror - self.mirror_blend) * min(1.0, raw_dt * 10.0)
            self.rage_level = max(0.0, self.rage_level - raw_dt * 0.015)

            # Angry steam particles when Rage >= 45%
            if self.mode == "playing" and self.impossible_mode and self.player.alive and self.rage_level >= 0.45:
                self._rage_steam_cd -= raw_dt
                if self._rage_steam_cd <= 0.0:
                    self._rage_steam_cd = 0.08
                    pcx, pcy = self.player.center()
                    self.particles.spawn_burst(
                        pcx, pcy - 14.0, count=8, speed_min=20.0, speed_max=80.0,
                        color_a=(1.0, 0.25, 0.15, 0.85), color_b=(1.0, 0.65, 0.15, 0.75),
                        life_range=(0.2, 0.45), up_bias=-110.0,
                    )

            if self.mode == "playing" and lvl.window_troll and not self.fullscreen and self.window is not None and self.home_win_pos is not None:
                self._win_shake_accum += raw_dt
                if self._win_shake_accum >= 1.0 / 30.0:
                    self._win_shake_accum = 0.0
                    try:
                        w_shake = int((6 + self.shake_mag * 0.7) * self.shake_scale)
                        self.window.position = (
                            self.home_win_pos[0] + int(math.sin(elapsed * 26.0) * w_shake),
                            self.home_win_pos[1] + int(math.cos(elapsed * 31.0) * (w_shake // 2)),
                        )
                    except Exception:
                        pass

            if self.mode == "playing" and not self.player.alive:
                self.respawn_timer -= raw_dt
                if self.respawn_timer <= 0.0:
                    self._load_level(self.level_idx, clear_corpses=False)

            holes = self._active_black_holes(lvl, elapsed)
            hole_forces = [(hx, hy, hs) for hx, hy, hs, _ in holes]

            sim_accum += dt_eff
            dash_impulse: tuple[float, float, float, float] | None = None
            rideables = self.physics.get_rideable_aabbs()

            if self.mode == "playing":
                transitioned = False
                while sim_accum >= SIM_DT and self.mode == "playing":
                    sim_accum -= SIM_DT
                    lvl = self.levels[self.level_idx]
                    self._step_traps_and_platforms(SIM_DT, lvl)
                    rideables = self.physics.get_rideable_aabbs()

                    active_plats = [p for p in self.platforms if not p.broken]
                    corpse_rects = self.particles.corpse_rects
                    solid_rects = (
                        [(p.x, p.y, p.w, p.h) for p in active_plats]
                        + [(rx, ry, rw, rh) for rx, ry, rw, rh, _ in rideables]
                        + corpse_rects
                    )
                    plat_deltas = (
                        [(p.dx, p.dy) for p in active_plats]
                        + [(0.0, 0.0)] * (len(rideables) + len(corpse_rects))
                    )

                    inp = PlayerInput(
                        move_x=move_x,
                        move_y=move_y,
                        jump_pressed=jump_pressed,
                        jump_held=jump_held,
                        dash_pressed=dash_pressed,
                    )
                    jump_pressed = False
                    dash_pressed = False

                    prev_on_ground = self.player.on_ground
                    self.player.step(SIM_DT, inp, solid_rects, plat_deltas, hole_forces, seesaws=self.physics.seesaws)

                    if self.player.just_jumped:
                        self.audio.play("jump")
                        cx, cy = self.player.center()
                        self.particles.spawn_burst(
                            cx,
                            cy + 10.0 * self.player.gravity_sign,
                            count=24,
                            speed_min=40.0,
                            speed_max=160.0,
                            color_a=(0.75, 0.95, 1.0, 0.9),
                            color_b=(0.25, 0.85, 1.0, 0.9),
                            life_range=(0.2, 0.45),
                        )
                    if self.player.just_dashed:
                        self.audio.play("dash")
                        self.shake_mag = max(self.shake_mag, 4.5)
                        cx, cy = self.player.center()
                        dash_impulse = (cx, cy, 165.0, 460.0)
                        self.particles.spawn_burst(
                            cx,
                            cy,
                            count=65,
                            speed_min=80.0,
                            speed_max=300.0,
                            color_a=(0.15, 0.95, 1.0, 1.0),
                            color_b=(0.95, 0.40, 1.0, 1.0),
                            life_range=(0.25, 0.6),
                        )

                    if lvl.is_boss:
                        pcx, pcy = self.player.center()
                        b_ev = self.boss.step(SIM_DT, pcx, pcy, self.particles, self.physics)
                        if b_ev == "hit":
                            self.audio.play("hit")
                            self.shake_mag = 10.0
                            self._show_toast("REFACTORED! BOSS DAMAGED", 1.1)
                        elif b_ev == "slam":
                            self.audio.play("slam")
                            self.shake_mag = 14.0
                            self._show_toast("PHASE 2: WARNING BAR UNLEASHED!", 1.7)
                        elif b_ev == "phase3":
                            self.audio.play("slam")
                            self.shake_mag = 16.0
                            self.warp_pulse = 0.85
                            self._show_toast("FINAL PHASE: DODGE THE LASER!", 1.9)
                        elif b_ev == "defeated":
                            self.audio.play("win")
                            self.shake_mag = 18.0
                            self.warp_pulse = 1.0
                            self._show_toast("COMPILER CRASHED! ENTER EXIT!", 2.5)

                    if self._check_hazards_and_goals(lvl, holes, rideables, prev_on_ground=prev_on_ground):
                        transitioned = True
                        sim_accum = 0.0
                        break

                    for hx, hy, hs, _ in holes:
                        self.physics.apply_black_hole(hx, hy, hs, SIM_DT)
                    self.physics.step(SIM_DT, HEIGHT)

                if not transitioned and self.player.alive:
                    self.curr_ghost.append((self.player.x, self.player.y))
                    self.ghost_frame_idx += 1
            else:
                sim_accum = 0.0

            lvl = self.levels[self.level_idx]
            overlay = self._current_overlay()
            holes = self._active_black_holes(lvl, elapsed)
            rideables = self.physics.get_rideable_aabbs()

            # Corpse-spitting pit vortex impulse in Impossible Stage 6
            if self.mode == "playing" and overlay is not None and overlay.corpse_vortex_pit is not None:
                self._vortex_pulse_cd -= raw_dt
                if self._vortex_pulse_cd <= 0.0:
                    self._vortex_pulse_cd = 0.35
                    vx, vy = overlay.corpse_vortex_pit
                    dash_impulse = (vx, vy + 20.0, 145.0, 520.0)

            part_accum += dt_eff
            active_plats = [p for p in self.platforms if not p.broken]
            seesaw_slices = [sl for sw in self.physics.seesaws for sl in sw.collider_slices(5)]
            all_colliders = (
                [(p.x, p.y, p.w, p.h) for p in active_plats]
                + [(rx, ry, rw, rh) for rx, ry, rw, rh, _ in rideables]
                + seesaw_slices
            )
            plat_np = np.array(all_colliders, dtype=np.float32) if all_colliders else np.zeros((0, 4), dtype=np.float32)
            num_plat_col = self.particles.sync_platforms(plat_np)

            while part_accum >= PARTICLE_DT:
                part_accum -= PARTICLE_DT
                self.particles.step(
                    plat_np,
                    holes,
                    0.0,
                    980.0 * self.player.gravity_sign,
                    PARTICLE_DT,
                    float(WIDTH),
                    float(HEIGHT),
                    impulse=dash_impulse,
                    player_box=self.player.rect() if self.mode == "playing" and self.player.alive else (0.0, 0.0, 0.0, 0.0),
                    spawn_xy=lvl.spawn,
                )
                dash_impulse = None

            eff_shake = self.shake_mag * self.shake_scale
            shake_xy = (
                self._rng.uniform(-eff_shake, eff_shake),
                self._rng.uniform(-eff_shake, eff_shake),
            )
            chaos = min(1.0, self.glitch_mag + (0.35 if self.player.gravity_sign < 0.0 else 0.0))
            crack_active = 1.0 if (self.impossible_mode and self.save_data.impossible_deaths >= 15 and self.mode != "victory") else 0.0

            self._draw_world(lvl, elapsed, holes, rideables)
            fps = self.clock.get_fps()
            frame_ms = raw_dt * 1000.0
            self._draw_hud(lvl, fps, frame_ms, rideables)
            lights = self._build_lights(lvl, holes)

            self.renderer.render_frame(
                time_sec=elapsed,
                shake=shake_xy,
                grav_sign=self.player.gravity_sign,
                chaos=chaos,
                glitch=self.glitch_mag,
                warp_pulse=self.warp_pulse,
                tilt_rad=self.tilt_rad,
                holes_list=holes,
                lights=lights,
                particle_ssbo=self.particles.ssbo,
                plat_ssbo=self.particles.plat_ssbo,
                num_platforms=num_plat_col,
                max_particles=MAX_PARTICLES,
                hud_surface=self.hud_surface,
                mirror=self.mirror_blend,
                crack=crack_active,
            )

            pygame.display.flip()
            self.clock.tick(120)

        if self.mode == "playing" and not self.sandbox_mode:
            if self.impossible_mode:
                self.save_data.impossible_last_level = self.level_idx
                self.save_data.impossible_time = self.total_time
            else:
                self.save_data.last_level = self.level_idx
                self.save_data.campaign_time = self.total_time
            self.save_data.save()
        self._sticky_guard.restore()
        self._apply_fullscreen(False)
        self._restore_window_pos()
        pygame.quit()
