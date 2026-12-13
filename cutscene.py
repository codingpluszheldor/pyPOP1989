#!/usr/bin/env python3
"""Prince of Persia (1989) -- prologue cutscene (scene 1), pygame.

Replays the first cutscene of the original game: the Vizier visits the Princess,
a sand clock appears and he leaves her to slump onto the bed.

This is a direct port of the reference implementation (PrinceJS):
  * ``scenes/CutScene.js``   -- the 100 ms tick loop and the scene program
  * ``actors/Actor.js``      -- the actor animation bytecode
  * ``schemas/objects/{Torch,Star,Clock}.js`` -- scene props
  * ``assets/cutscenes/scene1.json``           -- the program being played
  * ``assets/anims/{princess,vizier}.json``    -- actor animation data

Artwork is loaded from the native 320x200 atlases and upscaled x4 with a
nearest-neighbour integer scale (1280x800), which is lossless for pixel art.

Deviations from PrinceJS, on purpose (see AGENTS.md):
  * the EFFECT opcode is drawn as a full-screen black/white strobe; PrinceJS
    only recolours the camera background, which is hidden by the full-screen
    room image, so the effect would be invisible there;
  * the sand clock advances (``Clock.step`` is initialised); in PrinceJS it
    stays on the first frame because ``undefined++`` is NaN;
  * the broken sound key ``27-door-squeak`` is mapped to the real sprite
    ``27-princess-door-opening``.
"""
from __future__ import annotations

import json
import os
import random

import pygame

from graphics import (
    ANIM_DIR, AUDIO_DIR, BLACK, HEIGHT, SCALE, SCENE_DIR, WHITE, WIDTH, Atlas, convert_x,
)

TICK_MS = 100          # CutScene.js adds a 100 ms looping time event
FADE_MS = 2000         # camera fadeIn / fadeOut duration

# objects/CutScene.js constants
TORCH_POSITIONS = ((53, 81), (171, 81))
TORCH_FIRE_OFFSET = (40, 18)
STAR_POSITIONS = ((20, 97), (16, 104), (23, 110), (17, 116), (24, 120), (18, 128))
ROOM_BED_POS = (0, 142)
PILLAR_POSITIONS = ((59, 120), (240, 120))
CLOCK_SAND_OFFSET = (8, 16)

# Actor.js command opcodes
CMD_FRAME = 0x00
CMD_GOTO = 0xFF
CMD_ABOUTFACE = 0xFE
CMD_CHX = 0xFB
CMD_CHY = 0xFA
CMD_TAP = 0xF2

FIRE_FPS = 15
SAND_FPS = 15
STAR_STATES = 3

# Scene program opcodes
START, END, ACTION, ADD_ACTOR, REM_ACTOR = "START", "END", "ACTION", "ADD_ACTOR", "REM_ACTOR"
ADD_OBJECT, START_OBJECT, EFFECT, WAIT, MUSIC, SOUND = (
    "ADD_OBJECT", "START_OBJECT", "EFFECT", "WAIT", "MUSIC", "SOUND")

FLASH_FRAMES = 7       # CutScene.js flashes the background for 7 ticks

# The cutscene program references a sound key that upstream never shipped.
SOUND_ALIASES = {"27-door-squeak": "27-princess-door-opening"}


