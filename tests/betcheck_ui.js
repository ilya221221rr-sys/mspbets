// UI-проверка (jsdom) 🔎 «Разбора ставки» в админ-панели: поиск матча, источники (линия, PandaScore), пометка расхождения,
// пересчёт в пользу игрока, live-ставки в «Отчёте по ставкам». Запуск (свежая база): LOCAL_DB=/tmp/ui/B.db python tests/betcheck_serve.py,
//   затем LOCAL_DB=/tmp/ui/B.db NODE_PATH=/tmp/ui/node_modules node tests/betcheck_ui.js
const { JSDOM, VirtualConsole } = require('jsdom');
const crypto = require('crypto');
const fs = require('fs');
const { execSync } = require('child_process');
const BASE = 'http://127.0.0.1:8124';
const DB = process.env.LOCAL_DB || '/tmp/ui/B.db';
const STATE = process.env.BCK_STATE || '/tmp/ui/bck_state.json';
const PY = process.env.PY || '/tmp/venv/bin/python';
const UID = 7963, ADM = 777;
const py = (code) => execSync(`${PY} -c "${code.replace(/"/g, '\\"')}"`).toString().trim();

function initData(id, name) {
  const d = { user: JSON.stringify({ id, first_name: name, username: 'u' + id }), auth_date: String(Math.floor(Date.now() / 1000)) };
  const chk = Object.keys(d).sort().map((k) => `${k}=${d[k]}`).join('\n');
  const sec = crypto.createHmac('sha256', 'WebAppData').update('123456:TESTTOKEN').digest();
  d.hash = crypto.createHmac('sha256', sec).update(chk).digest('hex');
  return new URLSearchParams(d).toString();
}
const errors = []; let okc = 0, bad = 0;
const check = (n, c, x = '') => { if (c) { okc++; console.log('  ✓', n); } else { bad++; console.log('  ✗ FAIL', n, x); } };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const until = async (f, ms = 6000) => { for (let t = 0; t < ms; t += 100) { if (f()) return true; await sleep(100); } return false; };

