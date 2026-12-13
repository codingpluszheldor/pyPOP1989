"""Shared helpers for the Prince of Persia rendering.

Holds the asset paths, the 320x200 -> 1280x800 geometry (an exact x4 nearest
upscale, lossless for pixel art) and the TexturePacker atlas loader used by
every scene module.
"""
from __future__ import annotations

import json
import math
import os

import pygame

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ASSETS_DIR = os.path.join(BASE_DIR, "assets")
GFX_DIR = os.path.join(ASSETS_DIR, "gfx")
ANIM_DIR = os.path.join(ASSETS_DIR, "anims")
AUDIO_DIR = os.path.join(ASSETS_DIR, "audio")
MAPS_DIR = os.path.join(ASSETS_DIR, "maps")
SCENE_DIR = os.path.join(ASSETS_DIR, "cutscenes")
FONT_DIR = os.path.join(ASSETS_DIR, "font")

# 320x200 native artwork, upscaled x4 -> 1280x800 (exact integer, nearest).
SCALE = 4
NATIVE_W, NATIVE_H = 320, 200
WIDTH, HEIGHT = NATIVE_W * SCALE, NATIVE_H * SCALE

BLOCK_WIDTH = 32
BLOCK_HEIGHT = 63
ROOM_WIDTH = 320
ROOM_HEIGHT = 189
UI_HEIGHT = 8

CHAR_UNITS = 140            # Actor.js: a room is 140 character units wide
BLACK = (0, 0, 0)
WHITE = (255, 255, 255)


def convert_x(char_x: float) -> int:
    """Actor.js convertX(): character units -> screen pixels."""
    return math.floor(char_x * NATIVE_W / CHAR_UNITS)


def convert_block_x_to_x(block_x: int) -> int:
    return block_x * 14 + 7


def convert_block_y_to_y(block_y: int) -> int:
    return (block_y + 1) * BLOCK_HEIGHT - 10


def convert_x_to_block_x(x: float) -> int:
    return math.floor((x - 7) / 14)


def convert_y_to_block_y(y: float) -> int:
    return math.floor(y / BLOCK_HEIGHT)


def load_json(path: str) -> dict:
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


class Atlas:
    """A TexturePacker atlas; frames are cropped on demand and upscaled x SCALE."""

    def __init__(self, name: str, scale: int = SCALE) -> None:
        self.scale = scale
        self.surface = pygame.image.load(os.path.join(GFX_DIR, name + ".png")).convert_alpha()
        self.frames = load_json(os.path.join(GFX_DIR, name + ".json"))["frames"]
        self.missing: set[str] = set()
        self._cache: dict[str, pygame.Surface] = {}

    def has(self, name: str) -> bool:
        return name in self.frames

    def frame(self, name: str) -> pygame.Surface:
        img = self._cache.get(name)
        if img is None:
            entry = self.frames.get(name)
            if entry is None:
                # keep rendering instead of crashing on an unexpected tile combo
                self.missing.add(name)
                img = pygame.Surface((4, 4), pygame.SRCALPHA)
            else:
                f = entry["frame"]
                crop = self.surface.subsurface(
                    pygame.Rect(f["x"], f["y"], f["w"], f["h"])).copy()
                img = pygame.transform.scale(crop, (f["w"] * self.scale, f["h"] * self.scale))
            self._cache[name] = img
        return img

    def blit(self, dst: pygame.Surface, name: str, pos: tuple[int, int],
             center: bool = False) -> None:
        img = self.frame(name)
        x, y = pos[0] * self.scale, pos[1] * self.scale
        dst.blit(img, img.get_rect(center=(x, y)) if center else (x, y))
