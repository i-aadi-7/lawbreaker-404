"""240Hz Celeste-grade platformer controller: SOCD-ready, apex hang, corner nudge, dash buffer & wall coyote."""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from break_physics.physics_traps import Seesaw


@dataclass
class PlayerInput:
    move_x: float = 0.0
    move_y: float = 0.0
    jump_pressed: bool = False
    jump_held: bool = False
    dash_pressed: bool = False


class Player:
    """Tight precision controller with corner nudging, apex hang-time, dash buffer, wall coyote, and wavedash."""

    WIDTH = 22.0
    HEIGHT = 28.0

    RUN_SPEED = 325.0
    GROUND_ACCEL = 3200.0
    GROUND_TURN_DECEL = 7800.0
    GROUND_STOP_DECEL = 5400.0
    AIR_ACCEL = 2450.0
    AIR_TURN_DECEL = 4400.0
    AIR_STOP_DECEL = 1650.0
    AIR_OVER_SPEED_DECEL = 650.0

    GRAVITY = 1480.0
    APEX_GRAVITY_MULT = 0.52
    APEX_VY_THRESHOLD = 95.0
    FALL_GRAVITY_MULT = 1.42
    MAX_FALL_SPEED = 860.0
    WALL_SLIDE_SPEED = 115.0

    JUMP_SPEED = 590.0
    WALL_JUMP_VX = 365.0
    WALL_JUMP_VY = 565.0
    WAVEDASH_VX = 485.0

    DASH_SPEED = 710.0
    DASH_DURATION = 0.145
    DASH_COOLDOWN = 0.075

    COYOTE_TIME = 0.11
    WALL_COYOTE_TIME = 0.09
    JUMP_BUFFER = 0.12
    DASH_BUFFER = 0.11
    CORNER_NUDGE = 6.0
    LEDGE_STEP_UP = 5.0

    def __init__(self, x: float, y: float, gravity_sign: float = 1.0, max_dashes: int = 1) -> None:
        self.x = x
        self.y = y
        self.vx = 0.0
        self.vy = 0.0
        self.gravity_sign = gravity_sign

        self.on_ground = False
        self.on_wall = 0
        self.last_wall_dir = 0
        self.wall_coyote_timer = 0.0
        self.facing = 1

        self.coyote_timer = 0.0
        self.jump_buffer_timer = 0.0
        self.dash_buffer_timer = 0.0
        self.dash_timer = 0.0
        self.dash_cooldown = 0.0
        self.max_dashes = max(1, max_dashes)
        self.dashes_left = self.max_dashes
        self.can_dash = True
        self.dash_dir = (1.0, 0.0)
        self.wall_jump_lock = 0.0

        self.alive = True
        self.scale_x = 1.0
        self.scale_y = 1.0
        self.trail: list[tuple[float, float, float]] = []

        self.just_jumped = False
        self.just_dashed = False
        self.landed_platform_idx: int | None = None

    def rect(self) -> tuple[float, float, float, float]:
        return (self.x, self.y, self.WIDTH, self.HEIGHT)

    def center(self) -> tuple[float, float]:
        return (self.x + self.WIDTH * 0.5, self.y + self.HEIGHT * 0.5)

    def bounce(self, speed: float = 920.0) -> None:
        """Launches the player opposite to current gravity (used by trampoline bait)."""
        g_dir = 1.0 if self.gravity_sign >= 0.0 else -1.0
        self.vy = -g_dir * speed
        self.on_ground = False
        self.dashes_left = self.max_dashes
        self.can_dash = True
        self.scale_x = 0.65
        self.scale_y = 1.48

    def _free_at(self, tx: float, ty: float, solid_rects: list[tuple[float, float, float, float]]) -> bool:
        for rx, ry, rw, rh in solid_rects:
            if self._overlaps(tx, ty, self.WIDTH, self.HEIGHT, rx, ry, rw, rh):
                return False
        return True

    def _probe_wall_proximity(self, solid_rects: list[tuple[float, float, float, float]]) -> int:
        """Checks 4px left/right for forgiving wall-jumps even if player drifted slightly."""
        probe = 4.0
        for rx, ry, rw, rh in solid_rects:
            if (self.y + 3.0 < ry + rh) and (self.y + self.HEIGHT - 3.0 > ry):
                if (self.x + self.WIDTH + probe > rx) and (self.x + self.WIDTH <= rx + 6.0):
                    return 1
                if (self.x - probe < rx + rw) and (self.x >= rx + rw - 6.0):
                    return -1
        return 0

    def step(
        self,
        dt: float,
        inp: PlayerInput,
        solid_rects: list[tuple[float, float, float, float]],
        platform_deltas: list[tuple[float, float]],
        black_holes: list[tuple[float, float, float]],
        seesaws: list[Seesaw] | None = None,
    ) -> None:
        self.just_jumped = False
        self.just_dashed = False
        self.landed_platform_idx = None

        if not self.alive:
            return

        g_dir = 1.0 if self.gravity_sign >= 0.0 else -1.0

        if inp.move_x > 0.1:
            self.facing = 1
        elif inp.move_x < -0.1:
            self.facing = -1

        if self.on_ground:
            self.coyote_timer = self.COYOTE_TIME
            self.dashes_left = self.max_dashes
            self.can_dash = True
        else:
            self.coyote_timer = max(0.0, self.coyote_timer - dt)

        # Wall proximity & coyote window
        near_wall = self.on_wall if self.on_wall != 0 else self._probe_wall_proximity(solid_rects)
        if near_wall != 0:
            self.last_wall_dir = near_wall
            self.wall_coyote_timer = self.WALL_COYOTE_TIME
            if self.on_wall != 0:
                self.dashes_left = self.max_dashes
                self.can_dash = True
        else:
            self.wall_coyote_timer = max(0.0, self.wall_coyote_timer - dt)

        if inp.jump_pressed:
            self.jump_buffer_timer = self.JUMP_BUFFER
        else:
            self.jump_buffer_timer = max(0.0, self.jump_buffer_timer - dt)

        if inp.dash_pressed:
            self.dash_buffer_timer = self.DASH_BUFFER
        else:
            self.dash_buffer_timer = max(0.0, self.dash_buffer_timer - dt)

        self.dash_cooldown = max(0.0, self.dash_cooldown - dt)
        self.wall_jump_lock = max(0.0, self.wall_jump_lock - dt)

        # Trigger buffered Dash
        if self.dash_buffer_timer > 0.0 and self.can_dash and self.dash_cooldown <= 0.0:
            dx = inp.move_x
            dy = inp.move_y
            if abs(dx) < 0.05 and abs(dy) < 0.05:
                dx = float(self.facing)
                dy = 0.0
            mag = math.hypot(dx, dy)
            self.dash_dir = (dx / mag, dy / mag)
            self.dash_timer = self.DASH_DURATION
            self.dash_cooldown = self.DASH_DURATION + self.DASH_COOLDOWN
            self.dash_buffer_timer = 0.0
            self.dashes_left = max(0, min(self.dashes_left, self.max_dashes) - 1)
            self.can_dash = self.dashes_left > 0
            self.vx = self.dash_dir[0] * self.DASH_SPEED
            self.vy = self.dash_dir[1] * self.DASH_SPEED
            self.scale_x = 1.38 if abs(self.dash_dir[0]) >= abs(self.dash_dir[1]) else 0.72
            self.scale_y = 0.72 if abs(self.dash_dir[0]) >= abs(self.dash_dir[1]) else 1.38
            self.just_dashed = True

        # Wavedash / Hyperdash jump cancel while dashing near ground
        if self.dash_timer > 0.0 and self.jump_buffer_timer > 0.0 and self.coyote_timer > 0.0 and abs(self.dash_dir[0]) > 0.3:
            self.dash_timer = 0.0
            self.jump_buffer_timer = 0.0
            self.coyote_timer = 0.0
            self.on_ground = False
            self.vx = (1.0 if self.dash_dir[0] > 0.0 else -1.0) * self.WAVEDASH_VX
            self.vy = -g_dir * self.JUMP_SPEED * 0.92
            self.dashes_left = self.max_dashes
            self.can_dash = True
            self.scale_x, self.scale_y = 0.72, 1.35
            self.just_jumped = True

        if self.dash_timer > 0.0:
            self.dash_timer -= dt
            self.vx = self.dash_dir[0] * self.DASH_SPEED
            self.vy = self.dash_dir[1] * self.DASH_SPEED
            if self.dash_timer <= 0.0:
                self.vx *= 0.62
                self.vy *= 0.55
        else:
            target_vx = inp.move_x * self.RUN_SPEED
            if abs(target_vx) < 5.0:
                accel = self.GROUND_STOP_DECEL if self.on_ground else self.AIR_STOP_DECEL
            elif (self.vx * target_vx) < -1.0:
                accel = self.GROUND_TURN_DECEL if self.on_ground else self.AIR_TURN_DECEL
            else:
                accel = self.GROUND_ACCEL if self.on_ground else self.AIR_ACCEL

            if not self.on_ground and abs(self.vy) < self.APEX_VY_THRESHOLD:
                accel *= 1.20
            if self.wall_jump_lock > 0.0:
                accel *= 0.30

            # Preserve wavedash/boost overspeed gracefully in air when holding same direction
            if not self.on_ground and abs(self.vx) > self.RUN_SPEED and (self.vx * target_vx) > 0.0:
                if self.vx > target_vx:
                    self.vx = max(target_vx, self.vx - self.AIR_OVER_SPEED_DECEL * dt)
                else:
                    self.vx = min(target_vx, self.vx + self.AIR_OVER_SPEED_DECEL * dt)
            elif self.vx < target_vx:
                self.vx = min(target_vx, self.vx + accel * dt)
            elif self.vx > target_vx:
                self.vx = max(target_vx, self.vx - accel * dt)

            # Gravity with jump apex hang-time + variable jump cut
            moving_against_gravity = (self.vy * g_dir) < 0.0
            if abs(self.vy) < self.APEX_VY_THRESHOLD and inp.jump_held and not self.on_ground:
                grav_mult = self.APEX_GRAVITY_MULT
            elif moving_against_gravity:
                grav_mult = 1.0 if inp.jump_held else 2.20
            else:
                grav_mult = self.FALL_GRAVITY_MULT

            self.vy += g_dir * self.GRAVITY * grav_mult * dt

            cx, cy = self.center()
            for hx, hy, strength in black_holes:
                dx = hx - cx
                dy = hy - cy
                d2 = dx * dx + dy * dy + 900.0
                if d2 < 390.0 * 390.0:
                    inv_d = 1.0 / math.sqrt(d2)
                    pull = min(2200.0, (strength * 0.48) / d2)
                    self.vx += dx * inv_d * pull * dt
                    self.vy += dy * inv_d * pull * dt

            # Responsive wall slide (only engage slow slide when holding toward wall)
            pressing_into_wall = self.on_wall != 0 and (inp.move_x * self.on_wall) > 0.1
            if pressing_into_wall and not self.on_ground and (self.vy * g_dir) > 0.0:
                if abs(self.vy) > self.WALL_SLIDE_SPEED:
                    self.vy = g_dir * self.WALL_SLIDE_SPEED
            elif (self.vy * g_dir) > self.MAX_FALL_SPEED:
                self.vy = g_dir * self.MAX_FALL_SPEED

            # Jump / Forgiving Wall-Jump
            if self.jump_buffer_timer > 0.0:
                if self.coyote_timer > 0.0:
                    self.vy = -g_dir * self.JUMP_SPEED
                    self.on_ground = False
                    self.coyote_timer = 0.0
                    self.jump_buffer_timer = 0.0
                    self.scale_x, self.scale_y = 0.72, 1.32
                    self.just_jumped = True
                elif self.wall_coyote_timer > 0.0 and self.last_wall_dir != 0:
                    wdir = self.last_wall_dir
                    self.vx = -wdir * self.WALL_JUMP_VX
                    self.vy = -g_dir * self.WALL_JUMP_VY
                    self.facing = -wdir
                    self.wall_jump_lock = 0.11
                    self.wall_coyote_timer = 0.0
                    self.jump_buffer_timer = 0.0
                    self.scale_x, self.scale_y = 0.76, 1.28
                    self.just_jumped = True

        # Move X & Resolve (with 5px Ledge Step-Up Forgiveness)
        was_on_ground = self.on_ground
        stepped_up_idx: int | None = None
        self.x += self.vx * dt
        self.on_wall = 0
        for idx, (rx, ry, rw, rh) in enumerate(solid_rects):
            if self._overlaps(self.x, self.y, self.WIDTH, self.HEIGHT, rx, ry, rw, rh):
                # Step-up onto ledge surface if clipping <= LEDGE_STEP_UP (normal or inverted gravity)
                if g_dir > 0.0 and (self.y + self.HEIGHT) - ry <= self.LEDGE_STEP_UP and self.vy >= -40.0:
                    cand_y = ry - self.HEIGHT
                    if self._free_at(self.x, cand_y, solid_rects):
                        self.y = cand_y
                        self.vy = 0.0
                        stepped_up_idx = idx
                        continue
                elif g_dir < 0.0 and (ry + rh) - self.y <= self.LEDGE_STEP_UP and self.vy <= 40.0:
                    cand_y = ry + rh
                    if self._free_at(self.x, cand_y, solid_rects):
                        self.y = cand_y
                        self.vy = 0.0
                        stepped_up_idx = idx
                        continue

                if self.vx > 0.0:
                    self.x = rx - self.WIDTH
                    self.vx = 0.0
                    self.on_wall = 1
                elif self.vx < 0.0:
                    self.x = rx + rw
                    self.vx = 0.0
                    self.on_wall = -1
                else:
                    if (self.x + self.WIDTH * 0.5) < (rx + rw * 0.5):
                        self.x = rx - self.WIDTH
                        self.on_wall = 1
                    else:
                        self.x = rx + rw
                        self.on_wall = -1

        # Move Y & Resolve (with 6px Upward Corner Correction)
        self.y += self.vy * dt
        self.on_ground = False

        for idx, (rx, ry, rw, rh) in enumerate(solid_rects):
            if self._overlaps(self.x, self.y, self.WIDTH, self.HEIGHT, rx, ry, rw, rh):
                # Corner nudge when moving against gravity (bonking ceiling corner by <= 6px)
                if (self.vy * g_dir) < 0.0:
                    left_clip = (self.x + self.WIDTH) - rx
                    right_clip = (rx + rw) - self.x
                    if 0.0 < left_clip <= self.CORNER_NUDGE and self._free_at(rx - self.WIDTH, self.y, solid_rects):
                        self.x = rx - self.WIDTH
                        continue
                    if 0.0 < right_clip <= self.CORNER_NUDGE and self._free_at(rx + rw, self.y, solid_rects):
                        self.x = rx + rw
                        continue

                if self.vy > 0.0:
                    self.y = ry - self.HEIGHT
                    self.vy = 0.0
                    if g_dir > 0.0:
                        self.on_ground = True
                        self.landed_platform_idx = idx
                        if idx < len(platform_deltas):
                            self.x += platform_deltas[idx][0]
                            self.y += platform_deltas[idx][1]
                elif self.vy < 0.0:
                    self.y = ry + rh
                    self.vy = 0.0
                    if g_dir < 0.0:
                        self.on_ground = True
                        self.landed_platform_idx = idx
                        if idx < len(platform_deltas):
                            self.x += platform_deltas[idx][0]
                            self.y += platform_deltas[idx][1]

        # Seesaw surface collision (normal and inverted gravity)
        if seesaws:
            pcx = self.x + self.WIDTH * 0.5
            if g_dir > 0.0:
                feet = self.y + self.HEIGHT
                for sw in seesaws:
                    if sw.contains_x(pcx):
                        surf_y = sw.surface_y_at(pcx)
                        if feet >= surf_y - 2.0 and feet <= surf_y + 18.0 and self.vy >= -20.0:
                            self.y = surf_y - self.HEIGHT
                            self.vy = 0.0
                            self.on_ground = True
                            sw.add_torque(pcx, 4200.0)
            else:
                feet = self.y
                for sw in seesaws:
                    if sw.contains_x(pcx):
                        bot_y = sw.bottom_y_at(pcx)
                        if feet <= bot_y + 2.0 and feet >= bot_y - 18.0 and self.vy <= 20.0:
                            self.y = bot_y
                            self.vy = 0.0
                            self.on_ground = True
                            sw.add_torque(pcx, -4200.0)

        if stepped_up_idx is not None:
            self.on_ground = True
            if self.landed_platform_idx is None:
                self.landed_platform_idx = stepped_up_idx

        if not was_on_ground and self.on_ground:
            self.scale_x, self.scale_y = 1.28, 0.74

        relax = min(1.0, dt * 16.0)
        self.scale_x += (1.0 - self.scale_x) * relax
        self.scale_y += (1.0 - self.scale_y) * relax

        if self.dash_timer > 0.0:
            self.trail.append((self.x, self.y, 1.0))
            if len(self.trail) > 8:
                self.trail.pop(0)
        elif self.trail:
            self.trail = [(tx, ty, ta - dt * 5.5) for tx, ty, ta in self.trail if ta - dt * 5.5 > 0.0]

    @staticmethod
    def _overlaps(ax: float, ay: float, aw: float, ah: float, bx: float, by: float, bw: float, bh: float) -> bool:
        return (ax < bx + bw) and (ax + aw > bx) and (ay < by + bh) and (ay + ah > by)
