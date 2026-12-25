"""
Собирает poe_mods_db.json из игровых данных (RePoE, тот же источник, что у Craft of Exile).

  python build_db.py            - скачает свежие mods.json и base_items.json и соберёт базу
  python build_db.py <папка>    - возьмёт уже скачанные файлы из папки
"""
import json
import os
import re
import sys
import urllib.request

BASE_URL = "https://repoe-fork.github.io/"
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "poe_mods_db.json")

# категория -> классы предметов (как в Craft of Exile)
CATEGORIES = [
    ["Body Armours", ["Body Armour"]],
    ["Boots", ["Boots"]],
    ["Gloves", ["Gloves"]],
    ["Helmets", ["Helmet"]],
    ["Jewellery", ["Ring", "Amulet", "Belt"]],
    ["Offhands", ["Shield", "Quiver"]],
    ["One-Handed Weapons", ["One Hand Sword", "Thrusting One Hand Sword", "One Hand Axe",
                            "One Hand Mace", "Sceptre", "Dagger", "Rune Dagger", "Claw", "Wand"]],
    ["Two-Handed Weapons", ["Two Hand Sword", "Two Hand Axe", "Two Hand Mace", "Staff",
                            "Warstaff", "Bow"]],
    ["Jewels", ["Jewel", "Cluster Jewel", "Abyss Jewel"]],
    ["Flasks", ["Life Flask", "Mana Flask", "Hybrid Flask", "Utility Flask"]],
]
CLASS_RENAME = {"AbyssJewel": "Abyss Jewel", "LifeFlask": "Life Flask", "ManaFlask": "Mana Flask",
                "HybridFlask": "Hybrid Flask", "UtilityFlask": "Utility Flask"}
WANTED = {c for _, cl in CATEGORIES for c in cl}
MOD_DOMAINS = {"item", "jewel", "abyss_jewel", "flask", "affliction_jewel"}
# тип генерации в данных игры -> наш тип
GEN_TYPES = {"prefix": "prefix", "suffix": "suffix", "searing_exarch_implicit": "exarch",
             "eater_of_worlds_implicit": "eater", "corrupted": "implicit"}

EXCLUDE_IDS = ("Royale",)  # моды Battle Royale и т.п., которых нет в обычной игре

# Префикс тега влияния для каждого класса: у 2H-оружия свой ('2h_sword_elder'), у 1H - 'sword_elder'
INF_PREFIX = {
    "One Hand Sword": "sword", "Thrusting One Hand Sword": "sword", "Two Hand Sword": "2h_sword",
    "One Hand Axe": "axe", "Two Hand Axe": "2h_axe", "One Hand Mace": "mace", "Two Hand Mace": "2h_mace",
    "Sceptre": "sceptre", "Dagger": "dagger", "Rune Dagger": "rune_dagger", "Claw": "claw",
    "Wand": "wand", "Bow": "bow", "Staff": "staff", "Warstaff": "warstaff", "Shield": "shield",
    "Quiver": "quiver", "Body Armour": "body_armour", "Helmet": "helmet", "Gloves": "gloves",
    "Boots": "boots", "Belt": "belt", "Ring": "ring", "Amulet": "amulet",
}
# (суффикс тега в данных игры, название в клиенте)
INFLUENCES = [["shaper", "Shaper"], ["elder", "Elder"], ["crusader", "Crusader"],
              ["basilisk", "Hunter"], ["eyrie", "Redeemer"], ["adjudicator", "Warlord"]]


def load(raw_dir, name):
    path = os.path.join(raw_dir, name)
    if not os.path.exists(path):
        print("Downloading", name)
        urllib.request.urlretrieve(BASE_URL + name, path)
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def clean(text: str) -> str:
    text = re.sub(r"\[[^\]|]*\|([^\]]*)\]", r"\1", text)  # [Support...|Name] -> Name
    text = re.sub(r"\[([^\]]*)\]", r"\1", text)
    # в игре у поддержек нет слова Support на конце: "...Level 20 Fortify"
    text = re.sub(r"(Supported by Level \(?\d+(?:-\d+)?\)? .+?) Support$", r"\1", text, flags=re.M)
    return text.replace("\r", "").strip()


ATTR_TAGS = {"str_dex_armour": "str_dex", "str_int_armour": "str_int", "dex_int_armour": "dex_int",
             "str_armour": "str", "dex_armour": "dex", "int_armour": "int"}
ATTR_REQ = {(1, 0, 0): "str", (0, 1, 0): "dex", (0, 0, 1): "int",
            (1, 1, 0): "str_dex", (1, 0, 1): "str_int", (0, 1, 1): "dex_int"}


def attr_of(b):
    """Тип атрибутов базы: str, str_int, str_dex, dex, dex_int, int (или None, если не применимо).
    У брони берём из тегов, у оружия и бижутерии - из требований к атрибутам."""
    for t in b["tags"]:
        if t in ATTR_TAGS:
            return ATTR_TAGS[t]
    r = b.get("requirements") or {}
    key = tuple(int(bool(r.get(k))) for k in ("strength", "dexterity", "intelligence"))
    return ATTR_REQ.get(key)


