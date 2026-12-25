"""Логика: база модов, тиры, влияния, разбор предмета из буфера, проверка условия, лог."""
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

VERSION = "1.1.1"

MODE_ONLY = "only"   # только выбранные моды, чужих на предмете быть не должно
MODE_ANY = "any"     # прочие моды не важны

NUM = re.compile(r"\(?\d+(?:\.\d+)?(?:-\d+(?:\.\d+)?)?\)?")
VAL = re.compile(r"\((-?\d+(?:\.\d+)?)-(-?\d+(?:\.\d+)?)\)|(-?\d+(?:\.\d+)?)")
ROLL_RANGE = re.compile(r"(?<=\d)\(-?\d+(?:\.\d+)?--?\d+(?:\.\d+)?\)")  # 172(170-179)% -> 172%
# заголовок мода в Ctrl+Alt+C; перед Prefix/Suffix/Implicit может стоять уточнение
# (Fractured, Master Crafted, Searing Exarch, ...)
MOD_HEADER = re.compile(r"^\{\s*(?:(?P<q>[A-Za-z' ]+?)\s+)?(?P<k>Implicit|Prefix|Suffix)\s+Modifier", re.I)
ANY_HEADER = re.compile(r"^\{.*Modifier.*\}\s*$", re.I)

APPDATA = os.path.join(os.environ.get("APPDATA", "."), "PoECraftHelper")
LOG_PATH = os.path.join(APPDATA, "log.txt")


# ---------------- лог ----------------
_logq = queue.Queue()


def log(msg):
    """Пишет строку в лог (в отдельном потоке, чтобы не тормозить перехват мыши)."""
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


REMINDERS = set()  # поясняющие строки игры (из базы), см. parse_mods


def load_db():
    try:
        with open(resource_path("poe_mods_db.json"), encoding="utf-8") as f:
            db = json.load(f)
        REMINDERS.update(db.get("reminders", []))
        return db
    except Exception:
        return None


# ---------------- база: моды и тиры ----------------
def spawn_info(mod, tags):
    """(вес, сработавший тег): берётся первый подходящий тег из списка, как в игре."""
    for tag, weight in mod["w"]:
        if tag in tags:
            return weight, tag
    return 0, None


def influence_tags(db, cls, influences):
    pref = db["inf_prefix"].get(cls)
    return {f"{pref}_{i}" for i in influences} if pref else set()


def groups_for(db, cls, base, ilvl, influences=(), extra_tags=()):
    """{(группа, тип): {"mods": [T1..Tn], "inf": id влияния или None}} - только то, что может
    выпасть на этой базе (с учётом влияний) и доступно на данном ilvl."""
    tags = set(base["tags"]) | {"default"} | influence_tags(db, cls, influences) | set(extra_tags)
    inf_by_tag = {t: i for i in influences for t in influence_tags(db, cls, [i])}
    groups = {}
    for m in db["mods"]:
        if m["dom"] != base["dom"]:
            continue
        weight, tag = spawn_info(m, tags)
        if weight > 0:
            # одна игровая группа может объединять разные моды (Armour/Evasion/ES, разные поддержки
            # камней, Fire/Cold/...): тиры у каждого свои, поэтому делим по тексту мода
            gk = m["group"] + "|" + _loose("\n".join(_template(m["text"])))
            g = groups.setdefault((gk, m["type"]), {"mods": [], "inf": None})
            g["mods"].append(m)
            if tag in inf_by_tag:
                g["inf"] = inf_by_tag[tag]
    res = {}
    for key, g in groups.items():
        # тир считается по уровню, при равенстве (эльдрич-имплисты) - по величине значений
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
    """Название секции в списке модов (как блоки ELDER / CRUSADER в Craft of Exile)."""
    if key[1] in SECTION_NAMES:
        return SECTION_NAMES[key[1]]
    return inf_names[g["inf"]].upper() if g["inf"] else "STANDARD"


