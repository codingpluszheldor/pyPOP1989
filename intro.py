#!/usr/bin/env python3
"""Prince of Persia (1989) -- opening animation, pygame.

Plays the opening screens from the x4 upscaled title artwork in
``assets/title_1280x800/`` (window size is the upscaled game resolution,
320x200 * 4 = 1280x800) and the prologue cutscene in between.

Phases (this is the order used by ``--phase all``)
--------------------------------------------------
title     TitleScene:    background -> PRESENTS -> author -> prince -> story text
                         (music: 01-prologue-a at 800 ms, 02-prologue-b at 26 s)
cutscene  CutScene:      the prologue -- the Vizier visits the Princess (scene1)
credits   CreditsScene:  "must marry Jaffar" card -> prince -> credits card
levels    GameScene:     the levels in order (1 "Cell", 2 "Guards"), with the
                         reference's inter-level cutscenes; ESC/Q quits

Usage
-----
    python main.py                   play the whole opening, then the levels
    python main.py --speed 4         four times faster (handy while testing)
    python main.py --phase level2    jump straight into a level (level1, level2)
    python main.py --phase levels    skip the opening, play the levels only
    python main.py --no-audio        mute music and sound effects
    python main.py --loop            repeat forever
    python main.py --fullscreen      fullscreen, aspect preserved

Keys: any key skips to the end of the current screen, ESC/Q quits.
In the level: cursor keys move the prince, SHIFT acts (pick up / drink / hold a ledge),
UP jumps -- or climbs up while hanging, LEFT/RIGHT + UP jumps that way,
ENTER restarts after death.
"""
from __future__ import annotations

import argparse
import json
import os
import sys

import pygame

import cutscene
import game
from graphics import AUDIO_DIR, MAPS_DIR

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
FRAMES_DIR = os.path.join(BASE_DIR, "assets", "title_1280x800", "frames")

# 320x200 original, upscaled x4 -- exact integer scale, pixel art preserved.
SCALE = 4
WIDTH, HEIGHT = 320 * SCALE, 200 * SCALE

# ---- title screen timeline (ms, taken from the original TitleScene) ----
T_FADE_IN = 2000
T_PRESENTS_SHOW, T_PRESENTS_HIDE = 4000, 8000
T_AUTHOR_SHOW, T_AUTHOR_HIDE = 9500, 13000
T_PRINCE_SHOW = 17000
T_TEXT_START = 26500
REVEAL_MS = 200
T_TEXT_HOLD = 12500
T_FADE_OUT_START = T_TEXT_START + REVEAL_MS + T_TEXT_HOLD          # 39200
T_FADE_OUT = 2500
TITLE_DURATION = T_FADE_OUT_START + T_FADE_OUT                     # 41700

# Overlay origins are authored on the 320x200 grid and scaled up with it.
PRESENTS_CENTER = (round(160 * SCALE), round(129.5 * SCALE))
AUTHOR_CENTER = (round(157 * SCALE), round(137 * SCALE))

# ---- title screen music: (ms, music sprite key), from TitleScene.js ----
# Two delayedCalls in the original. Track A runs 0.8 s -> 26.0 s, track B picks
# up from 27 s into music.ogg at t = 26.0 s, so the pair is effectively gapless.
MUSIC_TRACKS = ((800, "01-prologue-a"), (26000, "02-prologue-b"))

# ---- credits screen timeline (ms, taken from the original CreditsScene) ----
C_MARRY_FADE_IN = 2500
C_PRINCE_REVEAL_START = C_MARRY_FADE_IN + 17000                    # 19500
C_CREDITS_REVEAL_START = C_PRINCE_REVEAL_START + REVEAL_MS + 3000  # 22700
C_PRINCE_GONE = C_CREDITS_REVEAL_START + REVEAL_MS + 7000          # 29900
C_CREDITS_FADE_OUT = 2000
CREDITS_DURATION = C_PRINCE_GONE + C_CREDITS_FADE_OUT              # 31900

# ---- the level chain (GameScene.nextLevel) ----
# Entering one of these levels plays a cutscene first (GameScene.reset());
# `LAST_LEVEL` is the last level whose map and assets are in this repo. Raising
# it (and copying `maps/level<N>.json`) is all a new level needs.
CUTSCENE_LEVELS = (2, 4, 6, 8, 9, 12, 15)
LAST_LEVEL = 2

PHASES = ("title", "cutscene", "credits", "levels")
FRAME_NAMES = (
    "main_background", "prince", "in_the_absence", "marry_jaffar", "credits",
    "the_tyrant", "game_name", "presents", "author", "copyright",
)

