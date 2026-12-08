"""
extras/broadcast.py — 📣 рассылка всем игрокам (команда /broadcast и «Рассылка» в админке).

Как пользоваться (только админ):
  * /broadcast Текст                  — текстовое сообщение (HTML, как раньше);
  * ответить /broadcast на любое своё сообщение боту (видео, фото, гифка, файл, текст) — разослать его копию;
  * видео / фото с подписью «/broadcast Текст» — разослать это видео с подписью «Текст».
  Бот сначала присылает предпросмотр и кнопку «✅ Отправить N игрокам» — случайно разослать не получится.
  /broadcast_stop — остановить текущую рассылку.

Почему сервер не ляжет:
  * файл не идёт через наш сервер: Telegram хранит видео у себя, бот шлёт copyMessage — маленький запрос;
  * рассылка идёт фоновой задачей, обработчик команды сразу отвечает (Telegram не повторит команду — нет дублей);
  * ~25 сообщений в секунду (лимит Telegram — 30), на «подождите N секунд» (429) бот ждёт и отправляет снова;
  * прогресс (курсор по user_id) пишется в базу короткими записями: после перезапуска / деплоя Render рассылка
    продолжается с того же места. Чтобы два экземпляра не слали одновременно — «аренда» (owner + heartbeat).
"""
import asyncio
import html
import logging
import secrets
import time

from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError, TelegramRetryAfter
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from . import core
from .core import all_, db, money, now_iso, one

log = logging.getLogger("mspbets.broadcast")

RATE = 25                 # сообщений в секунду
SAVE_EVERY = 25           # сохранять прогресс каждые N отправок
BATCH = 200               # игроков за одно чтение из базы
STALE_SEC = 90            # без heartbeat столько секунд — рассылку подхватывает другой экземпляр
PENDING_TTL = 30 * 60     # предпросмотр действует 30 минут
PROGRESS_SEC = 15         # как часто обновлять сообщение с прогрессом

SCHEMA = [
    """CREATE TABLE IF NOT EXISTS bc_jobs (
        id INTEGER PRIMARY KEY AUTOINCREMENT, token TEXT, admin_id INTEGER NOT NULL, kind TEXT NOT NULL,
        from_chat INTEGER, message_id INTEGER, text TEXT, status TEXT NOT NULL,
        total INTEGER NOT NULL DEFAULT 0, sent INTEGER NOT NULL DEFAULT 0, failed INTEGER NOT NULL DEFAULT 0,
        blocked INTEGER NOT NULL DEFAULT 0, cursor INTEGER NOT NULL DEFAULT 0, owner TEXT, heartbeat REAL NOT NULL DEFAULT 0,
        status_msg INTEGER, created_ts REAL NOT NULL DEFAULT 0, created_at TEXT, finished_at TEXT)""",
    "CREATE INDEX IF NOT EXISTS idx_bc_status ON bc_jobs(status)",
]
COLS = ("id, token, admin_id, kind, from_chat, message_id, text, status, total, sent, failed, blocked, cursor, owner, "
        "heartbeat, status_msg, created_ts")
KEYS = [c.strip() for c in COLS.split(",")]
_ME = secrets.token_hex(6)        # этот экземпляр сервера
_running = {}                     # id рассылки → asyncio.Task (в этом экземпляре)


def init():
    with db() as conn:
        for s in SCHEMA:
            conn.execute(s)


def _job(conn, jid):
    r = one(conn, f"SELECT {COLS} FROM bc_jobs WHERE id=?", (jid,))
    return dict(zip(KEYS, r)) if r else None


def _active(conn):
    r = one(conn, f"SELECT {COLS} FROM bc_jobs WHERE status='running' ORDER BY id LIMIT 1")
    return dict(zip(KEYS, r)) if r else None


