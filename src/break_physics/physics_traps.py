"""2D Rigid-body SAT impulse solver: stacking shards, seesaws, articulated ragdolls, HUD blocks, and boss traps."""

from __future__ import annotations

from dataclasses import dataclass
import math
import random
from typing import Iterable

import numpy as np


@dataclass
class RigidPoly:
    x: float
    y: float
    vx: float
    vy: float
    angle: float
    ang_vel: float
    mass: float
    restitution: float
    friction: float
    local_verts: list[tuple[float, float]]
    color: tuple[float, float, float, float]
    w: float
    h: float
    rideable: bool = False
    lethal_on_fast_fall: bool = False
    lethal_projectile: bool = False
    label: str = ""
    upright_lock: bool = False
    no_self_collide_group: int = 0
    ttl: float | None = None
    inv_mass: float = 0.0
    inv_inertia: float = 0.0

    def __post_init__(self) -> None:
        self.inv_mass = 0.0 if self.mass <= 0.0 else 1.0 / self.mass
        inertia = self.mass * (self.w * self.w + self.h * self.h) / 12.0
        self.inv_inertia = 0.0 if inertia <= 0.0 else 1.0 / inertia

    def world_verts(self) -> list[tuple[float, float]]:
        c = math.cos(self.angle)
        s = math.sin(self.angle)
        cx, cy = self.x, self.y
        return [(cx + vx * c - vy * s, cy + vx * s + vy * c) for vx, vy in self.local_verts]

    def aabb(self) -> tuple[float, float, float, float]:
        verts = self.world_verts()
        xs = [v[0] for v in verts]
        ys = [v[1] for v in verts]
        min_x, max_x = min(xs), max(xs)
        min_y, max_y = min(ys), max(ys)
        return (min_x, min_y, max_x - min_x, max_y - min_y)


@dataclass
class DistanceJoint:
    a: RigidPoly
    b: RigidPoly
    rest_len: float
    stiffness: float = 0.85


@dataclass
class Seesaw:
    pivot_x: float
    pivot_y: float
    length: float
    thickness: float = 18.0
    angle: float = 0.0
    ang_vel: float = 0.0
    max_angle: float = 0.52  # ~30 degrees
    color: tuple[float, float, float, float] = (0.35, 0.85, 0.72, 1.0)
    external_torque: float = 0.0

    def half_len(self) -> float:
        return self.length * 0.5

    def contains_x(self, px: float) -> bool:
        hl = self.half_len() * math.cos(self.angle) + 8.0
        return abs(px - self.pivot_x) <= hl

    def surface_y_at(self, px: float) -> float:
        dx = px - self.pivot_x
        return self.pivot_y + dx * math.tan(self.angle) - self.thickness * 0.5

    def add_torque(self, world_x: float, force_y: float) -> None:
        self.external_torque += (world_x - self.pivot_x) * force_y

    def step(self, dt: float) -> None:
        # Gentle restoring spring + angular damping with clamped external torque
        clamped_torque = max(-250_000.0, min(250_000.0, self.external_torque))
        spring = -self.angle * 18.0
        inertia = 18000.0
        ang_acc = (clamped_torque / inertia) + spring
        self.ang_vel = max(-6.0, min(6.0, (self.ang_vel + ang_acc * dt) * (0.985 ** (dt * 60.0))))
        self.angle += self.ang_vel * dt
        if not math.isfinite(self.angle):
            self.angle = 0.0
            self.ang_vel = 0.0
        if self.angle > self.max_angle:
            self.angle = self.max_angle
            self.ang_vel = min(0.0, self.ang_vel * -0.25)
        elif self.angle < -self.max_angle:
            self.angle = -self.max_angle
            self.ang_vel = max(0.0, self.ang_vel * -0.25)
        self.external_torque = 0.0

    def world_verts(self) -> list[tuple[float, float]]:
        hl = self.length * 0.5
        ht = self.thickness * 0.5
        c = math.cos(self.angle)
        s = math.sin(self.angle)
        local = [(-hl, -ht), (hl, -ht), (hl, ht), (-hl, ht)]
        return [(self.pivot_x + vx * c - vy * s, self.pivot_y + vx * s + vy * c) for vx, vy in local]

    def collider_slices(self, slices: int = 5) -> list[tuple[float, float, float, float]]:
        """Approximates the tilted plank as horizontal AABB slices for GPU particles."""
        res: list[tuple[float, float, float, float]] = []
        seg_w = self.length / slices
        for i in range(slices):
            cx = self.pivot_x - self.length * 0.5 + (i + 0.5) * seg_w
            cy = self.pivot_y + (cx - self.pivot_x) * math.tan(self.angle)
            res.append((cx - seg_w * 0.5, cy - self.thickness * 0.5, seg_w, self.thickness))
        return res


