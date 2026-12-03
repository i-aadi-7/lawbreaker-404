"""OpenGL 4.3 GPU Compute Shader 60,000-particle engine with two-way spatial density & lava grid."""

from __future__ import annotations

import math
import struct
import moderngl
import numpy as np


MAX_PARTICLES = 60_000
MAX_PLATFORMS = 96

GRID_CELL = 8.0
GRID_W = 160  # 1280 / 8
GRID_H = 90   # 720 / 8
GRID_TOTAL = GRID_W * GRID_H

KIND_INACTIVE = 0
KIND_SPARK = 1
KIND_PERSISTENT_CORPSE = 2
KIND_MOLTEN_SAND = 3


PARTICLE_COMPUTE_SRC = """
#version 430
layout(local_size_x = 256) in;

struct Particle {
    vec4 pos_vel; // xy = pos, zw = vel
    vec4 color;   // rgba
    vec4 meta;    // x = size, y = life, z = max_life, w = kind (0=dead, 1=spark, 2=corpse, 3=lava)
};

layout(std430, binding = 0) buffer Particles {
    Particle particles[];
};

layout(std430, binding = 1) readonly buffer Platforms {
    vec4 platforms[]; // x, y, w, h
};

layout(std430, binding = 2) buffer Counter {
    uint active_count;
};

layout(std430, binding = 3) buffer Grid {
    uint cells[]; // lower 16 bits: corpse count, upper 16 bits: lava count
};

uniform int u_max_particles;
uniform int u_num_platforms;
uniform int u_num_holes;
uniform vec4 u_holes[4];
uniform vec2 u_gravity;
uniform float u_dt;
uniform vec2 u_world;
uniform vec4 u_impulse;
uniform vec4 u_player_box; // x, y, w, h
uniform int u_clear_sparks;

void main() {
    uint idx = gl_GlobalInvocationID.x;
    if (idx >= uint(u_max_particles)) return;

    Particle p = particles[idx];
    float kind = p.meta.w;
    if (kind < 0.5) return;

    if (u_clear_sparks == 1 && kind < 1.5) {
        p.meta.w = 0.0;
        particles[idx] = p;
        return;
    }

    if (kind < 1.5) {
        p.meta.y -= u_dt;
        if (p.meta.y <= 0.0) {
            p.meta.w = 0.0;
            particles[idx] = p;
            return;
        }
    }

    vec2 pos = p.pos_vel.xy;
    vec2 vel = p.pos_vel.zw;

    float grav_scale = (kind < 1.5) ? 0.85 : 1.0;
    vel += u_gravity * grav_scale * u_dt;

    // Black hole pull & vortex
    for (int h = 0; h < u_num_holes; h++) {
        vec2 hd = u_holes[h].xy - pos;
        float dist2 = dot(hd, hd) + 180.0;
        if (dist2 < 460.0 * 460.0) {
            float inv_d = inversesqrt(dist2);
            float pull = min(4400.0, u_holes[h].z / dist2);
            vec2 dir = hd * inv_d;
            vec2 tang = vec2(-dir.y, dir.x);
            vel += (dir * pull + tang * pull * 0.35) * u_dt;
        }
    }

    // Player dash / shockwave impulse
    if (abs(u_impulse.w) > 0.001) {
        vec2 d = pos - u_impulse.xy;
        float d2 = dot(d, d);
        float r2 = u_impulse.z * u_impulse.z;
        if (d2 > 1.0 && d2 < r2) {
            float inv_d = inversesqrt(d2);
            float falloff = 1.0 - (d2 / r2);
            vel += d * inv_d * u_impulse.w * falloff;
        }
    }

    // Gentle player wake kick on nearby particles
    if (u_player_box.z > 0.0) {
        vec2 pc = u_player_box.xy + u_player_box.zw * 0.5;
        vec2 d = pos - pc;
        float d2 = dot(d, d);
        if (d2 > 1.0 && d2 < 400.0) {
            vel += normalize(d) * 55.0 * u_dt;
        }
    }

    float drag = (kind > 2.5) ? 0.991 : 0.996;
    vel *= drag;

    vec2 npos = pos + vel * u_dt;
    float r_half = p.meta.x * 0.5;
    float bounce = (kind > 2.5) ? 0.16 : ((kind > 1.5) ? 0.34 : 0.52);
    float friction = (kind > 2.5) ? 0.85 : 0.72;

    for (int i = 0; i < u_num_platforms; i++) {
        vec4 r = platforms[i];
        if ((npos.x + r_half > r.x) && (npos.x - r_half < r.x + r.z) &&
            (npos.y + r_half > r.y) && (npos.y - r_half < r.y + r.w)) {
            float lp = (npos.x + r_half) - r.x;
            float rp = (r.x + r.z) - (npos.x - r_half);
            float tp = (npos.y + r_half) - r.y;
            float bp = (r.y + r.w) - (npos.y - r_half);

            float mp = lp;
            int axis = 0;
            if (rp < mp) { mp = rp; axis = 1; }
            if (tp < mp) { mp = tp; axis = 2; }
            if (bp < mp) { axis = 3; }

            if (axis == 0) {
                npos.x = r.x - r_half;
                vel.x = -abs(vel.x) * bounce;
            } else if (axis == 1) {
                npos.x = r.x + r.z + r_half;
                vel.x = abs(vel.x) * bounce;
            } else if (axis == 2) {
                npos.y = r.y - r_half;
                vel.y = -abs(vel.y) * bounce;
                vel.x *= friction;
                if (kind > 2.5 && abs(vel.y) < 30.0) {
                    vel.x += float(int(idx % 3u) - 1) * 18.0;
                }
            } else {
                npos.y = r.y + r.w + r_half;
                vel.y = abs(vel.y) * bounce;
                vel.x *= friction;
            }
        }
    }

    if (npos.x < -60.0 || npos.x > u_world.x + 60.0 ||
        npos.y < -160.0 || npos.y > u_world.y + 120.0) {
        p.meta.w = 0.0;
        particles[idx] = p;
        return;
    }

    p.pos_vel = vec4(npos, vel);
    particles[idx] = p;
    atomicAdd(active_count, 1u);

    // Deposit into coarse 8x8 spatial grid for two-way CPU interaction
    if (kind > 1.5 && npos.x >= 0.0 && npos.x < u_world.x && npos.y >= 0.0 && npos.y < u_world.y) {
        int cx = clamp(int(npos.x / 8.0), 0, 159);
        int cy = clamp(int(npos.y / 8.0), 0, 89);
        uint cidx = uint(cy * 160 + cx);
        if (kind > 2.5) {
            atomicAdd(cells[cidx], 0x10000u);
        } else if (dot(vel, vel) < 14000.0) {
            atomicAdd(cells[cidx], 1u);
        }
    }
}
"""


