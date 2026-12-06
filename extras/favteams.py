"""
extras/favteams.py — ⭐ «Мои команды»: любимые клубы и киберспортивные команды.

  * Игрок отмечает команды звёздочкой прямо в карточке матча или находит их поиском.
  * В ленте — фильтр «⭐ Мои»: только матчи любимых команд.
  * За ~час до начала матча любимой команды бот присылает уведомление с кэфами и ссылкой на матч
    (t.me/<бот>?startapp=ev_<id> — приложение откроется сразу на этом матче). Несколько матчей —
    одним сообщением. Уведомления можно выключить отдельно от остальных.
  * Команды берутся из названий матчей «Хозяева — Гости» (как их пишет автозагрузка extras/feed.py) —
    старые таблицы не меняются, только новые fav_*.
"""
import html
import re
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Body, HTTPException, Request

from . import core
from .core import all_, auth, db, now_iso, one

router = APIRouter(prefix="/api/v2/fav")

MAX_TEAMS = 30
LEAD_MIN = 65            # уведомляем о матчах, которые начнутся в ближайшие 65 минут
MSK = timezone(timedelta(hours=3))
SCHEMA = [
    """CREATE TABLE IF NOT EXISTS fav_teams (
        user_id INTEGER NOT NULL, key TEXT NOT NULL, team TEXT NOT NULL, sport TEXT, created_at TEXT NOT NULL,
        PRIMARY KEY (user_id, key))""",
    "CREATE INDEX IF NOT EXISTS idx_fav_key ON fav_teams(key)",
    "CREATE TABLE IF NOT EXISTS fav_prefs (user_id INTEGER PRIMARY KEY, notify INTEGER NOT NULL DEFAULT 1)",
    """CREATE TABLE IF NOT EXISTS fav_sent (user_id INTEGER NOT NULL, event_id INTEGER NOT NULL, created_at TEXT NOT NULL,
        PRIMARY KEY (user_id, event_id))""",
]
_SPLIT = re.compile(r"\s+[—–-]\s+")


def key_of(name):
    """Ключ команды: без регистра, лишних пробелов и «ё»."""
    return re.sub(r"\s+", " ", str(name or "")).strip().lower().replace("ё", "е")


def teams_of(title):
    p = _SPLIT.split(str(title or ""))
    return [x.strip() for x in p] if len(p) == 2 and all(x.strip() for x in p) else []


def _iso(dt):
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S+00:00")


def _parse(s):
    try:
        d = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except Exception:
        return None


def _upcoming(conn, keys, days=3, limit=40):
    """Открытые матчи ближайших дней, где играет хотя бы одна команда из keys."""
    if not keys:
        return []
    now = datetime.now(timezone.utc)
    rows = all_(conn, "SELECT id, sport, title, starts_at, odds_1, odds_x, odds_2 FROM events WHERE status='open' "
                      "AND starts_at>? AND starts_at<? ORDER BY starts_at LIMIT 2000", (_iso(now), _iso(now + timedelta(days=days))))
    out = []
    for eid, sport, title, at, o1, ox, o2 in rows:
        t = teams_of(title)
        hit = [x for x in t if key_of(x) in keys]
        if hit:
            out.append({"id": eid, "sport": sport, "title": title, "starts_at": at, "odds_1": o1, "odds_x": ox, "odds_2": o2,
                        "teams": t, "fav": hit})
        if len(out) >= limit:
            break
    return out


def _state(conn, uid):
    teams = [{"key": k, "team": t, "sport": s} for k, t, s in
             all_(conn, "SELECT key, team, sport FROM fav_teams WHERE user_id=? ORDER BY created_at", (uid,))]
    pref = one(conn, "SELECT notify FROM fav_prefs WHERE user_id=?", (uid,))
    keys = {t["key"] for t in teams}
    return {"teams": teams, "keys": sorted(keys), "notify": bool(pref[0]) if pref else True, "max": MAX_TEAMS,
            "upcoming": _upcoming(conn, keys), "bot": core.ctx.bot_username or "mspbetsbot"}


@router.get("")
def get_state(request: Request):
    uid = int(auth(request)["id"])
    with db() as conn:
        return _state(conn, uid)


@router.get("/search")
def search(request: Request, q: str = ""):
    """Поиск команд по матчам за последние 60 дней и ближайшие дни."""
    auth(request)
    q = key_of(q)
    if len(q) < 2:
        return {"items": []}
    since = _iso(datetime.now(timezone.utc) - timedelta(days=60))
    with db() as conn:
        # LOWER() в SQLite не понимает кириллицу — фильтруем в Python
        rows = all_(conn, "SELECT sport, title FROM events WHERE starts_at>? OR status='open' ORDER BY id DESC LIMIT 5000", (since,))
    seen, items = set(), []
    for sport, title in rows:
        for t in teams_of(title):
            k = key_of(t)
            if q in k and k not in seen:
                seen.add(k)
                items.append({"key": k, "team": t, "sport": sport})
    items.sort(key=lambda x: (not x["key"].startswith(q), len(x["team"])))
    return {"items": items[:30]}


