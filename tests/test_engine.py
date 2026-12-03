"""Comprehensive isolated regression & verification suite for LAWBREAKER // 404."""

from __future__ import annotations

import math
from pathlib import Path
import tempfile
import time

import numpy as np
import pygame

from break_physics.audio import SoundBank
from break_physics.boss import CompilerBoss
from break_physics.game import BreakPhysicsGame, SIM_DT
from break_physics.levels import build_levels
from break_physics.particles import KIND_PERSISTENT_CORPSE, MAX_PARTICLES
from break_physics.physics_traps import PhysicsWorld
from break_physics.player import Player, PlayerInput
from break_physics.save_data import SaveData


def test_sat_ragdoll_and_seesaw_stability() -> None:
    pw = PhysicsWorld()
    pw.reset([(0.0, 650.0, 1280.0, 70.0), (0.0, 0.0, 24.0, 720.0), (1256.0, 0.0, 24.0, 720.0)])
    sw = pw.add_seesaw(400.0, 500.0, 240.0)
    pw.fracture_rect(250.0, 300.0, 200.0, 28.0, cols=6, rows=2)
    for _ in range(5):
        pw.spawn_ragdoll(440.0, 420.0, vx=60.0, vy=-100.0)
    pw.spawn_hud_block(450.0, 100.0, 140.0, 44.0, label="WEIGHT")

    for _ in range(240):
        sw.external_torque += 9_000_000.0
        pw.step(1.0 / 240.0)

    for rp in pw.dynamic_polys:
        assert math.isfinite(rp.x) and math.isfinite(rp.y) and math.isfinite(rp.angle)
        assert abs(rp.vx) <= 1800.0 and abs(rp.vy) <= 1800.0
    assert math.isfinite(sw.angle) and abs(sw.angle) <= sw.max_angle + 1e-6
    print(f"[PASS] SAT stacking, seesaw clamp (angle={sw.angle:.3f}), and ragdoll stability verified")


