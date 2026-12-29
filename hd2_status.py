"""Helldivers 2 Discord status, read from the screen.

It takes a picture of the Helldivers 2 window while that window is in front,
reads the text and updates your Discord status. It does not open the game's
process, read its memory or change its files. Pictures are never saved.
"""
import ctypes
import gc
import io
import json
import logging
import os
import queue
import re
import struct
import sys
import threading
import time
import tkinter as tk
import uuid
import webbrowser
from ctypes import wintypes
from pathlib import Path
from tkinter import font as tkfont
from tkinter import ttk

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from detect import (DIFFICULTIES, FACTIONS, LOST, MISSION, SHIP, WON, Detector,
                    count_cards, key, merge, pictures, read_enemy, read_hud, read_level,
                    read_level_line, read_map,
                    read_objectives, read_ship_name, status_text)

from texts import LANGUAGES, guess_language

HOME = Path(__file__).resolve().parent.parent      # the folder with the .exe in it
CONFIG = HOME / "config.json"
# The Discord application with the title and pictures, used when nobody filled in their own.
# It is not a secret (Discord gets it with every status), so this only keeps it out of sight.
BUILT_IN_ID = str(0x1607388b39c02088)
DEFAULTS = {
    "discord_app_id": "",               # empty: the built-in one
    "window_title": "HELLDIVERS 2",
    "seconds_between_scans": 6,
    "seconds_between_scans_in_mission": 15,
    "scan_hotkey": "Ctrl+F8",
    "squad_hotkey": "Ctrl+F9",
    "show_time_left": True,
    "show_ship_name": True,
    "show_score": True,
    "show_lines": True,
    "ship_name": "",
    "status_language": "auto",          # or a code from texts.py, such as "de"
    "found_language": "en",
    "levels": {},                       # what the game calls the difficulties, by language
}
FIELDS = ["planet", "faction", "mission", "difficulty", "place", "squad"]
SQUAD = ["1", "2", "3", "4"]
log = logging.getLogger("hd2")


def load_config():
    cfg = dict(DEFAULTS)
    try:
        saved = json.loads(CONFIG.read_text(encoding="utf-8"))
        for name, value in saved.items():
            # Someone may have edited the file. A value of the wrong kind is left out.
            kind = type(DEFAULTS.get(name, value))
            if isinstance(value, (int, float) if kind is int else kind):
                cfg[name] = value
        cfg["levels"] = {k: v for k, v in cfg["levels"].items() if isinstance(v, dict)}
    except FileNotFoundError:
        pass
    except (ValueError, AttributeError):
        log.warning("config.json is damaged, using defaults")
    for name in ("scan_hotkey", "squad_hotkey"):
        old = cfg.pop(name + "_ctrl_plus", None)            # how versions before 1.3 kept it
        if old and cfg[name] == DEFAULTS[name]:
            cfg[name] = f"Ctrl+{old}".replace("+f", "+F")
        if cfg[name] and hotkey_problem(str(cfg[name])):
            cfg[name] = DEFAULTS[name]
    if cfg["found_language"] not in LANGUAGES:
        cfg["found_language"] = "en"
    if cfg["discord_app_id"].strip() == BUILT_IN_ID:        # versions before 1.6 wrote it down
        cfg["discord_app_id"] = ""
        try:
            save_config(cfg)
        except OSError:
            log.warning("could not save the settings", exc_info=True)
    return cfg


def save_config(cfg):
    CONFIG.write_text(json.dumps(cfg, indent=2), encoding="utf-8")


# ---------- Windows helpers: window title and position only ----------

class Windows:
    def __init__(self, title):
        self.u = ctypes.WinDLL("user32", use_last_error=True)
        self.u.GetForegroundWindow.restype = wintypes.HWND
        for f in ("GetWindowTextW", "GetClientRect", "ClientToScreen", "IsWindowVisible"):
            getattr(self.u, f).argtypes = {
                "GetWindowTextW": [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int],
                "GetClientRect": [wintypes.HWND, ctypes.POINTER(wintypes.RECT)],
                "ClientToScreen": [wintypes.HWND, ctypes.POINTER(wintypes.POINT)],
                "IsWindowVisible": [wintypes.HWND]}[f]
        self.title = self.clean(title)

    @staticmethod
    def clean(text):
        return re.sub(r"[^A-Z0-9 ]", "", text.upper()).strip()

    def is_game(self, hwnd):
        buf = ctypes.create_unicode_buffer(256)
        self.u.GetWindowTextW(hwnd, buf, 256)
        return self.clean(buf.value) == self.title

    def running(self):
        hit = []
        proto = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

        def check(hwnd, _):
            if self.u.IsWindowVisible(hwnd) and self.is_game(hwnd):
                hit.append(hwnd)
                return False
            return True
        self.u.EnumWindows(proto(check), 0)
        return bool(hit)

    def game_area(self):
        """Screen area of the game if it is the window in front, else None."""
        hwnd = self.u.GetForegroundWindow()
        if not hwnd or not self.is_game(hwnd):
            return None
        rect, origin = wintypes.RECT(), wintypes.POINT(0, 0)
        self.u.GetClientRect(hwnd, ctypes.byref(rect))
        self.u.ClientToScreen(hwnd, ctypes.byref(origin))
        if rect.right < 200 or rect.bottom < 200:
            return None
        return {"left": origin.x, "top": origin.y, "width": rect.right, "height": rect.bottom}


MODIFIERS = {"Alt": 1, "Ctrl": 2, "Shift": 4}
KEYS = {**{f"F{n}": 0x6F + n for n in range(1, 25)},
        **{c: ord(c) for c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"},
        **{f"Num{n}": 0x60 + n for n in range(10)},
        "Insert": 0x2D, "Home": 0x24, "End": 0x23, "PageUp": 0x21, "PageDown": 0x22, "Pause": 0x13}
KEY_NAMES = {code: name for name, code in KEYS.items()}


def parse_hotkey(text):
    """"Ctrl+Shift+F8" -> (modifiers, key code). None if it can't be used."""
    *mods, name = text.split("+")
    if name not in KEYS or any(m not in MODIFIERS for m in mods):
        return None
    return sum(MODIFIERS[m] for m in set(mods)), KEYS[name]


def hotkey_problem(text):
    """Why this combination is a bad idea, or an empty text. Windows takes the key away
    from every other program, the game too, so plain letters are out."""
    parsed = parse_hotkey(text)
    if not parsed:
        return "that key can't be used"
    mods, code = parsed
    if not mods & 3 and not KEY_NAMES[code].startswith("F"):
        return "use Ctrl or Alt together with that key"
    if text in ("Alt+F4", "F12"):
        return "Windows needs that one itself"
    return ""


class Hotkeys(threading.Thread):
    """Global keys through the normal Windows hotkey feature."""

    def __init__(self, actions, tell):
        super().__init__(daemon=True)
        self.actions, self.tell = actions, tell         # name -> function, name -> message
        self.wanted = {}
        self.thread_id = None
        self.ready = threading.Event()

    def use(self, keys):
        """keys: name -> "Ctrl+F8", or an empty text for no key."""
        self.wanted = dict(keys)
        if self.ready.wait(2):
            ctypes.WinDLL("user32").PostThreadMessageW(self.thread_id, 0x8001, 0, 0)

    def run(self):
        u = ctypes.WinDLL("user32", use_last_error=True)
        self.thread_id = ctypes.WinDLL("kernel32").GetCurrentThreadId()
        msg = wintypes.MSG()
        u.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)     # makes the message queue
        self.ready.set()
        active = {}
        while u.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == 0x0312 and msg.wParam in active:
                self.actions[active[msg.wParam]]()
            elif msg.message == 0x8001:
                for number in active:
                    u.UnregisterHotKey(None, number)
                active = {}
                for number, (name, text) in enumerate(self.wanted.items(), 1):
                    parsed = parse_hotkey(text)
                    if not parsed:
                        continue
                    if u.RegisterHotKey(None, number, parsed[0] | 0x4000, parsed[1]):
                        active[number] = name
                    else:
                        log.warning("%s is used by another program", text)
                        self.tell("scan", f"{text} could not be used, another program has it")


