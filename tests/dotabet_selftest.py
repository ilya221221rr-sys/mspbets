"""
Самопроверка live-ставок Dota 2 (extras/dotabet.py) и данных мини-карты (web/dotamap.js):
    python tests/dotabet_selftest.py
Локальная база, сеть не нужна: Steam — tests/fixtures/dotalive_steam.json, OpenDota для расчёта карты подменяется.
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
DB = os.path.join(tempfile.mkdtemp(), "db.db")
os.environ.update(BOT_TOKEN="123456:TESTTOKEN", TURSO_DATABASE_URL="x", TURSO_AUTH_TOKEN="y", ADMIN_IDS="1", FEED_ENABLED="0", PLUS_BG="0",
                  DOTABET_DELAY="1", DOTABET_SOURCE="model")   # модель; кэфы Fonbet — отдельный раздел ниже
import libsql
_real = libsql.connect
libsql.connect = lambda *a, **k: _real(DB)
import app as A
from extras import core, dotabet as B, dotalive as DLV
from fastapi.testclient import TestClient

core.ctx.bot = None
OK = FAIL = 0
STEAM = os.path.join(ROOT, "tests/fixtures/dotalive_steam.json")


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


def sql(q, args=(), fetch=False):
    conn = core.ctx.get_db()
    try:
        cur = conn.execute(q, args)
        r = cur.fetchall() if fetch else None
        conn.commit()
        return r
    finally:
        conn.close()


def give(uid, amount):
    conn = core.ctx.get_db(); core.adjust(conn, uid, amount, "admin", "тест"); conn.commit(); conn.close()


def kind_sum(uid, kind):
    return sql("select coalesce(sum(amount),0) from transactions where user_id=? and kind=?", (uid, kind), fetch=True)[0][0]


def bal(uid):
    return sql("select balance from users where user_id=?", (uid,), fetch=True)[0][0]


steam = json.load(open(STEAM, encoding="utf-8"))

# ====================================================================== мини-карта
print("\n== Мини-карта (web/dotamap.js, патч 7.42a)")
src = open("web/dotamap.js", encoding="utf-8").read()
MAP = json.loads(src[src.index("{"): src.rindex("}") + 1])
check("патч 7.42a, картинка лежит у нас и весит < 400 КБ", MAP["patch"] == "7.42a" and os.path.exists(MAP["img"].lstrip("/"))
      and os.path.getsize(MAP["img"].lstrip("/")) < 400_000, MAP["img"])
check("22 башни (по 11, биты 0–10 без повторов) и 12 бараков (по 6, биты 0–5)",
      all(sorted(t["bit"] for t in MAP["towers"] if t["team"] == k) == list(range(11)) for k in "rd")
      and all(sorted(b["bit"] for b in MAP["barracks"] if b["team"] == k) == list(range(6)) for k in "rd"))
check("2 трона, 2 ямы Рошана, 2 ущелья Торментора, 2 аванпоста, 2 лотоса, 2 Twin Gates",
      len(MAP["forts"]) == 2 and set(MAP["roshan"]) == {"top", "bot"} and set(MAP["tormentor"]) == {"top", "bot"}
      and len(MAP["outposts"]) == 2 and len(MAP["lotus"]) == 2 and len(MAP["gates"]) == 2)
allp = [t["p"] for t in MAP["towers"] + MAP["barracks"] + MAP["forts"]] + list(MAP["roshan"].values()) + list(MAP["tormentor"].values())
check("все объекты внутри картинки (0–100%)", all(0 < x < 100 and 0 < y < 100 for x, y in allp))
rfort = [f for f in MAP["forts"] if f["team"] == "r"][0]["p"]
check("трон Radiant — внизу слева, Dire — вверху справа", rfort[0] < 30 and rfort[1] > 70
      and [f for f in MAP["forts"] if f["team"] == "d"][0]["p"][0] > 70)
top_t1 = [t for t in MAP["towers"] if t["team"] == "r" and t["bit"] == 0][0]
bot_t1 = [t for t in MAP["towers"] if t["team"] == "r" and t["bit"] == 6][0]
check("бит 0 Radiant — верхняя T1 (слева), бит 6 — нижняя T1 (справа внизу)", top_t1["lane"] == "top" and top_t1["p"][0] < 20
      and bot_t1["lane"] == "bot" and bot_t1["p"][0] > 60 and bot_t1["p"][1] > 80)
check("верхняя яма Рошана — у Dire (выше и левее нижней)", MAP["roshan"]["top"][1] < MAP["roshan"]["bot"][1])

# ====================================================================== модель
print("\n== Модель вероятностей")
check("серия BO3 при 60% на карту → 64.8%", abs(B.series_p(2, 2, 0.6) - 0.648) < 1e-9)
check("обратный пересчёт матч → карта", abs(B.map_p_from_match(0.648, 3) - 0.6) < 1e-6 and abs(B.map_p_from_match(0.7, 1) - 0.7) < 1e-12)
check("крайние случаи серии: уже выиграл / уже проиграл", B.series_p(0, 2, 0.1) == 1.0 and B.series_p(1, 0, 0.9) == 0.0)
check("прематч без маржи: 1.7 / 2.1 → 55.3%", abs(B.prematch_p(1.7, 2.1) - (1 / 1.7) / (1 / 1.7 + 1 / 2.1)) < 1e-9 and B.prematch_p(None, 2) == 0.5)
check("кэфы с маржой 8% и шагами: 50% → 1.84, 30% → 3.00, 10% → 9.25", (B.qodds(0.5), B.qodds(0.3), B.qodds(0.1)) == (1.84, 3.0, 9.25))
check("кэфы монотонны и в пределах 1.02–30", all(B.qodds(p / 100) >= B.qodds((p + 1) / 100) for p in range(1, 99))
      and B.qodds(0.999) == 1.02 and B.qodds(0.0001) == 30.0)
check("сумма обратных кэфов > 1 (маржа есть) на всей шкале", all(1 / B.qodds(p / 100) + 1 / B.qodds(1 - p / 100) > 1.0 for p in range(5, 96)))
check("вес башен: все живы = 1.52 (3×(0.06+0.10+0.18) + 2×0.25), без T1 — меньше", abs(B.tower_score(0x7FF) - 1.52) < 1e-9
      and abs(B.tower_score(0x7FF & ~0b1001001) - (1.52 - 0.18)) < 1e-9)

g0 = DLV.norm_steam(steam["result"]["games"][0])
check("из Steam сохраняются битовые маски башен и бараков", g0["radiant"]["tower_mask"] == 1974 and g0["dire"]["barracks_mask"] == 51)


def clean(t=1200, lead=0):
    g = copy.deepcopy(g0)
    g["time"], g["lead"] = t, lead
    for k in ("radiant", "dire"):
        g[k].update(tower_mask=2047, barracks=6, barracks_mask=63, score=10, series_wins=0)
        for p in g[k]["players"]:
            p["items"] = [1, 0, 0, 0, 0, 0]
    return g


EVEN = {"odds_1": 1.85, "odds_2": 1.85}
zl = B.map_logit(clean(), 0.0)
check("равные команды, ровная игра — около 50% (небольшой плюс стороне Radiant)", 0.5 < B.sig(zl) < 0.53, B.sig(zl))
p5k = B.sig(B.map_logit(clean(1200, 5000), 0.0))
check("+5k золота на 20-й минуте → 65–75%", 0.65 < p5k < 0.75, p5k)
check("тот же отрыв раньше в игре весит больше", B.sig(B.map_logit(clean(600, 5000), 0)) > p5k > B.sig(B.map_logit(clean(2400, 5000), 0)))
ga = clean(1500); ga["radiant"]["players"][0]["items"][2] = B.AEGIS
check("Аегис у команды повышает шанс", B.map_logit(ga, 0) > B.map_logit(clean(1500), 0))
gr = clean(1800); gr["dire"]["barracks"] = 0
check("мега-крипы (0 бараков у Dire) → шанс Radiant > 90%", B.sig(B.map_logit(gr, 0)) > 0.9)
check("сила по прематчу сдвигает старт карты", B.sig(B.map_logit(clean(0), B.logit(0.65))) > 0.65)

print("\n== Выключатель и задержка DotaTV")
B._reset_for_tests()
B.ENABLED = False
pz = B.price(clean(1200), EVEN, False)
check("выключатель DOTABET_ENABLED=0 → рынки закрыты с пояснением", not pz["open"] and "временно закрыты" in pz["reason"]
      and all(not m["open"] and m["odds"] is None for m in pz["markets"]), pz)
B.ENABLED = True
B._reset_for_tests()
gl = clean(1200); gl["delay"] = 600
check("DOTABET_MAX_DELAY=0 (по умолчанию) → задержка 10 мин не закрывает рынки", B.MAX_DELAY == 0 and B.price(gl, EVEN, False)["open"])
B.MAX_DELAY = 120
B._reset_for_tests()
pl = B.price(gl, EVEN, False)
check("Steam сообщает задержку 10 мин → рынки закрыты: «отстают от трансляции на 10 мин»", not pl["open"] and "на 10 мин" in pl["reason"], pl["reason"])
B._reset_for_tests()
gl["delay"] = 120
check("задержка 2 мин — в пределах DOTABET_MAX_DELAY=120 → рынки открыты", B.price(gl, EVEN, False)["open"])
B.MAX_DELAY = 0

print("\n== Рынки, приостановка, закрытие")
B._reset_for_tests()
g = clean(1200, 0); g["radiant"]["series_wins"] = 1
pr = B.price(g, EVEN, False, now=1000.0)
mk = {m["key"]: m for m in pr["markets"]}
check("два рынка: карта 2 и матч BO3, оба открыты", set(mk) == {"map", "match"} and mk["map"]["open"] and mk["match"]["open"]
      and mk["map"]["title"] == "Победа на карте 2" and "BO3" in mk["match"]["title"], pr)
check("при счёте серии 1:0 у Radiant шанс на матч выше, чем на карту", mk["match"]["p"] > mk["map"]["p"])
check("лимит 10 000 000 и задержка из настроек", pr["max"] == 10_000_000 and pr["delay"] == 1.0)
g_od = clean(); g_od["source"] = "opendota"
check("OpenDota (без полного скорборда) → live-ставок нет", not B.price(g_od, EVEN, False)["open"])
B._reset_for_tests()
g1 = clean(1200, 1000); B.observe(g1, now=100.0)
g2 = clean(1205, 4000); B.observe(g2, now=105.0)
p2 = B.price(g2, EVEN, False, now=106.0)
check("скачок золота на 3000 за одно обновление → приём приостановлен с причиной", p2["suspended"] and p2["why"] == "резкий скачок золота" and p2["susp_left"] > 0, p2)
check("через 15 с приостановка снята", not B.price(g2, EVEN, False, now=121.0)["suspended"])
g3 = clean(1210, 4000); g3["dire"]["barracks"] = 5; B.observe(g3, now=125.0)
check("пал барак → приостановка", B.price(g3, EVEN, False, now=126.0)["why"] == "пал барак")
B.observe(g3, now=170.0)   # время игры не менялось 45 с — пауза
check("время игры стоит > 30 с → рынок закрыт (пауза)", "Пауза" in (B.price(g3, EVEN, False, now=171.0)["reason"] or ""))
B._reset_for_tests()
g4 = clean(2400, 0); g4["dire"]["tower_mask"] = 2047 & ~(1 << 9) & ~(1 << 10)
check("обе T4 Dire пали → «атакуют трон», рынок закрыт", "трон" in (B.price(g4, EVEN, False)["reason"] or ""))
B._reset_for_tests()
g5 = clean(2400, 30000); g5["dire"]["barracks"] = 0
p5 = B.price(g5, EVEN, False)
check("исход почти решён (> 95%) → рынок карты закрыт", not p5["markets"][0]["open"] and p5["markets"][0]["reason"] == "Исход почти решён", p5["markets"][0])
B._reset_for_tests()
g6 = clean(); g6["best_of"] = 1
check("BO1 — только рынок карты", [m["key"] for m in B.price(g6, EVEN, False)["markets"]] == ["map"])
B._reset_for_tests()
check("swap: сила хозяина ленты уходит команде за Dire", B.price(clean(0), {"odds_1": 1.3, "odds_2": 3.5}, True)["markets"][0]["p"] < 0.5)

# ====================================================================== API
print("\n== API: приём ставки в два шага")
c = TestClient(A.app)
c.__enter__()
UID = 801
H = {"X-Telegram-Init-Data": init_data(UID, "Лайвер")}
c.get("/api/me", headers=H)
give(UID, 50_000_000)
now = datetime.now(timezone.utc)
iso = lambda d: d.strftime(DLV.ISO)
with core.db() as conn:
    cur = conn.execute("INSERT INTO events (sport, title, starts_at, status, odds_1, odds_x, odds_2, created_at) VALUES (?,?,?,?,?,?,?,?)",
                       ("Dota 2", "Gaimin Gladiators — Spirit", iso(now - timedelta(minutes=40)), "closed", 1.7, None, 2.1, core.now_iso()))
    E1 = cur.lastrowid
tmp = os.path.join(tempfile.mkdtemp(), "s.json")
json.dump(steam, open(tmp, "w"))
DLV.FIXTURE = tmp
DLV._reset_for_tests()
m = c.get("/api/v2/dotalive/match/8123456789", headers=H).json()
L = m["game"]["live"]
check("в ответе матча есть live-рынки (swap: Spirit за Radiant — гость ленты)", L and L["swap"] and L["open"] and len(L["markets"]) == 2, L)
mm = {x["key"]: x for x in L["markets"]}
lst = c.get("/api/v2/dotalive/list", headers=H).json()
check("в списке у матча отметка «ставки live»", [g for g in lst["games"] if g["id"] == "8123456789"][0]["live_bet"])
check("матч без связи с лентой не принимает ставки", c.post("/api/v2/dotalive/bet/start", headers=H, json={"mid": "8123456791", "market": "map", "pick": "r", "odds": 2, "amount": 1000}).status_code == 409)
check("больше 10 000 000 — отказ", c.post("/api/v2/dotalive/bet/start", headers=H, json={"mid": "8123456789", "market": "map", "pick": "r", "odds": 2, "amount": 10_000_001}).status_code == 400)
check("неверный рынок — 400", c.post("/api/v2/dotalive/bet/start", headers=H, json={"mid": "8123456789", "market": "x", "pick": "r", "odds": 2, "amount": 1000}).status_code == 400)
o_map = mm["map"]["odds"]["r"]
b0 = bal(UID)
r = c.post("/api/v2/dotalive/bet/start", headers=H, json={"mid": "8123456789", "market": "map", "pick": "r", "odds": o_map, "amount": 2_000_000}).json()
check("шаг 1: заявка принята, ждать 1 с, деньги ещё не списаны", r["ok"] and r["token"] and r["wait"] == 1.0 and bal(UID) == b0, r)
r2 = c.post("/api/v2/dotalive/bet/confirm", headers=H, json={"token": r["token"]}).json()
check("подтверждение раньше задержки → «подождите»", not r2["ok"] and r2.get("wait"), r2)
H2 = {"X-Telegram-Init-Data": init_data(802, "Чужой")}
c.get("/api/me", headers=H2)
check("чужой токен не подходит", c.post("/api/v2/dotalive/bet/confirm", headers=H2, json={"token": r["token"]}).status_code == 409)
time.sleep(1.05)
r3 = c.post("/api/v2/dotalive/bet/confirm", headers=H, json={"token": r["token"]}).json()
check("шаг 2: ставка принята по тому же кэфу", r3["ok"] and r3["odds"] == o_map and r3["amount"] == 2_000_000 and "Team Spirit" in r3["label"]
      and "карта 2" in r3["label"], r3)
check("списано 2 000 000, журнал «bet» (опыт за ставку — как у обычных ставок)", kind_sum(UID, "bet") == -2_000_000
      and sql("select count(*) from transactions where user_id=? and kind='bet' and note like 'Live-ставка Dota 2:%'", (UID,), fetch=True)[0][0] == 1)
row = sql("select market, pick, side, team, map_no, best_of, wins_home, wins_away, game_time, status from dota_live_bets where id=?", (r3["id"],), fetch=True)[0]
check("в базе: карта, Spirit = гость ленты (away), Radiant, карта 2 из BO3, серия 0:1 по ленте", tuple(row) == ("map", "away", "r", "Team Spirit", 2, 3, 0, 1, 1874, "pending"), row)
check("повторное подтверждение того же токена — отказ", c.post("/api/v2/dotalive/bet/confirm", headers=H, json={"token": r["token"]}).status_code == 409)

# кэф упал за 5 с: у Radiant (Spirit) прибавилось 2 400 золота (меньше порога приостановки)
o_match = o_map
r = c.post("/api/v2/dotalive/bet/start", headers=H, json={"mid": "8123456789", "market": "map", "pick": "r", "odds": o_match, "amount": 1_000_000}).json()
s2 = copy.deepcopy(steam); sb = s2["result"]["games"][0]["scoreboard"]; sb["duration"] = 1879.0
for p in sb["radiant"]["players"]:
    p["net_worth"] += 480
json.dump(s2, open(tmp, "w"))
DLV._state["t"] -= 100
time.sleep(1.05)
r4 = c.post("/api/v2/dotalive/bet/confirm", headers=H, json={"token": r["token"]}).json()
check("кэф упал за время задержки → «Кэф изменился», деньги не списаны", not r4["ok"] and r4["changed"] and r4["odds"] < o_match and r4["was"] == o_match
      and kind_sum(UID, "bet") == -2_000_000, r4)
r = c.post("/api/v2/dotalive/bet/start", headers=H, json={"mid": "8123456789", "market": "map", "pick": "r", "odds": r4["odds"], "amount": 1_000_000}).json()
time.sleep(1.05)
r5 = c.post("/api/v2/dotalive/bet/confirm", headers=H, json={"token": r["token"]}).json()
check("повторно по новому кэфу — принято", r5["ok"] and r5["odds"] == r4["odds"], r5)
o_m = c.get("/api/v2/dotalive/match/8123456789", headers=H).json()["game"]["live"]["markets"][1]["odds"]["r"]
r = c.post("/api/v2/dotalive/bet/start", headers=H, json={"mid": "8123456789", "market": "match", "pick": "r", "odds": o_m, "amount": 1_000_000}).json()
time.sleep(1.05)
r6 = c.post("/api/v2/dotalive/bet/confirm", headers=H, json={"token": r["token"]}).json()
check("ставка на матч (live) принята", r6["ok"] and "(матч)" in r6["label"], r6)
r = c.post("/api/v2/dotalive/bet/start", headers=H, json={"mid": "8123456789", "market": "map", "pick": "d", "odds": 99, "amount": 1000}).json()
check("старт со «слишком хорошим» кэфом → сразу «Кэф изменился»", not r["ok"] and r["changed"], r)

# резкое событие → приостановка
s3 = copy.deepcopy(s2); sb = s3["result"]["games"][0]["scoreboard"]; sb["duration"] = 1884.0; sb["dire"]["barracks_state"] = 3
json.dump(s3, open(tmp, "w"))
DLV._state["t"] -= 100
m = c.get("/api/v2/dotalive/match/8123456789", headers=H).json()
check("пал барак → в ответе suspended и причина", m["game"]["live"]["suspended"] and m["game"]["live"]["why"] == "пал барак", m["game"]["live"])
rs = c.post("/api/v2/dotalive/bet/start", headers=H, json={"mid": "8123456789", "market": "map", "pick": "r", "odds": 1.5, "amount": 1000})
check("во время приостановки ставка не принимается (409)", rs.status_code == 409 and "приостановлен" in rs.json()["detail"], rs.text)
check("денег не хватает — 400", c.post("/api/v2/dotalive/bet/start", headers=H2, json={"mid": "8123456789", "market": "map", "pick": "r", "odds": 1.5, "amount": 5_000_000}).status_code in (400, 409))
my = c.get(f"/api/v2/dotalive/mybets?event_id={E1}", headers=H).json()["bets"]
check("«Мои live-ставки»: 3 ставки, с возможной выплатой", len(my) == 3 and all(b["status"] == "pending" and b["potential"] > b["amount"] for b in my))

# ====================================================================== расчёт
print("\n== Расчёт")
check("пока карта идёт и матч не рассчитан — ничего не рассчитано", B.settle() == 0)
# следующая карта серии: у Spirit (Radiant) стало 2 победы → карту 2 выиграл Spirit
s4 = copy.deepcopy(s3); g4 = s4["result"]["games"][0]; g4["match_id"] = 8123459999; g4["radiant_series_wins"] = 2; g4["scoreboard"]["duration"] = 30.0
json.dump(s4, open(tmp, "w"))
DLV._state["t"] -= 100
c.get("/api/v2/dotalive/list", headers=H)
check("победитель карты выведен из следующей карты серии", DLV.map_winners().get("8123456789") == "Team Spirit", DLV.map_winners())
b1 = bal(UID)
n = B.settle()
st = sql("select status, payout from dota_live_bets where id=?", (r3["id"],), fetch=True)[0]
st_b = sql("select status, payout from dota_live_bets where id=?", (r5["id"],), fetch=True)[0]
check("обе ставки на карту выиграли: 2 000 000 × кэф и 1 000 000 × новый кэф", n == 2 and st[0] == "won" and st[1] == core.pay(2_000_000, o_map)
      and tuple(st_b) == ("won", core.pay(1_000_000, r5["odds"])) and bal(UID) == b1 + st[1] + st_b[1], (n, st, st_b))
check("повторная сверка ничего не платит дважды", B.settle() == 0 and bal(UID) == b1 + st[1] + st_b[1])
# матч рассчитан лентой: победил хозяин (GG) → ставка на Spirit в матче проиграла
sql("update events set status='settled', result='1' where id=?", (E1,))
n = B.settle()
st5 = sql("select status, payout from dota_live_bets where id=?", (r6["id"],), fetch=True)[0]
check("ставка на матч: лента рассчитала «1» (GG) → проигрыш", n == 1 and tuple(st5) == ("lost", 0), st5)

# карта по OpenDota и возврат через 24 ч
with core.db() as conn:
    def mkbet(mid, side, pick, status_age_h=0, market="map", wins=(0, 0)):
        t = (datetime.now(timezone.utc) - timedelta(hours=status_age_h)).strftime(DLV.ISO)
        conn.execute("""INSERT INTO dota_live_bets (user_id, event_id, match_id, market, pick, side, team, label, map_no, best_of, wins_home,
                        wins_away, game_time, amount, odds, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                     (UID, E1, mid, market, pick, side, "Team X", "Team X — победа", 1, 3, wins[0], wins[1], 600, 100_000, 2.0, t))
        return conn.execute("select max(id) from dota_live_bets").fetchone()[0]
    W1 = mkbet("7000000001", "d", "home", 1)
    W2 = mkbet("7000000002", "r", "home", 25)
    W3 = mkbet("7000000003", "r", "home", 1, wins=(1, 1))   # решающая карта: матч выиграл хозяин → карта тоже его
    W4 = mkbet("7000000004", "r", "home", 1)                # OpenDota ещё не знает
