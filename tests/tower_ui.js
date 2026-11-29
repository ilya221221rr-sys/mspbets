// UI-проверка игры «Башня» (jsdom): карточка в хабе, выбор сложности, старт, ходы, «Забрать», ловушка.
// Запуск (свежая база): LOCAL_DB=/tmp/ui/X.db PLUS_BG=0 python tests/serve_local.py,
//   затем LOCAL_DB=/tmp/ui/X.db python tests/ui_seed.py, затем LOCAL_DB=/tmp/ui/X.db NODE_PATH=/tmp/ui/node_modules node tests/tower_ui.js
const { JSDOM, VirtualConsole } = require('jsdom');
const crypto = require('crypto');
const { execSync } = require('child_process');
const BASE = 'http://127.0.0.1:8123';
const DB = process.env.LOCAL_DB || '/tmp/ui/X.db';
const PY = process.env.PY || '/tmp/venv/bin/python';
function initData(id, name) {
  const d = { user: JSON.stringify({ id, first_name: name, username: 'u' + id }), auth_date: String(Math.floor(Date.now() / 1000)) };
  const chk = Object.keys(d).sort().map((k) => `${k}=${d[k]}`).join('\n');
  const sec = crypto.createHmac('sha256', 'WebAppData').update('123456:TESTTOKEN').digest();
  d.hash = crypto.createHmac('sha256', sec).update(chk).digest('hex');
  return new URLSearchParams(d).toString();
}
const asUser = (id, name) => {
  const h = { 'X-Telegram-Init-Data': initData(id, name), 'Content-Type': 'application/json' };
  return { get: (u) => fetch(BASE + u, { headers: h }).then((r) => r.json()) };
};
const sql = (q) => execSync(`${PY} -c "import sqlite3,sys; c=sqlite3.connect('${DB}'); c.execute(sys.argv[1]); c.commit()" "${q}"`);
const sqlGet = (q) => JSON.parse(execSync(`${PY} -c "import sqlite3,sys,json; c=sqlite3.connect('${DB}'); print(json.dumps(c.execute(sys.argv[1]).fetchall()))" "${q}"`).toString());
const errors = []; let okc = 0, bad = 0;
const check = (n, c, x = '') => { if (c) { okc++; console.log('  ✓', n); } else { bad++; console.log('  ✗ FAIL', n, x); } };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const num = (t) => Number(String(t).replace(/[^\d]/g, ''));

