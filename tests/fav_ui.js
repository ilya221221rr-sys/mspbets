// UI-проверка «⭐ Мои команды» (jsdom): звёздочки в ленте, чип «⭐ Мои», экран, поиск, переход к матчу, ссылка ev_<id>.
// Запуск (свежая база): LOCAL_DB=/tmp/ui/C.db PLUS_BG=0 python tests/serve_local.py,
//   затем LOCAL_DB=/tmp/ui/C.db NODE_PATH=/tmp/ui/node_modules node tests/fav_ui.js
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
  return { get: (u) => fetch(BASE + u, { headers: h }).then((r) => r.json()), post: (u, b) => fetch(BASE + u, { method: 'POST', headers: h, body: JSON.stringify(b || {}) }).then((r) => r.json()) };
};
const sql = (q) => execSync(`${PY} -c "import sqlite3,sys; c=sqlite3.connect('${DB}'); c.execute(sys.argv[1]); c.commit()" "${q}"`);
const sqlGet = (q) => JSON.parse(execSync(`${PY} -c "import sqlite3,sys,json; c=sqlite3.connect('${DB}'); print(json.dumps(c.execute(sys.argv[1]).fetchall()))" "${q}"`).toString());
const errors = []; let okc = 0, bad = 0;
const check = (n, c, x = '') => { if (c) { okc++; console.log('  ✓', n); } else { bad++; console.log('  ✗ FAIL', n, x); } };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const num = (t) => Number(String(t).replace(/[^\d]/g, ''));

