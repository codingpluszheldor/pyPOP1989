"""Prince of Persia (1989) -- level tilemap, props and mechanics.

Port of the reference implementation (PrinceJS):
  * ``levels/LevelManager.js`` / ``levels/Level.js`` -- rooms, tiles, room links
  * ``objects/{Floor,Wall,Torch,Gate,Button,Spikes,Loose,Potion,Sword,ExitDoor}.js``

Geometry is the original's: a room is 320x189, made of 10x3 blocks of 32x63
pixels. Tile artwork is 60x79, so tiles overlap their neighbours (into the
next block, and 28 px past the room edge) -- which is why rooms also get
"border" wall/floor tiles on sides where the level ends. Draw order follows
construction order, as the original relies on it.
"""
from __future__ import annotations

import os
import random

import pygame

import sound
from graphics import (
    Atlas, BLOCK_HEIGHT, BLOCK_WIDTH, MAPS_DIR, ROOM_HEIGHT, ROOM_WIDTH, load_json,
)

LEVEL_DUNGEON = 0
LEVEL_PALACE = 1

SPACE = 0
FLOOR = 1
SPIKES = 2
PILLAR = 3
GATE = 4
STUCK_BUTTON = 5
DROP_BUTTON = 6
TAPESTRY = 7
BOTTOM_BIG_PILLAR = 8
TOP_BIG_PILLAR = 9
POTION = 10
LOOSE_BOARD = 11
TAPESTRY_TOP = 12
MIRROR = 13
DEBRIS = 14
RAISE_BUTTON = 15
EXIT_LEFT = 16
EXIT_RIGHT = 17
CHOPPER = 18
TORCH = 19
WALL = 20
SKELETON = 21
SWORD = 22
TORCH_WITH_DEBRIS = 30

FIRE_FPS = 15
BUBBLE_FPS = 15
BUBBLE_COLORS = ("red", "green", "blue")
MASK_WIDTH = 33            # Object.js crops the masked tile to this native width
TILE_ART_WIDTH = 60        # Object.js sprite size: 60x79 art on a 32x63 block pitch
TILE_ART_HEIGHT = 79


class Tile:
    """A map cell.

    ``back``/``front`` hold the sprites drawn in the room's back and front
    layer; every entry is ``[frame, dx, dy, visible]`` (mutable in place).
    """

    def __init__(self, tile_type: int, level_type: int, world_x: int = 0,
                 world_y: int = 0) -> None:
        self.tile_type = tile_type
        self.level_type = level_type
        self.key = "dungeon" if level_type == LEVEL_DUNGEON else "palace"
        self.world_x = world_x
        self.world_y = world_y
        self.room: int | None = None
        self.room_x = 0
        self.room_y = 0
        self.back = [[f"{self.key}_{tile_type}", 0, 0, True]]
        self.front = [[f"{self.key}_{tile_type}_fg", 0, 0, True]]
        self.masked = False

    # ---- predicates (Object.js / Kid.js) ---------------------------------
    def is_walkable(self) -> bool:
        return self.tile_type not in (WALL, SPACE, TOP_BIG_PILLAR, TAPESTRY_TOP)

    def is_space(self) -> bool:
        return self.tile_type in (SPACE, TOP_BIG_PILLAR, TAPESTRY_TOP)

    def is_barrier(self) -> bool:
        return self.tile_type in (WALL, GATE, TAPESTRY, TAPESTRY_TOP)

    def is_exit_door(self) -> bool:
        return self.tile_type in (EXIT_LEFT, EXIT_RIGHT)

    def is_button(self) -> bool:
        return self.tile_type in (DROP_BUTTON, RAISE_BUTTON)

    # ---- hooks overridden by props ---------------------------------------
    def update(self) -> None:
        pass

    def shake(self, fall: bool) -> None:
        pass

    def raise_(self) -> None:              # `raise` is a keyword
        pass

    def drop(self) -> None:
        pass

    def push(self) -> None:
        pass

    def can_cross(self, height: int) -> bool:
        return True

    def is_open(self) -> bool:
        return True

    def get_bounds(self) -> pygame.Rect:
        """Object.getBounds(): the thin 4px column a walking prince bumps into."""
        return pygame.Rect(self.room_x * BLOCK_WIDTH + 40, self.room_y * BLOCK_HEIGHT,
                           4, BLOCK_HEIGHT)

    def remove_object(self) -> None:
        if self.tile_type not in (POTION, SWORD):
            return
        # Object.removeObject(): a floor, including the extra `_0` surface sprite
        # the reference adds on top of the plain base -- without it the tile keeps
        # the recessed look of an item stand.
        self.tile_type = FLOOR
        self.back = [[f"{self.key}_{FLOOR}", 0, 0, True],
                     [f"{self.key}_{FLOOR}_0", 0, 0, True]]
        self.front = [[f"{self.key}_{FLOOR}_fg", 0, 0, True]]

    def mask(self) -> None:
        self.masked = True

    def unmask(self) -> None:
        self.masked = False

    # ---- rendering -------------------------------------------------------
    def _draw_parts(self, atlas: Atlas, dst, ox: int, oy: int, parts) -> None:
        for frame, dx, dy, visible in parts:
            if visible:
                atlas.blit(dst, frame, (self.world_x + dx - ox, self.world_y + dy - oy))

    def draw_back(self, atlas: Atlas, dst, ox: int, oy: int, t: float) -> None:
        self._draw_parts(atlas, dst, ox, oy, self.back)

    def draw_front(self, atlas: Atlas, dst, ox: int, oy: int, t: float) -> None:
        if self.masked and atlas.has(self.back[0][0]):
            img = atlas.frame(self.back[0][0])
            pos = ((self.world_x - ox) * atlas.scale, (self.world_y - oy) * atlas.scale)
            dst.blit(img, pos, pygame.Rect(0, 0, MASK_WIDTH * atlas.scale, img.get_height()))
            return
        self._draw_parts(atlas, dst, ox, oy, self.front)


