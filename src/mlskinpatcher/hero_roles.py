"""Complete MLBB Hero -> Lane Role Group classifier (IDs 1..134 + internal asset codenames)."""

from __future__ import annotations

import re

from mlskinpatcher.models import ROLE_GROUP_IDS

# Maps canonical hero display name -> (aliases & internal asset codenames, lane role group IDs)
_HERO_ROLE_SPECS: tuple[tuple[str, tuple[str, ...], tuple[str, ...]], ...] = (
    ("Miya", ("miya", "gongjianshou"), ("gold_laner",)),
    ("Balmond", ("balmond", "fuwang", "kuangzhanshi", "shadow"), ("jungle", "exp_laner")),
    ("Saber", ("saber", "shikongjianhao"), ("jungle", "roamer")),
    ("Alice", ("alice", "xixuegui"), ("exp_laner", "jungle")),
    ("Nana", ("nana",), ("mid_laner",)),
    ("Tigreal", ("tigreal", "snow"), ("roamer",)),
    ("Alucard", ("alucard",), ("jungle",)),
    ("Karina", ("karina", "pofa"), ("jungle",)),
    ("Akai", ("akai", "xiongmao"), ("roamer", "jungle")),
    ("Franco", ("franco",), ("roamer",)),
    ("Bane", ("bane",), ("jungle", "exp_laner")),
    ("Bruno", ("bruno", "qiuyuan"), ("gold_laner",)),
    ("Clint", ("clint", "cowboy"), ("gold_laner",)),
    ("Rafaela", ("rafaela", "angel"), ("roamer",)),
    ("Eudora", ("eudora",), ("mid_laner",)),
    ("Zilong", ("zilong", "zhaoyun"), ("exp_laner",)),
    ("Fanny", ("fanny",), ("jungle",)),
    ("Layla", ("layla", "layle", "shooter"), ("gold_laner",)),
    ("Minotaur", ("minotaur",), ("roamer",)),
    ("Lolita", ("lolita",), ("roamer",)),
    ("Hayabusa", ("hayabusa", "ninja"), ("jungle",)),
    ("Freya", ("freya",), ("exp_laner", "jungle")),
    ("Gord", ("gord", "mage"), ("mid_laner",)),
    ("Natalia", ("natalia", "assassin", "assassint"), ("roamer", "jungle")),
    ("Kagura", ("kagura",), ("mid_laner",)),
    ("Chou", ("chou", "kongfu"), ("roamer", "exp_laner")),
    ("Sun", ("sun", "wukong", "monkeyking"), ("exp_laner", "jungle")),
    ("Alpha", ("alpha", "warrior"), ("jungle", "exp_laner")),
    ("Ruby", ("ruby", "xiaohongmao"), ("exp_laner", "roamer")),
    ("Yi Sun-shin", ("yisunshin", "yss", "lee"), ("jungle",)),
    ("Moskov", ("moskov",), ("gold_laner",)),
    ("Johnson", ("johnson",), ("roamer",)),
    ("Cyclops", ("cyclops", "xinghunfashi"), ("mid_laner",)),
    ("Estes", ("estes", "gregory"), ("roamer",)),
    ("Hilda", ("hilda",), ("roamer", "exp_laner")),
    ("Aurora", ("aurora",), ("mid_laner",)),
    ("Lapu-Lapu", ("lapulapu", "lapu"), ("exp_laner",)),
    ("Vexana", ("vexana",), ("mid_laner",)),
    ("Roger", ("roger", "werewolf"), ("jungle", "gold_laner")),
    ("Karrie", ("karrie", "feilun"), ("gold_laner",)),
    ("Gatotkaca", ("gatotkaca", "gatot"), ("roamer", "exp_laner")),
    ("Harley", ("harley", "moshushi"), ("jungle", "mid_laner")),
    ("Irithel", ("irithel", "rider"), ("gold_laner",)),
    ("Grock", ("grock", "greckon", "stoneman"), ("roamer",)),
    ("Argus", ("argus",), ("exp_laner",)),
    ("Odette", ("odette",), ("mid_laner",)),
    ("Lancelot", ("lancelot",), ("jungle",)),
    ("Diggie", ("diggie", "digger"), ("roamer",)),
    ("Hylos", ("hylos",), ("roamer", "exp_laner")),
    ("Zhask", ("zhask",), ("mid_laner",)),
    ("Helcurt", ("helcurt", "sdhunter", "hakate"), ("jungle", "roamer")),
    ("Pharsa", ("pharsa", "fasha"), ("mid_laner",)),
    ("Lesley", ("lesley", "sniper", "chuxu"), ("gold_laner",)),
    ("Jawhead", ("jawhead", "mechwarrior"), ("roamer", "exp_laner")),
    ("Angela", ("angela",), ("roamer",)),
    ("Gusion", ("gusion", "gusin"), ("jungle", "mid_laner")),
    ("Valir", ("valir", "firemagic", "newfiremagic"), ("mid_laner",)),
    ("Martis", ("martis", "asura"), ("jungle",)),
    ("Uranus", ("uranus", "fashutanke"), ("exp_laner",)),
    ("Hanabi", ("hanabi", "ninjagirl"), ("gold_laner",)),
    ("Chang'e", ("change",), ("mid_laner",)),
    ("Kaja", ("kaja", "birdman", "birdmanweapon01", "birdmanweapon02", "birdmanwing"), ("roamer",)),
    ("Selena", ("selena",), ("roamer", "mid_laner")),
    ("Aldous", ("aldous", "jubi"), ("exp_laner",)),
    ("Claude", ("claude",), ("gold_laner",)),
    ("Vale", ("vale", "windmagic"), ("mid_laner",)),
    ("Leomord", ("leomord",), ("jungle", "exp_laner")),
    ("Lunox", ("lunox", "balancemagic"), ("mid_laner", "gold_laner")),
    ("Hanzo", ("hanzo", "badninja", "emojiaoshi"), ("jungle",)),
    ("Belerick", ("belerick", "shuren", "newshuren"), ("roamer",)),
    ("Kimmy", ("kimmy", "jimmy"), ("mid_laner", "gold_laner")),
    ("Thamuz", ("thamuz", "thalmuz"), ("exp_laner",)),
    ("Harith", ("harith", "lanbote"), ("gold_laner", "mid_laner")),
    ("Minsitthar", ("minsitthar", "kyanzittha"), ("exp_laner", "roamer")),
    ("Kadita", ("kadita",), ("mid_laner", "roamer")),
    ("Faramis", ("faramis", "alchemist"), ("mid_laner", "roamer")),
    ("Badang", ("badang",), ("exp_laner", "roamer")),
    ("Khufra", ("khufra", "munaiyi"), ("roamer",)),
    ("Granger", ("granger", "mike"), ("gold_laner", "jungle")),
    ("Guinevere", ("guinevere",), ("exp_laner", "jungle")),
    ("Esmeralda", ("esmeralda",), ("exp_laner",)),
    ("Terizla", ("terizla",), ("exp_laner",)),
    ("X.Borg", ("xborg", "fireman"), ("exp_laner",)),
    ("Ling", ("ling", "zeo"), ("jungle",)),
    ("Dyrroth", ("dyrroth", "diyasi"), ("exp_laner", "jungle")),
    ("Lylia", ("lylia", "baozhafashi", "mofashaonv"), ("mid_laner",)),
    ("Baxia", ("baxia", "xuanwu"), ("jungle", "roamer")),
    ("Masha", ("masha", "xiongnv"), ("exp_laner",)),
    ("Wanwan", ("wanwan",), ("gold_laner",)),
    ("Silvanna", ("silvanna", "nvqishi"), ("exp_laner",)),
    ("Cecilion", ("cecilion", "couplemage"), ("mid_laner",)),
    ("Carmilla", ("carmilla", "kamila"), ("roamer",)),
    ("Atlas", ("atlas", "atelasi"), ("roamer",)),
    ("Popol and Kupa", ("popol", "popolandkupa", "popolkupa", "bbsheshou"), ("gold_laner", "jungle")),
    ("Yu Zhong", ("yuzhong", "blackdragon", "chong"), ("exp_laner",)),
    ("Luo Yi", ("luoyi", "magneticmage"), ("mid_laner",)),
    ("Benedetta", ("benedetta", "beilanita"), ("exp_laner", "jungle")),
    ("Khaleed", ("khaleed", "desertwarrior"), ("exp_laner", "roamer")),
    ("Barats", ("barats", "longxi"), ("jungle", "exp_laner")),
    ("Brody", ("brody", "chargingshooter"), ("gold_laner",)),
    ("Yve", ("yve", "huatufashi"), ("mid_laner",)),
    ("Mathilda", ("mathilda", "madierda"), ("roamer",)),
    ("Paquito", ("paquito", "pakuite"), ("exp_laner", "jungle")),
    ("Gloo", ("gloo",), ("exp_laner", "roamer")),
    ("Beatrix", ("beatrix", "budika"), ("gold_laner",)),
    ("Phoveus", ("phoveus",), ("exp_laner",)),
    ("Natan", ("natan", "entropy"), ("gold_laner",)),
    ("Aulus", ("aulus",), ("jungle",)),
    ("Aamon", ("aamon",), ("jungle",)),
    ("Valentina", ("valentina", "walundina"), ("mid_laner",)),
    ("Edith", ("edith", "idun"), ("exp_laner", "roamer")),
    ("Floryn", ("floryn", "chloe"), ("roamer",)),
    ("Yin", ("yin",), ("jungle", "exp_laner")),
    ("Melissa", ("melissa", "meilisha"), ("gold_laner",)),
    ("Xavier", ("xavier",), ("mid_laner",)),
    ("Julian", ("julian", "yulian"), ("jungle", "exp_laner", "mid_laner")),
    ("Fredrinn", ("fredrinn", "feiden", "feideng"), ("jungle", "exp_laner")),
    ("Joy", ("joy",), ("jungle", "exp_laner")),
    ("Novaria", ("novaria", "jufa"), ("mid_laner",)),
    ("Arlott", ("arlott",), ("exp_laner", "roamer")),
    ("Ixia", ("ixia", "monixia"), ("gold_laner",)),
    ("Nolan", ("nolan", "nolanosborne"), ("jungle",)),
    ("Cici", ("cici",), ("exp_laner",)),
    ("Chip", ("chip", "weiba"), ("roamer",)),
    ("Zhuxin", ("zhuxin",), ("mid_laner",)),
    ("Suyou", ("suyou", "kaijiacike"), ("jungle", "exp_laner")),
    ("Lukas", ("lukas",), ("exp_laner", "jungle")),
    ("Kalea", ("kalea", "baolishaonv"), ("roamer", "exp_laner")),
    ("Zetian", ("zetian", "wuzetian"), ("mid_laner",)),
    ("Obsidia", ("obsidia",), ("gold_laner",)),
    ("Sora", ("sora", "cirrus"), ("exp_laner", "jungle")),
    ("Marcel", ("marcel", "clemar"), ("roamer",)),
    ("Hirara", ("hirara",), ("jungle",)),
    ("Dori", ("dori", "collie"), ("mid_laner", "roamer")),
)

