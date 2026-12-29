"""The status in other languages, and how to tell which one the game uses."""
import re

LANGUAGES = {"en": "English", "de": "Deutsch", "fr": "Français", "es": "Español", "it": "Italiano",
             "pt": "Português", "pl": "Polski", "ru": "Русский", "ja": "日本語", "ko": "한국어",
             "zh": "中文"}

# orbit, orbit_unknown, ship, ship_unknown, on_planet, mission, enemy, won, lost, streak, session
_KEYS = ("orbit", "orbit_unknown", "ship", "ship_unknown", "on_planet", "mission", "enemy",
         "won", "lost", "streak", "session")
TEXTS = {code: dict(zip(_KEYS, row)) for code, row in {
    "en": ("In {} Orbit", "In Orbit", "Aboard {}", "On Ship", "On {}", "In a mission", "Fighting {}",
           "{} wins", "{} losses", "{} win streak", "{} this session"),
    "de": ("Im Orbit von {}", "Im Orbit", "An Bord der {}", "Auf dem Schiff", "Auf {}", "Im Einsatz",
           "Gegner: {}", "Siege: {}", "Niederlagen: {}", "Siegesserie: {}", "{} (diese Sitzung)"),
    "fr": ("En orbite : {}", "En orbite", "À bord du {}", "À bord du vaisseau", "Sur {}", "En mission",
           "Ennemi : {}", "Victoires : {}", "Défaites : {}", "Série de victoires : {}",
           "{} (cette session)"),
    "es": ("En órbita: {}", "En órbita", "A bordo de {}", "A bordo de la nave", "En {}", "En misión",
           "Enemigo: {}", "Victorias: {}", "Derrotas: {}", "Racha de victorias: {}", "{} (esta sesión)"),
    "it": ("In orbita: {}", "In orbita", "A bordo di {}", "A bordo della nave", "Su {}", "In missione",
           "Nemico: {}", "Vittorie: {}", "Sconfitte: {}", "Vittorie di fila: {}", "{} (questa sessione)"),
    "pt": ("Em órbita: {}", "Em órbita", "A bordo da {}", "A bordo da nave", "Em {}", "Em missão",
           "Inimigo: {}", "Vitórias: {}", "Derrotas: {}", "Vitórias seguidas: {}", "{} (nesta sessão)"),
    "pl": ("Na orbicie: {}", "Na orbicie", "Na pokładzie: {}", "Na pokładzie statku", "Planeta: {}",
           "Na misji", "Wróg: {}", "Wygrane: {}", "Przegrane: {}", "Seria zwycięstw: {}",
           "{} (ta sesja)"),
    "ru": ("На орбите: {}", "На орбите", "На борту {}", "На корабле", "Планета: {}", "На задании",
           "Враг: {}", "Победы: {}", "Поражения: {}", "Серия побед: {}", "{} (за сессию)"),
    "ja": ("{}の軌道上", "軌道上", "{}に搭乗中", "艦内", "{}で任務中", "任務中", "敵: {}",
           "勝利: {}", "敗北: {}", "{}連勝中", "{}（今回）"),
    "ko": ("{} 궤도", "궤도", "{} 탑승 중", "함선 안", "{}에서 임무 중", "임무 중", "적: {}",
           "승리: {}", "패배: {}", "{}연승 중", "{} (이번 세션)"),
    "zh": ("{}轨道上", "轨道上", "正在{}上", "舰上", "正在{}执行任务", "任务中", "敌人：{}",
           "胜利：{}", "失败：{}", "{}连胜", "{}（本次）"),
}.items()}


def say(lang, name, value=""):
    if lang == "en" and value == 1 and name in ("won", "lost"):
        return {"won": "1 win", "lost": "1 loss"}[name]
    return TEXTS.get(lang, TEXTS["en"])[name].format(value)


# Small words that only one of these languages uses, and its word for "level". "Level"
# itself counts for less, because other languages borrow it.
_WORDS = {
    "en": "of the", "de": "der die das den dem und ein eine stufe zur zum",
    "fr": "le les du et aux une niveau", "es": "el los las y nivel",
    "it": "il gli dei della delle degli di livello", "pt": "os dos da do ao nível",
    "pl": "się na z poziom oraz",
}
OWN_LETTERS = {"de": "äöüß", "fr": "êîûœë", "es": "ñ", "pt": "ãõ", "pl": "ąćęłńśźż"}
WORDS = {code: set(words.split()) for code, words in _WORDS.items()}


def guess_language(texts):
    """(language, points) for these texts from the game. No language if it is not clear."""
    found = re.findall(r"[^\W\d_]+", " ".join(texts).lower())
    points = {code: 3 * sum(w in words for w in found) for code, words in WORDS.items()}
    points["en"] += found.count("level")
    for code in ("de", "fr"):                   # both have "des"
        points[code] += found.count("des")
    letters = set("".join(found))
    for code, own in OWN_LETTERS.items():
        points[code] += 2 * len(letters & set(own))
    best, second = sorted(points.values(), reverse=True)[:2]
    return (max(points, key=points.get), best) if best > second else ("", 0)
