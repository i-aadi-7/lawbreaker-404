"""10 Handcrafted physics-breaking levels + Boss Arena for LAWBREAKER // 404."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class PlatformDef:
    x: float
    y: float
    w: float
    h: float
    kind: str = "solid"  # "solid" | "shatter" | "melt" | "rewind" | "dodge" | "crush_wall" | "trampoline_bait"
    color: tuple[float, float, float, float] = (0.18, 0.24, 0.34, 1.0)
    move_dx: float = 0.0
    move_dy: float = 0.0
    speed: float = 1.0
    delay: float = 0.14


@dataclass
class ImpossibleOverlay:
    """Per-stage ragebait modifiers active only in IMPOSSIBLE MODE."""

    phantom_spikes: list[SpikeDef] = field(default_factory=list)
    shy_goal_target: tuple[float, float, float, float] | None = None
    fake_checkpoint: tuple[float, float] | None = None
    mirror_zone: tuple[float, float, float, float] | None = None
    lying_hints: list[tuple[float, float, str]] = field(default_factory=list)
    trampoline_platform_indices: list[int] = field(default_factory=list)
    corpse_vortex_pit: tuple[float, float] | None = None
    extra_black_hole: BlackHoleDef | None = None
    rewind_speed_mult: float = 1.0


@dataclass
class SpikeDef:
    x: float
    y: float
    w: float
    h: float
    orientation: str = "up"  # "up" | "down"


@dataclass
class BlackHoleDef:
    x: float
    y: float
    strength: float
    radius: float = 28.0
    orbit_rx: float = 0.0
    orbit_ry: float = 0.0
    orbit_speed: float = 1.0
    active_after_x: float = -1.0


@dataclass
class HudTrapDef:
    trigger_x: float
    cx: float
    cy: float
    w: float
    h: float
    label: str
    color: tuple[float, float, float, float] = (0.98, 0.24, 0.42, 1.0)
    vx: float = 0.0
    vy: float = 80.0


@dataclass
class GravityZoneDef:
    x: float
    y: float
    w: float
    h: float
    target_g_sign: float


@dataclass
class ScrambleZoneDef:
    x: float
    y: float
    w: float
    h: float


@dataclass
class SeesawDef:
    pivot_x: float
    pivot_y: float
    length: float = 240.0


@dataclass
class LevelDef:
    index: int
    name: str
    subtitle: str
    spawn: tuple[float, float]
    goal: tuple[float, float, float, float]
    mimic_goal: tuple[float, float, float, float] | None = None
    platforms: list[PlatformDef] = field(default_factory=list)
    spikes: list[SpikeDef] = field(default_factory=list)
    black_holes: list[BlackHoleDef] = field(default_factory=list)
    hud_traps: list[HudTrapDef] = field(default_factory=list)
    gravity_zones: list[GravityZoneDef] = field(default_factory=list)
    scramble_zones: list[ScrambleZoneDef] = field(default_factory=list)
    seesaws: list[SeesawDef] = field(default_factory=list)
    rewind_interval: float = 0.0
    initial_gravity_sign: float = 1.0
    window_troll: bool = False
    fake_crash_x: float = -1.0
    is_boss: bool = False
    par_time: float = 18.0
    par_deaths: int = 2
    hint: str = ""


def _border_walls() -> list[PlatformDef]:
    return [
        PlatformDef(0.0, 0.0, 24.0, 720.0, "solid", (0.12, 0.15, 0.22, 1.0)),
        PlatformDef(1256.0, 0.0, 24.0, 720.0, "solid", (0.12, 0.15, 0.22, 1.0)),
        PlatformDef(0.0, 0.0, 1280.0, 24.0, "solid", (0.12, 0.15, 0.22, 1.0)),
    ]


def build_levels() -> list[LevelDef]:
    # 1. TRUST ISSUES
    lvl1 = LevelDef(
        index=1,
        name="01 // TRUST ISSUES",
        subtitle="Floor is optional. Melted pads turn into lethal GPU lava.",
        spawn=(85.0, 520.0),
        goal=(1140.0, 410.0, 42.0, 56.0),
        hint="A/D Move | Space Jump | Shift/E/J/Right-Click Dash | R Instant Retry",
        platforms=[
            *_border_walls(),
            PlatformDef(24.0, 580.0, 210.0, 140.0, "solid", (0.20, 0.28, 0.40, 1.0)),
            PlatformDef(255.0, 575.0, 210.0, 28.0, "shatter", (0.30, 0.72, 1.0, 1.0), delay=0.11),
            PlatformDef(500.0, 535.0, 185.0, 32.0, "melt", (0.95, 0.55, 0.18, 1.0), delay=0.55),
            PlatformDef(735.0, 495.0, 130.0, 28.0, "dodge", (0.68, 0.40, 1.0, 1.0), move_dx=95.0, move_dy=-30.0),
            PlatformDef(995.0, 466.0, 261.0, 254.0, "solid", (0.20, 0.28, 0.40, 1.0)),
        ],
        spikes=[
            SpikeDef(234.0, 692.0, 761.0, 28.0, "up"),
            SpikeDef(1055.0, 444.0, 36.0, 22.0, "up"),
        ],
    )

    # 2. SPAGHETTI GRAVITY
    lvl2 = LevelDef(
        index=2,
        name="02 // SPAGHETTI GRAVITY",
        subtitle="Light bends. Up is down. Your jump arc lies.",
        spawn=(75.0, 530.0),
        goal=(1140.0, 132.0, 42.0, 56.0),
        hint="Cross the cyan field to invert gravity. Use the Black Hole's curve!",
        platforms=[
            PlatformDef(0.0, 0.0, 24.0, 720.0, "solid", (0.12, 0.15, 0.22, 1.0)),
            PlatformDef(1256.0, 0.0, 24.0, 720.0, "solid", (0.12, 0.15, 0.22, 1.0)),
            PlatformDef(24.0, 590.0, 260.0, 130.0, "solid", (0.20, 0.28, 0.40, 1.0)),
            PlatformDef(310.0, 520.0, 140.0, 28.0, "solid", (0.24, 0.36, 0.52, 1.0)),
            PlatformDef(380.0, 0.0, 876.0, 72.0, "solid", (0.20, 0.28, 0.40, 1.0)),
            PlatformDef(740.0, 220.0, 125.0, 26.0, "shatter", (0.30, 0.72, 1.0, 1.0), delay=0.14),
            PlatformDef(970.0, 72.0, 286.0, 60.0, "solid", (0.20, 0.28, 0.40, 1.0)),
            PlatformDef(0.0, 696.0, 1280.0, 24.0, "solid", (0.12, 0.15, 0.22, 1.0)),
        ],
        spikes=[
            SpikeDef(284.0, 672.0, 972.0, 24.0, "up"),
            SpikeDef(560.0, 72.0, 120.0, 24.0, "down"),
            SpikeDef(850.0, 72.0, 85.0, 24.0, "down"),
        ],
        gravity_zones=[GravityZoneDef(410.0, 0.0, 870.0, 720.0, target_g_sign=-1.0)],
        black_holes=[BlackHoleDef(x=790.0, y=340.0, strength=950_000.0, radius=30.0, active_after_x=430.0)],
    )

    # 3. THE HUD HATES YOU
    lvl3 = LevelDef(
        index=3,
        name="03 // THE HUD HATES YOU",
        subtitle="Stand on your own UI. Trust no golden flags.",
        spawn=(75.0, 520.0),
        goal=(1160.0, 392.0, 42.0, 56.0),
        mimic_goal=(925.0, 514.0, 40.0, 56.0),
        hint="Step forward to wake the HUD. Watch your head—then stand on it!",
        platforms=[
            *_border_walls(),
            PlatformDef(24.0, 570.0, 250.0, 150.0, "solid", (0.20, 0.28, 0.40, 1.0)),
            PlatformDef(274.0, 650.0, 486.0, 70.0, "solid", (0.16, 0.20, 0.28, 1.0)),
            PlatformDef(760.0, 570.0, 320.0, 150.0, "solid", (0.20, 0.28, 0.40, 1.0)),
            PlatformDef(1080.0, 448.0, 176.0, 272.0, "solid", (0.20, 0.28, 0.40, 1.0)),
        ],
        spikes=[SpikeDef(280.0, 626.0, 474.0, 24.0, "up")],
        hud_traps=[
            HudTrapDef(175.0, 395.0, 85.0, 165.0, 52.0, "HUD_DEATHS", (0.98, 0.24, 0.44, 1.0), vy=140.0),
            HudTrapDef(235.0, 615.0, 85.0, 175.0, 52.0, "WARNING!", (1.0, 0.68, 0.14, 1.0), vy=170.0),
        ],
    )

    # 4. TEMPORAL GASLIGHTING
    lvl4 = LevelDef(
        index=4,
        name="04 // TEMPORAL GASLIGHTING",
        subtitle="Every 3 seconds, reality rewinds—except your momentum.",
        spawn=(75.0, 520.0),
        goal=(1140.0, 264.0, 42.0, 56.0),
        rewind_interval=3.2,
        hint="Watch the purple rewind ring! Time snaps moving platforms back.",
        platforms=[
            *_border_walls(),
            PlatformDef(24.0, 580.0, 190.0, 140.0, "solid", (0.20, 0.28, 0.40, 1.0)),
            PlatformDef(245.0, 520.0, 150.0, 26.0, "rewind", (0.72, 0.32, 1.0, 1.0), move_dx=170.0, move_dy=-60.0, speed=0.85),
            PlatformDef(560.0, 430.0, 145.0, 28.0, "melt", (0.95, 0.55, 0.18, 1.0), delay=0.65),
            PlatformDef(740.0, 420.0, 150.0, 26.0, "rewind", (0.72, 0.32, 1.0, 1.0), move_dx=185.0, move_dy=-95.0, speed=0.95),
            PlatformDef(1065.0, 320.0, 191.0, 400.0, "solid", (0.20, 0.28, 0.40, 1.0)),
            PlatformDef(0.0, 696.0, 1280.0, 24.0, "solid", (0.12, 0.15, 0.22, 1.0)),
        ],
        spikes=[
            SpikeDef(214.0, 672.0, 851.0, 24.0, "up"),
            SpikeDef(620.0, 24.0, 24.0, 160.0, "down"),
        ],
    )

    # 5. ENGINE MELTDOWN
    lvl5 = LevelDef(
        index=5,
        name="05 // ENGINE MELTDOWN",
        subtitle="Shatter, falling HUD, orbiting black hole & ceiling escape.",
        spawn=(72.0, 520.0),
        goal=(1150.0, 134.0, 44.0, 56.0),
        rewind_interval=3.8,
        hint="Shatter -> Falling HUD -> Orbiting Black Hole -> Inverted Ceiling Exit!",
        platforms=[
            *_border_walls(),
            PlatformDef(24.0, 580.0, 175.0, 140.0, "solid", (0.20, 0.28, 0.40, 1.0)),
            PlatformDef(225.0, 540.0, 150.0, 26.0, "shatter", (0.30, 0.72, 1.0, 1.0), delay=0.12),
            PlatformDef(395.0, 645.0, 255.0, 75.0, "solid", (0.16, 0.20, 0.28, 1.0)),
            PlatformDef(675.0, 510.0, 135.0, 26.0, "rewind", (0.72, 0.32, 1.0, 1.0), move_dx=110.0, move_dy=-90.0, speed=0.9),
            PlatformDef(840.0, 24.0, 416.0, 52.0, "solid", (0.20, 0.28, 0.40, 1.0)),
            PlatformDef(0.0, 696.0, 1280.0, 24.0, "solid", (0.12, 0.15, 0.22, 1.0)),
        ],
        spikes=[
            SpikeDef(199.0, 672.0, 196.0, 24.0, "up"),
            SpikeDef(395.0, 621.0, 255.0, 24.0, "up"),
            SpikeDef(650.0, 672.0, 606.0, 24.0, "up"),
            SpikeDef(940.0, 76.0, 80.0, 22.0, "down"),
        ],
        hud_traps=[HudTrapDef(235.0, 520.0, 80.0, 190.0, 52.0, "SYS_PANIC", (0.98, 0.24, 0.44, 1.0), vy=175.0)],
        black_holes=[BlackHoleDef(810.0, 320.0, 900_000.0, 28.0, orbit_rx=70.0, orbit_ry=55.0, orbit_speed=1.35, active_after_x=520.0)],
        gravity_zones=[GravityZoneDef(845.0, 0.0, 435.0, 720.0, target_g_sign=-1.0)],
    )

    # 6. CORPSE BRIDGE & SEESAW
    lvl6 = LevelDef(
        index=6,
        name="06 // CORPSE BRIDGE",
        subtitle="Your deaths build the bridge. Balance the physics seesaw.",
        spawn=(72.0, 520.0),
        goal=(1140.0, 364.0, 42.0, 56.0),
        par_time=20.0,
        par_deaths=3,
        hint="Walk the Seesaw (it tips under weight & debris!) or pile deaths over spikes!",
        platforms=[
            *_border_walls(),
            PlatformDef(24.0, 580.0, 200.0, 140.0, "solid", (0.20, 0.28, 0.40, 1.0)),
            # Shattering roof overhang that drops chunks onto the left side of the seesaw!
            PlatformDef(310.0, 320.0, 140.0, 24.0, "shatter", (0.30, 0.72, 1.0, 1.0), delay=0.10),
            # Mid island
            PlatformDef(580.0, 520.0, 120.0, 200.0, "solid", (0.20, 0.28, 0.40, 1.0)),
            # Shallow pit right after mid island where corpses can pile up or dash across
            PlatformDef(700.0, 620.0, 235.0, 100.0, "solid", (0.16, 0.20, 0.28, 1.0)),
            # Goal ledge (clearable via jump+dash OR corpse-bridging)
            PlatformDef(935.0, 420.0, 321.0, 300.0, "solid", (0.20, 0.28, 0.40, 1.0)),
        ],
        spikes=[
            SpikeDef(224.0, 692.0, 356.0, 28.0, "up"),
            SpikeDef(706.0, 596.0, 224.0, 24.0, "up"),
        ],
        seesaws=[
            SeesawDef(pivot_x=405.0, pivot_y=545.0, length=260.0),
        ],
        hud_traps=[
            HudTrapDef(160.0, 330.0, 90.0, 110.0, 44.0, "WARNING", (0.35, 0.85, 0.72, 1.0), vy=130.0),
        ],
    )

    # 7. CONTROLLED CHAOS (Control-Scramble Zone + Dual Seesaw)
    lvl7 = LevelDef(
        index=7,
        name="07 // CONTROLLED CHAOS",
        subtitle="Magenta glitch zones swap Left <-> Right mid-jump.",
        spawn=(72.0, 520.0),
        goal=(1140.0, 364.0, 42.0, 56.0),
        hint="In MAGENTA zones, A and D are swapped! Stay calm and dash cleanly.",
        platforms=[
            *_border_walls(),
            PlatformDef(24.0, 580.0, 190.0, 140.0, "solid", (0.20, 0.28, 0.40, 1.0)),
            PlatformDef(260.0, 525.0, 140.0, 26.0, "solid", (0.24, 0.36, 0.52, 1.0)),
            PlatformDef(460.0, 470.0, 150.0, 26.0, "shatter", (0.30, 0.72, 1.0, 1.0), delay=0.14),
            PlatformDef(680.0, 460.0, 150.0, 26.0, "dodge", (0.68, 0.40, 1.0, 1.0), move_dx=75.0, move_dy=-25.0),
            PlatformDef(995.0, 420.0, 261.0, 300.0, "solid", (0.20, 0.28, 0.40, 1.0)),
            PlatformDef(0.0, 696.0, 1280.0, 24.0, "solid", (0.12, 0.15, 0.22, 1.0)),
        ],
        spikes=[SpikeDef(214.0, 672.0, 781.0, 24.0, "up")],
        scramble_zones=[ScrambleZoneDef(420.0, 0.0, 470.0, 720.0)],
        black_holes=[BlackHoleDef(640.0, 260.0, 720_000.0, 24.0, active_after_x=350.0)],
    )

    # 8. WINDOW TERROR (OS Window Shake + Crushing Walls + Fake Crash Mimic)
    lvl8 = LevelDef(
        index=8,
        name="08 // WINDOW TERROR",
        subtitle="The window itself is trying to kill you. Ignore the fake crash.",
        spawn=(90.0, 520.0),
        goal=(1110.0, 364.0, 42.0, 56.0),
        window_troll=True,
        fake_crash_x=580.0,
        hint="Move fast! The walls close in—and don't panic when the window 'freezes'!",
        platforms=[
            PlatformDef(0.0, 0.0, 1280.0, 24.0, "solid", (0.12, 0.15, 0.22, 1.0)),
            # Crushing left & right walls!
            PlatformDef(0.0, 24.0, 28.0, 696.0, "crush_wall", (0.95, 0.20, 0.35, 1.0), move_dx=14.0),
            PlatformDef(1252.0, 24.0, 28.0, 696.0, "crush_wall", (0.95, 0.20, 0.35, 1.0), move_dx=-10.0),
            # Stepping stones
            PlatformDef(24.0, 580.0, 200.0, 140.0, "solid", (0.20, 0.28, 0.40, 1.0)),
            PlatformDef(275.0, 520.0, 150.0, 28.0, "solid", (0.24, 0.36, 0.52, 1.0)),
            PlatformDef(490.0, 465.0, 165.0, 28.0, "solid", (0.24, 0.36, 0.52, 1.0)),
            PlatformDef(720.0, 440.0, 160.0, 28.0, "shatter", (0.30, 0.72, 1.0, 1.0), delay=0.16),
            PlatformDef(950.0, 420.0, 300.0, 300.0, "solid", (0.20, 0.28, 0.40, 1.0)),
            PlatformDef(0.0, 696.0, 1280.0, 24.0, "solid", (0.12, 0.15, 0.22, 1.0)),
        ],
        spikes=[SpikeDef(224.0, 672.0, 726.0, 24.0, "up")],
    )

    # 9. DUAL SINGULARITY
    lvl9 = LevelDef(
        index=9,
        name="09 // DUAL SINGULARITY",
        subtitle="Two black holes. Four dimensions of regret.",
        spawn=(72.0, 520.0),
        goal=(1140.0, 144.0, 42.0, 56.0),
        rewind_interval=3.5,
        hint="Ride the twin gravitational lensing curves to the upper-right portal.",
        platforms=[
            *_border_walls(),
            PlatformDef(24.0, 580.0, 190.0, 140.0, "solid", (0.20, 0.28, 0.40, 1.0)),
            PlatformDef(270.0, 500.0, 140.0, 26.0, "rewind", (0.72, 0.32, 1.0, 1.0), move_dx=90.0, move_dy=-70.0, speed=0.9),
            PlatformDef(540.0, 390.0, 130.0, 26.0, "melt", (0.95, 0.55, 0.18, 1.0), delay=0.65),
            PlatformDef(790.0, 300.0, 140.0, 26.0, "shatter", (0.30, 0.72, 1.0, 1.0), delay=0.15),
            PlatformDef(1050.0, 200.0, 206.0, 520.0, "solid", (0.20, 0.28, 0.40, 1.0)),
            PlatformDef(0.0, 696.0, 1280.0, 24.0, "solid", (0.12, 0.15, 0.22, 1.0)),
        ],
        spikes=[
            SpikeDef(214.0, 672.0, 836.0, 24.0, "up"),
            SpikeDef(1050.0, 176.0, 52.0, 24.0, "up"),
        ],
        black_holes=[
            BlackHoleDef(460.0, 260.0, 780_000.0, 26.0, orbit_rx=45.0, orbit_ry=45.0, orbit_speed=1.2),
            BlackHoleDef(850.0, 450.0, 840_000.0, 26.0, orbit_rx=50.0, orbit_ry=35.0, orbit_speed=-1.4),
        ],
    )

    # 10. BOSS: THE COMPILER
    lvl10 = LevelDef(
        index=10,
        name="10 // BOSS: THE COMPILER",
        subtitle="3 Phases! Break green REFACTOR orbs & dodge WARNING volleys, club, and laser!",
        spawn=(90.0, 520.0),
        goal=(1150.0, 524.0, 44.0, 56.0),  # Unlocks once boss is defeated
        is_boss=True,
        hint="Break all 3 waves of REFACTOR orbs! Watch the amber laser telegraph!",
        platforms=[
            *_border_walls(),
            # Arena floor
            PlatformDef(24.0, 580.0, 1232.0, 140.0, "solid", (0.16, 0.22, 0.34, 1.0)),
            # Arena fighting ledges + upper flank perches
            PlatformDef(135.0, 445.0, 175.0, 24.0, "solid", (0.24, 0.36, 0.52, 1.0)),
            PlatformDef(490.0, 345.0, 230.0, 24.0, "solid", (0.24, 0.36, 0.52, 1.0)),
            PlatformDef(860.0, 445.0, 175.0, 24.0, "solid", (0.24, 0.36, 0.52, 1.0)),
            PlatformDef(60.0, 290.0, 115.0, 22.0, "solid", (0.28, 0.42, 0.60, 1.0)),
            PlatformDef(1085.0, 290.0, 115.0, 22.0, "solid", (0.28, 0.42, 0.60, 1.0)),
        ],
        spikes=[
            SpikeDef(350.0, 558.0, 150.0, 22.0, "up"),
            SpikeDef(740.0, 558.0, 150.0, 22.0, "up"),
        ],
    )

    return [lvl1, lvl2, lvl3, lvl4, lvl5, lvl6, lvl7, lvl8, lvl9, lvl10]


def build_impossible_overlays() -> dict[int, ImpossibleOverlay]:
    """Builds deterministic, 100%-beatable ragebait overlays for all 10 Impossible stages."""
    return {
        0: ImpossibleOverlay(
            phantom_spikes=[SpikeDef(1010.0, 444.0, 32.0, 22.0, "up")],
            shy_goal_target=(1090.0, 290.0, 42.0, 56.0),
            lying_hints=[(290.0, 520.0, "SAFE BRIDGE ->"), (1090.0, 380.0, "FREE WIN!")],
            trampoline_platform_indices=[7],  # Goal ledge bounces on 2nd step toward the shy portal!
        ),
        1: ImpossibleOverlay(
            phantom_spikes=[
                SpikeDef(480.0, 72.0, 56.0, 24.0, "down"),
                SpikeDef(735.0, 72.0, 50.0, 24.0, "down"),
            ],
            fake_checkpoint=(220.0, 534.0),
            lying_hints=[(740.0, 300.0, "HUG BLACK HOLE!")],
        ),
        2: ImpossibleOverlay(
            phantom_spikes=[SpikeDef(820.0, 548.0, 48.0, 22.0, "up")],
            shy_goal_target=(810.0, 415.0, 42.0, 56.0),
            lying_hints=[(900.0, 465.0, "REAL FLAG v")],
        ),
        3: ImpossibleOverlay(
            phantom_spikes=[SpikeDef(1080.0, 298.0, 42.0, 22.0, "up")],
            lying_hints=[(570.0, 385.0, "WARM REST SPOT")],
            rewind_speed_mult=1.22,
            extra_black_hole=BlackHoleDef(640.0, 240.0, 540_000.0, 22.0, active_after_x=320.0),
        ),
        4: ImpossibleOverlay(
            phantom_spikes=[SpikeDef(1060.0, 76.0, 52.0, 22.0, "down")],
            mirror_zone=(420.0, 0.0, 860.0, 720.0),
            lying_hints=[(470.0, 180.0, "LOOK LEFT OR RIGHT?")],
        ),
        5: ImpossibleOverlay(
            phantom_spikes=[SpikeDef(615.0, 498.0, 40.0, 22.0, "up")],
            fake_checkpoint=(605.0, 464.0),
            shy_goal_target=(1040.0, 270.0, 42.0, 56.0),
            corpse_vortex_pit=(815.0, 600.0),
            lying_hints=[(780.0, 540.0, "CORPSE BRIDGE HERE")],
        ),
        6: ImpossibleOverlay(
            phantom_spikes=[
                SpikeDef(305.0, 503.0, 38.0, 22.0, "up"),
                SpikeDef(1025.0, 398.0, 40.0, 22.0, "up"),
            ],
            mirror_zone=(550.0, 0.0, 730.0, 720.0),
            lying_hints=[(460.0, 420.0, "D IS LEFT. OR RIGHT?")],
        ),
        7: ImpossibleOverlay(
            phantom_spikes=[SpikeDef(535.0, 443.0, 38.0, 22.0, "up")],
            mirror_zone=(650.0, 0.0, 630.0, 720.0),
            lying_hints=[(570.0, 390.0, "IGNORE THE CRASH")],
        ),
        8: ImpossibleOverlay(
            phantom_spikes=[SpikeDef(1110.0, 176.0, 36.0, 24.0, "up")],
            shy_goal_target=(1060.0, 90.0, 42.0, 56.0),
            rewind_speed_mult=1.20,
            lying_hints=[(460.0, 210.0, "DOUBLE SINGULARITY")],
        ),
        9: ImpossibleOverlay(
            phantom_spikes=[SpikeDef(210.0, 558.0, 48.0, 22.0, "up")],
            fake_checkpoint=(190.0, 524.0),
            shy_goal_target=(910.0, 384.0, 44.0, 56.0),
            lying_hints=[(180.0, 460.0, "SAVE POINT!")],
        ),
    }