def group_label(g, inf_names=None):
    return NUM.sub("#", g["mods"][0]["text"].replace("\n", " / "))


def tier_text(m):
    return m["text"].replace("\n", " / ")


# ---------------- условия остановки ----------------
def _ranges_of(text):
    """Диапазоны значений в тексте мода по модулю и по возрастанию: у "reduced"-модов в данных игры
    записано (15-11), а на предмете показывается по возрастанию."""
    out = []
    for line in text.splitlines():
        for a, b, single in VAL.findall(line):
            lo, hi = (abs(float(a)), abs(float(b))) if single == "" else (abs(float(single)),) * 2
            out.append((min(lo, hi), max(lo, hi)))
    return out


ZERO_WIDTH = re.compile("[​-‏⁠﻿]")
TAIL_NOTE = re.compile(r"\s+[—–]\s+.*$")  # " - Unscalable Value" и другие пометки игры
TAIL_TAG = re.compile(r"\s*\((?:crafted|fractured|implicit|enchant|synthesised|desecrated)\)\s*$", re.I)


def _norm_line(ln):
    """Приводит строку мода к единому виду (и из базы, и из игры): без невидимых символов,
    пометок игры, чисел и слова Support на конце."""
    ln = unicodedata.normalize("NFKC", ln).replace(" ", " ")
    ln = ZERO_WIDTH.sub("", ln).strip()
    ln = TAIL_NOTE.sub("", ln)
    ln = TAIL_TAG.sub("", ln)
    ln = NUM.sub("#", ln.strip())
    ln = re.sub(r"\s+Support$", "", ln)  # "...Level # Fortify Support" и "...Level # Fortify" - одно и то же
    return re.sub(r"\s+", " ", ln).strip().lower()


def _loose(s):
    """Ключ группы без единственного/множественного числа (Enemy = Enemies, Charge = Charges)."""
    out = []
    for w in re.findall(r"[#\w'%+-]+", s):
        if w in ("a", "an"):  # "an additional Target" (1) и "# additional Targets" - один и тот же мод
            w = "#"
        w = re.sub(r"ies$", "y", w) if len(w) > 4 else w
        out.append(w[:-1] if len(w) > 3 and w.endswith("s") else w)
    return " ".join(out)


def _template(text):
    return tuple(_norm_line(ln) for ln in text.splitlines() if ln.strip())


def _qn(s):
    """Имя мода без различий в апострофах/регистре."""
    return re.sub(r"[’‘`´]", "'", s).strip().casefold()


def make_accepted(all_groups, key, n):
    """Принимаем выбранный тир и все лучшие (T1..Tn). Возвращает список правил сопоставления."""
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
            "unique": nm not in others,            # имя уникально - достаточно имени
            "tmpl": _template(m["text"]),
            "all_ranges": rng,                     # диапазоны значений этого тира
            "ranges": rng if nm in rest_names else None,  # имя делят разные тиры - значения обязательны
        })
    return rules


def _norm_lines(lines):
    return [ROLL_RANGE.sub("", ln) for ln in lines]


def _in_ranges(vals, rng):
    return len(vals) == len(rng) and all(lo <= v <= hi for v, (lo, hi) in zip(vals, rng))


def match_detail(rule, mod):
    """(совпало?, подробности). Мод считается нужным, если:
       A) совпали имя и текст (и значения, если имя делят разные тиры), либо
       B) имя уникально среди модов предмета/базы (достаточно имени), либо
       C) совпал текст и значения попадают в диапазон тира (имя не важно)."""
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
    tmpl_ok = ratio == 1.0  # нечёткие совпадения НЕ принимаем (Fire/Cold, Fortify/Momentum и т.п.)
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