calls = []
B.od_map_winner = lambda mid: calls.append(mid) or ("d" if mid == "7000000001" else None)
n = B.settle()
res = {i: tuple(sql("select status, payout from dota_live_bets where id=?", (i,), fetch=True)[0]) for i in (W1, W2, W3)}
check("карта по OpenDota (radiant_win=false → Dire) → выигрыш", res[W1] == ("won", 200_000), res)
check("OpenDota не знает, прошло 24 ч → возврат ставки", res[W2] == ("refund", 100_000), res)
check("решающая карта при 1:1 → её выиграл победитель матча (без OpenDota)", res[W3] == ("won", 200_000) and "7000000003" not in calls, (res, calls))
check("OpenDota ещё не знает — ставка ждёт", sql("select status from dota_live_bets where id=?", (W4,), fetch=True)[0][0] == "pending")
check("OpenDota спрашиваем не чаще раза в 3 минуты на карту", B.settle() == 0 and calls.count("7000000004") == 1, calls)
check("журнал сходится: выигрыши и возвраты записаны", kind_sum(UID, "win") == core.pay(2_000_000, o_map) + core.pay(1_000_000, r5["odds"]) + 400_000 and kind_sum(UID, "refund") == 100_000)

print("\n== 📡 Кэфы с линии Fonbet (extras/fonodds.py)")
from extras import fonodds as FO
FL = {"t1": 2.4, "t2": 1.55, "m1": 1.8, "m2": 1.95, "blocks": [], "score": (0, 1), "drop": False, "fail": False, "calls": [],
      "pv": 1000, "frozen": False, "params": []}