class Floor(Tile):
    """Floor.js: the surface is a third sprite named after the modifier."""

    def __init__(self, tile_type: int, level_type: int, modifier: int) -> None:
        super().__init__(tile_type, level_type)
        self.modifier = modifier
        self.back = [[f"{self.key}_{tile_type}", 0, 0, True],
                     [f"{self.key}_{tile_type}_{modifier}", 0, 0, True]]


class Wall(Tile):
    """Wall.js: front art is chosen from the left/right neighbours (W/S)."""

    def __init__(self, level_type: int, modifier: int, left_is_wall: bool,
                 right_is_wall: bool, tile_x: int, tile_y: int, room_id: int) -> None:
        super().__init__(WALL, level_type)
        left = "W" if left_is_wall else "S"
        right = "W" if right_is_wall else "S"
        seed = tile_y * 10 + tile_x + room_id
        self.front = [[f"{left}W{right}_{seed}", 0, 0, True]]
        if not right_is_wall:
            self.back = [[f"{self.key}_wall_{modifier}", 0, 0, True]]


class Torch(Tile):
    """Torch.js: the tile plus a looping fire animation from the general atlas."""

    FIRE_OFFSET = (40, 18)

    def __init__(self, level_type: int, general: Atlas) -> None:
        super().__init__(TORCH, level_type)
        self.general = general
        self.phase = random.randrange(9)

    def draw_back(self, atlas: Atlas, dst, ox: int, oy: int, t: float) -> None:
        super().draw_back(atlas, dst, ox, oy, t)
        frame = (self.phase + int(t / 1000 * FIRE_FPS)) % 9 + 1
        self.general.blit(dst, f"fire_{frame}",
                          (self.world_x + self.FIRE_OFFSET[0] - ox,
                           self.world_y + self.FIRE_OFFSET[1] - oy))


