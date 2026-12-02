<p align="center">
  <img src="assets/banner.jpg" alt="LAWBREAKER // 404 Banner" width="100%" />
</p>

<h1 align="center">LAWBREAKER // 404</h1>

<p align="center">
  <strong>An "unfair" physics-breaking rage platformer powered by a 60,000-particle OpenGL 4.3 GPU compute engine.</strong>
</p>

<p align="center">
  <a href="https://github.com/i-aadi-7/lawbreaker-404/releases/latest">
    <img src="https://img.shields.io/badge/Download-Windows%20Latest-00d4ff?style=for-the-badge&logo=windows&logoColor=white" alt="Download Windows Latest" />
  </a>
  <a href="LICENSE">
    <img src="https://img.shields.io/badge/License-MIT-ff2a6d?style=for-the-badge" alt="MIT License" />
  </a>
  <img src="https://img.shields.io/badge/Python-3.12%2B-3776AB?style=for-the-badge&logo=python&logoColor=white" alt="Python 3.12+" />
  <img src="https://img.shields.io/badge/OpenGL-4.3%2B-5586A4?style=for-the-badge&logo=opengl&logoColor=white" alt="OpenGL 4.3+" />
</p>

---

## Download & Play (Windows)

1. **Download** `LAWBREAKER_404_Windows.zip` from the [Latest Releases](https://github.com/i-aadi-7/lawbreaker-404/releases/latest) page.
2. **Extract** the archive to a folder on your PC (for example, `Games\LAWBREAKER_404`).
3. **Launch** `LAWBREAKER_404.exe` inside the extracted folder.

> **Built-In Auto-Updates:** LAWBREAKER // 404 checks for new GitHub Releases on startup and lets you update directly from inside the game while preserving your save data and settings in `%LOCALAPPDATA%\Lawbreaker404`.
>
> **Code Signing:** Free code signing provided by [SignPath.io](https://signpath.io/), certificate by [SignPath Foundation](https://signpath.org/) *(pending SignPath Foundation approval; `v1.0.0` binaries are currently unsigned)*. See the [Code Signing Policy](#code-signing-policy) below.

---

## About the Game

Every obstacle in **LAWBREAKER // 404** bends the rules of the engine around you. Beneath the sharp 2D precision platforming sits a real-time GPU simulation where your deaths leave permanent physical debris, melted platforms turn into molten lava, and the UI itself can break off and fall into the level.

### Key Features

- **240Hz Precision Platforming:** *Celeste*-inspired movement featuring coyote time, jump buffering, variable jump height, corner nudging, wall-slides and wall-coyote jumps, wavedash momentum, seesaw slope physics, and an 8-directional air dash (with focus-scoped Windows Sticky Keys suppression).
- **10 Handcrafted Levels + 3-Phase Boss Fight:** Survive control-scramble glitch zones, window-shaking anomalies, fake freeze traps, and dual orbiting black holes before confronting **THE COMPILER** in a 3-phase boss battle with sweeping `WARNING!` hazards and telegraphed laser beams.
- **60,000-Particle GPU Compute Engine:** OpenGL 4.3 VRAM particle simulation coupled to a two-way `160×90` spatial density and lava grid:
  - **Corpse-Bridging:** Dense piles of persistent death shards solidify into walkable crystalline terrain.
  - **Active Molten Lava:** Melted surfaces pool into lethal GPU-simulated lava.
  - **Physical Weight & Fracture:** GPU particles exert real torque on physics seesaws alongside 2D SAT rigid-body fracture shards, articulated 4-piece ragdolls, falling fourth-wall HUD blocks, 2D raymarched SDF soft shadows, Kawase bloom, and multi-black-hole gravitational lensing.
- **IMPOSSIBLE MODE:** A separate campaign progression built to bait veterans—featuring Shy Exit Portals, Trampoline Bait floors, horizontal screen flips, light-only Phantom Spikes, Fake Checkpoints, Lying Hints, a Rage Meter, persistent Cracked Screen shaders, and a toggleable **Death Heatmap (`H`)**.
- **Particle Sandbox:** A freeform mode to test movement tech, trigger particle bursts, and watch the GPU physics engine run unleashed.

---

## Controls

| Action | Keyboard / Mouse | Gamepad |
| :--- | :--- | :--- |
| **Move** | `A` / `D` or `←` / `→` | Left Stick / D-Pad |
| **Aim 8-Way Dash** *(optional Jump toggle in Settings)* | `W` / `S` / `↑` / `↓` | Left Stick / D-Pad |
| **Jump / Wall Jump / Wavedash** | `Space` / `Z` | `A` |
| **8-Way Air Dash** | `Shift` / `E` / `J` / `X` / `K` / `Right-Click` | `B` / `X` / `LB` / `RB` |
| **Instant Retry** | `R` | — |
| **Toggle Previous-Run Ghost** | `G` | — |
| **Toggle Death Heatmap** *(Impossible Mode)* | `H` | — |
| **Mute / Unmute Music & SFX** | `M` | — |
| **Toggle Fullscreen** | `F11` | — |
| **Toggle Telemetry Overlay** | `F3` | — |
| **Skip Stage / +15k Particle Burst** *(Particle Sandbox only)* | `F2` / `F5` | — |
| **Pause Menu / Back** | `Esc` | — |

---

## System Requirements

- **OS:** Windows 10 or Windows 11 (64-bit)
- **GPU:** OpenGL **4.3+** capable graphics card with up-to-date drivers (required for GPU compute shaders)
- **Input:** Keyboard & Mouse, or a standard XInput / SDL-compatible Gamepad

---

## Building & Running From Source

Requires **Python 3.12+** and an OpenGL **4.3+** compatible GPU driver.

```powershell
git clone https://github.com/i-aadi-7/lawbreaker-404.git
cd lawbreaker-404
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e .
python -m break_physics.main
```

### Running Tests

```powershell
.\.venv\Scripts\python.exe -u tests\test_updater.py
.\.venv\Scripts\python.exe -u tests\test_engine.py
```

---

## Code Signing Policy

> **Status:** Pending SignPath Foundation approval (`v1.0.0` Windows binaries are currently unsigned).  
> Free code signing provided by [SignPath.io](https://signpath.io/), certificate by [SignPath Foundation](https://signpath.org/).

- **Scope:** Official versioned Windows releases (`LAWBREAKER_404_Windows.zip`, including `LAWBREAKER_404.exe` and its bundled native runtime binaries) built automatically from tagged commits on GitHub Actions. Development snapshots and untagged builds are not signed.
- **Security & Provenance:** Release builds run on GitHub-hosted Windows runners, and signing keys remain isolated inside SignPath's Hardware Security Module (HSM).
- **Team Roles:**
  - **Maintainer / Reviewer / Approver:** `i-aadi-7`
- **Privacy:** LAWBREAKER // 404 runs locally on your PC and does not collect or transmit personal data. The only network request is a read-only check against GitHub's public Releases API for in-game auto-updates.

---

## License

Licensed under the [MIT License](LICENSE).