BLACK = (0, 0, 0)


def load_frames() -> dict[str, pygame.Surface]:
    """Load every upscaled title frame as an RGBA surface."""
    frames: dict[str, pygame.Surface] = {}
    for name in FRAME_NAMES:
        path = os.path.join(FRAMES_DIR, name + ".png")
        if not os.path.exists(path):
            raise SystemExit(f"missing frame: {path}")
        frames[name] = pygame.image.load(path).convert_alpha()
    return frames


def _blit_center(dst: pygame.Surface, img: pygame.Surface, center: tuple[int, int]) -> None:
    dst.blit(img, img.get_rect(center=center))


def _blit_reveal(dst: pygame.Surface, img: pygame.Surface, width: int, alpha: int = 255) -> None:
    """Blit the left ``width`` pixels of ``img`` at the top-left corner."""
    w = min(max(width, 0), img.get_width())
    if w <= 0 or alpha <= 0:
        return
    img.set_alpha(alpha)                      # per-surface alpha for this blit
    dst.blit(img, (0, 0), pygame.Rect(0, 0, w, img.get_height()))
    img.set_alpha(255)                        # leave the frame clean for reuse


def _fade_veil(dst: pygame.Surface, alpha: int) -> None:
    if alpha <= 0:
        return
    veil = pygame.Surface((WIDTH, HEIGHT))
    veil.fill(BLACK)
    veil.set_alpha(min(alpha, 255))
    dst.blit(veil, (0, 0))


def render_title(dst: pygame.Surface, frames: dict[str, pygame.Surface], t: float) -> None:
    dst.fill(BLACK)
    dst.blit(frames["main_background"], (0, 0))

    if T_PRESENTS_SHOW <= t < T_PRESENTS_HIDE:
        _blit_center(dst, frames["presents"], PRESENTS_CENTER)
    if T_AUTHOR_SHOW <= t < T_AUTHOR_HIDE:
        _blit_center(dst, frames["author"], AUTHOR_CENTER)
    if t >= T_PRINCE_SHOW:
        dst.blit(frames["prince"], (0, 0))
    if t >= T_TEXT_START:
        progress = min((t - T_TEXT_START) / REVEAL_MS, 1.0)
        _blit_reveal(dst, frames["in_the_absence"], round(WIDTH * progress))

    # fade in at the start, fade out before the credits screen
    if t < T_FADE_IN:
        _fade_veil(dst, round(255 * (1 - t / T_FADE_IN)))
    elif t >= T_FADE_OUT_START:
        _fade_veil(dst, round(255 * min((t - T_FADE_OUT_START) / T_FADE_OUT, 1.0)))


def render_credits(dst: pygame.Surface, frames: dict[str, pygame.Surface], t: float) -> None:
    dst.fill(BLACK)

    if t < C_CREDITS_REVEAL_START:                       # "must marry Jaffar" card
        alpha = round(255 * min(t / C_MARRY_FADE_IN, 1.0))
        _blit_reveal(dst, frames["marry_jaffar"], WIDTH, alpha)

    if C_PRINCE_REVEAL_START <= t < C_PRINCE_GONE:
        progress = min((t - C_PRINCE_REVEAL_START) / REVEAL_MS, 1.0)
        _blit_reveal(dst, frames["prince"], round(WIDTH * progress))

    if t >= C_CREDITS_REVEAL_START:
        progress = min((t - C_CREDITS_REVEAL_START) / REVEAL_MS, 1.0)
        if t >= C_PRINCE_GONE:
            alpha = round(255 * (1 - min((t - C_PRINCE_GONE) / C_CREDITS_FADE_OUT, 1.0)))
        else:
            alpha = 255
        _blit_reveal(dst, frames["credits"], round(WIDTH * progress), alpha)


RENDERERS = {"title": render_title, "credits": render_credits}
DURATIONS = {"title": TITLE_DURATION, "credits": CREDITS_DURATION}


