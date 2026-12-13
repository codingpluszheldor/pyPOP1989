"""Prince of Persia (1989) -- the prince.

Port of the reference implementation (PrinceJS) ``actors/Actor.js``,
``actors/Fighter.js`` and ``actors/Kid.js``.

The original is animation-driven: every frame of ``anims/kid.json`` can carry
its own velocity (the ``SETFALL`` opcode) and action code (``ACT``), so jump
arcs and run speeds are data, not code. Gravity is applied only while the
action code is FREE_FALL; everything else moves by the velocities the
animation dictates.

Combat (``Fighter``) lives here too: the prince draws his sword when a living
opponent is within 90 units, then advances, retreats, blocks with UP and
strikes with SHIFT. As in the reference, the blade is not part of any character
sprite -- the current frame's ``fsword`` indexes ``anims/sword.json`` and the
blade is drawn from the shared ``general`` atlas.

Not ported (deferred, see AGENTS.md): potion types 3 (slow fall) and 4 (flip).
"""
from __future__ import annotations

import os

import pygame

from graphics import (
    ANIM_DIR, CHAR_UNITS, ROOM_HEIGHT, ROOM_WIDTH, Atlas, convert_block_x_to_x,
    convert_block_y_to_y, convert_x, convert_x_to_block_x, convert_y_to_block_y, load_json,
)
from level import (
    DROP_BUTTON, EXIT_LEFT, EXIT_RIGHT, FLOOR, GATE, LOOSE_BOARD, POTION, RAISE_BUTTON,
    SPACE, SPIKES, SWORD, TAPESTRY, WALL, Level,
)
import sound

GRAVITY = 3
TOP_SPEED = 33
MAX_GRAB_FALLING_SPEED = 32
MAX_LIVES = 10                     # the original's max_hitp_allowed

ACTION_DEAD = -1
ACTION_STAND = 0
ACTION_RUN_JUMP = 1
ACTION_HANG_CLIMB = 2
ACTION_IN_MIDAIR = 3
ACTION_FREE_FALL = 4
ACTION_BUMP = 5
ACTION_HANG_STRAIGHT = 6
ACTION_TURN = 7

CMD_FRAME = 0x00
CMD_GOTO = 0xFF
CMD_ABOUTFACE = 0xFE
CMD_CHX = 0xFB
CMD_CHY = 0xFA
CMD_TAP = 0xF2
CMD_NEXTLEVEL = 0xF1
CMD_EFFECT = 0xF3
CMD_JARD = 0xF4
CMD_JARU = 0xF5
CMD_DIE = 0xF6
CMD_IFWTLESS = 0xF7
CMD_SETFALL = 0xF8
CMD_ACT = 0xF9
CMD_DOWN = 0xFC
CMD_UP = 0xFD


class Input:
    """The four cursors plus shift; assigned from the keyboard or a script."""

    def __init__(self) -> None:
        self.left = self.right = self.up = self.down = self.shift = False

    def read(self, keys) -> None:
        self.left = keys[pygame.K_LEFT]
        self.right = keys[pygame.K_RIGHT]
        self.up = keys[pygame.K_UP]
        self.down = keys[pygame.K_DOWN]
        self.shift = keys[pygame.K_LSHIFT] or keys[pygame.K_RSHIFT]


