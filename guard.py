"""Prince of Persia (1989) -- the dungeon guards.

Port of the reference ``actors/Enemy.js`` on top of the combat half of
``actors/Fighter.js``: a guard spawns at the location his level data gives him,
fights the prince when they share a room, and patrols his platform otherwise.

PrinceJS hands guards a combat-only animation file (``anims/fighter.json``) that
has no walk sequence, and its ``Enemy`` stands still until it is given an
opponent. In the original game every character shares ONE sequence table and
differs only by the frame table and the sprite set, so the patrol reuses the
prince's walk sequences from ``anims/kid.json`` while the fight uses the guard's
own sequences and frames from ``fighter.json``.

Deviations from PrinceJS, recorded in ``AGENTS.md`` §10: the patrol is authored
(``fighter.json`` has no walking sequence at all), a guard turns at his room's
edge instead of walking into the neighbouring room, and the two combat timers
whose event names PrinceJS misspells (``blockTimer``/``strikeTimer``) are left
out entirely -- the original (SDLPoP ``seg002.c``) has only ``guard_refrac``.

The ``guard`` sprite set is the reduced one from the original (frames 0-35, no
frame 11), so a frame missing from it keeps the previous pose instead of
flickering.
"""
from __future__ import annotations

import os
import random

import pygame

from graphics import (
    ANIM_DIR, ROOM_HEIGHT, ROOM_WIDTH, Atlas, convert_block_x_to_x,
    convert_block_y_to_y, convert_x, convert_x_to_block_x, convert_y_to_block_y, load_json,
)
import sound

CMD_FRAME = 0x00
CMD_DIE = 0xF6
CMD_GOTO = 0xFF
CMD_ABOUTFACE = 0xFE
CMD_CHX = 0xFB
CMD_CHY = 0xFA
CMD_TAP = 0xF2
CMD_SETFALL = 0xF8
CMD_ACT = 0xF9

ACTION_FREE_FALL = 4
GRAVITY = 3
TOP_SPEED = 33

WALK_ACTIONS = ("stand", "startrun", "running")

# Enemy.js, skill 0..11. STRIKE/RESTRIKE/BLOCK/IMPAIRBLOCK/ADVANCE are
# percentages rolled against 0..254; REFRAC_TIMER is the original's
# `refractimer` (SDLPoP seg002.c) -- the cooldown after the guard is hit.
STRIKE_PROBABILITY = (61, 100, 61, 61, 61, 40, 100, 220, 0, 48, 32, 48)
RESTRIKE_PROBABILITY = (0, 0, 0, 5, 5, 175, 16, 8, 0, 255, 255, 150)
BLOCK_PROBABILITY = (0, 150, 150, 200, 200, 255, 200, 250, 0, 255, 255, 255)
IMPAIRBLOCK_PROBABILITY = (0, 61, 61, 100, 100, 145, 100, 250, 0, 145, 255, 175)
ADVANCE_PROBABILITY = (255, 200, 200, 200, 255, 255, 200, 0, 0, 255, 100, 100)
REFRAC_TIMER = (16, 16, 16, 16, 8, 8, 8, 8, 0, 8, 0, 0)
EXTRA_STRENGTH = (0, 0, 0, 0, 1, 0, 0, 0, 0, 0, 0, 0)
STRENGTH = (4, 3, 3, 3, 3, 4, 5, 4, 4, 5, 5, 5, 4, 6, 0, 0)


