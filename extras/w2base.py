"""
extras/w2base.py — общее для «второй волны» (MSP 4.0): неделя по Москве, разовые награды, список игр.

  * неделя начинается в понедельник 00:00 по Москве (UTC+3), ключ вида «2026-W48»;
  * w2_claims — журнал полученных наград (PRIMARY KEY не даёт забрать одну награду дважды
    даже при двойном клике или двух параллельных запросах);
  * GAMES — игры, у которых есть раунды в game_rounds (мастерство, урон боссу, карты).
"""
from datetime import datetime, timedelta, timezone

from .core import now_iso

MSK = timezone(timedelta(hours=3))

SCHEMA = [
    """CREATE TABLE IF NOT EXISTS w2_claims (
        user_id INTEGER NOT NULL, key TEXT NOT NULL, created_at TEXT NOT NULL, PRIMARY KEY (user_id, key))""",
]

# ключ игры в game_rounds → (название, эмодзи). plinko / keno / penalty — удалённые игры (extras/removed.py):
# остаются только для подписей старых раундов и незабранных наград «Мастерства».
GAMES = {
    "tower": ("Башня", "🗼"), "mines": ("Мины", "💣"), "plinko": ("Plinko", "🔻"), "dice": ("Dice", "🎲"),
    "wheel": ("Колесо", "🎡"), "coin": ("Монетка", "🪙"), "keno": ("Кено", "❄️"), "gifts": ("Подарки", "🎁"),
    "hilo": ("Хай-Лоу", "🃏"), "blackjack": ("Блэкджек", "♠️"), "roulette": ("Рулетка", "🎯"), "crash": ("Краш", "🚀"),
    "chess": ("Шахматы", "♟️"), "case": ("Кейсы", "📦"),
    "penalty": ("Пенальти", "⚽"), "vfoot": ("Виртуальный футбол", "📺"),
}


def msk_now():
    return datetime.now(MSK)


def parse(iso):
    """ISO-строка из журнала → datetime с часовым поясом (UTC, если пояс не указан)."""
    try:
        d = datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
    except Exception:
        return datetime.now(timezone.utc)
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def week_key(dt=None):
    d = (dt or datetime.now(timezone.utc)).astimezone(MSK)
    y, w, _ = d.isocalendar()
    return f"{y}-W{w:02d}"


def week_num(dt=None):
    d = (dt or datetime.now(timezone.utc)).astimezone(MSK)
    return d.isocalendar()[1]


def week_bounds(dt=None):
    """(начало, конец) текущей недели по Москве, в UTC."""
    d = (dt or datetime.now(timezone.utc)).astimezone(MSK)
    start = (d - timedelta(days=d.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)
    return start.astimezone(timezone.utc), (start + timedelta(days=7)).astimezone(timezone.utc)


def prev_week_key(dt=None):
    return week_key((dt or datetime.now(timezone.utc)) - timedelta(days=7))


def msk_day(dt=None):
    return (dt or datetime.now(timezone.utc)).astimezone(MSK).strftime("%Y-%m-%d")


def claim(conn, uid, key):
    """Отметить награду полученной. True — впервые, False — уже была."""
    cur = conn.execute("INSERT OR IGNORE INTO w2_claims (user_id, key, created_at) VALUES (?,?,?)", (uid, key, now_iso()))
    rc = getattr(cur, "rowcount", -1)
    if rc is None or rc < 0:
        rc = conn.execute("SELECT changes()").fetchone()[0]
    return rc == 1


def claimed_keys(conn, uid, prefix):
    rows = conn.execute("SELECT key FROM w2_claims WHERE user_id=? AND key LIKE ?", (uid, prefix + "%")).fetchall()
    return {r[0] for r in rows}