ROOT = {"id": 500, "level": 1, "sportId": 144795, "team1": "Team Spirit", "team2": "Gaimin Gladiators", "place": "live"}


def _fon_get(path, params, timeout):
    FL["calls"].append((path, params.get("eventId")))
    FL["params"].append(dict(params))
    if FL["fail"]:
        raise _rq.ConnectionError("линия не отвечает")
    if path == "/events/listBase":
        time.sleep(0.3)
        return {"sports": [{"id": 144795, "name": "Dota 2. DreamLeague"}, {"id": 7, "name": "Counter-Strike. IEM"}],
                "events": [ROOT, {"id": 501, "parentId": 500, "level": 2, "sportId": 144795, "name": "1-я карта"},
                           {"id": 502, "parentId": 500, "level": 2, "sportId": 144795, "name": "2-я карта"},
                           {"id": 503, "parentId": 500, "level": 2, "sportId": 144795, "name": "Показатели 2-я карта"},
                           {"id": 600, "level": 1, "sportId": 7, "team1": "Team Spirit", "team2": "Gaimin Gladiators"}],
                "customFactors": []}, 5000
    if path == "/events/event" and params["eventId"] == 500:
        m1 = 1.3 if FL["drop"] else FL["m1"]
        fac = [{"e": 502, "factors": [{"f": 921, "v": m1}, {"f": 923, "v": FL["m2"]}]}]
        if FL["t1"]:
            fac.append({"e": 500, "factors": [{"f": 921, "v": FL["t1"]}, {"f": 923, "v": FL["t2"]}, {"f": 3262, "v": 1.3}]})
        if not FL["frozen"]:
            FL["pv"] += 1
        return {"fromVersion": 0, "packetVersion": FL["pv"], "events": [ROOT, {"id": 502, "parentId": 500, "level": 2, "name": "2-я карта"}],
                "customFactors": fac, "eventBlocks": FL["blocks"],
                "eventMiscs": [{"id": 500, "score1": FL["score"][0], "score2": FL["score"][1]}]}, 900
    raise _rq.HTTPError("404")


