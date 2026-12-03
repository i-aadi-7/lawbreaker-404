"""Level runtime stepping, trap/hazard resolution, world batch rendering, and dynamic lighting."""

from __future__ import annotations

import math
from typing import TYPE_CHECKING

from break_physics.particles import KIND_SPARK
from break_physics.player import Player

if TYPE_CHECKING:
    from break_physics.game import BreakPhysicsGame
    from break_physics.levels import LevelDef, SpikeDef


def active_black_holes(game: BreakPhysicsGame, lvl: LevelDef, elapsed: float) -> list[tuple[float, float, float, float]]:
    holes: list[tuple[float, float, float, float]] = []
    for bh in lvl.black_holes:
        if bh.active_after_x >= 0.0 and game.player.x < bh.active_after_x:
            continue
        hx = bh.x + math.cos(elapsed * bh.orbit_speed) * bh.orbit_rx
        hy = bh.y + math.sin(elapsed * bh.orbit_speed * 1.3) * bh.orbit_ry
        holes.append((hx, hy, bh.strength, bh.radius))

    overlay = game._current_overlay()
    if overlay is not None and overlay.extra_black_hole is not None:
        bh = overlay.extra_black_hole
        if bh.active_after_x < 0.0 or game.player.x >= bh.active_after_x:
            hx = bh.x + math.cos(elapsed * bh.orbit_speed) * bh.orbit_rx
            hy = bh.y + math.sin(elapsed * bh.orbit_speed * 1.3) * bh.orbit_ry
            holes.append((hx, hy, bh.strength, bh.radius))

    if lvl.is_boss and game.boss.active and not game.boss.defeated and game.boss.phase >= 3:
        bx_h = 640.0 + math.sin(elapsed * 0.9) * 140.0
        holes.append((bx_h, 175.0, 380_000.0, 22.0))
    return holes


