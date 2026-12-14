"""
Самопроверка «Dota 2 Live» (extras/dotalive.py):
    python tests/dotalive_selftest.py
Локальная база, сеть не нужна: ответы Steam / OpenDota берутся из tests/fixtures/dotalive_*.json.
"""
import copy
import hashlib
import hmac
import json
import logging
import os
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

logging.getLogger("httpx").setLevel(logging.WARNING)
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT); os.chdir(ROOT)
DB = os.path.join(tempfile.mkdtemp(), "dl.db")
os.environ.update(BOT_TOKEN="123456:TESTTOKEN", TURSO_DATABASE_URL="x", TURSO_AUTH_TOKEN="y", ADMIN_IDS="1", FEED_ENABLED="0", PLUS_BG="0")
import libsql
_real = libsql.connect
libsql.connect = lambda *a, **k: _real(DB)
import app as A
from extras import core, dotalive as DLV
from fastapi.testclient import TestClient

core.ctx.bot = None
OK = FAIL = 0
STEAM = os.path.join(ROOT, "tests/fixtures/dotalive_steam.json")
OD = os.path.join(ROOT, "tests/fixtures/dotalive_opendota.json")


def check(name, cond, extra=""):
    global OK, FAIL
    if cond:
        OK += 1; print("  ✓", name)
    else:
        FAIL += 1; print("  ✗ FAIL:", name, extra)


def init_data(uid, name="U"):
    d = {"user": json.dumps({"id": uid, "first_name": name, "username": f"u{uid}"}), "auth_date": str(int(time.time()))}
    chk = "\n".join(f"{k}={v}" for k, v in sorted(d.items()))
    sec = hmac.new(b"WebAppData", os.environ["BOT_TOKEN"].encode(), hashlib.sha256).digest()
    d["hash"] = hmac.new(sec, chk.encode(), hashlib.sha256).hexdigest()
    return urlencode(d)


steam = json.load(open(STEAM, encoding="utf-8"))
od = json.load(open(OD, encoding="utf-8"))

print("\n== Разбор ответа Steam")
g = DLV.norm_steam(steam["result"]["games"][0])
check("id = match_id, источник steam, подробный скорборд", g["id"] == "8123456789" and g["source"] == "steam" and g["detailed"])
check("команды и счёт 24:17, серия 1:0, BO3", g["radiant"]["name"] == "Team Spirit" and g["dire"]["name"] == "Gaimin Gladiators"
      and (g["radiant"]["score"], g["dire"]["score"]) == (24, 17) and (g["radiant"]["series_wins"], g["dire"]["series_wins"]) == (1, 0) and g["best_of"] == 3)
check("время 1874 с, Рошан 312 с, задержка 120 с", g["time"] == 1874 and g["roshan"] == 312 and g["delay"] == 120)
r0 = g["radiant"]["players"][0]
src0 = steam["result"]["games"][0]["scoreboard"]["radiant"]["players"][0]
check("игрок: ник из lobby-списка, K/D/A (поле death), предметы 6 шт., позиция",
      r0["name"] == "Yatoro" and r0["hero"] == 8 and r0["d"] == src0["death"] and len(r0["items"]) == 6 and r0["x"] == src0["position_x"], r0)
check("по 5 игроков, кастер (team 4) не попал", len(g["radiant"]["players"]) == 5 and len(g["dire"]["players"]) == 5
      and all(p["name"] != "Caster" for p in g["radiant"]["players"] + g["dire"]["players"]))
nw_r = sum(p["net_worth"] for p in steam["result"]["games"][0]["scoreboard"]["radiant"]["players"])
nw_d = sum(p["net_worth"] for p in steam["result"]["games"][0]["scoreboard"]["dire"]["players"])
check("золото команд и преимущество = сумма net_worth", g["radiant"]["net_worth"] == nw_r and g["lead"] == nw_r - nw_d)
check("башни/бараки — по битам (1974 → 8 из 11, 51 → 4 из 6)", g["radiant"]["towers"] == bin(1974 & 0x7FF).count("1") == 8
      and g["dire"]["barracks"] == bin(51).count("1") == 4 and g["radiant"]["barracks"] == 6)
check("пики 5 и баны 7", len(g["radiant"]["picks"]) == 5 and len(g["dire"]["bans"]) == 7)
check("павший герой: таймер возрождения", g["dire"]["players"][1]["respawn"] == 23)
g2 = DLV.norm_steam(steam["result"]["games"][1])
check("драфт: без скорборда → состав из lobby, время 0, BO1, без преимущества",
      not g2["detailed"] and g2["time"] == 0 and g2["best_of"] == 1 and g2["lead"] is None and len(g2["radiant"]["players"]) == 5
      and g2["radiant"]["players"][0]["hero"] == 10 and g2["dire"]["players"][0]["hero"] == 0)
