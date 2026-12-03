"""HUD, menus, and overlay rendering extracted from the main simulation loop."""

from __future__ import annotations

import math
from typing import TYPE_CHECKING

import pygame

from break_physics import __version__
from break_physics.particles import MAX_PARTICLES

if TYPE_CHECKING:
    from break_physics.game import BreakPhysicsGame
    from break_physics.levels import LevelDef


def build_title_menu_items(game: BreakPhysicsGame) -> list[tuple[str, str]]:
    items: list[tuple[str, str]] = []
    if game.save_data.last_level > 0 or game.save_data.highest_unlocked > 0:
        st = min(game.save_data.last_level, len(game.levels) - 1) + 1
        items.append(("continue", f"CONTINUE CAMPAIGN (STAGE {st})"))
        items.append(("new_game", "NEW CAMPAIGN (STAGE 1)"))
    else:
        items.append(("new_game", "PLAY CAMPAIGN (10 LEVELS)"))

    if game.save_data.impossible_last_level > 0 or game.save_data.impossible_highest > 0:
        ist = min(game.save_data.impossible_last_level, len(game.levels) - 1) + 1
        items.append(("continue_impossible", f"CONTINUE IMPOSSIBLE (STAGE {ist})"))
        items.append(("new_impossible", "IMPOSSIBLE MODE (NEW RUN)"))
    else:
        items.append(("new_impossible", "IMPOSSIBLE MODE (TRYHARD ONLY)"))

    items.append(("level_select", "LEVEL SELECT"))
    items.append(("sandbox", "PARTICLE SANDBOX (60K GPU STRESS)"))
    items.append(("settings", "SETTINGS"))
    items.append(("quit", "QUIT"))
    return items


def build_pause_menu_items() -> list[tuple[str, str]]:
    return [
        ("resume", "RESUME GAME (ESC)"),
        ("restart", "RESTART STAGE (R)"),
        ("settings", "SETTINGS"),
        ("title", "SAVE & EXIT TO TITLE"),
    ]


def build_settings_items(game: BreakPhysicsGame) -> list[tuple[str, str]]:
    return [
        ("music_vol", f"MUSIC VOLUME: {int(round(game.audio.music_volume * 100))}%"),
        ("sfx_vol", f"SFX VOLUME:   {int(round(game.audio.sfx_volume * 100))}%"),
        ("shake", f"SCREEN SHAKE: {int(round(game.shake_scale * 100))}%"),
        ("ghost", f"GHOST REPLAY: {'ON' if game.show_ghost else 'OFF'}"),
        ("jump_up", f"W/UP KEY JUMPS: {'ON (CLASSIC)' if game.jump_with_up else 'OFF (PRO AIM)'}"),
        ("fullscreen", f"FULLSCREEN (F11): {'ON' if game.fullscreen else 'OFF'}"),
        ("game_speed", f"ASSIST GAME SPEED: {int(round(game.game_speed * 100))}%"),
        ("extra_dash", f"ASSIST EXTRA DASH: {'ON (2X)' if game.extra_air_dash else 'OFF'}"),
        ("back", "BACK TO MENU"),
    ]


def draw_hud(
    game: BreakPhysicsGame,
    lvl: LevelDef,
    fps: float,
    frame_ms: float,
    width: int,
    height: int,
) -> None:
    surf = game.hud_surface
    surf.fill((0, 0, 0, 0))
    game._menu_hitboxes = []
    game._update_hitboxes = []

    if game.mode == "title":
        _draw_title_hud(game, surf, width, height)
        return

    if game.mode == "level_select":
        _draw_level_select_hud(game, surf, width, height)
        return

    if game.mode == "settings":
        _draw_settings_hud(game, surf, width, height)
        return

    _draw_playing_hud(game, surf, lvl, fps, frame_ms, width, height)

    if game.mode == "paused":
        _draw_paused_overlay(game, surf, lvl, width)
        return

    if game.mode == "victory":
        _draw_victory_overlay(game, surf, width)
    elif game.toast_timer > 0.0 and game.toast_text:
        alpha = int(min(1.0, game.toast_timer * 2.5) * 255)
        bt = game.font_banner.render(game.toast_text, True, (255, 240, 245))
        bt.set_alpha(alpha)
        surf.blit(bt, (width * 0.5 - bt.get_width() * 0.5, 114))


