"""
Самопроверка «Спросить ИИ» в поддержке (extras/askai.py): выбор матча и ставки, досье (цифры считает сервер),
вопросы и ответы в обращении поддержки, память по контексту, кеш готовых вопросов, без лимита, чужие ставки,
«Позвать человека» с карточкой, ответ без ИИ.
    python tests/askai_selftest.py
Локальная база, сеть не нужна (ИИ подменяется).
"""
import json
import logging
import os
import sys
import tempfile
import time
import hashlib
import hmac
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

logging.getLogger("httpx").setLevel(logging.WARNING)
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT); os.chdir(ROOT)
DB = os.path.join(tempfile.mkdtemp(), "db.db")
os.environ.update(BOT_TOKEN="123456:TESTTOKEN", TURSO_DATABASE_URL="x", TURSO_AUTH_TOKEN="y", ADMIN_IDS="1", FEED_ENABLED="0", PLUS_BG="0",
                  DOTABET_SOURCE="model")
import libsql
_real = libsql.connect
libsql.connect = lambda *a, **k: _real(DB)
import app as A
from extras import askai, betting, core, support
from fastapi.testclient import TestClient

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


def sql(q, args=(), fetch=False):
    conn = core.ctx.get_db()
    try:
        cur = conn.execute(q, args)
        r = cur.fetchall() if fetch else None
        conn.commit()
        return r
    finally:
        conn.close()


def ins(q, args):
    sql(q, args)
    return sql("SELECT last_insert_rowid()", fetch=True)[0][0]


c = TestClient(A.app)
c.__enter__()
core.ctx.bot = None
U42 = {"X-Telegram-Init-Data": init_data(42, "Игрок")}
U43 = {"X-Telegram-Init-Data": init_data(43, "Другой")}
ADM = {"X-Telegram-Init-Data": init_data(1, "Админ")}
for h in (U42, U43, ADM):
    c.get("/api/v2/me", headers=h)

# ---- подмена ИИ ----
CALLS = []
ARGS = []
MODE = {"fail": False, "fail_first": 0}


def fake_ai(messages, temperature=0.3, max_tokens=1500, reasoning="none", validate=None):
    CALLS.append(messages)
    ARGS.append({"reasoning": reasoning, "max_tokens": max_tokens})
    if MODE["fail"]:
        raise support.AIError("HTTP 429: quota")
    if MODE["fail_first"]:
        MODE["fail_first"] -= 1
        raise support.AIError("empty answer")
    return f"**Ответ** №{len(CALLS)}: по досье всё ясно."


support.ai_complete = fake_ai
support.AI_ENABLED = True
forwards = []
support.forward_threadsafe = lambda *a, **k: forwards.append(a)

now = datetime.now(timezone.utc)
iso = lambda d: d.isoformat()


def event(title, sport, start, o1, ox, o2, status="open", result=None, home=None, away=None, league=None, ext=None):
    eid = ins("INSERT INTO events (sport, title, starts_at, status, result, odds_1, odds_x, odds_2, created_at) VALUES (?,?,?,?,?,?,?,?,?)",
              (sport, title, iso(start), status, result, o1, ox, o2, iso(now)))
    if home:
        sql("INSERT INTO feed_events (event_id, source, ext_id, league, sport_path, home, away, starts_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
            (eid, "test", ext or f"t:{eid}", league, "x", home, away, iso(start), iso(now - timedelta(minutes=7))))
    return eid


