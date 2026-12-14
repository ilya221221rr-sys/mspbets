"""
extras/livebets.py — live-ставки (Dota 2 Live и CS2 live) в «Истории ставок»: карточка ставки, «Поделиться» и выкуп.

История: ставки из dota_live_bets и cs_live_bets приходят в /api/history в том же формате, что ординары
(extras/betting.history_for), с kind «dotalive» / «cslive» — их открывает та же карточка ставки.

Выкуп (kind dotalive / cslive в /api/cashout/offer и /api/cashout): цена = ставка × кэф ставки × текущая вероятность
исхода без маржи букмекера (по live-линии Fonbet, как кэфы live-рынков) × (1 − 7%). Выкупа нет, когда рынок закрыт или
приостановлен (у букмекера пауза, исход почти решён, линия не отвечает), карта, на которую ставка, уже закончилась, или
матча нет в эфире. Перед выкупом линия запрашивается заново; цена упала относительно показанной — 409 с новой ценой.
"""
import logging

from fastapi import HTTPException

from . import core
from .core import all_, db, money, one, user_lock

log = logging.getLogger("mspbets.livebets")

LIVE_KINDS = ("dotalive", "cslive")
KINDS = LIVE_KINDS + ("esm",)   # esm — доп. рынки киберспорта (extras/esmarkets.py): история и выкуп через те же /api/history, /api/cashout
MARGIN = 0.07          # как у обычного выкупа (extras/betting.CASHOUT_MARGIN)
STATUS = {"won": "won", "lost": "lost", "refund": "void", "cashed": "cashed", "pending": "pending"}
TABLE = {"dotalive": "dota_live_bets", "cslive": "cs_live_bets"}


# ------------------------------- цена выкупа -------------------------------
def _price(amount, odds, p):
    if p is None or p <= 0:
        return None
    offer = int(int(amount) * float(odds) * float(p) * (1 - MARGIN))
    return offer if offer >= 1 else None


def _dota_market(b, games=None):
    """(игра, рынок, вероятность исхода ставки) по кешу Dota 2 Live, иначе (None, None, причина)."""
    from . import dotalive
    games = games if games is not None else dotalive._state["games"]
    cand = [g for g in games.values() if (g.get("event") or {}).get("id") == b["event_id"] and g.get("live")]
    if b["market"] == "map":
        cand = [g for g in cand if str(g["id"]) == str(b["match_id"])]
        if not cand:
            return None, None, "Карта завершена или нет в эфире"
    if not cand:
        return None, None, "Матча нет в эфире"
    g = cand[0]
    live = g["live"]
    m = next((x for x in live.get("markets") or [] if x["key"] == b["market"]), None)
    if not m or live.get("suspended") or not m.get("open") or m.get("p") is None:
        return g, None, (m or {}).get("reason") or "Рынок закрыт"
    rname, dname = g["radiant"].get("name"), g["dire"].get("name")
    if str(g["id"]) == str(b["match_id"]):
        is_r = b["side"] == "r"
    elif rname and dotalive.same_team(rname, b["team"]):
        is_r = True
    elif dname and dotalive.same_team(dname, b["team"]):
        is_r = False
    else:
        return g, None, "Не удалось сопоставить команду"
    return g, m, m["p"] if is_r else 1 - m["p"]


def _cs_market(b, games=None):
    from . import cslive
    games = games if games is not None else cslive._state["games"]
    g = games.get(b["event_id"])
    if not g:
        return None, None, "Матча нет в эфире"
    if b["market"] == "map" and g["map_no"] != b["map_no"]:
        return g, None, "Карта завершена"
    m = next((x for x in g["markets"] if x["key"] == b["market"]), None)
    if not m or not m.get("open") or m.get("p") is None:
        return g, None, (m or {}).get("reason") or "Рынок закрыт"
    return g, m, m["p"] if b["pick"] == "home" else 1 - m["p"]


def offer_for(kind, b):
    if b["status"] != "pending":
        return None
    _, m, p = (_dota_market if kind == "dotalive" else _cs_market)(b)
    return _price(b["amount"], b["odds"], p) if m else None


# ------------------------------- история -------------------------------
_DCOLS = "id, event_id, match_id, market, side, team, label, map_no, amount, odds, status, payout, created_at"
_CCOLS = "id, event_id, market, pick, team, label, map_no, amount, odds, status, payout, created_at"


def _rows(conn, uid, limit):
    out = []
    for kind, cols in (("dotalive", _DCOLS), ("cslive", _CCOLS)):
        keys = [c.strip() for c in cols.split(",")]
        try:
            rs = all_(conn, f"""SELECT b.{cols.replace(', ', ', b.')}, e.title, e.status, e.result FROM {TABLE[kind]} b
                                LEFT JOIN events e ON e.id=b.event_id WHERE b.user_id=? ORDER BY b.id DESC LIMIT ?""", (uid, limit))
        except Exception as e:      # таблицы ещё нет (старая база без миграции) — история без live
            log.info("livebets %s: %s", kind, e)
            continue
        for r in rs:
            b = dict(zip(keys, r[:len(keys)]))
            b.update(kind=kind, title=r[len(keys)], ev_status=r[len(keys) + 1], ev_result=r[len(keys) + 2])
            out.append(b)
    return out


def _result_text(b):
    if b["status"] == "won":
        return b["team"]
    if b["status"] == "lost":
        return "Другая команда" if b["market"] == "map" else "Победа соперника"
    if b["status"] == "refund":
        return "void"
    return None