class TitleAudio:
    """The title screen's music, streamed out of music.ogg.

    TitleScene.js only starts two tracks and plays no sound effects, so this
    wraps the streaming player and nothing else. A missing or broken mixer
    degrades to silence instead of breaking the screen.
    """

    def __init__(self) -> None:
        self.ok = False
        try:
            if pygame.mixer.get_init() is None:
                pygame.mixer.init(44100, -16, 2, 512)
            with open(os.path.join(AUDIO_DIR, "music.json"), encoding="utf-8") as fh:
                self.spritemap = json.load(fh)["spritemap"]
            pygame.mixer.music.load(os.path.join(AUDIO_DIR, "music.ogg"))
            self.ok = True
        except (pygame.error, OSError, KeyError):
            self.ok = False

    def play(self, key: str) -> None:
        if not self.ok:
            return
        sprite = self.spritemap.get(key)
        if sprite is None:
            return
        pygame.mixer.music.play(loops=0, start=sprite["start"])

    def stop(self) -> None:
        if self.ok:
            pygame.mixer.music.stop()


def play_levels(screen: pygame.Surface, canvas: pygame.Surface, args: argparse.Namespace,
                audio: bool,
                state: game.GameState | None = None) -> tuple[bool, game.GameState | None]:
    """Play levels 1..LAST_LEVEL in order, with the reference's cutscenes.

    Port of ``GameScene.nextLevel()``: finishing a level raises its number, and
    entering a level listed in CUTSCENE_LEVELS plays that level's cutscene first.
    Returns ``(keep playing, the state)``.
    """
    if state is None:
        state = game.GameState()
    while state.number <= LAST_LEVEL:
        if state.number in CUTSCENE_LEVELS:
            if not cutscene.play(screen, canvas, speed=args.speed, audio=audio,
                                 number=state.number):
                return False, state
        running, state = game.play(screen, canvas, speed=args.speed, audio=audio,
                                   state=state)
        if not running:
            return False, state
    return True, state


def play(args: argparse.Namespace) -> None:
    pygame.init()
    pygame.display.set_caption("Prince of Persia (1989) - opening")
    flags = pygame.FULLSCREEN | pygame.SCALED if args.fullscreen else 0
    screen = pygame.display.set_mode((WIDTH, HEIGHT), flags)
    clock = pygame.time.Clock()

    frames = load_frames()
    canvas = pygame.Surface((WIDTH, HEIGHT)).convert()

    phases = PHASES if args.phase == "all" else (args.phase,)
    audio = not args.no_audio and args.speed == 1.0

    running = True
    state: game.GameState | None = None
    while running:
        for phase in phases:
            if phase == "cutscene":
                running = cutscene.play(screen, canvas, speed=args.speed, audio=audio)
                continue

            if phase == "levels":
                running, state = play_levels(screen, canvas, args, audio, state)
                continue

            if phase.startswith("level"):
                state = game.GameState(int(phase[len("level"):]))
                running, state = game.play(screen, canvas, speed=args.speed,
                                           audio=audio, state=state)
                continue

            duration = DURATIONS[phase]
            render = RENDERERS[phase]
            t = 0.0
            music = TitleAudio() if phase == "title" and audio else None
            track = 0

            while running and t < duration:
                t += clock.tick(60) * args.speed
                while (music is not None and track < len(MUSIC_TRACKS)
                       and t >= MUSIC_TRACKS[track][0]):
                    music.play(MUSIC_TRACKS[track][1])
                    track += 1
                for event in pygame.event.get():
                    if event.type == pygame.QUIT:
                        running = False
                    elif event.type == pygame.KEYDOWN:
                        if event.key in (pygame.K_ESCAPE, pygame.K_q):
                            running = False
                        else:
                            t = duration               # skip to the end
                if not running:
                    break
                render(canvas, frames, t)
                screen.blit(canvas, (0, 0))
                pygame.display.flip()

            if music is not None:
                music.stop()
        if not args.loop:
            break

    pygame.quit()


def phase_choices() -> tuple[str, ...]:
    """The screens, plus ``levelN`` for every map this repo ships."""
    numbers = sorted(int(name[5:-5]) for name in os.listdir(MAPS_DIR)
                     if name.startswith("level") and name.endswith(".json"))
    return ("title", "cutscene", "credits", "levels", "all") + tuple(
        f"level{n}" for n in numbers)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Prince of Persia (1989) opening animation.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--phase", choices=phase_choices(), default="all",
                        help="which screen to play (default: all)")
    parser.add_argument("--speed", type=float, default=1.0,
                        help="playback speed multiplier (default: 1.0)")
    parser.add_argument("--no-audio", action="store_true",
                        help="mute music and sound effects")
    parser.add_argument("--loop", action="store_true", help="repeat forever")
    parser.add_argument("--fullscreen", action="store_true",
                        help="fullscreen with preserved aspect ratio")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> None:
    if sys.version_info < (3, 9):
        raise SystemExit("Python 3.9+ required")
    play(parse_args(argv))


if __name__ == "__main__":
    main()