class Prince:
    def __init__(self, level: Level, atlas: Atlas, general: Atlas, location: int,
                 direction: int, room: int, keys: Input, has_sword: bool = False,
                 health: int | None = None, max_health: int = 3) -> None:
        self.level = level
        self.atlas = atlas
        self.general = general
        self.keys = keys
        self.anim = load_json(os.path.join(ANIM_DIR, "kid.json"))
        self.sequence = self.anim["sequence"]
        # SDLoP's `impale` (seqtbl 51) is a single held pose followed by SEQ_DIE.
        # kid.json has no such sequence and mentions frame 177 nowhere, so it is
        # built here; the GOTO holds the pose the way `dropdead` holds its last.
        self.sequence["impale"] = [
            {"cmd": CMD_DIE},
            {"cmd": CMD_FRAME, "p1": 177},
            {"cmd": CMD_GOTO, "p1": "impale", "p2": 1},
        ]
        self.framedef = self.anim["framedef"]
        self.swordtab = load_json(os.path.join(ANIM_DIR, "sword.json"))["swordtab"]

        self.room = room
        self.char_face = direction
        self.scale_x = -direction
        self.char_block_x = location % 10
        self.char_block_y = location // 10
        self.char_x = convert_block_x_to_x(self.char_block_x)
        self.char_y = convert_block_y_to_y(self.char_block_y)
        self.base_x = level.rooms[room].x * ROOM_WIDTH
        self.base_y = level.rooms[room].y * ROOM_HEIGHT + 3

        self.x_vel = 0
        self.y_vel = 0
        self.action_code = ACTION_STAND
        self.frame = 0
        self.fdx = 0
        self.fdy = 0
        self.ffoot = 0
        self.food = False
        self.fcheck = False
        self.action = "stand"
        self.pointer = 0

        self.falling_blocks = 0
        self.pickup_sword = False
        self.pickup_potion = False
        self.drink_effect = 0
        self.allow_crawl = True
        self.special_land = False
        self.char_repeat = False
        self.display_suffix = ""

        self.has_sword = has_sword
        self.sword_drawn = False
        # carried in from the previous level (GameState); a fresh game is 3/3
        self.max_health = max_health
        self.health = max_health if health is None else health
        self.alive = True

        # ---- Fighter combat state ----------------------------------------
        self.opponent: Prince | None = None
        self.flee = False
        self.blocked = False
        self.show_splash = False
        self.splash_visible = False
        self.char_sword = False
        self.sword_frame = 0
        self.draw_sword_frame = 0
        self.sword_dx = 0
        self.sword_dy = 0
        self.allow_advance = True
        self.allow_retreat = True
        self.allow_block = True
        self.allow_strike = True

        self.listeners: dict[str, list] = {}

        self.commands = {CMD_FRAME: self._cmd_frame, CMD_GOTO: self._cmd_goto,
                         CMD_ABOUTFACE: self._cmd_aboutface, CMD_CHX: self._cmd_chx,
                         CMD_CHY: self._cmd_chy, CMD_TAP: self._cmd_tap,
                         CMD_NEXTLEVEL: self._cmd_nextlevel, CMD_EFFECT: self._cmd_effect,
                         CMD_JARD: self._cmd_jard, CMD_JARU: self._cmd_jaru,
                         CMD_DIE: self._cmd_die, CMD_IFWTLESS: self._cmd_noop,
                         CMD_SETFALL: self._cmd_setfall, CMD_ACT: self._cmd_act,
                         CMD_DOWN: self._cmd_down, CMD_UP: self._cmd_up}
        self.step_frames = sorted(int(key[4:]) for key in self.sequence
                                  if key.startswith("step") and key[4:].isdigit())
        self._set_frame(15)

    # ---- tiny event bus (Phaser's emit/on) -------------------------------
    def on(self, name: str, fn) -> None:
        self.listeners.setdefault(name, []).append(fn)

    def emit(self, name: str, *args) -> None:
        for fn in self.listeners.get(name, ()):
            fn(*args)

    # ---- input helpers ---------------------------------------------------
    def key_l(self) -> bool:
        return self.keys.left

    def key_r(self) -> bool:
        return self.keys.right

    def key_u(self) -> bool:
        return self.keys.up

    def key_d(self) -> bool:
        return self.keys.down

    def key_s(self) -> bool:
        return self.keys.shift

    def face_l(self) -> bool:
        return self.char_face == -1

    def face_r(self) -> bool:
        return self.char_face == 1

    def frame_id(self, start: int, end: int | None = None) -> bool:
        if end is None:
            return self.frame == start
        return start <= self.frame <= end

    # ---- animation bytecode ---------------------------------------------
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

    def _cmd_tap(self, data) -> bool:
        sound.request(sound.FOOTSTEP)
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
        self._update_sword_frame()

    def _update_sword_frame(self) -> None:
        """Fighter.updateSwordFrame(): ``fsword`` indexes anims/sword.json."""
        fsword = self.framedef[self.frame].get("fsword")
        self.char_sword = fsword is not None
        if fsword is None:
            return
        spell = self.swordtab[fsword - 1]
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
        self.emit("dead")
        self.alive = False
        self.sword_drawn = False
        self.show_splash = True
        return True

    def _cmd_up(self, data) -> bool:
        if self.char_block_y == 0:
            self.char_y += ROOM_HEIGHT
            self.base_y -= ROOM_HEIGHT
            self.char_block_y = 2
            self.room = self.level.rooms[self.room].links["up"]
            self.emit("changeroom", self.room)
        return True

    def _cmd_down(self, data) -> bool:
        down = self.level.rooms[self.room].links["down"]
        if self.char_block_y > 2 and down != -1:
            self.char_y -= ROOM_HEIGHT
            self.base_y += ROOM_HEIGHT
            self.char_block_y = 0
            self.room = down
            self.emit("changeroom", self.room)
        return True

    def _cmd_nextlevel(self, data) -> bool:
        self.emit("nextlevel")
        return True

    def _cmd_effect(self, data) -> bool:
        if self.action == "pickupsword":
            self.emit("flash", "sword")
            sound.play_music("10-victory-2")
        if self.action == "drinkpotion":
            self.emit("flash", "potion")
            sound.play_music("08-potion-1")
            self.apply_potion()
        return True

    def _cmd_jaru(self, data) -> bool:
        self.level.shake_floor(self.char_block_y - 1, self.room)
        tile = self.level.get_tile_at(self.char_block_x, self.char_block_y - 1, self.room)
        if tile.tile_type == LOOSE_BOARD:
            tile.shake(True)
        return True

    def _cmd_jard(self, data) -> bool:
        self.level.shake_floor(self.char_block_y, self.room)
        return True

    # ---- update loop (Kid.updateActor) ----------------------------------
    def update(self) -> None:
        self.update_behaviour()
        self.process_command()
        self.update_acceleration()
        self.update_velocity()
        self.check_fight()
        self.check_spikes()
        self.check_spiked()
        self.check_barrier()
        self.check_floor()
        self.check_room_change()
        self.update_splash_position()
        self.mask_and_crop()

    def update_acceleration(self) -> None:
        if self.action_code == ACTION_FREE_FALL:
            self.y_vel += GRAVITY
            if self.y_vel > TOP_SPEED:
                self.y_vel = TOP_SPEED

    def update_velocity(self) -> None:
        self.char_x += self.x_vel
        self.char_y += self.y_vel

    def _update_block_xy(self) -> None:
        foot_x = self.char_x + self.fdx * self.char_face - self.ffoot * self.char_face
        foot_y = self.char_y + self.fdy
        self.char_block_x = convert_x_to_block_x(foot_x)
        self.char_block_y = convert_y_to_block_y(foot_y)
        links = self.level.rooms[self.room].links
        if self.char_block_x < 0 and links["left"] != -1:
            self.char_x += CHAR_UNITS
            self.base_x -= ROOM_WIDTH
            self.char_block_x = 9
            self.room = links["left"]
        elif self.char_block_x > 9 and links["right"] != -1:
            self.char_x -= CHAR_UNITS
            self.base_x += ROOM_WIDTH
            self.char_block_x = 0
            self.room = links["right"]

    # ---- behaviour (Kid.updateBehaviour) --------------------------------
    def update_behaviour(self) -> None:
        if not self.key_l() and self.face_l():
            self.allow_crawl = self.allow_advance = True
        if not self.key_r() and self.face_r():
            self.allow_crawl = self.allow_advance = True
        if not self.key_l() and self.face_r():
            self.allow_retreat = True
        if not self.key_r() and self.face_l():
            self.allow_retreat = True
        if not self.key_u():
            self.allow_block = True
        if not self.key_s():
            self.allow_strike = True

        action = self.action
        if action == "stand":
            if not self.flee and self.can_engarde():
                return self.engarde()
            if self.flee and self.key_s() and self.can_engarde():
                return self.engarde()
            if self.key_l() and self.face_r():
                return self.turn()
            if self.key_r() and self.face_l():
                return self.turn()
            if self.key_l() and self.key_u() and self.face_l():
                return self.standjump()
            if self.key_r() and self.key_u() and self.face_r():
                return self.standjump()
            if self.key_l() and self.key_s() and self.face_l():
                return self.step()
            if self.key_r() and self.key_s() and self.face_r():
                return self.step()
            if self.key_l() and self.face_l():
                return self.startrun()
            if self.key_r() and self.face_r():
                return self.startrun()
            if self.key_u():
                return self.jump()
            if self.key_d():
                return self.stoop()
            if self.key_s():
                return self.try_pickup()
        elif action == "startrun":
            if self.key_u():
                return self.standjump()
        elif action == "running":
            if self.key_l() and self.face_r():
                return self.runturn()
            if self.key_r() and self.face_l():
                return self.runturn()
            if not self.key_l() and self.face_l():
                return self.runstop()
            if not self.key_r() and self.face_r():
                return self.runstop()
            if self.key_u():
                return self.runjump()
            if self.key_d():
                return self.rdiveroll()
        elif action == "turn":
            if self.key_l() and self.face_l() and self.frame_id(48):
                return self.turnrun()
            if self.key_r() and self.face_r() and self.frame_id(48):
                return self.turnrun()
        elif action == "stoop":
            if self.pickup_sword and self.frame_id(109):
                return self.got_sword()
            if self.pickup_potion and self.frame_id(109):
                return self.drink_potion()
            if not self.key_d() and self.frame_id(109):
                return self.standup()
            if self.key_l() and self.face_l() and self.allow_crawl:
                return self.crawl()
            if self.key_r() and self.face_r() and self.allow_crawl:
                return self.crawl()
        elif action in ("hang", "hangstraight"):
            # the original falls through from 'hang' into 'hangstraight'
            if action == "hang":
                tile = self.level.get_tile_at(self.char_block_x, self.char_block_y, self.room)
                if tile.tile_type == WALL:
                    self.set_action("hangstraight")
            if self.key_u():
                return self.climbup()
            if not self.key_s():
                return self.start_fall()
        elif action in ("jumpfall", "rjumpfall", "bumpfall", "freefall"):
            if self.key_s():
                return self.try_grab_edge()
        elif action == "engarde":
            if self.key_l() and self.face_l() and self.allow_advance:
                return self.advance()
            if self.key_r() and self.face_r() and self.allow_advance:
                return self.advance()
            if self.key_l() and self.face_r() and self.allow_retreat:
                return self.retreat()
            if self.key_r() and self.face_l() and self.allow_retreat:
                return self.retreat()
            if self.key_u() and self.allow_block:
                return self.block()
            if self.key_s() and self.allow_strike:
                return self.strike()
            if self.key_d():
                return self.fastsheathe()
        elif action in ("advance", "blockedstrike"):
            if self.key_u() and self.allow_block:
                return self.block()
        elif action in ("retreat", "strike", "block"):
            if self.key_s() and self.allow_strike:
                return self.strike()

    # ---- actions ---------------------------------------------------------
    def turn(self) -> None:
        if not self.has_sword or self.can_see_opponent() < 1 or self.opponent_distance() > 0:
            self.set_action("turn")
        else:
            self.set_action("turndraw")
            self.flee = False

    def standjump(self) -> None:
        self.set_action("standjump")

    def startrun(self) -> None:
        if self.near_barrier():
            return self.step()
        self.set_action("startrun")

    def runturn(self) -> None:
        self.set_action("runturn")

    def turnrun(self) -> None:
        if self.near_barrier():
            return self.step()
        self.set_action("turnrun")

    def runstop(self) -> None:
        if self.frame_id(7) or self.frame_id(11):
            self.set_action("runstop")

    def rdiveroll(self) -> None:
        self.set_action("rdiveroll")
        self.allow_crawl = False

    def standup(self) -> None:
        self.set_action("standup")
        self.allow_crawl = True

    def crawl(self) -> None:
        self.set_action("crawl")
        self.allow_crawl = False

    def runjump(self) -> None:
        xpos = self.char_x + 4 * self.char_face
        block = convert_x_to_block_x(xpos)
        tile_f = self.level.get_tile_at(block + self.char_face, self.char_block_y, self.room)
        dis = 0.0
        if tile_f.is_space() or tile_f.tile_type == SPIKES:
            dis = self._edge_dis(xpos) - 10
        else:
            tile_ff = self.level.get_tile_at(block + 2 * self.char_face,
                                             self.char_block_y, self.room)
            if tile_ff.is_space() or tile_ff.tile_type == SPIKES:
                dis = self._edge_dis(xpos) + 4
        if dis < -8 or dis > 1:
            return
        self.char_x += dis * self.char_face
        self.set_action("runjump")

    def _edge_dis(self, x: float) -> float:
        """Utils.distanceToEdgeFromX, with the facing adjustment runjump applies."""
        dis = x - convert_block_x_to_x(convert_x_to_block_x(x))
        return 13 - dis if self.face_r() else dis

    def jump(self) -> None:
        tile = self.level.get_tile_at(self.char_block_x, self.char_block_y, self.room)
        if tile.is_space():
            return
        if tile.is_exit_door():
            if tile.tile_type == EXIT_LEFT:
                tile = self.level.get_tile_at(self.char_block_x + 1, self.char_block_y, self.room)
            if tile.is_open():
                return self.climbstairs()

        cbx, cby, face = self.char_block_x, self.char_block_y, self.char_face
        tile_t = self.level.get_tile_at(cbx, cby - 1, self.room)
        tile_tf = self.level.get_tile_at(cbx + face, cby - 1, self.room)
        tile_tr = self.level.get_tile_at(cbx - face, cby - 1, self.room)
        tile_r = self.level.get_tile_at(cbx - face, cby, self.room)

        if tile_t.is_space() and tile_tf.is_walkable():
            return self.jumphanglong()
        if tile_t.is_walkable() and tile_tr.is_space() and tile_r.is_walkable():
            if self.face_l() and (convert_block_x_to_x(cbx + 1) - self.char_x) < 11:
                self.char_block_x += 1
                return self.jumphanglong()
            if self.face_r() and (self.char_x - convert_block_x_to_x(cbx)) < 9:
                self.char_block_x -= 1
                return self.jumphanglong()
            return self.jumpup()
        if tile_t.is_walkable() and tile_tr.is_space():
            if self.face_l() and (convert_block_x_to_x(cbx + 1) - self.char_x) < 11:
                return self.jumpbackhang()
            if self.face_r() and (self.char_x - convert_block_x_to_x(cbx)) < 9:
                return self.jumpbackhang()
            return self.jumpup()
        if tile_t.is_space():
            return self.highjump()
        self.jumpup()

    def jumpup(self) -> None:
        self.set_action("jumpup")

    def highjump(self) -> None:
        tile_tr = self.level.get_tile_at(self.char_block_x - self.char_face,
                                        self.char_block_y - 1, self.room)
        self.set_action("highjump")
        if self.face_l() and tile_tr.is_walkable():
            self.level.mask_tile(self.char_block_x + 1, self.char_block_y - 1, self.room)

    def jumphanglong(self) -> None:
        if self.face_l():
            self.char_x = convert_block_x_to_x(self.char_block_x) + 1
        else:
            self.char_x = convert_block_x_to_x(self.char_block_x) + 12
        self.set_action("jumphanglong")
        if self.face_r():
            self.level.mask_tile(self.char_block_x + 1, self.char_block_y - 1, self.room)

    def jumpbackhang(self) -> None:
        if self.face_l():
            self.char_x = convert_block_x_to_x(self.char_block_x) + 7
        else:
            self.char_x = convert_block_x_to_x(self.char_block_x) + 6
        self.set_action("jumpbackhang")
        if self.face_r():
            self.level.mask_tile(self.char_block_x, self.char_block_y - 1, self.room)

    def climbup(self) -> None:
        tile_t = self.level.get_tile_at(self.char_block_x, self.char_block_y - 1, self.room)
        if self.face_l() and tile_t.tile_type == GATE and not tile_t.can_cross(10):
            self.set_action("climbfail")
        else:
            self.set_action("climbup")
            if self.face_r():
                self.level.unmask_tile()

    def try_grab_edge(self) -> None:
        self._update_block_xy()
        if self.y_vel > MAX_GRAB_FALLING_SPEED:
            return
        limit = 8 + (3 if self.action == "stepfall" else 0)
        if self.distance_to_edge() > limit:
            return
        if self.action_code == ACTION_IN_MIDAIR and self.distance_to_top_floor() < -50:
            return
        if self.action_code == ACTION_FREE_FALL and self.distance_to_floor() <= -3:
            return
        cbx, cby, face = self.char_block_x, self.char_block_y, self.char_face
        tile_t = self.level.get_tile_at(cbx, cby - 1, self.room)
        tile_tf = self.level.get_tile_at(cbx + face, cby - 1, self.room)
        tile_tr = self.level.get_tile_at(cbx - face, cby - 1, self.room)
        if tile_tf.is_walkable() and tile_t.is_space():
            self.grab(cbx)
        elif tile_t.is_walkable() and tile_tr.is_space():
            self.grab(cbx - face)

    def grab(self, block_x: int) -> None:
        if self.face_l():
            self.char_x = convert_block_x_to_x(block_x) - 2
        else:
            self.char_x = convert_block_x_to_x(block_x + 1) + 2
        self.char_y = convert_block_y_to_y(self.char_block_y)
        self.x_vel = 0
        self.y_vel = 0
        self.falling_blocks = 0
        self._update_block_xy()
        self.set_action("hang")
        self.process_command()
        sound.request(sound.GRAB)

    def mask_and_crop(self) -> None:
        # when facing right the climbing frames 135..144 use their 'r' variant
        self.display_suffix = "r" if self.face_r() and 134 < self.frame < 145 else ""
        if self.face_r() and self.action[:4] == "hang":
            self.level.mask_tile(self.char_block_x, self.char_block_y - 1, self.room)
        if self.face_r() and self.action == "climbdown" and self.frame_id(91):
            self.level.mask_tile(self.char_block_x, self.char_block_y - 1, self.room)
        if self.frame_id(15):
            self.level.unmask_tile()

    def climbstairs(self) -> None:
        tile = self.level.get_tile_at(self.char_block_x, self.char_block_y, self.room)
        if tile.tile_type == EXIT_RIGHT:
            self.char_block_x -= 1
        else:
            tile = self.level.get_tile_at(self.char_block_x + 1, self.char_block_y, self.room)
        if self.face_r():
            self.char_face *= -1
            self.scale_x *= -1
        self.char_x = convert_block_x_to_x(self.char_block_x) + 3
        tile.mask()
        self.set_action("climbstairs")

    def stoop(self) -> None:
        tile_r = self.level.get_tile_at(self.char_block_x - self.char_face,
                                        self.char_block_y, self.room)
        if tile_r.tile_type == SPACE:
            offset = self.char_x - convert_block_x_to_x(self.char_block_x)
            if self.face_l() and offset > 4:
                return self.climbdown()
            if self.face_r() and offset < 9:
                return self.climbdown()
        self.set_action("stoop")

    def climbdown(self) -> None:
        tile = self.level.get_tile_at(self.char_block_x, self.char_block_y, self.room)
        if self.face_l() and tile.tile_type == GATE and not tile.can_cross(10):
            self.char_x = convert_block_x_to_x(self.char_block_x) + 3
            return
        offset = 6 if self.face_l() else 7
        self.char_x = convert_block_x_to_x(self.char_block_x) + offset
        self.set_action("climbdown")

    def step(self) -> None:
        px = 11
        tile = self.level.get_tile_at(self.char_block_x, self.char_block_y, self.room)
        tile_f = self.level.get_tile_at(self.char_block_x + self.char_face,
                                       self.char_block_y, self.room)
        if (self.near_barrier() or tile_f.tile_type in (SPACE, POTION, LOOSE_BOARD, SWORD)):
            px = int(self.distance_to_edge())
            if tile.tile_type in (GATE, TAPESTRY) and self.face_r():
                px -= 6
                if px <= 0:
                    return self.set_action("bump")
            elif tile_f.is_barrier():
                px -= 2
                if px <= 0:
                    return self.set_action("bump")
            elif px == 0 and tile_f.tile_type in (LOOSE_BOARD, SPACE):
                if self.char_repeat:
                    self.char_repeat = False
                    px = 11
                else:
                    self.char_repeat = True
                    return self.set_action("testfoot")
        if f"step{px}" not in self.sequence:
            px = min(self.step_frames, key=lambda value: abs(value - px))
        self.set_action(f"step{px}")

    def try_pickup(self) -> None:
        tile = self.level.get_tile_at(self.char_block_x, self.char_block_y, self.room)
        tile_f = self.level.get_tile_at(self.char_block_x + self.char_face,
                                       self.char_block_y, self.room)
        self.pickup_sword = tile.tile_type == SWORD or tile_f.tile_type == SWORD
        self.pickup_potion = tile.tile_type == POTION or tile_f.tile_type == POTION
        if not (self.pickup_potion or self.pickup_sword):
            return
        if self.face_r():
            if tile_f.tile_type in (POTION, SWORD):
                self.char_block_x += 1
            self.char_x = convert_block_x_to_x(self.char_block_x) + 1 * self.pickup_potion
        else:
            if tile.tile_type in (POTION, SWORD):
                self.char_block_x += 1
            self.char_x = convert_block_x_to_x(self.char_block_x) - 3
        self.set_action("stoop")
        self.allow_crawl = False

    def got_sword(self) -> None:
        self.set_action("pickupsword")
        self.pickup_sword = False
        self.allow_crawl = True
        self.level.remove_object(self.char_block_x + self.char_face, self.char_block_y, self.room)
        self.has_sword = True

    def drink_potion(self) -> None:
        tile = self.level.get_tile_at(self.char_block_x + self.char_face,
                                      self.char_block_y, self.room)
        self.drink_effect = tile.potion_type if tile.tile_type == POTION else 0
        self.set_action("drinkpotion")
        self.pickup_potion = False
        self.allow_crawl = True
        self.level.remove_object(self.char_block_x + self.char_face, self.char_block_y, self.room)

    # ---- health (the EFFECT command fires mid-animation) ------------------
    def apply_potion(self) -> None:
        """SDLPoP do_pickup(): 1 heal, 2 life, 5 hurt, 6 open; the rest heal."""
        if self.drink_effect == 2:
            self.add_live()
        elif self.drink_effect == 5:
            self.hit(1)
        elif self.drink_effect != 6:            # 3 feather / 4 flip: not ported
            self.recover_live()

    def recover_live(self) -> None:
        if self.health < self.max_health:
            self.health += 1
            self.emit("updatehealth")

    def add_live(self) -> None:
        """add_life(): one more maximum life, and set_health_life() tops it up."""
        if self.max_health >= MAX_LIVES:
            return
        self.max_health += 1
        self.health = self.max_health
        self.emit("updatehealth")

    # ---- combat (Fighter.js / the Kid half) ------------------------------
    def can_engarde(self) -> bool:
        return (self.has_sword and self.opponent is not None and self.opponent.alive
                and self.opponent_distance() < 90)

    def engarde(self) -> None:
        self.set_action("engarde")
        self.sword_drawn = True
        self.flee = False
        sound.request(sound.DRAW_SWORD)

    def sheathe(self) -> None:
        self.set_action("resheathe")
        self.sword_drawn = False
        sound.request(sound.DRAW_SWORD)

    def fastsheathe(self) -> None:
        self.flee = True
        self.set_action("fastsheathe")
        self.sword_drawn = False
        if self.opponent is not None:
            self.opponent.refrac_timer = 9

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
        """Kid.block(): the prince's own frames, not the shared Fighter ones."""
        if self.frame_id(158) or self.frame_id(165):
            if self.opponent is not None and self.opponent.frame_id(18):
                return
            self.set_action("block")
            if self.opponent is not None and self.opponent.frame_id(3):
                self.process_command()
        else:
            if not self.frame_id(167):
                return
            self.set_action("striketoblock")
        self.allow_block = False

    def turnengarde(self) -> None:
        self.set_action("turnengarde")

    def stabbed(self) -> None:
        if self.health == 0:
            return
        self.char_y = convert_block_y_to_y(self.char_block_y)
        damage = 1 if self.sword_drawn else self.health
        self.hit(damage)
        self.set_action("stabkill" if self.health == 0 else "stabbed")
        sound.request(sound.KID_HURT)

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
                sound.request(sound.SWORD_VS_SWORD)
                return
            sound.request(sound.SWORD_MOVING)
            if self.frame_id(154) or self.frame_id(4):
                min_hurt_distance = 12 if self.opponent.sword_drawn else 8
                if min_hurt_distance <= distance < 29:
                    self.opponent.stabbed()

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

    # ---- collisions ------------------------------------------------------
    @property
    def height(self) -> int:
        """Native height of the current frame (Phaser's sprite height)."""
        return self.atlas.frames[f"kid-{self.frame}"]["frame"]["h"]

    def get_char_bounds(self) -> pygame.Rect:
        fr = self.atlas.frames[f"kid-{self.frame}"]["frame"]
        width, height = fr["w"], fr["h"]
        x = convert_x(self.char_x + self.fdx * self.char_face)
        y = self.char_y + self.fdy - height
        if self.face_r():
            x -= width
        if (self.food and self.face_l()) or (not self.food and self.face_r()):
            x += 1
        return pygame.Rect(x, y, width, height)

    def in_current_room(self) -> bool:
        return self.level.get_room_bounds(self.room).colliderect(self.get_char_bounds())

    def near_barrier(self) -> bool:
        tile = self.level.get_tile_at(self.char_block_x, self.char_block_y, self.room)
        tile_f = self.level.get_tile_at(self.char_block_x + self.char_face,
                                       self.char_block_y, self.room)
        return (tile_f.tile_type == WALL
                or (tile_f.tile_type == GATE and self.face_l() and not tile_f.can_cross(self.height))
                or (tile.tile_type == GATE and self.face_r() and not tile.can_cross(self.height)))

    def check_barrier(self) -> None:
        if self.action in ("jumphanglong", "climbup", "climbdown", "climbfail", "turn"):
            return
        if self.action[:4] == "step" or self.action[:4] == "hang":
            return
        self._fighter_check_barrier()
        tile_t = self.level.get_tile_at(self.char_block_x, self.char_block_y - 1, self.room)
        if self.action == "freefall" and tile_t.tile_type == WALL:
            if self.face_l():
                self.char_x = convert_block_x_to_x(self.char_block_x + 1) - 1
            else:
                self.char_x = convert_block_x_to_x(self.char_block_x)
            self._update_block_xy()
            self.bump()
            return

        tile = self.level.get_tile_at(self.char_block_x, self.char_block_y, self.room)
        if self.face_r() and tile.is_barrier():
            if tile.get_bounds().colliderect(self.get_char_bounds()):
                self.char_x = convert_block_x_to_x(self.char_block_x) + 10
                self._update_block_xy()
                self.bump()
            return

        block_x = convert_x_to_block_x(self.char_x + self.fdx * self.char_face)
        tile_next = self.level.get_tile_at(block_x, self.char_block_y, self.room)
        if not tile_next.is_barrier():
            return
        if tile_next.tile_type == WALL:
            if self.action == "stand":
                return
            if self.face_l():
                self.char_x = convert_block_x_to_x(block_x + 1) - 1
            else:
                self.char_x = convert_block_x_to_x(block_x)
            self._update_block_xy()
            self.bump()
        elif tile_next.tile_type == GATE:
            if self.face_l() and tile_next.get_bounds().colliderect(self.get_char_bounds()):
                if self.action == "stand" and tile.tile_type == GATE:
                    self.char_x = convert_block_x_to_x(self.char_block_x) + 3
                    self._update_block_xy()
                else:
                    self.char_x = convert_block_x_to_x(block_x + 1) - 1
                    self._update_block_xy()
                    self.bump()

    def _fighter_check_barrier(self) -> None:
        """Fighter.checkBarrier(): a drawn sword cannot be pushed into a barrier."""
        if not self.sword_drawn:
            return
        block_x = convert_x_to_block_x(self.char_x - self.fdx * self.char_face)
        tile_next = self.level.get_tile_at(block_x - 1, self.char_block_y, self.room)
        if tile_next.is_barrier():
            self.char_x = convert_block_x_to_x(block_x + 1)
            self._update_block_xy()

    def bump(self) -> None:
        tile = self.level.get_tile_at(self.char_block_x, self.char_block_y, self.room)
        if tile.is_space():
            self.char_x -= 2 * self.char_face
            self.bump_fall()
            return
        if self.distance_to_floor() >= 5:
            self.bump_fall()
            return
        sound.request(sound.BUMPED)
        if self.frame_id(24, 25) or self.frame_id(40, 42) or self.frame_id(102, 106):
            self.char_x -= 5 * self.char_face
            self.falling_blocks = 0
            self.land()
        else:
            self.set_action("bump")
            self.process_command()

    def bump_fall(self) -> None:
        if self.action_code == ACTION_FREE_FALL:
            self.char_x -= self.char_face
            self.x_vel = 0
        else:
            self.char_x -= 2 * self.char_face
            self.set_action("bumpfall")
            self.process_command()

    def check_spikes(self) -> None:
        if self.distance_to_edge() < 5:
            self.try_spikes(self.char_block_x + self.char_face, self.char_block_y)
        self.try_spikes(self.char_block_x, self.char_block_y)

    def check_spiked(self) -> None:
        """check_spiked() (SDLPoP seg006.c): the spikes kill, but only on the
        frames the original allows -- 7..14 (running) and 34..39 (the start of a
        run jump) while they are rising, and the two landing frames 26 and 43
        whenever they are up."""
        if not self.alive:
            return
        tile = self.level.get_tile_at(self.char_block_x, self.char_block_y, self.room)
        if tile.tile_type != SPIKES:
            return
        harmful = tile.harmful
        if harmful >= 2 and (self.frame_id(7, 14) or self.frame_id(34, 39)):
            self.spiked()
        elif harmful != 0 and (self.frame_id(26) or self.frame_id(43)):
            self.spiked()

    def spiked(self) -> None:
        """spiked() (SDLPoP seg005.c): the spikes impale the prince -- an instant
        death (take_hp(100)) held on the impale pose."""
        sound.request(sound.SPIKED)
        self.set_action("impale")
        self.hit(self.health)
        self.process_command()

    def try_spikes(self, x: int, y: int) -> None:
        while y < 3:
            tile = self.level.get_tile_at(x, y, self.room)
            if tile.tile_type == SPIKES:
                tile.raise_()
            if tile.tile_type != SPACE:
                return
            y += 1

    def check_floor(self) -> None:
        code = self.action_code
        if code in (ACTION_STAND, ACTION_RUN_JUMP, ACTION_BUMP, ACTION_TURN):
            if self.action in ("hang", "hangstraight") or \
                    (self.action == "climbup" and self.frame_id(135, 140)) or \
                    (self.action == "climbdown" and (self.frame_id(136) or self.frame_id(91))):
                tile = self.level.get_tile_at(self.char_block_x, self.char_block_y - 1, self.room)
                if tile.is_button():
                    tile.push()
            if self.fcheck:
                tile = self.level.get_tile_at(self.char_block_x, self.char_block_y, self.room)
                if tile.tile_type == SPACE:
                    if code == ACTION_BUMP or self.action in ("climbup", "climbdown"):
                        return
                    self.start_fall()
                elif tile.tile_type == LOOSE_BOARD:
                    tile.shake(True)
                elif tile.tile_type in (RAISE_BUTTON, DROP_BUTTON):
                    tile.push()
                elif tile.tile_type == SPIKES:
                    tile.raise_()
            # deliberate fallthrough in the original: the hang button check
            tile = self.level.get_tile_at(self.char_block_x, self.char_block_y - 1, self.room)
            if tile.is_button() and (self.frame_id(80) or self.action == "hang"):
                tile.push()
        elif code in (ACTION_IN_MIDAIR, ACTION_FREE_FALL):
            if self.char_y > convert_block_y_to_y(self.char_block_y):
                tile = self.level.get_tile_at(self.char_block_x, self.char_block_y, self.room)
                if tile.is_walkable():
                    self.land()
                else:
                    self.falling_blocks += 1

    def check_room_change(self) -> None:
        if not self.in_current_room() and self.face_r():
            room = self.room
            if self.char_block_x == 9:
                room = self.level.rooms[self.room].links["right"]
            self.emit("changeroom", room)
        foot_x = self.char_x + self.fdx * self.char_face
        if convert_x_to_block_x(foot_x) == 8 and self.face_l():
            self.emit("changeroom", self.room)
        if self.char_y > 192:
            down = self.level.rooms[self.room].links["down"]
            if down != -1:
                self.char_y -= 192
                self.base_y += ROOM_HEIGHT
                self.room = down
                self.emit("changeroom", self.room)

    def start_fall(self) -> None:
        self.falling_blocks = 0
        if self.action[:4] == "hang":
            block_x = self.char_block_x
            if self.action == "hangstraight":
                block_x -= self.char_face
            tile = self.level.get_tile_at(block_x, self.char_block_y, self.room)
            if tile.tile_type != SPACE:
                tile = self.level.get_tile_at(self.char_block_x, self.char_block_y, self.room)
                if tile.tile_type == WALL:
                    self.char_x -= 7 * self.char_face
                self.set_action("hangdrop")
            else:
                self.set_action("hangfall")
                self.process_command()
            return
        action = "stepfall"
        if self.frame_id(44):
            action = "rjumpfall"
        if self.frame_id(26):
            action = "jumpfall"
        if self.frame_id(13):
            action = "stepfall2"
        if self.face_l():
            self.level.mask_tile(self.char_block_x + 1, self.char_block_y, self.room)
        self.set_action(action)
        self.process_command()

    def land(self) -> None:
        self.char_y = convert_block_y_to_y(self.char_block_y)
        self.x_vel = 0
        self.y_vel = 0
        # SDLoP lands onto spikes through spiked(), not through the normal landing
        tile = self.level.get_tile_at(self.char_block_x, self.char_block_y, self.room)
        if tile.tile_type == SPIKES and tile.harmful != 0:
            return self.spiked()
        if self.falling_blocks < 2:
            if self.special_land:
                self.set_action("medland")
                self.special_land = False
                sound.play_music("06-danger")
            else:
                self.set_action("softland")
                sound.request(sound.SOFT_LAND)
        elif self.falling_blocks == 2:
            self.set_action("medland")
            sound.request(sound.MEDIUM_LAND)
            self.hit(1)
        else:
            self.set_action("dropdead")
            # SDLPoP plays this on the fatal landing (seg005.c); PrinceJS omits it
            sound.request(sound.FELL_TO_DEATH)
            self.hit(self.health)
        self.process_command()

    def hit(self, damage: int) -> None:
        self.health -= damage
        self.show_splash = True
        self.emit("updatehealth")

    def update_splash_position(self) -> None:
        """Fighter.updateSplashPosition(): the splash shows for one tick."""
        self.splash_visible = self.show_splash
        self.show_splash = False

    def distance_to_edge(self) -> float:
        if self.face_r():
            return (convert_block_x_to_x(self.char_block_x + 1) - 1 - self.char_x
                    - self.fdx + self.ffoot)
        return self.char_x + self.fdx + self.ffoot - convert_block_x_to_x(self.char_block_x)

    def distance_to_floor(self) -> float:
        return convert_block_y_to_y(self.char_block_y) - self.char_y - self.fdy

    def distance_to_top_floor(self) -> float:
        return convert_block_y_to_y(self.char_block_y - 1) - self.char_y - self.fdy

    # ---- rendering -------------------------------------------------------
    def position(self) -> tuple[int, int]:
        tempx = self.char_x + self.fdx * self.char_face
        if (self.food and self.face_l()) or (not self.food and self.face_r()):
            tempx += 0.5
        return self.base_x + convert_x(tempx), self.base_y + self.char_y + self.fdy

    def draw(self, dst: pygame.Surface, cam_x: int, cam_y: int) -> None:
        img = self.atlas.frame(f"kid-{self.frame}{self.display_suffix}")
        x, y = self.position()
        x = (x - cam_x) * self.atlas.scale
        y = (y - cam_y) * self.atlas.scale
        if self.scale_x < 0:
            dst.blit(pygame.transform.flip(img, True, False), img.get_rect(bottomright=(x, y)))
        else:
            dst.blit(img, img.get_rect(bottomleft=(x, y)))

    def _blit_blade(self, dst: pygame.Surface, name: str, x: float, y: float) -> None:
        """The blade shares the actor's origin (0,1) and mirrors with the face."""
        img = self.general.frame(name)
        if self.scale_x < 0:
            dst.blit(pygame.transform.flip(img, True, False), img.get_rect(bottomright=(x, y)))
        else:
            dst.blit(img, img.get_rect(bottomleft=(x, y)))

    def draw_sword(self, dst: pygame.Surface, cam_x: int, cam_y: int) -> None:
        """Fighter.updateSwordPosition(): the blade is its own sprite (depth 21)."""
        if not self.char_sword:
            return
        x, y = self.position()
        x += self.sword_dx * self.char_face
        y += self.sword_dy
        self._blit_blade(dst, f"sword{self.draw_sword_frame}",
                         (x - cam_x) * self.general.scale, (y - cam_y) * self.general.scale)

    def draw_splash(self, dst: pygame.Surface, cam_x: int, cam_y: int) -> None:
        if not self.splash_visible:
            return
        x, y = self.position()
        img = self.general.frame("kid-splash")
        if self.scale_x < 0:
            img = pygame.transform.flip(img, True, False)
        dst.blit(img, img.get_rect(center=((x - 6 * self.char_face - cam_x) * self.general.scale,
                                           (y - 15 - cam_y) * self.general.scale)))