_orig_http = FO._http_get
FO._http_get = _fon_get
line = _fon_get("/events/listBase", {}, 1)[0]; FL["calls"].clear()
ms = FO.dota_matches(line)
check("линия: только Dota (CS с теми же командами отброшен), карты 1 и 2 (без «Показатели»)", len(ms) == 1 and ms[0]["fid"] == 500
      and ms[0]["children"] == {1: 501, 2: 502}, ms)
mt, sw = FO.pair({"home": "Gaimin Gladiators", "away": "Spirit"}, ms)
check("пара с лентой по обеим командам: team1 Fonbet = гость ленты", mt and mt["fid"] == 500 and sw is True)
check("блокировки: partial — отдельные факторы, иначе всё событие", FO.parse_blocks({"eventBlocks": [
    {"eventId": 1, "state": "partial", "factors": [921]}, {"eventId": 2, "state": "blocked"}]}) == {1: {921}, 2: None})

B.SOURCE = "fonbet"
FO.POLL_TTL = 0
B._reset_for_tests(); FO._reset_for_tests()
json.dump(steam, open(tmp, "w"))
with core.db() as conn:
    E2 = conn.execute("INSERT INTO events (sport, title, starts_at, status, odds_1, odds_x, odds_2, created_at) VALUES (?,?,?,?,?,?,?,?)",
                      ("Dota 2", "Gaimin Gladiators — Team Spirit", iso(now - timedelta(minutes=30)), "closed", 1.7, None, 2.1, core.now_iso())).lastrowid
    E3 = conn.execute("INSERT INTO events (sport, title, starts_at, status, odds_1, odds_x, odds_2, created_at) VALUES (?,?,?,?,?,?,?,?)",
                      ("Dota 2", "OG — Tundra", iso(now - timedelta(minutes=20)), "closed", 1.9, None, 1.9, core.now_iso())).lastrowid
