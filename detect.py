"""Turns lines of text read from the screen into planet / mission / difficulty."""
import random
import re
import unicodedata
from pathlib import Path

import numpy as np
from PIL import Image
from rapidfuzz import fuzz

from texts import LANGUAGES, say

DIFFICULTIES = ["Trivial", "Easy", "Medium", "Challenging", "Hard", "Extreme",
                "Suicide Mission", "Impossible", "Helldive", "Super Helldive"]
FACTIONS = ["Terminids", "Automatons", "Illuminate"]
SHIP, MISSION = "On the ship", "In a mission"
WON, LOST = "Mission won", "Mission lost"

FUZZY_MIN = 88      # how close a long name must be, out of 100
SHORT = 7           # names this short must match exactly
BIGGER = 1.3        # with several names on screen, the winner must be this much larger


# Where things sit on screen, in screen heights.
MATE_ROWS = (0.702, 0.758, 0.816)       # tags such as M4, one row per teammate
MATE_X = (0.050, 0.0855)                # from the left edge
TIMER = (-0.150, 0.026, -0.030, 0.060)  # mission timer, from the right edge
LEVEL = (-0.209, 0.026, -0.183, 0.060)  # difficulty number next to the timer, from the right
ENEMY_ICON = (-0.182, 0.028, -0.155, 0.057)    # right of that number, from the right
OBJECTIVES = (-0.420, 0.062, -0.035, 0.320)     # list of objectives, from the right
SHIP_MENU = (-0.066, 0.027, 0.090, 0.060)   # "Acquisitions", from the middle
MAP_HEADER = (0.110, 0.035, 0.640, 0.098)   # "Heeth / Terminid control", from the left edge
MAP_ICON = (0.045, 0.034, 0.110, 0.097)     # enemy icon left of it
MAP_LEVEL = (-0.060, 0.858, 0.125, 0.891)   # "4 - Challenging", from the middle
CARD_ROWS = (0.7193, 0.7804, 0.8409, 0.9200)    # "Level 36" on the ship, own card last
CARD_X = (0.085, 0.172)                     # from the left edge
SHIP_NAME = (0.085, 0.012, 0.480, 0.080)    # "SES ..." and its owner, from the left edge


# How the three enemy icons fill an 8 by 8 grid, from 0 (empty) to 9 (full).
ENEMY_GRIDS = {
    "Automatons": "00032000 00055000 45377354 07477560 00577500 00877700 02833800 03100220",
    "Terminids": "00000030 00020043 00630057 03940189 06833897 02489994 17999970 43222210",
    "Illuminate": "00288200 11799721 63799645 97266288 99855899 79999997 29999992 02799620",
}
ENEMY_GRIDS = {f: np.array([[int(c) for c in row] for row in g.split()], np.float32)
               for f, g in ENEMY_GRIDS.items()}


PLAIN = str.maketrans({"ß": "ss", "ł": "l", "ø": "o", "æ": "ae", "œ": "oe"})


def key(text):
    """Only letters and digits, small and without accents, to compare texts with."""
    text = unicodedata.normalize("NFKD", text.lower().translate(PLAIN))
    return "".join(c for c in text if c.isalnum() or c == "+")


# In most languages "Level 36" is one word and a number, whatever the word is.
LEVEL_LINE = re.compile(r"\W*[^\W\d_]{3,12}\W{0,3}\d{1,3}(?!\d)")