print("— данные")
E1 = event("NaVi — Spirit", "CS2", now + timedelta(hours=5), 1.6, None, 2.3, home="NaVi", away="Spirit", league="IEM")
E_LIVE = event("Liquid — Falcons", "Dota 2", now - timedelta(minutes=30), 1.9, None, 1.9, home="Liquid", away="Falcons", league="TI")
EF = event("Arsenal — Chelsea", "Футбол", now + timedelta(days=1), 2.0, 3.4, 3.8, home="Arsenal", away="Chelsea", league="EPL")
S1 = event("NaVi — G2", "CS2", now - timedelta(days=3), 1.7, None, 2.1, "settled", "1", "NaVi", "G2")
S2 = event("Spirit — NaVi", "CS2", now - timedelta(days=2), 1.8, None, 2.0, "settled", "2", "Spirit", "NaVi")
S3 = event("Vitality — Spirit", "CS2", now - timedelta(days=1), 1.5, None, 2.6, "settled", "2", "Vitality", "Spirit")
S4 = event("NaVi — FaZe", "CS2", now - timedelta(days=4), 1.9, None, 1.9, "settled", "2", "NaVi", "FaZe")
sql("INSERT INTO match_scores (event_id, home, away, source, created_at) VALUES (?,?,?,?,?)", (S2, 1, 2, "t", iso(now)))
sql("INSERT INTO match_scores (event_id, home, away, source, created_at) VALUES (?,?,?,?,?)", (S4, 0, 2, "t", iso(now)))
for uid, ch, pts, odds, ago in ((100, "1", 5000, 1.75, 300), (101, "1", 3000, 1.7, 200), (102, "2", 2000, 2.2, 100), (103, "1", 1000, 1.65, 10)):
    sql("INSERT INTO predictions (user_id, event_id, choice, points, locked_odds, status, created_at) VALUES (?,?,?,?,?,?,?)",
        (uid, E1, ch, pts, odds, "pending", iso(now - timedelta(minutes=ago))))
P1 = ins("INSERT INTO predictions (user_id, event_id, choice, points, locked_odds, status, created_at) VALUES (?,?,?,?,?,?,?)",
         (42, E1, "1", 10000, 1.8, "pending", iso(now - timedelta(minutes=50))))
P_LOST = ins("INSERT INTO predictions (user_id, event_id, choice, points, locked_odds, status, created_at) VALUES (?,?,?,?,?,?,?)",
             (42, S4, "1", 4000, 1.9, "lost", iso(now - timedelta(days=4))))
B1 = ins("INSERT INTO bets (user_id, amount, total_odds, status, created_at) VALUES (?,?,?,?,?)", (42, 2000, 3.24, "lost", iso(now - timedelta(days=3))))
sql("INSERT INTO bet_events (bet_id, event_id, choice, locked_odds) VALUES (?,?,?,?)", (B1, S1, "1", 1.7))
sql("INSERT INTO bet_events (bet_id, event_id, choice, locked_odds) VALUES (?,?,?,?)", (B1, S2, "1", 1.8))
B2 = ins("INSERT INTO bets (user_id, amount, total_odds, status, created_at) VALUES (?,?,?,?,?)", (42, 1000, 3.68, "pending", iso(now - timedelta(minutes=5))))
sql("INSERT INTO bet_events (bet_id, event_id, choice, locked_odds) VALUES (?,?,?,?)", (B2, E1, "1", 1.6))
sql("INSERT INTO bet_events (bet_id, event_id, choice, locked_odds) VALUES (?,?,?,?)", (B2, EF, "2", 2.3))
DL = ins("INSERT INTO dota_live_bets (user_id, event_id, match_id, market, pick, side, team, label, map_no, best_of, wins_home, wins_away, game_time, "
         "amount, odds, status, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
         (42, E_LIVE, "777", "map", "r", "r", "Liquid", "Liquid — карта 1", 1, 3, 0, 0, 900, 5000, 2.1, "pending", iso(now - timedelta(minutes=2))))
MB = ins("INSERT INTO market_bets (user_id, event_id, market, pick, label, amount, odds, status, score, created_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
         (42, S2, "total", "over", "Больше 2.5", 700, 1.9, "won", "1:2", iso(now - timedelta(days=2))))
MX = ins("INSERT INTO mx_bets (user_id, amount, total_odds, status, created_at) VALUES (?,?,?,?,?)", (42, 900, 4.0, "pending", iso(now - timedelta(hours=1))))
sql("INSERT INTO mx_legs (bet_id, event_id, market, pick, label, odds, status) VALUES (?,?,?,?,?,?,?)", (MX, E1, "total", "over", "Больше 2.5", 2.0, "pending"))
sql("INSERT INTO mx_legs (bet_id, event_id, market, pick, label, odds, status) VALUES (?,?,?,?,?,?,?)", (MX, EF, "1x2", "1", "П1", 2.0, "pending"))
check("данные заведены", all([E1, P1, B1, B2, DL, MB, MX]))