def _sat_collide(va: list[tuple[float, float]], vb: list[tuple[float, float]]) -> tuple[float, float, float] | None:
    """2D Separating Axis Theorem returning (nx, ny, depth) pushing B away from A."""
    min_overlap = 1e9
    best_nx, best_ny = 0.0, 0.0

    for poly in (va, vb):
        n = len(poly)
        for i in range(n):
            x0, y0 = poly[i]
            x1, y1 = poly[(i + 1) % n]
            ex, ey = x1 - x0, y1 - y0
            length = math.hypot(ex, ey)
            if length < 1e-6:
                continue
            nx, ny = -ey / length, ex / length

            min_a = min(vx * nx + vy * ny for vx, vy in va)
            max_a = max(vx * nx + vy * ny for vx, vy in va)
            min_b = min(vx * nx + vy * ny for vx, vy in vb)
            max_b = max(vx * nx + vy * ny for vx, vy in vb)

            overlap = min(max_a, max_b) - max(min_a, min_b)
            if overlap <= 0.0:
                return None
            if overlap < min_overlap:
                min_overlap = overlap
                best_nx, best_ny = nx, ny

    # Orient normal from A center toward B center
    cax = sum(v[0] for v in va) / len(va)
    cay = sum(v[1] for v in va) / len(va)
    cbx = sum(v[0] for v in vb) / len(vb)
    cby = sum(v[1] for v in vb) / len(vb)
    if (cbx - cax) * best_nx + (cby - cay) * best_ny < 0.0:
        best_nx, best_ny = -best_nx, -best_ny
    return (best_nx, best_ny, min_overlap)