def read_hud(grab, w, h, read):
    """What the normal display shows: (SHIP, None, None), None if it is not there, or
    (MISSION, players, seconds left), where the seconds can be None.

    grab(x0, y0, x1, y1) returns that part of the screen, read(picture) returns
    (text, score). Only three small areas are captured, so this costs a fraction of
    reading the whole screen."""
    def spot(area, origin):
        x0, y0, x1, y1 = area
        return read(grab(int(origin + x0 * h), int(y0 * h), int(origin + x1 * h), int(y1 * h)))

    text, score = spot(TIMER, w)
    timer = score >= 0.6 and re.search(r"(\d\d)\W?([0-5]\d)\W\d\d", text)
    if not timer:
        text, score = spot(SHIP_MENU, w / 2)
        if score >= 0.6 and fuzz.ratio(key(text), "acquisitions") >= 80:
            return SHIP, None, None
        if score >= 0.6 and len(key(text)) >= 5:
            # Another language: a menu there, and the own player card in its place.
            text, score = spot((CARD_X[0], CARD_ROWS[-1] - 0.011, CARD_X[1], CARD_ROWS[-1] + 0.011), 0)
            if score >= 0.6 and LEVEL_LINE.match(text):
                return SHIP, None, None

    top = MATE_ROWS[0] - 0.016
    tags = grab(int(MATE_X[0] * h), int(top * h), int(MATE_X[1] * h), int((MATE_ROWS[-1] + 0.016) * h))
    mates = 0
    for y in MATE_ROWS:
        for shift in (0, -0.004, 0.004):
            middle = y + shift - top
            text, score = read(tags.crop((0, int((middle - 0.0115) * h), tags.width,
                                          int((middle + 0.0115) * h))))
            if score >= 0.62 and re.fullmatch(r"\W?\w ?[1-4]\W?", text):
                mates += 1
                break
            if not text:                    # nothing there at all, so no second look
                break
    left = int(timer[1]) * 60 + int(timer[2]) if timer else None
    return (MISSION, mates + 1, left) if timer or mates >= 2 else None


def read_level(grab, w, h, read):
    """The difficulty shown as a number during a mission, or an empty text."""
    x0, y0, x1, y1 = LEVEL
    text, score = read(grab(int(w + x0 * h), int(y0 * h), int(w + x1 * h), int(y1 * h)))
    m = re.fullmatch(r"\W*(10|[1-9])\W*", text)
    return DIFFICULTIES[int(m[1]) - 1] if m and score >= 0.8 else ""


def read_objectives(grab, w, h, reader):
    """Titles in the objective list, from top to bottom. They are in capitals; the
    steps under them are not."""
    x0, y0, x1, y1 = OBJECTIVES
    panel = grab(int(w + x0 * h), int(y0 * h), int(w + x1 * h), int(y1 * h))
    titles = []
    for _, _, *box in sorted(reader.find(panel, 320), key=lambda b: b[3]):
        text, score = reader.read(panel.crop(box))
        if score >= 0.75 and len(key(text)) >= 6 and text.upper() == text:
            titles.append(text)
    return titles


def count_cards(grab, h, read):
    """Players on the ship, from their cards at the bottom left. 0 if there are none."""
    top = CARD_ROWS[0] - 0.02
    cards = grab(int(CARD_X[0] * h), int(top * h), int(CARD_X[1] * h), int((CARD_ROWS[-1] + 0.02) * h))
    seen = []
    for y in CARD_ROWS:
        for shift in (0, -0.004, 0.004):
            middle = y + shift - top
            text, score = read(cards.crop((0, int((middle - 0.011) * h), cards.width,
                                           int((middle + 0.011) * h))))
            if score >= 0.6 and LEVEL_LINE.match(text):
                seen.append(y)
                break
            if not text:
                break
    mates = len([y for y in seen if y != CARD_ROWS[-1]])
    return mates + 1 if seen else 0


def read_level_line(grab, h, read):
    """The "Level 36" line of the own player card, which tells the language."""
    y = CARD_ROWS[-1]
    text, score = read(grab(int(CARD_X[0] * h), int((y - 0.011) * h),
                            int(CARD_X[1] * h), int((y + 0.011) * h)))
    return text if score >= 0.6 else ""


