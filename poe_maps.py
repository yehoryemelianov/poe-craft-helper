"""Map crafting: the list of map mod effects and the check of a copied map.

A map passes if it has NO banned mods and meets every minimum (quantity, rarity,
pack size, etc.)."""
import re

from poe_core import NUM, ROLL_RANGE, _loose, _norm_line, parse_mods

# setting key -> name of the property line in the map text
PROPS = [("quantity", "Item Quantity"), ("rarity", "Item Rarity"), ("packsize", "Monster Pack Size"),
         ("maps", "More Maps"), ("currency", "More Currency"), ("scarabs", "More Scarabs")]
PROP_RE = re.compile(r"^(" + "|".join(name for _, name in PROPS) + r")\s*:\s*\+?(\d+)%", re.M)
# bonus lines of a mod (quantity/rarity/pack): not an effect, no reason to ban them
BONUS = re.compile(r"increased (rarity of items found|quantity of items found|pack size|atlas drops)"
                   r"|found items have|more (maps|scarabs|currency|threads) found", re.I)


def line_key(line):
    """Effect key: ignores numbers, game notes and singular/plural differences."""
    return _loose(_norm_line(ROLL_RANGE.sub("", line)))


def vocabulary(db):
    """[{key, label, normal, t165, t17, bonus}] - unique map mod effects."""
    out = {}
    for m in db.get("map_mods", []):
        key = line_key(m["text"])
        e = out.setdefault(key, {"key": key, "label": NUM.sub("#", m["text"]), "normal": False,
                                 "t17": False, "t165": False, "uberx": False,
                                 "bonus": bool(BONUS.search(m["text"]))})
        e[m["g"]] = True
    return sorted(out.values(), key=lambda e: e["label"].lower())


def parse_props(text):
    names = {name: key for key, name in PROPS}
    return {names[n]: int(v) for n, v in PROP_RE.findall(text)}


def props_summary(props):
    short = {"quantity": "Q", "rarity": "R", "packsize": "P", "maps": "Maps", "currency": "Cur",
             "scarabs": "Scar"}
    return " · ".join(f"{short[k]} {props[k]}%" for k, _ in PROPS if k in props)


def check_map(text, banned, custom, mins, known, trace=None):
    """(ok, code, data). ok: True - stop, False - keep rolling, None - not a map /
    could not read. banned - keys of banned effects, custom - banned text fragments,
    mins - {property: minimum}, known - keys of all known effects."""
    t = trace.append if trace is not None else (lambda _s: None)
    if not re.search(r"^Item Class:\s*Maps?\b", text, re.M):
        return None, "map_not_map", {}
    if re.search(r"^Unidentified\s*$", text, re.M):
        return False, "map_unid", {}
    if re.search(r"^Rarity:\s*Normal\s*$", text, re.M):
        return False, "map_normal", {}
    mods = [m for m in parse_mods(text) if m[0] in ("prefix", "suffix", "implicit")]
    explicit = [m for m in mods if m[0] in ("prefix", "suffix")]
    if not explicit:
        return None, "unreadable", {}
    props = parse_props(text)
    summary = props_summary(props)
    t(f"  map properties: {props}")
    custom = [c.lower() for c in custom if c.strip()]
    bad, unknown = [], []
    for m in mods:
        for line in m[1]:
            key = line_key(line)
            hit = key in banned or any(c in line.lower() for c in custom)
            if hit:
                bad.append(ROLL_RANGE.sub("", line))
            if m[0] != "implicit" and key not in known and not BONUS.search(line):
                unknown.append(line)
            t(f"  {m[0]} «{m[2]}»: {line} -> {'BANNED' if hit else 'ok'}"
              f"{'' if key in known else '  (not in the map mod list)'}")
    if bad:
        return False, "map_banned", {"what": "; ".join(bad)[:110], "props": summary}
    low = [f"{name} {props.get(k, 0)}% < {mins[k]}%" for k, name in PROPS
           if mins.get(k) and props.get(k, 0) < mins[k]]
    if low:
        return False, "map_low", {"what": "; ".join(low), "props": summary}
    if unknown:  # do not stay silent: the user must check an unknown line by eye
        return True, "map_ok_unknown", {"what": "; ".join(unknown)[:110], "props": summary}
    return True, "map_ok", {"props": summary}
