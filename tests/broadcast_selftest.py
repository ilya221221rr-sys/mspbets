"""
Самопроверка рассылки (extras/broadcast.py) с фейковым ботом:
    python tests/broadcast_selftest.py
"""
import logging
import os
import sys
import tempfile
import time

logging.getLogger("httpx").setLevel(logging.WARNING)
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT); os.chdir(ROOT)
DB = os.path.join(tempfile.mkdtemp(), "bc.db")
os.environ.update(BOT_TOKEN="123456:TESTTOKEN", TURSO_DATABASE_URL="x", TURSO_AUTH_TOKEN="y", ADMIN_IDS="1", FEED_ENABLED="0", PLUS_BG="0")
import libsql
_real = libsql.connect
libsql.connect = lambda *a, **k: _real(DB)
import app as A
from extras import broadcast as B, core
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError, TelegramRetryAfter
import asyncio
from fastapi.testclient import TestClient

core.ctx.bot = None
OK = FAIL = 0


def check(name, cond, extra=""):
    global OK, FAIL
    if cond:
        OK += 1; print("  ✓", name)
    else:
        FAIL += 1; print("  ✗ FAIL:", name, extra)


def sql(q, args=(), fetch=False):
    conn = core.ctx.get_db()
    try:
        cur = conn.execute(q, args)
        r = cur.fetchall() if fetch else None
        conn.commit()
        return r
    finally:
        conn.close()


ADMIN = 1
BLOCKED, GONE, FLOOD, BROKEN = 1005, 1007, 1010, 1013


class FakeBot:
    def __init__(s, delay=0.0):
        s.calls, s.edits, s.delay, s.flooded = [], [], delay, set()

    async def _hit(s, chat_id):
        if s.delay:
            await asyncio.sleep(s.delay)
        if chat_id == BLOCKED:
            raise TelegramForbiddenError(None, "Forbidden: bot was blocked by the user")
        if chat_id == GONE:
            raise TelegramBadRequest(None, "Bad Request: chat not found")
        if chat_id == BROKEN:
            raise TelegramBadRequest(None, "Bad Request: something odd")
        if chat_id == FLOOD and chat_id not in s.flooded:
            s.flooded.add(chat_id)
            raise TelegramRetryAfter(None, "Too Many Requests", 0)

    async def send_message(s, chat_id, text, parse_mode=None, reply_markup=None):
        if "<b>bad" in text:
            raise TelegramBadRequest(None, "Bad Request: can't parse entities")
        await s._hit(chat_id)
        s.calls.append(("text", chat_id, text))
        return Msg(len(s.calls) + 500, chat_id)

    async def copy_message(s, chat_id, from_chat_id, message_id, caption=None, parse_mode=None):
        await s._hit(chat_id)
        s.calls.append(("copy", chat_id, from_chat_id, message_id, caption))

    async def edit_message_text(s, chat_id, message_id, text):
        s.edits.append((chat_id, message_id, text))

    def to(s, kind=None):
        return [c[1] for c in s.calls if kind is None or c[0] == kind]


class Ent:
    def __init__(s, t): s.type = t


class Obj:
    def __init__(s, **kw): s.__dict__.update(kw)


class Msg:
    def __init__(s, mid=1, chat=ADMIN, uid=ADMIN, text=None, caption=None, entities=None, html=None, video=None, reply=None):
        s.message_id, s.chat, s.from_user = mid, Obj(id=chat, type="private"), Obj(id=uid)
        s.text, s.caption, s.html_text = text, caption, html if html is not None else (text or caption or "")
        s.entities = entities if text else None
        s.caption_entities = entities if caption else None
        s.video, s.photo, s.animation, s.document, s.audio, s.voice = video, None, None, None, None, None
        s.reply_to_message, s.answers = reply, []

    async def answer(s, text, reply_markup=None):
        s.answers.append((text, reply_markup))
        return Msg(900 + len(s.answers))

    async def edit_text(s, text):
        s.answers.append(("EDIT", text))


class CB:
    def __init__(s, data, uid=ADMIN, msg=None):
        s.data, s.from_user, s.message, s.alerts = data, Obj(id=uid), msg or Msg(777), []

    async def answer(s, text=None, show_alert=False):
        s.alerts.append(text)


def job(jid):
    with core.db() as conn:
        return B._job(conn, jid)


def last_job():
    return job(sql("select max(id) from bc_jobs", fetch=True)[0][0])


async def wait_done(jid, t=20):
    for _ in range(int(t * 50)):
        if jid not in B._running and job(jid)["status"] != "running":
            return
        await asyncio.sleep(0.02)


