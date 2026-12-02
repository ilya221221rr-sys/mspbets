"""
Самопроверка обновления экономики (ноябрь 2026):
  * лимит ставки 1 млрд PTS на матчи и в играх;
  * джекпот: стартовые банки Grand 10 млн / Major 5 млн / Mini 1 млн, отчисления 0,3 / 0,2 / 0,1%;
  * сезонный пропуск: премиум 1 млн, уровни и награды ×10;
  * крутая кривая опыта профиля + разовый пересчёт с сохранением уровней;
  * новая игра «Башня»;
  * короткие транзакции для Turso (фрибеты пачкой, награды пропуска разом, напоминания кусками).
    python tests/econ_selftest.py
Локальная база, Turso не трогается.
"""
import contextlib
import datetime
import hashlib
import hmac
import json
import logging
import os
import sys
import tempfile
import time
from urllib.parse import urlencode

logging.getLogger("httpx").setLevel(logging.WARNING)
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT); os.chdir(ROOT)
DB = os.path.join(tempfile.mkdtemp(), "econ.db")
os.environ.update(BOT_TOKEN="123456:TESTTOKEN", TURSO_DATABASE_URL="x", TURSO_AUTH_TOKEN="y", ADMIN_IDS="1", FEED_ENABLED="0", PLUS_BG="0")
import libsql
_real = libsql.connect
libsql.connect = lambda *a, **k: _real(DB)
import app as A
from extras import (blackjack, comeback, core, crash, duels, freebets, games, jackpot, markets, mexpress, plus, roulette, seasonpass,  # noqa: E401
                    tower, xpcurve)
from fastapi.testclient import TestClient

core.ctx.bot = None
markets._espn_score = lambda *a, **k: None
OK = FAIL = 0
BILLION = 1_000_000_000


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


class U:
    def __init__(s, c, uid, name="U"):
        s.c, s.uid, s.h = c, uid, {"X-Telegram-Init-Data": init_data(uid, name)}
    def get(s, p, **kw): return s.c.get(p, headers=s.h, **kw)
    def post(s, p, j=None): return s.c.post(p, headers=s.h, json=j or {})
    def bal(s): return s.get("/api/v2/me").json()["balance"]


def sql(q, args=(), fetch=False):
    conn = core.ctx.get_db()
    try:
        cur = conn.execute(q, args)
        r = cur.fetchall() if fetch else cur.lastrowid
        conn.commit()
        return r
    finally:
        conn.close()


def give(uid, amount):
    conn = core.ctx.get_db()
    core.adjust(conn, uid, amount, "admin", "тест")
    conn.commit(); conn.close()


def last_tx():
    return sql("select coalesce(max(id),0) from transactions", fetch=True)[0][0]


def journal_ok(uid, label):
    b = sql("select balance from users where user_id=?", (uid,), fetch=True)[0][0]
    sm = sql("select coalesce(sum(amount),0) from transactions where user_id=?", (uid,), fetch=True)[0][0]
    check(f"журнал сходится с балансом ({label})", 1000 + sm == b, (1000 + sm, b))


