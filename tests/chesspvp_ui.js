// UI-проверка «Шахмат с другом» (jsdom, два игрока): лобби, ссылка, принятие по ссылке, ходы с опросом, мат, ничья, сдача, флажок.
// Запуск (свежая база): LOCAL_DB=/tmp/ui/C.db PLUS_BG=0 python tests/serve_local.py,
//   затем LOCAL_DB=/tmp/ui/C.db NODE_PATH=/tmp/ui/node_modules node tests/chesspvp_ui.js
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


(async () => {
  const A = 7601, B = 7602;
  await asUser(A, 'Аня').get('/api/me'); await asUser(B, 'Боря').get('/api/me');
  sql(`UPDATE users SET balance=50000000 WHERE user_id IN (${A}, ${B})`);
  const a = await open(A, 'Аня');
  const sqA = (s) => a.$$(`#cp-board [data-sq="${s}"]`)[0];

  console.log('\n== вход и лобби');
  await a.M.showTab('games'); await sleep(300);
  const card = a.$$('#games .hub-card[data-tab="chess"]')[0];
  check('карточка «Шахматы» упоминает игру с другом', /с другом/.test(card.textContent), card.textContent);
  card.click(); await sleep(800);
  const modeBtn = a.$$('.ch-mode [data-v="pvp"]')[0];
  check('переключатель «С ботом / С другом»', !!modeBtn && a.$$('.ch-mode .seg-btn').length === 2);
  check('по умолчанию — бот', !a.$('ch-bot').classList.contains('hidden') && a.$('ch-pvp').classList.contains('hidden'));
  modeBtn.click(); await sleep(1200);
  check('«С другом»: лобби видно, бот скрыт', a.$('ch-bot').classList.contains('hidden') && !a.$('ch-pvp').classList.contains('hidden') && !a.$('cp-lobby').classList.contains('hidden'));
  check('пустой список — подсказка', /создай вызов/.test(a.$('cp-lists').textContent), a.$('cp-lists').textContent);
  check('3 контроля времени, рапид по умолчанию', a.$$('#cp-tcs .ch-col').length === 3 && a.$$('#cp-tcs .active')[0].dataset.v === '15m');

  console.log('\n== вызов по ссылке');
  a.$('cp-bet').value = '100000';
  a.$$('#cp-tcs [data-v="5m"]')[0].click(); a.$$('#cp-colors [data-v="w"]')[0].click();
  a.$$('[data-action="cp-create"]')[0].click(); await sleep(1500);
  const links = a.w.__tgLinks || [];
  check('открыто «Поделиться» со ссылкой startapp=chess_КОД', links.length === 1 && /t\.me%2F[^%]+%3Fstartapp%3Dchess_[A-Z0-9]{6}/.test(links[0]), links);
  const code = decodeURIComponent(links[0] || '').match(/chess_([A-Z0-9]{6})/)[1];
  check('вызов в «Твои вызовы — ждут друга»', new RegExp('Вызов ' + code).test(a.$('cp-lists').textContent) && /Блиц 5 мин/.test(a.$('cp-lists').textContent), a.$('cp-lists').textContent);

  console.log('\n== друг открывает ссылку');
  const b = await open(B, 'Боря', '', {}, 'chess_' + code);
  await sleep(1200);
  check('по ссылке открылись шахматы → «С другом»', !b.$('chess').classList.contains('hidden') && !b.$('ch-pvp').classList.contains('hidden'));
  check('диалог: кто вызывает, ставка, приз', !b.$('dialog').classList.contains('hidden') && /Аня/.test(b.$('dialog-title').textContent) && /190\s000/.test(b.$('dialog-text').textContent) && /чёрными/.test(b.$('dialog-text').textContent), b.$('dialog-text').textContent);
  b.$('dialog-ok').click(); await sleep(1500);
  check('партия открыта у друга: он чёрными, доска перевёрнута', !b.$('cp-game').classList.contains('hidden') && b.$$('#cp-board .ch-sq').indexOf(b.$$('#cp-board [data-sq="e7"]')[0]) >= 48);
  check('у друга «Ход соперника», часы 5:00', /Ход соперника/.test(b.$('cp-status').textContent) && /5:00/.test(b.$('cp-bottom').textContent), b.$('cp-status').textContent + ' | ' + b.$('cp-bottom').textContent);

  console.log('\n== партия');
  await a.M.showTab('chess'); await sleep(1500);
  const row = a.$$('#cp-lists .cp-row.turn')[0];
  check('у создателя партия наверху с меткой «Твой ход»', !!row && /Боря/.test(row.textContent) && /Твой ход/.test(row.textContent), a.$('cp-lists').textContent);
  check('бейдж на вкладке «С другом»', a.$('ch-pvp-badge').textContent === '1');
  row.click(); await sleep(1200);
  check('экран партии: 32 фигуры, белые снизу', a.$$('#cp-board .ch-pc').length === 32 && a.$$('#cp-board .ch-sq').indexOf(sqA('e2')) >= 48);
  check('первый ход без часов — подсказка', /первый ход без часов/.test(a.$('cp-status').textContent), a.$('cp-status').textContent);
  sqA('f2').click(); await sleep(100);
  check('выбор f2: подсветка f3/f4', sqA('f3').classList.contains('dot') && sqA('f4').classList.contains('dot'));
  sqA('f3').click(); await sleep(1200);
  check('ход ушёл: f3 в списке ходов, ход соперника', /f3/.test(a.$('cp-moves').textContent) && /Ход соперника/.test(a.$('cp-status').textContent));
  await sleep(3000);
  check('у друга ход появился сам (опрос)', /f3/.test(b.$('cp-moves').textContent) && /Твой ход/.test(b.$('cp-status').textContent), b.$('cp-moves').textContent);
  const sqB = (s) => b.$$(`#cp-board [data-sq="${s}"]`)[0];
  sqB('e7').click(); sqB('e5').click(); await sleep(3500);
  sqA('g2').click(); sqA('g4').click(); await sleep(3500);
  check('часы у белых пошли после первых ходов', /4:5\d|5:00/.test(a.$('cp-bottom').textContent), a.$('cp-bottom').textContent);
  sqB('d8').click(); sqB('h4').click(); await sleep(1500);
  check('мат: у друга «Победа», +190 000', /Победа \(мат\)/.test(b.$('cp-res').textContent) && /190\s000/.test(b.$('cp-res').textContent), b.$('cp-res').textContent);
  await sleep(3000);
  check('у создателя «Поражение (мат)»', /Поражение \(мат\)/.test(a.$('cp-res').textContent), a.$('cp-res').textContent);
  check('кнопки ничьи/сдачи скрыты после конца', a.$('cp-actions').classList.contains('hidden'));
  a.$$('[data-action="cp-back"]')[0].click(); await sleep(1200);
  check('в «Последних партиях» — поражение −100 000', /Поражение/.test(a.$('cp-lists').textContent) && /−100\s000/.test(a.$('cp-lists').textContent), a.$('cp-lists').textContent);

  console.log('\n== вызов по @username, ничья, сдача');
  a.$('cp-bet').value = '50000'; a.$('cp-user').value = '@u7602';
  a.$$('#cp-tcs [data-v="1d"]')[0].click();
  a.$$('[data-action="cp-create"]')[0].click(); await sleep(1500);
  check('личный вызов: без «Поделиться», с пометкой', (a.w.__tgLinks || []).length === 1 && /отправлен лично/.test(a.$('cp-lists').textContent), a.$('cp-lists').textContent);
  b.$$('[data-action="cp-back"]')[0].click(); await sleep(1500);
  check('у друга «Вызовы тебе» с кнопкой «Принять»', /Аня вызывает тебя/.test(b.$('cp-lists').textContent) && b.$$('[data-action="cp-accept"]').length === 1);
  b.$$('[data-action="cp-accept"]')[0].click(); await sleep(800);
  b.$('dialog-ok').click(); await sleep(1500);
  check('принят по кнопке — партия «1 день на ход»', !b.$('cp-game').classList.contains('hidden') && /\d+ ч/.test(b.$('cp-top').textContent + b.$('cp-bottom').textContent));
  const gid2 = (await asUser(B, 'Боря').get('/api/v2/chess/pvp/list')).active[0].id;
  b.$$('[data-action="cp-draw"][data-a="offer"]')[0].click(); await sleep(400); b.$('dialog-ok').click(); await sleep(1200);
  check('у друга: «предложил ничью — ждём»', /ждём ответа/.test(b.$('cp-offer').textContent));
  await a.M.showTab('chess'); await sleep(1200);
  a.$$(`#cp-lists [data-action="cp-open"][data-id="${gid2}"]`)[0].click(); await sleep(1200);
  check('у создателя предложение с кнопками', /предлагает ничью/.test(a.$('cp-offer').textContent) && a.$$('#cp-offer [data-a="accept"]').length === 1);
  a.$$('#cp-offer [data-a="accept"]')[0].click(); await sleep(1200);
  check('ничья — ставка возвращена', /Ничья/.test(a.$('cp-res').textContent) && /50\s000/.test(a.$('cp-res').textContent), a.$('cp-res').textContent);

  const c3 = await asUser(A, 'Аня').post('/api/v2/chess/pvp/create', { bet: 20000, tc: '5m', color: 'w' });
  const g3 = (await asUser(B, 'Боря').post('/api/v2/chess/pvp/accept', { code: c3.game.code })).game.id;
  a.$$('[data-action="cp-back"]')[0].click(); await sleep(1200);
  a.$$(`#cp-lists [data-action="cp-open"][data-id="${g3}"]`)[0].click(); await sleep(1000);
  a.$$('[data-action="cp-resign"]')[0].click(); await sleep(400);
  check('диалог «Сдаться?»', /Сдаться/.test(a.$('dialog-title').textContent));
  a.$('dialog-ok').click(); await sleep(1200);
  check('сдался — «Поражение (сдался)»', /Поражение \(сдался\)/.test(a.$('cp-res').textContent), a.$('cp-res').textContent);

  console.log('\n== время');
  const c4 = await asUser(A, 'Аня').post('/api/v2/chess/pvp/create', { bet: 20000, tc: '5m', color: 'w' });
  const g4 = (await asUser(B, 'Боря').post('/api/v2/chess/pvp/accept', { code: c4.game.code })).game.id;
  await asUser(A, 'Аня').post('/api/v2/chess/pvp/move', { id: g4, move: 'e2e4' });
  await asUser(B, 'Боря').post('/api/v2/chess/pvp/move', { id: g4, move: 'e7e5' });
  sql(`UPDATE chess_pvp SET turn_ts=turn_ts-290 WHERE id=${g4}`);
  b.$$('[data-action="cp-back"]')[0].click(); await sleep(1200);
  b.$$(`#cp-lists [data-action="cp-open"][data-id="${g4}"]`)[0].click(); await sleep(1200);
  check('у соперника часы белых красные (< 30 с)', /low/.test(b.$$('#cp-top .ch-clock')[0].className), b.$('cp-top').innerHTML);
  await sleep(11500);
  check('часы дошли до нуля — «Победа (время вышло)» без участия белых', /Победа \(время вышло\)/.test(b.$('cp-res').textContent), b.$('cp-res').textContent + ' | ' + b.$('cp-top').textContent);

  console.log('\n== режим бота не сломан');
  b.$$('.ch-mode [data-v="bot"]')[0].click(); await sleep(300);
  check('бот: уровни на месте, лобби скрыто', b.$$('#ch-levels .ch-lv').length === 10 && b.$('ch-pvp').classList.contains('hidden') && b.$$('#ch-board .ch-sq').length === 64);

  console.log('\nОшибки JS:', errors.length ? errors.slice(0, 5) : 'нет');
  check('ошибок JS нет', errors.length === 0, errors.slice(0, 3));
  console.log(`\nИтог: ${okc} ✓, ${bad} ✗`);
  process.exit(bad ? 1 : 0);
})();
