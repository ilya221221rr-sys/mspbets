"""
extras/betview.py — «живая» карточка ставки: как двигаются кэфы, пока матч идёт.

GET /api/v2/betview/move?kind=single|dotalive|cslive|esm&id=…  (только своя ставка)
  → {"live": false}                                — матч не в эфире (или вид ставки без live-линии);
  → {"live": true, "sport", "home", "away", "score": {...}, "markets": [...], "my": {...}|null}

Кэфы «сейчас» — из тех же кешей, что live-рынки Dota 2 Live и CS2 live (сеть не дёргаем чаще их TTL).
«Было»:
  * на рынке ставки — кэф ставки у выбранной команды; у соперника — тот же рынок с текущей маржой
    (1/было_соперник = маржа_сейчас − 1/кэф_ставки), то есть «каким был кэф соперника, когда ты ставил»;
  * на остальных рынках (и для ставок, сделанных до матча, на рынок «карта») — прематч-кэфы матча из ленты.
Стрелка: кэф упал → шансы этой команды выросли, вырос → упали.
"""
import logging

from fastapi import APIRouter, HTTPException, Request

from .core import auth, db, one

log = logging.getLogger("mspbets.betview")
router = APIRouter(prefix="/api/v2/betview")

KINDS = ("single", "dotalive", "cslive", "esm")


def _o(x):
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    return round(x, 2) if x > 1 else None


def _teams(title):
    parts = str(title or "").split(" — ", 1)
    return (parts[0].strip(), parts[1].strip()) if len(parts) == 2 else (str(title or ""), "")


def load(conn, uid, kind, bid):
    """Ставка игрока → {event_id, market ('match'|'map'|esm-ключ), map_no, pick ('home'|'away'|None), odds, status, …}."""
    if kind == "single":
        r = one(conn, """SELECT p.event_id, p.choice, p.locked_odds, p.status, e.sport, e.title, e.odds_1, e.odds_2, e.status
                         FROM predictions p JOIN events e ON e.id=p.event_id WHERE p.id=? AND p.user_id=?""", (bid, uid))
        if not r:
            return None
        pick = {"1": "home", "2": "away"}.get(str(r[1]))
        return {"event_id": r[0], "market": "match", "map_no": None, "pick": pick, "odds": r[2], "status": r[3], "sport": r[4],
                "title": r[5], "pre": (_o(r[6]), _o(r[7])), "ev_status": r[8], "match_id": None, "side": None, "team": None}
    if kind == "dotalive":
        r = one(conn, """SELECT b.event_id, b.match_id, b.market, b.side, b.team, b.map_no, b.odds, b.status, e.title, e.odds_1, e.odds_2, e.status
                         FROM dota_live_bets b JOIN events e ON e.id=b.event_id WHERE b.id=? AND b.user_id=?""", (bid, uid))
        if not r:
            return None
        return {"event_id": r[0], "match_id": str(r[1]) if r[1] is not None else None, "market": r[2], "side": r[3], "team": r[4],
                "map_no": r[5], "pick": None, "odds": r[6], "status": r[7], "sport": "Dota 2", "title": r[8],
                "pre": (_o(r[9]), _o(r[10])), "ev_status": r[11]}
    if kind == "cslive":
        r = one(conn, """SELECT b.event_id, b.market, b.pick, b.map_no, b.odds, b.status, e.title, e.odds_1, e.odds_2, e.status
                         FROM cs_live_bets b JOIN events e ON e.id=b.event_id WHERE b.id=? AND b.user_id=?""", (bid, uid))
        if not r:
            return None
        return {"event_id": r[0], "market": r[1], "pick": r[2], "map_no": r[3], "odds": r[4], "status": r[5], "sport": "CS2",
                "title": r[6], "pre": (_o(r[7]), _o(r[8])), "ev_status": r[9], "match_id": None, "side": None, "team": None}
    if kind == "esm":
        r = one(conn, """SELECT b.event_id, b.market, b.pick, b.map_no, b.odds, b.status, b.sport, e.title, e.odds_1, e.odds_2, e.status
                         FROM esm_bets b JOIN events e ON e.id=b.event_id WHERE b.id=? AND b.user_id=?""", (bid, uid))
        if not r:
            return None
        mk = str(r[1] or "")
        # победа на карте N — тот же рынок, что «карта» в live; остальные доп. рынки показываем на фоне рынка «матч»
        market, pick = ("map", r[2]) if mk.startswith("map:") and r[2] in ("home", "away") else ("esm", None)
        return {"event_id": r[0], "market": market, "pick": pick, "map_no": r[3] or (int(mk.split(":")[1]) if mk.startswith("map:") else None),
                "odds": r[4], "status": r[5], "sport": r[6], "title": r[7], "pre": (_o(r[8]), _o(r[9])), "ev_status": r[10],
                "match_id": None, "side": None, "team": None}
    return None


