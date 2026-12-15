"""
extras/resched.py — перенос времени матчей Dota 2 / CS2 (PandaScore / Fonbet) и повторное открытие приёма ставок.

Проблема: лента (extras/feed.py) создаёт матч со временем начала из PandaScore и потом время не обновляет. Киберспорт
часто сдвигается (затянулся прошлый матч, задержка турнира) — в старое время матч закрывался, хотя игра ещё через час.

Что делает модуль (раз в минуту из extras/wave1.tick, сеть не трогает — только кеши):
  * новое время берёт из последнего списка «предстоящих» PandaScore (хук в feed.panda_matches, без лишних запросов)
    и из прематч-линии Fonbet (esmarkets._pairs, время startTime); если оба в будущем — берём более раннее (безопаснее);
  * открытый матч: время начала переносится (вперёд или назад) — закроется в новое время как обычно (feed.close_started);
  * матч, закрытый автоматически по старому времени: если новый старт больше чем через REOPEN_MIN минут и матч точно
    не идёт — приём ставок открывается снова. «Точно не идёт» = PandaScore считает его предстоящим или Fonbet даёт время
    в будущем, И матч не пропал из свежего списка предстоящих PandaScore, И Fonbet не ведёт его в live, И нет live-данных
    Steam / CS2 live, И на матч нет live-ставок;
  * матч, закрытый админом вручную (закрыт, а время начала ещё не наступило), не трогаем никогда;
  * не больше MAX_REOPENS повторных открытий на матч; рассчитанные матчи не трогаем.
Сделанные до закрытия ставки остаются как есть. Журнал — таблица event_resched.
"""
import logging
import os
import threading
import time
from datetime import datetime, timedelta, timezone

from . import core
from .core import all_, db, now_iso, one

log = logging.getLogger("mspbets.resched")

ENABLED = os.getenv("RESCHED_ENABLED", "1") != "0"
REOPEN_MIN = max(2, int(os.getenv("RESCHED_REOPEN_MIN", "5")))     # открываем, только если до нового старта > 5 мин
MIN_SHIFT = 3 * 60          # сдвиг меньше 3 минут — шум, не трогаем
MAX_REOPENS = 3             # защита от «качелей»
LOOKBACK_H = 12             # закрытые матчи, начавшиеся (по старому времени) не раньше 12 ч назад
PANDA_FRESH = 45 * 60       # список PandaScore из синхронизации ленты (раз в 20 мин) считаем свежим 45 мин
FON_FRESH = 30 * 60         # прематч-линия Fonbet (раз в 12 мин) — 30 мин
EVERY = 60                  # не чаще раза в минуту
ISO = "%Y-%m-%dT%H:%M:%S+00:00"

SCHEMA = [
    """CREATE TABLE IF NOT EXISTS event_resched (
        event_id INTEGER PRIMARY KEY, orig_start TEXT, last_start TEXT, moves INTEGER NOT NULL DEFAULT 0,
        reopens INTEGER NOT NULL DEFAULT 0, manual INTEGER NOT NULL DEFAULT 0, src TEXT, updated_at TEXT)""",
]

_panda = {}                 # ext_id «ps:<игра>:<id>» → (новое время начала, когда увидели)
_lists = {}                 # игра → когда пришёл последний список предстоящих (матча в нём нет — он уже идёт / завершён)
_lock = threading.Lock()
_last = {"t": 0.0, "moved": 0, "reopened": 0}


def seen(game, items):
    """Хук extras/feed.panda_matches: список предстоящих матчей PandaScore [{id, start}] — запоминаем время начала."""
    try:
        t = time.time()
        with _lock:
            _lists[game] = t
            for p in items or []:
                if p.get("id") and p.get("start"):
                    _panda[p["id"]] = (p["start"], t)
            for k in [k for k, (_, ts) in _panda.items() if t - ts > 6 * 3600]:
                del _panda[k]
    except Exception as e:      # хук не должен ломать синхронизацию ленты
        log.warning("resched seen: %s", e)


def _fon_start(eid, now):
    """(время начала по Fonbet, матч в live у Fonbet) из прематч-линии esmarkets; (None, False) — нет пары / линия старая."""
    try:
        from . import esmarkets
        with esmarkets._lock:
            fresh = esmarkets._pre["ok_t"] and now - esmarkets._pre["ok_t"] < FON_FRESH
            p = esmarkets._pairs.get(eid)
        if not p:
            return None, False
        m = p["m"]
        st = m.get("start")
        if not fresh or not st:
            return None, bool(m.get("live"))
        st = float(st)
        if st > 1e12:            # миллисекунды
            st /= 1000
        return datetime.fromtimestamp(st, timezone.utc), bool(m.get("live"))
    except Exception:
        return None, False


def _live_now(eid, now):
    """Есть ли признаки, что матч уже идёт: live-данные Steam (Dota 2 Live) или матч в CS2 live."""
    try:
        from . import cslive, dotalive
        if eid in (cslive._state.get("games") or {}):
            return True
        t = dotalive._seen.get(eid)
        if t and now - t < 3 * 3600:
            return True
    except Exception:
        pass
    return False