# ---------------- разбор предмета из буфера ----------------
def parse_mods(text, unknown=None):
    """[(тип, [строки], имя)] для модов предмета (нужен текст из Ctrl+Alt+C).
    Заголовки, которые не удалось разобрать, складываются в unknown (для лога)."""
    mods, cur = [], None
    in_rem = False  # внутри многострочного пояснения (ждём строку, закрывающую скобку)
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("{") and ANY_HEADER.match(line):
            cur, in_rem = None, False
            m = MOD_HEADER.match(line)
            if m:
                nm = re.search(r'"([^"]+)"', line)
                kind = m.group("k").lower()
                q = (m.group("q") or "").lower()
                if kind == "implicit":  # eldritch-имплисты различаем по источнику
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
            # поясняющие строки в скобках ("(Attributes are Strength, Dexterity, and Intelligence)",
            # "(Recently refers to the past 4 seconds)") - не часть мода; а "(10-20)% ..." - часть
            if line.startswith("(") and (line in REMINDERS or (
                    line.endswith(")") and not re.match(r"^\(\d", line))):
                in_rem = not line.endswith(")")
                continue
            cur[1].append(line)
    return mods


def rarity_of(text: str) -> str:
    """Редкость из строки «Rarity: ...» ("Normal", "Magic", "Rare", ...); "" - строки нет."""
    m = re.search(r"^[ \t]*Rarity:[ \t]*(\S.*?)[ \t\r]*$", text or "", re.MULTILINE)
    return m.group(1) if m else ""


def check(text, wanted, mode, targets=None, trace=None, logic="any"):
    """Проверка предмета. Возвращает (ok, код, данные): ok True/False/None (None - не прочитали).

    targets - список целей, каждая цель = список правил из make_accepted (цель сработала, если
    подошло любое её правило). logic: "any" - достаточно любой цели, "all" - нужны все.
    mode: "any" - прочие моды не важны, "only" - на предмете не должно быть чужих модов.
    Без целей ищется текст wanted среди префиксов/суффиксов. trace - список строк для лога."""
    unknown = []
    mods = parse_mods(text, unknown)
    t = trace.append if trace is not None else (lambda _s: None)
    for u in unknown:
        t(f"  ! нераспознанный заголовок мода: {u}")
    if not mods and re.search(r"^Rarity:\s*Normal\s*$", text, re.M):
        t("  предмет без модов (после Scour)")
        return False, "not_found", {"n": 0}
    if not mods:
        t("  ! модов в тексте не найдено")
        return None, "unreadable", {}
    explicit = [m for m in mods if m[0] in ("prefix", "suffix")]
    n = len(explicit)
    w = wanted.lower().strip()
    if not targets:
        targets = []
    hits, near = [], []          # hits[i] - моды предмета, подошедшие цели i
    if targets:
        for ti, rules in enumerate(targets):
            hits.append([])
            if not rules:
                t(f"  цель {ti + 1}: на этой базе такого мода нет - пропуск")
                continue
            for m in mods:
                res = [match_detail(r, m) for r in rules]
                hit = any(ok for ok, _ in res)
                if not hit and any(i["name_ok"] and i.get("vals_ok") and i.get("tmpl_ratio", 0) >= 0.8
                                   for _, i in res):
                    near.append(m)
                best = max(res, key=lambda x: (x[0], x[1].get("tmpl_ratio", 0), x[1]["name_ok"]))[1]
                t(f"  цель {ti + 1}: мод {m[0]} «{m[2]}» {m[1]} -> {'ПОДХОДИТ' if hit else 'нет'}  "
                  f"(лучшее правило: {best})")
                if hit:
                    hits[ti].append(m)
    else:
        hits.append([m for m in explicit if w and any(w in ln.lower() for ln in m[1])])
        for m in explicit:
            t(f"  мод {m[0]} «{m[2]}» {m[1]} -> {'ПОДХОДИТ' if m in hits[0] else 'нет'}  (поиск текста «{w}»)")

    got = [bool(h) for h in hits]
    ok = all(got) if logic == "all" else any(got)
    if not ok:
        if near:
            t(f"  ! ПОХОЖИЙ мод не распознан (формат текста?): {near}")
            return False, "near", {"n": n}
        if logic == "all" and any(got):
            return False, "missing_all", {"found": sum(got), "total": len(got)}
        return False, "not_found", {"n": n}

    implicit_only = bool(targets) and all(r[0]["type"] in IMPLICIT_TYPES for r in targets)
    if mode == "only" and not implicit_only:  # для имплиситов режим "только выбранные" не применяется
        wanted_ids = {id(m) for h in hits for m in h}
        foreign = [m for m in explicit if id(m) not in wanted_ids]
        if foreign:
            what = "; ".join(TAIL_NOTE.sub("", ZERO_WIDTH.sub("", m[1][0])) for m in foreign if m[1])
            return False, "foreign", {"n": len(foreign), "what": what[:110]}
        return True, "only_ok", {"n": n}
    return True, "found", {"n": n}


