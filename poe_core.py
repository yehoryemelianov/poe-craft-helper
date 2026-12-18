"""Core logic: mod database, tiers, influences, parsing the copied item, stop conditions, logging."""
import ctypes
import difflib
import json
import os
import queue
import re
import sys
import threading
import time
import unicodedata

MODE_ONLY = "only"   # only the selected mods; no other mods may be on the item
MODE_ANY = "any"     # other mods do not matter

NUM = re.compile(r"\(?\d+(?:\.\d+)?(?:-\d+(?:\.\d+)?)?\)?")
VAL = re.compile(r"\((-?\d+(?:\.\d+)?)-(-?\d+(?:\.\d+)?)\)|(-?\d+(?:\.\d+)?)")
ROLL_RANGE = re.compile(r"(?<=\d)\(-?\d+(?:\.\d+)?--?\d+(?:\.\d+)?\)")  # 172(170-179)% -> 172%
# mod header in Ctrl+Alt+C output; Prefix/Suffix/Implicit may be preceded by a qualifier
# (Fractured, Master Crafted, Searing Exarch, ...)
MOD_HEADER = re.compile(r"^\{\s*(?:(?P<q>[A-Za-z' ]+?)\s+)?(?P<k>Implicit|Prefix|Suffix)\s+Modifier", re.I)
ANY_HEADER = re.compile(r"^\{.*Modifier.*\}\s*$", re.I)

APPDATA = os.path.join(os.environ.get("APPDATA", "."), "PoECraftHelper")
LOG_PATH = os.path.join(APPDATA, "log.txt")


# ---------------- log ----------------
_logq = queue.Queue()


def log(msg):
    """Writes a line to the log (in a separate thread so the mouse hook is not slowed down)."""
    _logq.put((time.time(), msg))


def _log_writer():
    try:
        os.makedirs(APPDATA, exist_ok=True)
        if os.path.exists(LOG_PATH) and os.path.getsize(LOG_PATH) > 3_000_000:
            os.replace(LOG_PATH, LOG_PATH + ".old")
    except Exception:
        pass
    while True:
        ts, msg = _logq.get()
        try:
            with open(LOG_PATH, "a", encoding="utf-8") as f:
                stamp = time.strftime("%H:%M:%S", time.localtime(ts)) + f".{int(ts * 1000) % 1000:03d}"
                f.write(f"{stamp} {msg}\n")
        except Exception:
            pass


threading.Thread(target=_log_writer, daemon=True).start()


def resource_path(name):
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, name)


REMINDERS = set()  # game reminder lines (from the database), see parse_mods


def load_db():
    try:
        with open(resource_path("poe_mods_db.json"), encoding="utf-8") as f:
            db = json.load(f)
        REMINDERS.update(db.get("reminders", []))
        return db
    except Exception:
        return None


# ---------------- database: mods and tiers ----------------
def spawn_info(mod, tags):
    """(weight, matched tag): the first matching tag in the list wins, as in the game."""
    for tag, weight in mod["w"]:
        if tag in tags:
            return weight, tag
    return 0, None


def influence_tags(db, cls, influences):
    pref = db["inf_prefix"].get(cls)
    return {f"{pref}_{i}" for i in influences} if pref else set()


def groups_for(db, cls, base, ilvl, influences=(), extra_tags=()):
    """{(group, type): {"mods": [T1..Tn], "inf": influence id or None}} - only mods that can
    roll on this base (including influences) and are available at this ilvl."""
    tags = set(base["tags"]) | {"default"} | influence_tags(db, cls, influences) | set(extra_tags)
    inf_by_tag = {t: i for i in influences for t in influence_tags(db, cls, [i])}
    groups = {}
    for m in db["mods"]:
        if m["dom"] != base["dom"]:
            continue
        weight, tag = spawn_info(m, tags)
        if weight > 0:
            # one game group can combine different mods (Armour/Evasion/ES, different gem supports,
            # Fire/Cold/...): each has its own tiers, so split them by mod text
            gk = m["group"] + "|" + _loose("\n".join(_template(m["text"])))
            g = groups.setdefault((gk, m["type"]), {"mods": [], "inf": None})
            g["mods"].append(m)
            if tag in inf_by_tag:
                g["inf"] = inf_by_tag[tag]
    res = {}
    for key, g in groups.items():
        # tiers are ordered by level; on ties (eldritch implicits) by the size of the values
        g["mods"].sort(key=lambda x: (-x["lvl"], -_top_value(x["text"])))
        if any(x["lvl"] <= ilvl for x in g["mods"]):
            res[key] = g
    return res


def _top_value(text):
    nums = [abs(float(b or s)) for _a, b, s in VAL.findall(text)]
    return sum(nums)