class Actor:
    """Actor.js: an animation bytecode interpreter driven one frame per tick."""

    def __init__(self, atlas: Atlas, anim: dict, char_x: int, char_y: int,
                 char_face: int, key: str) -> None:
        self.atlas = atlas
        self.key = key
        self.sequence = anim["sequence"]
        self.framedef = anim["framedef"]
        self.char_x = char_x
        self.char_y = char_y
        self.char_face = char_face
        self.scale_x = -char_face        # Actor.js keeps scaleX == -charFace
        self.frame = 0
        self.fdx = 0
        self.fdy = 0
        self.food = False
        self.action = "stand"
        self.pointer = 0
        self.visible = True

    def set_action(self, action: str) -> None:
        self.action = action
        self.pointer = 0

    def update(self) -> None:
        self._process_commands()

    def _process_commands(self) -> None:
        processing = True
        while processing:
            processing = self._execute(self.sequence[self.action][self.pointer])
            self.pointer += 1

    def _execute(self, data: dict) -> bool:
        cmd = data["cmd"]
        if cmd == CMD_FRAME:
            self.frame = data["p1"]
            self._update_frame_def()
            return False
        if cmd == CMD_GOTO:
            self.action = data["p1"]
            self.pointer = data["p2"] - 1
            return True
        if cmd == CMD_ABOUTFACE:
            self.char_face *= -1
            self.scale_x *= -1
            return True
        if cmd == CMD_CHX:
            self.char_x += data["p1"] * self.char_face
            return True
        if cmd == CMD_CHY:
            self.char_y += data["p1"]
            return True
        if cmd == CMD_TAP:
            return True
        return True                      # unknown opcode: harmless no-op

    def _update_frame_def(self) -> None:
        fd = self.framedef[self.frame]
        self.fdx = fd["fdx"]
        self.fdy = fd["fdy"]
        self.food = (int(fd["fcheck"], 16) & 0x80) == 0x80

    def position(self) -> tuple[int, int]:
        tempx = self.char_x + self.fdx * self.char_face
        if (self.food and self.char_face == -1) or (not self.food and self.char_face == 1):
            tempx += 0.5
        return convert_x(tempx), self.char_y + self.fdy

    def draw(self, dst: pygame.Surface) -> None:
        if not self.visible:
            return
        img = self.atlas.frame("%s-%d" % (self.key, self.frame))
        x, y = self.position()
        x *= SCALE
        y *= SCALE
        # Actor.js uses origin (0, 1); a negative scaleX mirrors about that edge.
        if self.scale_x < 0:
            dst.blit(pygame.transform.flip(img, True, False), img.get_rect(bottomright=(x, y)))
        else:
            dst.blit(img, img.get_rect(bottomleft=(x, y)))


class Torch:
    """objects/Torch.js -- only the fire is visible; its tile is forced to the
    fully transparent 'space' frame, so no palace atlas is required."""

    def __init__(self, general: Atlas, x: int, y: int) -> None:
        self.general = general
        self.x = x + TORCH_FIRE_OFFSET[0]
        self.y = y + TORCH_FIRE_OFFSET[1]
        self.offset = random.randrange(9)

    def draw(self, dst: pygame.Surface, elapsed_ms: float) -> None:
        frame = (self.offset + int(elapsed_ms / 1000 * FIRE_FPS)) % 9 + 1
        self.general.blit(dst, "fire_%d" % frame, (self.x, self.y))


class Star:
    """objects/Star.js -- twinkles between three 1x1 frames, centred on its cell."""

    def __init__(self, cutscene_atlas: Atlas, x: int, y: int) -> None:
        self.atlas = cutscene_atlas
        self.x = x
        self.y = y
        self.state = 0

    def update(self) -> None:
        step = random.randint(1, 30)
        if step == 1 and self.state > 0:
            self.state -= 1
        elif step == 2 and self.state < STAR_STATES - 1:
            self.state += 1

    def draw(self, dst: pygame.Surface) -> None:
        self.atlas.blit(dst, "star%d" % self.state, (self.x, self.y), center=True)


class Clock:
    """objects/Clock.js -- hourglass; drains one frame every 40 ticks."""

    def __init__(self, atlas: Atlas, x: int, y: int, state: int) -> None:
        self.atlas = atlas
        self.state = state + 1           # first frame is clock01
        self.x = x
        self.y = y
        self.step = 0
        self.active = False

    def update(self) -> None:
        if self.active:
            self.step += 1
            if self.step == 40:
                self.state = min(self.state + 1, 7)
                self.step = 0

    def draw(self, dst: pygame.Surface, elapsed_ms: float) -> None:
        self.atlas.blit(dst, "clock%02d" % self.state, (self.x, self.y))
        if self.active:
            sand = int(elapsed_ms / 1000 * SAND_FPS) % 3 + 1
            self.atlas.blit(dst, "clocksand%02d" % sand,
                            (self.x + CLOCK_SAND_OFFSET[0], self.y + CLOCK_SAND_OFFSET[1]))