def step_traps_and_platforms(game: BreakPhysicsGame, dt: float, lvl: LevelDef) -> None:
    px, py = game.player.center()
    overlay = game._current_overlay()
    sync_needed = False

    for p in game.platforms:
        p.dx = 0.0
        p.dy = 0.0
        if p.broken:
            continue

        if p.kind == "crush_wall":
            p.dx = p.move_dx * dt
            p.x += p.dx
            game._crush_sync_accum += dt
            if game._crush_sync_accum >= 0.05:
                game._crush_sync_accum = 0.0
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
            if abs(px - (p.x + p.w * 0.5)) < 145.0 and abs(py - p.y) < 120.0 and not game.player.on_ground:
                p.triggered = True
                p.timer = 0.14
                game.audio.play("warp")
                game.particles.spawn_burst(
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
                game.audio.play("shatter")
                game.shake_mag = max(game.shake_mag, 7.5)
                if p.kind == "shatter":
                    game.physics.fracture_rect(p.x, p.y, p.w, p.h, cols=7, rows=2, color=p.color)
                    game.particles.spawn_burst(
                        p.x + p.w * 0.5,
                        p.y + p.h * 0.5,
                        count=200,
                        speed_min=80.0,
                        speed_max=340.0,
                        color_a=(0.35, 0.85, 1.0, 1.0),
                        color_b=(0.90, 0.98, 1.0, 1.0),
                    )
                else:
                    game.particles.spawn_rect_melt(p.x, p.y, p.w, p.h, count=3500)
                    game._show_toast("FLOOR MELTED INTO LAVA!", 1.0)

    if lvl.rewind_interval > 0.0:
        interval = lvl.rewind_interval
        game.rewind_timer += dt
        if game.rewind_timer >= interval:
            game.rewind_timer = 0.0
            game.glitch_mag = 0.95
            game.warp_pulse = 1.0
            game.shake_mag = max(game.shake_mag, 8.0)
            game.audio.play("warp")
            game._show_toast("TEMPORAL REWIND!", 0.85)
            for p in game.platforms:
                if p.kind == "rewind":
                    p.phase = 0.0
                    p.x = p.orig_x
                    p.y = p.orig_y
                    p.dx = 0.0
                    p.dy = 0.0
                    if (
                        game.player.x < p.x + p.w
                        and game.player.x + Player.WIDTH > p.x
                        and game.player.y < p.y + p.h
                        and game.player.y + Player.HEIGHT > p.y
                    ):
                        if game.player.gravity_sign >= 0.0:
                            game.player.y = p.y - Player.HEIGHT
                        else:
                            game.player.y = p.y + p.h
                        game.player.vy = 0.0
            sync_needed = True

    for i, trap in enumerate(lvl.hud_traps):
        if not game.hud_triggered[i] and game.player.x >= trap.trigger_x:
            game.hud_triggered[i] = True
            game.physics.spawn_hud_block(
                trap.cx,
                trap.cy,
                trap.w,
                trap.h,
                label=trap.label,
                color=trap.color,
                vx=trap.vx,
                vy=trap.vy,
            )
            game.audio.play("slam")
            game.shake_mag = max(game.shake_mag, 9.0)
            game._show_toast(f"UI DETACHED: {trap.label}", 1.1)

    if lvl.fake_crash_x > 0.0 and not game.fake_crash_triggered and game.player.x >= lvl.fake_crash_x:
        game.fake_crash_triggered = True
        game.fake_crash_timer = 0.72
        game.glitch_mag = 1.0
        game.audio.play("slam")

    # Impossible Mode: Fake Checkpoint trap, Shy Exit Portal, Mirror Zone
    if overlay is not None:
        if overlay.fake_checkpoint is not None:
            fx, fy = overlay.fake_checkpoint
            if not game.fake_cp_triggered:
                if abs(px - (fx + 13.0)) < 24.0 and abs(py - (fy + 22.0)) < 32.0:
                    game.fake_cp_triggered = True
                    game.fake_cp_timer = 0.42
                    game.audio.play("win")
                    game._show_toast("CHECKPOINT SAVED!", 0.9)
            elif not game.fake_cp_spike_dropped:
                game.fake_cp_timer -= dt
                if game.fake_cp_timer <= 0.0:
                    game.fake_cp_spike_dropped = True
                    game.physics.spawn_boss_projectile(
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
                    game.audio.play("slam")
                    game._show_toast("SAVED? JK.", 0.9)

        if overlay.shy_goal_target is not None and not game.goal_shy_moved:
            if not (lvl.is_boss and not game.boss.defeated):
                gx, gy, gw, gh = game.active_goal
                if math.hypot(px - (gx + gw * 0.5), py - (gy + gh * 0.5)) < 68.0:
                    game.goal_shy_moved = True
                    game.particles.spawn_burst(gx + gw * 0.5, gy + gh * 0.5, count=140, speed_min=60.0, speed_max=280.0, color_a=(0.2, 1.0, 0.7, 1.0), color_b=(1.0, 1.0, 1.0, 1.0))
                    game.active_goal = overlay.shy_goal_target
                    nx, ny, nw, nh = game.active_goal
                    game.particles.spawn_burst(nx + nw * 0.5, ny + nh * 0.5, count=140, speed_min=60.0, speed_max=280.0, color_a=(0.2, 1.0, 0.7, 1.0), color_b=(1.0, 1.0, 1.0, 1.0))
                    game.warp_pulse = 0.85
                    game.audio.play("warp")
                    game._show_toast("PORTAL IS SHY!", 1.3)

        if overlay.mirror_zone is not None:
            mx, my, mw, mh = overlay.mirror_zone
            in_m = (px >= mx) and (px <= mx + mw) and (py >= my) and (py <= my + mh)
            if in_m != game.mirror_active:
                game.mirror_active = in_m
                game.audio.play("warp")
                game._show_toast("MIRROR ZONE ACTIVE!" if in_m else "DISPLAY NORMAL", 1.1)

    now_scrambled = False
    for sz in lvl.scramble_zones:
        if (px >= sz.x) and (px <= sz.x + sz.w) and (py >= sz.y) and (py <= sz.y + sz.h):
            now_scrambled = True
    if now_scrambled != game.scrambled_active:
        game.scrambled_active = now_scrambled
        game.glitch_mag = max(game.glitch_mag, 0.55)
        game.audio.play("warp")
        game._show_toast("CONTROLS INVERTED (A<->D)!" if now_scrambled else "CONTROLS NORMAL", 0.9)

    new_g_sign = lvl.initial_gravity_sign
    for gz in lvl.gravity_zones:
        if (px >= gz.x) and (px <= gz.x + gz.w) and (py >= gz.y) and (py <= gz.y + gz.h):
            new_g_sign = gz.target_g_sign

    if new_g_sign != game.player.gravity_sign:
        game.player.gravity_sign = new_g_sign
        game.physics.set_gravity(0.0, 1100.0 * new_g_sign)
        game.target_tilt_rad = -0.045 if new_g_sign < 0.0 else 0.0
        game.warp_pulse = 0.95
        game.audio.play("warp")
        game._show_toast("GRAVITY INVERTED!" if new_g_sign < 0.0 else "GRAVITY RESTORED", 1.1)

    for sw in game.physics.seesaws:
        p_torque = game.particles.sample_weight_torque(sw.pivot_x, sw.pivot_y, sw.half_len())
        sw.external_torque += p_torque

    if sync_needed:
        game.physics.sync_static_rects([(p.x, p.y, p.w, p.h) for p in game.platforms if not p.broken])


def check_hazards_and_goals(
    game: BreakPhysicsGame,
    lvl: LevelDef,
    holes: list[tuple[float, float, float, float]],
    rideables: list[tuple[float, float, float, float, object]],
    height: int,
    prev_on_ground: bool = True,
) -> bool:
    if not game.player.alive:
        return False

    px, py, pw, ph = game.player.rect()
    cx, cy = game.player.center()
    overlay = game._current_overlay()

    if game.player.landed_platform_idx is not None:
        active_plats = [p for p in game.platforms if not p.broken]
        if game.player.landed_platform_idx < len(active_plats):
            plat = active_plats[game.player.landed_platform_idx]
            if plat.kind in ("shatter", "melt") and not plat.triggered:
                plat.triggered = True
                plat.timer = plat.delay
            elif plat.kind == "trampoline_bait" and not prev_on_ground:
                plat.bounce_count += 1
                if plat.bounce_count >= 2:
                    game.player.bounce(920.0)
                    game.audio.play("warp")
                    game.shake_mag = max(game.shake_mag, 9.0)
                    game.particles.spawn_burst(
                        cx,
                        py + ph,
                        count=120,
                        speed_min=80.0,
                        speed_max=340.0,
                        color_a=(1.0, 0.25, 0.85, 1.0),
                        color_b=(0.35, 0.95, 1.0, 1.0),
                    )
                    game._show_toast("TRAMPOLINE ACTIVATED!", 1.1)

    for rx, ry, rw, rh, rp in rideables:
        if getattr(rp, "lethal_on_fast_fall", False) and rp.vy > 260.0:
            if (px < rx + rw - 4) and (px + pw > rx + 4) and (py < ry + rh) and (py + 12 > ry + rh - 10):
                game._kill_player("CRUSHED BY YOUR OWN UI")
                return False

    for rp in game.physics.dynamic_polys:
        if rp.lethal_projectile:
            ax, ay, aw, ah = rp.aabb()
            if (px < ax + aw - 4) and (px + pw > ax + 4) and (py < ay + ah - 4) and (py + ph > ay + 4):
                game._kill_player(f"HIT BY {rp.label}")
                return False

    if lvl.is_boss:
        boss_hit = game.boss.check_player_hazard(px, py, pw, ph)
        if boss_hit is not None:
            game._kill_player(boss_hit)
            return False

    if game.particles.is_in_lava(px, py, pw, ph):
        game._kill_player("MELTED IN GPU LAVA")
        return False

    crush_walls = [p for p in game.platforms if p.kind == "crush_wall"]
    if len(crush_walls) == 2 and crush_walls[0].x + crush_walls[0].w + 26.0 >= crush_walls[1].x:
        game._kill_player("CRUSHED BY THE WINDOW")
        return False

    all_spikes = list(lvl.spikes) + (list(overlay.phantom_spikes) if overlay is not None else [])
    for sp in all_spikes:
        sx, sy, sw, sh = sp.x + 4.0, sp.y + 4.0, max(4.0, sp.w - 8.0), max(4.0, sp.h - 6.0)
        if (px < sx + sw) and (px + pw > sx) and (py < sy + sh) and (py + ph > sy):
            game._kill_player("PHANTOM SPIKED!" if (overlay and sp in overlay.phantom_spikes) else "IMPALED")
            return False

    for hx, hy, _, hr in holes:
        if math.hypot(cx - hx, cy - hy) < hr * 0.80:
            game._kill_player("SPAGHETTIFIED")
            return False

    if py > height + 40.0 or py < -80.0:
        game._kill_player("LOST IN THE VOID")
        return False

    if lvl.mimic_goal is not None and not game.mimic_triggered:
        gx, gy, gw, gh = lvl.mimic_goal
        if (px < gx + gw) and (px + pw > gx) and (py < gy + gh) and (py + ph > gy):
            game.mimic_triggered = True
            game.physics.spawn_confetti_blast(gx + gw * 0.5, gy + gh * 0.5, count=36)
            game.player.vx = -520.0
            game.player.vy = -320.0 * game.player.gravity_sign
            game.shake_mag = 14.0
            game.glitch_mag = 0.85
            game.audio.play("shatter")
            game._show_toast("MIMIC FLAG! NICE TRY!", 1.8)
            return False

    if not (lvl.is_boss and not game.boss.defeated):
        gx, gy, gw, gh = game.active_goal
        if (px < gx + gw) and (px + pw > gx) and (py < gy + gh) and (py + ph > gy):
            game.audio.play("win")
            game.particles.spawn_burst(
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
            if game.sandbox_mode:
                if game.level_idx + 1 >= len(game.levels):
                    game.mode = "victory"
                    game._restore_window_pos()
                    game._show_toast("SANDBOX RUN COMPLETE! (Campaign untouched)", 4.0)
                else:
                    game._load_level(game.level_idx + 1, clear_corpses=True)
                    game._show_toast(
                        f"SANDBOX CLEAR -> {game.levels[game.level_idx].name} (Campaign untouched)",
                        2.0,
                    )
                return True

            rank = game._compute_rank(lvl)
            clear_t = game.level_time
            clear_d = game.level_deaths
            game.save_data.record_clear(
                game.level_idx,
                clear_t,
                clear_d,
                len(game.levels),
                game.total_time,
                impossible=game.impossible_mode,
            )
            if game.level_idx + 1 >= len(game.levels):
                game.mode = "victory"
                game._restore_window_pos()
                tag = "IMPOSSIBLE CLEARED!!" if game.impossible_mode else "SYSTEM ESCAPED!"
                game._show_toast(f"RANK {rank} // {tag}", 5.0)
            else:
                game._load_level(game.level_idx + 1, clear_corpses=True)
                game._show_toast(
                    f"RANK {rank} ({clear_t:.1f}s | {clear_d}D) -> {game.levels[game.level_idx].name}",
                    2.3,
                )
            return True
    return False


def _push_spike_triangles(game: BreakPhysicsGame, sp: SpikeDef, color: tuple[float, float, float, float]) -> None:
    r = game.renderer
    step = 16.0
    count = max(1, int(sp.w / step))
    sw = sp.w / count
    for i in range(count):
        x0 = sp.x + i * sw
        x1 = x0 + sw
        xm = (x0 + x1) * 0.5
        if sp.orientation == "up":
            r.push_triangle((x0, sp.y + sp.h), (xm, sp.y), (x1, sp.y + sp.h), color)
        else:
            r.push_triangle((x0, sp.y), (x1, sp.y), (xm, sp.y + sp.h), color)


def draw_world(
    game: BreakPhysicsGame,
    lvl: LevelDef,
    elapsed: float,
    holes: list[tuple[float, float, float, float]],
) -> None:
    r = game.renderer
    r.begin_batch()
    overlay = game._current_overlay()
    pcx, pcy = game.player.center()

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

    for cx, cy, cw, ch in game.particles.corpse_rects:
        r.push_rect(cx, cy, cw, ch, (0.78, 0.16, 0.30, 0.75))
        r.push_rect(cx, cy, cw, 2.0, (1.0, 0.55, 0.65, 0.9))

    for p in game.platforms:
        if p.broken:
            continue
        col = p.color
        ox, oy = 0.0, 0.0
        if p.triggered and p.kind in ("shatter", "melt"):
            ox = game._rng.uniform(-2.5, 2.5)
            oy = game._rng.uniform(-2.5, 2.5)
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

    for sw in game.physics.seesaws:
        r.push_triangle(
            (sw.pivot_x - 16.0, sw.pivot_y + 24.0),
            (sw.pivot_x, sw.pivot_y),
            (sw.pivot_x + 16.0, sw.pivot_y + 24.0),
            (0.75, 0.85, 0.95, 0.95),
        )

    for sp in lvl.spikes:
        _push_spike_triangles(game, sp, (1.0, 0.18, 0.34, 1.0))

    if overlay is not None:
        shimmer = 0.22 + 0.08 * math.sin(elapsed * 7.5)
        for sp in overlay.phantom_spikes:
            sx_c = sp.x + sp.w * 0.5
            sy_c = sp.y + sp.h * 0.5
            dist = math.hypot(pcx - sx_c, pcy - sy_c)
            near_alpha = max(0.0, min(1.0, (260.0 - dist) / 110.0))
            alpha = max(shimmer, near_alpha)
            base_y = sp.y + sp.h - 3.0 if sp.orientation == "up" else sp.y
            r.push_rect(sp.x, base_y, sp.w, 3.0, (1.0, 0.35, 1.0, max(0.45, alpha)))
            _push_spike_triangles(game, sp, (0.95, 0.25, 0.95, alpha))

        if overlay.fake_checkpoint is not None:
            fx, fy = overlay.fake_checkpoint
            r.push_rect(fx + 3.0, fy, 4.0, 46.0, (0.85, 0.90, 0.95, 1.0))
            cp_col = (1.0, 0.20, 0.35, 1.0) if game.fake_cp_triggered else (0.18, 0.96, 0.52, 1.0)
            r.push_triangle((fx + 7.0, fy), (fx + 30.0, fy + 10.0), (fx + 7.0, fy + 22.0), cp_col)

        if overlay.corpse_vortex_pit is not None:
            vx, vy = overlay.corpse_vortex_pit
            r.push_circle(vx, vy, 20.0 + 4.0 * math.sin(elapsed * 10.0), (1.0, 0.22, 0.45, 0.32), segments=20)

    if lvl.rewind_interval > 0.0:
        rem = lvl.rewind_interval - game.rewind_timer
        if rem < 0.75:
            alpha = (0.75 - rem) / 0.75 * 0.35
            r.push_circle(pcx, pcy, 45.0 + rem * 90.0, (0.72, 0.28, 1.0, alpha), segments=28)

    if lvl.mimic_goal is not None and not game.mimic_triggered:
        gx, gy, gw, gh = lvl.mimic_goal
        bob = math.sin(elapsed * 5.0) * 3.0
        r.push_rect(gx + 4.0, gy, 5.0, gh, (0.85, 0.85, 0.90, 1.0))
        r.push_triangle((gx + 9.0, gy + bob), (gx + gw, gy + 14.0 + bob), (gx + 9.0, gy + 28.0 + bob), (1.0, 0.84, 0.15, 1.0))

    gx, gy, gw, gh = game.active_goal
    portal_unlocked = not (lvl.is_boss and not game.boss.defeated)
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

    if lvl.is_boss and game.boss.active and not game.boss.defeated:
        if game.boss.laser_state in ("charge", "fire"):
            x0, y0, x1, y1 = game.boss.laser_segment()
            ang = game.boss.laser_angle
            nx = -math.sin(ang)
            ny = math.cos(ang)
            if game.boss.laser_state == "charge":
                hw = 2.0 + 1.5 * math.sin(elapsed * 26.0)
                p0, p1 = (x0 + nx * hw, y0 + ny * hw), (x1 + nx * hw, y1 + ny * hw)
                p2, p3 = (x1 - nx * hw, y1 - ny * hw), (x0 - nx * hw, y0 - ny * hw)
                r.push_triangle(p0, p1, p2, (1.0, 0.78, 0.14, 0.78))
                r.push_triangle(p0, p2, p3, (1.0, 0.78, 0.14, 0.78))
                r.push_circle(game.boss.x, game.boss.y, 48.0, (1.0, 0.78, 0.14, 0.35), segments=24)
            else:
                for hw, col in ((15.0, (1.0, 0.12, 0.32, 0.88)), (5.5, (1.0, 0.96, 0.98, 1.0))):
                    p0, p1 = (x0 + nx * hw, y0 + ny * hw), (x1 + nx * hw, y1 + ny * hw)
                    p2, p3 = (x1 - nx * hw, y1 - ny * hw), (x0 - nx * hw, y0 - ny * hw)
                    r.push_triangle(p0, p1, p2, col)
                    r.push_triangle(p0, p2, p3, col)

        bcol = (1.0, 0.95, 0.95, 1.0) if game.boss.hit_flash > 0.0 else (0.98, 0.18, 0.42, 0.95)
        r.push_circle(game.boss.x, game.boss.y, 44.0, (0.65, 0.18, 1.0, 0.28), segments=28)
        r.push_circle(game.boss.x, game.boss.y, 32.0, bcol, segments=24)
        r.push_circle(game.boss.x, game.boss.y, 14.0, (0.05, 0.02, 0.08, 1.0), segments=18)

        for node in game.boss.nodes:
            if not node.alive:
                continue
            pulse = 1.0 + 0.15 * math.sin(elapsed * 7.0 + node.phase)
            r.push_circle(node.x, node.y, node.radius * 1.35 * pulse, (0.15, 1.0, 0.70, 0.28), segments=24)
            r.push_circle(node.x, node.y, node.radius * pulse, (0.20, 1.0, 0.75, 0.95), segments=22)

        if game.boss.club_active:
            v0, v1, v2, v3 = game.boss.club_quad()
            r.push_triangle(v0, v1, v2, (1.0, 0.20, 0.35, 0.96))
            r.push_triangle(v0, v2, v3, (1.0, 0.20, 0.35, 0.96))

    poly_verts = game.physics.export_triangle_vertices()
    if poly_verts.shape[0] > 0:
        r.push_raw_triangles(poly_verts)

    if game.show_heatmap or (game.mode == "victory" and game.impossible_mode):
        pts = game.save_data.death_heatmap.get(str(game.level_idx), [])
        for dx_p, dy_p in pts:
            r.push_rect(dx_p - 5.0, dy_p - 1.5, 10.0, 3.0, (1.0, 0.15, 0.25, 0.75))
            r.push_rect(dx_p - 1.5, dy_p - 5.0, 3.0, 10.0, (1.0, 0.15, 0.25, 0.75))

    if game.show_ghost and game.mode == "playing" and game.prev_ghost:
        gidx = min(game.ghost_sim_tick // 4, len(game.prev_ghost) - 1)
        gx_p, gy_p = game.prev_ghost[gidx]
        r.push_rect(gx_p, gy_p, Player.WIDTH, Player.HEIGHT, (0.55, 0.75, 1.0, 0.26))

    if game.mode == "playing" and game.player.alive:
        for tx, ty, ta in game.player.trail:
            r.push_rect(tx, ty, Player.WIDTH, Player.HEIGHT, (0.20, 0.92, 1.0, ta * 0.45))

        pw = Player.WIDTH * game.player.scale_x
        ph = Player.HEIGHT * game.player.scale_y
        px = game.player.x + (Player.WIDTH - pw) * 0.5
        py = game.player.y + (Player.HEIGHT - ph) * (1.0 if game.player.gravity_sign >= 0.0 else 0.0)
        if game.player.can_dash:
            rl = game.rage_level if game.impossible_mode else 0.0
            p_col = (0.25 + 0.75 * rl, 0.95 - 0.65 * rl, 1.0 - 0.80 * rl, 1.0)
        else:
            p_col = (0.98, 0.36, 0.56, 1.0)
        r.push_rect(px, py, pw, ph, p_col)

        eye_y = py + (6.0 if game.player.gravity_sign >= 0.0 else ph - 11.0)
        eye_off = 5.0 if game.player.facing > 0 else -5.0
        ecx = px + pw * 0.5 + eye_off * 0.5
        r.push_rect(ecx - 5.0, eye_y, 4.0, 5.0, (0.04, 0.06, 0.10, 1.0))
        r.push_rect(ecx + 2.0, eye_y, 4.0, 5.0, (0.04, 0.06, 0.10, 1.0))
        if game.extra_air_dash and game.player.dashes_left >= 2:
            pip_y = py - 7.0 if game.player.gravity_sign >= 0.0 else py + ph + 3.0
            r.push_rect(px + pw * 0.5 - 4.0, pip_y, 8.0, 4.0, (1.0, 0.92, 0.35, 0.95))


def build_lights(
    game: BreakPhysicsGame,
    lvl: LevelDef,
    holes: list[tuple[float, float, float, float]],
    width: int,
    height: int,
) -> list[tuple[float, float, float, float, float, float, float]]:
    lights: list[tuple[float, float, float, float, float, float, float]] = []
    if game.mode == "playing" and game.player.alive:
        cx, cy = game.player.center()
        if game.player.dash_timer > 0.0:
            lights.append((cx, cy, 420.0, 1.35, 0.30, 0.95, 1.0))
        else:
            lights.append((cx, cy, 340.0, 0.95, 0.35, 0.85, 1.0))
    else:
        lights.append((width * 0.5, height * 0.45, 560.0, 0.95, 0.35, 0.78, 1.0))

    gx, gy, gw, gh = game.active_goal
    lights.append((gx + gw * 0.5, gy + gh * 0.5, 360.0, 1.05, 0.15, 1.0, 0.65))

    for hx, hy, _, _ in holes[:2]:
        lights.append((hx, hy, 350.0, 0.95, 0.65, 0.25, 1.0))

    if lvl.is_boss and game.boss.active and not game.boss.defeated:
        lights.append((game.boss.x, game.boss.y, 420.0, 1.15, 1.0, 0.25, 0.48))

    return lights[:6]