def class_of(b):
    c = CLASS_RENAME.get(b["item_class"], b["item_class"])
    if c == "Jewel" and b["domain"] == "affliction_jewel":
        c = "Cluster Jewel"
    return c


def main():
    raw_dir = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(OUT), "raw")
    os.makedirs(raw_dir, exist_ok=True)
    mods = load(raw_dir, "mods.json")
    bases = load(raw_dir, "base_items.json")
    clusters = load(raw_dir, "cluster_jewels.json")
    translations = load(raw_dir, "stat_translations.json")

    out_mods = []
    for mid, m in mods.items():
        typ = GEN_TYPES.get(m["generation_type"])
        if typ is None or m["domain"] not in MOD_DOMAINS or not m.get("text") or not m["groups"]:
            continue
        if typ in ("prefix", "suffix") and (not m["name"] or m.get("is_essence_only")):
            continue
        if any(bad in mid for bad in EXCLUDE_IDS):  # остатки отключённых событий
            continue
        w = [[x["tag"], x["weight"]] for x in m["spawn_weights"]]
        if not any(x[1] > 0 for x in w):
            continue
        text = clean(m["text"])
        # Eldritch-имплисты "присутствия": в игре и в Craft of Exile это отдельные моды с условием
        if typ in ("exarch", "eater"):
            if "UniquePresence" in mid:
                text = "While a Unique Enemy is in your Presence, " + text
            elif "PinnaclePresence" in mid:
                text = "While a Pinnacle Atlas Boss is in your Presence, " + text
        out_mods.append({"id": mid, "name": m["name"], "type": typ, "dom": m["domain"],
                         "lvl": m["required_level"], "text": text,
                         "group": m["groups"][0], "w": w})

    classes = {}
    for b in bases.values():
        if b["release_state"] != "released":
            continue
        cls = class_of(b)
        if cls not in WANTED or b["domain"] not in MOD_DOMAINS:
            continue
        classes.setdefault(cls, []).append(
            {"name": b["name"], "ilvl": b["drop_level"], "tags": b["tags"], "dom": b["domain"],
             "attr": attr_of(b)})
    for lst in classes.values():
        lst.sort(key=lambda x: (-x["ilvl"], x["name"]))

    # кластерные джевелы: у каждого размера свои типы энчанта; тип задаёт тег, по которому
    # игра выбирает набор модов (Attack Damage, Bow Damage, Life, ...)
    used = {t for m in out_mods for t, w in m["w"] if w > 0 and t.startswith("affliction_")}
    cluster = {}
    for c in clusters.values():
        cluster[c["name"]] = sorted(
            ({"name": p["name"], "tag": p["tag"]} for p in c["passive_skills"] if p["tag"] in used),
            key=lambda e: e["name"])

    # поясняющие строки игры под модами, например "(Attributes are Strength, Dexterity, and
    # Intelligence)": это не часть мода, при разборе предмета их надо пропускать
    reminders = sorted({ln.strip() for e in translations for v in e.get("English", [])
                        for ln in [(v.get("reminder_text") or "").split(chr(10))[0].strip()]
                        if ln.startswith("(")})

    # строки модов карт: normal - карты T1-16 (и общие), t17 - Т17
    map_mods, seen = [], set()
    for mid, m in mods.items():
        if m["domain"] != "area" or m["generation_type"] not in ("prefix", "suffix") or not m.get("text"):
            continue
        tags = {x["tag"] for x in m["spawn_weights"] if x["weight"] > 0}
        groups = []
        if tags & {"low_tier_map", "mid_tier_map", "top_tier_map", "default"}:
            groups.append("normal")
        if "uber_tier_map" in tags:
            groups.append("t17")
        if any(t.startswith("has_uber_map") for t in tags):  # особые моды T16.5 (ослабленные Т17)
            groups.append("t165")
        # uber-моды без веса выпадения в данных: всё равно показываем, чтобы их можно было запретить
        if mid.startswith("MapUber") and not tags and "[DNT]" not in m["text"]:
            groups.append("uberx")
        for g in groups:
            for line in clean(m["text"]).split(chr(10)):
                if (line, g) not in seen:
                    seen.add((line, g))
                    map_mods.append({"text": line, "g": g})

    cats = [[n, [c for c in cl if c in classes]] for n, cl in CATEGORIES]
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump({"categories": cats, "classes": classes, "mods": out_mods,
                   "inf_prefix": INF_PREFIX, "influences": INFLUENCES, "cluster": cluster,
                   "reminders": reminders, "map_mods": map_mods},
                  f, ensure_ascii=False, separators=(",", ":"))
    print(f"Done: {len(classes)} classes, {sum(map(len, classes.values()))} bases, "
          f"{len(out_mods)} mods -> {OUT}")


if __name__ == "__main__":
    main()
