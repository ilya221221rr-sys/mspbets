"""
Самопроверка второй волны MSP 4.0 (карты усилений, босс недели, режим недели, мастерство,
админский сброс балансов «всем по 1 000 000»):
    python tests/wave2_selftest.py
Локальная база, Turso не трогается; сеть (ESPN) не нужна.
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
DB = os.path.join(tempfile.mkdtemp(), "wave2.db")
os.environ.update(BOT_TOKEN="123456:TESTTOKEN", TURSO_DATABASE_URL="x", TURSO_AUTH_TOKEN="y", ADMIN_IDS="1", FEED_ENABLED="0", PLUS_BG="0")
import libsql
_real = libsql.connect
libsql.connect = lambda *a, **k: _real(DB)
import app as A
from extras import removed  # noqa: E402
from extras import boss, core, games, markets, mastery, plus, powercards, ptsreset, w2base, wave2, weekmode  # noqa: F401
from fastapi.testclient import TestClient

core.ctx.bot = None
markets._espn_score = lambda *a, **k: None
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
    def sum(s): return s.get("/api/v2/w2/summary").json()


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


def kind_sum(uid, kind, since=0):
    return sql("select coalesce(sum(amount),0) from transactions where user_id=? and kind=? and id>?", (uid, kind, since), fetch=True)[0][0]


def last_tx():
    return sql("select coalesce(max(id),0) from transactions", fetch=True)[0][0]


def journal_ok(uid, label):
    b = sql("select balance from users where user_id=?", (uid,), fetch=True)[0][0]
    sm = sql("select coalesce(sum(amount),0) from transactions where user_id=?", (uid,), fetch=True)[0][0]
    check(f"журнал сходится с балансом ({label}): 1000+{sm}={b}", 1000 + sm == b)


def bet_only(uid, game, bet):
    """Начало раунда (как в Минах/Башне): ставка списана, раунд ещё идёт."""
    conn = core.ctx.get_db(); core.game_bet(conn, uid, bet, game); conn.commit(); conn.close()


def finish(uid, game, bet, payout, detail=None):
    conn = core.ctx.get_db()
    core.log_round(conn, uid, game, bet, payout, payout / bet if bet else 0, detail)
    core.game_win(conn, uid, payout, game)
    conn.commit(); conn.close()


def rnd(uid, game, bet, payout, detail=None):
    bet_only(uid, game, bet); finish(uid, game, bet, payout, detail)


def event(title, o=(2.0, 3.2, 3.5), hours=5):
    st = (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%S+00:00")
    return sql("INSERT INTO events (sport, title, starts_at, status, odds_1, odds_x, odds_2, created_at) VALUES (?,?,?,?,?,?,?,?)",
               ("Футбол", title, st, "open", o[0], o[1], o[2], core.now_iso()))


def settle(adm, eid, result):
    adm.post(f"/api/admin/toggle-event/{eid}")
    r = adm.post(f"/api/admin/settle/{eid}", {"result": result})
    assert r.status_code == 200, r.text


def card(uid, t, n=1):
    conn = core.ctx.get_db()
    for _ in range(n):
        powercards.give(conn, uid, t, "admin")
    conn.commit(); conn.close()


def card_row(uid, t):
    r = sql("select status, bonus, bind_kind, bind_game from w2_cards where user_id=? and type=? order by id desc limit 1", (uid, t), fetch=True)
    return r[0] if r else None


def tick():
    wave2.process(); powercards.process()


def dmg(uid, week=None):
    r = sql("select dmg from w2_boss where user_id=? and week=?", (uid, week or w2base.week_key()), fetch=True)
    return r[0][0] if r else 0


def mxp(uid, game):
    r = sql("select xp from w2_mastery where user_id=? and game=?", (uid, game), fetch=True)
    return r[0][0] if r else 0


class FixedRNG:
    def __init__(s, choice=None): s.c = choice
    def choice(s, seq): return s.c if s.c in seq else seq[0]
    def random(s): return 0.5
    def randrange(s, *a): return 0


def main():
    with TestClient(A.app) as c:
        adm, a, b, x = U(c, 1, "Админ"), U(c, 300, "Аня"), U(c, 301, "Боря"), U(c, 302, "Ваня")
        for u in (adm, a, b, x):
            u.bal()
        r = adm.post("/api/v2/w2/admin/mode", {"key": "draw"})
        check("админ выбрал режим недели (draw — не влияет на игры)", r.status_code == 200 and r.json()["current"] == "draw", r.text)

        print("\n== сводка и карта дня")
        s = a.sum()
        check("сводка: режим, босс, карты, мастерство", all(k in s for k in ("mode", "boss", "cards", "mastery")) and s["mode"]["key"] == "draw", list(s))
        check("босс недели есть, 5 этапов, урон 0", s["boss"]["max_stage"] == 5 and s["boss"]["dmg"] == 0 and s["boss"]["boss"]["name"])
        check(f"мастерство: {len(s['mastery']['games'])} игр, всё на 1 уровне", len(s["mastery"]["games"]) == len(set(w2base.GAMES) - removed.REMOVED) and all(g["level"] == 1 for g in s["mastery"]["games"]))
        check("карта дня доступна", s["cards"]["daily_ready"] is True and s["cards"]["daily_count"] == 1)
        r = a.post("/api/v2/w2/cards/daily")
        check("карта дня получена", r.status_code == 200 and len(r.json()["cards"]) == 1 and r.json()["state"]["total"] == 1, r.text)
        check("вторая карта дня за сутки → 400", a.post("/api/v2/w2/cards/daily").status_code == 400)
        check("после получения карта дня недоступна", a.sum()["cards"]["daily_ready"] is False)

        print("\n== игровые карты")
        give(300, 10_000_000)
        card(300, "gx2"); card(300, "gins50")
        r = a.post("/api/v2/w2/cards/activate", {"type": "gx2"})
        check("активировали «×2 к выигрышу раунда»", r.status_code == 200 and any(x_["type"] == "gx2" for x_ in r.json()["state"]["active"]), r.text)
        r = a.post("/api/v2/w2/cards/activate", {"type": "gins50"})
        check("вторая игровая карта одновременно → 400", r.status_code == 400, r.text)
        games.RNG = FixedRNG("heads")
        t0 = last_tx()
        r = a.post("/api/v2/games/coin", {"bet": 100_000, "side": "heads"})
        check("сыграли в Монетку (выигрыш)", r.status_code == 200 and r.json().get("win"), r.text)
        tick()
        net = core.pay(100_000, games.COIN_MULT) - 100_000
        check(f"×2: бонус = чистый выигрыш {net}", kind_sum(300, "w2_card", t0) == net, kind_sum(300, "w2_card", t0))
        check("карта использована", card_row(300, "gx2")[0] == "used")
        a.post("/api/v2/w2/cards/activate", {"type": "gins50"})
        games.RNG = FixedRNG("tails")
        t0 = last_tx()
        a.post("/api/v2/games/coin", {"bet": 200_000, "side": "heads"})
        tick()
        check("страховка раунда: проигрыш 200 000 → вернули 100 000", kind_sum(300, "w2_card", t0) == 100_000, kind_sum(300, "w2_card", t0))
        # нельзя: начать Башню, активировать ×2 на верхнем этаже и сразу забрать
        card(300, "gx2")
        bet_only(300, "tower", 50_000)
        a.post("/api/v2/w2/cards/activate", {"type": "gx2"})
        finish(300, "tower", 50_000, 1_000_000, {"level": "easy", "floor": 9})
        t0 = last_tx()
        tick()
        check("раунд начат ДО активации — карта не срабатывает", kind_sum(300, "w2_card", t0) == 0 and card_row(300, "gx2")[0] == "active", card_row(300, "gx2"))
        bet_only(300, "mines", 10_000)
        tick()
        check("новый раунд Мин начат — карта привязана и ждёт конца раунда", card_row(300, "gx2")[0] == "bound" and card_row(300, "gx2")[3] == "mines", card_row(300, "gx2"))
        finish(300, "mines", 10_000, 50_000)
        t0 = last_tx()
        tick()
        check("Мины +40 000 чистыми → бонус 40 000", kind_sum(300, "w2_card", t0) == 40_000, kind_sum(300, "w2_card", t0))
        check("лимит карты ×2: не больше 150 млн", powercards.CARDS["gx2"]["cap"] == 150_000_000)
        check("потолки карт подняты (страховка раунда 20 млн, ставки 30 млн, ×2 ставки 300 млн)",
              [powercards.CARDS[t]["cap"] for t in ("gins50", "sins50", "odds10", "odds25", "fire", "cash", "sx2")]
              == [20_000_000, 30_000_000, 20_000_000, 60_000_000, 30_000_000, 60_000_000, 300_000_000])
        give(300, 100_000_000)
        card(300, "gins50"); a.post("/api/v2/w2/cards/activate", {"type": "gins50"})
        rnd(300, "dice", 7_000_000, 0)
        t0 = last_tx(); tick()
        check("Страховка раунда: проигрыш 7 млн → вернули 3,5 млн (а не 300 000)", kind_sum(300, "w2_card", t0) == 3_500_000, kind_sum(300, "w2_card", t0))
        card(300, "gins50"); a.post("/api/v2/w2/cards/activate", {"type": "gins50"})
        rnd(300, "dice", 60_000_000, 0)
        t0 = last_tx(); tick()
        check("Страховка раунда: проигрыш 60 млн → упор в потолок 20 млн", kind_sum(300, "w2_card", t0) == 20_000_000, kind_sum(300, "w2_card", t0))
        cid7 = sql("select id from w2_cards where user_id=300 and type='gins50' and bonus=3500000", fetch=True)[0][0]
        sql("update w2_cards set bonus=300000 where id=?", (cid7,))   # как было при старом потолке
        sql("delete from plus_meta where key='w2_cap_v2'")
        t0 = last_tx()
        check("доплата по старому потолку: 1 карта", wave2.compensate_caps() == 1)
        check("доплатили разницу 3 200 000", kind_sum(300, "w2_card", t0) == 3_200_000, kind_sum(300, "w2_card", t0))
        check("в карте записан полный бонус 3 500 000", sql("select bonus from w2_cards where id=?", (cid7,), fetch=True)[0][0] == 3_500_000)
        check("доплата разовая: второй запуск ничего не платит", wave2.compensate_caps() == 0 and kind_sum(300, "w2_card", t0) == 3_200_000)
        card(300, "gins50")
        r = a.post("/api/v2/w2/cards/activate", {"type": "gins50"})
        cid = [x_["id"] for x_ in r.json()["state"]["active"] if x_["type"] == "gins50"][0]
        r = a.post("/api/v2/w2/cards/cancel", {"id": cid})
        check("неиспользованную карту можно вернуть в инвентарь", r.status_code == 200 and any(i["type"] == "gins50" for i in r.json()["state"]["items"]), r.text)
        journal_ok(300, "игровые карты")

        print("\n== ставочные карты")
        give(301, 10_000_000)
        e1, e2, e3, e4 = event("Карта А — Б"), event("Карта В — Г"), event("Карта Д — Е"), event("Карта Ж — З")
        card(301, "odds10"); card(301, "sins50"); card(301, "sx2")
        b.post("/api/v2/w2/cards/activate", {"type": "odds10"})
        check("ставка на матч", b.post("/api/predict", {"event_id": e1, "choice": "1", "points": 1_000_000}).status_code == 200)
        tick()
        check("карта привязана к ставке (одинар)", card_row(301, "odds10")[0] == "bound" and card_row(301, "odds10")[2] == "single", card_row(301, "odds10"))
        check("вторая ставочная карта, пока первая ждёт расчёта → 400", b.post("/api/v2/w2/cards/activate", {"type": "sins50"}).status_code == 400)
        t0 = last_tx()
        settle(adm, e1, "1")
        tick()
        check("+0.10 к кэфу: выигрыш → +100 000 (10% ставки)", kind_sum(301, "w2_card", t0) == 100_000, kind_sum(301, "w2_card", t0))
        b.post("/api/v2/w2/cards/activate", {"type": "sins50"})
        b.post("/api/predict", {"event_id": e2, "choice": "1", "points": 400_000})
        tick(); t0 = last_tx()
        settle(adm, e2, "2")
        tick()
        check("страховка ставки: проигрыш 400 000 → вернули 200 000", kind_sum(301, "w2_card", t0) == 200_000, kind_sum(301, "w2_card", t0))
        b.post("/api/v2/w2/cards/activate", {"type": "sx2"})
        b.post("/api/predict", {"event_id": e3, "choice": "1", "points": 300_000})
        tick()
        settle(adm, e3, "void")
        tick()
        check("матч отменён → карта вернулась в инвентарь", card_row(301, "sx2")[0] == "inv", card_row(301, "sx2"))
        r = adm.post("/api/v2/freebets/admin/give", {"user_id": 301, "amount": 50_000, "days": 7})
        fid = r.json()["id"]
        b.post("/api/v2/w2/cards/activate", {"type": "sx2"})
        r = b.post("/api/v2/freebets/use", {"freebet_id": fid, "type": "single", "event_id": e4, "choice": "1", "odds": 2.0})
        check("ставка фрибетом", r.status_code == 200, r.text)
        tick()
        check("ставка фрибетом карту не забирает", card_row(301, "sx2")[0] == "active", card_row(301, "sx2"))
        b.post("/api/predict", {"event_id": e4, "choice": "1", "points": 500_000})
        tick(); t0 = last_tx()
        settle(adm, e4, "1")
        tick()
        check("×2 к выигрышу ставки: кф 2.0, 500 000 → бонус 500 000", kind_sum(301, "w2_card", t0) == 500_000, kind_sum(301, "w2_card", t0))
        journal_ok(301, "ставочные карты")

        print("\n== карты на час")
        card(302, "cash"); card(302, "fire"); card(302, "boss3"); card(302, "mast2")
        give(302, 10_000_000)
        for t in ("cash", "fire", "boss3", "mast2"):
            r = x.post("/api/v2/w2/cards/activate", {"type": t})
            check(f"активирована «{powercards.CARDS[t]['name']}»", r.status_code == 200, r.text)
        check("та же часовая карта повторно → 400", (card(302, "fire") or x.post("/api/v2/w2/cards/activate", {"type": "fire"})).status_code == 400)
        t0 = last_tx()
        rnd(302, "dice", 100_000, 300_000)   # +200 000 чистыми
        rnd(302, "coin", 500_000, 0)       # −500 000
        d0 = dmg(302)
        tick()
        check("Огненный час: +15% от 200 000 = 30 000", kind_sum(302, "w2_card", t0) == 30_000, kind_sum(302, "w2_card", t0))
        check("Удар ×3: урон 30% (30к + 15к за выигрыш + 150к) × 3 = 585 000", dmg(302) - d0 == 585_000, dmg(302) - d0)
        check("Мастерство ×2: Dice 2×2=4, Монетка 1×2=2", mxp(302, "dice") == 4 and mxp(302, "coin") == 2, (mxp(302, "dice"), mxp(302, "coin")))
        sql("update w2_cards set expires_at=? where user_id=302 and type='cash' and status='active'", (core.now_iso(),))
        t0 = last_tx()
        powercards.process()
        check("Кешбэк-час: чистый проигрыш за час 300 000 → 20% = 60 000", kind_sum(302, "w2_card", t0) == 60_000, kind_sum(302, "w2_card", t0))
        journal_ok(302, "часовые карты")

        print("\n== босс недели")
        bu = U(c, 310, "Босс"); bu.bal(); give(310, 2_000_000_000)
        rnd(310, "dice", 200_000, 0)
        tick()
        check("проигранный раунд 200к: урон = 30% ставки = 60 000", dmg(310) == 60_000, dmg(310))
        rnd(310, "tower", 100_000, 500_000, {"level": "easy", "floor": 7})
        tick()
        check("выигрыш: 30% + ещё 50% к урону (Башня 100к → 45к, без скрытых ×2)", dmg(310) == 60_000 + 45_000, dmg(310))
        d0 = dmg(310)
        rnd(310, "gifts", 2_000_000, 1_000_000_000)
        tick()
        check("выигрыш ×500 со ставкой 2 млн — урон 900 000, а не миллиард", dmg(310) - d0 == 900_000, dmg(310) - d0)
        s = bu.sum()["boss"]
        check("здоровье повышено: этапы 750к / 5М / 20М / 100М / 400М", [x_["need"] for x_ in s["stages"]] == [750_000, 5_000_000, 20_000_000, 100_000_000, 400_000_000], [x_["need"] for x_ in s["stages"]])
        check("этап 1 пройден (750 000), готов к получению", s["stage"] == 1 and s["stages"][0]["status"] == "ready" and s["ready"] == 1, s["stages"][0])
        check("этап 2 ещё закрыт → 400", bu.post("/api/v2/w2/boss/claim", {"stage": 2}).status_code == 400)
        b0 = bu.bal()
        r = bu.post("/api/v2/w2/boss/claim", {"stage": 1})
        check("награда этапа 1: 100 000 PTS + обычная карта", r.status_code == 200 and r.json()["reward"] == 100_000 and r.json()["card"]["rarity"] == "common", r.text)
        check("баланс +100 000", bu.bal() - b0 == 100_000)
        check("второй раз ту же награду → 400", bu.post("/api/v2/w2/boss/claim", {"stage": 1}).status_code == 400)
        ev = event("Босс — Экспресс", (2.0, 3.0, 3.0)); ev2 = event("Босс — Экспресс 2", (2.0, 3.0, 3.0))
        d0 = dmg(310)
        r = bu.post("/api/express", {"amount": 1_000_000, "items": [{"event_id": ev, "choice": "1"}, {"event_id": ev2, "choice": "1"}]})
        check("экспресс поставлен", r.status_code == 200, r.text)
        tick()
        check("экспресс 1 млн: урон 30% = 300 000 (без ×2)", dmg(310) - d0 == 300_000, dmg(310) - d0)
        d0 = dmg(310)
        settle(adm, ev, "1"); settle(adm, ev2, "1")
        tick()
        check("экспресс зашёл (кф 4.0): ещё +50% к урону = 150 000", dmg(310) - d0 == 150_000, dmg(310) - d0)
        es = event("Босс — Одинар", (5.0, 3.0, 1.5))
        d0 = dmg(310)
        bu.post("/api/predict", {"event_id": es, "choice": "1", "points": 200_000})
        tick()
        check("одинар 200 000: урон сразу 60 000", dmg(310) - d0 == 60_000, dmg(310) - d0)
        settle(adm, es, "1"); tick()
        check("одинар зашёл (кф 5.0): +30 000 (кэф не важен), итого 90 000", dmg(310) - d0 == 90_000, dmg(310) - d0)
        es2 = event("Босс — Проигрыш", (2.0, 3.0, 3.0))
        bu.post("/api/predict", {"event_id": es2, "choice": "1", "points": 100_000}); tick()
        d0 = dmg(310); settle(adm, es2, "2"); tick()
        check("проигранная ставка после расчёта урона не добавляет", dmg(310) == d0)
        sql("insert or replace into w2_boss (user_id, week, dmg) values (310, ?, 400000000)", (w2base.prev_week_key(),))
        s = bu.sum()["boss"]
        check("прошлая неделя: 5 незабранных этапов", len(s["prev"]["stages"]) == 5, len(s["prev"]["stages"]))
        print("\n== разовый пересчёт урона недели по новой формуле")
        good = dmg(310)
        sql("update w2_boss set dmg=999000000 where user_id=310 and week=?", (w2base.week_key(),))
        sql("delete from plus_meta where key='w2_dmg_v3'")
        n = wave2.recompute_week()
        check(f"пересчёт: завышенный урон 999 млн → снова {good:,} ({n} игроков)", dmg(310) == good, dmg(310))
        check("пересчёт разовый: второй раз ничего не делает", wave2.recompute_week() == 0)
        check("урон других игроков после пересчёта тот же (Удар ×3 учтён)", dmg(302) == 585_000, dmg(302))
        r = bu.post("/api/v2/w2/boss/claim", {"week": w2base.prev_week_key(), "stage": 5})
        check("награду прошлой недели можно забрать: этап 5 — 10 млн + легендарная карта",
              r.status_code == 200 and r.json()["reward"] == 10_000_000 and r.json()["card"]["rarity"] == "legendary", r.text)
        check("позапрошлая неделя → 400", bu.post("/api/v2/w2/boss/claim", {"week": "2020-W01", "stage": 1}).status_code == 400)
        journal_ok(310, "босс")

        print("\n== мастерство")
        mu = U(c, 320, "Мастер"); mu.bal(); give(320, 100_000_000)
        for i in range(130):
            rnd(320, "hilo", 1000, 2000 if i % 2 else 0)   # 65 выигрышей: 65×2 + 65×1 = 195 опыта
        rnd(320, "hilo", 50, 500)  # ставка меньше 100 — без опыта
        tick()
        check("Хай-Лоу: 195 опыта", mxp(320, "hilo") == 195, mxp(320, "hilo"))
        m = next(g for g in mu.sum()["mastery"]["games"] if g["game"] == "hilo")
        check(f"уровень {mastery.level_for(195)} (нужно 15·(L−1)²), к получению {m['ready']}", m["level"] == 4 and m["ready"] == 3, m)
        b0 = mu.bal()
        r = mu.post("/api/v2/w2/mastery/claim", {"game": "hilo"})
        exp = (2 + 3 + 4) * mastery.REWARD_STEP
        check(f"награды за уровни 2–4: {exp}", r.status_code == 200 and r.json()["reward"] == exp and mu.bal() - b0 == exp, r.text)
        check("повторно → 400", mu.post("/api/v2/w2/mastery/claim", {"game": "hilo"}).status_code == 400)
        sql("update w2_mastery set xp=? where user_id=320 and game='hilo'", (mastery.xp_for(10),))
        r = mu.post("/api/v2/w2/mastery/claim", {})
        check("уровни 5–10 разом: PTS + 2 карты (5 — редкая, 10 — эпическая)", r.status_code == 200 and len(r.json()["cards"]) == 2 and
              sorted(c_["rarity"] for c_ in r.json()["cards"]) == ["epic", "rare"], r.text)
        check("звание на 10 уровне — «Мастер»", next(g for g in mu.sum()["mastery"]["games"] if g["game"] == "hilo")["title"] == "Мастер")
        # удалённая игра (extras/removed.py): видна, только пока есть незабранные награды
        sql("insert into w2_mastery(user_id, game, xp) values(320, 'keno', ?)", (mastery.xp_for(3),))
        g_ = next((g for g in mu.sum()["mastery"]["games"] if g["game"] == "keno"), None)
        check("удалённое Кено с незабранными наградами видно в «Мастерстве»", g_ is not None and g_["ready"] == 2, g_)
        b0 = mu.bal(); r = mu.post("/api/v2/w2/mastery/claim", {"game": "keno"})
        check("награды за удалённую игру забираются", r.status_code == 200 and mu.bal() - b0 == (2 + 3) * mastery.REWARD_STEP, r.text)
        check("после этого Кено скрыто", all(g["game"] != "keno" for g in mu.sum()["mastery"]["games"]))
        for gk in ("plinko", "penalty"):
            check(f"«{gk}» без опыта не показывается", all(g["game"] != gk for g in mu.sum()["mastery"]["games"]))
        journal_ok(320, "мастерство")

        print("\n== режим недели")
        wu = U(c, 330, "Неделя"); wu.bal(); give(330, 100_000_000)
        adm.post("/api/v2/w2/admin/mode", {"key": "tower"})
        t0 = last_tx(); x0 = mxp(330, "tower")
        rnd(330, "tower", 100_000, 300_000, {"floor": 3}); rnd(330, "dice", 100_000, 300_000)
        tick()
        check("Неделя Башни: +25% от 200 000 = 50 000 (только Башня)", kind_sum(330, "w2_week", t0) == 50_000, kind_sum(330, "w2_week", t0))
        check("Неделя Башни: мастерство Башни ×2 (2×2=4)", mxp(330, "tower") - x0 == 4)
        adm.post("/api/v2/w2/admin/mode", {"key": "cashback"})
        t0 = last_tx()
        rnd(330, "dice", 400_000, 0); rnd(330, "dice", 100_000, 300_000)
        tick()
        check("Неделя возврата: 5% от 400 000 = 20 000", kind_sum(330, "w2_week", t0) == 20_000, kind_sum(330, "w2_week", t0))
        adm.post("/api/v2/w2/admin/mode", {"key": "boss"})
        d0 = dmg(330); rnd(330, "dice", 100_000, 0); tick()
        check("Неделя охоты: урон ×2 (100к → 30к × 2)", dmg(330) - d0 == 60_000, dmg(330) - d0)
        adm.post("/api/v2/w2/admin/mode", {"key": "mastery"})
        x0 = mxp(330, "coin"); rnd(330, "coin", 1000, 0); tick()
        check("Неделя мастеров: опыт ×2", mxp(330, "coin") - x0 == 2)
        adm.post("/api/v2/w2/admin/mode", {"key": "draw"})
        ed = event("Ничья — Тест", (2.5, 3.0, 2.5)); ed1 = event("Не ничья — Тест", (2.0, 3.0, 3.0))
        wu.post("/api/predict", {"event_id": ed, "choice": "X", "points": 100_000})
        wu.post("/api/predict", {"event_id": ed1, "choice": "1", "points": 100_000})
        tick(); t0 = last_tx()
        settle(adm, ed, "X"); settle(adm, ed1, "1")
        tick()
        check("Неделя ничьих: X кф 3.0, 100 000 → +50% от 200 000 = 100 000 (П1 — без бонуса)", kind_sum(330, "w2_week", t0) == 100_000, kind_sum(330, "w2_week", t0))
        adm.post("/api/v2/w2/admin/mode", {"key": "express"})
        ex1, ex2 = event("Экспресс А", (2.0, 3, 3)), event("Экспресс Б", (1.5, 3, 3))
        wu.post("/api/express", {"amount": 200_000, "items": [{"event_id": ex1, "choice": "1"}, {"event_id": ex2, "choice": "1"}]})
        tick(); t0 = last_tx()
        settle(adm, ex1, "1"); settle(adm, ex2, "1")
        tick()
        check("Неделя экспрессов: кф 3.0, 200 000 → +25% от 400 000 = 100 000", kind_sum(330, "w2_week", t0) == 100_000, kind_sum(330, "w2_week", t0))
        adm.post("/api/v2/w2/admin/mode", {"key": "cards"})
        check("Неделя карт: 2 карты дня", wu.post("/api/v2/w2/cards/daily").json()["cards"].__len__() == 2)
        check("обычный игрок не может менять режим → 403", wu.post("/api/v2/w2/admin/mode", {"key": "boss"}).status_code == 403)
        adm.post("/api/v2/w2/admin/mode", {"key": "draw"})
        journal_ok(330, "режим недели")

        print("\n== выпадение карт")
        du = U(c, 340, "Дроп"); du.bal(); give(340, 100_000_000)
        old = powercards.DROP_GAME
        powercards.DROP_GAME = 1.0
        for _ in range(10):
            rnd(340, "dice", 1000, 0)
        rnd(340, "dice", 999, 0)
        tick()
        n = sql("select count(*) from w2_cards where user_id=340 and source='drop'", fetch=True)[0][0]
        check(f"шанс 100% на 10 раундов → выпало {n} (не больше 3 в день)", n == powercards.DROP_DAY_CAP, n)
        powercards.DROP_GAME = old
        t0c = sql("select count(*) from w2_boss", fetch=True)[0][0]
        check("повторная сверка ничего не начисляет второй раз", wave2.process() == 0 and sql("select count(*) from w2_boss", fetch=True)[0][0] == t0c)

        print("\n== сброс балансов «всем по 1 000 000»")
        check("обычный игрок → 403", a.get("/api/v2/w2/admin/reset/preview").status_code == 403 and a.post("/api/v2/w2/admin/reset", {"confirm": "МИЛЛИОН"}).status_code == 403)
        p = adm.get("/api/v2/w2/admin/reset/preview").json()
        check(f"предпросмотр: игроков {p['users']}, больше 1 млн — {p['above']}, меньше — {p['below']}", p["users"] >= 8 and p["above"] >= 4 and p["below"] >= 1, p)
        check("без слова-подтверждения → 400", adm.post("/api/v2/w2/admin/reset", {"confirm": "да"}).status_code == 400)
        pend = sql("select count(*) from predictions where status='pending'", fetch=True)[0][0]
        r = adm.post("/api/v2/w2/admin/reset", {"confirm": "миллион"})
        check("сброс выполнен", r.status_code == 200 and r.json()["changed"] == p["above"] + p["below"], r.text)
        bals = {u: bl for u, bl in sql("select user_id, balance from users", fetch=True)}
        check("у ВСЕХ игроков ровно 1 000 000", set(bals.values()) == {1_000_000}, bals)
        for uid in bals:
            sm = sql("select coalesce(sum(amount),0) from transactions where user_id=?", (uid,), fetch=True)[0][0]
            if 1000 + sm != 1_000_000:
                check(f"журнал игрока {uid} сходится после сброса", False, sm)
                break
        else:
            check("журнал сходится с балансом у всех игроков после сброса", True)
        check("открытые ставки не тронуты", sql("select count(*) from predictions where status='pending'", fetch=True)[0][0] == pend)
        check("карты не тронуты", sql("select count(*) from w2_cards where status='inv'", fetch=True)[0][0] > 0)
        r = adm.post("/api/v2/w2/admin/reset", {"confirm": "МИЛЛИОН"})
        check("повторный сброс ничего не меняет", r.status_code == 200 and r.json()["changed"] == 0, r.text)

    print(f"\nИтог: {OK} ✓, {FAIL} ✗")
    sys.exit(1 if FAIL else 0)


if __name__ == "__main__":
    main()