print("— список матчей")
r = c.get("/api/v2/askai/matches", headers=U42).json()["matches"]
ids = [m["id"] for m in r]
check("в списке открытые матчи, рассчитанных нет", E1 in ids and EF in ids and E_LIVE in ids and S1 not in ids, ids)
check("идущий матч — первым и с меткой live", r[0]["id"] == E_LIVE and r[0]["live"] is True)
r = c.get("/api/v2/askai/matches?tab=live", headers=U42).json()["matches"]
check("вкладка Live — только идущие", [m["id"] for m in r] == [E_LIVE], r)
r = c.get("/api/v2/askai/matches?tab=soon", headers=U42).json()["matches"]
check("вкладка «Скоро» — без идущих", E_LIVE not in [m["id"] for m in r] and E1 in [m["id"] for m in r])
r = c.get("/api/v2/askai/matches?q=spirit", headers=U42).json()["matches"]
check("поиск по команде (регистр не важен)", [m["id"] for m in r] == [E1], r)
r = c.get("/api/v2/askai/matches?q=EPL", headers=U42).json()["matches"]
check("поиск по лиге", [m["id"] for m in r] == [EF], r)
check("без входа — 401", c.get("/api/v2/askai/matches").status_code == 401)

print("— список ставок")
r = c.get("/api/v2/askai/bets", headers=U42).json()["bets"]
kinds = {(b["kind"], b["id"]) for b in r}
for k, i in (("single", P1), ("single", P_LOST), ("express", B1), ("express", B2), ("dotalive", DL), ("market", MB), ("mx", MX)):
    check(f"в списке ставка {k} #{i}", (k, i) in kinds)
check("ставки идут от новых к старым", [b["created_at"] for b in r] == sorted([b["created_at"] for b in r], reverse=True))
check("у другого игрока — пусто", c.get("/api/v2/askai/bets", headers=U43).json()["bets"] == [])

print("— досье матча")
label, d, _ = askai.match_dossier(E1)
check("шансы без маржи считает сервер", abs(d["fair_percent"]["1"] - round(100 * (1 / 1.6) / (1 / 1.6 + 1 / 2.3), 1)) < 0.05, d["fair_percent"])
check("маржа букмекера", abs(d["bookmaker_margin_percent"] - round((1 / 1.6 + 1 / 2.3 - 1) * 100, 1)) < 0.05)
form = d.get("recent_form_our_db") or {}
check("форма NaVi по нашим рассчитанным матчам (старые → новые)", form.get("NaVi", {}).get("last_old_to_new") == "LW", form.get("NaVi"))
check("форма Spirit: победа над Vitality", form.get("Spirit", {}).get("last_old_to_new") == "W", form.get("Spirit"))
h2h = d.get("head_to_head_our_db") or []
check("очная встреча Spirit — NaVi со счётом", len(h2h) == 1 and h2h[0]["score"] == "1:2" and "NaVi" in h2h[0]["result"], h2h)
pb = d.get("players_bets") or {}
check("на кого ставят игроки — по сумме PTS", pb.get("bets_total") == 6 and pb["share_by_pts_percent"]["1"] > 80, pb)
om = d.get("odds_movement") or {}
check("движение кэфа по ставкам игроков (первая 1.75 → последняя 1.65)",
      om.get("odds_in_players_bets", {}).get("1", {}).get("first", {}).get("odds") == 1.75
      and om["odds_in_players_bets"]["1"]["last"]["odds"] == 1.65, om)
check("время последнего обновления линии", bool(om.get("line_last_updated_utc")))
check("не начался — сколько минут до старта", d["state"] == "ещё не начался" and 280 <= d.get("starts_in_min", 0) <= 300)
_, dl, _ = askai.match_dossier(E_LIVE)
check("идущий матч помечен live", dl["state"] == "идёт (live)")
_, ds, _ = askai.match_dossier(S2)
check("рассчитанный матч: итог и счёт", ds["state"] == "рассчитан" and ds["final_score"] == "1:2" and "NaVi" in ds["result"], ds.get("result"))
_, dfb, _ = askai.match_dossier(EF)
check("футбол: три исхода и ничья", set(dfb["fair_percent"]) == {"1", "X", "2"} and dfb["outcomes"]["X"] == "Ничья")