def read_map(grab, w, h, reader, planets):
    """What the war table shows, or None if it is not open. Its header names the planet
    whose operations are on screen. On the galaxy and sector maps it does not, and what
    the cursor points at there says nothing about where the ship is."""
    x0, y0, x1, y1 = MAP_LEVEL
    text, score = reader.read(grab(int(w / 2 + x0 * h), int(y0 * h), int(w / 2 + x1 * h), int(y1 * h)))
    found = {}
    # "6 - Extreme" in any language. The icon before it can look like one more digit.
    level = re.search(r"(10|[1-9])\s?[-\u2013\u2014]\s?([^\W\d_][^\d|]{2,})", text)
    if level and score >= 0.6:
        found["difficulty"] = DIFFICULTIES[int(level[1]) - 1]
        found["level_text"] = (level[1], level[2].strip(" .,-").title())

    x0, y0, x1, y1 = MAP_HEADER
    corner = grab(int(x0 * h), int(y0 * h), int(x1 * h), int(y1 * h))
    lines = []
    for _, _, *box in sorted(reader.find(corner, 576), key=lambda b: b[3]):
        text, score = reader.read(corner.crop(box))
        if score >= 0.7 and len(key(text)) > 1:
            lines.append(text)
    if not lines:
        return found or None
    title = lines[0]
    owner = " ".join(lines[1:]).upper()
    faction = next((f for f in FACTIONS if f.upper().rstrip("S") in owner), "")
    galaxy = fuzz.ratio(key(title), "galacticwar") >= 85
    sector = re.search(r"SECTOR\W*$", title.upper()) is not None
    planet = "" if galaxy or sector else best_name(title, planets) or ""
    if planet and fuzz.ratio(key(title), key(planet)) < 85:
        planet = ""                         # part of a longer title, such as a sector
    english = faction and re.search("CONTROL|PRESENCE", owner)
    if not (galaxy or planet or english):
        return found or None

    if not faction and planet:
        x0, y0, x1, y1 = MAP_ICON
        faction = match_icon(grab(int(x0 * h), int(y0 * h), int(x1 * h), int(y1 * h)), colored=True)
    if planet or not (galaxy or sector):
        found["planet"] = planet or title.strip(" .,-").title()     # not in the list yet
        if faction:
            found["faction"] = faction
    name = key(re.sub(r"^\W*\d*\W*", "", text))
    best = max(DIFFICULTIES, key=lambda d: fuzz.ratio(name, key(d)))
    if "difficulty" not in found and score >= 0.6 and fuzz.ratio(name, key(best)) >= 85:
        found["difficulty"] = best
    return found


def read_enemy(grab, w, h):
    """Which enemy the small white icon next to the mission timer stands for."""
    x0, y0, x1, y1 = ENEMY_ICON
    return match_icon(grab(int(w + x0 * h), int(y0 * h), int(w + x1 * h), int(y1 * h)))


