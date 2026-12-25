"""Список иконок режимов для главного экрана и настроек. Сами картинки лежат в assets/modes/<id>.png."""

import unicodedata

DEFAULT_ICONS: dict[str, str] = {"normal": "exalted_orb", "map": "map_t16"}
CUSTOM_ICON = "custom"  # своя картинка пользователя: в ICONS не входит, файл лежит рядом с settings.json


def _icon_id(title: str) -> str:
    """Имя PNG без расширения: «Jeweller's Orb» -> jewellers_orb, «Mjölner» -> mjolner."""
    plain = "".join(ch for ch in unicodedata.normalize("NFD", title) if not unicodedata.combining(ch))
    return plain.lower().replace("'", "").replace(" ", "_")


def _icons(*titles: str) -> tuple[tuple[str, str], ...]:
    return tuple((_icon_id(title), title) for title in titles)


# (ключ локали, ((id, название), ...)) в порядке показа
ICON_GROUPS: tuple[tuple[str, tuple[tuple[str, str], ...]], ...] = (
    ("ig_currency", _icons(
        "Divine Orb", "Exalted Orb", "Orb of Annulment", "Regal Orb", "Orb of Augmentation",
        "Orb of Transmutation", "Orb of Scouring", "Orb of Alchemy", "Vaal Orb", "Blessed Orb",
        "Ancient Orb", "Mirror of Kalandra", "Fracturing Orb", "Orb of Fusing", "Chromatic Orb",
        "Jeweller's Orb", "Orb of Chance", "Eternal Orb", "Awakener's Orb", "Orb of Dominance",
    )),
    ("ig_craft", _icons(
        "Deafening Essence of Greed", "Deafening Essence of Woe", "Essence of Horror",
        "Essence of Delirium", "Remnant of Corruption", "Pristine Fossil", "Dense Fossil",
        "Faceted Fossil", "Fractured Fossil", "Prime Chaotic Resonator", "Blacksmith's Whetstone",
        "Armourer's Scrap", "Gemcutter's Prism", "Glassblower's Bauble", "Grand Eldritch Ember",
        "Grand Eldritch Ichor", "Eldritch Chaos Orb", "Eldritch Exalted Orb", "Maven's Orb",
        "Tempering Orb",
    )),
    ("ig_weapon", _icons(
        "Voidforge", "Atziri's Disfavour", "The Saviour", "Paradoxica", "Vaal Axe", "Harbinger Bow",
        "Spine Bow", "Jewelled Foil", "Karui Chopper", "Ambusher", "Vaal Sceptre", "Void Sceptre",
        "Profane Wand", "Opal Wand", "Prophecy Wand", "Exquisite Blade", "Coronal Maul",
        "Kaom's Primacy", "Mjölner",
    )),
    ("ig_armour", _icons(
        "Vaal Regalia", "Glorious Plate", "Hubris Circlet", "Royal Burgonet", "Lion Pelt",
        "Eternal Burgonet", "Titanium Spirit Shield", "Pinnacle Tower Shield", "Titan Gauntlets",
        "Sorcerer Gloves", "Sorcerer Boots", "Titan Greaves", "Spiked Gloves", "Assassin's Garb",
        "Zodiac Leather", "Sadist Garb", "Crown of the Inward Eye", "Shavronne's Wrappings",
        "Kaom's Heart", "Aegis Aurora",
    )),
    ("ig_jewel", _icons(
        "Headhunter", "Mageblood", "Marble Amulet", "Blue Pearl Amulet", "Amber Amulet", "Opal Ring",
        "Steel Ring", "Vermillion Ring", "Diamond Ring", "Unset Ring", "Kalandra's Touch",
        "Crystal Belt", "Leather Belt", "Watcher's Eye", "Prismatic Jewel", "Cobalt Jewel",
        "Crimson Jewel", "Viridian Jewel", "Timeless Jewel", "Medium Cluster Jewel",
        "Small Cluster Jewel",
    )),
    # у большинства карт id короче названий, поэтому заданы явно
    ("ig_map", (
        *((f"map_t{tier}", f"Map (Tier {tier})") for tier in range(16, 0, -1)),
        ("map_nightmare", "Nightmare Map (T16.5)"),
        ("map_shaper", "Shaper Guardian Map"),
        ("map_valdo", "Valdo Map"),
    )),
    ("ig_map_other", _icons(
        "Cortex", "Hallowed Ground", "Maelström of Chaos", "Mao Kun", "Poorjoy's Asylum",
        "The Coward's Trial", "The Putrid Cloister", "Untainted Paradise", "Vaults of Atziri",
        "Fragment of the Hydra", "Fragment of the Minotaur",
        "Fragment of the Phoenix", "Fragment of the Chimera", "Fragment of Knowledge",
        "Fragment of Shape", "Simulacrum", "Mortal Set", "Screaming Invitation",
        "Incandescent Invitation", "Polaric Invitation", "Writhing Invitation",
    )),
)

ICONS: dict[str, str] = {name: title for _, icons in ICON_GROUPS for name, title in icons}


def icon_groups(kind: str) -> tuple[tuple[str, tuple[tuple[str, str], ...]], ...]:
    """Группы в порядке показа: для режима «карты» сначала группы карт."""
    if kind != "map":
        return ICON_GROUPS
    return tuple(sorted(ICON_GROUPS, key=lambda group: not group[0].startswith("ig_map")))


def normalize_icon(kind: str, value: object) -> str:
    """Известный id, своя картинка или иконка по умолчанию. В settings.json может лежать что угодно."""
    known = isinstance(value, str) and (value == CUSTOM_ICON or value in ICONS)
    return value if known else DEFAULT_ICONS[kind]


def initial_icons(saved: object) -> dict[str, str]:
    """Режимы проверяются по отдельности: негодное значение одного не сбрасывает другой."""
    data = saved if isinstance(saved, dict) else {}
    return {kind: normalize_icon(kind, data.get(kind)) for kind in DEFAULT_ICONS}