print("— досье ставок")
label, d, meta = askai.bet_dossier(42, "single", P1)
leg = d["legs"][0]
check("ординар: кэф ставки и текущий", leg["odds_at_bet"] == 1.8 and leg["odds_now"] == 1.6 and "упал" in leg["odds_move"], leg)
p = (1 / 1.6) / (1 / 1.6 + 1 / 2.3)
check("шанс зайти сейчас = шанс исхода без маржи", abs(d["now"]["win_chance_now_percent"] - round(p * 100, 1)) < 0.05, d["now"])
offer = betting.single_offer(10000, 1.8, "1", "open", iso(now + timedelta(hours=5)), 1.6, None, 2.3)
check("выкуп = как в карточке ставки", d["now"]["cashout_offer"] == offer and offer > 0, (d["now"], offer))
check("ожидание «ждать до конца» = выигрыш × шанс", d["now"]["expected_value_if_hold"] == int(10000 * 1.8 * p))
check("выкуп ниже ожидания (маржа)", d["now"]["cashout_vs_expected_percent"] < 100)
check("в подписи — номер, тип и сумма", "#%d" % P1 in label and "Ординар" in label and "10" in label)
_, d, meta = askai.bet_dossier(42, "express", B1)
check("экспресс проиграл: какой исход подвёл", d["lost_legs"] == ["Spirit — NaVi"] and d["bet"]["status"] == "проиграла", d.get("lost_legs"))
check("у ноги — итог и счёт", any(l.get("final_score") == "1:2" for l in d["legs"]))
check("сыгравшая нога — выиграна", d["legs"][0]["status"] == "won")
_, d, meta = askai.bet_dossier(42, "express", B2)
pe = p * ((1 / 3.8) / (1 / 2.0 + 1 / 3.4 + 1 / 3.8))
check("экспресс в игре: шанс = произведение шансов", abs(d["now"]["win_chance_now_percent"] - round(pe * 100, 1)) < 0.06, d["now"])
check("экспресс: возможный выигрыш", d["now"]["potential_win"] == int(1000 * 1.6 * 2.3))
_, d, meta = askai.bet_dossier(42, "single", P_LOST)
check("проигравший ординар: итог матча и счёт", d["legs"][0]["status"] == "lost" and d["legs"][0]["final_score"] == "0:2")
_, d, meta = askai.bet_dossier(42, "dotalive", DL)
check("live Dota: исход и состояние в момент ставки", d["legs"][0]["pick"].startswith("Live:") and d["legs"][0].get("at_bet_game_time") == 900, d["legs"][0])
check("live Dota: без эфира — причина, без выкупа", d["legs"][0].get("market_now") and not (d.get("now") or {}).get("cashout_offer"))
_, d, _ = askai.bet_dossier(42, "market", MB)
check("доп. рынок: выплата", d["bet"]["status"] == "выиграла" and d["bet"]["payout"] == int(700 * 1.9))
_, d, _ = askai.bet_dossier(42, "mx", MX)
check("экспресс+: обе ноги", len(d["legs"]) == 2)
r = c.post("/api/v2/askai/ctx", headers=U43, json={"kind": "bet", "bet_kind": "single", "id": P1})
check("чужая ставка — 404", r.status_code == 404, r.text)
r = c.post("/api/v2/askai/ask", headers=U43, json={"kind": "bet", "bet_kind": "express", "id": B1, "text": "?"})
check("вопрос по чужой ставке — 404", r.status_code == 404)
check("неизвестный тип ставки — 400", c.post("/api/v2/askai/ctx", headers=U42, json={"kind": "bet", "bet_kind": "zzz", "id": 1}).status_code == 400)
check("без матча и ставки — 400", c.post("/api/v2/askai/ask", headers=U42, json={"text": "кто?"}).status_code == 400)
check("несуществующий матч — 404", c.post("/api/v2/askai/ctx", headers=U42, json={"kind": "match", "id": 99999}).status_code == 404)