async function open(uid, name, query = '', ls = {}, startParam = '') {
  const vc = new VirtualConsole();
  vc.on('jsdomError', (e) => errors.push(`[${uid}] jsdomError: ` + (e.detail || e.message || e)));
  vc.on('error', (...a) => errors.push(`[${uid}] console.error: ` + a.join(' ')));
  const html = (await fetch(BASE + '/').then((r) => r.text())).replace(/<script src="https:\/\/telegram[^>]*><\/script>/, '').replace(/<link[^>]*fonts[^>]*>/g, '');
  const dom = new JSDOM(html, {
    url: BASE + '/' + query, runScripts: 'dangerously', resources: 'usable', pretendToBeVisual: true, virtualConsole: vc,
    beforeParse(w) {
      w.fetch = (u, o) => fetch(new URL(u, BASE), o);
      for (const k in ls) w.localStorage.setItem(k, ls[k]);  // как сохранённый выбор на устройстве
      w.Telegram = { WebApp: { initData: initData(uid, name), initDataUnsafe: startParam ? { start_param: startParam } : {}, ready() {}, expand() {}, setHeaderColor() {}, setBackgroundColor() {}, HapticFeedback: { impactOccurred() {}, notificationOccurred() {} }, openLink() {}, openTelegramLink(u) { w.__tgLinks = (w.__tgLinks || []).concat(u); } } };
      const noop = new Proxy(function () {}, { get: (t, p) => (p === 'canvas' ? {} : noop), apply: () => noop, set: () => true });
      w.HTMLCanvasElement.prototype.getContext = () => noop;
      w.scrollTo = () => {}; w.Element.prototype.scrollIntoView = () => {};
      w.matchMedia = w.matchMedia || (() => ({ matches: false, addEventListener() {}, removeEventListener() {} }));
      w.WebSocket = require('ws');
    },
  });
  const w = dom.window;
  w.addEventListener('error', (e) => errors.push(`[${uid}] window.error: ` + e.message));
  w.addEventListener('unhandledrejection', (e) => errors.push(`[${uid}] unhandled: ` + (e.reason && e.reason.message)));
  await sleep(3500);
  const d = w.document;
  return { w, d, M: w.MSP, $: (id) => d.getElementById(id), $$: (s) => [...d.querySelectorAll(s)] };
}



const iso = (min) => new Date(Date.now() + min * 60000).toISOString().replace(/\.\d+Z$/, '+00:00');
const addEv = (title, sport, min, ox = 3.3) => { sql(`INSERT INTO events (sport, title, starts_at, status, odds_1, odds_x, odds_2, created_at) VALUES ('${sport}', '${title}', '${iso(min)}', 'open', 1.8, ${ox === null ? 'NULL' : ox}, 2.2, '${iso(0)}')`); return sqlGet(`SELECT MAX(id) FROM events`)[0][0]; };

(async () => {
  const U1 = 7701;
  await asUser(U1, 'Фан').get('/api/me');
  sql(`DELETE FROM events`);
  const e1 = addEv('Зенит — Спартак', 'Футбол', 120);
  addEv('ЦСКА — Локомотив', 'Футбол', 180);
  const e3 = addEv('Team Spirit — NAVI', 'CS2', 240, null);
  addEv('Ак Барс — СКА', 'Хоккей', 300);
  const { w, M, $, $$ } = await open(U1, 'Фан');
  await M.showTab('matches'); await sleep(1200);
  const arts = () => $$('#event-list article.match');
  const visible = () => arts().filter((x) => !x.classList.contains('fv-hide') && !x.closest('section.lg').classList.contains('fv-hide'));

  console.log('\n== лента');
  check('4 матча в ленте', arts().length === 4, arts().length);
  check('у каждой команды звёздочка ☆', $$('#event-list .fv-star').length === 8 && $$('#event-list .fv-star.on').length === 0);
  const chip = () => $$('#sport-filter .fv-chip')[0];
  check('чип «⭐ Мои команды» первым в фильтре', !!chip() && chip() === $('sport-filter').firstElementChild && /Мои команды/.test(chip().textContent), $('sport-filter').textContent);
  const star = (t) => $$('#event-list .fv-star').find((s) => s.dataset.team === t);
  star('Зенит').click(); await sleep(1200);
  check('Зенит отмечен ★, матч подсвечен', star('Зенит').classList.contains('on') && star('Зенит').textContent === '★' && arts().find((x) => x.dataset.id == e1).classList.contains('fv-match'));
  check('чип стал «⭐ Мои · 1», рядом ✎', /⭐ Мои · 1/.test(chip().textContent) && $$('#sport-filter .fv-gear').length === 1, chip().textContent);
  star('Team Spirit').click(); await sleep(1200);
  check('сервер помнит 2 команды', (await asUser(U1, 'Фан').get('/api/v2/fav')).keys.join(',') === 'team spirit,зенит');

  console.log('\n== фильтр');
  chip().click(); await sleep(400);
  check('«⭐ Мои»: видны только 2 матча любимых команд', visible().length === 2 && visible().every((x) => x.classList.contains('fv-match')), visible().map((x) => x.textContent.trim().slice(0, 30)));
  check('чип активен, «Все» нет', chip().classList.contains('active') && !$$('#sport-filter .chip[data-sport="all"]')[0].classList.contains('active'));
  check('группы без матчей скрыты (Хоккей)', $$('#event-list section.lg.fv-hide').length === 1);
  $$('#sport-filter .chip[data-sport="Хоккей"]')[0].click(); await sleep(400);
  check('обычный фильтр выключает «⭐ Мои»', !chip().classList.contains('active') && visible().length === 1 && /Ак Барс/.test(visible()[0].textContent));
  $$('#sport-filter .chip[data-sport="all"]')[0].click(); await sleep(300);
  chip().click(); await sleep(300);
  star('Зенит').click(); await sleep(1200);
  check('убрал Зенит прямо в фильтре — остался 1 матч', visible().length === 1 && /Spirit/.test(visible()[0].textContent), visible().length);

  console.log('\n== экран «Мои команды»');
  $$('#sport-filter .fv-gear')[0].click(); await sleep(1200);
  check('экран открыт, в списке Team Spirit', !$('fav').classList.contains('hidden') && /Team Spirit/.test($('fv-list').textContent) && /1 \/ 30/.test($('fv-count').textContent), $('fv-list').textContent);
  check('ближайший матч Spirit с кэфами', /Team Spirit/.test($('fv-up').textContent) && /1\.80 · 2\.20/.test($('fv-up').textContent), $('fv-up').textContent);
  $('fv-q').value = 'лок'; $('fv-q').dispatchEvent(new w.Event('input')); await sleep(1200);
  check('поиск «лок» находит «Локомотив»', /Локомотив/.test($('fv-found').textContent), $('fv-found').textContent);
  $$('#fv-found [data-action="fv-toggle"]')[0].click(); await sleep(1200);
  check('добавлен из поиска — в списке и ★ в результатах', /Локомотив/.test($('fv-list').textContent) && $$('#fv-found .fv-star.on').length === 1);
  check('уведомления включены по умолчанию', $('fv-notify').checked === true);
  $('fv-notify').checked = false; $('fv-notify').dispatchEvent(new w.Event('change')); await sleep(1000);
  check('выключил — сервер запомнил', (await asUser(U1, 'Фан').get('/api/v2/fav')).notify === false);
  $$('#fv-up [data-action="fv-go"]')[0].click(); await sleep(1800);
  check('тап по матчу → лента, матч подсвечен', !$('matches').classList.contains('hidden') && $$('#event-list article.match.fv-flash').length === 1);

  console.log('\n== ссылка из бота startapp=ev_<id>');
  const o2 = await open(U1, 'Фан', '', {}, 'ev_' + e3);
  await sleep(1500);
  check('открылась лента и нужный матч', !o2.$('matches').classList.contains('hidden') && o2.M.favLastGo === e3 && o2.$$(`#event-list article.match[data-id="${e3}"]`).length === 1, o2.M.favLastGo);

  console.log('\nОшибки JS:', errors.length ? errors.slice(0, 5) : 'нет');
  check('ошибок JS нет', errors.length === 0, errors.slice(0, 3));
  console.log(`\nИтог: ${okc} ✓, ${bad} ✗`);
  process.exit(bad ? 1 : 0);
})();