class Gate(Tile):
    """Gate.js: rises, waits, then drops."""

    CLOSED, OPEN, RAISING, DROPPING, FAST_DROPPING, WAITING = range(6)

    def __init__(self, level_type: int, modifier: int) -> None:
        super().__init__(GATE, level_type)
        self.gate_offset = -modifier * 46
        self.state = modifier
        self.step = 0
        self.rising_sound = True
        self.back = [[f"{self.key}_{GATE}", 0, 0, True],
                     [f"{self.key}_gate", 0, self.gate_offset, True]]
        self.front = [[f"{self.key}_{GATE}_fg", 0, 0, True],
                      [f"{self.key}_gate_fg", 32, self.gate_offset + 16, True]]

    def _place_gate(self) -> None:
        self.back[1][2] = self.gate_offset
        self.front[1][2] = self.gate_offset + 16

    def update(self) -> None:
        if self.state == self.RAISING:
            if self.gate_offset == -47:
                sound.request(sound.GATE_STOP)
                self.state = self.WAITING
                self.step = 0
            else:
                if self.rising_sound:
                    sound.request(sound.GATE_OPENING)
                self.rising_sound = not self.rising_sound
                self.gate_offset -= 1
                self._place_gate()
        elif self.state == self.WAITING:
            self.step += 1
            if self.step == 50:
                self.state = self.DROPPING
                self.step = 0
        elif self.state == self.DROPPING:
            if self.step == 0:
                sound.request(sound.GATE_CLOSING)
                self.gate_offset += 1
                self._place_gate()
                if self.gate_offset == 0:
                    self.state = self.CLOSED
                    sound.request(sound.GATE_STOP)
                self.step += 1
            else:
                self.step = (self.step + 1) % 4
        elif self.state == self.FAST_DROPPING:
            self.gate_offset += 10
            if self.gate_offset >= 0:
                self.gate_offset = 0
                self.state = self.CLOSED
            self._place_gate()

    def raise_(self) -> None:
        self.step = 0
        if self.state != self.WAITING:
            self.state = self.RAISING

    def drop(self) -> None:
        if self.state != self.CLOSED:
            self.state = self.FAST_DROPPING
            sound.request(sound.GATE_CLOSING_FAST)

    def can_cross(self, height: int) -> bool:
        return abs(self.gate_offset) > height

    def get_bounds(self) -> pygame.Rect:
        return pygame.Rect(self.room_x * BLOCK_WIDTH + 40, self.room_y * BLOCK_HEIGHT,
                           4, BLOCK_HEIGHT - 14 + self.gate_offset)


class Button(Tile):
    """Button.js: pressed by the prince, fires a level event, then resets."""

    def __init__(self, tile_type: int, level_type: int, modifier: int, level: "Level") -> None:
        super().__init__(tile_type, level_type)
        self.level = level
        self.modifier = modifier
        self.step_max = 3 if tile_type == RAISE_BUTTON else 5
        self.step = 0
        self.active = False

    def update(self) -> None:
        if not self.active:
            return
        if self.step == self.step_max:
            self.back[0][0] = f"{self.key}_{self.tile_type}"
            if self.tile_type == RAISE_BUTTON:
                self.front[0][0] = f"{self.key}_{self.tile_type}_fg"
            else:
                self.front[0][3] = True
            self.active = False
        self.step += 1

    def push(self) -> None:
        if not self.active:
            self.active = True
            self.back[0][0] = f"{self.key}_{self.tile_type}_down"
            if self.tile_type == RAISE_BUTTON:
                self.front[0][0] = f"{self.key}_{FLOOR}_fg"
            else:
                self.front[0][3] = False
            sound.request(sound.BUTTON_PRESSED)
            self.level.fire_event(self.modifier, self.tile_type)
        self.step = 0


