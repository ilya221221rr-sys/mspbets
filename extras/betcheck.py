"""
extras/betcheck.py — 🔎 «Разбор ставки» для админа: почему live-ставка / доп. рынок рассчитаны так, а не иначе.

Для матча Dota 2 / CS2 показывает всё, на чём держится расчёт:
  * матч ленты (статус, итог, ext_id PandaScore);
  * пару в линии Fonbet (какие команды букмекера привязаны и не перевёрнуты ли они — swap);
  * итоги карт, записанные по скачку счёта в линии (cs_map_results / dota_map_results, источник, время);
  * сырые данные PandaScore: порядок соперников (первый = хозяин ленты), победитель, карты по номерам;
  * все ставки на матч (live CS2 / Dota 2, доп. рынки) и вердикт по PandaScore для ставок на карту / матч.
Исправление — только в пользу игрока (проигрыш → выигрыш / возврат, возврат → выигрыш): доплата записью журнала
и сообщение игроку. Списать ошибочно выплаченное — обычной админской формой «Списать баллы».
"""
import logging
import time
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Body, HTTPException, Request

from . import core
from .core import all_, auth, db, money, now_iso, one, user_lock

log = logging.getLogger("mspbets.betcheck")
router = APIRouter(prefix="/api/v2/betcheck")

SPORTS = ("CS2", "Dota 2")
DAYS = 14
KINDS = {  # вид → (таблица, ссылка журнала, подпись)
    "cslive": ("cs_live_bets", "clb", "Live CS2"),
    "dotalive": ("dota_live_bets", "dlb", "Live Dota 2"),
    "esm": ("esm_bets", "esm", "Доп. рынок"),
}
RESULTS = {"won": "выигрыш", "lost": "проигрыш", "refund": "возврат"}
_cache = {}   # event_id → (время, данные PandaScore) — не дёргаем API на каждое открытие


def _admin(request):
    user = auth(request)
    if int(user["id"]) not in (core.ctx.admin_ids or set()):
        raise HTTPException(403, "Только для админа")
    return int(user["id"])