async def main():
    users = sorted(r[0] for r in sql("select user_id from users", fetch=True))
    N = len(users)

    print("\n== команда и предпросмотр")
    fb = FakeBot(); core.ctx.bot = fb
    m = Msg(text="/broadcast hi", uid=42)
    await B.cmd(m)
    check("не админу — отказ", "нет доступа" in m.answers[0][0] and not fb.calls)
    m = Msg(text="/broadcast"); await B.cmd(m)
    check("пустая команда — подсказка", "Рассылка всем игрокам" in m.answers[0][0])
    m = Msg(text="/broadcast <b>Привет</b>, игроки!", entities=[Ent("bot_command")])
    await B.cmd(m)
    j = last_job()
    check("текст: задача ждёт подтверждения", j["status"] == "pending" and j["kind"] == "text" and j["total"] == N, j)
    check("HTML-теги вручную — как раньше", j["text"] == "<b>Привет</b>, игроки!", j["text"])
    check("предпросмотр пришёл только админу", fb.calls == [("text", ADMIN, "<b>Привет</b>, игроки!")], fb.calls)
    kb = m.answers[-1][1]
    check("кнопки «Отправить N игрокам» и «Отмена»", kb and f"Отправить {N}" in kb.inline_keyboard[0][0].text.replace("\u00a0", "")
          and kb.inline_keyboard[0][1].callback_data == f"bc:no:{j['id']}", kb)

    print("\n== рассылка")
    fb.calls.clear()
    cb = CB(f"bc:go:{j['id']}")
    await B.on_callback(cb)
    check("подтверждено — запущено", cb.alerts == ["Рассылка запущена"] and job(j["id"])["status"] == "running")
    cb2 = CB(f"bc:go:{j['id']}")
    await B.on_callback(cb2)
    check("повторное нажатие — без второй рассылки", "уже" in (cb2.alerts[0] or "").lower(), cb2.alerts)
    await wait_done(j["id"])
    j = job(j["id"])
    got = [c[1] for c in fb.calls if c[0] == "text" and c[2] == "<b>Привет</b>, игроки!"]
    check("всем доставлено ровно по одному разу", sorted(got) == sorted(set(got)) and len(got) == N - 3, (len(got), N))
    check("заблокировавшие / удалённые — в «заблокировали», сломанный — в ошибках",
          (j["sent"], j["blocked"], j["failed"]) == (N - 3, 2, 1), (j["sent"], j["blocked"], j["failed"]))
    check("на 429 подождал и доставил", FLOOD in got)
    check("статус done, курсор на последнем игроке", j["status"] == "done" and j["cursor"] == users[-1], j)
    check("отчёт админу и прогресс в сообщении", any("завершена" in c[2] for c in fb.calls if c[1] == ADMIN and c[0] == "text")
          and fb.edits and "завершена" in fb.edits[-1][2], fb.edits[-1:])

    print("\n== видео: ответом и с подписью")
    fb.calls.clear()
    vid = Msg(mid=55, caption=None, video=Obj(file_id="X"))
    m = Msg(mid=56, text="/broadcast", reply=vid)
    await B.cmd(m)
    j = last_job()
    check("ответ на видео → копия этого сообщения", j["kind"] == "copy" and j["message_id"] == 55 and j["text"] is None and fb.calls == [("copy", ADMIN, ADMIN, 55, None)], fb.calls)
    await B.on_callback(CB(f"bc:no:{j['id']}", msg=Msg(778)))
    check("«Отмена» — задача отменена", job(j["id"])["status"] == "cancelled")
    fb.calls.clear()
    m = Msg(mid=60, caption="/broadcast Смотри ролик! Промокод MSPBET", video=Obj(file_id="Y"), entities=[Ent("bot_command")])
    await B.cmd(m)
    j = last_job()
    check("видео с подписью «/broadcast …» → подпись без команды", j["kind"] == "copy" and j["message_id"] == 60 and j["text"] == "Смотри ролик! Промокод MSPBET", j)
    fb.calls.clear()
    await B.on_callback(CB(f"bc:go:{j['id']}"))
    await wait_done(j["id"])
    cp = [c for c in fb.calls if c[0] == "copy"]
    check("видео ушло всем копией (файл через сервер не идёт)", len(cp) == N - 3 and all(c[2:] == (ADMIN, 60, "Смотри ролик! Промокод MSPBET") for c in cp), cp[:2])
    m = Msg(text="/broadcast Жирный", entities=[Ent("bot_command"), Ent("bold")], html="/broadcast <b>Жирный</b>")
    await B.cmd(m)
    check("оформление из Telegram (жирный) сохраняется", last_job()["text"] == "<b>Жирный</b>", last_job()["text"])
    m = Msg(text="/broadcast <b>bad")
    await B.cmd(m)
    check("битый HTML — ошибка сразу, рассылка не создаётся", "не принял" in m.answers[-1][0] and last_job()["status"] == "cancelled")

    print("\n== остановка")
    fb = FakeBot(delay=0.01); core.ctx.bot = fb
    m = Msg(text="/broadcast стоп-тест"); await B.cmd(m)
    j = last_job(); fb.calls.clear()
    await B.on_callback(CB(f"bc:go:{j['id']}"))
    m2 = Msg(text="/broadcast ещё одна"); await B.cmd(m2)
    check("вторую рассылку не запустить, пока идёт первая", "Уже идёт рассылка" in m2.answers[0][0], m2.answers)
    await asyncio.sleep(0.4)
    s0 = await B.cmd_stop(Msg(text="/broadcast_stop")) or None
    await wait_done(j["id"])
    n1 = len(fb.calls)
    await asyncio.sleep(0.3)
    j = job(j["id"])
    check("остановлена: часть доставлена, дальше не шлёт", j["status"] == "stopped" and 0 < j["sent"] < N and len(fb.calls) == n1, (j["sent"], N))
    check("админу отчёт «остановлена»", any("остановлена" in c[2] for c in fb.calls if c[0] == "text" and c[1] == ADMIN) or any("остановлена" in e[2] for e in fb.edits))
    del s0

    print("\n== перезапуск сервера: продолжение с того же места")
    fb = FakeBot(); core.ctx.bot = fb
    mid_uid = users[N // 2]
    sql("insert into bc_jobs (token, admin_id, kind, text, status, total, sent, cursor, owner, heartbeat, created_ts) values ('t1', 1, 'text', 'resume', 'running', ?, ?, ?, 'old', ?, ?)",
        (N, N // 2, mid_uid, time.time() - 30, time.time()))
    jid = sql("select id from bc_jobs where token='t1'", fetch=True)[0][0]
    check("свежую чужую рассылку не перехватываем (идёт деплой)", await asyncio.to_thread(B._claim_stale) == [])
    sql("update bc_jobs set heartbeat=? where id=?", (time.time() - 200, jid))
    claimed = await asyncio.to_thread(B._claim_stale)
    check("брошенную рассылку подхватили", claimed == [jid] and job(jid)["owner"] == B._ME)
    for x in claimed:
        B._launch(x)
    await wait_done(jid)
    got = [c[1] for c in fb.calls if c[0] == "text" and c[2] == "resume"]
    rest = [u for u in users if u > mid_uid and u not in (BLOCKED, GONE, BROKEN)]
    check("продолжили после курсора: первая половина не получила второй раз", sorted(got) == sorted(rest), (len(got), len(rest)))
    check("итог done", job(jid)["status"] == "done")

    print("\n== аренда: если рассылку перехватил другой сервер — этот прекращает")
    fb = FakeBot(delay=0.01); core.ctx.bot = fb
    sql("insert into bc_jobs (token, admin_id, kind, text, status, total, owner, heartbeat, created_ts) values ('t2', 1, 'text', 'lease', 'running', ?, ?, ?, ?)",
        (N, B._ME, time.time(), time.time()))
    jid = sql("select id from bc_jobs where token='t2'", fetch=True)[0][0]
    B._launch(jid)
    await asyncio.sleep(0.4)
    sql("update bc_jobs set owner='other' where id=?", (jid,))
    for _ in range(200):
        if jid not in B._running:
            break
        await asyncio.sleep(0.02)
    n1 = len(fb.calls); await asyncio.sleep(0.3)
    check("задача завершилась, отправки прекратились", jid not in B._running and len(fb.calls) == n1 and n1 < N, (n1, N))
    sql("update bc_jobs set status='done' where id=?", (jid,))

    print("\n== админка (web)")
    fb = FakeBot(); core.ctx.bot = fb
    r = await B.start_web(ADMIN, "Новости: <i>скоро турнир</i>")
    jid = last_job()["id"]
    check("рассылка из админки запущена сразу, ответ мгновенный", r["ok"] and "запущена" in r["message"] and job(jid)["status"] in ("running", "done"), r)
    await wait_done(jid)
    check("из админки дошло всем", job(jid)["status"] == "done" and job(jid)["sent"] == N - 3, job(jid))
    try:
        await B.start_web(ADMIN, "<b>bad")
        check("битый HTML из админки → 400", False)
    except Exception as e:
        check("битый HTML из админки → 400", getattr(e, "status_code", 0) == 400, e)


with TestClient(A.app) as c:
    for uid in range(1000, 1040):
        sql("insert or ignore into users (user_id, username, first_name, balance, created_at) values (?,?,?,1000,'2025-01-01')", (uid, f"u{uid}", "P"))
    sql("insert or ignore into users (user_id, username, first_name, balance, created_at) values (1,'adm','A',1000,'2025-01-01')")
    B.RATE, B.SAVE_EVERY = 2000, 5
    asyncio.run(main())
    r = c.post("/api/admin/broadcast", json={"text": "x"})
    check("API админки без авторизации → отказ", r.status_code in (401, 403), r.status_code)

print(f"\nИтог: {OK} ✓, {FAIL} ✗")
sys.exit(1 if FAIL else 0)