def _has_live_bets(conn, eid):
    for tbl, extra in (("cs_live_bets", ""), ("dota_live_bets", ""), ("esm_bets", " AND phase='live'")):
        if one(conn, "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (tbl,)) and \
                one(conn, f"SELECT 1 FROM {tbl} WHERE event_id=?{extra} LIMIT 1", (eid,)):
            return True
    return False


def plan(ev, panda_start, fon_start, fon_live, live_now, now_dt):
    """Решение по одному матчу → (новое время | None, открыть ли снова, источник, причина отказа).
    ev: {status, starts_at (datetime), manual, reopens}."""
    if ev["manual"]:
        return None, False, None, "закрыт админом"
    cands = []
    if panda_start and panda_start > now_dt:
        cands.append((panda_start, "pandascore"))
    if fon_start and fon_start > now_dt and not fon_live:
        cands.append((fon_start, "fonbet"))
    if not cands:
        return None, False, None, "нового времени нет"
    new, src = min(cands)
    if abs((new - ev["starts_at"]).total_seconds()) < MIN_SHIFT:
        return None, False, None, "время не изменилось"
    if ev["status"] == "open":
        return new, False, src, None
    # закрыт автоматически по старому времени — открываем снова только если матч точно не идёт
    if fon_live or live_now:
        return None, False, None, "матч уже идёт"
    if ev["reopens"] >= MAX_REOPENS:
        return None, False, None, "слишком много переносов"
    if (new - now_dt).total_seconds() <= REOPEN_MIN * 60:
        return None, False, None, "до нового старта меньше 5 мин"
    return new, True, src, None


def tick(force=False):
    """Перенести время / открыть снова. → число изменённых матчей."""
    if not ENABLED:
        return 0
    now = time.time()
    if not force and now - _last["t"] < EVERY:
        return 0
    _last["t"] = now
    now_dt = datetime.now(timezone.utc)
    lo = (now_dt - timedelta(hours=LOOKBACK_H)).strftime(ISO)
    with db() as conn:
        rows = all_(conn, """SELECT e.id, e.title, e.status, e.starts_at, f.ext_id, r.manual, r.reopens, r.orig_start
                             FROM events e JOIN feed_events f ON f.event_id=e.id LEFT JOIN event_resched r ON r.event_id=e.id
                             WHERE e.sport IN ('Dota 2', 'CS2') AND e.status IN ('open', 'closed') AND e.starts_at>=?
                               AND f.ext_id LIKE 'ps:%'""", (lo,))
    with _lock:
        panda = {k: v for k, v in _panda.items() if now - v[1] < PANDA_FRESH}
        lists = {g: t for g, t in _lists.items() if now - t < PANDA_FRESH}
    changes, manual = [], []
    for eid, title, status, starts, ext, man, reopens, orig in rows:
        try:
            st = datetime.fromisoformat(starts)
        except (TypeError, ValueError):
            continue
        if status == "closed" and st > now_dt + timedelta(seconds=60) and not man:
            manual.append((eid, starts))            # закрыт, а время ещё не наступило — это закрыл админ
            continue
        game = str(ext).split(":")[1] if str(ext).count(":") >= 2 else ""
        if game in lists and (ext not in panda or panda[ext][1] < lists[game]):
            continue                                # в свежем списке предстоящих PandaScore матча нет — уже идёт / завершён
        ps = (panda.get(ext) or (None,))[0]
        fs, fl = _fon_start(eid, now)
        if not ps and not fs:
            continue
        ev = {"status": status, "starts_at": st, "manual": bool(man), "reopens": int(reopens or 0)}
        new, reopen, src, why = plan(ev, ps, fs, fl, _live_now(eid, now), now_dt)
        if new:
            changes.append((eid, title, status, starts, orig, new, reopen, src))
    moved = reopened = 0
    if manual or changes:
        with db() as conn:
            for eid, starts in manual:
                conn.execute("""INSERT INTO event_resched (event_id, orig_start, last_start, manual, updated_at) VALUES (?,?,?,1,?)
                                ON CONFLICT(event_id) DO UPDATE SET manual=1, updated_at=excluded.updated_at""", (eid, starts, starts, now_iso()))
            for eid, title, status, starts, orig, new, reopen, src in changes:
                if reopen and _has_live_bets(conn, eid):
                    continue
                new_s = new.strftime(ISO)
                if reopen:
                    cur = conn.execute("UPDATE events SET starts_at=?, status='open' WHERE id=? AND status='closed' AND starts_at=?", (new_s, eid, starts))
                else:
                    cur = conn.execute("UPDATE events SET starts_at=? WHERE id=? AND status='open' AND starts_at=?", (new_s, eid, starts))
                if core.changed(cur, conn) != 1:
                    continue                          # админ / лента успели поменять матч — в следующий раз
                conn.execute("UPDATE feed_events SET starts_at=?, updated_at=? WHERE event_id=?", (new_s, now_iso(), eid))
                conn.execute("""INSERT INTO event_resched (event_id, orig_start, last_start, moves, reopens, src, updated_at) VALUES (?,?,?,1,?,?,?)
                                ON CONFLICT(event_id) DO UPDATE SET last_start=excluded.last_start, moves=moves+1,
                                    reopens=reopens+excluded.reopens, src=excluded.src, updated_at=excluded.updated_at""",
                             (eid, orig or starts, new_s, 1 if reopen else 0, src, now_iso()))
                moved += 1
                reopened += 1 if reopen else 0
                log.info("resched: %s — %s → %s (%s)%s", title, starts, new_s, src, " — приём ставок открыт снова" if reopen else "")
    if moved:
        _invalidate()
    _last.update(moved=moved, reopened=reopened)
    return moved


def _invalidate():
    """Сбросить кеши ленты, чтобы новое время / открытый матч сразу появились у игроков."""
    try:
        import app
        app.invalidate_events()
    except Exception:
        pass
    try:
        from . import esmarkets
        esmarkets._vcache.clear()
    except Exception:
        pass


def _reset_for_tests():
    _panda.clear()
    _lists.clear()
    _last.update(t=0.0, moved=0, reopened=0)