# ---------- reading the screen ----------

def load_reader():
    from ocr import Reader          # slow to load, so only once the game runs
    return Reader(HOME / "models")


# ---------- Discord ----------

class DiscordError(Exception):
    """Carries a message that makes sense in the window."""


class DiscordPipe:
    """Talks to the Discord desktop app through its local pipe."""

    def __init__(self, app_id):
        self.fd = self.open()
        try:
            self.send(0, {"v": 1, "client_id": app_id})
            op, reply = self.receive()
            if op == 2 or reply.get("evt") != "READY":
                log.warning("Discord refused the connection: %s", reply)
                raise DiscordError(f"Discord said: {reply.get('message') or reply}")
        except BaseException:
            self.close()
            raise

    @staticmethod
    def open():
        problem = None
        for n in range(10):                       # more than one if several Discords run
            try:
                return os.open(rf"\\.\pipe\discord-ipc-{n}", os.O_RDWR | getattr(os, "O_BINARY", 0))
            except FileNotFoundError:
                continue
            except OSError as e:
                log.info("pipe %d: %r", n, e)
                problem = e
        if isinstance(problem, PermissionError):
            raise DiscordError("Windows blocked the connection. Restart Discord normally, "
                               "not as administrator.")
        if problem:
            raise DiscordError(f"could not reach Discord ({problem.strerror})")
        raise DiscordError("the Discord desktop app was not found. Discord in a browser "
                           "does not work.")

    def send(self, op, payload):
        data = json.dumps(payload).encode()
        data = struct.pack("<II", op, len(data)) + data
        while data:
            data = data[os.write(self.fd, data):]

    def read(self, size):
        data = b""
        while len(data) < size:
            part = os.read(self.fd, size - len(data))
            if not part:
                raise OSError("Discord closed the connection")
            data += part
        return data

    def receive(self):
        while True:
            op, size = struct.unpack("<II", self.read(8))
            payload = json.loads(self.read(size))
            if op != 3:
                return op, payload
            self.send(4, payload)                 # answer a ping

    def activity(self, activity):
        nonce = str(uuid.uuid4())
        self.send(1, {"cmd": "SET_ACTIVITY", "nonce": nonce,
                      "args": {"pid": os.getpid(), "activity": activity}})
        while True:
            op, reply = self.receive()
            if op == 2:
                raise OSError(f"Discord closed the connection: {reply}")
            if reply.get("nonce") == nonce:
                if reply.get("evt") == "ERROR":
                    raise DiscordError(f"Discord said: {reply['data'].get('message')}")
                return

    def close(self):
        try:
            os.close(self.fd)
        except OSError:
            pass


class Discord:
    def __init__(self, connect=DiscordPipe):
        self.connect = connect
        self.pipe = None
        self.app_id = None
        self.shown = None
        self.sent_at = 0.0
        self.retry_at = 0.0
        self.problem = ""

    def close(self):
        if self.pipe:
            try:
                self.pipe.activity(None)
            except (OSError, DiscordError, ValueError) as e:
                log.info("clearing the status: %r", e)
            self.pipe.close()
        self.pipe = self.shown = None

    def failed(self, e):
        log.info("Discord: %r", e)
        if self.pipe:
            self.pipe.close()
        self.pipe = self.shown = None
        self.retry_at = time.monotonic() + 10
        self.problem = str(e) if isinstance(e, DiscordError) else f"lost connection ({e})"
        return self.problem

    def show(self, app_id, text, pics, times):
        """Returns a short message for the window."""
        if not app_id:
            return "add your Discord application ID"
        if app_id != self.app_id:
            self.close()
            self.app_id, self.retry_at = app_id, 0
        now = time.monotonic()
        try:
            if self.pipe is None:
                if now < self.retry_at:
                    return self.problem
                self.pipe = self.connect(app_id)
                log.info("connected to Discord")
            if (text, pics, times) == self.shown:
                return "connected"
            if self.sent_at and now - self.sent_at < 15:      # Discord limits how often
                return "connected, updating soon"
            self.pipe.activity({
                "details": text[0], "state": text[1], "timestamps": times,
                "assets": {"large_image": pics[0], "large_text": pics[1],
                           "small_image": pics[2], "small_text": pics[3]}})
            self.shown, self.sent_at = (text, pics, times), now
            return "connected"
        except (OSError, DiscordError, ValueError) as e:
            return self.failed(e)


# ---------- background worker ----------

