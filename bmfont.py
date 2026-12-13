"""AngelCode/BMFont text rendering, used for the in-game HUD.

``assets/font/prince.xml`` + ``prince_0.png`` hold the original 16 px bitmap
font from the MS-DOS version. Glyphs are upscaled x SCALE like all other art.
"""
from __future__ import annotations

import os
import xml.etree.ElementTree as ET

import pygame

from graphics import FONT_DIR, SCALE

_cache: dict[str, "BitmapFont"] = {}


class BitmapFont:
    def __init__(self, name: str = "prince", scale: int = SCALE) -> None:
        self.scale = scale
        root = ET.parse(os.path.join(FONT_DIR, name + ".xml")).getroot()
        common = root.find("common")
        self.line_height = int(common.get("lineHeight", 13))
        self.base = int(common.get("base", 11))
        page = root.find("pages/page").get("file")
        self.image = pygame.image.load(os.path.join(FONT_DIR, page)).convert_alpha()
        self.glyphs: dict[str, tuple[pygame.Surface, int, int, int]] = {}
        for char in root.find("chars"):
            code = int(char.get("id"))
            x, y = int(char.get("x")), int(char.get("y"))
            w, h = int(char.get("width")), int(char.get("height"))
            glyph = self.image.subsurface(pygame.Rect(x, y, w, h)).copy()
            if scale != 1:
                glyph = pygame.transform.scale(glyph, (w * scale, h * scale))
            self.glyphs[chr(code)] = (glyph, int(char.get("xoffset")), int(char.get("yoffset")),
                                      int(char.get("xadvance")))
        self._rendered: dict[str, pygame.Surface] = {}

    def text(self, string: str) -> pygame.Surface:
        surface = self._rendered.get(string)
        if surface is None:
            surface = pygame.Surface((self.width(string), self.line_height * self.scale),
                                     pygame.SRCALPHA)
            pen = 0
            for ch in string:
                glyph = self.glyphs.get(ch)
                if glyph is None:
                    continue
                image, xoff, yoff, advance = glyph
                surface.blit(image, (pen + xoff * self.scale, yoff * self.scale))
                pen += advance * self.scale
            self._rendered[string] = surface
        return surface

    def width(self, string: str) -> int:
        return sum(self.glyphs[ch][3] for ch in string if ch in self.glyphs) * self.scale

    def draw(self, dst: pygame.Surface, string: str, pos: tuple[int, int],
             center: bool = False) -> None:
        image = self.text(string)
        if center:
            dst.blit(image, image.get_rect(midtop=pos))
        else:
            dst.blit(image, pos)


def get(name: str = "prince") -> BitmapFont:
    if name not in _cache:
        _cache[name] = BitmapFont(name)
    return _cache[name]