def item(b):
    """Live-ставка в формате истории (как ординар): карточка, «Поделиться», выкуп."""
    sport = "Dota 2 · Live" if b["kind"] == "dotalive" else "CS2 · Live"
    status = STATUS.get(b["status"], "pending")
    choice = f"📈 Live: {b['label']}"
    leg = {"title": b.get("title") or sport, "sport": sport, "choice": choice, "label": choice, "odds": b["odds"],
           "result": _result_text(b), "status": status}
    return {"id": b["id"], "kind": b["kind"], "choice": choice, "points": b["amount"], "locked_odds": b["odds"],
            "status": status, "created_at": b["created_at"], "title": b.get("title") or sport, "sport": sport,
            "result": leg["result"], "legs": [leg], "cashout": b["payout"] if b["status"] == "cashed" else None,
            "cashout_offer": offer_for(b["kind"], b) if b["status"] == "pending" else None, "live": True,
            "label": choice, "payout": b["payout"]}


def merge_history(conn, uid, items, limit=50):
    """Добавить live-ставки и доп. рынки киберспорта к истории (сортировка по времени, всего не больше limit).
    Заодно убрать цену выкупа у ставок фрибетом (их выкупить нельзя — extras/freebets.py)."""
    try:
        from . import freebets
        items = freebets.strip_offers(conn, uid, items)
    except Exception as e:
        log.warning("livebets freebet strip: %s", e)
    try:
        extra = [item(b) for b in _rows(conn, uid, limit)]
    except Exception as e:      # live-часть не должна ломать историю
        log.warning("livebets history: %s", e)
        extra = []
    try:
        from . import esmarkets
        extra += [esmarkets.history_item(b) for b in esmarkets.history_rows(conn, uid, limit)]
    except Exception as e:
        log.info("livebets esm history: %s", e)
    if not extra:
        return items
    out = list(items) + extra
    out.sort(key=lambda x: str(x.get("created_at") or ""), reverse=True)
    return out[:limit]


def warm(uid):
    """Перед историей: если у игрока есть live-ставки в ожидании — освежить кеш эфира (сеть — вне базы)."""
    try:
        with db() as conn:
            d = one(conn, "SELECT COUNT(*) FROM dota_live_bets WHERE user_id=? AND status='pending'", (uid,))
            c = one(conn, "SELECT COUNT(*) FROM cs_live_bets WHERE user_id=? AND status='pending'", (uid,))
        if d and d[0]:
            from . import dotalive
            dotalive.refresh()
        if c and c[0]:
            from . import cslive
            cslive.refresh()
    except Exception as e:
        log.info("livebets warm: %s", e)
    from . import esmarkets
    esmarkets.warm(uid)


# ------------------------------- выкуп -------------------------------
def _load(conn, uid, kind, bet_id):
    cols = _DCOLS if kind == "dotalive" else _CCOLS
    keys = [c.strip() for c in cols.split(",")]
    r = one(conn, f"SELECT {cols} FROM {TABLE[kind]} WHERE id=? AND user_id=?", (int(bet_id), uid))
    if not r:
        raise HTTPException(404, "Ставка не найдена")
    return dict(zip(keys, r))


def offer(uid, kind, bet_id):
    """GET /api/cashout/offer для live-ставки (кеш эфира освежается, если устарел)."""
    if kind == "esm":
        from . import esmarkets
        with db() as conn:
            b = esmarkets.load_bet(conn, uid, bet_id)
        return esmarkets.offer_for(b)
    with db() as conn:
        b = _load(conn, uid, kind, bet_id)
    if b["status"] != "pending":
        return None
    try:
        if kind == "dotalive":
            from . import dotalive
            dotalive.refresh()
        else:
            from . import cslive
            cslive.refresh()
    except Exception as e:
        log.info("livebets offer refresh: %s", e)
    return offer_for(kind, b)


def cashout(uid, kind, bet_id, expected=None):
    """POST /api/cashout для live-ставки: свежая линия → цена → закрыть ставку и выплатить."""
    if kind == "esm":
        from . import esmarkets
        return esmarkets.cashout(uid, bet_id, expected)
    with db() as conn:
        b = _load(conn, uid, kind, bet_id)
    if b["status"] != "pending":
        raise HTTPException(400, "Ставка уже рассчитана или выкуплена")
    if kind == "dotalive":
        from . import dotabet, dotalive
        dotalive.refresh()
        g, m, p = _dota_market(b)
        if g is not None and (g.get("live") or {}).get("source") == "fonbet":
            dotabet._fresh_fonbet(g)          # свежий снимок линии букмекера, а не кеш до 5 с
            g, m, p = _dota_market(b)
    else:
        from . import cslive
        cslive.fresh(b["event_id"])
        g, m, p = _cs_market(b)
    price = _price(b["amount"], b["odds"], p) if m else None
    if not price:
        raise HTTPException(400, f"Выкуп сейчас недоступен: {p if isinstance(p, str) else 'рынок закрыт'}")
    if expected is not None and price < int(expected):
        raise HTTPException(409, f"Цена выкупа изменилась: теперь {money(price)} PTS. Откройте ставку заново.")
    title = (g or {}).get("title") or ((g or {}).get("event") or {}).get("title") or ("Dota 2" if kind == "dotalive" else "CS2")
    with user_lock(uid), db() as conn:
        cur = conn.execute(f"UPDATE {TABLE[kind]} SET status='cashed', payout=?, settled_at=? WHERE id=? AND user_id=? AND status='pending'",
                           (price, core.now_iso(), int(bet_id), uid))
        if core.changed(cur, conn) != 1:
            raise HTTPException(400, "Ставка уже рассчитана или выкуплена")
        bal = core.adjust(conn, uid, price, "cashout", f"Выкуп live-ставки: {title} — {b['label']}",
                          ref=f"{'dlb' if kind == 'dotalive' else 'clb'}:{bet_id}")
    return {"amount": price, "balance": bal}