def _create(admin_id, kind, from_chat, message_id, text, status):
    token = secrets.token_hex(8)
    with db() as conn:
        total = one(conn, "SELECT COUNT(*) FROM users")[0]
        conn.execute("INSERT INTO bc_jobs (token, admin_id, kind, from_chat, message_id, text, status, total, owner, heartbeat, created_ts, created_at) "
                     "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                     (token, admin_id, kind, from_chat, message_id, text, status, total,
                      _ME if status == "running" else None, time.time(), time.time(), now_iso()))
        return _job(conn, one(conn, "SELECT id FROM bc_jobs WHERE token=?", (token,))[0])


def _is_admin(uid):
    return int(uid) in core.ctx.admin_ids


def _kb(jid, total):
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text=f"✅ Отправить {money(total)} игрокам", callback_data=f"bc:go:{jid}"),
        InlineKeyboardButton(text="✖ Отмена", callback_data=f"bc:no:{jid}"),
    ]])


async def _deliver(job, chat_id):
    """Одна отправка: копия сообщения или текст."""
    bot = core.ctx.bot
    if job["kind"] == "copy":
        kw = {"caption": job["text"], "parse_mode": "HTML"} if job["text"] is not None else {}
        await bot.copy_message(chat_id=chat_id, from_chat_id=job["from_chat"], message_id=job["message_id"], **kw)
    else:
        await bot.send_message(chat_id=chat_id, text=job["text"], parse_mode="HTML")


async def _send_one(job, uid, hb):
    """'ok' / 'blocked' / 'fail'. На 429 ждёт и повторяет (heartbeat не даёт другому экземпляру перехватить)."""
    for attempt in range(5):
        try:
            await _deliver(job, uid)
            return "ok"
        except TelegramRetryAfter as e:
            await hb()
            await asyncio.sleep(float(e.retry_after) + 0.5)
        except TelegramForbiddenError:
            return "blocked"          # игрок заблокировал бота / удалил аккаунт
        except TelegramBadRequest as e:
            if "chat not found" in str(e).lower() or "user is deactivated" in str(e).lower():
                return "blocked"
            return "fail"
        except asyncio.CancelledError:
            raise
        except Exception:
            await asyncio.sleep(1.5 * (attempt + 1))  # сеть моргнула
    return "fail"


def _save(jid, st):
    with db() as conn:
        cur = conn.execute("UPDATE bc_jobs SET cursor=?, sent=?, failed=?, blocked=?, heartbeat=? WHERE id=? AND owner=? AND status='running'",
                           (st["cursor"], st["sent"], st["failed"], st["blocked"], time.time(), jid, _ME))
        return core.changed(cur, conn) == 1


def _batch(after):
    with db() as conn:
        return [r[0] for r in all_(conn, "SELECT user_id FROM users WHERE user_id>? ORDER BY user_id LIMIT ?", (after, BATCH))]


def _finish(jid, status):
    with db() as conn:
        cur = conn.execute("UPDATE bc_jobs SET status=?, finished_at=? WHERE id=? AND owner=? AND status='running'", (status, now_iso(), jid, _ME))
        ok = core.changed(cur, conn) == 1
        return ok, _job(conn, jid)