def manual_event(title, o, hours=5):
    st = (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%S+00:00")
    return sql("INSERT INTO events (sport, title, starts_at, status, odds_1, odds_x, odds_2, created_at) VALUES (?,?,?,?,?,?,?,?)",
               ("Dota 2", title, st, "open", o[0], o[1], o[2], core.now_iso()))


# --- счётчик запросов внутри одной транзакции (Turso откатывает долгие транзакции) ---
class Spy:
    """Обёртка соединения: считает запросы после первой записи (до неё транзакция не открыта)."""
    stats = []

    def __init__(s, conn):
        s._c, s.n, s.writing = conn, 0, False

    def execute(s, q, *a):
        head = q.lstrip().split(None, 1)[0].upper()
        if head not in ("SELECT", "WITH"):
            s.writing = True
        if s.writing:
            s.n += 1
        return s._c.execute(q, *a)

    def __getattr__(s, k):
        return getattr(s._c, k)


@contextlib.contextmanager
def spy_db():
    with core.db() as conn:
        sp = Spy(conn)
        yield sp
    Spy.stats.append(sp.n)


@contextlib.contextmanager
def spying(*mods):
    real = [m.db for m in mods]
    Spy.stats = []
    for m in mods:
        m.db = spy_db
    try:
        yield Spy.stats
    finally:
        for m, r in zip(mods, real):
            m.db = r


with TestClient(A.app) as c:
    a, b, adm = U(c, 100, "Алиса"), U(c, 200, "Боб"), U(c, 1, "Админ")
    for u in (a, b, adm):
        u.bal()

    # ------------------------------------------------------------------
    print("\n== лимит ставки 1 млрд")
    check("матчи: лимит по умолчанию 1 000 000 000", core.MAX_BET_SPORT == BILLION and markets.MAX_BET == BILLION and mexpress.MAX_BET == BILLION)
    check("игры: лимит 1 000 000 000 во всех играх",
          all(m.MAX_BET == BILLION for m in (games, crash, blackjack, roulette, duels, tower)) and core.MAX_BET_GAMES == BILLION)
    give(100, 3 * BILLION)
    ev = manual_event("Лимит — Матч", (1.9, 3.2, 1.9))
    r = a.post("/api/predict", {"event_id": ev, "points": BILLION + 1, "choice": "1"})
    check("ординар 1 000 000 001 → 400 «Максимальная ставка 1 000 000 000»", r.status_code == 400 and "1 000 000 000" in r.text, r.text)
    r = a.post("/api/predict", {"event_id": ev, "points": BILLION, "choice": "1"})
    check("ординар ровно 1 000 000 000 принят", r.status_code == 200, r.text)
    ev2, ev3 = manual_event("Лимит — Экспресс 1", (2.0, 3.0, 2.0)), manual_event("Лимит — Экспресс 2", (2.0, 3.0, 2.0))
    r = a.post("/api/express", {"amount": BILLION + 1, "items": [{"event_id": ev2, "choice": "1"}, {"event_id": ev3, "choice": "2"}]})
    check("экспресс больше 1 млрд → 400", r.status_code == 400, r.text)
    r = a.post("/api/v2/games/dice", {"bet": BILLION + 1, "chance": 50, "direction": "under"})
    check("Dice: 1 000 000 001 → 400", r.status_code == 400 and "1 000 000 000" in r.text, r.text)
    r = a.post("/api/v2/games/coin", {"bet": 500_000_000, "side": "heads"})
    check("Монетка: ставка 500 000 000 принята (раньше лимит был 1 млн)", r.status_code == 200, r.text)
    check("в конфиге игр новый лимит", a.get("/api/v2/games/config").json()["max_bet"] == BILLION)
    journal_ok(100, "крупные ставки")

    # ------------------------------------------------------------------
    print("\n== уровни профиля: новая кривая")
    check("уровень n стоит 100·(n−1)³ XP", [core.xp_for_level(n) for n in (1, 2, 10, 20, 60)] == [0, 100, 72_900, 685_900, 20_537_900])
    check("level_for и xp_for_level согласованы (1…300)",
          all(core.level_for(core.xp_for_level(n)) == n and core.level_for(core.xp_for_level(n + 1) - 1) == n for n in range(1, 301)))
    check("огромный опыт без ошибок округления", core.level_for(10 ** 15) == core._icbrt(10 ** 13) + 1 == 21_545)
    # переход: старые уровни сохраняются
    samples = [0, 99, 100, 250, 2_500, 40_000, 348_100, 348_100 + 7_000, 1_000_000, 9_999_999]
    conv = [xpcurve.convert(x) for x in samples]
    check("пересчёт опыта: уровень тот же, что был по старой кривой",
          all(core.level_for(n) == xpcurve.old_level(o) for o, n in zip(samples, conv)), list(zip(samples, conv)))
    check("пересчёт опыта: опыт только растёт", all(n >= o for o, n in zip(samples, conv)))
    ol = xpcurve.old_level(348_100 + 7_000)  # 60-й уровень + ~6% пути к 61-му
    nx = xpcurve.convert(348_100 + 7_000)
    frac_new = (nx - core.xp_for_level(ol)) / (core.xp_for_level(ol + 1) - core.xp_for_level(ol))
    check(f"доля прогресса внутри уровня сохранена (ур. {ol})", ol == 60 and abs(frac_new - 7_000 / (100 * 60 ** 2 - 348_100)) < 0.001, frac_new)
    # миграция по базе
    for uid, xp in ((901, 0), (902, 2_500), (903, 348_100), (904, 40_123)):
        U(c, uid, f"P{uid}").bal()
        sql("UPDATE profiles SET xp=? WHERE user_id=?", (xp, uid))
    sql("DELETE FROM xp_curve_done"); sql("DELETE FROM plus_meta WHERE key=?", (xpcurve.FLAG,))
    before = dict(sql("SELECT user_id, xp FROM profiles", fetch=True))
    xpcurve.CHUNK = 2  # проверим работу кусками
    with spying(xpcurve) as st:
        n = xpcurve.migrate(plus.meta_get, plus.meta_set)
    after = dict(sql("SELECT user_id, xp FROM profiles", fetch=True))
    check(f"миграция: пересчитано {n} игроков кусками, в транзакции ≤ 2 запросов (было {max(st)})", n == len(before) and max(st) <= 2, st)
    check("миграция: у всех тот же уровень, что был", all(core.level_for(after[u]) == xpcurve.old_level(before[u]) for u in before), (before, after))
    check("уровень 60 остался 60 (VIP и ранг не потеряны)", core.level_for(after[903]) == 60 and core.vip_for(core.level_for(after[903])) == 4)
    check("повторный запуск ничего не меняет", xpcurve.migrate(plus.meta_get, plus.meta_set) == 0 and dict(sql("SELECT user_id, xp FROM profiles", fetch=True)) == after)
    sql("DELETE FROM plus_meta WHERE key=?", (xpcurve.FLAG,))
    check("даже без флага — уже пересчитанных не трогаем повторно", xpcurve.migrate(plus.meta_get, plus.meta_set) == 0 and dict(sql("SELECT user_id, xp FROM profiles", fetch=True)) == after)
    # бонусы за уровни: одной записью и только за новые уровни
    e = U(c, 905, "Ева"); e.bal(); give(905, 20 * BILLION)
    t0 = last_tx()
    r = e.post("/api/v2/games/coin", {"bet": BILLION, "side": "heads"})
    lv = core.level_for(sql("SELECT xp FROM profiles WHERE user_id=905", fetch=True)[0][0])
    ups = sql("SELECT amount, note FROM transactions WHERE user_id=905 AND kind='levelup' AND id>?", (t0,), fetch=True)
    exp = sum(n * 50 for n in range(2, lv + 1))
    check(f"ставка 1 млрд → сразу уровень {lv}: одна запись бонуса {exp} PTS", r.status_code == 200 and len(ups) == 1 and ups[0][0] == exp and lv > 50, (lv, ups))
    check("в ответе одно окно «Новый уровень»", sum(1 for x in r.json().get("unlocked", []) if str(x.get("key", "")).startswith("lvl")) == 1, r.json().get("unlocked"))
    sql("UPDATE profiles SET xp=0 WHERE user_id=905")  # уровень упал (например, после пересчёта) — заново за те же уровни не платим
    t1 = last_tx()
    e.post("/api/v2/games/coin", {"bet": BILLION, "side": "heads"})
    check("повторно за уже достигнутые уровни бонус не платится", sql("SELECT COUNT(*) FROM transactions WHERE user_id=905 AND kind='levelup' AND id>?", (t1,), fetch=True)[0][0] == 0)
    me = e.get("/api/v2/me").json()
    check("профиль: прогресс до следующего уровня по новой кривой", me.get("xp_next") == core.xp_for_level(me["level"] + 1) and me.get("xp_base") == core.xp_for_level(me["level"]), {k: me.get(k) for k in ("level", "xp", "xp_base", "xp_next")})
    journal_ok(905, "бонусы уровней")

    # ------------------------------------------------------------------
    print("\n== джекпот")
    st = a.get("/api/v2/jackpot").json()
    t = {x["key"]: x for x in st["tiers"]}
    check("стартовые банки: Grand 10 млн, Major 5 млн, Mini 1 млн", {k: v["seed"] for k, v in t.items()} == {"grand": 10_000_000, "major": 5_000_000, "mini": 1_000_000})
    check("отчисления: Grand 0,3%, Major 0,2%, Mini 0,1%", {k: v["rate_pct"] for k, v in t.items()} == {"grand": 0.3, "major": 0.2, "mini": 0.1}, {k: v["rate_pct"] for k, v in t.items()})
    check("частота срывов в 5 раз реже: Mini — 5 млн, Major — 60 млн, Grand — 750 млн", {k: v["every"] for k, v in t.items()} == {"mini": 5_000_000, "major": 60_000_000, "grand": 750_000_000})
    caps = {k: jackpot.chance(BILLION, k) for k in ("mini", "major", "grand")}
    check("одна ставка (даже 1 млрд) — не больше 1% шанса на уровень", all(abs(v - 0.01) < 1e-12 for v in caps.values()), caps)
    check("маленькая ставка — шанс пропорционален: 50 000 на Mini = 1%", abs(jackpot.chance(50_000, "mini") - 0.01) < 1e-12 and abs(jackpot.chance(10_000, "mini") - 0.002) < 1e-12)
    sql("UPDATE jackpot_pools SET cents=500000*100 WHERE tier='grand'")  # как было до обновления
    sql("UPDATE jackpot_pools SET cents=20000000*100 WHERE tier='mini'")  # уже вырос выше нового старта
    with core.db() as conn:
        jackpot.init(conn, plus.meta_get, plus.meta_set)
    pools = dict(sql("SELECT tier, cents/100 FROM jackpot_pools", fetch=True))
    check("старый маленький банк поднят до нового старта, большой не тронут", pools["grand"] == 10_000_000 and pools["mini"] == 20_000_000, pools)

    # ------------------------------------------------------------------
    print("\n== сезонный пропуск")
    p = a.get("/api/v2/pass").json()
    check("премиум 1 000 000, 1-й уровень 500 000, всего 36,75 млн", p["price"] == 1_000_000 and p["levels"][0]["cost"] == 500_000 and p["total_need"] == 36_750_000)
    tot = seasonpass.totals()
    check(f"награды ×10: бесплатно {tot['free']['pts']:,} + фрибеты {tot['free']['freebet']:,}, премиум {tot['premium']['pts']:,} + {tot['premium']['freebet']:,}",
          tot["free"]["pts"] == 960_000 and tot["premium"]["pts"] > 4 * seasonpass.PREMIUM_PRICE, tot)
    # все 30 уровней разом: одна короткая транзакция
    give(200, 100 * BILLION)
    conn = core.ctx.get_db(); core.game_bet(conn, 200, 40 * BILLION, "dice"); conn.commit(); conn.close()  # 25% = 10 млрд очков
    seasonpass._cache.clear(); seasonpass._txid.clear()
    check("пройдено 30 уровней", b.get("/api/v2/pass").json()["level"] == 30)
    check("премиум куплен", b.post("/api/v2/pass/buy").status_code == 200)
    b0, t0 = b.bal(), last_tx()
    with spying(seasonpass) as st:
        r = b.post("/api/v2/pass/claim")
    d = r.json()
    n_fb = sum(1 for x in d.get("rewards", []) if x["type"] == "freebet")
    pts = sum(x["amount"] for x in d.get("rewards", []) if x["type"] == "pts")
    check(f"забрал {len(d.get('rewards', []))} наград одним запросом: {pts:,} PTS и {n_fb} фрибетов", r.status_code == 200 and len(d["rewards"]) == 60 and d["pts"] == pts, r.text[:300])
    check(f"Turso: в транзакции получения наград {max(st)} запросов (не по 3 на каждую из 60 наград)", max(st) <= 12, st)
    check("баланс вырос ровно на сумму PTS-наград", b.bal() - b0 == pts + sum(x[0] for x in sql("SELECT amount FROM transactions WHERE user_id=200 AND id>? AND kind IN ('levelup','achievement')", (t0,), fetch=True)))
    check("фрибеты пропуска выданы", sql("SELECT COUNT(*) FROM w1_freebets WHERE user_id=200 AND source='pass'", fetch=True)[0][0] == n_fb == 15, n_fb)
    check("повторно → 400", b.post("/api/v2/pass/claim").status_code == 400)
    journal_ok(200, "пропуск")

    # ------------------------------------------------------------------
    print("\n== фрибеты пачкой (Turso)")
    U(c, 906, "Фил").bal()
    with core.db() as conn:
        ids = freebets.issue_many(conn, 906, [(1000, "a")] * 35, "admin", 3)
    check(f"35 фрибетов одним запросом → выдано {len(ids)} (лимит {freebets.MAX_ACTIVE})", len(ids) == freebets.MAX_ACTIVE == len(set(ids)))
    check("в базе ровно столько же", sql("SELECT COUNT(*) FROM w1_freebets WHERE user_id=906 AND status='active'", fetch=True)[0][0] == freebets.MAX_ACTIVE)
    with core.db() as conn:
        check("сверх лимита → пусто", freebets.issue_many(conn, 906, [(1000, "b")], "admin", 3) == [])
    r = adm.post("/api/v2/freebets/admin/give", {"target": "100", "amount": 5000, "count": 10, "days": 3})
    check("админ: 10 фрибетов разом", r.status_code == 200 and sql("SELECT COUNT(*) FROM w1_freebets WHERE user_id=100 AND source='admin'", fetch=True)[0][0] == 10, r.text)

    # ------------------------------------------------------------------
    print("\n== напоминания о бонусе за возвращение (Turso)")
    for uid in range(1001, 1013):
        sql("INSERT INTO transactions (user_id, amount, balance_after, kind, note, created_at) VALUES (?,?,0,'bet','тест',?)", (uid, -1000, core.now_iso()))
    sql("DELETE FROM cb_activity"); sql("DELETE FROM plus_meta WHERE key=?", (comeback.META_CURSOR,))
    comeback.UPSERT_CHUNK = 5
    with spying(comeback) as st:
        comeback.remind(plus.meta_get, plus.meta_set, force=True)
    users = sql("SELECT COUNT(DISTINCT user_id) FROM transactions WHERE kind IN ('bet','game_bet')", fetch=True)[0][0]
    check(f"активность всех {users} игроков записана кусками", sql("SELECT COUNT(*) FROM cb_activity", fetch=True)[0][0] == users)
    check(f"Turso: в каждой транзакции ≤ 2 запросов (максимум {max(st)})", max(st) <= 2, st)
    check("курсор журнала сдвинут", int(plus.meta_get(core.ctx.get_db(), comeback.META_CURSOR)) == last_tx())
    comeback.UPSERT_CHUNK = 200

    # ------------------------------------------------------------------
    print("\n== игра «Башня»")
    cfg = a.get("/api/v2/tower/config").json()
    check("5 сложностей, 9 этажей", [x["key"] for x in cfg["levels"]] == ["easy", "medium", "hard", "expert", "master"] and cfg["floors"] == 9)
    ok_rtp = True
    for key, (_, cells, traps) in tower.LEVELS.items():
        pr = (cells - traps) / cells
        for k in range(1, 10):
            rtp = tower.mult(key, k) * pr ** k
            ok_rtp = ok_rtp and 0.95 <= rtp <= 0.97 + 1e-9
    check("RTP каждого этажа каждой сложности — от 95 до 97%", ok_rtp)
    check("лёгкая: x1.29 после 1-го этажа, мастер: x3.88", tower.mult("easy", 1) == 1.29 and tower.mult("master", 1) == 3.88)
    T = U(c, 907, "Тим"); T.bal(); give(907, 10_000_000)

    def traps_of(uid):
        return json.loads(sql("SELECT traps FROM tower_games WHERE user_id=?", (uid,), fetch=True)[0][0])

    def safe(trap_row, cells):
        return next(i for i in range(cells) if i not in trap_row)

    check("ставка больше 1 млрд → 400", T.post("/api/v2/tower/start", {"bet": BILLION + 1, "level": "easy"}).status_code == 400)
    check("неизвестная сложность → 400", T.post("/api/v2/tower/start", {"bet": 100, "level": "god"}).status_code == 400)
    b0 = T.bal()
    r = T.post("/api/v2/tower/start", {"bet": 100_000, "level": "medium"})
    check("старт: ставка списана", r.status_code == 200 and r.json()["state"]["floor"] == 0 and T.bal() <= b0 - 100_000 + 10_000, r.text)
    check("ловушки не уходят клиенту", "traps\":[[" not in r.text and "traps" not in json.dumps(T.get("/api/v2/tower/state").json()).replace('"traps": 1', ""))
    check("вторая партия параллельно → 400", T.post("/api/v2/tower/start", {"bet": 100, "level": "easy"}).status_code == 400)
    check("забрать до первого этажа → 400", T.post("/api/v2/tower/cashout").status_code == 400)
    tr = traps_of(907)
    for f in range(3):
        r = T.post("/api/v2/tower/pick", {"cell": safe(tr[f], 3)})
    s3 = r.json()["state"]
    check("3 этажа пройдено, множитель растёт", s3["floor"] == 3 and s3["mult"] == tower.mult("medium", 3) and s3["next_mult"] == tower.mult("medium", 4), s3)
    check("состояние сохраняется между запросами", T.get("/api/v2/tower/state").json()["floor"] == 3)
    b1, t1 = T.bal(), last_tx()
    r = T.post("/api/v2/tower/cashout").json()
    check(f"забрал x{r['mult']}: +{r['payout']:,}", r["payout"] == core.pay(100_000, tower.mult("medium", 3)) and T.bal() >= b1 + r["payout"] and r["traps"] == tr, r)
    check("в истории игр — раунд «tower»", T.get("/api/v2/games/history?game=tower").json()[0]["payout"] == r["payout"])
    T.post("/api/v2/tower/start", {"bet": 50_000, "level": "hard"})
    tr = traps_of(907)
    r = T.post("/api/v2/tower/pick", {"cell": tr[0][0]}).json()
    check("ловушка → ставка сгорела, ловушки показаны", r["boom"] and r["payout"] == 0 and r["traps"] == tr and T.get("/api/v2/tower/state").json() == {"active": False})
    T.post("/api/v2/tower/start", {"bet": 10_000, "level": "easy"})
    tr = traps_of(907)
    for f in range(9):
        r = T.post("/api/v2/tower/pick", {"cell": safe(tr[f], 4)}).json()
    check(f"вершина: автоматическая выплата x{r.get('mult')}", r.get("done") and r["payout"] == core.pay(10_000, tower.mult("easy", 9)) and T.get("/api/v2/tower/state").json() == {"active": False}, r)
    check("ход без партии → 400", T.post("/api/v2/tower/pick", {"cell": 0}).status_code == 400)
    check("ставка «Башни» идёт в джекпот и пропуск (вид game_bet)", sql("SELECT COUNT(*) FROM transactions WHERE user_id=907 AND kind='game_bet' AND ref='tower'", fetch=True)[0][0] == 3)
    journal_ok(907, "башня")

    # ------------------------------------------------------------------
    print("\n== фронтенд")
    idx = c.get("/").text
    check("index.html подключает tower.js и tower.css после wave1.js", idx.find("/web/tower.js") > idx.find("/web/wave1.js") > 0 and "/web/tower.css" in idx)
    js = c.get("/web/tower.js").text
    check("tower.js: старт, ход, забрать, карточка в хабе", all(x in js for x in ("/api/v2/tower/start", "/api/v2/tower/pick", "/api/v2/tower/cashout", 'data-tab="tower"')))
    check("старые эндпоинты живы", a.get("/api/history").status_code == 200 and a.get("/api/v2/games/config").status_code == 200)

print(f"\nИтог: {OK} ✓, {FAIL} ✗")
sys.exit(1 if FAIL else 0)
