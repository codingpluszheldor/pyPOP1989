# Prince of Persia (1989) — a Python + pygame reimplementation

_Русская версия: [README.md](README.md)_

An educational reimplementation of the original **Prince of Persia (1989)**: the game opening and the
first two levels, "Cell" and "Guards", with the prince under player control, guards and sword fighting.

The logic and timings are ported 1:1 from two reference ports:
[PrinceJS](https://github.com/ultrabolido/PrinceJS) (JS/Phaser — the main source of assets and logic)
and [SDLPoP](https://github.com/NagyD/SDLPoP) (C/SDL — the original MS-DOS assets and behaviour). All
artwork comes from the MS-DOS version of the game and is only ever scaled by an integer factor
(nearest-neighbour), 320×200 → 1280×800.

## What works today

- **The opening**: title screen (with music `01-prologue-a` / `02-prologue-b`) → prologue cutscene
  `scene1` → credits; music and sound effects included.
- **Levels "Cell" (1) and "Guards" (2)**: tilemap, per-room camera, HUD, level mechanisms (gates,
  buttons, loose boards, potions, the sword, the exit door) — each **can be completed**. The sword, the
  health and the extra lives carry over to the next level, and cutscene `scene2` plays before the second.
- **The prince**: running and turning, jumps, crouching and crawling, stepping up ledges, grabbing a
  ledge and climbing up/down, picking up the sword and potions, moving between floors, death by falling
  and by spikes.
- **Guards and combat**: guards patrol their own rooms (two in "Cell", five in "Guards"); stance,
  advance, retreat, strike, block, health for both sides on the HUD, a blood splash, death and
  sheathing the sword.
- **Lethal spikes**: they pop up when stepped on and kill — by phase and by frame, exactly as in the
  original MS-DOS game.
- **Level sound**: footsteps, landings, bumping into a wall, grabbing a ledge, gates, buttons, loose
  boards, spikes, the sword and potions, combat, the exit door.

Not implemented: potion types 3 (`slow fall`) and 4 (`flip`), levels 3–14, the demo level 0 and
levels 15/16.

## Requirements

- Python 3.10
- pygame 2.6.1

```
pip install -r requirements.txt
```

## Running

```
python main.py                        # everything: title → cutscene → credits → levels 1 and 2
python main.py --speed 4              # sped up (handy while debugging)
python main.py --phase level2         # straight to a level (level0…level2)
python main.py --phase levels         # skip the opening, play the levels only
python main.py --no-audio             # no music and no sound effects
python main.py --loop                 # repeat
python main.py --fullscreen           # fullscreen, aspect ratio preserved
```

In PyCharm there is a ready-made run configuration, **`main`** (project SDK is `.venv`,
`Python 3.10 (myPop)`) — just press the green ▶. Extra arguments go in
*Run/Debug Configurations → Parameters*.

Headless (CI/scripts):

```
SDL_VIDEODRIVER=dummy python main.py --speed 60      # PowerShell: $env:SDL_VIDEODRIVER="dummy"
```

## Controls

**In the level:** cursor keys move, **SHIFT** acts (pick up the sword / drink a potion / hold a ledge;
in combat — strike with the sword), **UP** jumps (while hanging — climb onto the ledge; in combat —
block), **LEFT/RIGHT + UP** jumps that way, **DOWN** in combat — sheathe the sword and run away,
**ENTER** restarts after death and, on "LEVEL COMPLETE", advances to the next level, **ESC/Q** quits.

Until the prince has picked up the sword the guards will not start a fight, so the way to the sword is
safe. The sword lies in room 15 of level 1, block (2,2), and carries over to the following levels.
Spikes are lethal: step on raised ones and you die.

**In the opening:** any key skips the current screen, **ESC/Q** quits.

## Sound

Audio only plays at `--speed 1.0` (at other speeds picture and sound drift apart) and silently
disables itself if the mixer is unavailable. Level sound follows the reference: actors and tiles
*request* a cue, and once per tick (15 Hz) exactly one cue plays — the one with the lowest index in
the `SNDCFG` priority table.

## Layout

| File | Purpose |
|---|---|
| `main.py` | entry point (thin launcher) |
| `intro.py` | phase orchestration, title screen and credits, title music |
| `cutscene.py` | prologue cutscene `scene1` (port of `CutScene.js` + `Actor.js`) |
| `game.py` | the level scene: camera, HUD, the 15 Hz loop, input |
| `level.py` | the tilemap and the level objects |
| `kid.py` | the prince: physics, animations, controls, combat |
| `guard.py` | the guard: patrol and combat |
| `sound.py` | level sound: the cue queue and the `SNDCFG` table |
| `bmfont.py` | bitmap font rendering for the HUD |
| `graphics.py` | shared paths, the 320×200 → 1280×800 geometry, the atlas loader |
| `assets/` | resources copied from PrinceJS |

**The authoritative document about the current state of the project is [`AGENTS.md`](AGENTS.md)**:
how the modules work, the data formats, the deliberate deviations from the reference, and the roadmap.
It is written in Russian.

## Assets and rights

All artwork, sound, music and level maps come from the original game **Prince of Persia (1989)** and
were taken from the assets of the PrinceJS port. The rights to them belong to their authors (Jordan
Mechner, Brøderbund and others); this repository uses them for educational, non-commercial purposes
only.

The project's source code is released under the **MIT** license (see [`LICENSE`](LICENSE)). That
license does **not** cover the assets under `assets/` — those remain the property of their respective
authors, and only educational, non-commercial use is intended.
