// UI-проверка «Dota 2 Live» глазами админа при настройках по умолчанию (кэфы — с линии Fonbet; в песочнице её нет) (jsdom).
// Запуск (свежая база, ответ Steam из файла):
//   LOCAL_DB=/tmp/ui/D.db PLUS_BG=0 DOTALIVE_FIXTURE=tests/fixtures/dotalive_steam.json python tests/serve_local.py,
//   затем LOCAL_DB=/tmp/ui/D.db NODE_PATH=/tmp/ui/node_modules node tests/dotalive_admin_ui.js
const { JSDOM, VirtualConsole } = require('jsdom');
const crypto = require('crypto');
const BASE = 'http://127.0.0.1:8123';
const { execSync } = require('child_process');
const DB = process.env.LOCAL_DB || '/tmp/ui/D.db';
const PY = process.env.PY || '/tmp/venv/bin/python';
// матчи Dota 2 в ленте ставок (Liquid — OG из ответа Steam в ленте НЕТ — его быть не должно)
function seedFeed() {
  const code = `
import sqlite3, datetime as D
c = sqlite3.connect('${DB}'); now = D.datetime.now(D.timezone.utc)
f = lambda m: (now + D.timedelta(minutes=m)).strftime('%Y-%m-%dT%H:%M:%S+00:00')
for title, m, st, lg in (('Gaimin Gladiators — Spirit', -40, 'closed', 'PGL Wallachia'), ('BetBoom — Tundra', 20, 'open', 'PGL Wallachia'), ('Team Falcons — Aurora', -5, 'closed', 'BLAST Slam')):
    cur = c.execute("INSERT INTO events (sport, title, starts_at, status, odds_1, odds_x, odds_2, created_at) VALUES ('Dota 2',?,?,?,1.8,NULL,2.0,?)", (title, f(m), st, f(0)))
    h, a = title.split(' — ')
    c.execute("INSERT INTO feed_events (event_id, source, ext_id, league, sport_path, home, away, starts_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?)", (cur.lastrowid, 'panda', 'ps:dota2:%d' % cur.lastrowid, lg, 'panda/dota2', h, a, f(m), f(0)))
c.execute("UPDATE users SET balance=50000000 WHERE user_id=777")
c.commit()`;
  execSync(`${PY} -c "${code.replace(/"/g, '\\"')}"`);
}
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