async function page(uid, name) {
  const vc = new VirtualConsole();
  vc.on('jsdomError', (e) => { const m = String(e.detail || e.message || e); if (!/Could not load (img|image|iframe)|steamstatic/.test(m)) errors.push(`[${uid}] jsdomError: ` + m); });
  vc.on('error', (...a) => errors.push(`[${uid}] console.error: ` + a.join(' ')));
  const html = (await fetch(BASE + '/').then((r) => r.text())).replace(/<script src="https:\/\/telegram[^>]*><\/script>/, '').replace(/<link[^>]*fonts[^>]*>/g, '');
  const dom = new JSDOM(html, {
    url: BASE + '/', runScripts: 'dangerously', resources: 'usable', pretendToBeVisual: true, virtualConsole: vc,
    beforeParse(w) {
      w.fetch = (u, o) => fetch(new URL(u, BASE), o);
      w.Telegram = { WebApp: { initData: initData(uid, name), initDataUnsafe: {}, ready() {}, expand() {}, setHeaderColor() {}, setBackgroundColor() {}, HapticFeedback: { impactOccurred() {}, notificationOccurred() {}, selectionChanged() {} }, openLink() {}, openTelegramLink() {} } };
      const noop = new Proxy(function () {}, { get: (t, p) => (p === 'canvas' ? {} : noop), apply: () => noop, set: () => true });
      w.HTMLCanvasElement.prototype.getContext = () => noop;
      w.scrollTo = () => {}; w.Element.prototype.scrollIntoView = () => {};
      w.WebSocket = require('ws');
    },
  });
  const w = dom.window;
  w.addEventListener('error', (e) => errors.push(`[${uid}] window.error: ` + e.message));
  w.addEventListener('unhandledrejection', (e) => errors.push(`[${uid}] unhandled: ` + (e.reason && e.reason.message)));
  await sleep(3000);
  return w;
}

(async () => {
  await fetch(BASE + '/api/me', { headers: { 'X-Telegram-Init-Data': initData(UID, 'Игрок') } });
  await fetch(BASE + '/api/me', { headers: { 'X-Telegram-Init-Data': initData(ADM, 'Админ') } });
  fs.writeFileSync(STATE, JSON.stringify({ 555: { status: 'finished', number_of_games: 3, winner_id: 1,
    opponents: [{ opponent: { id: 1, name: 'Magic' } }, { opponent: { id: 2, name: 'WBT Academy' } }],
    games: [{ position: 1, status: 'finished', winner: { id: 1 } }, { position: 2, status: 'finished', winner: { id: 1 } }] } }));
  const ids = JSON.parse(py(`
import sqlite3, json, datetime as D
c = sqlite3.connect('${DB}'); now = D.datetime.now(D.timezone.utc)
f = lambda m: (now + D.timedelta(minutes=m)).strftime('%Y-%m-%dT%H:%M:%S+00:00')
cur = c.execute("INSERT INTO events (sport, title, starts_at, status, result, odds_1, odds_x, odds_2, created_at) VALUES ('CS2','Magic — WBT Academy',?,'settled','1',1.8,NULL,2.0,?)", (f(-180), f(0)))
e = cur.lastrowid
c.execute("INSERT INTO feed_events (event_id, source, ext_id, league, sport_path, home, away, starts_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?)", (e, 'panda', 'ps:csgo:555', 'CCT', 'panda/csgo', 'Magic', 'WBT Academy', f(-180), f(0)))
c.execute("INSERT INTO cs_map_results VALUES (?,1,'away','fonbet',?)", (e, f(-120)))
b = c.execute("INSERT INTO cs_live_bets (user_id, event_id, market, pick, team, label, map_no, best_of, amount, odds, status, payout, created_at, settled_at) VALUES (${UID},?,'map','home','Magic','Magic — победа (карта 1)',1,3,100000,1.9,'lost',0,?,?)", (e, f(-150), f(-120))).lastrowid
c.commit(); print(json.dumps({'e': e, 'b': b}))`));

  console.log('\n== Игрок: блока нет / API закрыт');
  const wp = await page(UID, 'Игрок');
  check('у игрока API разбора → 403', (await fetch(BASE + '/api/v2/betcheck/search', { headers: { 'X-Telegram-Init-Data': initData(UID, 'Игрок') } })).status === 403);
  wp.close();

  console.log('\n== Админ: разбор матча');
  const w = await page(ADM, 'Админ');
  const d = w.document;
  await w.MSP.showTab('admin');
  const acc = d.getElementById('bck-acc');
  check('в админке есть «🔎 Разбор ставки»', acc && /Разбор ставки/.test(acc.querySelector('summary').textContent));
  check('блок внутри #admin, без data-tab', acc && acc.closest('#admin') && !acc.querySelector('[data-tab]'));
  acc.open = true;
  d.getElementById('bck-q').value = 'MAGIC';
  acc.querySelector('[data-action="bck-search"]').click();
  check('поиск «MAGIC» нашёл матч', await until(() => d.querySelector('.bck-ev')) && /Magic — WBT Academy/.test(d.querySelector('.bck-ev').textContent));
  check('видно число ставок', /ставок: 1/.test(d.querySelector('.bck-ev').textContent));
  d.querySelector('.bck-ev').click();
  check('разбор открылся', await until(() => d.querySelector('.bck-head')));
  const out = d.getElementById('bck-out').textContent;
  check('итог карты 1 по линии: WBT Academy, источник fonbet', /Карта 1\s*WBT Academy\s*fonbet/.test(out.replace(/\s+/g, ' ')), out.slice(0, 400));
  check('PandaScore: победитель Magic, хозяин = Magic', /победитель:\s*Magic/.test(out) && /хозяин = Magic/.test(out));
  check('предупреждение: карта 1 расходится с PandaScore', d.querySelector('.bck-warn') && /карта 1/.test(d.querySelector('.bck-warn').textContent));
  const bet = d.querySelector('.bck-bet');
  check('ставка помечена красным, «по PandaScore: ✅ выигрыш ⚠️»', bet && bet.classList.contains('bad') && /по PandaScore: ✅ выигрыш ⚠️/.test(bet.textContent));
  check('кнопки «Засчитать выигрыш» и «Вернуть»', bet.querySelector('[data-r="won"]') && bet.querySelector('[data-r="refund"]'));
  bet.querySelector('[data-r="won"]').click();
  check('спрашивает подтверждение', await until(() => !d.getElementById('dialog').classList.contains('hidden')));
  d.getElementById('dialog-ok').click();
  check('после пересчёта ставка — выигрыш 190 000, без пометки', await until(() => { const b = d.querySelector('.bck-bet'); return b && /✅ выигрыш · 190\s000/.test(b.textContent) && !b.classList.contains('bad'); }),
    d.querySelector('.bck-bet') && d.querySelector('.bck-bet').textContent);
  const st = py(`import sqlite3; c = sqlite3.connect('${DB}'); print(c.execute("SELECT status||'/'||payout FROM cs_live_bets WHERE id=${ids.b}").fetchone()[0], c.execute("SELECT COALESCE(SUM(amount),0) FROM transactions WHERE ref='clb:${ids.b}'").fetchone()[0])`);
  check('в базе: won/190000, в журнале +190 000', st === 'won/190000 190000', st);
  check('кнопки «Засчитать» больше нет', !d.querySelector('.bck-bet [data-r="won"]'));
  d.querySelector('.bck-back').click();
  check('«← К списку» возвращает список', await until(() => d.querySelector('.bck-ev')));
  console.log('\n== Отчёт по ставкам');
  d.querySelector('[data-action="bets-report"]').click();
  check('в отчёте есть live-ставка CS2 с исходом', await until(() => [...d.querySelectorAll('#bets-report-list .rep')].some((r) => /Live CS2/.test(r.textContent) && /Magic — WBT Academy · Magic — победа \(карта 1\)/.test(r.textContent))),
    d.getElementById('bets-report-list').textContent.slice(0, 300));
  const rep = [...d.querySelectorAll('#bets-report-list .rep')].find((r) => /Live CS2/.test(r.textContent));
  check('строка: выигрыш, 100 000 PTS · кф 1.9', rep && rep.classList.contains('won') && /100\s000 PTS · кф 1\.9/.test(rep.textContent) && /Выиграл/.test(rep.textContent));
  w.close();
  check('без ошибок JS', errors.length === 0, errors.join('\n'));
  console.log(`\nИтог: ${okc} ✓, ${bad} ✗`);
  process.exit(bad ? 1 : 0);
})().catch((e) => { console.error(e); process.exit(1); });