def _progress_text(j, st, head="📣 Рассылка идёт"):
    done = st["sent"] + st["failed"] + st["blocked"]
    pct = min(100, done * 100 // max(1, j["total"]))
    bar = "▰" * (pct // 10) + "▱" * (10 - pct // 10)
    return (f"{head} #{j['id']}\n{bar} {pct}%\n"
            f"✅ Доставлено: {money(st['sent'])}\n🚫 Заблокировали бота: {money(st['blocked'])}\n⚠️ Ошибок: {money(st['failed'])}\n"
            f"Всего игроков: {money(j['total'])}")


async def _edit_status(j, text):
    if not j.get("status_msg"):
        return
    try:
        await core.ctx.bot.edit_message_text(chat_id=j["admin_id"], message_id=j["status_msg"], text=text)
    except Exception:
        pass  # «сообщение не изменилось» и т. п.


async def _run(jid):
    """Фоновая рассылка. Владелец (owner=_ME) уже назначен."""
    j = await asyncio.to_thread(lambda: _job_safe(jid))
    if not j:
        return
    st = {k: int(j[k]) for k in ("cursor", "sent", "failed", "blocked")}
    gap = 1.0 / RATE
    unsaved, last_prog = 0, time.monotonic()

    async def hb():
        return await asyncio.to_thread(_save, jid, dict(st))

    try:
        while True:
            uids = await asyncio.to_thread(_batch, st["cursor"])
            if not uids:
                break
            for uid in uids:
                t0 = time.monotonic()
                res = await _send_one(j, uid, hb)
                st["sent" if res == "ok" else res if res == "blocked" else "failed"] += 1
                st["cursor"] = uid
                unsaved += 1
                if unsaved >= SAVE_EVERY:
                    unsaved = 0
                    if not await hb():
                        await _stopped(jid, st)
                        return
                if time.monotonic() - last_prog >= PROGRESS_SEC:
                    last_prog = time.monotonic()
                    await _edit_status(j, _progress_text(j, st))
                await asyncio.sleep(max(0.0, gap - (time.monotonic() - t0)))
        if not await hb():
            await _stopped(jid, st)
            return
        ok, _ = await asyncio.to_thread(_finish, jid, "done")
        if ok:
            text = _progress_text(j, st, "✅ Рассылка завершена")
            await _edit_status(j, text)
            await _notify_admin(j["admin_id"], text)
    except asyncio.CancelledError:
        try:
            _save(jid, st)  # сервер останавливается — сохраняем место, другой экземпляр продолжит
        except Exception:
            pass
        raise
    except Exception as e:
        log.exception("broadcast #%s: %s", jid, e)
        try:
            await asyncio.to_thread(_save, jid, st)
        except Exception:
            pass
    finally:
        _running.pop(jid, None)


def _job_safe(jid):
    with db() as conn:
        return _job(conn, jid)


async def _stopped(jid, st):
    j = await asyncio.to_thread(_job_safe, jid)
    if j and j["status"] == "stopped":
        text = _progress_text(j, st, "⏹ Рассылка остановлена")
        await _edit_status(j, text)
        await _notify_admin(j["admin_id"], text)


async def _notify_admin(uid, text):
    try:
        await core.ctx.bot.send_message(chat_id=uid, text=text)
    except Exception:
        pass


def _launch(jid):
    if jid not in _running:
        _running[jid] = asyncio.get_running_loop().create_task(_run(jid))


# ------------------------------------------------------------------ команды бота
HELP = ("📣 <b>Рассылка всем игрокам</b>\n\n"
        "• <code>/broadcast Текст</code> — текстовое сообщение;\n"
        "• ответь <code>/broadcast</code> на своё сообщение (видео, фото, гифку, текст) — разошлю его копию;\n"
        "• видео или фото с подписью <code>/broadcast Текст</code> — разошлю с этой подписью.\n\n"
        "Сначала пришлю предпросмотр с кнопкой «Отправить». <code>/broadcast_stop</code> — остановить рассылку.")


FANCY = {"bold", "italic", "underline", "strikethrough", "spoiler", "code", "pre", "text_link", "blockquote",
         "expandable_blockquote", "custom_emoji", "text_mention"}


def _src_text(m):
    """Текст команды в HTML. Как раньше: можно писать теги руками (<b>…</b>). Если текст оформлен
    кнопками Telegram (жирный, ссылка-текст…) — берём это оформление."""
    raw = m.text or m.caption or ""
    ents = m.entities or m.caption_entities or []
    return m.html_text if any(e.type in FANCY for e in ents) else raw


def _strip_cmd(s):
    """«/broadcast@bot  текст» → «текст» (в HTML-тексте команда стоит в начале)."""
    s = (s or "").lstrip()
    if s.startswith("/broadcast"):
        s = s[len("/broadcast"):]
        if s.startswith("@"):
            s = s.split(None, 1)[1] if len(s.split(None, 1)) > 1 else ""
    return s.strip()


async def cmd(message):
    if not message.from_user or not _is_admin(message.from_user.id):
        await message.answer("⛔ У вас нет доступа к этой команде.")
        return
    if message.chat.type != "private":
        await message.answer("Рассылку запускайте в личке с ботом.")
        return
    media = bool(message.video or message.photo or message.animation or message.document or message.audio or message.voice)
    rest = _strip_cmd(_src_text(message))
    src = message.reply_to_message
    if media:
        kind, from_chat, mid, text = "copy", message.chat.id, message.message_id, rest
    elif src:
        kind, from_chat, mid, text = "copy", src.chat.id, src.message_id, None
    elif rest:
        kind, from_chat, mid, text = "text", None, None, rest
    else:
        await message.answer(HELP)
        return
    busy = await asyncio.to_thread(lambda: _active_safe())
    if busy:
        await message.answer(f"⏳ Уже идёт рассылка #{busy['id']} ({money(busy['sent'])} из {money(busy['total'])}). "
                             f"Дождитесь окончания или остановите: /broadcast_stop")
        return
    j = await asyncio.to_thread(_create, message.from_user.id, kind, from_chat, mid, text, "pending")
    try:
        await message.answer("👀 <b>Предпросмотр</b> — так сообщение увидят игроки:")
        await _deliver(j, message.chat.id)
    except TelegramBadRequest as e:
        await asyncio.to_thread(_set_status, j["id"], "cancelled")
        await message.answer(f"❌ Telegram не принял сообщение: {html.escape(str(e))[:300]}\nПроверьте HTML-разметку.")
        return
    await message.answer(f"Отправить это сообщение всем игрокам ({money(j['total'])})?", reply_markup=_kb(j["id"], j["total"]))


def _active_safe():
    with db() as conn:
        return _active(conn)


def _set_status(jid, status):
    with db() as conn:
        conn.execute("UPDATE bc_jobs SET status=?, finished_at=? WHERE id=?", (status, now_iso(), jid))


def _confirm(jid, admin_id):
    """pending → running (если нет другой активной рассылки и предпросмотр не устарел)."""
    with db() as conn:
        j = _job(conn, jid)
        if not j or j["status"] != "pending":
            return None, "Эта рассылка уже запущена или отменена"
        if time.time() - float(j["created_ts"]) > PENDING_TTL:
            conn.execute("UPDATE bc_jobs SET status='cancelled' WHERE id=?", (jid,))
            return None, "Предпросмотр устарел — отправьте /broadcast ещё раз"
        busy = _active(conn)
        if busy:
            return None, f"Уже идёт рассылка #{busy['id']}"
        total = one(conn, "SELECT COUNT(*) FROM users")[0]
        cur = conn.execute("UPDATE bc_jobs SET status='running', owner=?, heartbeat=?, total=?, admin_id=? WHERE id=? AND status='pending'",
                           (_ME, time.time(), total, admin_id, jid))
        if core.changed(cur, conn) != 1:
            return None, "Эта рассылка уже запущена"
        return _job(conn, jid), None


def _set_status_msg(jid, mid):
    with db() as conn:
        conn.execute("UPDATE bc_jobs SET status_msg=? WHERE id=?", (mid, jid))


async def on_callback(cb):
    if not cb.from_user or not _is_admin(cb.from_user.id):
        await cb.answer("Только для админа", show_alert=True)
        return
    try:
        _, action, jid = cb.data.split(":")
        jid = int(jid)
    except Exception:
        await cb.answer()
        return
    if action == "no":
        await asyncio.to_thread(_cancel_pending, jid)
        await cb.answer("Отменено")
        try:
            await cb.message.edit_text("✖ Рассылка отменена")
        except Exception:
            pass
        return
    j, err = await asyncio.to_thread(_confirm, jid, cb.from_user.id)
    if err:
        await cb.answer(err, show_alert=True)
        return
    await cb.answer("Рассылка запущена")
    st = {"cursor": 0, "sent": 0, "failed": 0, "blocked": 0}
    try:
        await cb.message.edit_text(_progress_text(j, st))
        await asyncio.to_thread(_set_status_msg, jid, cb.message.message_id)
    except Exception:
        pass
    _launch(jid)


def _cancel_pending(jid):
    with db() as conn:
        conn.execute("UPDATE bc_jobs SET status='cancelled', finished_at=? WHERE id=? AND status='pending'", (now_iso(), jid))


async def cmd_stop(message):
    if not message.from_user or not _is_admin(message.from_user.id):
        await message.answer("⛔ У вас нет доступа к этой команде.")
        return

    def _stop():
        with db() as conn:
            j = _active(conn)
            if not j:
                return None
            conn.execute("UPDATE bc_jobs SET status='stopped', finished_at=? WHERE id=? AND status='running'", (now_iso(), j["id"]))
            return j

    j = await asyncio.to_thread(_stop)
    if not j:
        await message.answer("Сейчас рассылки нет.")
        return
    t = _running.get(j["id"])
    if not t:  # идёт в другом экземпляре (или зависла) — он сам остановится на следующем сохранении
        await message.answer(f"⏹ Рассылка #{j['id']} остановлена: {money(j['sent'])} из {money(j['total'])} доставлено.")
    else:
        await message.answer(f"⏹ Останавливаю рассылку #{j['id']}…")


# ------------------------------------------------------------------ админка (web)
async def start_web(admin_id, text):
    """«Рассылка» в админ-панели: текст сразу в работу (подтверждение уже было в диалоге)."""
    from fastapi import HTTPException
    if not core.ctx.bot:
        raise HTTPException(503, "Бот не настроен")
    busy = await asyncio.to_thread(_active_safe)
    if busy:
        raise HTTPException(400, f"Уже идёт рассылка #{busy['id']} — дождитесь окончания или /broadcast_stop в боте")
    j = {"kind": "text", "text": text}
    try:
        await _deliver(j, admin_id)  # проверка разметки: первое сообщение — самому админу
    except TelegramBadRequest as e:
        raise HTTPException(400, f"Telegram не принял текст: {str(e)[:200]}")
    except Exception:
        pass  # админ не писал боту — не страшно
    j = await asyncio.to_thread(_create, admin_id, "text", None, None, text, "running")
    try:
        m = await core.ctx.bot.send_message(chat_id=admin_id, text=_progress_text(j, {"sent": 0, "failed": 0, "blocked": 0}))
        await asyncio.to_thread(_set_status_msg, j["id"], m.message_id)
        j["status_msg"] = m.message_id
    except Exception:
        pass
    _launch(j["id"])
    return {"ok": True, "message": f"Рассылка запущена: {money(j['total'])} игроков. Прогресс и отчёт — в боте"}


# ------------------------------------------------------------------ подхват после перезапуска
def _claim_stale():
    with db() as conn:
        out = []
        for (jid,) in all_(conn, "SELECT id FROM bc_jobs WHERE status='running' AND heartbeat<?", (time.time() - STALE_SEC,)):
            cur = conn.execute("UPDATE bc_jobs SET owner=?, heartbeat=? WHERE id=? AND status='running' AND heartbeat<?",
                               (_ME, time.time(), jid, time.time() - STALE_SEC))
            if core.changed(cur, conn) == 1:
                out.append(jid)
        return out


async def scheduler():
    """Раз в минуту: брошенную рассылку (сервер перезапустился посреди неё) продолжаем с того же места."""
    await asyncio.sleep(20)
    while True:
        try:
            if core.ctx.bot:
                for jid in await asyncio.to_thread(_claim_stale):
                    if jid not in _running:
                        log.info("broadcast: продолжаю рассылку #%s после перезапуска", jid)
                        _launch(jid)
        except Exception as e:
            log.warning("broadcast scheduler: %s", e)
        await asyncio.sleep(60)