def test_stage6_reachability_and_inverted_gravity() -> None:
    levels = build_levels()
    lvl6 = levels[5]
    # Mid island is x=580..700, y=520; goal ledge is x=935..1256, y=420
    solids = [(p.x, p.y, p.w, p.h) for p in lvl6.platforms if p.kind == "solid"]
    deltas = [(0.0, 0.0)] * len(solids)

    p = Player(678.0, 492.0)
    for _ in range(20):
        p.step(SIM_DT, PlayerInput(), solids, deltas, [])

    reached = False
    for f in range(240):
        inp = PlayerInput(
            move_x=1.0,
            move_y=-1.0 if 90 <= f <= 105 else 0.0,
            jump_pressed=(f == 0),
            jump_held=(f < 95),
            dash_pressed=(f == 95),
        )
        p.step(SIM_DT, inp, solids, deltas, [])
        if p.on_ground and p.x >= 935.0 and p.y <= 420.0:
            reached = True
            break
    assert reached, f"Stage 6 final gap should be clearable with jump+dash (x={p.x:.1f}, y={p.y:.1f})"

    p.gravity_sign = -1.0
    ceils = [(0.0, 40.0, 1280.0, 40.0)]
    for _ in range(240):
        p.step(SIM_DT, PlayerInput(), ceils, [(0.0, 0.0)], [])
    assert p.on_ground and abs(p.y - 80.0) < 1e-3

    # 1. Corner correction test (head clips ceiling corner by 4px -> nudges right)
    p2 = Player(98.0, 210.0)
    p2.vy = -450.0
    ceil_block = [(0.0, 180.0, 102.0, 24.0)]  # overlaps player x=98..102 (4px!)
    for _ in range(25):
        p2.step(SIM_DT, PlayerInput(jump_held=True), ceil_block, [(0.0, 0.0)], [])
    assert p2.vy < 0.0 and p2.x >= 102.0, f"Expected corner nudge past x=102, got x={p2.x}, vy={p2.vy}"

    # 2. Dash buffer test (press dash in air with can_dash=False, land 10 substeps later -> fires immediately)
    p3 = Player(200.0, 526.0)
    p3.can_dash = False
    p3.vy = 200.0
    floor = [(0.0, 560.0, 1280.0, 40.0)]
    p3.step(SIM_DT, PlayerInput(move_x=1.0, dash_pressed=True), floor, [(0.0, 0.0)], [])
    dashed = False
    for _ in range(18):
        p3.step(SIM_DT, PlayerInput(move_x=1.0), floor, [(0.0, 0.0)], [])
        if p3.just_dashed:
            dashed = True
            break
    assert dashed, "Expected buffered dash to fire upon landing"

    # 3. Wall-coyote jump test (3px away from wall still wall-jumps)
    p4 = Player(123.0, 300.0)  # wall ends at x=120 (3px away!)
    wall = [(80.0, 100.0, 40.0, 400.0)]
    p4.step(SIM_DT, PlayerInput(), wall, [(0.0, 0.0)], [])
    p4.step(SIM_DT, PlayerInput(jump_pressed=True, jump_held=True), wall, [(0.0, 0.0)], [])
    assert p4.just_jumped and p4.vx > 300.0, f"Expected wall-coyote jump rightwards, got vx={p4.vx}"

    # 4. Wavedash momentum test
    p5 = Player(200.0, 532.0)
    p5.on_ground = True
    p5.step(SIM_DT, PlayerInput(move_x=1.0, dash_pressed=True), floor, [(0.0, 0.0)], [])
    p5.step(SIM_DT, PlayerInput(move_x=1.0, jump_pressed=True, jump_held=True), floor, [(0.0, 0.0)], [])
    assert p5.just_jumped and p5.vx >= 480.0 and p5.can_dash, "Expected wavedash overspeed + dash refresh"

    # 5. Inverted-gravity ledge step-up & seesaw surface test
    p6 = Player(195.0, 296.0, gravity_sign=-1.0)  # ceiling platform ends at y=300 (4px clip!)
    inv_ledge = [(210.0, 260.0, 120.0, 40.0)]
    p6.step(SIM_DT, PlayerInput(move_x=1.0), inv_ledge, [(0.0, 0.0)], [])
    assert p6.on_ground and abs(p6.y - 300.0) < 1e-3, f"Expected inverted step-up to y=300, got y={p6.y}"

    from break_physics.physics_traps import Seesaw
    sw_inv = Seesaw(pivot_x=400.0, pivot_y=200.0, length=200.0)
    p7 = Player(440.0, sw_inv.bottom_y_at(451.0) - 2.0, gravity_sign=-1.0)
    p7.vy = -50.0
    p7.step(SIM_DT, PlayerInput(), [], [], [], seesaws=[sw_inv])
    assert p7.on_ground and p7.vy == 0.0 and sw_inv.external_torque < 0.0, "Expected inverted seesaw support + negative torque"

    print("[PASS] Stage 6 gap, corner nudge, dash buffer, wall coyote, wavedash & inverted gravity verified")


def test_audio_channel_reservation() -> None:
    pygame.init()
    try:
        bank = SoundBank()
        if bank.enabled:
            bank.start_music()
            for _ in range(24):
                bank.play("jump")
            assert pygame.mixer.Channel(0).get_sound() is bank._music_sound
            print("[PASS] Audio Channel 0 music reservation verified across 24 rapid SFX")
        else:
            print("[PASS] Audio skipped cleanly (no audio device)")
    finally:
        pygame.quit()


