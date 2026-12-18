"""Unit tests for the item parser and the stop-condition logic in poe_core.

They use hand-written item texts in the Ctrl+Alt+C format and a tiny synthetic
tier table, so they need neither the game nor poe_mods_db.json.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from poe_core import _loose, _ranges_of, check, make_accepted, parse_mods  # noqa: E402

BOOTS = """Item Class: Boots
Rarity: Rare
Doom Track
Slink Boots
--------
Evasion Rating: 200
--------
Item Level: 84
--------
{ Implicit Modifier }
+20(15-25) to maximum Life
--------
{ Prefix Modifier "Cheetah's" (Tier: 2) \u2014 Speed }
30% increased Movement Speed
{ Suffix Modifier "of the Kaleidoscope" (Tier: 1) \u2014 Elemental, Resistance }
+15(13-16)% to all Elemental Resistances
(Elemental Resistances are Fire, Cold and Lightning Resistance)
"""

# Synthetic tier table: one suffix group with three tiers sharing the same name
RES_KEY = ("all_res", "suffix")
SPEED_KEY = ("speed", "prefix")


def _mod(typ, name, text, lvl):
    return {"type": typ, "name": name, "text": text, "lvl": lvl}


GROUPS = {
    RES_KEY: {"inf": None, "mods": [
        _mod("suffix", "of the Kaleidoscope", "+(13-16)% to all Elemental Resistances", 60),
        _mod("suffix", "of the Kaleidoscope", "+(9-12)% to all Elemental Resistances", 36),
        _mod("suffix", "of the Kaleidoscope", "+(5-8)% to all Elemental Resistances", 12),
    ]},
    SPEED_KEY: {"inf": None, "mods": [
        _mod("prefix", "Cheetah's", "30% increased Movement Speed", 55),
        _mod("prefix", "Gazelle's", "25% increased Movement Speed", 40),
    ]},
}


def test_parse_mods_reads_type_name_and_lines():
    mods = parse_mods(BOOTS)
    assert [m[0] for m in mods] == ["implicit", "prefix", "suffix"]
    assert mods[1][2] == "Cheetah's"
    assert mods[2][2] == "of the Kaleidoscope"
    assert mods[1][1] == ["30% increased Movement Speed"]


def test_parse_mods_skips_reminder_text():
    suffix = parse_mods(BOOTS)[2]
    assert suffix[1] == ["+15(13-16)% to all Elemental Resistances"]


def test_parse_mods_detects_eldritch_implicits():
    text = "{ Searing Exarch Implicit Modifier (Lesser) }\n10% increased Attack Speed\n"
    assert parse_mods(text)[0][0] == "exarch"


def test_parse_mods_reports_unknown_headers():
    unknown = []
    parse_mods("{ Unique Modifier }\nSomething\n", unknown)
    assert unknown == ["{ Unique Modifier }"]


def test_ranges_are_absolute_and_ascending():
    assert _ranges_of("(15-11)% reduced Mana Cost") == [(11.0, 15.0)]
    assert _ranges_of("+(13-16)% to all Elemental Resistances") == [(13.0, 16.0)]


def test_loose_ignores_plural():
    assert _loose("# additional Targets") == _loose("an additional Target")
    assert _loose("Enemies") == _loose("Enemy")


def test_check_text_search_found_and_not_found():
    assert check(BOOTS, "movement speed", "any")[:2] == (True, "found")
    assert check(BOOTS, "attack speed", "any")[:2] == (False, "not_found")


def test_check_unreadable_text():
    ok, code, _ = check("not an item", "life", "any")
    assert ok is None and code == "unreadable"


def test_target_accepts_selected_tier():
    rules = make_accepted(GROUPS, RES_KEY, 0)  # T1 only
    assert check(BOOTS, "", "any", targets=[rules])[:2] == (True, "found")


def test_target_rejects_lower_tier_with_same_name():
    low_roll = BOOTS.replace("+15(13-16)%", "+10(9-12)%").replace("(Tier: 1)", "(Tier: 2)")
    rules = make_accepted(GROUPS, RES_KEY, 0)  # T1 only, T2 shares the name
    assert check(low_roll, "", "any", targets=[rules])[0] is False
    rules = make_accepted(GROUPS, RES_KEY, 1)  # T1..T2
    assert check(low_roll, "", "any", targets=[rules])[0] is True


def test_only_mode_rejects_foreign_mods():
    rules = make_accepted(GROUPS, RES_KEY, 0)
    ok, code, data = check(BOOTS, "", "only", targets=[rules])
    assert (ok, code) == (False, "foreign")
    assert "Movement Speed" in data["what"]


def test_all_logic_needs_every_target():
    res = make_accepted(GROUPS, RES_KEY, 0)
    speed = make_accepted(GROUPS, SPEED_KEY, 0)
    assert check(BOOTS, "", "any", targets=[res, speed], logic="all")[:2] == (True, "found")
    no_speed = BOOTS.replace("30% increased", "25% increased").replace("Cheetah's", "Gazelle's")
    ok, code, data = check(no_speed, "", "any", targets=[res, speed], logic="all")
    assert (ok, code) == (False, "missing_all")
    assert data == {"found": 1, "total": 2}