class CutsceneAudio:
    """Plays audio sprites out of music.ogg / sounds.ogg.

    Music uses the streaming player (pygame can seek into an OGG); sound effects
    are sliced out of the decoded PCM as whole sprites. Any failure disables
    audio instead of breaking the animation.
    """

    def __init__(self) -> None:
        self.ok = False
        try:
            if pygame.mixer.get_init() is None:
                pygame.mixer.init(44100, -16, 2, 512)
            freq, size, channels = pygame.mixer.get_init()
            self.frame_bytes = abs(size) // 8 * channels
            self.freq = freq
            self.music = self._spritemap("music")
            self.sounds = self._spritemap("sounds")
            pygame.mixer.music.load(os.path.join(AUDIO_DIR, "music.ogg"))
            self.raw_sounds = pygame.mixer.Sound(os.path.join(AUDIO_DIR, "sounds.ogg")).get_raw()
            self.ok = True
        except (pygame.error, OSError, KeyError):
            self.ok = False

    @staticmethod
    def _spritemap(name: str) -> dict:
        with open(os.path.join(AUDIO_DIR, name + ".json"), encoding="utf-8") as fh:
            return json.load(fh)["spritemap"]

    def play_music(self, key: str) -> None:
        if not self.ok:
            return
        sprite = self.music.get(key)
        if sprite is None:
            return
        pygame.mixer.music.play(loops=0, start=sprite["start"])

    def play_sound(self, key: str) -> None:
        if not self.ok:
            return
        sprite = self.sounds.get(SOUND_ALIASES.get(key, key))
        if sprite is None:
            return
        start = int(sprite["start"] * self.freq) * self.frame_bytes
        end = int(sprite["end"] * self.freq) * self.frame_bytes
        channel = pygame.mixer.find_channel(True)
        if channel is not None:
            channel.play(pygame.mixer.Sound(buffer=self.raw_sounds[start:end]))

    def stop(self) -> None:
        if self.ok:
            pygame.mixer.music.stop()


