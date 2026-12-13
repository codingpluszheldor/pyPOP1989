"""Prince of Persia (1989) -- the level gameplay scene.

Renders a level from ``assets/maps/levelN.json`` with the atlas its ``type``
selects, runs the prince (``kid.py``) and the level mechanics (``level.py``),
follows him with a per-room camera and draws the HUD and plays the level's
sound cues (``sound.py``).

One level per ``GameScene``: the state that outlives a level lives in
``GameState``, and ``nextLevel()`` advances its number so the caller can chain
level after level.

The simulation steps at the original 15 Hz; rendering is decoupled so the
window stays smooth.
"""
from __future__ import annotations

import os

import pygame

import bmfont
import level as lvl
import sound
from graphics import (
    HEIGHT, MAPS_DIR, ROOM_HEIGHT, ROOM_WIDTH, SCALE, UI_HEIGHT, WIDTH, Atlas, load_json,
)
from guard import Guard
from kid import Input, Prince

SIM_HZ = 15                      # PrinceJS runs the game at 15 fps
START_TIME_MS = 3_600_000        # GameState.timeLeft: 60 minutes
BLACK = (0, 0, 0)
RED_FLASH = (255, 85, 85)
WHITE = (255, 255, 255)

PRINCE_HEALTH = 3                # the prince's starting hit points


class GameState:
    """GameState (PrinceJS): the little bit of state that outlives a level.

    ``GameScene.nextLevel()`` raises the level number and reloads the map, and
    the prince carries his sword, his health and the extra lives he has drunk
    into the new level. Level 1 is the only level with a sword tile, so there is
    no unarmed route to level 2 and beyond -- hence ``number > 1`` implies the
    sword.
    """

    def __init__(self, number: int = 1, has_sword: bool | None = None,
                 health: int | None = None, max_health: int = PRINCE_HEALTH) -> None:
        self.number = number
        self.has_sword = number > 1 if has_sword is None else has_sword
        self.max_health = max_health
        self.health = max_health if health is None else health