IMPLICIT_TYPES = ("exarch", "eater", "implicit")
SECTION_NAMES = {"exarch": "SEARING EXARCH", "eater": "EATER OF WORLDS", "implicit": "CORRUPTED"}


def section_of(key, g, inf_names):
    """Section name in the mod list (like the ELDER / CRUSADER blocks in Craft of Exile)."""
    if key[1] in SECTION_NAMES:
        return SECTION_NAMES[key[1]]
    return inf_names[g["inf"]].upper() if g["inf"] else "STANDARD"


def group_label(g, inf_names=None):
    return NUM.sub("#", g["mods"][0]["text"].replace("\n", " / "))


def tier_text(m):
    return m["text"].replace("\n", " / ")


# ---------------- stop conditions ----------------
def _ranges_of(text):
    """Value ranges in the mod text, as absolute values in ascending order: "reduced" mods store
    (15-11) in the game data, but the item shows them in ascending order."""
    out = []
    for line in text.splitlines():
        for a, b, single in VAL.findall(line):
            lo, hi = (abs(float(a)), abs(float(b))) if single == "" else (abs(float(single)),) * 2
            out.append((min(lo, hi), max(lo, hi)))
    return out


ZERO_WIDTH = re.compile("[​-‏⁠﻿]")
TAIL_NOTE = re.compile(r"\s+[—–]\s+.*$")  # " - Unscalable Value" and other game notes
TAIL_TAG = re.compile(r"\s*\((?:crafted|fractured|implicit|enchant|synthesised|desecrated)\)\s*$", re.I)


def _norm_line(ln):
    """Normalises a mod line (from the database or from the game): removes invisible characters,
    game notes, numbers and a trailing "Support"."""
    ln = unicodedata.normalize("NFKC", ln).replace(" ", " ")
    ln = ZERO_WIDTH.sub("", ln).strip()
    ln = TAIL_NOTE.sub("", ln)
    ln = TAIL_TAG.sub("", ln)
    ln = NUM.sub("#", ln.strip())
    ln = re.sub(r"\s+Support$", "", ln)  # "...Level # Fortify Support" and "...Level # Fortify" are the same
    return re.sub(r"\s+", " ", ln).strip().lower()


def _loose(s):
    """Group key that ignores singular/plural (Enemy = Enemies, Charge = Charges)."""
    out = []
    for w in re.findall(r"[#\w'%+-]+", s):
        if w in ("a", "an"):  # "an additional Target" (1) and "# additional Targets" are the same mod
            w = "#"
        w = re.sub(r"ies$", "y", w) if len(w) > 4 else w
        out.append(w[:-1] if len(w) > 3 and w.endswith("s") else w)
    return " ".join(out)


def _template(text):
    return tuple(_norm_line(ln) for ln in text.splitlines() if ln.strip())


def _qn(s):
    """Mod name, ignoring differences in apostrophes and case."""
    return re.sub(r"[’‘`´]", "'", s).strip().casefold()


def make_accepted(all_groups, key, n):
    """Accepts the selected tier and every better one (T1..Tn). Returns a list of matching rules."""
    mods = all_groups[key]["mods"]
    taken, rest = mods[: n + 1], mods[n + 1:]
    rest_names = {(m["type"], m["name"]) for m in rest}
    others = {(m["type"], m["name"])
              for k, g in all_groups.items() if k != key for m in g["mods"]}
    rules = []
    for m in taken:
        nm = (m["type"], m["name"])
        rng = _ranges_of(m["text"])
        rules.append({
            "type": m["type"], "name": m["name"], "tier": mods.index(m) + 1,
            "unique": nm not in others,            # the name is unique, so the name alone is enough
            "tmpl": _template(m["text"]),
            "all_ranges": rng,                     # value ranges of this tier
            "ranges": rng if nm in rest_names else None,  # several tiers share the name, so values are required
        })
    return rules


def _norm_lines(lines):
    return [ROLL_RANGE.sub("", ln) for ln in lines]


def _in_ranges(vals, rng):
    return len(vals) == len(rng) and all(lo <= v <= hi for v, (lo, hi) in zip(vals, rng))


