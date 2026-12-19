# PoE Craft Helper

![tests](https://github.com/yehoryemelianov/poe-craft-helper/actions/workflows/tests.yml/badge.svg)

A Windows desktop tool for **Path of Exile 1** that watches an item while you craft it and stops you when the mod you want appears.

![Main window: choosing crafting method](docs/ScreenShotMainGUi.png)
![Main window: choosing a mod, tier and targets](docs/ScreenShotMainGuiNormalSpam.png)


In Path of Exile you roll random modifiers onto an item by clicking currency on it. It is easy to click once too often and overwrite the mod you were waiting for. This tool reads the item after every click and **blocks the next click** as soon as the target mod is on it.

It never clicks or sends anything to the game server by itself. You click the currency yourself, one click per server action. The tool only reads the item text and can hold back your next click.

## How it works

1. **Mod database.** `build_db.py` downloads the game data from [RePoE](https://repoe-fork.github.io/) and builds `poe_mods_db.json`: 10 item categories, 31 item classes, about 1,080 base types and 7,600+ mods with their tiers, spawn weights and influence tags.
2. **Pick a target.** In the UI you choose the item base, item level and influences. The tool shows only the mods that can actually roll on that base, grouped by tier. You pick a mod and the worst tier you accept, and you can add several targets with *any* / *all* logic.
3. **Watch.** After each of your left clicks inside the game window, the tool:
   - sends `Ctrl+Alt+C` (the game's local "copy advanced item text", no server action) using hardware scan codes, so it works with any keyboard layout;
   - polls the clipboard until the item text **changes**, so it never reads a stale item before the server has replied;
   - parses the mods and compares them with the target rules.
4. **Stop.** When a target is hit, a low-level mouse hook swallows further left clicks in the game window and a sound plays. `F9` unlocks clicks, `F6` turns watching on and off.

There is also a **map mode**: you ban map mods you do not want and set minimum quantity, rarity and pack size. The tool stops when a rolled map passes all the rules.

## Matching mods correctly

Matching a rolled mod to a tier is harder than a text search:

- **The same mod name is shared by several tiers.** If the name is not unique, the value ranges of the accepted tiers are checked.
- **Different mods share one game group** (for example Armour, Evasion and Energy Shield). Groups are therefore split by normalised mod text.
- **The game text adds noise:** roll ranges like `172(170-179)%`, zero-width characters, notes like `— Unscalable Value`, reminder lines in brackets, singular and plural forms. All of this is normalised away before comparing.
- **Fuzzy matches are rejected on purpose**, so *Fire* never matches *Cold* and *Fortify* never matches *Momentum*. A near miss is logged as "similar mod not recognised" instead of silently passing.
- **"Only" mode** stops only when no other prefixes or suffixes are on the item.

Every roll is written with the full item text and the matching decision to `%APPDATA%\PoECraftHelper\log.txt`, so a wrong decision can be traced.

## Tech

- Python 3.13, CustomTkinter UI with English, Ukrainian and Russian translations
- `pynput` low-level mouse hook, `keyboard` hotkeys, `ctypes` / WinAPI for scan-code input and the foreground window check
- A worker thread for reading and checking, so the mouse hook and the UI never block; logging goes through a queue
- `pytest` unit tests for the parser and the matching logic, run by GitHub Actions
- PyInstaller for a single-file `.exe`

## Download (Run from source)

Windows only (it uses WinAPI and `winsound`).

```powershell
git clone https://github.com/yehoryemelianov/poe-craft-helper.git
cd poe-craft-helper
python -m pip install -r requirements.txt
python build_db.py          # downloads game data and creates poe_mods_db.json
python poe_craft_helper.py
```

In the game, put the cursor on the item, press `F6`, and click currency as usual.

## Tests

```powershell
python -m pip install -r requirements-dev.txt
python -m pytest
```

## Build the .exe

```powershell
pyinstaller --onefile --windowed --name PoECraftHelper --add-data "poe_mods_db.json;." poe_craft_helper.py
```

## Project structure

| File | What it does |
| --- | --- |
| `poe_craft_helper.py` | Main window, mouse hook, watching loop |
| `poe_core.py` | Mod database queries, item text parser, matching rules, logging |
| `poe_maps.py`, `poe_maps_ui.py` | Map crafting mode |
| `poe_ui.py` | Shared colours and widgets |
| `poe_i18n.py` | UI translations (EN, UA, RU) |
| `build_db.py` | Builds `poe_mods_db.json` from RePoE game data |
| `tests/` | Unit tests |

## Disclaimer

A fan-made tool, not affiliated with Grinding Gear Games. It does not read game memory, inject anything or automate actions: every server action is your own click. Use it at your own risk.