@router.post("/toggle")
def toggle(request: Request, body: dict = Body(...)):
    uid = int(auth(request)["id"])
    team = re.sub(r"\s+", " ", str(body.get("team") or "")).strip()[:80]
    sport = str(body.get("sport") or "")[:40] or None
    k = key_of(team)
    if not k:
        raise HTTPException(400, "Не указана команда")
    with db() as conn:
        has = one(conn, "SELECT 1 FROM fav_teams WHERE user_id=? AND key=?", (uid, k))
        if has:
            conn.execute("DELETE FROM fav_teams WHERE user_id=? AND key=?", (uid, k))
        else:
            n = one(conn, "SELECT COUNT(*) FROM fav_teams WHERE user_id=?", (uid,))[0]
            if n >= MAX_TEAMS:
                raise HTTPException(400, f"Не больше {MAX_TEAMS} команд — убери какую-нибудь")
            conn.execute("INSERT INTO fav_teams (user_id, key, team, sport, created_at) VALUES (?,?,?,?,?)", (uid, k, team, sport, now_iso()))
    with db() as conn:  # чтение — уже после записи, чтобы не держать транзакцию
        st = _state(conn, uid)
    return {"ok": True, "on": not has, "team": team, "state": st}


@router.post("/notify")
def set_notify(request: Request, body: dict = Body(...)):
    uid = int(auth(request)["id"])
    on = 1 if body.get("on") else 0
    with db() as conn:
        conn.execute("INSERT INTO fav_prefs (user_id, notify) VALUES (?,?) ON CONFLICT(user_id) DO UPDATE SET notify=excluded.notify", (uid, on))
    return {"ok": True, "notify": bool(on)}


def _odds(o1, ox, o2):
    f = lambda v: f"{float(v):.2f}"  # noqa: E731
    return f"П1 <b>{f(o1)}</b>" + (f" · X <b>{f(ox)}</b>" if ox else "") + f" · П2 <b>{f(o2)}</b>"


def notify_due():
    """Фоновая сверка (раз в минуту): уведомить о матчах любимых команд, которые скоро начнутся.
    Сначала чтения, потом одна короткая запись (отметки «отправлено»)."""
    if not core.ctx.bot:
        return 0
    now = datetime.now(timezone.utc)
    with db() as conn:
        if not one(conn, "SELECT 1 FROM fav_teams LIMIT 1"):
            return 0
        evs = all_(conn, "SELECT id, sport, title, starts_at, odds_1, odds_x, odds_2 FROM events WHERE status='open' "
                         "AND starts_at>? AND starts_at<=? ORDER BY starts_at", (_iso(now), _iso(now + timedelta(minutes=LEAD_MIN))))
        if not evs:
            return 0
        by_key = {}
        for eid, sport, title, at, o1, ox, o2 in evs:
            for t in teams_of(title):
                by_key.setdefault(key_of(t), []).append(eid)
        if not by_key:
            return 0
        keys = list(by_key)
        marks = ",".join("?" * len(keys))
        fans = all_(conn, f"SELECT user_id, key FROM fav_teams WHERE key IN ({marks})", keys)
        off = {r[0] for r in all_(conn, "SELECT user_id FROM fav_prefs WHERE notify=0")}
        ids = list({e for es in by_key.values() for e in es})
        sent = {(u, e) for u, e in all_(conn, f"SELECT user_id, event_id FROM fav_sent WHERE event_id IN ({','.join('?' * len(ids))})", ids)}
        todo = {}
        for uid, k in fans:
            if uid in off:
                continue
            for eid in by_key.get(k, []):
                if (uid, eid) not in sent:
                    todo.setdefault(uid, set()).add(eid)
        if not todo:
            return 0
        ev = {r[0]: r for r in evs}
        bot = core.ctx.bot_username or "mspbetsbot"
        notes, marks_rows = [], []
        for uid, eids in todo.items():
            parts = []
            for eid in sorted(eids, key=lambda e: ev[e][3]):
                _, sport, title, at, o1, ox, o2 = ev[eid]
                d = _parse(at)
                when = d.astimezone(MSK).strftime("%H:%M") if d else ""
                parts.append(f"⚔️ <b>{html.escape(title)}</b>\n🕒 {when} МСК · {html.escape(sport)}\n{_odds(o1, ox, o2)}\n"
                             f"👉 <a href='https://t.me/{bot}?startapp=ev_{eid}'>Поставить на матч</a>")
                marks_rows.append((uid, eid, now_iso()))
            head = "⭐ <b>Скоро играет твоя команда!</b>" if len(parts) == 1 else f"⭐ <b>Скоро играют твои команды ({len(parts)})</b>"
            notes.append((uid, head + "\n\n" + "\n\n".join(parts) + "\n\n<i>Настроить: Матчи → ⭐ Мои команды</i>"))
        # ---- запись ----
        for r in marks_rows:
            conn.execute("INSERT OR IGNORE INTO fav_sent (user_id, event_id, created_at) VALUES (?,?,?)", r)
        conn.execute("DELETE FROM fav_sent WHERE created_at<?", (_iso(now - timedelta(days=7)),))
        core.notify_many(conn, notes)
    return len(notes)