def _has(conn, table):
    return bool(one(conn, "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)))


@router.get("/search")
def search(request: Request, q: str = ""):
    """Матчи Dota 2 / CS2 за 14 дней, в названии которых есть q (без учёта регистра), со счётчиками ставок."""
    _admin(request)
    since = (datetime.now(timezone.utc) - timedelta(days=DAYS)).strftime("%Y-%m-%dT%H:%M:%S")
    needle = q.strip().casefold()
    with db() as conn:
        rows = all_(conn, f"SELECT id, sport, title, starts_at, status, result FROM events WHERE sport IN ({','.join('?' * len(SPORTS))}) "
                          "AND starts_at>=? ORDER BY starts_at DESC LIMIT 400", (*SPORTS, since))
        rows = [r for r in rows if not needle or all(w in str(r[2]).casefold() for w in needle.split())][:25]
        out = []
        for eid, sport, title, starts, status, result in rows:
            counts = {}
            for kind, (tbl, _, _) in KINDS.items():
                if _has(conn, tbl):
                    counts[kind] = one(conn, f"SELECT COUNT(*) FROM {tbl} WHERE event_id=?", (eid,))[0]
            out.append({"id": eid, "sport": sport, "title": title, "starts_at": starts, "status": status, "result": result, "bets": counts})
    return {"events": out}


def _panda(ext):
    from . import cslive
    return cslive.panda_detail(ext)


def _expect(kind, b, ev, panda):
    """Вердикт по PandaScore для ставки на карту / матч (live CS2 / Dota 2). None — нечем проверить."""
    if kind not in ("cslive", "dotalive"):
        return None
    if b["market"] == "match":
        win = (panda or {}).get("winner") or {"1": "home", "2": "away"}.get(ev["result"] or "")
        return ("won" if win == b["pick"] else "lost") if win else None
    if b["market"] == "map" and panda and panda.get("complete"):
        side = panda["maps"].get(int(b["map_no"] or 0))
        return ("won" if side == b["pick"] else "lost") if side else "refund"
    return None


@router.get("/event/{eid}")
def event(eid: int, request: Request, fresh: int = 0):
    _admin(request)
    from . import fonodds
    with db() as conn:
        e = one(conn, "SELECT id, sport, title, starts_at, status, result FROM events WHERE id=?", (eid,))
        if not e:
            raise HTTPException(404, "Матч не найден")
        ev = dict(zip(("id", "sport", "title", "starts_at", "status", "result"), e))
        f = one(conn, "SELECT ext_id, home, away FROM feed_events WHERE event_id=?", (eid,)) if _has(conn, "feed_events") else None
        ev.update(ext=f[0] if f else None, home=(f[1] if f else None) or ev["title"].split(" — ")[0], away=(f[2] if f else None) or ev["title"].split(" — ")[-1])
        maps = []
        for tbl in ("cs_map_results", "dota_map_results"):
            if _has(conn, tbl):
                maps += [{"map_no": r[0], "winner": r[1], "source": r[2], "at": r[3], "table": tbl}
                         for r in all_(conn, f"SELECT map_no, winner, source, created_at FROM {tbl} WHERE event_id=? ORDER BY map_no", (eid,))]
        check = one(conn, "SELECT checked_at, status, fixed, note FROM cs_map_checks WHERE event_id=?", (eid,)) if _has(conn, "cs_map_checks") else None
        bets = []
        for kind, (tbl, _, title) in KINDS.items():
            if not _has(conn, tbl):
                continue
            cols = "id, user_id, market, pick, label, map_no, amount, odds, status, payout, created_at, settled_at"
            for r in all_(conn, f"SELECT {cols} FROM {tbl} WHERE event_id=? ORDER BY id", (eid,)):
                b = dict(zip([c.strip() for c in cols.split(",")], r))
                b.update(kind=kind, kind_title=title)
                bets.append(b)
        names = {}
        uids = sorted({b["user_id"] for b in bets})
        if uids:
            for uid, un, fn in all_(conn, f"SELECT user_id, username, first_name FROM users WHERE user_id IN ({','.join('?' * len(uids))})", tuple(uids)):
                names[uid] = (f"@{un}" if un else fn) or str(uid)
    # сеть — вне базы
    panda, perr = None, None
    hit = _cache.get(eid)
    if hit and time.time() - hit[0] < 60 and not fresh:
        panda = hit[1]
    elif ev["ext"]:
        try:
            panda = _panda(ev["ext"])
            _cache[eid] = (time.time(), panda)
        except Exception as ex:
            perr = str(ex)[:200]
    fon = (fonodds._disc.get("found") or {}).get(eid)
    fon = {"fid": fon.get("fid"), "t1": fon.get("t1"), "t2": fon.get("t2"), "swap": bool(fon.get("swap"))} if fon else None
    for b in bets:
        b["user"] = names.get(b["user_id"], str(b["user_id"]))
        b["expect"] = _expect(b["kind"], b, ev, panda)
        b["mismatch"] = bool(b["expect"] and b["status"] in RESULTS and b["expect"] != b["status"])
    return {"event": ev, "fonbet": fon, "maps": maps, "panda": panda, "panda_error": perr, "bets": bets,
            "check": dict(zip(("at", "status", "fixed", "note"), check)) if check else None}


@router.post("/fix")
def fix(request: Request, body: dict = Body(...)):
    """Пересчитать ставку в пользу игрока: result = won | refund. Доплачивается разница с уже выплаченным."""
    admin = _admin(request)
    kind, bid, result = str(body.get("kind") or ""), int(body.get("id") or 0), str(body.get("result") or "")
    if kind not in KINDS or result not in ("won", "refund"):
        raise HTTPException(400, "Можно засчитать выигрыш или вернуть ставку")
    tbl, ref, title = KINDS[kind]
    with db() as conn:
        r = one(conn, f"SELECT user_id, event_id, label, amount, odds, status, payout FROM {tbl} WHERE id=?", (bid,))
    if not r:
        raise HTTPException(404, "Ставка не найдена")
    uid, eid, label, amount, odds, status, payout = r
    if status == "pending":
        raise HTTPException(400, "Ставка ещё не рассчитана")
    if status in ("cashed",):
        raise HTTPException(400, "Ставка выкуплена — пересчёт не нужен")
    new_pay = core.pay(amount, odds) if result == "won" else amount
    delta = new_pay - int(payout or 0)
    if status == result or delta <= 0:
        raise HTTPException(400, "Это не в пользу игрока. Списать ошибочно выплаченное — через «Списать баллы»")
    with user_lock(int(uid)), db() as conn:
        ev = one(conn, "SELECT title FROM events WHERE id=?", (eid,))
        cur = conn.execute(f"UPDATE {tbl} SET status=?, payout=?, settled_at=? WHERE id=? AND status=?", (result, new_pay, now_iso(), bid, status))
        if core.changed(cur, conn) != 1:
            raise HTTPException(409, "Ставку только что изменили — обнови разбор")
        core.adjust(conn, uid, delta, "win" if result == "won" else "refund",
                    f"Пересчёт ставки ({RESULTS[result]}, админ): {(ev or [''])[0]} — {label}", ref=f"{ref}:{bid}")
        core.notify_many(conn, [(int(uid), f"🛠 <b>Ставка пересчитана</b>\n{(ev or [''])[0]}\n{label} · кф {odds:.2f}\n"
                                           f"Итог исправлен: <b>{RESULTS[result]}</b>, <b>+{money(delta)} PTS</b> на балансе")])
    log.info("betcheck: админ %s пересчитал %s #%s: %s → %s (+%s)", admin, kind, bid, status, result, delta)
    return {"ok": True, "message": f"Готово: {RESULTS[result]}, игроку +{money(delta)} PTS", "delta": delta}