# ------------------------------- текущие кэфы -------------------------------
def _dota_now(b):
    """Игра Dota 2 Live по событию ставки → (рынки {key: (p_хозяина, open, reason, title)}, счёт) или None."""
    from . import dotalive
    try:
        st = dotalive.refresh()
    except Exception as e:
        log.info("betview dota: %s", e)
        st = dotalive._state
    games = [g for g in (st.get("games") or {}).values() if (g.get("event") or {}).get("id") == b["event_id"] and g.get("live")]
    if not games:
        return None
    g = next((x for x in games if b.get("match_id") and str(x["id"]) == b["match_id"]), games[0])
    home_r = not (g.get("event") or {}).get("swap")    # хозяин ленты играет за Radiant
    mk = {}
    for m in (g["live"].get("markets") or []):
        p = m.get("p")
        if p is None:
            continue
        mk[m["key"]] = (p if home_r else 1 - p, bool(m.get("open")) and not g["live"].get("suspended"), m.get("reason"), m.get("title"))
    r, d = g["radiant"], g["dire"]
    hs, as_ = (r, d) if home_r else (d, r)
    score = {"series": [hs.get("series_wins") or 0, as_.get("series_wins") or 0], "map_no": (r.get("series_wins") or 0) + (d.get("series_wins") or 0) + 1,
             "kills": [hs.get("score") or 0, as_.get("score") or 0], "time": g.get("time") or 0, "match_id": str(g["id"])}
    return mk, score


def _cs_now(b):
    from . import cslive
    try:
        st = cslive.refresh()
    except Exception as e:
        log.info("betview cs: %s", e)
        st = cslive._state
    g = (st.get("games") or {}).get(b["event_id"])
    if not g:
        return None
    mk = {m["key"]: (m["p"], bool(m.get("open")), m.get("reason"), m.get("title")) for m in g.get("markets") or [] if m.get("p") is not None}
    score = {"series": list(g.get("maps") or [0, 0]), "map_no": g.get("map_no"), "rounds": g.get("rounds")}
    return mk, score


def _pair(p):
    """Кэфы обеих команд по вероятности без маржи букмекера — с нашей маржой, как в live-рынках."""
    from . import dotabet
    return dotabet.qodds(p), dotabet.qodds(1 - p)


def build(b):
    sport = str(b.get("sport") or "")
    is_dota, is_cs = "dota" in sport.lower(), sport.upper().startswith("CS")
    if b["status"] != "pending" or not (is_dota or is_cs):
        return {"live": False}
    got = _dota_now(b) if is_dota else _cs_now(b)
    if not got:
        return {"live": False}
    mk, score = got
    home, away = _teams(b.get("title"))
    my_market = b["market"] if b["market"] in ("match", "map") else None
    pick = b.get("pick")
    if is_dota and b.get("team") and my_market:     # live-ставка Dota: команда записана именем
        from . import dotalive
        pick = "home" if dotalive.same_team(b["team"], home) else "away" if dotalive.same_team(b["team"], away) else None
    out = []
    for key in ("match", "map"):
        if key not in mk:
            continue
        p, opened, reason, title = mk[key]
        now_h, now_a = _pair(p)
        row = {"key": key, "title": "Победа в матче" if key == "match" else (title or f"Карта {score.get('map_no') or ''}").strip(),
               "open": opened, "reason": None if opened else (reason or "Рынок закрыт"),
               "home": {"name": home, "now": now_h, "p": round(p * 100)}, "away": {"name": away, "now": now_a, "p": round((1 - p) * 100)},
               "pick": None, "then_label": None}
        mine = key == my_market and pick in ("home", "away") and (key != "map" or not b.get("map_no") or b["map_no"] == score.get("map_no"))
        if mine:
            locked = float(b["odds"])
            ov = 1 / now_h + 1 / now_a
            rest = ov - 1 / locked
            other = round(1 / rest, 2) if rest > 0.02 and 1 / rest > 1 else None
            row["home"]["then"], row["away"]["then"] = (round(locked, 2), other) if pick == "home" else (other, round(locked, 2))
            row["pick"], row["then_label"] = pick, "при ставке"
        elif key == "match" and b["pre"][0] and b["pre"][1]:
            row["home"]["then"], row["away"]["then"] = b["pre"]
            row["then_label"] = "до матча"
        out.append(row)
    if not out:
        return {"live": False}
    my = None
    r = next((x for x in out if x["pick"]), None)
    if r:
        side = r[r["pick"]]
        my = {"name": side["name"], "then": side.get("then"), "now": side["now"], "market": r["title"],
              "dir": "down" if side["now"] < (side.get("then") or 0) else "up" if side["now"] > (side.get("then") or 0) else "same"}
    return {"live": True, "sport": "Dota 2" if is_dota else "CS2", "home": home, "away": away, "score": score, "markets": out, "my": my}


@router.get("/move")
def move(kind: str, id: int, request: Request):
    user = auth(request)
    if kind not in KINDS:
        return {"live": False}
    with db() as conn:
        try:
            b = load(conn, int(user["id"]), kind, int(id))
        except Exception as e:          # таблицы live-ставок нет (старая база) — просто без блока
            log.info("betview load %s:%s: %s", kind, id, e)
            b = None
    if not b:
        raise HTTPException(404, "Ставка не найдена")
    try:
        return build(b)                 # сеть (кеш эфира) — уже вне базы
    except Exception as e:
        log.warning("betview build %s:%s: %s", kind, id, e)
        return {"live": False}