def _draw_title_hud(game: BreakPhysicsGame, surf: pygame.Surface, width: int, height: int) -> None:
    t_main = game.font_hero.render("LAWBREAKER // 404", True, (240, 248, 255))
    t_sub = game.font_title.render("UNFAIR GPU PHYSICS-BREAKING RAGE PLATFORMER", True, (110, 240, 210))
    surf.blit(t_main, (width * 0.5 - t_main.get_width() * 0.5, 76))
    surf.blit(t_sub, (width * 0.5 - t_sub.get_width() * 0.5, 140))

    items = game._title_menu_items()
    game.menu_cursor = game.menu_cursor % len(items)
    for i, (action, label) in enumerate(items):
        sel = i == game.menu_cursor
        is_imp = "impossible" in action
        if sel:
            col = (255, 100, 145) if is_imp else (95, 255, 210)
        else:
            col = (235, 150, 175) if is_imp else (185, 200, 225)
        prefix = "> " if sel else "  "
        txt = game.font_title.render(prefix + label, True, col)
        x = int(width * 0.5 - txt.get_width() * 0.5)
        y = 215 + i * 48
        surf.blit(txt, (x, y))
        game._menu_hitboxes.append((pygame.Rect(x - 16, y - 4, txt.get_width() + 32, txt.get_height() + 8), i))

    foot = game.font_sub.render(
        f"Campaign Stage {min(game.save_data.last_level + 1, len(game.levels))}  |  Impossible Stage {min(game.save_data.impossible_last_level + 1, len(game.levels))} ({game.save_data.impossible_deaths}D)  |  Mouse / Keys",
        True,
        (145, 165, 195),
    )
    surf.blit(foot, (width * 0.5 - foot.get_width() * 0.5, height - 42))

    ver_lbl = game.font_sub.render(f"v{__version__}", True, (110, 145, 180))
    surf.blit(ver_lbl, (28, height - 42))

    u_state, u_rel, u_prog, u_msg, u_dismissed = game.updater.snapshot()
    if u_state == "available" and u_rel is not None and not u_dismissed:
        card = pygame.Rect(width - 418, height - 178, 390, 118)
        pygame.draw.rect(surf, (16, 24, 38, 240), card, border_radius=8)
        pygame.draw.rect(surf, (90, 255, 195, 235), card, width=2, border_radius=8)
        u_hdr = game.font_hud.render(f"UPDATE AVAILABLE: {u_rel.tag_name}", True, (95, 255, 205))
        u_note = game.font_proj.render(u_rel.notes[:44], True, (185, 205, 230))
        surf.blit(u_hdr, (card.x + 14, card.y + 12))
        surf.blit(u_note, (card.x + 14, card.y + 38))
        btn_upd = pygame.Rect(card.x + 14, card.y + 70, 190, 32)
        btn_lat = pygame.Rect(card.x + 216, card.y + 70, 96, 32)
        pygame.draw.rect(surf, (30, 165, 125, 235), btn_upd, border_radius=5)
        pygame.draw.rect(surf, (55, 68, 92, 220), btn_lat, border_radius=5)
        t_upd = game.font_proj.render("UPDATE & RESTART", True, (255, 255, 255))
        t_lat = game.font_proj.render("LATER", True, (220, 230, 245))
        surf.blit(t_upd, (btn_upd.centerx - t_upd.get_width() // 2, btn_upd.centery - t_upd.get_height() // 2))
        surf.blit(t_lat, (btn_lat.centerx - t_lat.get_width() // 2, btn_lat.centery - t_lat.get_height() // 2))
        game._update_hitboxes.append((btn_upd, "update"))
        game._update_hitboxes.append((btn_lat, "later"))
    elif u_state == "downloading" and u_rel is not None:
        box = pygame.Rect(width - 360, height - 98, 332, 54)
        pygame.draw.rect(surf, (16, 24, 38, 235), box, border_radius=6)
        pygame.draw.rect(surf, (90, 235, 255, 220), box, width=2, border_radius=6)
        dl_t = game.font_proj.render(f"DOWNLOADING {u_rel.tag_name}: {int(u_prog * 100)}%", True, (225, 245, 255))
        surf.blit(dl_t, (box.x + 12, box.y + 8))
        pygame.draw.rect(surf, (40, 52, 72, 220), (box.x + 12, box.y + 32, box.w - 24, 10), border_radius=3)
        pygame.draw.rect(surf, (65, 235, 200, 245), (box.x + 12, box.y + 32, int((box.w - 24) * u_prog), 10), border_radius=3)
    else:
        chk_rect = pygame.Rect(width - 168, height - 48, 144, 28)
        pygame.draw.rect(surf, (24, 32, 48, 210), chk_rect, border_radius=5)
        pygame.draw.rect(surf, (95, 165, 215, 180), chk_rect, width=1, border_radius=5)
        chk_t = game.font_proj.render("CHECK UPDATES", True, (170, 215, 250))
        surf.blit(chk_t, (chk_rect.centerx - chk_t.get_width() // 2, chk_rect.centery - chk_t.get_height() // 2))
        game._update_hitboxes.append((chk_rect, "check"))
        if u_msg:
            m_col = (255, 145, 160) if u_state == "error" else (145, 225, 195)
            ms = game.font_proj.render(u_msg[:56], True, m_col)
            surf.blit(ms, (width - ms.get_width() - 24, height - 70))

    if game.toast_timer > 0.0 and game.toast_text:
        bt = game.font_title.render(game.toast_text, True, (255, 145, 165))
        surf.blit(bt, (width * 0.5 - bt.get_width() * 0.5, height - 82))


def _draw_level_select_hud(game: BreakPhysicsGame, surf: pygame.Surface, width: int, height: int) -> None:
    mode_lbl = "IMPOSSIBLE" if game.level_select_impossible else "CAMPAIGN"
    hdr = game.font_banner.render(
        f"SELECT LEVEL [{mode_lbl}]  (Tab: Switch | U: Unlock | Esc: Back)",
        True,
        (255, 110, 155) if game.level_select_impossible else (110, 245, 210),
    )
    surf.blit(hdr, (width * 0.5 - hdr.get_width() * 0.5, 38))
    unlocked_cap = game.save_data.impossible_highest if game.level_select_impossible else game.save_data.highest_unlocked
    rec_map = game.save_data.impossible_levels if game.level_select_impossible else game.save_data.levels
    for i, lv in enumerate(game.levels):
        unlocked = i <= unlocked_cap
        sel = i == game.level_select_cursor
        rec = rec_map.get(str(i))
        stat = ""
        if rec and rec.cleared and rec.best_time is not None:
            stat = f"  [BEST {rec.best_time:.2f}s | {rec.fewest_deaths}D]"
        elif not unlocked:
            stat = "  [LOCKED]"
        col = (95, 255, 210) if sel else ((225, 235, 250) if unlocked else (110, 120, 140))
        prefix = "> " if sel else "  "
        line = game.font_title.render(prefix + lv.name + stat, True, col)
        x, y = 140, 114 + i * 50
        surf.blit(line, (x, y))
        game._menu_hitboxes.append((pygame.Rect(x - 12, y - 4, line.get_width() + 24, line.get_height() + 8), i))
    if game.toast_timer > 0.0 and game.toast_text:
        bt = game.font_title.render(game.toast_text, True, (255, 145, 165))
        surf.blit(bt, (width * 0.5 - bt.get_width() * 0.5, height - 54))


def _draw_settings_hud(game: BreakPhysicsGame, surf: pygame.Surface, width: int, height: int) -> None:
    hdr = game.font_banner.render("SETTINGS  (Left/Right or Click | Esc: Back)", True, (110, 245, 210))
    surf.blit(hdr, (width * 0.5 - hdr.get_width() * 0.5, 64))
    items = game._settings_items()
    game.settings_cursor = game.settings_cursor % len(items)
    for i, (_key, label) in enumerate(items):
        sel = i == game.settings_cursor
        col = (95, 255, 210) if sel else (200, 215, 240)
        prefix = "> " if sel else "  "
        txt = game.font_banner.render(prefix + label, True, col)
        x = int(width * 0.5 - txt.get_width() * 0.5)
        y = 140 + i * 54
        surf.blit(txt, (x, y))
        game._menu_hitboxes.append((pygame.Rect(x - 16, y - 4, txt.get_width() + 32, txt.get_height() + 8), i))
    if game.toast_timer > 0.0 and game.toast_text:
        bt = game.font_title.render(game.toast_text, True, (255, 185, 115))
        surf.blit(bt, (width * 0.5 - bt.get_width() * 0.5, height - 54))


def _draw_playing_hud(
    game: BreakPhysicsGame,
    surf: pygame.Surface,
    lvl: LevelDef,
    fps: float,
    frame_ms: float,
    width: int,
    height: int,
) -> None:
    tag = " [SANDBOX]" if game.sandbox_mode else (" [IMPOSSIBLE]" if game.impossible_mode else "")
    if game.game_speed < 0.999 or game.extra_air_dash:
        tag += " [ASSIST]"
    t1 = game.font_title.render(lvl.name + tag, True, (255, 130, 165) if game.impossible_mode else (240, 246, 255))
    t2 = game.font_sub.render(lvl.subtitle, True, (155, 175, 210))
    surf.blit(t1, (32, 26))
    surf.blit(t2, (32, 54))

    stats_str = f"DEATHS: {game.deaths}   TIME: {game.total_time:06.2f}s"
    st = game.font_title.render(stats_str, True, (255, 105, 130))
    surf.blit(st, (width - st.get_width() - 32, 26))

    if game.impossible_mode:
        r_pct = int(round(game.rage_level * 100))
        r_col = (255, max(45, 210 - r_pct * 2), 95)
        r_txt = game.font_hud.render(f"RAGE: {r_pct:3d}%  |  H: HEATMAP {'ON' if game.show_heatmap else 'OFF'}", True, r_col)
        surf.blit(r_txt, (width - r_txt.get_width() - 32, 58))

    if game.sandbox_mode:
        ht = game.font_sub.render("SANDBOX: F2 Next Stage | F5 +15k Particles | F3 Telemetry | Esc Menu", True, (150, 170, 200))
        surf.blit(ht, (32, height - 24))
    elif lvl.hint:
        ht = game.font_sub.render(lvl.hint, True, (150, 170, 200))
        surf.blit(ht, (32, height - 24))

    if lvl.rewind_interval > 0.0:
        rem = max(0.0, lvl.rewind_interval - game.rewind_timer)
        rw_txt = game.font_hud.render(f"REWIND IN {rem:.1f}s", True, (215, 140, 255))
        surf.blit(rw_txt, (width - rw_txt.get_width() - 32, 82 if game.impossible_mode else 58))

    overlay = game._current_overlay()
    if overlay is not None:
        for lx, ly, lmsg in overlay.lying_hints:
            lh = game.font_hud.render(lmsg, True, (90, 255, 165))
            surf.blit(lh, (lx, ly))

    if lvl.is_boss and game.boss.active and not game.boss.defeated:
        bar_w = 380
        bx = width // 2 - bar_w // 2
        by = 80
        pygame.draw.rect(surf, (45, 20, 35, 220), (bx, by, bar_w, 24), border_radius=4)
        fill_w = int(bar_w * (game.boss.hp / game.boss.max_hp))
        pygame.draw.rect(surf, (255, 55, 105, 240), (bx + 2, by + 2, max(0, fill_w - 4), 20), border_radius=3)
        b_lbl = game.font_hud.render(
            f"THE COMPILER [P{game.boss.phase}/3]  HP: {game.boss.hp}/{game.boss.max_hp}",
            True,
            (255, 245, 250),
        )
        surf.blit(b_lbl, (width // 2 - b_lbl.get_width() // 2, by + 4))

        if game.boss.club_active:
            v0, _, v2, _ = game.boss.club_quad()
            cx_c = (v0[0] + v2[0]) * 0.5
            cy_c = (v0[1] + v2[1]) * 0.5
            lbl = game._get_label_surface(game.font_block, "WARNING!")
            rot = pygame.transform.rotate(lbl, -math.degrees(game.boss.club_angle))
            surf.blit(rot, (cx_c - rot.get_width() * 0.5, cy_c - rot.get_height() * 0.5))

        for node in game.boss.nodes:
            if node.alive:
                ntxt = game.font_sub.render("REFACTOR", True, (180, 255, 220))
                surf.blit(ntxt, (node.x - ntxt.get_width() * 0.5, node.y - 38))

    for rp in game.physics.dynamic_polys:
        if rp.label and math.isfinite(rp.x) and math.isfinite(rp.y) and math.isfinite(rp.angle):
            ang_deg = -math.degrees(rp.angle)
            font = game.font_proj if rp.lethal_projectile else game.font_block
            txt_surf = game._get_label_surface(font, rp.label)
            rot = txt_surf if abs(ang_deg) < 0.25 else pygame.transform.rotate(txt_surf, ang_deg)
            surf.blit(rot, (rp.x - rot.get_width() * 0.5, rp.y - rot.get_height() * 0.5))

    if game.show_telemetry:
        corpses_n = len(game.particles.corpse_rects)
        tel = (
            f"FPS:{fps:5.1f} ({frame_ms:4.1f}ms) | "
            f"GPU Particles:{game.particles.active_count:,}/{MAX_PARTICLES:,} | "
            f"Bodies:{len(game.physics.dynamic_polys)} | "
            f"CorpseCells:{corpses_n} | 240Hz"
        )
        badge = game.font_hud.render(tel, True, (110, 245, 200))
        tel_y = 112 if (lvl.is_boss and game.boss.active and not game.boss.defeated) else 80
        surf.blit(badge, (32, tel_y))

    if game.fake_crash_timer > 0.0:
        box = pygame.Rect(width // 2 - 220, 96, 440, 128)
        pygame.draw.rect(surf, (238, 238, 242, 240), box, border_radius=6)
        pygame.draw.rect(surf, (180, 40, 60, 255), box, width=3, border_radius=6)
        c1 = game.font_title.render("LAWBREAKER // 404 is not responding", True, (25, 25, 35))
        c2 = game.font_sub.render("Just kidding. Keep jumping!", True, (90, 30, 45))
        surf.blit(c1, (box.centerx - c1.get_width() // 2, box.y + 28))
        surf.blit(c2, (box.centerx - c2.get_width() // 2, box.y + 72))


def _draw_paused_overlay(game: BreakPhysicsGame, surf: pygame.Surface, lvl: LevelDef, width: int) -> None:
    surf.blit(game._pause_dim, (0, 0))
    panel = pygame.Rect(width // 2 - 260, 170, 520, 360)
    pygame.draw.rect(surf, (18, 24, 38, 240), panel, border_radius=10)
    pygame.draw.rect(surf, (95, 255, 210, 230), panel, width=2, border_radius=10)
    phdr = game.font_banner.render("PAUSED", True, (95, 255, 210))
    psub = game.font_sub.render(lvl.name, True, (165, 185, 220))
    surf.blit(phdr, (panel.centerx - phdr.get_width() // 2, panel.y + 26))
    surf.blit(psub, (panel.centerx - psub.get_width() // 2, panel.y + 72))
    pitems = game._pause_menu_items()
    game.pause_cursor = game.pause_cursor % len(pitems)
    for i, (_act, label) in enumerate(pitems):
        sel = i == game.pause_cursor
        col = (95, 255, 210) if sel else (210, 222, 245)
        prefix = "> " if sel else "  "
        txt = game.font_title.render(prefix + label, True, col)
        tx = int(panel.centerx - txt.get_width() * 0.5)
        ty = panel.y + 124 + i * 52
        surf.blit(txt, (tx, ty))
        game._menu_hitboxes.append((pygame.Rect(tx - 16, ty - 4, txt.get_width() + 32, txt.get_height() + 8), i))


def _draw_victory_overlay(game: BreakPhysicsGame, surf: pygame.Surface, width: int) -> None:
    surf.blit(game._victory_dim, (0, 0))
    card = pygame.Rect(width // 2 - 330, 150, 660, 390)
    border_col = (255, 105, 155, 240) if game.impossible_mode else (90, 255, 185, 240)
    pygame.draw.rect(surf, (15, 21, 34, 242), card, border_radius=12)
    pygame.draw.rect(surf, border_col, card, width=3, border_radius=12)

    if game.sandbox_mode:
        mode_tag = "PARTICLE SANDBOX"
        hdr_txt = "SANDBOX RUN COMPLETE!"
    elif game.impossible_mode:
        mode_tag = "IMPOSSIBLE MODE"
        hdr_txt = "IMPOSSIBLE MODE CONQUERED!!"
    else:
        mode_tag = "STANDARD CAMPAIGN"
        hdr_txt = "200 OK // COMPILER DEFEATED!"

    overall_rank = "S" if game.run_deaths == 0 else ("A" if game.run_deaths <= 8 else ("B" if game.run_deaths <= 25 else "C"))
    v1 = game.font_banner.render(hdr_txt, True, (90, 255, 185) if not game.impossible_mode else (255, 115, 165))
    v_mode = game.font_hud.render(f"MODE: {mode_tag}   |   STAGES: {len(game.levels)}/{len(game.levels)}", True, (165, 190, 225))
    v_rank = game.font_hero.render(f"RANK {overall_rank}", True, (255, 220, 95))
    v_stats = game.font_title.render(
        f"CLEAR TIME: {game.total_time:.2f}s   |   RUN DEATHS: {game.run_deaths}",
        True,
        (240, 248, 255),
    )
    v_tot = game.font_sub.render(
        f"Career Deaths ({mode_tag}): {game.deaths}",
        True,
        (170, 185, 215),
    )
    v_foot = game.font_hud.render("R: Play Again   |   Esc: Title Screen   |   Screenshot to Share!", True, (110, 245, 210))
    surf.blit(v1, (card.centerx - v1.get_width() // 2, card.y + 32))
    surf.blit(v_mode, (card.centerx - v_mode.get_width() // 2, card.y + 84))
    surf.blit(v_rank, (card.centerx - v_rank.get_width() // 2, card.y + 132))
    surf.blit(v_stats, (card.centerx - v_stats.get_width() // 2, card.y + 216))
    surf.blit(v_tot, (card.centerx - v_tot.get_width() // 2, card.y + 266))
    surf.blit(v_foot, (card.centerx - v_foot.get_width() // 2, card.y + 332))