# ---------------- предмет, который роллим ----------------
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
    """Определяет по тексту предмета его базу, ilvl и влияния. None, если базу найти не удалось.
    Нужно, чтобы цель работала на любой базе: таблица тиров у каждой базы своя."""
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
    name = max(found, key=len)  # самое длинное совпадение (Cobalt Jewel, а не Jewel)
    cls, base = idx[name]
    m = re.search(r"^Item Level:\s*(\d+)", text, re.M)
    infl = [INF_LINES[ln.strip()] for ln in text.splitlines() if ln.strip() in INF_LINES]
    return {"cls": cls, "base": base, "ilvl": int(m.group(1)) if m else 100, "infl": infl[:2]}


def resolve_target(db, target, ctx, cache):
    """Правила цели для конкретного предмета: мод и номер тира сохраняются, а список тиров берётся
    у базы предмета. Без контекста (базу не определили) - правила, сохранённые при добавлении."""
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


# ---------------- окно игры ----------------
def poe_is_foreground():
    """True, если активно окно Path of Exile (класс POEWindowClass или заголовок Path of Exile)."""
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
        return True  # не смогли определить - работаем как раньше


# ---------------- копирование предмета ----------------
_user32 = ctypes.windll.user32 if os.name == "nt" else None
KEYEVENTF_KEYUP, KEYEVENTF_SCANCODE = 0x0002, 0x0008
SC_CTRL, SC_ALT, SC_C = 0x1D, 0x38, 0x2E  # аппаратные коды: не зависят от раскладки
OWN_KEYS = 0x504F45  # метка наших нажатий: по ней хук отличает их от нажатий человека
VK_SHIFT = 0x10
VK_CTRL, VK_ALT = (0xA2, 0xA3), (0xA4, 0xA5)  # левый, правый; сами нажимаем только левые
KEY_DOWN_MSGS, KEY_UP_MSGS = (0x0100, 0x0104), (0x0101, 0x0105)  # WM_(SYS)KEYDOWN, WM_(SYS)KEYUP

_copy_lock = threading.Lock()  # копирование только одно; при выходе замок остаётся занятым
_human_keys = {}  # Ctrl и Alt, тронутые человеком за время копирования: код -> зажата ли
_c_phase = {"on": False, "broken": False}  # зажата ли наша C и прерывалось ли за это время Ctrl+Alt


def _key(scan: int, up: bool = False) -> None:
    _user32.keybd_event(0, scan, KEYEVENTF_SCANCODE | (KEYEVENTF_KEYUP if up else 0), OWN_KEYS)


def _is_down(vk: int) -> bool:
    return bool(_user32.GetAsyncKeyState(vk) & 0x8000)