class GameScene:
    def __init__(self, state: GameState, audio: bool = True) -> None:
        self.state = state
        self.number = state.number
        self.audio = sound.LevelAudio() if audio else None
        sound.attach(self.audio)
        self.general = Atlas("general")
        self.prince_atlas = Atlas("kid")
        self.guard_atlases: dict[str, Atlas] = {}
        self.font = bmfont.get()

        data = load_json(os.path.join(MAPS_DIR, f"level{self.number}.json"))
        # the map's own `type` selects the tile art (LevelManager.create)
        self.atlas = Atlas("palace" if data["type"] else "dungeon")
        self.level = lvl.build_level(data, self.atlas, self.general)
        self.missing_frames = self.level.validate_frames()

        self.guards = self._build_guards(data)

        self.keys = Input()
        self.prince = self._build_prince(data)

        self.current_room = data["prince"]["room"]
        self.cam_x = 0
        self.cam_y = 0
        self._snap_camera(self.current_room)

        self.time_left = START_TIME_MS
        self.message = ""
        self.message_until = 0.0
        self.flash_until = 0.0
        self.flash_colour = RED_FLASH
        self.dead = False
        self.finished = False
        self.elapsed = 0.0

    # ---- events ----------------------------------------------------------
    def _build_guards(self, data: dict) -> list[Guard]:
        guards = []
        for entry in data.get("guards", []):
            key = entry.get("type", "guard")
            if key not in self.guard_atlases:
                self.guard_atlases[key] = Atlas(key)
            guards.append(Guard(self.level, self.guard_atlases[key], self.general,
                                entry["location"], entry["direction"], entry["room"],
                                entry.get("skill", 0), key))
        return guards

    def _build_prince(self, data: dict) -> Prince:
        prince = Prince(self.level, self.prince_atlas, self.general,
                        data["prince"]["location"], data["prince"]["direction"],
                        data["prince"]["room"], self.keys, self.state.has_sword,
                        self.state.health, self.state.max_health)
        prince.on("changeroom", self._on_change_room)
        prince.on("changeroom", self._check_for_opponent)
        prince.on("dead", self._on_dead)
        prince.on("nextlevel", self._on_next_level)
        prince.on("flash", self._on_flash)
        return prince

    def _check_for_opponent(self, room: int) -> None:
        """GameScene.checkForOpponent(): link the prince to the guard in this room."""
        for guard in self.guards:
            if guard.room == room and guard.alive:
                self.prince.opponent = guard
                guard.opponent = self.prince

    def _snap_camera(self, room: int) -> None:
        if room not in self.level.rooms:
            return
        self.cam_x = self.level.rooms[room].x * ROOM_WIDTH
        self.cam_y = self.level.rooms[room].y * ROOM_HEIGHT

    def _on_change_room(self, room: int) -> None:
        if room in self.level.rooms:
            self.current_room = room
            self._snap_camera(room)

    def _on_dead(self) -> None:
        self.dead = True
        self.show_message("PRESS BUTTON TO CONTINUE")

    def _on_next_level(self) -> None:
        self.finished = True
        self._save_state()
        self.show_message("LEVEL COMPLETE")

    def _save_state(self) -> None:
        """Carry the prince's health, lives and sword over to the next level."""
        self.state.health = self.prince.health
        self.state.max_health = self.prince.max_health
        self.state.has_sword = self.prince.has_sword

    def _on_flash(self, kind: str) -> None:
        self.flash_colour = WHITE if kind == "sword" else RED_FLASH
        self.flash_until = self.elapsed + 0.4

    def show_message(self, text: str, seconds: float = 2.0) -> None:
        self.message = text
        self.message_until = self.elapsed + seconds

    def clear_message(self) -> None:
        self.message = ""
        self.message_until = 0.0

    # ---- simulation ------------------------------------------------------
    def look(self, dt: float) -> None:
        self.elapsed += dt
        if not self.finished:
            self.level.update()
            self.prince.update()
            for guard in self.guards:
                guard.update()
            sound.flush()                # GameScene.playSound() -- one cue a tick
        if self.message and self.elapsed >= self.message_until:
            self.clear_message()

    def restart(self) -> None:
        data = load_json(os.path.join(MAPS_DIR, f"level{self.number}.json"))
        self.level = lvl.build_level(data, self.atlas, self.general)
        self.guards = self._build_guards(data)
        self.prince = self._build_prince(data)
        self.current_room = data["prince"]["room"]
        self._snap_camera(self.current_room)
        self.dead = False
        self.finished = False
        self.clear_message()

    # ---- rendering -------------------------------------------------------
    def _bleed_tiles(self, room: lvl.Room) -> tuple[list, list]:
        """Tiles of the NEIGHBOURING rooms whose art reaches into this room.

        A tile sprite is 60x79 on a 32x63 block pitch, so it hangs 28px right,
        16px down and 13px up -- the neighbours' tiles are what fill the left
        edge (the wall, or the gate, the prince walks through) and the bottom
        strip. The reference draws every room in world space; we render one room
        at a time, so those tiles have to be added back in the reference's own
        construction order (rooms by descending grid y, then ascending x), which
        is what decides whether they end up behind or in front of ours.
        """
        view = pygame.Rect(room.x * ROOM_WIDTH, room.y * ROOM_HEIGHT,
                           ROOM_WIDTH, ROOM_HEIGHT)
        behind: list = []
        on_top: list = []
        for gy in range(room.y + 1, room.y - 2, -1):
            for gx in range(room.x - 1, room.x + 2):
                if (gx, gy) == (room.x, room.y):
                    continue
                neighbour = self.level.get_room_id(gx, gy)
                if neighbour == -1:
                    continue
                target = on_top if (gy, -gx) < (room.y, -room.x) else behind
                for tile in self.level.rooms[neighbour].render:
                    art = pygame.Rect(tile.world_x, tile.world_y,
                                      lvl.TILE_ART_WIDTH, lvl.TILE_ART_HEIGHT)
                    if art.colliderect(view):
                        target.append(tile)
        return behind, on_top

    def draw(self, dst: pygame.Surface) -> None:
        dst.fill(BLACK)
        room = self.level.rooms.get(self.current_room)
        now_ms = self.elapsed * 1000.0        # tile animations take milliseconds
        back, front = self._bleed_tiles(room) if room is not None else ([], [])
        tiles = back + room.render + front if room is not None else None
        if tiles is not None:
            for tile in tiles:
                tile.draw_back(self.atlas, dst, self.cam_x, self.cam_y, now_ms)
        # depths as in the reference: prince 20, splash 20, sword 21, guard 25 --
        # so the prince's blade lands on top of him while a guard's stays behind
        # his own body, and both splashes sit under both blades.
        self.prince.draw(dst, self.cam_x, self.cam_y)
        self.prince.draw_splash(dst, self.cam_x, self.cam_y)
        for guard in self.guards:
            if guard.room == self.current_room:
                guard.draw_splash(dst, self.cam_x, self.cam_y)
        self.prince.draw_sword(dst, self.cam_x, self.cam_y)
        for guard in self.guards:
            if guard.room == self.current_room:
                guard.draw_sword(dst, self.cam_x, self.cam_y)
        for guard in self.guards:
            if guard.room == self.current_room:
                guard.draw(dst, self.cam_x, self.cam_y)
        if tiles is not None:
            for tile in tiles:
                tile.draw_front(self.atlas, dst, self.cam_x, self.cam_y, now_ms)
        if self.elapsed < self.flash_until:
            veil = pygame.Surface((WIDTH, HEIGHT))
            veil.fill(self.flash_colour)
            veil.set_alpha(150)
            dst.blit(veil, (0, 0))
        self._draw_hud(dst)

    def _draw_hud(self, dst: pygame.Surface) -> None:
        bar_y = (HEIGHT - UI_HEIGHT * SCALE)
        bar = pygame.Surface((WIDTH, UI_HEIGHT * SCALE))
        bar.fill(BLACK)
        dst.blit(bar, (0, bar_y))

        text_y = bar_y - (self.font.line_height * SCALE - UI_HEIGHT * SCALE) // 2
        self.font.draw(dst, f"LEVEL {self.number}", (WIDTH // 2, text_y), center=True)

        for i in range(self.prince.max_health):
            filled = i < self.prince.health
            # Interface.update(): with a single life left the last icon blinks
            if i == 0 and self.prince.health == 1 and int(self.elapsed * 3) % 2 == 0:
                filled = False
            dst.blit(self.general.frame("kid-live" if filled else "kid-emptylive"),
                     (i * 7 * SCALE + 2 * SCALE, bar_y + 2 * SCALE))

        opponent = self.prince.opponent
        if (opponent is not None and opponent.alive and opponent.room == self.current_room
                and self.prince.has_sword):
            for i in range(opponent.health):
                x = (WIDTH // SCALE - (i + 1) * 7 + 1) * SCALE
                dst.blit(self.general.frame(f"{opponent.key}-live"), (x, bar_y + 2 * SCALE))

        if self.message:
            self.font.draw(dst, self.message, (WIDTH // 2, HEIGHT // 2), center=True)


def play(screen: pygame.Surface, canvas: pygame.Surface, speed: float = 1.0,
         audio: bool = True, state: GameState | None = None) -> tuple[bool, GameState]:
    """Run one level. Returns ``(keep playing, the updated state)``.

    ENTER on the "LEVEL COMPLETE" message is ``GameScene.nextLevel()``: the
    state's level number advances by one, and the caller reloads the next map.
    A fresh state starts at level 1.
    """
    state = GameState() if state is None else state
    scene = GameScene(state, audio=audio and speed == 1.0)
    clock = pygame.time.Clock()
    accumulator = 0.0
    step = (1.0 / SIM_HZ) * speed

    try:
        while True:
            accumulator += clock.tick(60) / 1000.0
            while accumulator >= step:
                accumulator -= step
                scene.look(step)
            for event in pygame.event.get():
                if event.type == pygame.QUIT:
                    return False, state
                if event.type == pygame.KEYDOWN:
                    if event.key in (pygame.K_ESCAPE, pygame.K_q):
                        return False, state
                    if event.key == pygame.K_RETURN:
                        if scene.finished:
                            state.number += 1
                            return True, state
                        if scene.dead:
                            scene.restart()
            scene.keys.read(pygame.key.get_pressed())
            scene.draw(canvas)
            screen.blit(canvas, (0, 0))
            pygame.display.flip()
    finally:
        sound.attach(None)
        if scene.audio is not None:
            scene.audio.stop()
