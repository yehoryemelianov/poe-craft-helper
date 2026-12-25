# PoE Craft Helper

Blocks your next click when the mod you want lands on a Path of Exile 1 item.

![Rolling a ring until 65 mana lands: the program shows STOP and blocks the next click](docs/crafting.gif)

When you spam currency it is easy to click past a good roll. Pick the mods you want, then craft as
usual. After each of your clicks the program copies the item text and checks it. On a hit it beeps
and blocks the left mouse button in the game until you press F9.

## Download

[PoECraftHelper.exe](https://github.com/yehoryemelianov/poe-craft-helper/releases/latest/download/PoECraftHelper.exe)
for Windows 10 and 11. There is no installer. The file is not signed, so SmartScreen may show a warning.

## Usage

The game client has to be in English, because the program reads English item text.

1. Choose the item base and item level, then a mod and the worst tier you would accept. Add it as a target.
2. Hover the item in game and press F6 to start tracking.
3. Click with your currency. When the program beeps and clicks stop working, look at the item. F9 unlocks them.

You can add several targets and ask for any of them or all of them. F6 can be changed to F1-F5, F7,
F11 or F12. Targets are not saved when you close the program.

There is also a map mode: ban the mods you can't run and set minimums such as item quantity.
Minimums work on real T16 maps. I have not confirmed banned mods or T16.5 / T17 maps in game yet,
so check those yourself.

![Item crafting: a Coral Ring with a target of T2 life or better](docs/item-crafting.png)

## Is it safe?

GGG has not approved this program, and I can't promise that using it carries no risk to your account.

It never clicks for you, and it does not read or change the game's memory or files. This is what it does do:

- It sends Ctrl+Alt+C when you start tracking and after each click. If the item has not changed yet,
  it repeats the keys for about 2 seconds (3 in the "Reliable" speed setting).
- It clears your clipboard and puts the item text there.
- It installs global mouse and keyboard hooks. From the keyboard it reacts only to the tracking key and F9,
  and checks whether you are holding Ctrl, Alt or Shift.
- It blocks the left button while it checks an item and after a hit. By default this applies only to
  the Path of Exile window.

## How a mod is matched

The program reads the base, item level and influence from the item and works out the tiers from
7,714 mods (game data 3.30). A mod counts when its name and text match. If several tiers share a
name, the rolled values have to fit the tier too.

If only the text matches, the values must fit the tier. If only the name matches, it counts when no
other mod on that base has the same name. Text that merely looks similar is not enough.

If something was missed, open an [issue](https://github.com/yehoryemelianov/poe-craft-helper/issues)
and attach `%APPDATA%\PoECraftHelper\log.txt`. It contains the text of the items you rolled.

## Run from source

Python 3.13 on Windows:

```
pip install -r requirements.txt
python build_db.py
python poe_craft_helper.py
```

`build_db.py` downloads the current game data from [RePoE](https://repoe-fork.github.io/).
The game's item icons are not in this repository, so a source build starts without them. You can set
your own picture in Settings.

For tests and the exe, install `requirements-dev.txt`, then run `python -m pytest` or
`powershell -ExecutionPolicy Bypass -File build.ps1`.

## License

[MIT](LICENSE) for the code. Mod texts and item icons belong to Grinding Gear Games. This project is
not affiliated with them.