def _on_key_event(msg: int, data) -> bool:
    """Фильтр хука: запоминает Ctrl и Alt, нажатые не нами. Остальные клавиши не смотрит.
    False - pynput не разбирает событие дальше; до игры оно доходит как обычно."""
    if data.vkCode in VK_CTRL + VK_ALT and (data.dwExtraInfo or 0) != OWN_KEYS:
        if msg in KEY_DOWN_MSGS:
            _human_keys[data.vkCode] = True
        elif msg in KEY_UP_MSGS:
            _human_keys[data.vkCode] = False
            # сочетание цело, только если зажата вторая такая же клавиша (левая или правая)
            left, right = VK_CTRL if data.vkCode in VK_CTRL else VK_ALT
            if _c_phase["on"] and not _is_down(right if data.vkCode == left else left):
                _c_phase["broken"] = True
    return False


def start_modifier_watch():
    """Запускает слушатель Ctrl и Alt. None - не вышло: копирование работает и без него."""
    try:
        from pynput import keyboard
        watch = keyboard.Listener(win32_event_filter=_on_key_event)
        watch.start()
        return watch
    except Exception as e:  # noqa: BLE001 - без слушателя копирование тоже работает
        log(f"слежение за Ctrl и Alt не запущено: {type(e).__name__}")
        return None


def modifiers_held() -> tuple[bool, bool]:
    """(Alt, Shift): зажаты ли сейчас, левые или правые."""
    return any(_is_down(vk) for vk in VK_ALT), _is_down(VK_SHIFT)


def _combo_held():
    return all(any(_is_down(vk) for vk in pair) for pair in (VK_CTRL, VK_ALT))


def _release(scan, vk, by_human, gap):
    """Отпускает нажатую нами клавишу, если её за это время не зажал человек."""
    if by_human(vk):
        return
    _key(scan, up=True)
    time.sleep(gap)
    if by_human(vk) and not _is_down(vk):  # человек нажал ровно в момент нашего отпускания
        _key(scan)
        time.sleep(gap)
        if not by_human(vk):  # и уже отпустил: иначе клавиша залипла бы
            _key(scan, up=True)


def copy_item(gap: float = 0.03) -> bool:
    """Ctrl+Alt+C: локальное копирование предмета в буфер (серверного действия нет).
    gap - пауза между нажатиями: меньше = быстрее, больше = надёжнее.
    Клавиши, которые держит человек, не нажимаем и не отпускаем. False - Ctrl или Alt пропали
    во время копирования: в буфере может быть текст без заголовков модов, ему верить нельзя."""
    with _copy_lock:
        _human_keys.clear()
        before = {vk: _is_down(vk) for vk in VK_CTRL + VK_ALT}  # наших нажатий ещё нет

        def by_human(vk):
            return _human_keys.get(vk, before[vk])

        pressed, c_pressed, held = [], False, False
        try:
            for scan, pair in ((SC_CTRL, VK_CTRL), (SC_ALT, VK_ALT)):
                if not any(by_human(vk) for vk in pair):
                    pressed.append((scan, pair[0]))
                    _key(scan)
                    time.sleep(gap)
            c_pressed = True
            _c_phase.update(on=True, broken=False)
            if not _combo_held():  # отпустили ещё до C; сверка после on=True, чтобы между ними не было щели
                _c_phase["broken"] = True
            _key(SC_C)
            time.sleep(gap)
            time.sleep(gap * 1.6)
            held = _combo_held()
        finally:
            try:
                if c_pressed:
                    _key(SC_C, up=True)
                    held = _combo_held() and held and not _c_phase["broken"]
                    _c_phase["on"] = False
                    time.sleep(gap)
            finally:
                _c_phase["on"] = False
                try:
                    if len(pressed) > 1:
                        _release(*pressed[1], by_human, gap)
                finally:
                    if pressed:
                        _release(*pressed[0], by_human, gap)
        return held


def finish_copying(timeout: float = 0.5) -> None:
    """Перед выходом: ждёт конца копирования и не даёт начать новое (замок не отдаём)."""
    _copy_lock.acquire(timeout=timeout)