(async () => {
  const uid = 7301;
  await asUser(uid, 'Башня').get('/api/me');
  sql(`UPDATE users SET balance=5000000 WHERE user_id=${uid}`);
  const vc = new VirtualConsole();
  vc.on('jsdomError', (e) => errors.push('jsdomError: ' + (e.detail || e.message || e)));
  vc.on('error', (...a) => errors.push('console.error: ' + a.join(' ')));
  const html = (await fetch(BASE + '/').then((r) => r.text())).replace(/<script src="https:\/\/telegram[^>]*><\/script>/, '').replace(/<link[^>]*fonts[^>]*>/g, '');
  const dom = new JSDOM(html, {
    url: BASE + '/', runScripts: 'dangerously', resources: 'usable', pretendToBeVisual: true, virtualConsole: vc,
    beforeParse(w) {
      w.fetch = (u, o) => fetch(new URL(u, BASE), o);
      w.Telegram = { WebApp: { initData: initData(uid, 'Башня'), initDataUnsafe: {}, ready() {}, expand() {}, setHeaderColor() {}, setBackgroundColor() {}, HapticFeedback: { impactOccurred() {}, notificationOccurred() {} }, openLink() {}, openTelegramLink() {} } };
      const noop = new Proxy(function () {}, { get: (t, p) => (p === 'canvas' ? {} : noop), apply: () => noop, set: () => true });
      w.HTMLCanvasElement.prototype.getContext = () => noop;
      w.scrollTo = () => {}; w.Element.prototype.scrollIntoView = () => {};
      w.WebSocket = require('ws');
    },
  });
  const w = dom.window;
  w.addEventListener('error', (e) => errors.push('window.error: ' + e.message));
  w.addEventListener('unhandledrejection', (e) => errors.push('unhandled: ' + (e.reason && e.reason.message)));
  await sleep(3000);
  const d = w.document, M = w.MSP;
  const $ = (id) => d.getElementById(id), $$ = (s) => [...d.querySelectorAll(s)];
  const bal = () => num($('balance').textContent);
  await M.loadMe(); await sleep(300);

  console.log('\n== карточка и экран');
  await M.showTab('games'); await sleep(400);
  const card = $$('#games .hub-card[data-tab="tower"]')[0];
  check('карточка «Башня» в хабе игр', !!card && /Башня/.test(card.textContent) && /RTP 97%/.test(card.textContent), card && card.textContent);
  card.click(); await sleep(800);
  check('открылся экран «Башня»', !$('tower').classList.contains('hidden'));
  check('нижняя навигация подсвечивает «Игры»', ($$('.nav-btn.active')[0] || {}).dataset?.tab === 'games');
  check('9 этажей по 4 ячейки (лёгкая)', $$('#tw-tower .tw-floor').length === 9 && $$('#tw-tower .tw-floor')[0].querySelectorAll('.tw-cell').length === 4);
  check('5 сложностей', $$('#tw-levels .tw-lv').length === 5);
  $$('#tw-levels .tw-lv[data-v="medium"]')[0].click(); await sleep(200);
  check('средняя: по 3 ячейки, 1-й этаж x1.45, верх ' + $$('#tw-tower .tw-x')[0].textContent, $$('#tw-tower .tw-floor')[0].querySelectorAll('.tw-cell').length === 3 && $$('#tw-tower .tw-x')[8].textContent === 'x1.45');

  console.log('\n== игра');
  $('tw-bet').value = '100000';
  const b0 = bal();
  d.querySelector('[data-action="tw-start"]').click(); await sleep(900);
  check('старт: ставка списана, настройки скрыты, кнопка «Забрать» видна', bal() <= b0 - 100000 + 20000 && $('tw-setup').classList.contains('hidden') && !$('tw-cashout').classList.contains('hidden'), [b0, bal()]);
  check('активна нижняя строка (этаж 1)', $$('#tw-tower .tw-cell.live').length === 3 && $('tw-cashout').disabled);
  const traps = JSON.parse(sqlGet(`SELECT traps FROM tower_games WHERE user_id=${uid}`)[0][0]);
  const safe = (f) => [0, 1, 2].find((i) => !traps[f].includes(i));
  for (let f = 0; f < 2; f++) { $$('#tw-tower .tw-cell.live')[safe(f)].click(); await sleep(700); }
  check('2 этажа: множитель x2.18, след. x3.27', $('tw-mult').textContent === '2.18x' && $('tw-next').textContent === '3.27x', [$('tw-mult').textContent, $('tw-next').textContent]);
  check('пройденные ячейки отмечены 💎', $$('#tw-tower .tw-cell.safe').length === 2);
  check('кнопка «Забрать 218 000 PTS»', /Забрать\s218\s000 PTS/.test($('tw-cashout').textContent) && !$('tw-cashout').disabled, $('tw-cashout').textContent);
  const b1 = bal();
  $('tw-cashout').click(); await sleep(900);
  check('забрал: +218 000 на балансе, все 9 ловушек открыты', bal() >= b1 + 218000 && /\+218\s000 PTS/.test($('tw-res').textContent) && $$('#tw-tower .tw-cell.trap').length === 9, [b1, bal(), $('tw-res').textContent]);
  check('снова экран настроек', !$('tw-setup').classList.contains('hidden') && $('tw-cashout').classList.contains('hidden'));

  console.log('\n== ловушка');
  $$('#tw-levels .tw-lv[data-v="hard"]')[0].click(); await sleep(200);
  $('tw-bet').value = '5000';
  d.querySelector('[data-action="tw-start"]').click(); await sleep(900);
  const tr2 = JSON.parse(sqlGet(`SELECT traps FROM tower_games WHERE user_id=${uid}`)[0][0]);
  $$('#tw-tower .tw-cell.live')[tr2[0][0]].click(); await sleep(900);
  check('ловушка: «Ставка сгорела», 💀 показан', /Ловушка/.test($('tw-res').textContent) && $$('#tw-tower .tw-cell.trap').length >= 1 && !$('tw-setup').classList.contains('hidden'));

  console.log('\n== незавершённая партия восстанавливается');
  d.querySelector('[data-action="tw-start"]').click(); await sleep(900);
  const tr3 = JSON.parse(sqlGet(`SELECT traps FROM tower_games WHERE user_id=${uid}`)[0][0]);
  $$('#tw-tower .tw-cell.live')[tr3[0][0] === 0 ? 1 : 0].click(); await sleep(700);
  await M.showTab('games'); await sleep(300); await M.showTab('tower'); await sleep(800);
  check('после перехода — та же партия, этаж 2', $('tw-setup').classList.contains('hidden') && $$('#tw-tower .tw-cell.safe').length === 1 && $('tw-mult').textContent === '1.94x', $('tw-mult').textContent);

  check('без ошибок JS', errors.length === 0, errors.slice(0, 5));
  console.log(`\nИТОГО: ${okc} ✓, ${bad} ✗`);
  process.exit(bad ? 1 : 0);
})().catch((e) => { console.error(e); process.exit(1); });