DLV._reset_for_tests()


def live_now():
    DLV._state["t"] -= 100
    return c.get("/api/v2/dotalive/match/8123456789", headers=H).json()["game"]["live"]


L0 = live_now()
check("первый запрос: полная линия качается в фоне, рынки закрыты «Ищем этот матч…»", L0["source"] == "fonbet" and not L0["open"]
      and "Ищем" in L0["reason"], L0)
for _ in range(60):
    if not FO._disc["busy"] and FO._disc["found"]:
        break
    time.sleep(0.05)
check("линия скачана один раз, пара найдена: событие ленты ↔ матч Fonbet 500", FL["calls"].count(("/events/listBase", None)) == 1
      and FO._disc["found"].get(E2, {}).get("fid") == 500, FO.status())
check("матча нет в линии букмекера → «absent»", FO.quote(E3, 1)["status"] == "absent")
L1 = live_now()
mk = {m["key"]: m for m in L1["markets"]}


def fair(a, b):
    return (1 / a) / (1 / a + 1 / b)


exp_map = (B.qodds(fair(1.8, 1.95)), B.qodds(1 - fair(1.8, 1.95)))
exp_match = (B.qodds(fair(2.4, 1.55)), B.qodds(1 - fair(2.4, 1.55)))
check("оба рынка открыты по кэфам Fonbet: карта 2 (П1/П2 события «2-я карта») и матч", L1["open"] and mk["map"]["open"] and mk["match"]["open"]
      and (mk["map"]["odds"]["r"], mk["map"]["odds"]["d"]) == exp_map and (mk["match"]["odds"]["r"], mk["match"]["odds"]["d"]) == exp_match,
      (L1, exp_map, exp_match))