def match_detail(rule, mod):
    """(matched?, details). A mod counts as wanted if:
       A) the name and text match (and the values, if several tiers share the name), or
       B) the name is unique among the mods of the item/base (the name is enough), or
       C) the text matches and the values fall within the tier's range (name ignored)."""
    typ, lines, name = mod[0], mod[1], mod[2]
    info = {"type_ok": typ == rule["type"], "name_ok": _qn(name) == _qn(rule["name"])}
    if not info["type_ok"]:
        return False, info
    lines = _norm_lines(lines)
    got = _template("\n".join(lines))
    if got == rule["tmpl"]:
        ratio = 1.0
    elif len(got) == len(rule["tmpl"]):
        ratio = difflib.SequenceMatcher(None, " | ".join(got), " | ".join(rule["tmpl"])).ratio()
    else:
        ratio = 0.0
    tmpl_ok = ratio == 1.0  # fuzzy matches are NOT accepted (Fire/Cold, Fortify/Momentum, etc.)
    vals = [abs(float(x)) for x in re.findall(r"-?\d+(?:\.\d+)?", "\n".join(lines))]
    vals_ok = _in_ranges(vals, rule["all_ranges"])
    info.update(tmpl_ratio=round(ratio, 3), tmpl_ok=tmpl_ok, vals=vals, vals_ok=vals_ok)
    if info["name_ok"]:
        if tmpl_ok:
            if rule["ranges"] is None or vals_ok or len(vals) != len(rule["ranges"]):
                return True, info
        elif rule["unique"] and rule["ranges"] is None:
            return True, info
    if tmpl_ok and vals_ok:
        return True, info
    return False, info


def rule_matches(rule, mod):
    return match_detail(rule, mod)[0]


# ---------------- parsing the item from the clipboard ----------------
def parse_mods(text, unknown=None):
    """[(type, [lines], name)] for the item's mods (needs the Ctrl+Alt+C text).
    Headers that could not be parsed go into unknown (for the log)."""
    mods, cur = [], None
    in_rem = False  # inside a multi-line reminder (waiting for the line that closes the bracket)
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("{") and ANY_HEADER.match(line):
            cur, in_rem = None, False
            m = MOD_HEADER.match(line)
            if m:
                nm = re.search(r'"([^"]+)"', line)
                kind = m.group("k").lower()
                q = (m.group("q") or "").lower()
                if kind == "implicit":  # eldritch implicits are told apart by their source
                    kind = "exarch" if "exarch" in q else "eater" if "eater" in q else "implicit"
                cur = (kind, [], nm.group(1) if nm else "")
                mods.append(cur)
            elif unknown is not None:
                unknown.append(line)
            continue
        if line.startswith("--------"):
            cur, in_rem = None, False
            continue
        if cur is not None and line:
            if in_rem:
                in_rem = not line.endswith(")")
                continue
            # reminder lines in brackets ("(Attributes are Strength, Dexterity, and Intelligence)",
            # "(Recently refers to the past 4 seconds)") are not part of the mod, but "(10-20)% ..." is
            if line.startswith("(") and (line in REMINDERS or (
                    line.endswith(")") and not re.match(r"^\(\d", line))):
                in_rem = not line.endswith(")")
                continue
            cur[1].append(line)
    return mods


def check(text, wanted, mode, targets=None, trace=None, logic="any"):
    """Checks the item. Returns (ok, code, data): ok is True/False/None (None - could not read).

    targets - list of targets, each target = a list of rules from make_accepted (a target is hit
    if any of its rules matches). logic: "any" - any target is enough, "all" - all are required.
    mode: "any" - other mods do not matter, "only" - no other mods may be on the item.
    Without targets, the text `wanted` is searched for among prefixes/suffixes. trace - list of log lines."""
    unknown = []
    mods = parse_mods(text, unknown)
    t = trace.append if trace is not None else (lambda _s: None)
    for u in unknown:
        t(f"  ! unrecognised mod header: {u}")
    if not mods:
        t("  ! no mods found in the text")
        return None, "unreadable", {}
    explicit = [m for m in mods if m[0] in ("prefix", "suffix")]
    n = len(explicit)
    w = wanted.lower().strip()
    if not targets:
        targets = []
    hits, near = [], []          # hits[i] - item mods that matched target i
    if targets:
        for ti, rules in enumerate(targets):
            hits.append([])
            if not rules:
                t(f"  target {ti + 1}: this base cannot roll this mod - skipped")
                continue
            for m in mods:
                res = [match_detail(r, m) for r in rules]
                hit = any(ok for ok, _ in res)
                if not hit and any(i["name_ok"] and i.get("vals_ok") and i.get("tmpl_ratio", 0) >= 0.8
                                   for _, i in res):
                    near.append(m)
                best = max(res, key=lambda x: (x[0], x[1].get("tmpl_ratio", 0), x[1]["name_ok"]))[1]
                t(f"  target {ti + 1}: mod {m[0]} «{m[2]}» {m[1]} -> {'MATCH' if hit else 'no'}  "
                  f"(best rule: {best})")
                if hit:
                    hits[ti].append(m)
    else:
        hits.append([m for m in explicit if w and any(w in ln.lower() for ln in m[1])])
        for m in explicit:
            t(f"  mod {m[0]} «{m[2]}» {m[1]} -> {'MATCH' if m in hits[0] else 'no'}  (text search «{w}»)")

    got = [bool(h) for h in hits]
    ok = all(got) if logic == "all" else any(got)
    if not ok:
        if near:
            t(f"  ! SIMILAR mod not recognised (text format?): {near}")
            return False, "near", {"n": n}
        if logic == "all" and any(got):
            return False, "missing_all", {"found": sum(got), "total": len(got)}
        return False, "not_found", {"n": n}

    implicit_only = bool(targets) and all(r[0]["type"] in IMPLICIT_TYPES for r in targets)
    if mode == "only" and not implicit_only:  # the "only selected" mode does not apply to implicits
        wanted_ids = {id(m) for h in hits for m in h}
        foreign = [m for m in explicit if id(m) not in wanted_ids]
        if foreign:
            what = "; ".join(TAIL_NOTE.sub("", ZERO_WIDTH.sub("", m[1][0])) for m in foreign if m[1])
            return False, "foreign", {"n": len(foreign), "what": what[:110]}
        return True, "only_ok", {"n": n}
    return True, "found", {"n": n}