class Spikes(Tile):
    """Spikes.js: pops up when stepped on, then retracts."""

    INACTIVE, RAISING, FULL_OUT, DROPPING = range(4)

    def __init__(self, level_type: int, modifier: int) -> None:
        super().__init__(SPIKES, level_type)
        self.state = self.INACTIVE
        self.step = 0
        self.mortal = modifier < 5
        if 2 < modifier < 6:
            modifier = 5
        elif modifier == 6:
            modifier = 4
        elif modifier > 6:
            modifier = 9 - modifier
        self.frame_id = modifier
        self.back = [[f"{self.key}_{SPIKES}", 0, 0, True],
                     [f"{self.key}_{SPIKES}_{modifier}", 0, 0, True]]
        self.front = [[f"{self.key}_{SPIKES}_fg", 0, 0, True],
                      [f"{self.key}_{SPIKES}_{modifier}_fg", 0, 0, True]]

    def _set_frame(self, step: int) -> None:
        self.back[1][0] = f"{self.key}_{SPIKES}_{step}"
        self.front[1][0] = f"{self.key}_{SPIKES}_{step}_fg"

    @property
    def harmful(self) -> int:
        """is_spike_harmful() (SDLPoP seg007.c): 2 while the spikes rise, 1 when
        they are fully out, 0 when they are down or retracting."""
        if self.state == self.RAISING:
            return 2
        if self.state == self.FULL_OUT:
            return 1
        return 0

    def update(self) -> None:
        if self.state == self.RAISING:
            self.step += 1
            self._set_frame(self.step)
            if self.step == 5:
                self.state = self.FULL_OUT
                self.step = 0
        elif self.state == self.FULL_OUT:
            self.step += 1
            if self.step > 15:
                self.state = self.DROPPING
                self.step = 5
        elif self.state == self.DROPPING:
            self.step -= 1
            if self.step == 3:
                self.step -= 1
            self._set_frame(self.step)
            if self.step == 0:
                self.state = self.INACTIVE

    def raise_(self) -> None:
        if self.state == self.INACTIVE:
            self.state = self.RAISING
            sound.request(sound.SPIKES)
        elif self.state == self.FULL_OUT:
            self.step = 0


class Loose(Tile):
    """Loose.js: a creaking board that shakes and then collapses."""

    INACTIVE, SHAKING, FALLING = range(3)
    FALL_VELOCITY = 3
    SHAKE_FRAMES = 8

    def __init__(self, level_type: int, level: "Level") -> None:
        super().__init__(LOOSE_BOARD, level_type)
        self.level = level
        self.state = self.INACTIVE
        self.step = 0
        self.vacc = 0
        self.y_to = 0
        self.fall = False

    def shake(self, fall: bool) -> None:
        if self.state == self.INACTIVE:
            self.state = self.SHAKING
            self.step = 0
            self.front[0][3] = False
        self.fall = fall

    def update(self) -> None:
        if self.state == self.SHAKING:
            if self.fall and self.step in (0, 2, 7):
                sound.request(random.choice((sound.LOOSE_SHAKE_1, sound.LOOSE_SHAKE_2,
                                             sound.LOOSE_SHAKE_3)))
            if self.step == self.SHAKE_FRAMES:
                self.level.floor_start_fall(self)
                self.state = self.FALLING
                self.step = 0
                self.back[0][0] = f"{self.key}_falling"
            elif self.step == 3 and not self.fall:
                self.front[0][3] = True
                self.back[0][0] = f"{self.key}_{LOOSE_BOARD}"
                self.state = self.INACTIVE
            else:
                self.back[0][0] = f"{self.key}_loose_{self.step + 1}"
                self.step += 1
        elif self.state == self.FALLING:
            v = self.FALL_VELOCITY * self.step
            self.world_y += v
            self.step += 1
            self.vacc += v
            if self.vacc > self.y_to:
                self.state = self.INACTIVE
                sound.request(sound.TILE_CRASHING)
                self.level.floor_stop_fall(self)