class GPUParticleSystem:
    """Zero-CPU-loop 60,000-particle GPU simulator with two-way spatial feedback."""

    def __init__(self, ctx: moderngl.Context, max_particles: int = MAX_PARTICLES) -> None:
        self.ctx = ctx
        self.max_particles = max_particles
        self.cursor = 0
        self.active_count = 0
        self._clear_sparks_flag = 0
        self._frame_counter = 0
        self._seed = 0x9E3779B9

        self.ssbo = ctx.buffer(reserve=max_particles * 48)
        self.plat_ssbo = ctx.buffer(reserve=MAX_PLATFORMS * 16)
        self._counter_ssbos = [
            ctx.buffer(data=b"\x00\x00\x00\x00"),
            ctx.buffer(data=b"\x00\x00\x00\x00"),
        ]
        self._grid_ssbos = [
            ctx.buffer(reserve=GRID_TOTAL * 4),
            ctx.buffer(reserve=GRID_TOTAL * 4),
        ]
        self._ping_idx = 0
        self._has_prev_step = False
        self.counter_ssbo = self._counter_ssbos[0]
        self.grid_ssbo = self._grid_ssbos[0]

        self.corpse_grid = np.zeros((GRID_H, GRID_W), dtype=np.uint16)
        self.lava_grid = np.zeros((GRID_H, GRID_W), dtype=np.uint16)
        self.corpse_rects: list[tuple[float, float, float, float]] = []

        self.compute = ctx.compute_shader(PARTICLE_COMPUTE_SRC)
        self.clear_all()

    def _uniform_f32(self, n: int) -> np.ndarray:
        idx = np.arange(n, dtype=np.uint32) + np.uint32(self._seed)
        self._seed = (self._seed + n * 747796405 + 2891336453) & 0xFFFFFFFF
        x = idx * np.uint32(1664525) + np.uint32(1013904223)
        x ^= x >> np.uint32(13)
        x *= np.uint32(1274126177)
        x ^= x >> np.uint32(16)
        return x.astype(np.float32) / np.float32(4294967296.0)

    def clear_all(self) -> None:
        self.ssbo.clear()
        for buf in self._grid_ssbos:
            buf.clear()
        for buf in self._counter_ssbos:
            buf.write(b"\x00\x00\x00\x00")
        self._ping_idx = 0
        self._has_prev_step = False
        self.grid_ssbo = self._grid_ssbos[0]
        self.counter_ssbo = self._counter_ssbos[0]
        self.cursor = 0
        self.active_count = 0
        self.corpse_grid.fill(0)
        self.lava_grid.fill(0)
        self.corpse_rects.clear()

    def clear_transient_only(self) -> None:
        self._clear_sparks_flag = 1

    def _write_ring(self, block: np.ndarray) -> None:
        n = int(block.shape[0])
        if n <= 0:
            return
        if n >= self.max_particles:
            block = block[: self.max_particles]
            self.ssbo.write(block.tobytes(), offset=0)
            self.cursor = 0
            self.active_count = self.max_particles
            return

        end = self.cursor + n
        if end <= self.max_particles:
            self.ssbo.write(block.tobytes(), offset=self.cursor * 48)
        else:
            first = self.max_particles - self.cursor
            self.ssbo.write(block[:first].tobytes(), offset=self.cursor * 48)
            self.ssbo.write(block[first:].tobytes(), offset=0)

        self.cursor = end % self.max_particles
        self.active_count = min(self.max_particles, self.active_count + n)

    def spawn_burst(
        self,
        x: float,
        y: float,
        count: int,
        speed_min: float,
        speed_max: float,
        color_a: tuple[float, float, float, float],
        color_b: tuple[float, float, float, float],
        size_range: tuple[float, float] = (3.0, 7.0),
        life_range: tuple[float, float] = (0.4, 1.1),
        kind: int = KIND_SPARK,
        spread_xy: tuple[float, float] = (6.0, 6.0),
        up_bias: float = -80.0,
    ) -> None:
        u1 = self._uniform_f32(count)
        u2 = self._uniform_f32(count)
        u3 = self._uniform_f32(count)
        u4 = self._uniform_f32(count)
        u5 = self._uniform_f32(count)
        u6 = self._uniform_f32(count)
        u7 = self._uniform_f32(count)

        block = np.zeros((count, 12), dtype=np.float32)
        angles = u1 * np.float32(math.tau)
        speeds = speed_min + u2 * (speed_max - speed_min)

        block[:, 0] = x + (u3 * 2.0 - 1.0) * spread_xy[0]
        block[:, 1] = y + (u4 * 2.0 - 1.0) * spread_xy[1]
        block[:, 2] = np.cos(angles) * speeds
        block[:, 3] = np.sin(angles) * speeds + up_bias

        blend = u5[:, None]
        ca = np.array(color_a, dtype=np.float32)
        cb = np.array(color_b, dtype=np.float32)
        block[:, 4:8] = ca * (1.0 - blend) + cb * blend

        block[:, 8] = size_range[0] + u6 * (size_range[1] - size_range[0])
        lifes = life_range[0] + u7 * (life_range[1] - life_range[0])
        block[:, 9] = lifes
        block[:, 10] = lifes
        block[:, 11] = float(kind)

        self._write_ring(block)

    def spawn_rect_melt(
        self,
        rx: float,
        ry: float,
        rw: float,
        rh: float,
        count: int,
        color_a: tuple[float, float, float, float] = (1.0, 0.32, 0.06, 1.0),
        color_b: tuple[float, float, float, float] = (1.0, 0.85, 0.16, 1.0),
    ) -> None:
        u1 = self._uniform_f32(count)
        u2 = self._uniform_f32(count)
        u3 = self._uniform_f32(count)
        u4 = self._uniform_f32(count)
        u5 = self._uniform_f32(count)
        u6 = self._uniform_f32(count)

        block = np.zeros((count, 12), dtype=np.float32)
        block[:, 0] = rx + u1 * rw
        block[:, 1] = ry + u2 * rh
        block[:, 2] = (u3 * 2.0 - 1.0) * 55.0
        block[:, 3] = 15.0 + u4 * 90.0

        blend = u5[:, None]
        ca = np.array(color_a, dtype=np.float32)
        cb = np.array(color_b, dtype=np.float32)
        block[:, 4:8] = ca * (1.0 - blend) + cb * blend

        block[:, 8] = 3.5 + u6 * 2.5
        block[:, 9] = 999.0
        block[:, 10] = 999.0
        block[:, 11] = float(KIND_MOLTEN_SAND)

        self._write_ring(block)

    def _rebuild_corpse_rects(self, spawn_xy: tuple[float, float]) -> None:
        """Merges dense settled corpse cells (>=4 particles/cell) into solid walkable terrain."""
        mask = self.corpse_grid >= 4
        if not np.any(mask):
            self.corpse_rects = []
            return

        rects: list[tuple[float, float, float, float]] = []
        sx, sy = spawn_xy
        # Never block spawn area with corpse terrain
        s_gx0 = max(0, int((sx - 32.0) / GRID_CELL))
        s_gx1 = min(GRID_W, int((sx + 54.0) / GRID_CELL))
        s_gy0 = max(0, int((sy - 32.0) / GRID_CELL))
        s_gy1 = min(GRID_H, int((sy + 60.0) / GRID_CELL))
        mask[s_gy0:s_gy1, s_gx0:s_gx1] = False

        ys = np.where(np.any(mask, axis=1))[0]
        for gy in ys:
            row = mask[gy]
            padded = np.concatenate(([False], row, [False]))
            diffs = np.diff(padded.astype(np.int8))
            starts = np.where(diffs == 1)[0]
            ends = np.where(diffs == -1)[0]
            y_px = float(gy) * GRID_CELL
            for x0, x1 in zip(starts, ends):
                if x1 - x0 >= 1:
                    rects.append((float(x0) * GRID_CELL, y_px, float(x1 - x0) * GRID_CELL, GRID_CELL))
        self.corpse_rects = rects[:48]

    def is_in_lava(self, px: float, py: float, pw: float, ph: float) -> bool:
        x0 = max(0, min(GRID_W - 1, int((px + 3.0) / GRID_CELL)))
        x1 = max(x0 + 1, min(GRID_W, int((px + pw - 3.0) / GRID_CELL) + 1))
        y0 = max(0, min(GRID_H - 1, int((py + 3.0) / GRID_CELL)))
        y1 = max(y0 + 1, min(GRID_H, int((py + ph - 3.0) / GRID_CELL) + 1))
        return bool(np.any(self.lava_grid[y0:y1, x0:x1] >= 2))

    def sample_weight_torque(self, pivot_x: float, pivot_y: float, half_len: float) -> float:
        """Computes rotational torque exerted by piled GPU particles resting near a seesaw."""
        x0 = max(0, int((pivot_x - half_len) / GRID_CELL))
        x1 = min(GRID_W, int((pivot_x + half_len) / GRID_CELL) + 1)
        y0 = max(0, int((pivot_y - 60.0) / GRID_CELL))
        y1 = min(GRID_H, int((pivot_y + 60.0) / GRID_CELL) + 1)
        if x1 <= x0 or y1 <= y0:
            return 0.0
        sub = (self.corpse_grid[y0:y1, x0:x1].astype(np.float32) + self.lava_grid[y0:y1, x0:x1].astype(np.float32))
        col_sums = sub.sum(axis=0)
        xs = (np.arange(x0, x1, dtype=np.float32) + 0.5) * GRID_CELL
        return float(np.sum((xs - pivot_x) * col_sums) * 0.85)

    def sync_platforms(self, platforms_arr: np.ndarray) -> int:
        num_p = min(MAX_PLATFORMS, int(platforms_arr.shape[0])) if platforms_arr.size else 0
        if num_p > 0:
            self.plat_ssbo.write(np.ascontiguousarray(platforms_arr[:num_p], dtype=np.float32).tobytes())
        return num_p

    def _read_grid_buffer(self, buf: moderngl.Buffer, spawn_xy: tuple[float, float]) -> None:
        raw_grid = np.frombuffer(buf.read(), dtype=np.uint32).reshape((GRID_H, GRID_W))
        self.corpse_grid = (raw_grid & 0xFFFF).astype(np.uint16)
        self.lava_grid = (raw_grid >> 16).astype(np.uint16)
        self._rebuild_corpse_rects(spawn_xy)

    def step(
        self,
        platforms_arr: np.ndarray,
        holes_list: list[tuple[float, float, float, float]],
        gx: float,
        gy: float,
        dt: float,
        world_w: float,
        world_h: float,
        impulse: tuple[float, float, float, float] | None = None,
        player_box: tuple[float, float, float, float] = (0.0, 0.0, 0.0, 0.0),
        spawn_xy: tuple[float, float] = (80.0, 520.0),
        sync_grid: bool = False,
    ) -> int:
        w_idx = self._ping_idx
        r_idx = 1 - w_idx

        # Read previous frame's double-buffered outputs before dispatching to avoid GPU->CPU stalls.
        if not sync_grid and self._has_prev_step:
            if self._frame_counter % 3 == 0:
                self._read_grid_buffer(self._grid_ssbos[r_idx], spawn_xy)
            if self._frame_counter % 6 == 0:
                self.active_count = struct.unpack("I", self._counter_ssbos[r_idx].read())[0]

        num_p = self.sync_platforms(platforms_arr)

        num_h = min(4, len(holes_list))
        holes_pad = [(0.0, 0.0, 0.0, 0.0)] * 4
        for i in range(num_h):
            holes_pad[i] = holes_list[i]

        write_counter = self._counter_ssbos[w_idx]
        write_grid = self._grid_ssbos[w_idx]
        write_counter.write(b"\x00\x00\x00\x00")
        write_grid.clear()

        self.ssbo.bind_to_storage_buffer(0)
        self.plat_ssbo.bind_to_storage_buffer(1)
        write_counter.bind_to_storage_buffer(2)
        write_grid.bind_to_storage_buffer(3)

        self.compute["u_max_particles"].value = self.max_particles
        self.compute["u_num_platforms"].value = num_p
        self.compute["u_num_holes"].value = num_h
        self.compute["u_holes"].value = holes_pad
        self.compute["u_gravity"].value = (gx, gy)
        self.compute["u_dt"].value = dt
        self.compute["u_world"].value = (world_w, world_h)
        self.compute["u_impulse"].value = impulse if impulse is not None else (0.0, 0.0, 0.0, 0.0)
        self.compute["u_player_box"].value = player_box
        self.compute["u_clear_sparks"].value = self._clear_sparks_flag
        self._clear_sparks_flag = 0

        groups = (self.max_particles + 255) // 256
        self.compute.run(group_x=groups)
        self.ctx.memory_barrier(moderngl.SHADER_STORAGE_BARRIER_BIT)

        self._frame_counter += 1
        if sync_grid:
            self._read_grid_buffer(write_grid, spawn_xy)
            self.active_count = struct.unpack("I", write_counter.read())[0]

        self.grid_ssbo = write_grid
        self.counter_ssbo = write_counter
        self._ping_idx = r_idx
        self._has_prev_step = True
        return self.active_count