(async () => {
  const uid = 777;  // админ в tests/serve_local.py (ADMIN_IDS=1,777)
  await fetch(BASE + '/api/me', { headers: { 'X-Telegram-Init-Data': initData(uid, 'Админ') } });
  seedFeed();
  const vc = new VirtualConsole();
  vc.on('jsdomError', (e) => { const m = String(e.detail || e.message || e); if (!/Could not load (img|image)|steamstatic|x\/gg/.test(m)) errors.push('jsdomError: ' + m); });
  const html = (await fetch(BASE + '/').then((r) => r.text())).replace(/<script src="https:\/\/telegram[^>]*><\/script>/, '').replace(/<link[^>]*fonts[^>]*>/g, '');
  const dom = new JSDOM(html, {
    url: BASE + '/', runScripts: 'dangerously', resources: 'usable', pretendToBeVisual: true, virtualConsole: vc,
    beforeParse(w) {
      w.fetch = (u, o) => {
        if (/admin\/oddsprobe\/send/.test(String(u))) { w.__sent = (w.__sent || 0) + 1; return Promise.resolve(new Response('{"ok":true,"bytes":1234}', { status: 200, headers: { 'Content-Type': 'application/json' } })); }
        if (/admin\/oddsprobe/.test(String(u))) return sleep(1500).then(() => new Response(JSON.stringify({ region: 'frankfurt', results: [
          { name: 'Fonbet (line01)', ok: true, status: 200, ms: 140, bytes: 812345, dota: 12, snippet: '{"name":"Dota 2. PGL"}' },
          { name: '1xBet (live)', ok: false, status: 200, ms: 90, bytes: 900, dota: 0, note: 'похоже на блокировку / капчу', snippet: 'Access denied' },
          { name: 'Pinnacle', ok: false, status: null, ms: 10000, bytes: 0, dota: 0, error: 'ReadTimeout: timed out', snippet: '' }] }), { status: 200, headers: { 'Content-Type': 'application/json' } }));
        return fetch(new URL(u, BASE), o);
      };
      w.Telegram = { WebApp: { initData: initData(uid, 'Админ'), initDataUnsafe: {}, ready() {}, expand() {}, setHeaderColor() {}, setBackgroundColor() {}, HapticFeedback: { impactOccurred() {}, notificationOccurred() {} }, openLink() {}, openTelegramLink() {} } };
      const noop = new Proxy(function () {}, { get: (t, p) => (p === 'canvas' ? {} : noop), apply: () => noop, set: () => true });
      w.HTMLCanvasElement.prototype.getContext = () => noop;
      w.scrollTo = () => {}; w.Element.prototype.scrollIntoView = () => {};
      w.WebSocket = require('ws');
    },
  });
  const w = dom.window;
  w.addEventListener('error', (e) => errors.push('window.error: ' + e.message));
  w.addEventListener('unhandledrejection', (e) => errors.push('unhandled: ' + (e.reason && e.reason.message)));
  await sleep(3500);
  const d = w.document, M = w.MSP;
  const $ = (id) => d.getElementById(id);
  await M.showTab('dotalive'); await sleep(1500);
  console.log('\n== Админ: проверка источников кэфов');
  const btn = d.querySelector('[data-action="dl-probe"]');
  check('у админа есть кнопка «Проверить источники кэфов»', !!btn);
  btn.click(); await sleep(300);
  // Пока сервер опрашивает сайты (до ~20 с), список матчей перерисовывается (каждые 15 с) — результат не должен теряться
  await M.showTab('dotalive'); await sleep(300);
  check('во время проверки и перерисовки списка — индикатор «Сервер опрашивает сайты»', /опрашивает сайты/.test(d.body.textContent));
  await sleep(1600);
  const pr = $('dl-probe');
  check('результаты: 3 источника, Fonbet ✅, 1xBet ⚠️ с пометкой, Pinnacle ❌ с ошибкой', pr.querySelectorAll('.dl-pr').length === 3 && pr.querySelectorAll('.dl-pr.ok').length === 1
    && /⚠️ 1xBet/.test(pr.textContent) && /блокировку/.test(pr.textContent) && /❌ Pinnacle/.test(pr.textContent) && /ReadTimeout/.test(pr.textContent), pr.textContent.replace(/\s+/g, ' '));
  check('кнопки «Прислать файлом в Telegram» и «Скопировать текстом»', !!pr.querySelector('[data-action="dl-probe-send"]') && !!pr.querySelector('[data-action="dl-probe-copy"]'));
  pr.querySelector('[data-action="dl-probe-send"]').click(); await sleep(400);
  check('«Прислать файлом» → запрос на сервер и сообщение «Файл отправлен»', w.__sent === 1 && /Файл отправлен/.test(d.body.textContent));
  pr.querySelector('[data-action="dl-probe-copy"]').click(); await sleep(400);
  await M.showTab('dotalive'); await sleep(500);
  check('после перерисовки списка результат и поле копирования на месте', $('dl-probe') && $('dl-probe').querySelectorAll('.dl-pr').length === 3 && !!d.querySelector('#dl-probe-txt textarea'));
  const ta = d.querySelector('#dl-probe-txt textarea');
  let pj = null; try { pj = JSON.parse(ta && ta.value); } catch (_) {}
  check('«Скопировать текстом» → поле с полным JSON для ручного копирования (буфер в jsdom недоступен)', pj && pj.region === 'frankfurt' && pj.results.length === 3 && /вручную/.test(d.body.textContent), ta && ta.value.slice(0, 80));
  console.log('\n== По умолчанию кэфы с линии букмекера: без линии рынки закрыты с понятной причиной');
  d.querySelector('#dl-body .dl-card.live').click(); await sleep(1200);
  const bc = d.querySelector('.dl-bet');
  check('рынки закрыты причиной «Ищем матч в линии…» / «Нет связи с линией букмекера», кнопок с кэфами нет', bc && /Ищем этот матч в live-линии букмекера|Нет связи с линией букмекера/.test(bc.textContent) && !d.querySelector('.dl-odd'), bc && bc.textContent);
  console.log('\nОшибки страницы:', errors.length ? errors : 'нет');
  check('без JS-ошибок', errors.length === 0, errors.join('\n'));
  console.log(`\nИтого: ${okc} ✓, ${bad} ✗`);
  w.close();
  process.exit(bad ? 1 : 0);
})().catch((e) => { console.error(e); process.exit(2); });