check("Spirit (Radiant) = team1 Fonbet: на матч 2.40 у букмекера → у нас ниже из-за нашей маржи", mk["match"]["odds"]["r"] < 2.4
      and mk["match"]["odds"]["d"] < 1.55 and 1 / mk["match"]["odds"]["r"] + 1 / mk["match"]["odds"]["d"] > 1.07)
check("снимок матча запрашивается лёгким /events/event (не полной линией)", ("/events/event", 500) in FL["calls"]
      and FL["calls"].count(("/events/listBase", None)) == 1)
FL["blocks"] = [{"eventId": 502, "state": "partial", "factors": [921, 923]}]
L2 = live_now(); mk = {m["key"]: m for m in L2["markets"]}
check("букмекер приостановил карту → карта закрыта «Приостановлено у букмекера», матч открыт", not mk["map"]["open"]
      and "Приостановлено" in mk["map"]["reason"] and mk["match"]["open"], L2)
FL["blocks"] = [{"eventId": 500, "state": "blocked"}]
mk = {m["key"]: m for m in live_now()["markets"]}
check("заблокирован весь матч → рынок матча закрыт", not mk["match"]["open"] and "Приостановлено" in mk["match"]["reason"])
FL["blocks"] = []; FL["t1"] = None
mk = {m["key"]: m for m in live_now()["markets"]}
check("букмекер снял П1/П2 на матч → «Букмекер снял рынок»", not mk["match"]["open"] and mk["match"]["reason"] == "Букмекер снял рынок")
FL["t1"] = 2.4; FL["score"] = (1, 1)
mk = {m["key"]: m for m in live_now()["markets"]}
check("у букмекера уже карта 3, а Steam показывает карту 2 → «Трансляция отстаёт», рынок карты закрыт", not mk["map"]["open"]
      and "Трансляция отстаёт" in mk["map"]["reason"] and "карта 3" in mk["map"]["reason"] and mk["match"]["open"], mk)