print("— live: эфир Dota 2 / CS2 и кэфы Fonbet")
from extras import dotalive, cslive, fonodds
side = lambda n, k, sw, tm, bm: {"name": n, "score": k, "series_wins": sw, "tower_mask": tm, "barracks_mask": bm}
G = {"id": "777", "event": {"id": E_LIVE}, "time": 1500, "best_of": 3, "lead": 6200, "roshan": 240, "data_age": 3,
     "radiant": side("Liquid", 21, 1, 0b11111111, 0b111111), "dire": side("Falcons", 12, 0, 0b111, 0b11),
     "live": {"markets": [{"key": "map", "title": "Победа на карте 2", "open": True, "reason": None, "p": 0.78, "odds": {"r": 1.18, "d": 3.9}}]}}
dotalive._state.update(t=time.time() + 3600, games={"777": G}, order=["777"])
dotalive._hist["777"] = [(1100, 1500), (1200, 2500), (1500, 6200)]
fonodds._disc["found"][E_LIVE] = {"fid": 555, "t1": "Liquid", "t2": "Falcons", "swap": False, "children": {}}
fonodds._snap[555] = {"hist": [{"t": 100.0, "match": (1.9, 1.9, False), "map": (1.5, 2.6, False)},
                               {"t": 160.0, "match": (1.35, 3.1, False), "map": (1.2, 4.4, False)}]}
_, d, _ = askai.match_dossier(E_LIVE)
lv = d.get("live") or {}
check("Dota live: время, киллы, счёт серии", lv.get("game_time_min") == 25.0 and lv["kills"] == {"Liquid": 21, "Falcons": 12}
      and lv["series_maps"]["Liquid"] == 1 and lv["map_no"] == 2, lv)
check("Dota live: преимущество и как было 5 минут назад", lv.get("net_worth_lead") == {"team": "Liquid", "gold": 6200}
      and lv.get("lead_5_min_ago", {}).get("gold") == 2500, lv)
check("Dota live: башни/бараки и Рошан", lv["towers_alive_of_11"] == {"Liquid": 8, "Falcons": 3} and lv["roshan_respawn_s"] == 240)
check("Dota live: рынок с шансами", lv["live_markets"][0]["fair_percent"] == {"Liquid": 78.0, "Falcons": 22.0})
tr = d.get("fonbet_odds_trend") or {}
check("кэфы Fonbet: было → стало", tr.get("match_odds_then") == [1.9, 1.9] and tr.get("match_odds_now") == [1.35, 3.1] and tr["seconds"] == 60, tr)
_, d, _ = askai.bet_dossier(42, "dotalive", DL)
check("live-ставка Dota: шанс сейчас и выкуп по эфиру", d["legs"][0].get("fair_percent_now") == 78.0
      and (d.get("now") or {}).get("cashout_offer") and d.get("live"), (d["legs"][0], d.get("now")))
CS = event("FaZe — MOUZ", "CS2", now - timedelta(minutes=40), 1.8, None, 2.0, home="FaZe", away="MOUZ")
cslive._state.update(t=time.time() + 3600, games={CS: {"event_id": CS, "home": {"name": "FaZe"}, "away": {"name": "MOUZ"}, "maps": [1, 0],
                     "map_no": 2, "rounds": [7, 9], "best_of": 3, "age": 2,
                     "markets": [{"key": "map", "title": "Победа на карте 2", "open": True, "p": 0.4, "odds": {"home": 2.3, "away": 1.55}}]}})
_, d, _ = askai.match_dossier(CS)
lv = d.get("live") or {}
check("CS2 live: карты и раунды", lv.get("maps") == {"FaZe": 1, "MOUZ": 0} and lv.get("rounds_current_map") == {"FaZe": 7, "MOUZ": 9}, lv)
check("CS2 live: рынок", lv["live_markets"][0]["fair_percent"]["MOUZ"] == 60.0)