class Worker(threading.Thread):
    def __init__(self, cfg, detector, windows, reader_class=load_reader, grab=None):
        super().__init__(daemon=True)
        self.cfg, self.detector, self.windows = cfg, detector, windows
        self.reader_class, self.grab = reader_class, grab
        self.lock = threading.Lock()
        self.info = dict.fromkeys(FIELDS, "")
        self.info.update(place=SHIP, squad="1")
        self.auto = True
        self.scan_now = threading.Event()
        self.stopping = threading.Event()
        self.messages = queue.Queue()
        self.told = {}
        self.last_lines = []
        self.fewer = 0
        self.quick = False
        self.ship_skips, self.skip_on_ship = 0, 7
        # Things that are shown but have no field of their own in the window list.
        self.extra = {"ship": cfg["ship_name"], "won": 0, "lost": 0, "streak": 0,
                      "end": None, "start": None, "number": 0,
                      "found_language": cfg["found_language"], "levels": cfg["levels"]}
        self.between = True                 # not in a mission, so the next one is new
        self.maybe_end = None               # a timer reading still to be confirmed
        self.maybe_ship = self.maybe_language = ""
        self.in_mission_at = None           # when the mission display was last seen
        self.level_known = False            # difficulty read during this mission
        self.maybe_level = self.maybe_mission = ""
        self.after_mission = []
        self.enemy_known = False            # enemy icon read during this mission
        self.maybe_enemy = ""
        self.planet_seen = self.ship_changed = 0.0      # when each was last read as new
        self.check_ship = True
        self.uncounted = False              # a mission whose result is not in yet
        self.counted = None                 # (result, end of that mission, old extra)

    def tell(self, kind, value):
        if kind in ("info", "extra") or self.told.get(kind) != value:
            self.told[kind] = value
            self.messages.put((kind, value))

    def set_field(self, name, value):
        with self.lock:
            self.info[name] = value

    # ----- time left, ship name, wins and losses -----

    def change(self, **values):
        with self.lock:
            if any(self.extra[k] != v for k, v in values.items()):
                self.extra = {**self.extra, **values}
                self.tell("extra", dict(self.extra))

    def shown_extra(self):
        """What may go on Discord, after the switches in the window."""
        x = dict(self.extra)
        if not self.cfg["show_ship_name"]:
            x["ship"] = ""
        if not self.cfg["show_score"]:
            x.update(won=0, lost=0, streak=0)
        chosen = self.cfg["status_language"]
        x["lang"] = chosen if chosen in LANGUAGES else x["found_language"]
        if self.cfg["show_lines"]:
            x["line"] = self.detector.line_for(self.info["faction"], x["number"], x["lang"])
        return x

    def times(self):
        """Discord counts down to an end, or up from a start."""
        end = self.extra["end"]
        if end and end > time.time() and self.cfg["show_time_left"] and self.info["place"] == MISSION:
            return {"end": end}
        return {"start": self.extra["start"] or int(time.time())}

    def timer(self, left):
        """Use a mission timer once two readings agree, then keep that end time:
        small differences would only make the countdown on Discord jump."""
        if not left:
            return
        end = time.time() + left
        if self.extra["end"] and abs(end - self.extra["end"]) <= 3:
            self.maybe_end = None
        elif self.maybe_end and abs(end - self.maybe_end) <= 3:
            self.maybe_end = None
            self.change(end=round(end))
        else:
            self.maybe_end = end

    def ship_name(self, name):
        """A new name needs two equal readings, unless there was none at all."""
        known = self.extra["ship"]
        if name and name != known and name != self.maybe_ship:
            self.ship_changed = time.monotonic()
        if name and name != known and (name == self.maybe_ship or not known):
            self.change(ship=name)
            if known and self.planet_seen < self.ship_changed:
                # Another ship, so probably another planet. Better none than a wrong one.
                with self.lock:
                    self.info.update(planet="", faction="", mission="", difficulty="")
                    self.tell("info", dict(self.info))
        self.maybe_ship = name

    def language(self, texts):
        """One small word can be a misreading, so weak evidence has to come twice."""
        found, points = guess_language(texts)
        sure = points >= 6 or found == self.maybe_language
        self.maybe_language = found
        if found and sure and found != self.extra["found_language"]:
            log.info("the game seems to be in %s: %s", found, texts)
            self.change(found_language=found)

    def level_name(self, number, name):
        """Remember what the game itself calls a difficulty in this language."""
        lang = self.extra["found_language"]
        if lang != "en" and self.extra["levels"].get(lang, {}).get(number) != name:
            levels = {k: dict(v) for k, v in self.extra["levels"].items()}
            levels.setdefault(lang, {})[number] = name
            self.change(levels=levels)

    def seen_mission(self, left):
        self.in_mission_at = time.monotonic()
        if self.between:
            self.between = False
            self.change(number=self.extra["number"] + 1)
        self.timer(left)
        if self.counted:
            result, end, before = self.counted
            if end and self.extra["end"] is None and left and abs(time.time() + left - end) < 20:
                # The same mission is still going, so that was not the results screen.
                log.info("taking back: %s", result)
                self.change(won=before["won"], lost=before["lost"], streak=before["streak"], end=end)
            self.counted = None
        self.uncounted = True

    def seen_result(self, result):
        if not self.uncounted:
            return
        self.uncounted = False
        self.counted = (result, self.extra["end"], dict(self.extra))
        self.add_score(result, 1)

    def add_score(self, result, step):
        x = self.extra
        if result == WON:
            self.change(won=max(0, x["won"] + step), streak=max(0, x["streak"] + step))
        elif step > 0:
            self.change(lost=x["lost"] + 1, streak=0)
        else:
            self.change(lost=max(0, x["lost"] - 1))

    def next_squad(self):
        with self.lock:
            self.info["squad"] = str(int(self.info["squad"] or 0) % 4 + 1)
            self.tell("info", dict(self.info))

    def run(self):
        discord = Discord()
        try:
            self.loop(discord)
        except Exception:
            log.exception("worker stopped")
            self.tell("scan", "stopped by an error, see hd2_status.log")
        finally:
            discord.close()

    def loop(self, discord):
        reader = None
        if self.grab is None:
            import mss
            screen = mss.MSS()

            def grab(area):
                shot = screen.grab(area)
                return Image.frombuffer("RGB", shot.size, bytes(shot.bgra), "raw", "BGRX", 0, 1)
            self.grab = grab
        next_scan, previous = 0.0, None
        while not self.stopping.is_set():
            running = self.windows.game_area() is not None or self.windows.running()
            if running:
                if not self.extra["start"]:
                    self.change(start=int(time.time()))
            else:
                previous = self.maybe_end = None
                self.change(start=None, end=None)
                if reader is not None:                    # give the memory back
                    reader = None
                    gc.collect()
            now = time.monotonic()
            forced = self.scan_now.is_set()
            if forced or (self.auto and now >= next_scan):
                self.scan_now.clear()
                area = self.windows.game_area()
                if area is None:
                    self.tell("scan", "waiting for the game to be in front" if running
                              else "waiting for Helldivers 2")
                else:
                    if reader is None:
                        self.tell("scan", "loading the text reader")
                        reader = self.reader_class()
                    try:
                        previous = self.scan(reader, area, previous, forced)
                    except Exception:
                        log.exception("scan failed")
                        self.tell("scan", "scan failed, see hd2_status.log")
                    if self.quick:
                        mission = self.info["place"] == MISSION
                        quickly = self.maybe_end or not (
                            self.info["mission"] and self.level_known and self.enemy_known)
                        wait = 4 if not mission or quickly else 8
                    elif self.uncounted and time.monotonic() - self.in_mission_at < 240:
                        wait = 3                 # the results could show up any moment
                    else:
                        slow = self.info["place"] == MISSION
                        wait = max(2, float(self.cfg["seconds_between_scans_in_mission" if slow
                                                     else "seconds_between_scans"]))
                    next_scan = time.monotonic() + wait
            if running:
                with self.lock:
                    extra = self.shown_extra()
                    text = status_text(self.info, extra)
                    pics = pictures(self.info, self.detector.planet_picture, extra)
                    times = self.times()
                self.tell("discord", discord.show(self.cfg["discord_app_id"] or BUILT_IN_ID, text, pics, times))
            else:
                discord.close()
                self.tell("discord", "waiting for the game")
            self.scan_now.wait(1 if running else 3)

    def squad(self, players):
        """Believe a higher count at once, a lower one only when seen twice in a row:
        an explosion behind the tags can hide one for a moment."""
        self.fewer = self.fewer + 1 if players < int(self.info["squad"] or 0) else 0
        return {} if self.fewer == 1 else {"squad": str(players)}

    def scan(self, reader, area, previous, forced):
        def part(x0, y0, x1, y1):
            return self.grab({"left": area["left"] + x0, "top": area["top"] + y0,
                              "width": x1 - x0, "height": y1 - y0})

        hud = read_hud(part, area["width"], area["height"], reader.read)
        place, players, left = hud or (None, None, None)
        self.quick = hud is not None
        if place == MISSION:
            self.seen_mission(left)
        elif place == SHIP:
            self.uncounted = self.level_known = self.enemy_known = False
            self.between = True
            self.maybe_end = None
            self.change(end=None)
            if self.check_ship or not self.ship_skips or self.maybe_ship != self.extra["ship"]:
                self.check_ship = False
                name = read_ship_name(part, area["height"], reader)
                self.ship_name(name)
                self.language([name, read_level_line(part, area["height"], reader.read)])
        if place == MISSION:
            return self.report(self.read_mission(reader, part, area, players, forced), None)
        crew = {}
        if place == SHIP and (forced or self.ship_skips % 2 == 0):
            cards = count_cards(part, area["height"], reader.read)
            crew = self.squad(cards) if cards else {}
        if not forced:
            if place == SHIP and self.ship_skips:
                # Walking around the ship. Still look at everything now and then, in
                # case the game shows a map or menu together with the ship display.
                self.ship_skips -= 1
                self.last_lines = [("(ship display)", 0)]
                return self.report({"place": SHIP, **crew}, None)

        w, h = area["width"], area["height"]
        if not hud:
            self.check_ship = True          # it can be another ship after a menu or mission
            on_map = read_map(part, w, h, reader, self.detector.planets)
            if on_map is not None:
                self.quick = True
                if "level_text" in on_map:
                    self.level_name(*on_map.pop("level_text"))
                if "planet" in on_map:
                    self.planet_seen = time.monotonic()
                self.last_lines = [("(war table)", 0)] + [(f"{k}: {v}", 0) for k, v in on_map.items()]
                return self.report({"place": SHIP, **on_map}, None)
        image = self.grab(area)
        small = np.asarray(image.resize((64, 36), Image.Resampling.BOX, reducing_gap=1.0)
                           .convert("L"), dtype=np.int16)
        if small.max() < 8:
            self.tell("scan", "the picture is black: set the game to borderless window")
            return small
        sure = forced or self.maybe_end
        if not sure and previous is not None and np.abs(small - previous).mean() < 0.5:
            return previous                                   # nothing changed
        after = self.in_mission_at and time.monotonic() - self.in_mission_at < 240
        coarse = self.info["place"] == MISSION and not forced and not after
        self.last_lines = reader.lines(image, 800 if coarse else 1120)
        found = self.detector.detect(self.last_lines)
        if after and not place:
            self.note_after_mission(found)
        if not place and "result" in found:
            self.seen_result(found["result"])
            self.level_known = self.enemy_known = False
            self.maybe_end = None
            self.change(end=None)
            found["place"] = SHIP
        if place == SHIP:
            found.update(place=SHIP, **crew)
            if found.keys() & {"planet", "mission"}:
                self.skip_on_ship = 0       # a menu does show with it, so keep reading
            self.ship_skips = self.skip_on_ship
        return self.report(found, small)

    def note_after_mission(self, found):
        """Keeps the text of the screens after a mission in a file on this computer, to
        see which words the results screen uses. Only the last 40 screens."""
        words = "\n".join(f"{h:5.0f}  {t}" for t, h in self.last_lines) or "(no text)"
        self.after_mission.append(f"--- {time.strftime('%H:%M:%S')}  understood: {found}\n{words}\n")
        del self.after_mission[:-40]
        try:
            (HOME / "after_mission.txt").write_text("\n".join(self.after_mission), encoding="utf-8")
        except OSError:
            log.info("after_mission.txt", exc_info=True)

    def read_mission(self, reader, part, area, players, forced):
        """Everything the in-mission display tells: players, difficulty, mission."""
        w, h = area["width"], area["height"]
        found = {"place": MISSION, **self.squad(players)}
        self.last_lines = [("(in-mission display)", 0), (f"players: {players}", 0)]

        if forced or not self.level_known:
            level = read_level(part, w, h, reader.read)
            # Replacing a difficulty that was already known takes two equal readings.
            if level and (forced or level in (self.maybe_level, self.info["difficulty"])
                          or not self.info["difficulty"]):
                found["difficulty"] = level
                self.level_known = True
            self.maybe_level = level
            self.last_lines.append((f"difficulty: {level}", 0))

        if not self.enemy_known:
            enemy = read_enemy(part, w, h)
            if enemy and enemy == self.maybe_enemy:
                self.enemy_known = True
                if self.info["faction"] and self.info["faction"] != enemy:
                    found["planet"] = ""    # joined a mission somewhere else
                found["faction"] = enemy
            self.maybe_enemy = enemy
            self.last_lines.append((f"enemy: {enemy}", 0))

        if forced or not self.info["mission"]:
            titles = read_objectives(part, w, h, reader)
            self.last_lines += [(t, 0) for t in titles]
            self.language(titles)
            name, listed = self.detector.mission_for(titles)
            if listed or (name and not self.info["mission"] and 
                              key(name) == key(self.maybe_mission)):
                if forced and self.info["mission"] != name:
                    found["mission"] = name
                    found["faction"] = self.info["faction"]
                else:
                    found["hint"] = name
                if "faction" not in found and self.detector.mission_faction.get(name):
                    found["faction"] = self.detector.mission_faction[name]
                    if self.info["faction"] and self.info["faction"] != found["faction"]:
                        found["planet"] = ""
            self.maybe_mission = name
        return found

    def report(self, found, small):
        log.info("found %s", found)
        if found:
            with self.lock:
                self.info = merge(self.info, found)
                self.tell("info", dict(self.info))
        self.tell("scan", f"{time.strftime('%H:%M:%S')}: " +
                  (", ".join(f"{v} player{'s' * (v != '1')}" if k == "squad" else v
                             for k, v in found.items()) if found else "nothing recognised"))
        return small