FL["score"] = (0, 1)

# ставка: кэф упал у букмекера за 5 с задержки → при подтверждении линия запрашивается заново
mk = {m["key"]: m for m in live_now()["markets"]}
o_f = mk["map"]["odds"]["r"]
r = c.post("/api/v2/dotalive/bet/start", headers=H, json={"mid": "8123456789", "market": "map", "pick": "r", "odds": o_f, "amount": 500_000}).json()
FL["drop"] = True
n_ev = FL["calls"].count(("/events/event", 500))
time.sleep(1.05)
bet0 = kind_sum(UID, "bet")
r7 = c.post("/api/v2/dotalive/bet/confirm", headers=H, json={"token": r["token"]}).json()
check("кэф Fonbet упал за задержку → перед приёмом свежий снимок линии и «Кэф изменился», деньги не списаны",
      not r7["ok"] and r7["changed"] and r7["odds"] == B.qodds(fair(1.3, 1.95)) and FL["calls"].count(("/events/event", 500)) > n_ev
      and kind_sum(UID, "bet") == bet0, r7)
r = c.post("/api/v2/dotalive/bet/start", headers=H, json={"mid": "8123456789", "market": "map", "pick": "r", "odds": r7["odds"], "amount": 500_000}).json()
time.sleep(1.05)
r8 = c.post("/api/v2/dotalive/bet/confirm", headers=H, json={"token": r["token"]}).json()
check("по новому кэфу — принято, в базе карта 2 и кэф букмекера с нашей маржой", r8["ok"] and r8["odds"] == r7["odds"]
      and kind_sum(UID, "bet") == bet0 - 500_000
      and tuple(sql("select map_no, odds from dota_live_bets where id=?", (r8["id"],), fetch=True)[0]) == (2, r7["odds"]), r8)
FL["drop"] = False

# диагностика и обход кеша: снимок «застыл» (packetVersion не меняется) → адрес с меткой времени
Lx = live_now()
check("админу видно состояние линии: возраст снимка, версия пакета, когда менялись кэфы", Lx["fon_age"] is not None
      and isinstance(Lx["fon_pv"], int) and Lx["fon_chg"] is not None and Lx["fon_bust"] is False, Lx)
check("обычный режим: адрес без метки времени", "_" not in FL["params"][-1], FL["params"][-1])
FL["frozen"] = True
for _ in range(4):
    FO.poll(500, 502)
check("версия стоит, но прошло < 8 с — обход кеша ещё не включён", not FO._mode.get("auto_on"))
FO._snap[500]["pv_t"] -= 20
FO.poll(500, 502)
FO.poll(500, 502)
check("версия пакета не менялась 3+ опроса дольше 8 с → включён обход кеша, адрес с меткой времени", FO._mode.get("auto_on")
      and "_" in FL["params"][-1] and FL["params"][-1]["eventId"] == 500, FL["params"][-1])
hs = FO.status()["snapshots"]["500"]
check("история опросов для диагностики: версия, кэфы, режим", len(hs["polls"]) >= 5 and hs["polls"][-1]["bust"] is True
      and hs["polls"][-1]["map"][0] == 1.8 and hs["pv"] == FL["pv"], hs["polls"][-1])
FL["frozen"] = False; FO._mode.pop("auto_on", None)

FL["fail"] = True; FO.STALE_S = 0.4
time.sleep(0.5)
L3 = live_now()
check("линия не отвечает дольше FONBET_STALE → все рынки закрыты «Нет связи с линией букмекера»", not L3["open"]
      and "Нет связи" in L3["reason"] and all(not m["open"] for m in L3["markets"]), L3)
rs = c.post("/api/v2/dotalive/bet/start", headers=H, json={"mid": "8123456789", "market": "match", "pick": "r", "odds": 1.5, "amount": 1000})
check("без свежей линии ставка не принимается (409)", rs.status_code == 409, rs.text)
FL["fail"] = False; FO.STALE_S = 20
B.SOURCE = "auto"; FO._reset_for_tests()
FO._disc.update(tried={E2}, t=time.time())   # «линия скачана, пары нет»
L4 = live_now()
check("DOTABET_SOURCE=auto: без линии Fonbet — своя модель по Steam", L4["source"] == "model", L4.get("source"))
B.SOURCE = "model"
st_ = FO.status()
check("статус для админа: адреса линии, пары, снимки", st_["hosts"] and "paired" in st_ and "snapshots" in st_, st_)
sql("update events set status='settled', result='2' where id in (?, ?)", (E2, E3))
FO._http_get = _orig_http
FO._reset_for_tests()