print("— плашка: подпись и готовые вопросы")
r = c.post("/api/v2/askai/ctx", headers=U42, json={"kind": "match", "id": E1}).json()
check("матч до начала: фаворит, форма, кэф", [x["id"] for x in r["chips"]][:3] == ["fav", "form", "move"] and r["label"] == "NaVi — Spirit", r)
r = c.post("/api/v2/askai/ctx", headers=U42, json={"kind": "match", "id": E_LIVE}).json()
check("идущий матч: первым «что происходит»", r["chips"][0]["id"] == "live" and r["live"])
r = c.post("/api/v2/askai/ctx", headers=U42, json={"kind": "bet", "bet_kind": "single", "id": P1}).json()
check("ставка в игре: шанс и выкуп", [x["id"] for x in r["chips"]][:2] == ["chance", "cashout"], r["chips"])
r = c.post("/api/v2/askai/ctx", headers=U42, json={"kind": "bet", "bet_kind": "express", "id": B1}).json()
check("проигранный экспресс: почему, какой исход, удача", [x["id"] for x in r["chips"]] == ["why_lost", "which_leg", "luck"], r["chips"])
r = c.post("/api/v2/askai/ctx", headers=U42, json={"kind": "bet", "bet_kind": "single", "id": P_LOST}).json()
check("проигранный ординар — без «какой исход»", "which_leg" not in [x["id"] for x in r["chips"]])

print("— вопросы")
CALLS.clear()
r = c.post("/api/v2/askai/ask", headers=U42, json={"kind": "match", "id": E1, "chip": "fav"})
j = r.json()
check("ответ ИИ пришёл", r.status_code == 200 and j["source"] == "ai" and "Ответ" in j["reply"], r.text)
check("Markdown вычищен", "**" not in j["reply"])
sysmsg = CALLS[-1][0]["content"]
check("ИИ получил досье с цифрами сервера", '"fair_percent"' in sysmsg and '"recent_form_our_db"' in sysmsg and '"players_bets"' in sysmsg)
check("правило: не выдумывать, цифры — от сервера", "Не выдумывай" in sysmsg and "не пересчитывай" in sysmsg)
check("вопрос — текст готовой кнопки", CALLS[-1][-1]["content"] == askai.CHIPS["fav"])
msgs = sql("SELECT sender, text FROM support_messages ORDER BY id", fetch=True)
check("вопрос и ответ записаны в обращение поддержки", msgs[-2][0] == "user" and msgs[-2][1].startswith("🔗 NaVi — Spirit") and msgs[-1][0] == "ai", msgs[-2:])
th = c.get("/api/v2/support/thread", headers=U42).json()
check("видно в чате поддержки", any((m["text"] or "").startswith("🔗 ") for m in th["messages"]) and th["open_ticket"])
n = len(CALLS)
j2 = c.post("/api/v2/askai/ask", headers=U42, json={"kind": "match", "id": E1, "chip": "fav"}).json()
check("тот же готовый вопрос при тех же цифрах — из кеша, без ИИ", j2["cached"] and len(CALLS) == n and j2["reply"] == j["reply"])
sql("UPDATE events SET odds_1=1.5 WHERE id=?", (E1,))
j3 = c.post("/api/v2/askai/ask", headers=U42, json={"kind": "match", "id": E1, "chip": "fav"}).json()
check("кэф изменился — ИИ спрашивается заново", not j3["cached"] and len(CALLS) == n + 1)
sql("UPDATE events SET odds_1=1.6 WHERE id=?", (E1,))

print("— память по контексту")
c.post("/api/v2/askai/ask", headers=U42, json={"kind": "bet", "bet_kind": "single", "id": P1, "text": "Какой шанс?"})
CALLS.clear()
c.post("/api/v2/askai/ask", headers=U42, json={"kind": "match", "id": E1, "text": "А если подробнее про форму?"})
hist = CALLS[-1][1:-1]
qs = [m["content"] for m in hist if m["role"] == "user"]
check("ИИ видит прошлые вопросы ПРО ЭТОТ матч", askai.CHIPS["fav"] in qs, qs)
check("и не видит вопросы про другую ставку", "Какой шанс?" not in qs)
check("в истории — пары вопрос/ответ", all(hist[i]["role"] == "user" and hist[i + 1]["role"] == "assistant" for i in range(0, len(hist), 2)))
check("префикс 🔗 из истории убран", all(not m["content"].startswith("🔗") for m in hist))

print("— без лимита")
codes = set()
for i in range(20):
    codes.add(c.post("/api/v2/askai/ask", headers=U42, json={"kind": "match", "id": EF, "text": f"вопрос {i}"}).status_code)