g3 = DLV.norm_steam(steam["result"]["games"][2])
check("пустая игра без лиги и команд — не турнирная", not DLV.is_pro(g3) and DLV.is_pro(g) and DLV.is_pro(g2))
bad = DLV.norm_steam({"scoreboard": {"radiant": {"players": [{"kills": "x"}]}}})
check("битые поля и скорборд только одной стороны не роняют разбор", bad["radiant"]["players"][0]["k"] == 0 and bad["lead"] is None)

print("\n== Разбор ответа OpenDota")
o = [DLV.norm_od(x) for x in od]
check("счёт 11:19, время 1260, преимущество −3400, источник opendota, без деталей",
      (o[0]["radiant"]["score"], o[0]["dire"]["score"]) == (11, 19) and o[0]["time"] == 1260 and o[0]["lead"] == -3400 and o[0]["source"] == "opendota" and not o[0]["detailed"])
check("игроки разделены по полю team (5 + 5) с героями", [p["hero"] for p in o[0]["radiant"]["players"]] == [8, 74, 129, 86, 26] and len(o[0]["dire"]["players"]) == 5)
check("паблик без лиги и команд отброшен, завершённая игра помечена", not DLV.is_pro(o[1]) and o[2]["_ended"])
noteam = DLV.norm_od({"match_id": 1, "league_id": 5, "players": [{"hero_id": i + 1} for i in range(10)]})
check("нет поля team — первые 5 Radiant", [p["hero"] for p in noteam["radiant"]["players"]] == [1, 2, 3, 4, 5])

print("\n== Названия команд")
check("Team Spirit ≈ Spirit, Gaimin Gladiators ≈ Gaimin Gladiators", DLV.same_team("Team Spirit", "Spirit") and DLV.same_team("Gaimin Gladiators", "GAIMIN GLADIATORS"))
check("Tundra Esports ≈ Tundra, NAVI ≠ Aurora", DLV.same_team("Tundra Esports", "Tundra") and not DLV.same_team("Natus Vincere", "Aurora"))
check("короткие обрывки не склеиваются", not DLV.same_team("OG", "OG Seed") or DLV.norm_team("OG") == DLV.norm_team("OG Seed"))