class Guard:
    """``Enemy``/``Fighter`` for a non-player character: patrols and duels."""

    def __init__(self, level, atlas: Atlas, general: Atlas, location: int,
                 direction: int, room: int, skill: int = 0, key: str = "guard") -> None:
        self.level = level
        self.atlas = atlas
        self.general = general
        self.key = key
        # The original keeps one shared SEQUENCE table plus one FRAME table per
        # character (SDLPoP: `seqtbl`, `frame_tbl_guard`); PrinceJS mirrors that
        # with kid.json / fighter.json. The guard walks on the shared sequences
        # but reads his own frames -- that is where his sword comes from.
        self.shared = load_json(os.path.join(ANIM_DIR, "kid.json"))
        own = load_json(os.path.join(ANIM_DIR, "fighter.json"))
        self.sequence = {**self.shared["sequence"], **own["sequence"]}
        self.framedef = own["framedef"]
        self.swordtab = load_json(os.path.join(ANIM_DIR, "sword.json"))["swordtab"]

        self.room = room
        self.char_face = direction
        self.scale_x = -direction
        self.char_block_x = location % 10
        self.char_block_y = location // 10
        self.char_x = convert_block_x_to_x(self.char_block_x) + direction * 7
        self.char_y = convert_block_y_to_y(self.char_block_y)
        self.base_x = level.rooms[room].x * ROOM_WIDTH
        self.base_y = level.rooms[room].y * ROOM_HEIGHT + 3

        self.x_vel = 0
        self.y_vel = 0
        self.action_code = 0
        self.action = "stand"
        self.pointer = 0
        self.frame = 0
        self.draw_frame = 0
        self.fdx = 0
        self.fdy = 0
        self.ffoot = 0
        self.food = False
        self.fcheck = False
        self.alive = True
        self.char_sword = False
        self.sword_frame = 0
        self.draw_sword_frame = 0
        self.sword_dx = 0
        self.sword_dy = 0

        # ---- Fighter/Enemy combat state ----------------------------------
        self.skill = skill
        self.opponent: Guard | None = None
        self.health = EXTRA_STRENGTH[skill] + STRENGTH[level.number]
        self.max_health = self.health
        self.sword_drawn = False
        self.blocked = False
        self.show_splash = False
        self.splash_visible = False
        self.refrac_timer = 0
        self.strike_probability = STRIKE_PROBABILITY[skill]
        self.restrike_probability = RESTRIKE_PROBABILITY[skill]
        self.block_probability = BLOCK_PROBABILITY[skill]
        self.impairblock_probability = IMPAIRBLOCK_PROBABILITY[skill]
        self.advance_probability = ADVANCE_PROBABILITY[skill]
        self.allow_advance = True
        self.allow_retreat = True
        self.allow_block = True
        self.allow_strike = True

        self.commands = {CMD_FRAME: self._cmd_frame, CMD_GOTO: self._cmd_goto,
                         CMD_ABOUTFACE: self._cmd_aboutface, CMD_CHX: self._cmd_chx,
                         CMD_CHY: self._cmd_chy, CMD_TAP: self._cmd_noop,
                         CMD_SETFALL: self._cmd_setfall, CMD_ACT: self._cmd_act,
                         CMD_DIE: self._cmd_die}
        self._set_frame(15)

    # ---- helpers ---------------------------------------------------------
    def face_l(self) -> bool:
        return self.char_face == -1

    def face_r(self) -> bool:
        return self.char_face == 1

    def frame_id(self, start: int, end: int | None = None) -> bool:
        if end is None:
            return self.frame == start
        return start <= self.frame <= end

    def walkable(self, block_x: int) -> bool:
        """Can the guard put his foot on ``block_x``? Room edges block him."""
        if block_x < 0 or block_x > 9:
            return False
        return self.level.get_tile_at(block_x, self.char_block_y, self.room).is_walkable()

    # ---- animation bytecode (Actor.js) -----------------------------------
    def set_action(self, action: str) -> None:
        self.action = action
        self.pointer = 0

    def process_command(self) -> None:
        processing = True
        while processing:
            data = self.sequence[self.action][self.pointer]
            processing = self.commands.get(data["cmd"], self._cmd_noop)(data)
            self.pointer += 1

    def _cmd_noop(self, data=None) -> bool:
        return True

    def _cmd_frame(self, data) -> bool:
        self._set_frame(data["p1"])
        self._update_block_xy()
        return False

    def _set_frame(self, frame: int) -> None:
        self.frame = frame
        fd = self.framedef[frame]
        self.fdx = fd.get("fdx", 0)
        self.fdy = fd.get("fdy", 0)
        fcheck = int(fd.get("fcheck", "0x00"), 16)
        self.ffoot = fcheck & 0x1F
        self.food = (fcheck & 0x80) == 0x80
        self.fcheck = (fcheck & 0x40) == 0x40
        # the guard sprite set has no frame 11: keep the last pose that exists
        if self.atlas.has(f"guard-{frame}"):
            self.draw_frame = frame
        self._update_sword_frame()

    def _update_sword_frame(self) -> None:
        """Fighter.updateSwordFrame(): ``fsword`` indexes anims/sword.json."""
        fsword = self.framedef[self.frame].get("fsword")
        if fsword is None:
            # fighter.json gives the run frame 12 no blade at all: the original
            # has sword image 0 there, which general.json lacks (upstream bug),
            # so a walking guard would blink the blade off every cycle.
            self.char_sword = self.action in WALK_ACTIONS
            return
        spell = self.swordtab[fsword - 1]
        self.char_sword = True
        self.sword_frame = spell["id"]
        self.sword_dx = spell["dx"]
        self.sword_dy = spell["dy"]
        # general.json has no `sword0` (upstream bug): keep the previous blade
        if self.general.has(f"sword{self.sword_frame}"):
            self.draw_sword_frame = self.sword_frame

    def _cmd_goto(self, data) -> bool:
        self.action = data["p1"]
        self.pointer = data["p2"] - 1
        return True

    def _cmd_aboutface(self, data) -> bool:
        self.char_face *= -1
        self.scale_x *= -1
        return True

    def _cmd_chx(self, data) -> bool:
        self.char_x += data["p1"] * self.char_face
        return True

    def _cmd_chy(self, data) -> bool:
        self.char_y += data["p1"]
        return True

    def _cmd_setfall(self, data) -> bool:
        self.x_vel = data["p1"] * self.char_face
        self.y_vel = data["p2"]
        return True

    def _cmd_act(self, data) -> bool:
        self.action_code = data["p1"]
        if data["p1"] == 1:
            self.x_vel = 0
            self.y_vel = 0
        return True

    def _cmd_die(self, data) -> bool:
        self.alive = False
        self.show_splash = True
        self.sword_drawn = False
        return True

    def _update_block_xy(self) -> None:
        foot_x = self.char_x + self.fdx * self.char_face - self.ffoot * self.char_face
        foot_y = self.char_y + self.fdy
        self.char_block_x = convert_x_to_block_x(foot_x)
        self.char_block_y = convert_y_to_block_y(foot_y)
        # Recorded deviation: the guard stays in his room, where the reference
        # hands him over to `links.left`/`links.right` instead.
        if self.char_block_x < 0 or self.char_block_x > 9:
            self.char_block_x = min(9, max(0, self.char_block_x))
            self.char_x = convert_block_x_to_x(self.char_block_x)

    # ---- update loop (Fighter.updateActor) -------------------------------
    def update(self) -> None:
        self.update_behaviour()
        self.process_command()
        self.update_acceleration()
        self.update_velocity()
        self.check_fight()
        self.check_barrier()
        self.update_splash_position()

    def update_acceleration(self) -> None:
        if self.action_code == ACTION_FREE_FALL:
            self.y_vel += GRAVITY
            if self.y_vel > TOP_SPEED:
                self.y_vel = TOP_SPEED

    def update_velocity(self) -> None:
        self.char_x += self.x_vel
        self.char_y += self.y_vel

    def update_splash_position(self) -> None:
        self.splash_visible = self.show_splash
        self.show_splash = False

    # ---- behaviour -------------------------------------------------------
    def update_behaviour(self) -> None:
        """Fight the prince while they share a room, else patrol the platform."""
        if not self.alive:
            return
        opponent = self.opponent
        # Combat stays off until the prince is armed -- see AGENTS.md §10. The
        # reference lets a guard stab an unarmed opponent for their whole health,
        # which makes the walk to the sword lethal.
        if (opponent is None or not opponent.alive or opponent.room != self.room
                or not opponent.has_sword):
            if self.sword_drawn and self.action not in WALK_ACTIONS:
                self.sheathe()
                return
            self._patrol()
            return

        # Enemy.updateBehaviour()
        if self.refrac_timer > 0:
            self.refrac_timer -= 1
        if self.action in ("stabbed", "stabkill", "dropdead"):
            return

        distance = self.opponent_distance()
        if self.sword_drawn:
            if distance >= 35:
                self.opp_too_far(distance)
            elif distance < 12:
                self.opp_too_close(distance)
            else:
                self.opp_in_range(distance)
        elif self.can_see_opponent() > 0:
            self.engarde()

    def _patrol(self) -> None:
        """Walk until the next block is not walkable, then turn."""
        if self.action not in WALK_ACTIONS:
            self.set_action("stand")
            return
        if self.walkable(self.char_block_x + self.char_face):
            if self.action == "stand":
                self.set_action("startrun")
            return
        if self.walkable(self.char_block_x - self.char_face):
            self._cmd_aboutface(None)
        elif self.action != "stand":
            self.set_action("stand")

    def opp_too_far(self, distance: float) -> None:
        if self.refrac_timer != 0:
            return
        action = self.opponent.action
        if action == "running":
            if distance < 40:
                self.strike()
        elif action == "runjump":
            if distance < 50:
                self.strike()
        else:
            self.enemy_advance()

    def opp_too_close(self, distance: float) -> None:
        if self.char_face == self.opponent.char_face:
            self.retreat()
        else:
            self.advance()

    def opp_in_range(self, distance: float) -> None:
        if not self.opponent.sword_drawn:
            if self.refrac_timer == 0:
                if distance < 29:
                    self.strike()
                else:
                    self.advance()
        else:
            self.opp_in_range_armed(distance)

    def opp_in_range_armed(self, distance: float) -> None:
        if distance < 10 or distance >= 29:
            self.try_advance()
            return
        self.try_block()
        if self.refrac_timer == 0:
            if distance < 12:
                self.try_advance()
            else:
                self.try_strike()

    def enemy_advance(self) -> None:
        """Enemy.enemyAdvance(), but the room edge counts as unwalkable.

        The reference reads the raw next tiles, which `Level.getTileAt` resolves
        into the NEIGHBOURING room -- that is how a reference guard follows his
        opponent through a doorway. Here the guard stays in his room, so the
        patrol's own rule is reused: no tile outside blocks 0..9 is walkable.
        """
        if (self.walkable(self.char_block_x + self.char_face)
                or self.walkable(self.char_block_x + 2 * self.char_face)):
            self.advance()
        else:
            self.retreat()

    def try_advance(self) -> None:
        if self.advance_probability > random.randint(0, 254):
            self.advance()

    def try_block(self) -> None:
        """Enemy.tryBlock(): only the opponent's own block frames gate the roll."""
        opponent = self.opponent
        if not (opponent.frame_id(152, 153) or opponent.frame_id(162)
                or opponent.frame_id(2, 3) or opponent.frame_id(12)):
            return
        if self.block_probability > random.randint(0, 254):
            self.block()

    def try_strike(self) -> None:
        opponent = self.opponent
        if (opponent.frame_id(169) or opponent.frame_id(151)
                or opponent.frame_id(19) or opponent.frame_id(1)):
            return
        if self.frame_id(150):
            if self.restrike_probability > random.randint(0, 254):
                self.strike()
        elif self.strike_probability > random.randint(0, 254):
            self.strike()

    # ---- Fighter.checkFight ---------------------------------------------
    def check_fight(self) -> None:
        if self.opponent is None:
            return
        if self.blocked and self.action != "strike":
            self.retreat()
            self.process_command()
            self.blocked = False
            return

        distance = self.opponent_distance()
        if self.action == "engarde":
            if not self.opponent.alive:
                self.sheathe()
                self.opponent = None
            elif distance < -4:
                self.turnengarde()
                self.opponent.turnengarde()
        elif self.action == "strike":
            if self.opponent.action == "climbstairs":
                return
            if not self.frame_id(153, 154) and not self.frame_id(3, 4):
                return
            if self.opponent.frame_id(150) or self.opponent.frame_id(0):
                self.opponent.blocked = True
                self.set_action("blockedstrike")
                self.process_command()
                return
            if self.frame_id(154) or self.frame_id(4):
                min_hurt_distance = 12 if self.opponent.sword_drawn else 8
                if min_hurt_distance <= distance < 29:
                    self.opponent.stabbed()

    def check_barrier(self) -> None:
        """Fighter.checkBarrier(): a walking prince cannot pass a barrier."""
        if not self.sword_drawn:
            return
        block_x = convert_x_to_block_x(self.char_x - self.fdx * self.char_face)
        tile_next = self.level.get_tile_at(block_x - 1, self.char_block_y, self.room)
        if tile_next.is_barrier():
            self.char_x = convert_block_x_to_x(block_x + 1)
            self._update_block_xy()

    # ---- combat actions (Fighter.js) -------------------------------------
    def engarde(self) -> None:
        self.set_action("engarde")
        self.sword_drawn = True

    def turnengarde(self) -> None:
        self.set_action("turnengarde")

    def sheathe(self) -> None:
        self.set_action("resheathe")
        self.sword_drawn = False

    def advance(self) -> None:
        if self.frame_id(158) or self.frame_id(8) or self.frame_id(20, 21):
            self.set_action("advance")
            self.allow_advance = False

    def retreat(self) -> None:
        if self.frame_id(158) or self.frame_id(8) or self.frame_id(20, 21):
            self.set_action("retreat")
            self.allow_retreat = False

    def strike(self) -> None:
        if (self.frame_id(157, 158) or self.frame_id(165) or self.frame_id(7, 8)
                or self.frame_id(20, 21) or self.frame_id(15)):
            self.set_action("strike")
            self.allow_strike = False
        elif self.frame_id(150) or self.frame_id(0) or self.blocked:
            self.set_action("blocktostrike")
            self.allow_strike = False
            self.blocked = False

    def block(self) -> None:
        if (self.frame_id(8) or self.frame_id(20, 21) or self.frame_id(18)
                or self.frame_id(15)):
            if self.opponent_distance() >= 32:
                return self.retreat()
            if not self.opponent.frame_id(152) and not self.opponent.frame_id(2):
                return
            self.set_action("block")
        else:
            if not self.frame_id(17):
                return
            self.set_action("striketoblock")
        self.allow_block = False

    def stabbed(self) -> None:
        if self.health == 0:
            return
        self.char_y = convert_block_y_to_y(self.char_block_y)
        damage = 1 if self.sword_drawn else self.health
        self.hit(damage)
        self.set_action("stabkill" if self.health == 0 else "stabbed")
        sound.request(sound.GUARD_HURT)

    def hit(self, damage: int) -> None:
        self.health -= damage
        self.show_splash = True
        # Enemy listens for 'updatehealth' to reset its refractory timer; a
        # direct assignment is the same thing without the event bus.
        self.refrac_timer = REFRAC_TIMER[self.skill]

    def opponent_distance(self) -> float:
        if self.opponent.room != self.room:
            return 999
        distance = (self.opponent.char_x - self.char_x) * self.char_face
        if distance >= 0 and self.char_face != self.opponent.char_face:
            distance += 13
        return distance

    def can_see_opponent(self) -> int:
        if self.opponent is None:
            return 0
        if self.opponent.room != self.room:
            return 0
        if self.opponent.char_block_y != self.char_block_y:
            return 0
        return 1

    # ---- rendering -------------------------------------------------------
    def position(self) -> tuple[float, float]:
        tempx = self.char_x + self.fdx * self.char_face
        if (self.food and self.face_l()) or (not self.food and self.face_r()):
            tempx += 0.5
        return self.base_x + convert_x(tempx), self.base_y + self.char_y + self.fdy

    def _blit_actor(self, dst: pygame.Surface, img: pygame.Surface, x: float, y: float) -> None:
        """Origin (0,1), mirrored when the character faces right."""
        if self.scale_x < 0:
            dst.blit(pygame.transform.flip(img, True, False), img.get_rect(bottomright=(x, y)))
        else:
            dst.blit(img, img.get_rect(bottomleft=(x, y)))

    def draw(self, dst: pygame.Surface, cam_x: int, cam_y: int) -> None:
        x, y = self.position()
        self._blit_actor(dst, self.atlas.frame(f"guard-{self.draw_frame}"),
                         (x - cam_x) * self.atlas.scale, (y - cam_y) * self.atlas.scale)

    def draw_sword(self, dst: pygame.Surface, cam_x: int, cam_y: int) -> None:
        """Fighter.updateSwordPosition(): the blade is its own sprite."""
        if not self.char_sword:
            return
        x, y = self.position()
        x += self.sword_dx * self.char_face
        y += self.sword_dy
        self._blit_actor(dst, self.general.frame(f"sword{self.draw_sword_frame}"),
                         (x - cam_x) * self.general.scale, (y - cam_y) * self.general.scale)

    def draw_splash(self, dst: pygame.Surface, cam_x: int, cam_y: int) -> None:
        """Fighter.updateSplashPosition(): one tick of blood on a hit."""
        if not self.splash_visible or not self.general.has("guard-splash"):
            return
        x, y = self.position()
        img = self.general.frame("guard-splash")
        img = pygame.transform.flip(img, True, False) if self.scale_x < 0 else img
        dst.blit(img, img.get_rect(center=((x - 6 * self.char_face - cam_x) * self.general.scale,
                                           (y - 15 - cam_y) * self.general.scale)))