class Cutscene:
    """The scene1 program interpreter (CutScene.js) at one tick == 100 ms."""

    def __init__(self, program: dict, speed: float = 1.0, audio: bool = True) -> None:
        self.cutscene = Atlas("cutscene")
        self.general = Atlas("general")
        self.actor_atlases = {"princess": Atlas("princess"), "vizier": Atlas("vizier")}
        self.anims = {name: self._load_anim(name) for name in self.actor_atlases}
        self.program = program["program"]

        self.audio = CutsceneAudio() if audio and speed == 1.0 else None

        self.actors: list[Actor | None] = []      # indexed by the program's p1
        self.objects: list[Clock] = []
        self.torches = [Torch(self.general, x, y) for x, y in TORCH_POSITIONS]
        self.stars = [Star(self.cutscene, x, y) for x, y in STAR_POSITIONS]

        self.pc = 0
        self.waiting = 0
        self.executing = True            # True == STATE_RUNNING, False == STATE_WAITING
        self.now_ms = 0.0
        self.next_tick_ms = float(TICK_MS)
        self.fade_out_start: float | None = None

        self.flash_active = False
        self.flash_index = 0
        self.flash_color: tuple[int, int, int] | None = None

    @staticmethod
    def _load_anim(name: str) -> dict:
        with open(os.path.join(ANIM_DIR, name + ".json"), encoding="utf-8") as fh:
            return json.load(fh)

    # ---- timing -----------------------------------------------------------
    def is_done(self, elapsed_ms: float) -> bool:
        return self.fade_out_start is not None and elapsed_ms >= self.fade_out_start + FADE_MS

    def update_to(self, elapsed_ms: float) -> None:
        while self.next_tick_ms <= elapsed_ms:
            self.now_ms = self.next_tick_ms
            self._tick()
            self.next_tick_ms += TICK_MS

    def _tick(self) -> None:
        self._execute_program()
        for star in self.stars:
            star.update()
        for obj in self.objects:
            obj.update()
        for actor in self.actors:
            if actor is not None:
                actor.update()
        if self.flash_active:
            self.flash_color = WHITE if self.flash_index % 2 else BLACK
            self.flash_index += 1
            if self.flash_index >= FLASH_FRAMES:
                self.flash_active = False
                self.flash_color = None       # the strobe is over, not a blackout

    def _execute_program(self) -> None:
        if not self.executing:
            self.waiting -= 1
            if self.waiting <= 0:
                self.executing = True
            return
        while self.executing and self.pc < len(self.program):
            self._execute(self.program[self.pc])
            self.pc += 1

    def _execute(self, op: dict) -> None:
        code = op["i"]
        if code == WAIT:
            self.executing = False
            self.waiting = op["p1"]
        elif code == END:
            self.executing = False
            self.waiting = 1000
            self.fade_out_start = self.now_ms
        elif code == ACTION:
            self.actors[op["p1"]].set_action(op["p2"])
        elif code == ADD_ACTOR:
            while len(self.actors) <= op["p1"]:
                self.actors.append(None)
            self.actors[op["p1"]] = Actor(
                self.actor_atlases[op["p2"]], self.anims[op["p2"]],
                op["p3"], op["p4"], op["p5"], op["p2"])
        elif code == REM_ACTOR:
            self.actors[op["p1"]].visible = False
        elif code == ADD_OBJECT:
            self.objects.append(Clock(self.cutscene, op["p3"], op["p4"], op["p2"]))
        elif code == START_OBJECT:
            self.objects[op["p1"]].active = True
        elif code == EFFECT:
            self.flash_active = True
            self.flash_index = 0
        elif code == MUSIC and self.audio:
            self.audio.play_music(op["p1"])
        elif code == SOUND and self.audio:
            self.audio.play_sound(op["p1"])
        # START and any unknown opcode fall through harmlessly

    # ---- rendering --------------------------------------------------------
    def draw(self, dst: pygame.Surface, elapsed_ms: float) -> None:
        dst.fill(BLACK)
        self.cutscene.blit(dst, "room", (0, 0))
        self.cutscene.blit(dst, "room_bed", ROOM_BED_POS)
        for torch in self.torches:
            torch.draw(dst, elapsed_ms)
        for star in self.stars:
            star.draw(dst)
        for obj in self.objects:
            obj.draw(dst, elapsed_ms)
        for actor in self.actors:
            if actor is not None:
                actor.draw(dst)
        for pillar in PILLAR_POSITIONS:               # front layer, depth 30
            self.cutscene.blit(dst, "room_pillar", pillar)

        if self.flash_color is not None:
            veil = pygame.Surface((WIDTH, HEIGHT))
            veil.fill(self.flash_color)
            dst.blit(veil, (0, 0))
        self._draw_fade(dst, elapsed_ms)

    def _draw_fade(self, dst: pygame.Surface, elapsed_ms: float) -> None:
        if elapsed_ms < FADE_MS:
            alpha = 255 * (1 - elapsed_ms / FADE_MS)
        elif self.fade_out_start is not None:
            alpha = 255 * min((elapsed_ms - self.fade_out_start) / FADE_MS, 1.0)
        else:
            return
        veil = pygame.Surface((WIDTH, HEIGHT))
        veil.fill(BLACK)
        veil.set_alpha(int(max(0, min(alpha, 255))))
        dst.blit(veil, (0, 0))


def play(screen: pygame.Surface, canvas: pygame.Surface, speed: float = 1.0,
         audio: bool = True, number: int = 1) -> bool:
    """Play cutscene ``number``. Returns False if the user asked to quit.

    The program is ``assets/cutscenes/scene<N>.json``: scene1 is the prologue,
    and the reference plays scene2/4/6/8/9/12/15 on entering those levels.
    """
    with open(os.path.join(SCENE_DIR, f"scene{number}.json"), encoding="utf-8") as fh:
        program = json.load(fh)

    scene = Cutscene(program, speed=speed, audio=audio)
    clock = pygame.time.Clock()
    elapsed = 0.0

    while not scene.is_done(elapsed):
        elapsed += clock.tick(60) * speed
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                return False
            if event.type == pygame.KEYDOWN:
                if scene.audio:
                    scene.audio.stop()
                return event.key not in (pygame.K_ESCAPE, pygame.K_q)
        scene.update_to(elapsed)
        scene.draw(canvas, elapsed)
        screen.blit(canvas, (0, 0))
        pygame.display.flip()

    if scene.audio:
        scene.audio.stop()
    return True