check("20 вопросов подряд — без 429", codes == {200}, codes)
r = c.post("/api/v2/support/send", headers=U42, json={"text": "Обычный вопрос в поддержку"})
check("обычная поддержка не упирается в лимит из-за вопросов ИИ", r.status_code == 200, r.text)

print("— ИИ недоступен")
MODE["fail"] = True
j = c.post("/api/v2/askai/ask", headers=U42, json={"kind": "bet", "bet_kind": "single", "id": P1, "text": "брать выкуп?"}).json()
check("ответ по цифрам из досье", j["source"] == "stats" and "Шанс зайти" in j["reply"] and "Выкуп" in j["reply"], j["reply"])
check("игроку причина ошибки не показывается", "Для админа" not in j["reply"])
j = c.post("/api/v2/askai/ask", headers=ADM, json={"kind": "match", "id": E1, "text": "кто фаворит?"}).json()
check("админу — причина ошибки ИИ", j["source"] == "stats" and "Для админа" in j["reply"] and "429" in j["reply"], j["reply"][-200:])
MODE["fail"] = False
ARGS.clear(); CALLS.clear()
c.post("/api/v2/askai/ask", headers=U42, json={"kind": "match", "id": E1, "chip": "form"})
check("как обычная поддержка: без «размышлений» модели и с запасом токенов",
      ARGS and all(a["reasoning"] == "none" and a["max_tokens"] >= 2000 for a in ARGS), ARGS)
ARGS.clear(); CALLS.clear()
MODE["fail_first"] = 1
j = c.post("/api/v2/askai/ask", headers=U42, json={"kind": "match", "id": E1, "text": "Кто сильнее по форме?"}).json()
check("первая попытка не удалась — вторая с урезанным досье, ответ ИИ", j["source"] == "ai" and len(CALLS) == 2, (j["source"], len(CALLS)))
check("во второй попытке досье короче и без истории", len(CALLS[1][0]["content"]) < len(CALLS[0][0]["content"])
      and '"recent_form_our_db"' not in CALLS[1][0]["content"] and len(CALLS[1]) == 2)
j = c.post("/api/v2/askai/ask", headers=U42, json={"kind": "bet", "bet_kind": "single", "id": P1, "chip": "chance"}).json()
check("после сбоя — снова ИИ (ответ-заглушка не закеширован)", j["source"] == "ai")

print("— позвать человека")
forwards.clear()
r = c.post("/api/v2/askai/human", headers=U42, json={"kind": "bet", "bet_kind": "express", "id": B1})
check("обращение передано человеку", r.status_code == 200 and r.json()["ok"], r.text)
mode = sql("SELECT mode FROM support_tickets WHERE user_id=42 AND status='open'", fetch=True)[0][0]
check("режим — человек", mode == "human")
txt = forwards[-1][4] if forwards else ""
check("админу — карточка ставки (исходы, кэфы, счёт)", "Spirit — NaVi" in txt and "кэф 1.8" in txt and "счёт 1:2" in txt, txt[:400])
check("админу — выписка диалога", "Выписка диалога" in txt)
forwards.clear()
r = c.post("/api/v2/askai/human", headers=U42, json={"kind": "match", "id": E1})
check("повторно, специалист уже в диалоге — карточка всё равно уходит", r.status_code == 200 and forwards and "NaVi — Spirit" in forwards[-1][4])
j = c.post("/api/v2/askai/ask", headers=U42, json={"kind": "match", "id": E1, "text": "кто фаворит?"}).json()
check("у человека — вопросы по матчу всё равно получают ответ ИИ", j["source"] == "ai" and j["mode"] == "human")

print("— обычная поддержка без изменений")
r = c.post("/api/v2/support/send", headers=U43, json={"text": "Привет"})
check("обычное сообщение уходит в поддержку как раньше", r.status_code == 200 and "ticket_id" in r.json(), r.text)
check("ошибка в данных эфира не роняет досье", askai._dota_live(E1) is None and askai._cs_live(E1) is None)

print(f"\nИтог: {OK} ✓, {FAIL} ✗")
sys.exit(1 if FAIL else 0)
