"""Level 10 Boss: THE COMPILER — 3-phase GPU swarm core, sweeping HUD club, laser sweep & orbiting weak points."""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from break_physics.particles import GPUParticleSystem
    from break_physics.physics_traps import PhysicsWorld


def _point_to_segment_dist(px: float, py: float, x0: float, y0: float, x1: float, y1: float) -> float:
    dx = x1 - x0
    dy = y1 - y0
    len_sq = dx * dx + dy * dy
    if len_sq <= 1e-6:
        return math.hypot(px - x0, py - y0)
    t = max(0.0, min(1.0, ((px - x0) * dx + (py - y0) * dy) / len_sq))
    return math.hypot(px - (x0 + t * dx), py - (y0 + t * dy))


@dataclass
class WeakNode:
    x: float
    y: float
    radius: float = 22.0
    alive: bool = True
    phase: float = 0.0
    base_x: float = 0.0
    base_y: float = 0.0
    orbit_rx: float = 0.0
    orbit_ry: float = 10.0
    orbit_speed: float = 1.8

    def __post_init__(self) -> None:
        if self.base_x == 0.0 and self.base_y == 0.0:
            self.base_x = self.x
            self.base_y = self.y


class CompilerBoss:
    """Interactive 3-phase boss firing WARNING volleys, sweeping its HUD bar, and charging a laser beam."""

    LASER_LEN = 1400.0
    LASER_HALF_THICK = 14.0

    def __init__(self) -> None:
        self.active = False
        self.defeated = False
        self.hp = 6
        self.max_hp = 6
        self.phase = 1
        self.x = 640.0
        self.y = 190.0
        self.timer = 0.0
        self.attack_cd = 1.15
        self.swarm_cd = 0.0
        self.hit_flash = 0.0
        self.club_active = False
        self.club_angle = 0.0
        self.club_x = 640.0
        self.club_y = 335.0
        self.club_len = 270.0
        self.club_thick = 24.0
        self.laser_state = "idle"  # "idle" | "charge" | "fire"
        self.laser_timer = 2.2
        self.laser_angle = math.pi * 0.5
        self.laser_sweep_dir = 1.0
        self.nodes: list[WeakNode] = []

    def reset(self) -> None:
        self.active = True
        self.defeated = False
        self.hp = 6
        self.max_hp = 6
        self.phase = 1
        self.x = 640.0
        self.y = 190.0
        self.timer = 0.0
        self.attack_cd = 1.15
        self.swarm_cd = 0.0
        self.hit_flash = 0.0
        self.club_active = False
        self.club_angle = 0.0
        self.club_x = 640.0
        self.club_y = 335.0
        self.laser_state = "idle"
        self.laser_timer = 2.2
        self.laser_angle = math.pi * 0.5
        self.laser_sweep_dir = 1.0
        self.nodes = [
            WeakNode(x=310.0, y=355.0, phase=0.0),
            WeakNode(x=605.0, y=225.0, phase=2.1),
            WeakNode(x=955.0, y=355.0, phase=4.2),
        ]

    def _spawn_volley(self, player_cx: float, player_cy: float, physics: PhysicsWorld, spread_count: int, speed: float) -> None:
        dx = player_cx - self.x
        dy = player_cy - self.y
        base_ang = math.atan2(dy, dx)
        half = (spread_count - 1) * 0.5
        for idx in range(spread_count):
            ang = base_ang + (idx - half) * 0.24
            physics.spawn_boss_projectile(
                self.x,
                self.y + 12.0,
                vx=math.cos(ang) * speed,
                vy=math.sin(ang) * speed - 95.0,
                w=76.0,
                h=24.0,
                label="WARNING",
                ttl=3.4,
            )

    def _spawn_radial_burst(self, physics: PhysicsWorld, count: int = 4, speed: float = 430.0) -> None:
        for i in range(count):
            ang = 0.35 + (math.pi - 0.70) * (i / max(1, count - 1))
            physics.spawn_boss_projectile(
                self.x,
                self.y + 16.0,
                vx=math.cos(ang) * speed,
                vy=math.sin(ang) * speed - 60.0,
                w=76.0,
                h=24.0,
                label="WARNING",
                ttl=3.2,
            )

    def laser_segment(self) -> tuple[float, float, float, float]:
        x1 = self.x + math.cos(self.laser_angle) * self.LASER_LEN
        y1 = self.y + math.sin(self.laser_angle) * self.LASER_LEN
        return (self.x, self.y, x1, y1)

    def step(
        self,
        dt: float,
        player_cx: float,
        player_cy: float,
        particles: GPUParticleSystem,
        physics: PhysicsWorld,
    ) -> str | None:
        """Advances boss 3-phase combat; returns 'hit', 'slam', 'phase3', 'defeated', or None."""
        if not self.active or self.defeated:
            return None

        self.timer += dt
        self.hit_flash = max(0.0, self.hit_flash - dt)

        # Patrol across the upper arena; speed scales with phase
        patrol_spd = 1.05 if self.phase == 1 else (1.35 if self.phase == 2 else 1.55)
        self.x = 640.0 + math.sin(self.timer * patrol_spd) * 320.0
        self.y = 185.0 + math.sin(self.timer * (patrol_spd * 2.1)) * 52.0

        # Animate weak-point nodes along smooth figure-8 orbits
        for n in self.nodes:
            if not n.alive:
                continue
            n.phase += dt * n.orbit_speed
            n.x = n.base_x + math.sin(n.phase) * n.orbit_rx
            n.y = n.base_y + math.sin(n.phase * 2.0) * n.orbit_ry

        # Continuous GPU particle aura around boss core
        self.swarm_cd -= dt
        if self.swarm_cd <= 0.0:
            self.swarm_cd = 0.035 if self.phase >= 2 else 0.045
            col_a = (1.0, 0.18, 0.42, 0.95) if self.phase < 3 else (1.0, 0.55, 0.08, 1.0)
            col_b = (0.72, 0.22, 1.0, 0.95)
            particles.spawn_burst(
                self.x,
                self.y,
                count=42,
                speed_min=35.0,
                speed_max=170.0,
                color_a=col_a,
                color_b=col_b,
                size_range=(3.0, 6.5),
                life_range=(0.25, 0.55),
                spread_xy=(26.0, 26.0),
                up_bias=-35.0,
            )

        # Warning projectile attacks
        self.attack_cd -= dt
        if self.attack_cd <= 0.0 and self.laser_state != "fire":
            if self.phase == 1:
                self.attack_cd = 1.15 if self.hp >= 5 else 0.98
                spread = 1 if self.hp >= 5 else 2
                self._spawn_volley(player_cx, player_cy, physics, spread_count=spread, speed=460.0)
            elif self.phase == 2:
                self.attack_cd = 0.95
                self._spawn_volley(player_cx, player_cy, physics, spread_count=2, speed=520.0)
            else:
                self.attack_cd = 0.85
                self._spawn_volley(player_cx, player_cy, physics, spread_count=3, speed=540.0)

        # Pop expired projectiles into harmless sparks
        while physics.expired_polys:
            ep = physics.expired_polys.pop()
            particles.spawn_burst(
                ep.x,
                ep.y,
                count=45,
                speed_min=40.0,
                speed_max=190.0,
                color_a=(1.0, 0.30, 0.45, 0.9),
                color_b=(1.0, 0.78, 0.25, 0.9),
                life_range=(0.2, 0.45),
            )

        # Phase 2 & 3: Detached HUD HP club sweeps across mid-arena
        if self.club_active:
            sweep_spd = 1.35 if self.phase == 2 else 1.70
            self.club_x = 640.0 + math.sin(self.timer * sweep_spd) * 255.0
            self.club_y = 335.0 + math.cos(self.timer * 1.85) * 65.0
            self.club_angle = self.timer * (2.35 if self.phase == 2 else 2.95)

        # Phase 3: Telegraphed sweeping laser beam
        if self.phase >= 3:
            self.laser_timer -= dt
            if self.laser_state == "idle" and self.laser_timer <= 0.0:
                self.laser_state = "charge"
                self.laser_timer = 0.90
                aim = math.atan2(player_cy - self.y, player_cx - self.x)
                self.laser_sweep_dir = 1.0 if player_cx <= self.x else -1.0
                self.laser_angle = aim - self.laser_sweep_dir * 0.34
            elif self.laser_state == "charge" and self.laser_timer <= 0.0:
                self.laser_state = "fire"
                self.laser_timer = 0.62
            elif self.laser_state == "fire":
                self.laser_angle += self.laser_sweep_dir * 1.15 * dt
                if self.laser_timer <= 0.0:
                    self.laser_state = "idle"
                    self.laser_timer = 2.0

        # Check player breaking weak-point nodes
        for n in self.nodes:
            if not n.alive:
                continue
            if math.hypot(player_cx - n.x, player_cy - n.y) <= n.radius + 18.0:
                n.alive = False
                self.hp -= 1
                self.hit_flash = 0.35
                particles.spawn_burst(
                    n.x,
                    n.y,
                    count=460,
                    speed_min=110.0,
                    speed_max=500.0,
                    color_a=(0.25, 1.0, 0.78, 1.0),
                    color_b=(1.0, 0.90, 0.25, 1.0),
                    life_range=(0.4, 1.0),
                )
                if self.hp <= 0:
                    self.defeated = True
                    self.club_active = False
                    self.laser_state = "idle"
                    particles.spawn_burst(
                        self.x,
                        self.y,
                        count=12_000,
                        speed_min=120.0,
                        speed_max=760.0,
                        color_a=(0.20, 1.0, 0.75, 1.0),
                        color_b=(1.0, 0.30, 0.85, 1.0),
                        size_range=(3.0, 7.0),
                        life_range=(0.9, 2.2),
                    )
                    return "defeated"

                # Wave 1 cleared (hp 6->3) -> Phase 2: Club + 2 orbiting nodes!
                if self.hp == 3 and self.phase == 1:
                    self.phase = 2
                    self.club_active = True
                    self._spawn_radial_burst(physics, count=4, speed=430.0)
                    self.nodes = [
                        WeakNode(x=310.0, y=265.0, phase=0.0, orbit_rx=135.0, orbit_ry=42.0, orbit_speed=1.75),
                        WeakNode(x=970.0, y=265.0, phase=3.14, orbit_rx=135.0, orbit_ry=42.0, orbit_speed=-1.75),
                    ]
                    return "slam"

                # Wave 2 cleared (hp 3->1) -> Phase 3: Laser Sweep + Final Orbiting Node!
                if self.hp == 1 and self.phase == 2:
                    self.phase = 3
                    self.laser_state = "idle"
                    self.laser_timer = 1.4
                    self._spawn_radial_burst(physics, count=5, speed=470.0)
                    self.nodes = [
                        WeakNode(x=640.0, y=215.0, phase=0.0, orbit_rx=280.0, orbit_ry=36.0, orbit_speed=2.05),
                    ]
                    return "phase3"

                return "hit"

        return None

    def check_player_hazard(self, px: float, py: float, pw: float, ph: float) -> str | None:
        if not self.active or self.defeated:
            return None
        pcx = px + pw * 0.5
        pcy = py + ph * 0.5

        if math.hypot(pcx - self.x, pcy - self.y) < 38.0:
            return "DELETED BY THE COMPILER"

        if self.club_active:
            dx = pcx - self.club_x
            dy = pcy - self.club_y
            c = math.cos(-self.club_angle)
            s = math.sin(-self.club_angle)
            lx = dx * c - dy * s
            ly = dx * s + dy * c
            if abs(lx) <= (self.club_len * 0.5 + 8.0) and abs(ly) <= (self.club_thick * 0.5 + 8.0):
                return "SMASHED BY WARNING BAR"

        if self.laser_state == "fire":
            x0, y0, x1, y1 = self.laser_segment()
            if _point_to_segment_dist(pcx, pcy, x0, y0, x1, y1) <= self.LASER_HALF_THICK:
                return "VAPORIZED BY COMPILER BEAM"

        return None

    def club_quad(self) -> list[tuple[float, float]]:
        c = math.cos(self.club_angle)
        s = math.sin(self.club_angle)
        hl = self.club_len * 0.5
        ht = self.club_thick * 0.5
        local = [(-hl, -ht), (hl, -ht), (hl, ht), (-hl, ht)]
        return [(self.club_x + vx * c - vy * s, self.club_y + vx * s + vy * c) for vx, vy in local]