print("\n== 🔧 Проверка источников кэфов (только админ)")
from extras import oddsprobe as OP
import requests as _rq


class _R:
    def __init__(self, url, code, text, ctype="application/json"):
        self.status_code, self.text, self.content, self.url = code, text, text.encode(), url
        self.headers = {"content-type": ctype}

    def json(self):
        import json as _j
        return _j.loads(self.text)

    def raise_for_status(self):
        if self.status_code >= 400:
            raise _rq.HTTPError(str(self.status_code))


FON = ('{"sports":[{"id":1,"name":"Киберспорт"},{"id":77,"name":"Dota 2. PGL"}],'
       '"events":[{"id":5,"level":1,"place":"live","sportId":77,"team1":"Team Spirit","team2":"Gaimin Gladiators"}],'
       '"customFactors":[{"e":5,"factors":[{"f":921,"v":1.65},{"f":923,"v":2.2}]}]}')


def _fake_get(url, **k):
    if "geoblock" in url:
        return _R(url, 200, '{"blocked":false,"ip":"3.120.0.1","country":"DE"}')
    if "lb51" in url:
        return _R(url, 200, FON)
    if "leon.ru" in url:
        return _R(url, 200, "<h1>Access denied</h1>", "text/html")
    raise _rq.ConnectionError("нет связи")


OP.requests.get = _fake_get
OP.PROBE_PAUSE = 0
HA = {"X-Telegram-Init-Data": init_data(1, "Админ")}
c.get("/api/me", headers=HA)
check("обычному игроку — 403", c.get("/api/v2/dotalive/admin/oddsprobe", headers=H).status_code == 403)
rp = c.get("/api/v2/dotalive/admin/oddsprobe", headers=HA)
res = {x["name"]: x for x in rp.json().get("results", [])}
check("админу — результаты: цепочка Fonbet + сырые данные (драфт?) + все источники", rp.status_code == 200 and len(res) == len(OP.SOURCES) + 2
      and "Fonbet: сырые данные матча (есть ли драфт?)" in res, rp.text[:300])
check("страна и IP сервера, как их видят сайты", rp.json().get("region") == "DE · 3.120.0.1", rp.json().get("region"))
fb = res.get("Fonbet: линия → матч Dota → кэфы", {})
check("Fonbet: линия → live-матч Dota → снимок матча → кэфы П1/П2", fb.get("ok") and fb["dota"] == 1 and '"match_odds": [1.65, 2.2, false]' in fb["snippet"]
      and "Team Spirit — Gaimin Gladiators" in fb["snippet"], fb)
fsn = json.loads(fb.get("snippet") or "{}")
check("эксперимент «обновляется ли снимок»: 3 круга — обычный адрес, с меткой времени, инкрементальная лента",
      len(fsn.get("rounds", [])) == 3 and all(set(r) == {"plain", "bust", "delta"} for r in fsn["rounds"])
      and fsn["rounds"][0]["plain"]["match"][:2] == [1.65, 2.2], fsn.get("rounds"))
check("в отчёте — состояние live-линии (адреса, пары, снимки)", "hosts" in rp.json().get("fonbet_live", {}), rp.json().get("fonbet_live"))
pm = res.get("Polymarket (тег dota-2)", {})
check("Polymarket: нет связи → ошибка в отчёте, остальное не сломалось", not pm.get("ok") and "нет связи" in (pm.get("error") or ""), pm)
check("повторная проверка сразу — 429", c.get("/api/v2/dotalive/admin/oddsprobe", headers=HA).status_code == 429)

import asyncio as _aio
import threading as _th
_sent = []


class _FakeBot:
    async def send_document(self, chat_id, document, caption=None):
        _sent.append((chat_id, document.filename, document.data))


_loop = _aio.new_event_loop()
_th.Thread(target=_loop.run_forever, daemon=True).start()
_old_bot, _old_loop = core.ctx.bot, core.ctx.loop
core.ctx.bot, core.ctx.loop = _FakeBot(), _loop
check("отправка файлом: игроку — 403", c.post("/api/v2/dotalive/admin/oddsprobe/send", headers=H).status_code == 403)
rs = c.post("/api/v2/dotalive/admin/oddsprobe/send", headers=HA)
import json as _json
check("отправка файлом: бот прислал админу JSON-файл с последним результатом", rs.status_code == 200 and len(_sent) == 1 and _sent[0][0] == 1
      and _sent[0][1].startswith("oddsprobe_") and _sent[0][1].endswith(".json")
      and _json.loads(_sent[0][2])["region"] == "DE · 3.120.0.1", (rs.text, _sent[:1]))
check("в файле — полные сырые данные Fonbet (fon_raw), на экране их нет", "fon_raw" in _json.loads(_sent[0][2]) and "fon_raw" not in rp.json(),
      list(_json.loads(_sent[0][2]).keys()))
core.ctx.bot = None
check("бот недоступен → 503 с понятным текстом", c.post("/api/v2/dotalive/admin/oddsprobe/send", headers=HA).status_code == 503)
core.ctx.bot, core.ctx.loop = _old_bot, _old_loop
_loop.call_soon_threadsafe(_loop.stop)
c.__exit__(None, None, None)

print(f"\nИтого: {OK} ✓, {FAIL} ✗")
sys.exit(1 if FAIL else 0)