# ---------- window ----------

BG, CARD, FIELD, LINE = "#14171c", "#1d2229", "#2b323c", "#3b4451"
TEXT, DIM, ACCENT = "#eef1f4", "#9aa5b3", "#ffd84a"
GOOD, WAIT, BAD = "#4cc38a", "#ffd84a", "#f0716b"
WIDTH, GAP = 448, 12


class App:
    def __init__(self, root, cfg, worker, hotkeys=None):
        self.hotkeys, self.capturing, self.held = hotkeys, None, set()
        self.root, self.cfg, self.worker = root, cfg, worker
        self.watching = False
        self.px = max(1.0, root.winfo_fpixels("1i") / 96)       # screen scaling
        self.photo = self.photo_of = None
        self.vars = {n: tk.StringVar(value=worker.info[n]) for n in FIELDS}
        self.auto = tk.BooleanVar(value=True)
        self.app_id = tk.StringVar(value=cfg["discord_app_id"])
        self.extra = dict(worker.extra)
        self.scan = tk.StringVar(value="Starting")
        self.discord = tk.StringVar(value="Starting")

        root.title("Helldivers Discord RPC (unofficial)")
        root.configure(bg=BG)
        root.resizable(False, False)
        self.style()
        try:
            self.icon = self.to_photo(self.open_picture("icon_ship", 64))
            root.iconphoto(True, self.icon)
        except OSError:
            log.info("no window icon", exc_info=True)

        page = tk.Frame(root, bg=BG)
        page.pack(padx=self.d(18), pady=self.d(16))
        tk.Frame(page, bg=BG, width=self.d(WIDTH), height=0).pack()      # keeps the width steady
        self.build_preview(page)
        self.build_tabs(page)
        self.build_footer(page)
        self.refresh()
        self.dark_title_bar()
        root.protocol("WM_DELETE_WINDOW", self.quit)
        self.poll()

    # ----- looks -----

    def d(self, n):
        return round(n * self.px)

    def font(self, size, weight="normal"):
        return ("Segoe UI", size, weight)

    def shape(self, width, height, color, outer, radius=8, outline=None):
        """A picture of a rounded box, drawn large and scaled down for smooth edges."""
        k = 4
        im = Image.new("RGB", (width * k, height * k), outer)
        ImageDraw.Draw(im).rounded_rectangle((0, 0, width * k - 1, height * k - 1), self.d(radius) * k,
                                             fill=color, outline=outline, width=self.d(1) * k)
        return self.to_photo(im.resize((width, height), Image.Resampling.LANCZOS))

    def round_corners(self, widget, color, outer, radius=10):
        """Covers the four corners of a plain box, whatever size it gets."""
        r = self.d(radius)
        k = 4
        im = Image.new("RGB", (2 * r * k, 2 * r * k), outer)
        ImageDraw.Draw(im).ellipse((0, 0, 2 * r * k - 1, 2 * r * k - 1), fill=color)
        im = im.resize((2 * r, 2 * r), Image.Resampling.LANCZOS)
        for x, y, anchor in ((0, 0, "nw"), (1, 0, "ne"), (0, 1, "sw"), (1, 1, "se")):
            photo = self.to_photo(im.crop((x * r, y * r, x * r + r, y * r + r)))
            corner = tk.Label(widget, image=photo, bd=0, highlightthickness=0)
            corner.photo = photo
            corner.place(relx=x, rely=y, anchor=anchor)

    def style(self):
        st = ttk.Style(self.root)
        st.theme_use("clam")
        size, a = self.d(26), self.d(14)
        k = 4
        arrow = Image.new("RGB", (a * k, a * k), FIELD)
        ImageDraw.Draw(arrow).line([(a * k * x, a * k * y) for x, y in ((.2, .37), (.5, .67), (.8, .37))],
                                   fill=DIM, width=round(a * k * .12), joint="curve")
        self.arrow = self.to_photo(arrow.resize((a, a), Image.Resampling.LANCZOS))
        st.element_create("Round.arrow", "image", self.arrow, border=0, sticky="",
                          padding=0, width=self.d(28))
        self.boxes = []
        for prefix, outer in (("", BG), ("Card.", CARD)):
            plain = self.shape(size, size, FIELD, outer)
            focus = self.shape(size, size, FIELD, outer, outline=ACCENT)
            self.boxes += [plain, focus]
            st.element_create(f"{prefix}Round.field", "image", plain, ("focus", focus),
                              border=self.d(9), padding=0, sticky="nsew")
            name = f"{prefix}TCombobox"
            st.layout(name, [(f"{prefix}Round.field", {"sticky": "nswe", "children": [
                ("Round.arrow", {"side": "right", "sticky": ""}),
                ("Combobox.padding", {"expand": "1", "sticky": "nswe", "children": [
                    ("Combobox.textarea", {"sticky": "nswe"})]})]})])
            st.configure(name, foreground=TEXT, fieldbackground=FIELD, background=outer, borderwidth=0,
                         padding=(self.d(10), self.d(8), 0, self.d(8)))
            st.map(name, fieldbackground=[("readonly", FIELD)], foreground=[("readonly", TEXT)],
                   selectbackground=[("readonly", FIELD)], selectforeground=[("readonly", TEXT)])
        st.configure("TScrollbar", background=LINE, troughcolor=CARD, bordercolor=CARD,
                     arrowcolor=DIM, lightcolor=LINE, darkcolor=LINE)
        st.map("TScrollbar", background=[("active", DIM)])
        for option, value in (("background", FIELD), ("foreground", TEXT),
                              ("selectBackground", ACCENT), ("selectForeground", BG),
                              ("borderWidth", 0), ("font", self.font(10))):
            self.root.option_add(f"*TCombobox*Listbox.{option}", value)

    def dark_title_bar(self):
        if sys.platform != "win32":
            return
        try:
            self.root.update_idletasks()
            hwnd = ctypes.windll.user32.GetParent(self.root.winfo_id())
            on = ctypes.c_int(1)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(wintypes.HWND(hwnd), 20, ctypes.byref(on), 4)
        except Exception:                     # only looks, never worth failing over
            log.info("dark title bar", exc_info=True)

    def label(self, parent, text="", size=10, color=TEXT, weight="normal", **more):
        return tk.Label(parent, text=text, bg=parent["bg"], fg=color, anchor="w",
                        justify="left", font=self.font(size, weight), **more)

    def button(self, parent, text, command, main=False, width=None, height=30, size=9):
        """A rounded button. width is needed where the text changes later on."""
        font = tkfont.Font(font=self.font(size, "bold" if main else "normal"))
        w = self.d(width) if width else font.measure(text) + self.d(26)
        outer = parent["bg"]
        b = tk.Button(parent, text=text, command=command, relief="flat", overrelief="flat", bd=0,
                      cursor="hand2", highlightthickness=0, padx=0, pady=0, compound="center",
                      font=font, bg=outer, activebackground=outer)
        b.font = font

        def paint(on=main):
            b.looks = (self.shape(w, self.d(height), ACCENT if on else FIELD, outer),
                       self.shape(w, self.d(height), "#ffe68a" if on else LINE, outer))
            b.configure(image=b.looks[0], fg=BG if on else TEXT, activeforeground=BG if on else TEXT)
        paint()
        b.paint = paint
        b.bind("<Enter>", lambda _: b.configure(image=b.looks[1]))
        b.bind("<Leave>", lambda _: b.configure(image=b.looks[0]))
        return b

    def switch(self, parent, text, variable, command):
        """A line of text with an on and off switch at its right."""
        row = tk.Frame(parent, bg=parent["bg"])
        self.label(row, text, 10).pack(side="left")
        if not hasattr(self, "switch_looks"):
            w, h, k = self.d(38), self.d(21), 4
            looks = []
            for on in (False, True):
                im = Image.new("RGB", (w * k, h * k), CARD)
                d = ImageDraw.Draw(im)
                d.rounded_rectangle((0, 0, w * k - 1, h * k - 1), h * k // 2, fill=ACCENT if on else LINE)
                edge = self.d(3) * k
                x = w * k - h * k + edge if on else edge
                d.ellipse((x, edge, x + h * k - 2 * edge, h * k - edge), fill=BG if on else TEXT)
                looks.append(self.to_photo(im.resize((w, h), Image.Resampling.LANCZOS)))
            self.switch_looks = looks
        tk.Checkbutton(row, variable=variable, command=command, indicatoron=False, bd=0, relief="flat",
                       offrelief="flat", overrelief="flat", highlightthickness=0, cursor="hand2",
                       image=self.switch_looks[0], selectimage=self.switch_looks[1], bg=CARD,
                       selectcolor=CARD, activebackground=CARD).pack(side="right")
        return row

    def panel(self, page):
        """A rounded box to put settings in."""
        box = tk.Frame(page, bg=CARD)
        box.pack(fill="x", pady=(0, self.d(GAP - 2)))
        self.round_corners(box, CARD, BG, 12)
        inside = tk.Frame(box, bg=CARD)
        inside.pack(fill="x", padx=self.d(14), pady=self.d(9))
        return inside

    # ----- parts of the window -----

    def build_preview(self, page):
        self.canvas = tk.Canvas(page, width=self.d(WIDTH), height=self.d(150), bg=BG, bd=0,
                                highlightthickness=0)
        self.canvas.pack(fill="x")
        c, x, wide = self.canvas, self.d(150), self.d(WIDTH - 150 - 14)
        self.backdrop = c.create_image(0, 0, anchor="nw")
        self.title = c.create_text(x, 0, anchor="nw", text="HELLDIVERS 2", fill=TEXT,
                                   font=self.font(13, "bold"))
        self.line1 = c.create_text(x, 0, anchor="nw", fill=TEXT, font=self.font(10), width=wide)
        self.line2 = c.create_text(x, 0, anchor="nw", fill="#c9d1db", font=self.font(10), width=wide)
        self.line3 = c.create_text(x, 0, anchor="nw", fill="#6fdca8", font=self.font(9, "bold"))

    def arrange_preview(self):
        """Stacks the text lines and keeps them in the middle, also when one wraps."""
        c = self.canvas
        lines = (self.title, self.line1, self.line2, self.line3)
        heights = [c.bbox(i)[3] - c.bbox(i)[1] if c.itemcget(i, "text") else 0 for i in lines]
        gaps = [self.d(4), self.d(1), self.d(5), 0]
        y = (self.d(150) - sum(heights) - sum(gaps)) // 2
        for item, height, gap in zip(lines, heights, gaps):
            c.coords(item, self.d(150), y)
            y += height + gap

    def build_tabs(self, page):
        bar = tk.Frame(page, bg=BG)
        bar.pack(fill="x", pady=(self.d(10), self.d(GAP)))
        holder = tk.Frame(page, bg=BG)
        holder.pack(fill="x")
        holder.columnconfigure(0, weight=1)
        self.tabs = {}
        for name, build in (("Status", self.build_fields), ("Settings", self.build_settings)):
            body = tk.Frame(holder, bg=BG)
            body.grid(row=0, column=0, sticky="nsew")
            build(body)
            tab = tk.Frame(bar, bg=BG)
            tab.pack(side="left", padx=(0, self.d(18)))
            head = tk.Button(tab, text=name, command=lambda n=name: self.open_tab(n), relief="flat",
                             overrelief="flat", bd=0, highlightthickness=0, cursor="hand2", padx=0,
                             pady=self.d(2), font=self.font(11, "bold"), bg=BG, activebackground=BG,
                             activeforeground=TEXT)
            head.pack()
            under = tk.Frame(tab, bg=BG, height=self.d(3))
            under.pack(fill="x")
            self.tabs[name] = (head, under, body)
        self.open_tab("Status")

    def open_tab(self, name):
        for other, (head, under, _) in self.tabs.items():
            head.configure(fg=TEXT if other == name else DIM)
            under.configure(bg=ACCENT if other == name else BG)
        self.tabs[name][2].tkraise()

    def build_fields(self, page):
        det = self.worker.detector
        grid = tk.Frame(page, bg=BG)
        grid.pack(fill="x")
        grid.columnconfigure((0, 1), weight=1, uniform="half")
        half = self.d((WIDTH - GAP) // 2)

        def cell(title, row, column, span=1):
            box = tk.Frame(grid, bg=BG)
            box.grid(row=row, column=column, columnspan=span, sticky="ew", pady=(0, self.d(17)),
                     padx=(self.d(GAP // 2) if column else 0,
                           0 if column or span == 2 else self.d(GAP // 2)))
            self.label(box, title, 9, DIM).pack(fill="x", pady=(0, self.d(3)))
            return box

        def choose(name, title, values, *where):
            combo = ttk.Combobox(cell(title, *where), textvariable=self.vars[name],
                                 values=[""] + values, state="readonly", font=self.font(10), width=10)
            combo.pack(fill="x")

            def picked(_):
                combo.selection_clear()
                self.edited(name)
            combo.bind("<<ComboboxSelected>>", picked)

        def bar_in(box):
            bar = tk.Frame(box, bg=FIELD)
            bar.pack(fill="x")
            self.round_corners(bar, FIELD, BG, 8)
            return bar

        def segments(name, title, options, *where):
            bar = bar_in(cell(title, *where))
            edge = self.d(3)
            w, h = (half - 2 * edge) // len(options), self.d(31)
            looks = [self.shape(w, h, color, FIELD, 6) for color in (FIELD, ACCENT)]
            for value, text in options:
                b = tk.Radiobutton(bar, text=text, value=value, variable=self.vars[name],
                                   command=lambda: self.edited(name), indicatoron=False, relief="flat",
                                   offrelief="flat", overrelief="flat", bd=0, highlightthickness=0,
                                   cursor="hand2", compound="center", image=looks[0],
                                   selectimage=looks[1], font=self.font(10), bg=FIELD, fg=TEXT, padx=0,
                                   pady=0, selectcolor=FIELD, activebackground=FIELD)
                b.looks = looks
                b.pack(side="left", padx=(edge if value == options[0][0] else 0, 0), pady=edge)
                self.segments.append(b)

        def counter(result, title, name, *where):
            bar = bar_in(cell(title, *where))
            for side, sign, step in (("left", "\u2212", -1), ("right", "+", 1)):
                b = self.button(bar, sign, lambda n=step: self.worker.add_score(result, n), width=36,
                                height=31, size=11)
                b.pack(side=side, padx=self.d(3), pady=self.d(3))
            number = tk.Label(bar, bg=FIELD, fg=TEXT, font=self.font(11, "bold"))
            number.pack(fill="both", expand=True)
            self.numbers[name] = number

        self.segments, self.numbers = [], {}
        choose("planet", "Planet", det.planet_names, 0, 0, 2)
        choose("mission", "Mission", sorted(det.mission_faction), 1, 0, 2)
        choose("faction", "Enemy", FACTIONS, 2, 0)
        choose("difficulty", "Difficulty", DIFFICULTIES, 2, 1)
        segments("place", "Where", [(SHIP, "Ship"), (MISSION, "Mission")], 3, 0)
        segments("squad", "Players", [(n, n) for n in SQUAD], 3, 1)
        counter(WON, "Won this session", "won", 4, 0)
        counter(LOST, "Lost this session", "lost", 4, 1)

    def build_settings(self, page):
        space = self.d(5)
        box = self.panel(page)
        row = tk.Frame(box, bg=CARD)
        row.pack(fill="x", pady=(0, space))
        self.label(row, "Language of your status", 10).pack(side="left")
        self.language = tk.StringVar()
        self.language_box = ttk.Combobox(row, textvariable=self.language, state="readonly",
                                         style="Card.TCombobox", font=self.font(10), width=17)
        self.language_box.pack(side="right")

        def picked(_):
            self.cfg["status_language"] = ["auto", *LANGUAGES][self.language_box.current()]
            save_config(self.cfg)
            self.language_box.selection_clear()
            self.refresh()
        self.language_box.bind("<<ComboboxSelected>>", picked)
        grid = tk.Frame(box, bg=CARD)
        grid.pack(fill="x")
        grid.columnconfigure((0, 1), weight=1, uniform="half")
        for n, (name, text) in enumerate((("show_time_left", "Time left"), ("show_ship_name", "Ship name"),
                                          ("show_score", "Wins and losses"), ("show_lines", "Fun lines"))):
            var = tk.BooleanVar(value=self.cfg[name])
            self.switch(grid, text, var, lambda n=name, v=var: self.option(n, v)).grid(
                row=n // 2, column=n % 2, sticky="ew", pady=space,
                padx=(self.d(14), 0) if n % 2 else (0, self.d(14)))

        box = self.panel(page)
        self.switch(box, "Read the screen automatically", self.auto, self.toggle).pack(
            fill="x", pady=(space, self.d(3)))
        self.key_buttons = {}
        for name, title in (("scan_hotkey", "Key to read the screen now"),
                            ("squad_hotkey", "Key to change the number of players")):
            row = tk.Frame(box, bg=CARD)
            row.pack(fill="x", pady=self.d(3))
            self.label(row, title, 10).pack(side="left")
            button = self.button(row, self.cfg[name] or "none", lambda n=name: self.capture(n), width=130)
            button.pack(side="right")
            self.key_buttons[name] = button
        self.root.bind("<KeyPress>", self.key_down)
        self.root.bind("<KeyRelease>", self.key_up)
        self.root.bind("<FocusOut>", self.focus_out)
        self.use_hotkeys()

        box = self.panel(page)
        self.label(box, "Discord application ID", 9, DIM).pack(fill="x", pady=(0, self.d(4)))
        row = tk.Frame(box, bg=CARD)
        row.pack(fill="x", pady=(0, self.d(3)))
        self.setup_button = self.button(row, "Get my own", self.get_id, width=104, height=32)
        self.setup_button.pack(side="right")
        field = tk.Frame(row, bg=FIELD)
        field.pack(side="left", fill="both", expand=True, padx=(0, self.d(8)))
        self.round_corners(field, FIELD, CARD, 8)
        entry = tk.Entry(field, textvariable=self.app_id, bg=FIELD, fg=TEXT, relief="flat", bd=0,
                         insertbackground=TEXT, font=self.font(10), highlightthickness=0)
        entry.pack(fill="both", expand=True, padx=self.d(10))
        entry.bind("<Return>", lambda _: self.save_id())
        self.id_hint = tk.Label(entry, text="Using the built-in one", bg=FIELD, fg=DIM, bd=0,
                                font=self.font(10), cursor="xterm")
        self.id_hint.bind("<Button-1>", lambda _: entry.focus_set())
        self.app_id.trace_add("write", lambda *_: self.id_button())
        self.id_button()

        row = tk.Frame(page, bg=BG)
        row.pack(fill="x")
        self.button(row, "Open folder", self.open_folder).pack(side="left")
        self.button(row, "Save last reading", self.save_reading).pack(side="left", padx=self.d(8))

    def build_footer(self, page):
        tk.Frame(page, bg=LINE, height=1).pack(fill="x", pady=(self.d(8), self.d(8)))
        self.dots = {}
        for name, title, var in (("scan", "Screen", self.scan), ("discord", "Discord", self.discord)):
            row = tk.Frame(page, bg=BG)
            row.pack(fill="x", pady=self.d(1))
            dot = tk.Label(row, bg=BG, bd=0)
            dot.pack(side="left", anchor="n", pady=(self.d(6), 0))
            self.dots[name] = dot
            self.label(row, title, 9, DIM, width=7).pack(side="left", anchor="n", padx=(self.d(8), 0))
            tk.Label(row, textvariable=var, bg=BG, fg=TEXT, font=self.font(9), anchor="w",
                     justify="left", wraplength=self.d(WIDTH - 80)).pack(side="left", fill="x", expand=True)
        self.lights = {color: self.shape(self.d(9), self.d(9), color, BG, 5) for color in (GOOD, WAIT, BAD)}
        for dot in self.dots.values():
            dot.configure(image=self.lights[WAIT])

    def id_button(self):
        typed = self.app_id.get()
        if typed:
            self.id_hint.place_forget()
        else:
            self.id_hint.place(x=0, rely=0.5, anchor="w")
        new = typed.strip() != self.cfg["discord_app_id"]
        text = "Save ID" if typed.strip() else "Use built-in"
        self.setup_button.configure(text=text if new else "Get my own",
                                    command=self.save_id if new else self.get_id)
        self.setup_button.paint(new)

    # ----- changing the keys -----

    def use_hotkeys(self):
        if self.hotkeys:
            self.hotkeys.use({n: self.cfg[n] for n in ("scan_hotkey", "squad_hotkey")})

    def capture(self, name):
        if self.capturing:
            self.stop_capture()
        self.capturing, self.held = name, set()
        if self.hotkeys:
            self.hotkeys.use({})            # or pressing the current keys would run them
        self.key_buttons[name].configure(text="Press the new keys")
        self.key_buttons[name].paint(True)
        self.root.focus_set()
        self.say("scan", "waiting for the new keys. Esc: keep the old ones, Delete: no key")

    def stop_capture(self):
        name, self.capturing = self.capturing, None
        self.key_buttons[name].configure(text=self.cfg[name] or "none")
        self.key_buttons[name].paint(False)
        self.use_hotkeys()

    def focus_out(self, event):
        if self.capturing and event.widget is self.root:
            self.stop_capture()

    @staticmethod
    def modifier(event):
        return next((m for part, m in (("Control", "Ctrl"), ("Alt", "Alt"), ("Shift", "Shift"))
                     if event.keysym.startswith(part)), None)

    def key_up(self, event):
        self.held.discard(self.modifier(event))

    def key_down(self, event):
        if not self.capturing:
            return None
        held = self.modifier(event)
        if held:
            self.held.add(held)
            return "break"
        if event.keysym == "Escape":
            self.stop_capture()
            self.say("scan", "keys not changed")
            return "break"
        if event.keysym in ("Delete", "BackSpace") and not self.held:
            text = ""
        else:
            # On Windows the code is the same one that the hotkey feature uses.
            key = KEY_NAMES.get(event.keycode, "") if sys.platform == "win32" else event.keysym.upper()
            text = "+".join([m for m in ("Ctrl", "Alt", "Shift") if m in self.held] + [key])
            other = "squad_hotkey" if self.capturing == "scan_hotkey" else "scan_hotkey"
            problem = hotkey_problem(text) or (
                "the other button already uses that" if text == self.cfg[other] else "")
            if problem:
                self.say("scan", f"could not use it: {problem}")
                return "break"
        self.cfg[self.capturing] = text
        save_config(self.cfg)
        self.stop_capture()
        self.say("scan", f"key changed to {text}" if text else "key turned off")
        return "break"

    # ----- the preview picture -----

    @staticmethod
    def open_picture(name, size):
        for ending in (".jpg", ".png"):
            path = HOME / "pictures" / (name + ending)
            if path.is_file():
                with Image.open(path) as im:
                    return im.convert("RGBA").resize((size, size), Image.Resampling.LANCZOS)
        raise FileNotFoundError(name)

    @staticmethod
    def to_photo(image):
        out = io.BytesIO()
        image.save(out, "PNG")
        return tk.PhotoImage(data=out.getvalue())

    def draw_picture(self, large, small):
        """The whole card: the planet again as a dim background, its picture and the icon."""
        w, h = self.d(WIDTH), self.d(150)
        try:
            big = self.open_picture(large, w)
        except OSError:                       # a picture that only exists on Discord
            big = self.open_picture("default", w)
        card = big.convert("RGB").crop((0, (w - h) // 2, w, (w - h) // 2 + h))
        card = card.filter(ImageFilter.GaussianBlur(self.d(5)))
        shade = Image.linear_gradient("L").rotate(90).resize((w, h)).point(lambda v: 205 - v // 5)
        card = Image.composite(Image.new("RGB", (w, h), "#0d1014"), card, shade)

        def rounded(size, radius):
            mask = Image.new("L", (size[0] * 4, size[1] * 4))
            ImageDraw.Draw(mask).rounded_rectangle((0, 0, size[0] * 4 - 1, size[1] * 4 - 1),
                                                   self.d(radius) * 4, fill=255)
            return mask.resize(size, Image.Resampling.LANCZOS)

        size, badge = self.d(110), self.d(40)
        x = y = (h - size) // 2
        card.paste(big.convert("RGB").resize((size, size), Image.Resampling.LANCZOS), (x, y),
                   rounded((size, size), 12))
        icon = self.open_picture(small, badge)
        spot = x + size - badge + self.d(7)
        card.paste(icon, (spot, spot), icon)
        whole = Image.new("RGB", (w, h), BG)
        whole.paste(card, (0, 0), rounded((w, h), 14))
        return self.to_photo(whole)

    def refresh(self):
        info = {n: v.get() for n, v in self.vars.items()}
        found, chosen = self.extra["found_language"], self.cfg["status_language"]
        auto = f"Auto ({LANGUAGES[found]})"
        self.language_box.configure(values=[auto, *LANGUAGES.values()])
        self.language.set(LANGUAGES.get(chosen, auto))
        extra = self.worker.shown_extra()
        top, bottom = status_text(info, extra)
        self.canvas.itemconfigure(self.line1, text=top)
        self.canvas.itemconfigure(self.line2, text=bottom)
        self.arrange_preview()
        for name, number in self.numbers.items():
            number.configure(text=self.extra[name])
        for b in self.segments:
            chosen = self.root.getvar(str(b["variable"])) == str(b["value"])
            b.configure(fg=BG if chosen else TEXT, activeforeground=BG if chosen else ACCENT)
        large, _, small, _ = pictures(info, self.worker.detector.planet_picture)
        if (large, small) != self.photo_of:
            try:
                self.photo = self.draw_picture(large, small)
                self.canvas.itemconfigure(self.backdrop, image=self.photo)
            except OSError:
                log.info("preview picture", exc_info=True)
            self.photo_of = (large, small)

    def clock(self):
        times = self.worker.times()
        if "end" in times:
            text = "{:02}:{:02} left".format(*divmod(max(0, times["end"] - int(time.time())), 60))
        elif self.extra["start"]:
            minutes, seconds = divmod(int(time.time()) - self.extra["start"], 60)
            text = f"{minutes // 60}:{minutes % 60:02}:{seconds:02} played"
        else:
            text = "game not running"
        self.canvas.itemconfigure(self.line3, text=text)
        self.arrange_preview()

    # ----- actions -----

    def option(self, name, var):
        self.cfg[name] = var.get()
        save_config(self.cfg)
        self.refresh()

    def edited(self, name):
        self.worker.set_field(name, self.vars[name].get())
        self.refresh()

    def toggle(self):
        self.worker.auto = self.auto.get()
        if not self.auto.get():
            self.say("scan", "paused")

    def say(self, name, text):
        var = self.scan if name == "scan" else self.discord
        var.set(text[:1].upper() + text[1:])
        low = text.lower()
        if any(w in low for w in ("error", "failed", "black", "said:", "blocked", "not found",
                                  "lost", "could not")):
            color = BAD
        elif any(w in low for w in ("waiting", "loading", "paused", "add your", "soon", "create an",
                                    "the id is")):
            color = WAIT
        else:
            color = GOOD
        self.dots[name].configure(image=self.lights[color])

    def get_id(self):
        """Open the Discord page, then pick up the ID as soon as it is copied."""
        self.watching = True
        self.say("discord", "create an application, then press Copy under Application ID. "
                            "The app fills it in by itself.")
        webbrowser.open("https://discord.com/developers/applications")

    def watch_clipboard(self):
        if not self.watching:
            return
        try:
            text = self.root.clipboard_get().strip()
        except tk.TclError:                                   # empty, or not text
            return
        if re.fullmatch(r"\d{17,20}", text) and text != self.cfg["discord_app_id"]:
            self.app_id.set(text)
            self.save_id()

    def save_id(self):
        value = self.app_id.get().strip()
        if value == BUILT_IN_ID:
            value = ""
        if value and not re.fullmatch(r"\d{15,22}", value):
            self.say("discord", "the ID is the long number called Application ID")
            return
        self.watching = False
        self.cfg["discord_app_id"] = value
        save_config(self.cfg)
        self.app_id.set(value)
        self.say("discord", "ID saved" if value else "using the built-in ID")

    @staticmethod
    def open_folder():
        """The lists, logs and settings are there."""
        os.startfile(HOME)

    def save_reading(self):
        text = "\n".join(f"{h:5.0f}  {t}" for t, h in self.worker.last_lines)
        (HOME / "last_reading.txt").write_text(text or "nothing read yet", encoding="utf-8")
        self.say("scan", "saved to last_reading.txt")

    def poll(self):
        try:
            while True:
                kind, value = self.worker.messages.get_nowait()
                if kind == "info":
                    for n, v in value.items():
                        self.vars[n].set(v)
                    self.refresh()
                elif kind == "extra":
                    self.extra = value
                    keep = {"ship_name": value["ship"], "levels": value["levels"],
                            "found_language": value["found_language"]}
                    if any(self.cfg[k] != v for k, v in keep.items()):
                        self.cfg.update(keep)
                        save_config(self.cfg)
                    self.refresh()
                else:
                    self.say(kind, value)
        except queue.Empty:
            pass
        self.clock()
        self.watch_clipboard()
        self.root.after(500, self.poll)

    def quit(self):
        self.worker.stopping.set()
        self.worker.scan_now.set()
        self.worker.join(timeout=4)
        self.root.destroy()


def main():
    logging.basicConfig(filename=HOME / "hd2_status.log", filemode="w", level=logging.INFO,
                        encoding="utf-8", format="%(asctime)s %(levelname)s %(message)s")
    for name in ("stdout", "stderr"):               # pythonw has no console to print to
        if getattr(sys, name) is None:
            setattr(sys, name, open(os.devnull, "w", encoding="utf-8"))
    if sys.platform != "win32":
        sys.exit("This app only works on Windows.")
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)      # real pixels on scaled screens
    except OSError:
        pass
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateMutexW(None, False, "hd2-discord-status")
    if ctypes.get_last_error() == 183:                      # already open
        ctypes.windll.user32.MessageBoxW(None, "The app is already open.", "Helldivers Discord RPC (unofficial)", 0x40)
        return
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("hd2.discord.status")
    cfg = load_config()
    worker = Worker(cfg, Detector(HOME / "lists"), Windows(cfg["window_title"]))
    root = tk.Tk()
    hotkeys = Hotkeys({"scan_hotkey": worker.scan_now.set, "squad_hotkey": worker.next_squad},
                      worker.tell)
    hotkeys.start()
    App(root, cfg, worker, hotkeys)
    worker.start()
    root.mainloop()


if __name__ == "__main__":
    try:
        main()
    except Exception:
        log.exception("could not start")
        if sys.platform == "win32":
            ctypes.windll.user32.MessageBoxW(
                None, "The app could not start. Details are in hd2_status.log.",
                "Helldivers Discord RPC (unofficial)", 0x10)
        raise