class PhysicsWorld:
    """2D SAT rigid-body solver for shattering bridges, HUD blocks, seesaws, and ragdolls."""

    MAX_POLYS = 110

    def __init__(self) -> None:
        self.gravity: tuple[float, float] = (0.0, 1100.0)
        self.static_rects: list[tuple[float, float, float, float]] = []
        self.dynamic_polys: list[RigidPoly] = []
        self.expired_polys: list[RigidPoly] = []
        self.joints: list[DistanceJoint] = []
        self.seesaws: list[Seesaw] = []
        self._rng = random.Random(404)
        self._ragdoll_group_seq = 1

    def reset(
        self,
        static_rects: Iterable[tuple[float, float, float, float]],
        gravity: tuple[float, float] = (0.0, 1100.0),
    ) -> None:
        self.dynamic_polys.clear()
        self.expired_polys.clear()
        self.joints.clear()
        self.seesaws.clear()
        self.gravity = gravity
        self.sync_static_rects(static_rects)

    def sync_static_rects(self, static_rects: Iterable[tuple[float, float, float, float]]) -> None:
        self.static_rects = list(static_rects)

    def set_gravity(self, gx: float, gy: float) -> None:
        self.gravity = (gx, gy)

    def add_seesaw(self, pivot_x: float, pivot_y: float, length: float = 240.0) -> Seesaw:
        sw = Seesaw(pivot_x=pivot_x, pivot_y=pivot_y, length=length)
        self.seesaws.append(sw)
        return sw

    def _trim_budget(self) -> None:
        if len(self.dynamic_polys) > self.MAX_POLYS:
            # Drop oldest non-rideable small shards first
            removed = set()
            for idx, rp in enumerate(self.dynamic_polys):
                if len(self.dynamic_polys) - len(removed) <= self.MAX_POLYS:
                    break
                if not rp.rideable and not rp.lethal_projectile:
                    removed.add(id(rp))
            if removed:
                self.dynamic_polys = [rp for rp in self.dynamic_polys if id(rp) not in removed]
                self.joints = [j for j in self.joints if id(j.a) not in removed and id(j.b) not in removed]

    def fracture_rect(
        self,
        rx: float,
        ry: float,
        rw: float,
        rh: float,
        cols: int = 7,
        rows: int = 2,
        color: tuple[float, float, float, float] = (0.35, 0.78, 1.0, 1.0),
        impulse_xy: tuple[float, float] = (0.0, 60.0),
    ) -> None:
        dx = rw / cols
        dy = rh / rows
        for c in range(cols):
            for r in range(rows):
                w = dx * self._rng.uniform(0.78, 1.02)
                h = dy * self._rng.uniform(0.78, 1.02)
                cx = rx + (c + 0.5) * dx
                cy = ry + (r + 0.5) * dy
                hw, hh = w * 0.5, h * 0.5
                local_verts = [
                    (-hw * self._rng.uniform(0.82, 1.02), -hh * self._rng.uniform(0.82, 1.02)),
                    (hw * self._rng.uniform(0.82, 1.02), -hh * self._rng.uniform(0.82, 1.02)),
                    (hw * self._rng.uniform(0.82, 1.02), hh * self._rng.uniform(0.82, 1.02)),
                    (-hw * self._rng.uniform(0.82, 1.02), hh * self._rng.uniform(0.82, 1.02)),
                ]
                shade = self._rng.uniform(0.78, 1.12)
                c_col = (
                    min(1.0, color[0] * shade),
                    min(1.0, color[1] * shade),
                    min(1.0, color[2] * shade),
                    color[3],
                )
                self.dynamic_polys.append(
                    RigidPoly(
                        x=cx,
                        y=cy,
                        vx=impulse_xy[0] + self._rng.uniform(-160.0, 160.0),
                        vy=impulse_xy[1] + self._rng.uniform(-90.0, 140.0),
                        angle=0.0,
                        ang_vel=self._rng.uniform(-7.5, 7.5),
                        mass=max(0.8, w * h * 0.008),
                        restitution=0.30,
                        friction=0.76,
                        local_verts=local_verts,
                        color=c_col,
                        w=w,
                        h=h,
                    )
                )
        self._trim_budget()

    def spawn_ragdoll(self, cx: float, cy: float, vx: float = 0.0, vy: float = -180.0) -> None:
        """Spawns an articulated 4-piece physics ragdoll on player death."""
        grp = self._ragdoll_group_seq
        self._ragdoll_group_seq += 1

        def make_part(px: float, py: float, w: float, h: float, col: tuple[float, float, float, float]) -> RigidPoly:
            hw, hh = w * 0.5, h * 0.5
            rp = RigidPoly(
                x=px,
                y=py,
                vx=vx + self._rng.uniform(-140.0, 140.0),
                vy=vy + self._rng.uniform(-160.0, 40.0),
                angle=self._rng.uniform(-0.4, 0.4),
                ang_vel=self._rng.uniform(-8.0, 8.0),
                mass=2.2,
                restitution=0.42,
                friction=0.80,
                local_verts=[(-hw, -hh), (hw, -hh), (hw, hh), (-hw, hh)],
                color=col,
                w=w,
                h=h,
                no_self_collide_group=grp,
            )
            self.dynamic_polys.append(rp)
            return rp

        head = make_part(cx, cy - 12.0, 12.0, 12.0, (0.98, 0.42, 0.58, 1.0))
        torso = make_part(cx, cy, 14.0, 16.0, (0.25, 0.90, 1.0, 1.0))
        leg_l = make_part(cx - 5.0, cy + 13.0, 7.0, 12.0, (0.85, 0.28, 0.45, 1.0))
        leg_r = make_part(cx + 5.0, cy + 13.0, 7.0, 12.0, (0.85, 0.28, 0.45, 1.0))

        self.joints.append(DistanceJoint(head, torso, 12.0))
        self.joints.append(DistanceJoint(torso, leg_l, 14.0))
        self.joints.append(DistanceJoint(torso, leg_r, 14.0))
        self._trim_budget()

    def spawn_hud_block(
        self,
        cx: float,
        cy: float,
        w: float,
        h: float,
        label: str,
        color: tuple[float, float, float, float] = (0.98, 0.25, 0.38, 1.0),
        vx: float = 0.0,
        vy: float = 120.0,
        rideable: bool = True,
        lethal_on_fast_fall: bool = True,
    ) -> RigidPoly:
        hw, hh = w * 0.5, h * 0.5
        local_verts = [(-hw, -hh), (hw, -hh), (hw, hh), (-hw, hh)]
        rp = RigidPoly(
            x=cx,
            y=cy,
            vx=vx,
            vy=vy,
            angle=self._rng.uniform(-0.06, 0.06),
            ang_vel=self._rng.uniform(-0.35, 0.35),
            mass=22.0,
            restitution=0.14,
            friction=0.88,
            local_verts=local_verts,
            color=color,
            w=w,
            h=h,
            rideable=rideable,
            lethal_on_fast_fall=lethal_on_fast_fall,
            label=label,
            upright_lock=True,
        )
        self.dynamic_polys.append(rp)
        self._trim_budget()
        return rp

    def spawn_boss_projectile(
        self,
        cx: float,
        cy: float,
        vx: float,
        vy: float,
        w: float = 76.0,
        h: float = 24.0,
        label: str = "WARNING",
        color: tuple[float, float, float, float] = (1.0, 0.22, 0.38, 1.0),
        ttl: float | None = 3.5,
    ) -> RigidPoly:
        hw, hh = w * 0.5, h * 0.5
        rp = RigidPoly(
            x=cx,
            y=cy,
            vx=vx,
            vy=vy,
            angle=0.0,
            ang_vel=self._rng.uniform(-3.0, 3.0),
            mass=6.0,
            restitution=0.55,
            friction=0.82,
            local_verts=[(-hw, -hh), (hw, -hh), (hw, hh), (-hw, hh)],
            color=color,
            w=w,
            h=h,
            lethal_projectile=True,
            label=label,
            ttl=ttl,
        )
        self.dynamic_polys.append(rp)
        self._trim_budget()
        return rp

    def spawn_confetti_blast(self, cx: float, cy: float, count: int = 32) -> None:
        palette = [
            (1.0, 0.22, 0.42, 1.0),
            (1.0, 0.85, 0.18, 1.0),
            (0.20, 0.95, 0.72, 1.0),
            (0.45, 0.65, 1.0, 1.0),
        ]
        for i in range(count):
            w = self._rng.uniform(10.0, 18.0)
            h = self._rng.uniform(8.0, 15.0)
            hw, hh = w * 0.5, h * 0.5
            ang = self._rng.uniform(0.0, math.tau)
            spd = self._rng.uniform(220.0, 560.0)
            verts = [(-hw, -hh), (hw, -hh), (hw, hh), (-hw, hh)]
            self.dynamic_polys.append(
                RigidPoly(
                    x=cx + self._rng.uniform(-12.0, 12.0),
                    y=cy + self._rng.uniform(-18.0, 6.0),
                    vx=math.cos(ang) * spd,
                    vy=math.sin(ang) * spd - 220.0,
                    angle=self._rng.uniform(0.0, math.tau),
                    ang_vel=self._rng.uniform(-12.0, 12.0),
                    mass=1.5,
                    restitution=0.62,
                    friction=0.75,
                    local_verts=verts,
                    color=palette[i % len(palette)],
                    w=w,
                    h=h,
                )
            )
        self._trim_budget()

    def apply_black_hole(self, hx: float, hy: float, strength: float, dt: float) -> None:
        for rp in self.dynamic_polys:
            dx = hx - rp.x
            dy = hy - rp.y
            d2 = dx * dx + dy * dy + 400.0
            if d2 < 450.0 * 450.0:
                inv_d = 1.0 / math.sqrt(d2)
                accel = min(2200.0, (strength * 0.45) / d2)
                rp.vx += dx * inv_d * accel * dt
                rp.vy += dy * inv_d * accel * dt

    def step(self, dt: float, world_h: float = 720.0) -> None:
        gx, gy = self.gravity
        kept: list[RigidPoly] = []

        # Step seesaws
        for sw in self.seesaws:
            sw.step(dt)

        # Integrate rigid bodies & collide against static rects + seesaws
        for rp in self.dynamic_polys:
            if rp.ttl is not None:
                rp.ttl -= dt
                if rp.ttl <= 0.0:
                    self.expired_polys.append(rp)
                    continue
            rp.vx = (rp.vx + gx * dt) * 0.998
            rp.vy = (rp.vy + gy * dt) * 0.998
            rp.x += rp.vx * dt
            rp.y += rp.vy * dt
            rp.angle += rp.ang_vel * dt

            if rp.upright_lock:
                rp.angle *= 0.97
                rp.ang_vel *= 0.90

            # Seesaw support & torque
            for sw in self.seesaws:
                if sw.contains_x(rp.x):
                    surf_y = sw.surface_y_at(rp.x)
                    if rp.y + rp.h * 0.5 >= surf_y and rp.y - rp.h * 0.5 <= surf_y + 24.0 and rp.vy >= -10.0:
                        rp.y = surf_y - rp.h * 0.5
                        rp.vy = -abs(rp.vy) * rp.restitution
                        rp.vx *= 0.92
                        sw.add_torque(rp.x, rp.mass * 140.0)

            bx, by, bw, bh = rp.aabb()
            for sx, sy, sw_w, sh in self.static_rects:
                if (bx < sx + sw_w) and (bx + bw > sx) and (by < sy + sh) and (by + bh > sy):
                    lp = (bx + bw) - sx
                    rp_pen = (sx + sw_w) - bx
                    tp = (by + bh) - sy
                    bp = (sy + sh) - by

                    min_p = lp
                    axis = 0
                    if rp_pen < min_p:
                        min_p = rp_pen
                        axis = 1
                    if tp < min_p:
                        min_p = tp
                        axis = 2
                    if bp < min_p:
                        axis = 3

                    if axis == 0:
                        rp.x -= lp
                        rp.vx = -abs(rp.vx) * rp.restitution
                        rp.ang_vel *= 0.85
                    elif axis == 1:
                        rp.x += rp_pen
                        rp.vx = abs(rp.vx) * rp.restitution
                        rp.ang_vel *= 0.85
                    elif axis == 2:
                        rp.y -= tp
                        if abs(rp.vy) > 45.0 and not rp.upright_lock:
                            rp.ang_vel += rp.vx * 0.012
                        rp.vy = -abs(rp.vy) * rp.restitution
                        rp.vx *= rp.friction
                        if abs(rp.vy) < 20.0:
                            rp.vy = 0.0
                            rp.ang_vel *= 0.65
                    else:
                        rp.y += bp
                        rp.vy = abs(rp.vy) * rp.restitution
                        rp.vx *= rp.friction

                    bx, by, bw, bh = rp.aabb()

            if not (rp.y > world_h + 240.0 or rp.y < -360.0 or rp.x < -260.0 or rp.x > 1540.0):
                kept.append(rp)

        self.dynamic_polys = kept
        kept_ids = {id(rp) for rp in kept}
        self.joints = [j for j in self.joints if id(j.a) in kept_ids and id(j.b) in kept_ids]

        # Distance joint constraints (ragdolls) with velocity & position clamping
        for _ in range(3):
            for j in self.joints:
                dx = j.b.x - j.a.x
                dy = j.b.y - j.a.y
                dist = math.hypot(dx, dy)
                if dist < 1e-5 or not math.isfinite(dist):
                    continue
                diff = (dist - j.rest_len) / dist
                corr_x = max(-8.0, min(8.0, dx * diff * 0.5 * j.stiffness))
                corr_y = max(-8.0, min(8.0, dy * diff * 0.5 * j.stiffness))
                j.a.x += corr_x
                j.a.y += corr_y
                j.b.x -= corr_x
                j.b.y -= corr_y
                j.a.vx += corr_x * 4.0
                j.a.vy += corr_y * 4.0
                j.b.vx -= corr_x * 4.0
                j.b.vy -= corr_y * 4.0

        for rp in self.dynamic_polys:
            if not (math.isfinite(rp.x) and math.isfinite(rp.y) and math.isfinite(rp.angle)):
                rp.x, rp.y, rp.vx, rp.vy, rp.angle, rp.ang_vel = 640.0, 360.0, 0.0, 0.0, 0.0, 0.0
            else:
                rp.vx = max(-1800.0, min(1800.0, rp.vx))
                rp.vy = max(-1800.0, min(1800.0, rp.vy))
                rp.ang_vel = max(-20.0, min(20.0, rp.ang_vel))

        # SAT polygon-vs-polygon stacking & collision impulses
        n = len(self.dynamic_polys)
        if n > 1:
            aabbs = [rp.aabb() for rp in self.dynamic_polys]
            verts_cache = [rp.world_verts() for rp in self.dynamic_polys]
            for i in range(n):
                a = self.dynamic_polys[i]
                ax, ay, aw, ah = aabbs[i]
                for j in range(i + 1, n):
                    b = self.dynamic_polys[j]
                    if a.no_self_collide_group != 0 and a.no_self_collide_group == b.no_self_collide_group:
                        continue
                    bx, by, bw, bh = aabbs[j]
                    if (ax >= bx + bw) or (ax + aw <= bx) or (ay >= by + bh) or (ay + ah <= by):
                        continue
                    hit = _sat_collide(verts_cache[i], verts_cache[j])
                    if hit is None:
                        continue
                    nx, ny, depth = hit
                    inv_sum = a.inv_mass + b.inv_mass
                    if inv_sum <= 0.0:
                        continue
                    # Positional separation
                    sep = max(0.0, depth - 0.2) / inv_sum * 0.75
                    a.x -= nx * sep * a.inv_mass
                    a.y -= ny * sep * a.inv_mass
                    b.x += nx * sep * b.inv_mass
                    b.y += ny * sep * b.inv_mass

                    # Relative velocity impulse
                    rvx = b.vx - a.vx
                    rvy = b.vy - a.vy
                    vel_n = rvx * nx + rvy * ny
                    if vel_n < 0.0:
                        e = min(a.restitution, b.restitution)
                        j_imp = -(1.0 + e) * vel_n / inv_sum
                        a.vx -= j_imp * nx * a.inv_mass
                        a.vy -= j_imp * ny * a.inv_mass
                        b.vx += j_imp * nx * b.inv_mass
                        b.vy += j_imp * ny * b.inv_mass
                        # Friction tangent
                        tx, ty = -ny, nx
                        vt = rvx * tx + rvy * ty
                        jt = -vt / inv_sum * 0.35
                        a.vx -= jt * tx * a.inv_mass
                        a.vy -= jt * ty * a.inv_mass
                        b.vx += jt * tx * b.inv_mass
                        b.vy += jt * ty * b.inv_mass

    def get_rideable_aabbs(self) -> list[tuple[float, float, float, float, RigidPoly]]:
        boxes: list[tuple[float, float, float, float, RigidPoly]] = []
        for rp in self.dynamic_polys:
            if not rp.rideable:
                continue
            ax, ay, aw, ah = rp.aabb()
            boxes.append((ax + 2.0, ay, max(4.0, aw - 4.0), ah, rp))
        return boxes

    def export_triangle_vertices(self) -> np.ndarray:
        total_polys = len(self.dynamic_polys) + len(self.seesaws)
        if total_polys == 0:
            return np.zeros((0, 6), dtype=np.float32)

        tris: list[list[float]] = []
        for sw in self.seesaws:
            v0, v1, v2, v3 = sw.world_verts()
            r, g, b, a = sw.color
            tris.append([v0[0], v0[1], r, g, b, a])
            tris.append([v1[0], v1[1], r, g, b, a])
            tris.append([v2[0], v2[1], r, g, b, a])
            tris.append([v0[0], v0[1], r, g, b, a])
            tris.append([v2[0], v2[1], r, g, b, a])
            tris.append([v3[0], v3[1], r, g, b, a])

        for rp in self.dynamic_polys:
            v0, v1, v2, v3 = rp.world_verts()
            r, g, b, a = rp.color
            tris.append([v0[0], v0[1], r, g, b, a])
            tris.append([v1[0], v1[1], r, g, b, a])
            tris.append([v2[0], v2[1], r, g, b, a])
            tris.append([v0[0], v0[1], r, g, b, a])
            tris.append([v2[0], v2[1], r, g, b, a])
            tris.append([v3[0], v3[1], r, g, b, a])

        return np.array(tris, dtype=np.float32)