def test_save_settings_sandbox_and_ranks() -> None:
    levels = build_levels()
    assert len(levels) == 10
    for lv in levels:
        for trap in lv.hud_traps:
            assert ".exe" not in trap.label.lower() and "_" not in trap.label
    assert levels[2].hud_traps[0].label == "DEATHS"
    assert levels[4].hud_traps[0].label == "SYSTEM PANIC"

    with tempfile.TemporaryDirectory() as tmp:
        sp = Path(tmp) / "save_stats.json"
        sd = SaveData(
            highest_unlocked=3,
            last_level=3,
            total_deaths=7,
            campaign_time=45.5,
            music_volume=0.5,
            sfx_volume=0.8,
            shake_scale=0.5,
            save_path=sp,
        )
        sd.save()

        game = BreakPhysicsGame(save_path=sp)
        try:
            assert not game.show_telemetry, "Telemetry bar should default to OFF for public release"
            items = game._title_menu_items()
            assert items[0][0] == "continue" and "STAGE 4" in items[0][1]
            assert game.deaths == 7 and abs(game.total_time - 45.5) < 1e-3
            assert abs(game.shake_scale - 0.5) < 1e-6

            # Sandbox advancement & isolation check
            game.sandbox_mode = True
            game.mode = "playing"
            game._load_level(0, clear_corpses=True)
            lvl1 = game.levels[0]
            game.player.x = lvl1.goal[0] + 4.0
            game.player.y = lvl1.goal[1] + 4.0
            game._check_hazards_and_goals(lvl1, [], [])
            assert game.level_idx == 1 and game.save_data.highest_unlocked == 3 and game.save_data.last_level == 3

            # Rank computation check
            game.level_time = 5.0
            game.level_deaths = 0
            assert game._compute_rank(lvl1) == "S"
            print(f"[PASS] Save, Settings, Sandbox isolation, and Rank cards verified")
        finally:
            game.close()