def match_icon(picture, colored=False):
    """The enemy whose icon fills this picture best. White icons need all three colors
    bright, which keeps lights and explosions behind them out."""
    a = np.asarray(picture, np.float32)
    a = a.max(axis=2) if colored else a.min(axis=2)
    low, high = np.median(a), np.percentile(a, 99)
    if high - low < 50:
        return ""
    a = np.clip((a - low) / (high - low), 0, 1)
    ys, xs = np.nonzero(a > 0.45)
    a = a[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
    if min(a.shape) < 6 or not 0.6 < a.shape[1] / a.shape[0] < 1.6:
        return ""
    # Blown up first, so that 8 cells also fit a small icon evenly.
    grid = Image.fromarray((a * 255).astype(np.uint8)).resize((64, 64), Image.Resampling.BICUBIC)
    grid = np.asarray(grid.resize((8, 8), Image.Resampling.BOX), np.float32)
    if grid.std() < 1:
        return ""
    scores = sorted(((float(np.corrcoef(grid.ravel(), known.ravel())[0, 1]), faction)
                     for faction, known in ENEMY_GRIDS.items()), reverse=True)
    return scores[0][1] if scores[0][0] >= 0.7 and scores[0][0] - scores[1][0] >= 0.2 else ""


def read_ship_name(grab, h, reader):
    """The line has no background of its own, so its end is looked for first:
    otherwise whatever is behind it gets read as letters."""
    x0, y0, x1, y1 = SHIP_NAME
    corner = grab(int(x0 * h), int(y0 * h), int(x1 * h), int(y1 * h))
    for _, _, *box in reader.find(corner, 448):
        text, score = reader.read(corner.crop(box))
        m = re.match(r"SES\W*([^\W\d_][^\d_|\[\]]{4,45})", text)
        if m and score >= 0.8:
            return "SES " + " ".join(m[1].split())
    return ""


def words(text):
    return [w for w in (key(p) for p in re.split(r"[\s:/|]+", text)) if w]


def read_sections(path):
    sections, current = {}, None
    for raw in Path(path).read_text(encoding="utf-8-sig").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("[") and line.endswith("]"):
            current = line[1:-1].strip()
            sections.setdefault(current, [])
        else:
            sections.setdefault(current, []).append(line)
    return sections


def best_name(text, names):
    """The name that best matches any run of words in this line, or None."""
    ws = words(text)
    best = (0, 0, None)
    for i in range(len(ws)):
        joined = ""
        for w in ws[i:i + 7]:
            joined += w
            for name, k in names:
                if len(k) <= SHORT:
                    # Short names turn up by accident, so be strict.
                    score = 100 if joined == k and len(ws) <= 4 else 0
                elif abs(len(joined) - len(k)) > 4:
                    continue
                else:
                    score = fuzz.ratio(joined, k)
                    if score < FUZZY_MIN:
                        continue
                if score and (score, len(k)) > best[:2]:
                    best = (score, len(k), name)
    return best[2]


def pick(hits):
    """hits: [(name, text height)]. One clear winner, or None if ambiguous."""
    size = {}
    for name, height in hits:
        size[name] = max(size.get(name, 0), height)
    ranked = sorted(size.items(), key=lambda x: -x[1])
    if not ranked:
        return None
    if len(ranked) == 1 or ranked[0][1] >= BIGGER * ranked[1][1]:
        return ranked[0][0]
    return None


class Detector:
    def __init__(self, folder):
        folder = Path(folder)
        self.planet_picture = {}
        for lines in read_sections(folder / "planets.txt").values():
            for line in lines:
                name, _, picture = line.partition("|")
                self.planet_picture[name.strip()] = picture.strip() or "default"
        self.planet_names = sorted(self.planet_picture)
        self.planets = [(p, key(p)) for p in self.planet_names]
        self.mission_faction = {}
        self.objectives = []
        for faction, missions in read_sections(folder / "missions.txt").items():
            for line in missions:
                m, *objectives = [part.strip() for part in line.split("=")]
                self.objectives += [(m, key(o)) for o in objectives]
                self.mission_faction[m] = faction if faction in FACTIONS else None
        # "Blitz: Destroy Bio-Processors" is only "Destroy Bio-Processors" in the mission.
        self.objectives += [(m, key(m.split(":")[1])) for m in self.mission_faction if ":" in m]
        self.missions = [(m, key(m)) for m in self.mission_faction]
        self.lines = {}
        for lang in LANGUAGES:
            path = folder / ("lines.txt" if lang == "en" else f"lines-{lang}.txt")
            if path.is_file():
                self.lines[lang] = read_sections(path)
        self.seed = random.random()
        self.phrases = {
            place: [[key(part) for part in line.split("+")] for line in lines]
            for place, lines in read_sections(folder / "phrases.txt").items()}

    def line_for(self, faction, number, lang="en"):
        """One line for a mission. The same mission and enemy always give the same one."""
        sections = self.lines.get(lang, {})
        lines = sections.get("Any", []) + sections.get(faction, [])
        if not faction:
            lines = list(sections.get("No enemy") or [x for x in lines if "{enemy}" not in x])
        if not lines:
            return ""
        random.Random(f"{self.seed} {faction}").shuffle(lines)
        return lines[number % len(lines)].replace("{enemy}", f"the {faction}")

    def mission_for(self, titles):
        """(mission, whether it is in the list) for the objectives of a mission."""
        for title in titles:
            name = best_name(title, self.missions) or best_name(title, self.objectives)
            if name:
                return name, True
        if not titles:
            return "", False
        # Not in the list, but the objective itself still says what it is about.
        return re.sub(r"\b(Icbm|Seaf|Tcs|Dss|Sssd)\b", lambda m: m[0].upper(), titles[0].title()), False

    def detect(self, lines):
        """lines: [(text, height)] -> dict holding only what was recognised."""
        found = {}
        # Dispatches and orders mention planets in normal text. Real titles are in capitals.
        lines = [line for line in lines if line[0].upper() == line[0]]
        planet = pick([(n, h) for t, h in lines if (n := best_name(t, self.planets))])
        mission = pick([(n, h) for t, h in lines if (n := best_name(t, self.missions))])
        if planet:
            found["planet"] = planet
        if mission:
            found["mission"] = mission
        elif (hint := pick([(n, h) for t, h in lines if (n := best_name(t, self.objectives))])):
            found["hint"] = hint

        if planet or mission:
            # Words like "Hard" also appear in menus, so they only count
            # when a planet or mission is on the same screen.
            hits = []
            for text, height in lines:
                k = re.sub(r"^(level|difficulty)?\d*|\d+$", "", key(text))
                for d in DIFFICULTIES:
                    dk = key(d)
                    if k == dk or (len(dk) > SHORT and fuzz.ratio(k, dk) >= 92):
                        hits.append((d, height))
            if (difficulty := pick(hits)):
                found["difficulty"] = difficulty

            faction = self.mission_faction.get(mission)
            if not faction:
                seen = {f for t, _ in lines for f in FACTIONS
                        for w in words(t) if w.rstrip("s") == key(f).rstrip("s")}
                faction = seen.pop() if len(seen) == 1 else None
            if faction:
                found["faction"] = faction

        on_screen = [key(t) for t, _ in lines]

        def shown(name):
            return any(all(any(p in line for line in on_screen) for p in parts)
                       for parts in self.phrases.get(name, []))

        found.update(next(({"place": p} for p in (SHIP, MISSION) if shown(p)), {}))
        found.update(next(({"result": r} for r in (LOST, WON) if shown(r)), {}))
        return found


def merge(current, found):
    """Apply a new reading on top of what is already known."""
    new, found = dict(current), dict(found)
    hint = found.pop("hint", None)
    found.pop("result", None)
    if current.get("place") == MISSION and found.get("place") == SHIP:
        new.update(mission="", difficulty="")           # that one is over
    if found.get("planet") and found["planet"] != current.get("planet"):
        new.update(faction="", mission="", difficulty="")
    if found.get("mission") and found["mission"] != current.get("mission"):
        new["faction"] = ""
    new.update(found)
    if hint and not new.get("mission"):
        # The same objective has another mission name on Illuminate planets.
        if hint == "Emergency Evacuation" and new.get("faction") == "Illuminate":
            hint = "Evacuate Colonists"
        new["mission"] = hint
    return new


def score_text(x):
    """Wins and losses of this session, or an empty text."""
    won, lost, streak, lang = x.get("won", 0), x.get("lost", 0), x.get("streak", 0), x.get("lang", "en")
    if streak >= 3:
        return say(lang, "streak", streak)
    return ", ".join([say(lang, "won", won)] * (won > 0) + [say(lang, "lost", lost)] * (lost > 0))


def level_text(difficulty, extra):
    """The difficulty as the game calls it in the language of the status, if seen before."""
    number = str(DIFFICULTIES.index(difficulty) + 1)
    return extra.get("levels", {}).get(extra.get("lang", "en"), {}).get(number, difficulty)


def status_text(s, extra=None):
    """The two lines Discord shows. extra: ship, line, won, lost, streak, lang, levels,
    all optional."""
    extra = extra or {}
    lang = extra.get("lang", "en")
    planet, faction = s.get("planet"), s.get("faction")
    squad = f" [{s['squad']}/4]" if s.get("squad") else ""
    if s.get("place") == MISSION:
        top = s.get("mission") or (say(lang, "on_planet", planet) if planet else say(lang, "mission"))
        if s.get("difficulty"):
            top += f" | {level_text(s['difficulty'], extra)}"
        bottom = extra.get("line") or (say(lang, "enemy", faction) if faction else say(lang, "mission"))
        bottom += squad
    else:
        top = say(lang, "orbit", planet) if planet else say(lang, "orbit_unknown")
        if (score := score_text(extra)):
            top += f" | {score}"
        bottom = (say(lang, "ship", extra["ship"]) if extra.get("ship") else say(lang, "ship_unknown"))
        bottom += squad
    return top[:128], bottom[:128]


# First match wins. The names are files in the pictures folder (icon_...).
ICON_WORDS = [
    ("defend", "evacuat colonists colony cleanse suppress restore repel"),
    ("case", "blackbox evidence confiscate personnel intel anomalous"),
    ("launch", "icbm nuke"),
    ("pump", "pump oil e711 darkfluid"),
    ("flag", "spreaddemocracy democratize annex acquisition"),
    ("data", "data survey readings chart tcs controlsystem researchsite broadcast transmission"),
    ("sabotage", "sabotage destroy neutralize halt seize takedown purge infiltrate"),
    ("kill", "eliminate eradicate"),
]


def pictures(s, planet_picture, extra=None):
    """(large picture, its hover text, small picture, its hover text)"""
    lang = (extra or {}).get("lang", "en")
    score = score_text(extra or {})
    score = f" | {say(lang, 'session', score)}" if score else ""
    planet = s.get("planet") or ""
    large = planet_picture.get(planet, "default")
    if s.get("place") != MISSION:
        return large, planet or "Helldivers 2", "icon_ship", say(lang, "ship_unknown") + score
    k = key(s.get("mission") or "")
    icon = next((i for i, ws in ICON_WORDS if any(w in k for w in ws.split())), "mission")
    return large, planet or "Helldivers 2", f"icon_{icon}", (s.get("mission") or say(lang, "mission")) + score