class Potion(Tile):
    """Potion.js: a flask; its bubbles are drawn in the front layer.

    ``modifier`` packs the effect in its upper bits and the flask variant in the
    low three, exactly as the original does (SDLPoP: ``>> 3`` for the effect,
    ``& 0x7`` for the bottle, its bubbles and its height).
    """

    def __init__(self, level_type: int, modifier: int, general: Atlas) -> None:
        super().__init__(POTION, level_type)
        self.general = general
        self.modifier = modifier
        self.variant = modifier & 0x7
        self.potion_y = 49 if 1 < self.variant < 5 else 53
        self.color = BUBBLE_COLORS[self.variant // 2]
        self.front = [[f"{self.key}_{POTION}_fg_{self.variant}", 0, 0, True]]

    @property
    def potion_type(self) -> int:
        """SDLPoP do_pickup(): the effect is the modifier's upper bits."""
        return self.modifier >> 3

    def draw_front(self, atlas: Atlas, dst, ox: int, oy: int, t: float) -> None:
        super().draw_front(atlas, dst, ox, oy, t)
        if self.tile_type != POTION:
            return                     # taken: the bubbles go with the flask
        frame = int(t / 1000 * BUBBLE_FPS) % 7 + 1
        self.general.blit(dst, f"bubble_{frame}_{self.color}",
                          (self.world_x + 25 - ox, self.world_y + self.potion_y - oy))


class Sword(Tile):
    """Sword.js: the pickup sword, glinting periodically."""

    def __init__(self, level_type: int) -> None:
        super().__init__(SWORD, level_type)
        self.tick = random.randint(40, 167)
        self.step = 0

    def update(self) -> None:
        if self.step == -1:
            self.back[0][0] = f"{self.key}_{SWORD}"
        self.step += 1
        if self.step == self.tick:
            self.back[0][0] = f"{self.key}_{SWORD}_bright"
            self.step = -1


class ExitDoor(Tile):
    """ExitDoor.js: the level exit; reaching it while open ends the level."""

    OPEN, RAISING, DROPPING, CLOSED = range(4)
    DOOR_DY = 12                 # the door sprite hangs 12px below the tile origin
    RAISE_STEPS = 43             # ExitDoor.js opens after `43 + levelType` steps

    def __init__(self, level_type: int) -> None:
        super().__init__(EXIT_RIGHT, level_type)
        self.x_offset = 7 if level_type == LEVEL_PALACE else 10
        self.state = self.CLOSED
        self.step = 0
        self.back = [[f"{self.key}_{EXIT_RIGHT}", 0, 0, True],
                     [f"{self.key}_door", self.x_offset, self.DOOR_DY, True]]
        self.front = [[f"{self.key}_{EXIT_RIGHT}_fg", 0, 0, True],
                      [f"{self.key}_door_fg", 0, 0, False]]

    def update(self) -> None:
        if self.state != self.RAISING:
            return
        if self.step >= self.RAISE_STEPS + self.level_type:
            self.open()
            return
        # SDLPoP re-plays the sliding cue every frame of the raise
        # (seg007.c animate_leveldoor), which loops it for the whole animation
        sound.request(sound.LEVELDOOR_SLIDING)
        self.step += 1
        self.back[1][2] = self.DOOR_DY - self.step

    def raise_(self) -> None:
        if self.state == self.CLOSED:
            self.state = self.RAISING

    def is_open(self) -> bool:
        return self.state == self.OPEN

    def open(self) -> None:
        self.state = self.OPEN
        self.step = 0


class Room:
    def __init__(self, room_id: int, grid_x: int, grid_y: int) -> None:
        self.id = room_id
        self.x = grid_x
        self.y = grid_y
        self.links: dict[str, int] = {}
        self.tiles: list[Tile | None] = [None] * 30
        self.tiledef: list[dict] = []
        self.render: list[Tile] = []


class Level:
    def __init__(self, number: int, name: str, level_type: int, atlas: Atlas,
                 general: Atlas) -> None:
        self.number = number
        self.name = name
        self.level_type = level_type
        self.atlas = atlas
        self.general = general
        self.rooms: dict[int, Room] = {}
        self.layout: list[list[int]] = []
        self.width = 0
        self.height = 0
        self.events: list[dict] = []
        self.trobs: list[Tile] = []
        self.masked_tile: Tile | None = None
        self.dummy_wall = Tile(WALL, level_type)
        self.missing_frames: set[str] = set()

    # ---- building (LevelManager.js) --------------------------------------
    def add_tile(self, x: int, y: int, room_id: int, tile: Tile) -> None:
        room = self.rooms[room_id]
        if x >= 0 and y >= 0:
            room.tiles[y * 10 + x] = tile
            tile.room_x = x
            tile.room_y = y
            tile.room = room_id
        tile.world_x = room.x * ROOM_WIDTH + x * BLOCK_WIDTH
        tile.world_y = room.y * ROOM_HEIGHT + y * BLOCK_HEIGHT - 13
        room.render.append(tile)

    def add_trob(self, tile: Tile) -> None:
        self.trobs.append(tile)

    def get_room_id(self, x: int, y: int) -> int:
        if x < 0 or x >= self.width or y < 0 or y >= self.height:
            return -1
        return self.layout[y][x]

    def element_at(self, x: int, y: int, room_id: int) -> int:
        """Raw element lookup from the map data (LevelManager.getTileAt)."""
        if room_id not in self.rooms:
            return WALL
        room = self.rooms[room_id]
        if x < 0:
            room_id = self.get_room_id(room.x - 1, room.y)
            x += 10
        if x > 9:
            room_id = self.get_room_id(room.x + 1, room.y)
            x -= 10
        if y < 0:
            room_id = self.get_room_id(room.x, room.y - 1)
            y += 3
        if y > 2:
            room_id = self.get_room_id(room.x, room.y + 1)
            y -= 3
        if room_id not in self.rooms:
            return WALL
        return self.rooms[room_id].tiledef[x + y * 10]["element"]

    def get_tile_at(self, x: int, y: int, room_id: int) -> Tile:
        """Tile-object lookup used by the actors (Level.getTileAt)."""
        if room_id not in self.rooms:
            return self.dummy_wall
        room = self.rooms[room_id]
        if x < 0:
            room_id = self.get_room_id(room.x - 1, room.y)
            x += 10
        if x > 9:
            room_id = self.get_room_id(room.x + 1, room.y)
            x -= 10
        if y < 0:
            room_id = self.get_room_id(room.x, room.y - 1)
            y += 3
        if y > 2:
            room_id = self.get_room_id(room.x, room.y + 1)
            y -= 3
        if room_id not in self.rooms:
            return self.dummy_wall
        tile = self.rooms[room_id].tiles[x + y * 10]
        return self.dummy_wall if tile is None else tile

    def get_room_bounds(self, room_id: int) -> pygame.Rect:
        room = self.rooms[room_id]
        return pygame.Rect(room.x * ROOM_WIDTH, room.y * ROOM_HEIGHT, ROOM_WIDTH, ROOM_HEIGHT)

    # ---- mechanics -------------------------------------------------------
    def update(self) -> None:
        for tile in self.trobs:
            tile.update()

    def fire_event(self, event: int, tile_type: int) -> None:
        if event < 0 or event >= len(self.events):
            return
        spec = self.events[event]
        room = spec["room"]
        x = (spec["location"] - 1) % 10
        y = (spec["location"] - 1) // 10
        tile = self.get_tile_at(x, y, room)
        if tile is not self.dummy_wall:
            if tile.tile_type == EXIT_LEFT:
                tile = self.get_tile_at(x + 1, y, room)
            if tile_type == RAISE_BUTTON:
                tile.raise_()
            else:
                tile.drop()
        if spec.get("next"):
            self.fire_event(event + 1, tile_type)

    def remove_object(self, x: int, y: int, room_id: int) -> None:
        tile = self.get_tile_at(x, y, room_id)
        if tile is self.dummy_wall:
            return
        tile.remove_object()
        if tile in self.trobs:
            self.trobs.remove(tile)

    def shake_floor(self, y: int, room_id: int) -> None:
        for x in range(10):
            tile = self.get_tile_at(x, y, room_id)
            if tile.tile_type == LOOSE_BOARD:
                tile.shake(False)

    def floor_start_fall(self, tile: Loose) -> None:
        space = Floor(SPACE, tile.level_type, 0)
        self.add_tile(tile.room_x, tile.room_y, tile.room, space)
        while self.get_tile_at(tile.room_x, tile.room_y, tile.room).tile_type == SPACE:
            tile.room_y += 1
            if tile.room_y == 3:
                tile.room_y = 0
                tile.room = self.rooms[tile.room].links["down"]
            tile.y_to += BLOCK_HEIGHT

    def floor_stop_fall(self, tile: Loose) -> None:
        room = self.rooms.get(tile.room)
        if room is not None and tile in room.render:
            room.render.remove(tile)
        floor = self.get_tile_at(tile.room_x, tile.room_y, tile.room)
        if floor is self.dummy_wall:
            return
        wanted = TORCH_WITH_DEBRIS if floor.tile_type == TORCH else DEBRIS
        if not self.atlas.has(f"{floor.key}_{wanted}"):
            wanted = DEBRIS
        floor.tile_type = wanted
        floor.back = [[f"{floor.key}_{wanted}", 0, 0, True]]
        floor.front = [[f"{floor.key}_{wanted}_fg", 0, 0, True]]

    def mask_tile(self, x: int, y: int, room_id: int) -> None:
        tile = self.get_tile_at(x, y, room_id)
        if tile is self.masked_tile:
            return
        self.unmask_tile()
        if tile.is_walkable():
            self.masked_tile = tile
            tile.mask()

    def unmask_tile(self) -> None:
        if self.masked_tile is not None:
            self.masked_tile.unmask()
            self.masked_tile = None

    # ---- diagnostics -----------------------------------------------------
    def validate_frames(self) -> set[str]:
        """Collect atlas frames referenced by the level but absent from it."""
        self.missing_frames = set()
        for room in self.rooms.values():
            for tile in room.render:
                for parts in (tile.back, tile.front):
                    for frame, _dx, _dy, _visible in parts:
                        if not self.atlas.has(frame):
                            self.missing_frames.add(frame)
        return self.missing_frames


def _build_tile(level: Level, x: int, y: int, room_id: int) -> Tile:
    spec = level.rooms[room_id].tiledef[y * 10 + x]
    element = spec["element"]
    modifier = spec["modifier"]
    level_type = level.level_type

    if element == WALL:
        left = level.element_at(x - 1, y, room_id) == WALL
        right = level.element_at(x + 1, y, room_id) == WALL
        return Wall(level_type, modifier, left, right, x, y, room_id)
    if element in (SPACE, FLOOR):
        return Floor(element, level_type, modifier)
    if element in (RAISE_BUTTON, DROP_BUTTON):
        tile = Button(element, level_type, modifier, level)
        level.add_trob(tile)
        return tile
    if element in (TORCH, TORCH_WITH_DEBRIS):
        tile = Torch(level_type, level.general)
        level.add_trob(tile)
        return tile
    if element == POTION:
        tile = Potion(level_type, modifier, level.general)
        level.add_trob(tile)
        return tile
    if element == SWORD:
        tile = Sword(level_type)
        level.add_trob(tile)
        return tile
    if element == EXIT_RIGHT:
        tile = ExitDoor(level_type)
        level.add_trob(tile)
        return tile
    if element == SPIKES:
        tile = Spikes(level_type, modifier)
        if modifier == 0:
            level.add_trob(tile)
        return tile
    if element == LOOSE_BOARD:
        tile = Loose(level_type, level)
        level.add_trob(tile)
        return tile
    if element == GATE:
        tile = Gate(level_type, modifier)
        level.add_trob(tile)
        return tile
    return Tile(element, level_type)


def build_level(json_data: dict, atlas: Atlas, general: Atlas) -> Level:
    """Port of LevelManager.create()."""
    level = Level(json_data["number"], json_data["name"], json_data["type"], atlas, general)
    level.width = json_data["size"]["width"]
    level.height = json_data["size"]["height"]
    rooms_json = json_data["room"]

    for y in range(level.height):
        row = []
        for x in range(level.width):
            room_id = rooms_json[y * level.width + x]["id"]
            row.append(room_id)
            if room_id != -1:
                room = Room(room_id, x, y)
                room.tiledef = rooms_json[y * level.width + x]["tile"]
                level.rooms[room_id] = room
        level.layout.append(row)

    for y in range(level.height - 1, -1, -1):
        for x in range(level.width):
            room_id = level.layout[y][x]
            if room_id == -1:
                continue
            room = level.rooms[room_id]
            room.links["left"] = level.get_room_id(x - 1, y)
            room.links["right"] = level.get_room_id(x + 1, y)
            room.links["up"] = level.get_room_id(x, y - 1)
            room.links["down"] = level.get_room_id(x, y + 1)

            if room.links["left"] == -1:
                for jj in range(2, -1, -1):
                    tile = Tile(WALL, level.level_type)
                    tile.back = [[f"{tile.key}_wall_0", 0, 0, True]]
                    level.add_tile(-1, jj, room_id, tile)

            for ty in range(2, -1, -1):
                for tx in range(10):
                    level.add_tile(tx, ty, room_id, _build_tile(level, tx, ty, room_id))

            if room.links["up"] == -1:
                for ii in range(10):
                    level.add_tile(ii, -1, room_id, Tile(FLOOR, level.level_type))

    level.events = json_data.get("events", [])
    return level


def load_level(number: int, atlas: Atlas, general: Atlas) -> Level:
    path = os.path.join(MAPS_DIR, f"level{number}.json")
    return build_level(load_json(path), atlas, general)