def test_stage10_projectile_ttl_and_all_10_levels() -> None:
    levels = build_levels()
    with tempfile.TemporaryDirectory() as tmp:
        sp = Path(tmp) / "save_stats.json"
        game = BreakPhysicsGame(save_path=sp)
        try:
            # 1. Stage 3 -> Stage 4 substep transition
            game.mode = "playing"
            game._load_level(2, clear_corpses=True)
            lvl3 = game.levels[2]
            game.player.x = lvl3.goal[0] + 4.0
            game.player.y = lvl3.goal[1] + 4.0
            for _ in range(4):
                cur_lvl = game.levels[game.level_idx]
                game._step_traps_and_platforms(SIM_DT, cur_lvl)
                rideables = game.physics.get_rideable_aabbs()
                if game._check_hazards_and_goals(cur_lvl, [], rideables):
                    break
            assert game.level_idx == 3

            # 2. Stage 10 Boss projectile TTL expiry (simulate 15s, ensure bounded count)
            game._load_level(9, clear_corpses=True)
            for _ in range(15 * 240):
                game.boss.step(SIM_DT, 200.0, 520.0, game.particles, game.physics)
                game.physics.step(SIM_DT, 720.0)
            projs = [rp for rp in game.physics.dynamic_polys if rp.lethal_projectile]
            assert len(projs) <= 4, f"Expected expired projectiles to clear, found {len(projs)}"
            print(f"[PASS] Stage 10 projectile TTL verified ({len(projs)} active after 15s)")

            # 3. 50k GPU particle benchmark
            plats = np.array([[0.0, 620.0, 1280.0, 100.0]], dtype=np.float32)
            game.particles.clear_all()
            game.particles.spawn_burst(
                640.0, 240.0, count=50_000, speed_min=60.0, speed_max=480.0,
                color_a=(1.0, 0.2, 0.3, 1.0), color_b=(0.2, 0.9, 1.0, 1.0),
                life_range=(99.0, 99.0), kind=KIND_PERSISTENT_CORPSE,
            )
            t0 = time.perf_counter()
            for _ in range(12):
                cnt = game.particles.step(plats, [(640.0, 360.0, 800_000.0, 28.0)], 0.0, 980.0, 1.0 / 120.0, 1280.0, 720.0)
            game.renderer.ctx.finish()
            gpu_ms = (time.perf_counter() - t0) * 1000.0 / 12.0
            assert cnt >= 45_000
            print(f"[PASS] GPU Compute 50,000 particles + 8x8 grid ({cnt:,} active): {gpu_ms:.2f} ms/step")

            # 4. Render Title, Settings, Pause, Victory Summary, Level Select, and all 10 levels
            game.mode = "playing"
            game._load_level(0, clear_corpses=True)
            game._activate_pause_item(2)  # Pause -> Settings
            assert game.mode == "settings" and game._settings_return_mode == "paused"
            game._adjust_setting(len(game._settings_items()) - 1, 1)  # Back -> Paused
            assert game.mode == "paused"
            game._draw_hud(game.levels[0], 120.0, 8.3, [])
            assert len(game._menu_hitboxes) == 4
            game._activate_pause_item(0)  # Resume -> Playing
            assert game.mode == "playing"

            for mode in ("title", "settings", "level_select", "victory", "playing"):
                game.mode = mode
                for lvl_idx in range(len(levels)):
                    if mode != "playing" and lvl_idx > 0:
                        continue
                    game._load_level(lvl_idx, clear_corpses=True)
                    lvl = game.levels[lvl_idx]
                    steps = 40 if mode == "playing" else 1
                    for step_i in range(steps):
                        t_sec = step_i * (1.0 / 60.0)
                        holes = game._active_black_holes(lvl, t_sec)
                        rideables = game.physics.get_rideable_aabbs()
                        if mode == "playing":
                            for sub in range(4):
                                cur_lvl = game.levels[game.level_idx]
                                game._step_traps_and_platforms(SIM_DT, cur_lvl)
                                rideables = game.physics.get_rideable_aabbs()
                                active_plats = [p for p in game.platforms if not p.broken]
                                solid_rects = [(p.x, p.y, p.w, p.h) for p in active_plats] + [
                                    (rx, ry, rw, rh) for rx, ry, rw, rh, _ in rideables
                                ]
                                deltas = [(p.dx, p.dy) for p in active_plats] + [(0.0, 0.0)] * len(rideables)
                                inp = PlayerInput(move_x=1.0, jump_pressed=(step_i % 25 == 0 and sub == 0))
                                game.player.step(SIM_DT, inp, solid_rects, deltas, [], seesaws=game.physics.seesaws)
                                if cur_lvl.is_boss:
                                    pcx, pcy = game.player.center()
                                    game.boss.step(SIM_DT, pcx, pcy, game.particles, game.physics)
                                if game._check_hazards_and_goals(cur_lvl, holes, rideables):
                                    break
                                game.physics.step(SIM_DT, 720.0)
                                if not game.player.alive:
                                    game._load_level(game.level_idx, clear_corpses=False)
                        active_plats = [p for p in game.platforms if not p.broken]
                        all_col = [(p.x, p.y, p.w, p.h) for p in active_plats] + [
                            (rx, ry, rw, rh) for rx, ry, rw, rh, _ in rideables
                        ]
                        plat_np = np.array(all_col, dtype=np.float32) if all_col else np.zeros((0, 4), dtype=np.float32)
                        num_p = game.particles.sync_platforms(plat_np)
                        cur_lvl = game.levels[game.level_idx]
                        lights = game._build_lights(cur_lvl, holes)
                        game._draw_world(cur_lvl, t_sec, holes, rideables)
                        game._draw_hud(cur_lvl, 120.0, 8.3, rideables)
                        game.renderer.render_frame(
                            time_sec=t_sec, shake=(0.0, 0.0), grav_sign=game.player.gravity_sign,
                            chaos=0.1, glitch=0.2, warp_pulse=0.3, tilt_rad=0.0, holes_list=holes,
                            lights=lights, particle_ssbo=game.particles.ssbo, plat_ssbo=game.particles.plat_ssbo,
                            num_platforms=num_p, max_particles=MAX_PARTICLES, hud_surface=game.hud_surface,
                        )
                        pygame.display.flip()

            boss = CompilerBoss()
            boss.reset()
            assert boss.hp == 6 and boss.phase == 1
            for i in range(3):
                nx, ny = boss.nodes[i].x, boss.nodes[i].y
                ev = boss.step(0.05, nx, ny, game.particles, game.physics)
                if i == 2:
                    assert ev == "slam" and boss.club_active and boss.phase == 2 and len(boss.nodes) == 2
            for i in range(2):
                nx, ny = boss.nodes[i].x, boss.nodes[i].y
                ev = boss.step(0.02, nx, ny, game.particles, game.physics)
                if i == 1:
                    assert ev == "phase3" and boss.phase == 3 and len(boss.nodes) == 1
            # Exercise Phase 3 laser state machine (idle -> charge -> fire)
            seen_states = set()
            for _ in range(180):
                boss.step(0.02, 100.0, 500.0, game.particles, game.physics)
                seen_states.add(boss.laser_state)
            assert {"idle", "charge", "fire"}.issubset(seen_states)
            nx, ny = boss.nodes[0].x, boss.nodes[0].y
            ev_end = boss.step(0.02, nx, ny, game.particles, game.physics)
            assert ev_end == "defeated" and boss.defeated
            projs_all = [rp for rp in game.physics.dynamic_polys if rp.lethal_projectile]
            assert all(rp.label == "WARNING" for rp in projs_all)
            print("[PASS] All menus, 10 levels, Boss 3-phase combat, WARNING containers, SDF shadows & bloom verified")

            # 5. Impossible Mode full mechanics verification
            before_campaign_highest = game.save_data.highest_unlocked
            game.sandbox_mode = False
            game.impossible_mode = True
            game.mode = "playing"
            game._load_level(0, clear_corpses=True)  # Stage 1 Impossible
            lvl1 = game.levels[0]
            # 2nd-step Trampoline Bait verification on goal ledge
            goal_pad = game.platforms[7]
            assert goal_pad.kind == "trampoline_bait"
            game.player.on_ground = False
            game.player.landed_platform_idx = 7
            game._check_hazards_and_goals(lvl1, [], [], prev_on_ground=False)
            assert goal_pad.bounce_count == 1 and game.player.vy == 0.0
            game._check_hazards_and_goals(lvl1, [], [], prev_on_ground=False)
            assert goal_pad.bounce_count == 2 and game.player.vy < -800.0

            # Shy Exit Portal verification
            game.player.x = lvl1.goal[0]
            game.player.y = lvl1.goal[1]
            game._step_traps_and_platforms(SIM_DT, lvl1)
            assert game.goal_shy_moved and game.active_goal != lvl1.goal

            # Near-miss roast + Rage Meter + Heatmap recording
            game.player.x = game.active_goal[0] + 10.0
            game.player.y = game.active_goal[1] + 10.0
            game._kill_player("IMPALED")
            assert "PX FROM EXIT" in game.toast_text
            assert game.rage_level > 0.0
            assert len(game.save_data.death_heatmap.get("0", [])) >= 1

            # Fake Checkpoint spike drop (Stage 2 Impossible)
            game._load_level(1, clear_corpses=True)
            lvl2 = game.levels[1]
            fx, fy = game.impossible_overlays[1].fake_checkpoint
            game.player.x = fx
            game.player.y = fy
            for _ in range(30):
                game._step_traps_and_platforms(0.02, lvl2)
            assert game.fake_cp_spike_dropped and any(rp.label == "SAVED?" for rp in game.physics.dynamic_polys)

            # Render all 10 Impossible stages with MIRROR.dll + Cracked Screen shader active
            game.save_data.impossible_deaths = 20
            game.show_heatmap = True
            for lvl_idx in range(len(levels)):
                game._load_level(lvl_idx, clear_corpses=True)
                cur_lvl = game.levels[lvl_idx]
                holes = game._active_black_holes(cur_lvl, 0.5)
                rideables = game.physics.get_rideable_aabbs()
                lights = game._build_lights(cur_lvl, holes)
                game._draw_world(cur_lvl, 0.5, holes, rideables)
                game._draw_hud(cur_lvl, 120.0, 8.3, rideables)
                game.renderer.render_frame(
                    time_sec=0.5, shake=(0.0, 0.0), grav_sign=game.player.gravity_sign,
                    chaos=0.4, glitch=0.2, warp_pulse=0.3, tilt_rad=0.0, holes_list=holes,
                    lights=lights, particle_ssbo=game.particles.ssbo, plat_ssbo=game.particles.plat_ssbo,
                    num_platforms=1, max_particles=MAX_PARTICLES, hud_surface=game.hud_surface,
                    mirror=1.0 if lvl_idx == 4 else 0.0, crack=1.0,
                )
                pygame.display.flip()
            assert game.save_data.highest_unlocked == before_campaign_highest, "Impossible mode must not alter Normal Campaign unlocks"
            print("[PASS] Impossible Mode (Trampoline, Shy Portal, Fake CP, Mirror/Crack shaders, Heatmap, Rage) verified")
        finally:
            game.close()


if __name__ == "__main__":
    test_sat_ragdoll_and_seesaw_stability()
    test_stage6_reachability_and_inverted_gravity()
    test_audio_channel_reservation()
    test_save_settings_sandbox_and_ranks()
    test_stage10_projectile_ttl_and_all_10_levels()
