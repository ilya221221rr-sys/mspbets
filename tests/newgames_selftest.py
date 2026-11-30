"""
Самопроверка новогодних игр (Кено, Подарки, Хай-Лоу) и модельных кэфов ленты:
    python tests/newgames_selftest.py
Локальная база, Turso не трогается; сеть (ESPN) подменяется заглушкой.
"""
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
DB = os.path.join(tempfile.mkdtemp(), "newgames.db")
os.environ.update(BOT_TOKEN="123456:TESTTOKEN", TURSO_DATABASE_URL="x", TURSO_AUTH_TOKEN="y", ADMIN_IDS="1", FEED_ENABLED="0", PLUS_BG="0")
import libsql
_real = libsql.connect
libsql.connect = lambda *a, **k: _real(DB)
import app as A
from extras import accaperks, betcards, comeback, core, freebets, markets, mexpress, plus, seasonpass, wave1  # noqa: F401  (модули нужны тесту через sys.modules)
from fastapi.testclient import TestClient

core.ctx.bot = None
markets._espn_score = lambda *a, **k: None  # без сети: счёт только из match_scores
OK = FAIL = 0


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


def main():
    from extras import feed, newgames as ng
    with TestClient(A.app) as c:
        print("== математика ==")
        check("Кено: RTP каждой таблицы 94–96%", all(0.94 <= v <= 0.9601 for v in ng.KENO_RTP.values()), ng.KENO_RTP)
        check("Кено: максимум x10000", max(m for t in ng.KENO.values() for m in t.values()) <= 10000)
        check("Подарки: RTP режимов = 96%", all(abs(ng.gift_rtp(k) - 0.96) < 1e-9 for k in ng.GIFT_MODES), [ng.gift_rtp(k) for k in ng.GIFT_MODES])
        check("Подарки: веса ≤ 10000", all(sum(v[2].values()) <= 10000 for v in ng.GIFT_MODES.values()))
        n = 200000
        for mode in ng.GIFT_MODES:
            if mode == "santa":
                continue  # редкий x1000 — для симуляции нужен миллион бросков; точный RTP проверен выше
            avg = sum(ng.gift_roll(mode) for _ in range(n)) / n
            check(f"Подарки «{mode}»: симуляция ≈ 96%", 0.90 < avg < 1.02, avg)
        check("Хай-Лоу: шанс «выше или равно» на тузе = 100% → запрещено", ng.hilo_p(1, "hi") == 1 and ng.hilo_p(13, "lo") == 1)
        ev = sum(ng.hilo_p(r, "hi") * ng.hilo_step(1.0, r, "hi") for r in range(2, 13)) / 11
        check("Хай-Лоу: ожидание шага ≈ 97%", 0.95 < ev < 0.98, ev)

        print("== Кено ==")
        u = U(c, 7001, "Keno"); u.get("/api/v2/me"); give(7001, 10_000_000)
        cfg = u.get("/api/v2/ng/keno/config").json()
        check("keno/config отдаёт таблицы", "10" in cfg["tables"] and cfg["n"] == 40)
        b0 = u.bal()
        r = u.post("/api/v2/ng/keno/play", {"bet": 1000, "picks": [1, 2, 3, 4, 5]})
        check("keno/play 200", r.status_code == 200, r.text)
        d = r.json()
        check("вытянуто 10 разных чисел", len(set(d["draw"])) == 10 and all(1 <= x <= 40 for x in d["draw"]))
        want = ng.KENO[5].get(len(d["hits"]), 0)
        check("множитель по таблице", d["mult"] == want and d["payout"] == core.pay(1000, want) if want else d["payout"] == 0)
        check("баланс = было − ставка + выплата (+ награды за достижения)", u.bal() == b0 - 1000 + d["payout"] + sum(x.get("reward", 0) for x in d["unlocked"]), (u.bal(), b0, d))
        for bad in ([], [0], [41], list(range(1, 12)), "x", [1, 1, 1]):
            rb = u.post("/api/v2/ng/keno/play", {"bet": 10, "picks": bad})
            if bad == [1, 1, 1]:
                check("дубли сворачиваются в одно число", rb.status_code == 200)
            else:
                check(f"keno: плохие числа {str(bad)[:20]} → 400", rb.status_code == 400, rb.text)
        check("keno: ставка больше баланса → 400", u.post("/api/v2/ng/keno/play", {"bet": 10**12, "picks": [1]}).status_code == 400)
        wins = 0
        for _ in range(60):
            rr = u.post("/api/v2/ng/keno/play", {"bet": 10, "picks": [1]}).json()
            wins += 1 if rr["hits"] else 0
        check("keno 1 число: ~25% попаданий (5–45%)", 3 <= wins <= 27, wins)

        print("== Подарки ==")
        b0 = u.bal()
        r = u.post("/api/v2/ng/gifts/open", {"bet": 500, "mode": "snow", "box": 1})
        check("gifts/open 200", r.status_code == 200, r.text)
        d = r.json()
        check("3 коробки, выбранная = выигрыш", len(d["boxes"]) == 3 and d["boxes"][1] == d["mult"])
        check("баланс gifts", u.bal() == b0 - 500 + d["payout"], (u.bal(), b0, d))
        check("gifts: плохой режим → 400", u.post("/api/v2/ng/gifts/open", {"bet": 5, "mode": "x", "box": 0}).status_code == 400)
        check("gifts: плохая коробка → 400", u.post("/api/v2/ng/gifts/open", {"bet": 5, "mode": "cozy", "box": 3}).status_code == 400)
        check("gifts/config 3 режима", len(u.get("/api/v2/ng/gifts/config").json()["modes"]) == 3)

        print("== Хай-Лоу ==")
        check("hilo/state: нет партии", u.get("/api/v2/ng/hilo/state").json()["active"] is False)
        check("hilo: нет партии → guess 400", u.post("/api/v2/ng/hilo/guess", {"dir": "hi"}).status_code == 400)
        b0 = u.bal()
        r = u.post("/api/v2/ng/hilo/start", {"bet": 1000})
        check("hilo/start 200", r.status_code == 200, r.text)
        check("ставка списана", u.bal() == b0 - 1000)
        check("вторая партия запрещена", u.post("/api/v2/ng/hilo/start", {"bet": 1000}).status_code == 400)
        check("cashout без шагов → 400", u.post("/api/v2/ng/hilo/cashout").status_code == 400)
        st = u.get("/api/v2/ng/hilo/state").json()
        check("state восстанавливает партию", st["active"] and st["bet"] == 1000 and 1 <= st["card"] <= 13)
        # играем до конца: всегда выбираем более вероятный вариант
        steps = 0; ended = None
        for _ in range(40):
            st = u.get("/api/v2/ng/hilo/state").json()
            if not st["active"]:
                break
            opts = {k: v for k, v in st["options"].items() if v["ok"]}
            d_ = max(opts, key=lambda k: opts[k]["p"])
            g = u.post("/api/v2/ng/hilo/guess", {"dir": d_}).json()
            if not g.get("win") or g.get("done"):
                ended = g; break
            steps += 1
            if steps >= 3:
                cr = u.post("/api/v2/ng/hilo/cashout"); ended = cr.json()
                check("cashout 200 после угаданных", cr.status_code == 200, cr.text)
                break
        check("партия завершена", not u.get("/api/v2/ng/hilo/state").json()["active"])
        if ended and ended.get("payout"):
            check("выплата > 0 после победы", ended["payout"] >= 1000 * 1.0)
        check("hilo: guess после конца → 400", u.post("/api/v2/ng/hilo/guess", {"dir": "hi"}).status_code == 400)
        check("hilo: неверное направление → 400", (u.post("/api/v2/ng/hilo/start", {"bet": 10}), u.post("/api/v2/ng/hilo/guess", {"dir": "zz"}))[1].status_code == 400)
        # принудительная карта: туз → «выше» всегда, «ниже или равно» = 1/13
        sql("UPDATE hilo_games SET card=1, steps=0, mult=1 WHERE user_id=7001")
        check("на тузе «выше» всегда выигрывает → 400", u.post("/api/v2/ng/hilo/guess", {"dir": "hi"}).status_code == 400)
        sql("DELETE FROM hilo_games WHERE user_id=7001")
        rows = sql("SELECT game, COUNT(*) FROM game_rounds WHERE user_id=7001 GROUP BY game", fetch=True)
        check("раунды попали в журнал игр", {"keno", "gifts", "hilo"} <= {r_[0] for r_ in rows}, rows)
        tx = sql("SELECT COUNT(*) FROM transactions WHERE user_id=7001 AND kind='game_bet'", fetch=True)[0][0]
        check("ставки в журнале операций", tx >= 60, tx)

    print("== Лента: модельные кэфы ==")
    comp = {"competitors": [
        {"homeAway": "home", "team": {"displayName": "A"}, "records": [{"name": "overall", "type": "total", "summary": "10-2"}]},
        {"homeAway": "away", "team": {"displayName": "B"}, "records": [{"name": "overall", "type": "total", "summary": "3-9"}]}]}
    o = feed.parse_model_odds(comp, False)
    check("модель: фаворит дома дешевле", o and o[0] < o[2] and o[1] is None, o)
    check("модель: маржа > 100%", o and 1 / o[0] + 1 / o[2] > 1.0)
    comp3 = {"competitors": [
        {"homeAway": "home", "team": {}, "records": [{"name": "overall", "summary": "9-3-2"}]},
        {"homeAway": "away", "team": {}, "records": [{"name": "overall", "summary": "4-4-6"}]}]}
    o3 = feed.parse_model_odds(comp3, True)
    check("футбол: 3 исхода, ничья > 2.5", o3 and o3[1] and o3[1] > 2.5 and o3[0] < o3[2], o3)
    check("нет рекордов → None", feed.parse_model_odds({"competitors": [{"homeAway": "home", "team": {}}, {"homeAway": "away", "team": {}}]}, True) is None)
    check("лиг стало больше 25", len(feed.LEAGUES) > 25, len(feed.LEAGUES))
    check("окно ≥ 96 ч и лимиты подняты", feed.WINDOW_H >= 96 and feed.PER_LEAGUE >= 30 and feed.MAX_OPEN >= 300)
    from extras import support, analytics
    for word in ("Башня", "Рулетка", "Кено", "Хай-Лоу", "Подарки", "джекпот", "Дуэли"):
        check(f"промт поддержки знает «{word}»", word.lower() in support.SYSTEM_PROMPT.lower())
    check("промт аналитики знает NFL и модельные кэфы", "NFL" in analytics.SYSTEM_PROMPT and "рассчитаны автоматически" in analytics.SYSTEM_PROMPT)

    print(f"\nИтого: {OK} ок, {FAIL} ошибок")
    sys.exit(1 if FAIL else 0)


main()