_ALIAS_TO_ROLES: dict[str, tuple[str, ...]] = {}
_ALIAS_TO_NAME: dict[str, str] = {}

for _display_name, _aliases, _roles in _HERO_ROLE_SPECS:
    _ordered_roles = tuple(gid for gid in ROLE_GROUP_IDS if gid in _roles)
    for _alias in _aliases:
        _ALIAS_TO_ROLES[_alias] = _ordered_roles
        _ALIAS_TO_NAME[_alias] = _display_name

_STRIP_PREFIX_RE = re.compile(r"^(?:next|classic|new|war2)+", re.IGNORECASE)
_STRIP_SUFFIX_RE = re.compile(r"(?:next|new)$", re.IGNORECASE)
_TOKEN_SPLIT_RE = re.compile(r"[^a-z0-9]+")


def _normalize_hero_key(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", value.strip().lower())


def _lookup_key(key: str) -> tuple[str, ...] | None:
    if not key:
        return None
    if key in _ALIAS_TO_ROLES:
        return _ALIAS_TO_ROLES[key]
    stripped = _STRIP_PREFIX_RE.sub("", key)
    if stripped and stripped in _ALIAS_TO_ROLES:
        return _ALIAS_TO_ROLES[stripped]
    stripped_suf = _STRIP_SUFFIX_RE.sub("", stripped or key)
    if stripped_suf and stripped_suf in _ALIAS_TO_ROLES:
        return _ALIAS_TO_ROLES[stripped_suf]
    return None


def canonical_hero_name(hero: str) -> str | None:
    """Return canonical MLBB hero display name for a hero name or internal codename."""
    key = _normalize_hero_key(hero)
    if not key:
        return None
    for cand in (key, _STRIP_PREFIX_RE.sub("", key), _STRIP_SUFFIX_RE.sub("", _STRIP_PREFIX_RE.sub("", key))):
        if cand in _ALIAS_TO_NAME:
            return _ALIAS_TO_NAME[cand]
    return None


def infer_hero_roles(hero: str, pack_id: str = "", name: str = "") -> list[str]:
    """Infer MLBB lane role group IDs (`jungle`, `mid_laner`, `gold_laner`, `exp_laner`, `roamer`).

    Checks the `hero` field first (handling official names, internal MLBB codenames,
    and `next`/`classic`/`new` variants). If `hero` is empty or unrecognized, scans
    tokens in `pack_id` and `name`.
    """
    direct = _lookup_key(_normalize_hero_key(hero))
    if direct is not None:
        return list(direct)

    # Check multi-word hero strings like "Ling (zeo)" or "Yu Zhong - Collector"
    for text in (hero, pack_id, name):
        if not text:
            continue
        tokens = [t for t in _TOKEN_SPLIT_RE.split(text.lower()) if t]
        # Check two-token combinations first (e.g. "yu zhong", "luo yi", "yi sun")
        for idx in range(len(tokens) - 1):
            pair = _lookup_key(tokens[idx] + tokens[idx + 1])
            if pair is not None:
                return list(pair)
        for tok in tokens:
            if len(tok) < 3 and tok != "yss":
                continue
            found = _lookup_key(tok)
            if found is not None:
                return list(found)
    return []