print("\n== Кеш, связь с лентой, API")
c = TestClient(A.app)
c.__enter__()
H = {"X-Telegram-Init-Data": init_data(501, "Зритель")}
now = datetime.now(timezone.utc)
iso = lambda d: d.strftime(DLV.ISO)
with core.db() as conn:
    def ev(title, start, status, league=None, logo=None):
        cur = conn.execute("INSERT INTO events (sport, title, starts_at, status, odds_1, odds_x, odds_2, created_at) VALUES (?,?,?,?,?,?,?,?)",
                           ("Dota 2", title, iso(start), status, 1.7, None, 2.1, core.now_iso()))
        eid = cur.lastrowid
        conn.execute("INSERT INTO feed_events (event_id, source, ext_id, league, sport_path, home, away, starts_at, updated_at, home_logo, away_logo) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                     (eid, "panda", f"ps:dota2:{eid}", league, "panda/dota2", *title.split(" — "), iso(start), core.now_iso(), logo, None))
        return eid
    E1 = ev("Gaimin Gladiators — Spirit", now - timedelta(minutes=40), "closed", "PGL Wallachia", "https://x/gg.png")  # порядок команд обратный
    E2 = ev("BetBoom — Tundra", now + timedelta(minutes=20), "open", "PGL Wallachia")
    ev("Spirit — Gaimin Gladiators", now - timedelta(days=2), "settled")  # старый — не связывать
eid_of = lambda gm: (gm.get("event") or {}).get("id")

DLV.FIXTURE = STEAM
DLV._reset_for_tests()
check("без авторизации — 401", c.get("/api/v2/dotalive/list").status_code in (401, 403))
r = c.get("/api/v2/dotalive/list", headers=H)
d = r.json()
check("список: 200, источник steam, 2 турнирные игры", r.status_code == 200 and d["source"] == "steam" and d["total"] == 2 and len(d["games"]) == 2, d)
top = d["games"][0]
check("связанные с лентой — первыми", top["id"] == "8123456789" and eid_of(top) == E1, top)
check("связь при обратном порядке: логотип ушёл нужной команде (GG — Dire)", top["dire"]["logo"] == "https://x/gg.png" and top["radiant"]["logo"] is None, top)
check("лига взята из ленты", top["league"] == "PGL Wallachia")
check("драфт BetBoom — Tundra связан с открытым событием", eid_of(d["games"][1]) == E2 and d["games"][1]["event"]["status"] == "open")
check("краткая карточка: 5 героев, без лишних деталей", top["radiant"]["heroes"] == [8, 74, 129, 86, 26] and "players" not in top["radiant"])
cnt = c.get("/api/v2/dotalive/count", headers=H).json()
check("счётчик для баннера: 2 матча, топ-матч", cnt["total"] == 2 and cnt["top"][0]["radiant"]["name"] == "Team Spirit")
m = c.get("/api/v2/dotalive/match/8123456789", headers=H).json()
check("матч: полный скорборд, не завершён, 1 точка графика", m["game"]["detailed"] and not m["ended"] and len(m["history"]) == 1 and m["history"][0][0] == 1874)
check("несуществующий матч — 404", c.get("/api/v2/dotalive/match/1", headers=H).status_code == 404)

# кеш: файл меняется, но до истечения TTL ответ прежний
tmp = os.path.join(tempfile.mkdtemp(), "s.json")
s2 = copy.deepcopy(steam)
sb = s2["result"]["games"][0]["scoreboard"]
sb["duration"] = 1904.0; sb["radiant"]["score"] = 26
for p in sb["dire"]["players"]:
    p["net_worth"] += 900
json.dump(s2, open(tmp, "w"))
DLV.FIXTURE = tmp
check("кеш держит 15 с", c.get("/api/v2/dotalive/match/8123456789", headers=H).json()["game"]["radiant"]["score"] == 24)
DLV._state["t"] -= 100
m = c.get("/api/v2/dotalive/match/8123456789", headers=H).json()
check("после TTL — новые данные: 26 убийств, вторая точка графика", m["game"]["radiant"]["score"] == 26 and [p[0] for p in m["history"]] == [1874, 1904], m["history"])
check("преимущество в графике пересчитано", m["history"][1][1] == m["game"]["lead"] and m["history"][1][1] == m["history"][0][1] - 4500)

# матч пропал из выдачи → «завершён», виден ещё 30 минут
s3 = copy.deepcopy(s2); s3["result"]["games"] = s3["result"]["games"][1:]
json.dump(s3, open(tmp, "w"))
DLV._state["t"] -= 100
d = c.get("/api/v2/dotalive/list", headers=H).json()
m = c.get("/api/v2/dotalive/match/8123456789", headers=H).json()
check("пропавший матч убран из списка, но открывается как «завершён» с итоговым счётом", d["total"] == 1 and m["ended"] and m["game"]["radiant"]["score"] == 26)
DLV._ended["8123456789"] = (time.time() - 31 * 60, DLV._ended["8123456789"][1])
DLV._state["t"] -= 100
check("через 30 минут — 404", c.get("/api/v2/dotalive/match/8123456789", headers=H).status_code == 404)

# ошибка источника: прежние данные остаются, повтор через ~10 с
DLV.FIXTURE = ""
saved = DLV.fetch
DLV.fetch = lambda: (None, None, "opendota: ConnectionError")
DLV._state["t"] -= 100
d = c.get("/api/v2/dotalive/list", headers=H).json()
check("источник упал — отдаём последние данные без ошибки", d["total"] == 1 and not d["error"])
check("повтор запланирован примерно через 10 с", 0 < DLV.OD_TTL - (time.time() - DLV._state["t"]) <= 11 or 0 < DLV.STEAM_TTL - (time.time() - DLV._state["t"]) <= 11)
DLV._reset_for_tests()
d = c.get("/api/v2/dotalive/list", headers=H).json()
check("упал с самого начала — пустой список с флагом ошибки", d["total"] == 0 and d["error"])
DLV.fetch = saved

# OpenDota
DLV.FIXTURE = OD
DLV._reset_for_tests()
d = c.get("/api/v2/dotalive/list", headers=H).json()
check("OpenDota: 1 турнирная игра (паблик и завершённая отброшены), обновление 45 с", d["source"] == "opendota" and d["total"] == 1 and d["refresh"] == 45, d)
m = c.get("/api/v2/dotalive/match/8123000001", headers=H).json()
check("OpenDota: матч без деталей, график из radiant_lead", not m["game"]["detailed"] and m["history"] == [[1260, -3400]])

# Steam: выбор источника и запасной вариант
calls = []
DLV.FIXTURE = ""
DLV.STEAM_KEY = "k"


def fake_get(url, params=None):
    calls.append(url)
    if "steampowered" in url:
        raise TimeoutError("steam timeout")
    return od


DLV._get = fake_get
src, games, err = DLV.fetch()
check("Steam не ответил → OpenDota", src == "opendota" and len(games) == 3 and "steam" in err and calls[0].startswith(DLV.STEAM_URL), (src, err, calls))
DLV._get = lambda url, params=None: (calls.append((url, params)), steam)[1]
src, games, err = DLV.fetch()
check("с ключом — Steam, ключ передан параметром", src == "steam" and err is None and calls[-1][1] == {"key": "k"})
DLV.STEAM_KEY = ""
DLV._get = lambda url, params=None: (calls.append(url), od)[1]
src, _, _ = DLV.fetch()
check("без ключа — сразу OpenDota", src == "opendota" and calls[-1] == DLV.OD_LIVE)

c.__exit__(None, None, None)
print(f"\nИтого: {OK} ✓, {FAIL} ✗")
sys.exit(1 if FAIL else 0)