# ---------------- the item being rolled ----------------
INF_LINES = {"Shaper Item": "shaper", "Elder Item": "elder", "Crusader Item": "crusader",
             "Hunter Item": "basilisk", "Redeemer Item": "eyrie", "Warlord Item": "adjudicator"}
_BASE_INDEX = {}


def _base_index(db):
    if id(db) not in _BASE_INDEX:
        idx = {}
        for cls, lst in db["classes"].items():
            for b in lst:
                idx.setdefault(b["name"], (cls, b))
        _BASE_INDEX[id(db)] = idx
    return _BASE_INDEX[id(db)]


def parse_item_context(db, text):
    """Detects the item's base, ilvl and influences from its text. None if the base is not found.
    Needed so a target works on any base: each base has its own tier table."""
    head = []
    for ln in text.splitlines():
        ln = ln.strip()
        if ln.startswith("--------"):
            break
        if not ln.startswith(("Item Class:", "Rarity:")):
            head.append(ln)
    idx = _base_index(db)
    found = [name for name in idx if any(name in h for h in head)]
    if not found:
        return None
    name = max(found, key=len)  # longest match (Cobalt Jewel, not Jewel)
    cls, base = idx[name]
    m = re.search(r"^Item Level:\s*(\d+)", text, re.M)
    infl = [INF_LINES[ln.strip()] for ln in text.splitlines() if ln.strip() in INF_LINES]
    return {"cls": cls, "base": base, "ilvl": int(m.group(1)) if m else 100, "infl": infl[:2]}


def resolve_target(db, target, ctx, cache):
    """Target rules for a specific item: the mod and tier number are kept, but the tier list comes
    from the item's base. Without context (base not detected) - the rules saved when it was added."""
    if not ctx:
        return target["rules"]
    extra = tuple(target.get("extra", ())) if ctx["cls"] == "Cluster Jewel" else ()
    ck = (ctx["cls"], ctx["base"]["name"], ctx["ilvl"], tuple(ctx["infl"]), extra)
    if ck not in cache:
        cache[ck] = groups_for(db, ctx["cls"], ctx["base"], ctx["ilvl"], ctx["infl"], extra)
    groups = cache[ck]
    if target["key"] not in groups:
        return []
    return make_accepted(groups, target["key"], target["best"] - 1)


# ---------------- game window ----------------
def poe_is_foreground():
    """True if the Path of Exile window is active (class POEWindowClass or title Path of Exile)."""
    try:
        hwnd = _user32.GetForegroundWindow()
        if not hwnd:
            return False
        cls = ctypes.create_unicode_buffer(128)
        _user32.GetClassNameW(hwnd, cls, 128)
        if cls.value == "POEWindowClass":
            return True
        title = ctypes.create_unicode_buffer(256)
        _user32.GetWindowTextW(hwnd, title, 256)
        return title.value.startswith("Path of Exile")
    except Exception:
        return True  # could not tell - behave as before


# ---------------- copying the item ----------------
_user32 = ctypes.windll.user32 if os.name == "nt" else None
KEYEVENTF_KEYUP, KEYEVENTF_SCANCODE = 0x0002, 0x0008
SC_CTRL, SC_ALT, SC_C = 0x1D, 0x38, 0x2E  # hardware scan codes: independent of keyboard layout


def _key(scan, up=False):
    _user32.keybd_event(0, scan, KEYEVENTF_SCANCODE | (KEYEVENTF_KEYUP if up else 0), 0)


def copy_item(gap=0.03):
    """Ctrl+Alt+C: local copy of the item to the clipboard (no server action).
    gap - pause between key presses: smaller = faster, larger = more reliable."""
    for sc in (SC_CTRL, SC_ALT, SC_C):
        _key(sc)
        time.sleep(gap)
    time.sleep(gap * 1.6)
    for sc in (SC_C, SC_ALT, SC_CTRL):
        _key(sc, up=True)
        time.sleep(gap)
