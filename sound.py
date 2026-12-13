"""Level audio: the game's sound cues, played out of ``sounds.ogg``.

A port of two things from the reference (PrinceJS):

  * ``scenes/GameScene.js``   -- ``requestSoundPlay()`` / ``playSound()``: actors
    and tiles queue a cue while they update, and once per tick exactly one cue is
    played, so a busy tick still makes a single sound;
  * ``levels/SoundConfig.js`` -- the SNDCFG table. Its ORDER is the priority (a
    lower index wins) and its ``int`` flag marks a cue a later one may cut short.

pygame has no start-offset API for a ``Sound``, so a cue is sliced out of the
decoded PCM of the whole ``sounds.ogg`` -- the same recipe ``cutscene.py`` uses.
The three music stingers (the potion, the sword and the danger cue) go through
the streaming player, which can seek into the OGG.

A cue site calls the module-level ``request()`` / ``play_music()``; the scene
attaches its own ``LevelAudio`` with ``attach()``. Nothing here ever raises: if
the mixer is unavailable every call degrades to silence.
"""
from __future__ import annotations

import json
import os

import pygame

from graphics import AUDIO_DIR

# Constants.js SOUND: the value IS the SNDCFG index.
PRINCESS_DOOR_OPENING = 0
BLINK = 1
SWORD_VS_SWORD = 2
KID_HURT = 3
GUARD_HURT = 4
CHOPPED = 5
CHOPPER = 6
SWORD_MOVING = 7
FELL_TO_DEATH = 8
SPIKED = 9
SPIKES = 10
FALLING = 11
TILE_CRASHING = 12
GATE_CLOSING_FAST = 13
GATE_STOP = 14
GATE_CLOSING = 15
GATE_OPENING = 16
BUMPED = 17
GRAB = 18
BUTTON_PRESSED = 19
LEVELDOOR_CLOSING = 20
LEVELDOOR_SLIDING = 21
MEDIUM_LAND = 22
SOFT_LAND = 23
HARD_LAND = 24
DRINK = 25
DRAW_SWORD = 26
SKEL_ALIVE = 27
JUMP_THROUGH_MIRROR = 28
LOOSE_SHAKE_1 = 29
LOOSE_SHAKE_2 = 30
LOOSE_SHAKE_3 = 31
FOOTSTEP = 32
SILENCE = -1

# SoundConfig.js SNDCFG, in order: (audio sprite key, may a later cue cut in).
SFX = (
    ("27-princess-door-opening", False),
    ("32-blink", False),
    ("10-sword-vs-sword", True),
    ("13-kid-hurt", True),
    ("12-guard-hurt", True),
    ("23-chomped", False),
    ("24-chomper", True),
    ("11-sword-moving", True),
    ("01-fell-to-death", False),
    ("33-spiked", False),
    ("26-spikes", False),
    ("28-falling", True),
    ("02-tile-crashing", True),
    ("06-gate-closing-fast", False),
    ("07-gate-stop", True),
    ("04-gate-closing", True),
    ("05-gate-opening", True),
    ("08-bumped", True),
    ("09-grab", True),
    ("19-button-pressed", True),
    ("29-leveldoor-closing", False),
    ("30-leveldoor-sliding", False),
    ("14-medium-land", True),
    ("15-soft-land", True),
    ("25-hard-land", True),
    ("31-drink", False),
    ("16-draw-sword", True),
    ("21-skel-alive", False),
    ("22-jump-through-mirror", False),
    ("03-loose-shake-1", True),
    ("18-loose-shake-2", True),
    ("17-loose-shake-3", True),
    ("20-footstep", True),
)


class LevelAudio:
    """The scene's one sound-sprite player (``GameScene.sfx``)."""

    def __init__(self) -> None:
        self.ok = False
        self.playing = SILENCE           # GameScene.soundPlaying
        self.channel: pygame.mixer.Channel | None = None
        self.requested = [False] * len(SFX)
        try:
            if pygame.mixer.get_init() is None:
                pygame.mixer.init(44100, -16, 2, 512)
            freq, size, channels = pygame.mixer.get_init()
            self.freq = freq
            self.frame_bytes = abs(size) // 8 * channels
            self.music = self._spritemap("music")
            self.sounds = self._spritemap("sounds")
            pygame.mixer.music.load(os.path.join(AUDIO_DIR, "music.ogg"))
            self.raw = pygame.mixer.Sound(os.path.join(AUDIO_DIR, "sounds.ogg")).get_raw()
            self.ok = True
        except (pygame.error, OSError, KeyError, ValueError):
            self.ok = False

    @staticmethod
    def _spritemap(name: str) -> dict:
        with open(os.path.join(AUDIO_DIR, name + ".json"), encoding="utf-8") as fh:
            return json.load(fh)["spritemap"]

    # ---- the cue queue ---------------------------------------------------
    def request(self, index: int) -> None:
        """GameScene.requestSoundPlay(): queue a cue for the tick in progress."""
        if index != SILENCE:
            self.requested[index] = True

    def flush(self) -> None:
        """GameScene.playSound(): at most one cue per tick, the lowest index wins."""
        if self.ok:
            self._forget_finished()
            if self.playing == SILENCE or SFX[self.playing][1]:
                last = len(SFX) if self.playing == SILENCE else self.playing + 1
                for index in range(last):
                    if self.requested[index]:
                        self.playing = index
                        self._play(SFX[index][0])
                        break
        for index in range(len(SFX)):    # resetSoundRequest()
            self.requested[index] = False

    def _forget_finished(self) -> None:
        """sfx.on('complete'): a cue that has ended no longer holds the player."""
        if self.channel is None or not self.channel.get_busy():
            self.playing = SILENCE

    def _play(self, key: str) -> None:
        sprite = self.sounds.get(key)
        if sprite is None:
            return
        start = int(sprite["start"] * self.freq) * self.frame_bytes
        end = int(sprite["end"] * self.freq) * self.frame_bytes
        channel = pygame.mixer.find_channel(True)
        if channel is None:
            return
        channel.play(pygame.mixer.Sound(buffer=self.raw[start:end]))
        self.channel = channel

    # ---- music sprites ---------------------------------------------------
    def play_music(self, key: str) -> None:
        if not self.ok:
            return
        sprite = self.music.get(key)
        if sprite is not None:
            pygame.mixer.music.play(loops=0, start=sprite["start"])

    def stop(self) -> None:
        if self.ok:
            pygame.mixer.music.stop()


_audio: LevelAudio | None = None


def attach(audio: LevelAudio | None) -> None:
    """Route the cue sites at ``audio``; ``None`` mutes them."""
    global _audio
    _audio = audio


def request(index: int) -> None:
    if _audio is not None:
        _audio.request(index)


def play_music(key: str) -> None:
    if _audio is not None:
        _audio.play_music(key)


def flush() -> None:
    if _audio is not None:
        _audio.flush()
