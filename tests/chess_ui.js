// UI-проверка «Шахмат» (jsdom): хаб, уровни, доска, ходы, мат, превращение, сдача, возврат 5% сразу после раунда.
// Запуск (свежая база): LOCAL_DB=/tmp/ui/C.db PLUS_BG=0 python tests/serve_local.py,
//   затем LOCAL_DB=/tmp/ui/C.db NODE_PATH=/tmp/ui/node_modules node tests/chess_ui.js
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

async function open(uid, name, query = '', ls = {}) {
  const vc = new VirtualConsole();
  vc.on('jsdomError', (e) => errors.push(`[${uid}] jsdomError: ` + (e.detail || e.message || e)));
  vc.on('error', (...a) => errors.push(`[${uid}] console.error: ` + a.join(' ')));
  const html = (await fetch(BASE + '/').then((r) => r.text())).replace(/<script src="https:\/\/telegram[^>]*><\/script>/, '').replace(/<link[^>]*fonts[^>]*>/g, '');
  const dom = new JSDOM(html, {
    url: BASE + '/' + query, runScripts: 'dangerously', resources: 'usable', pretendToBeVisual: true, virtualConsole: vc,
    beforeParse(w) {
      w.fetch = (u, o) => fetch(new URL(u, BASE), o);
      for (const k in ls) w.localStorage.setItem(k, ls[k]);  // как сохранённый выбор на устройстве
      w.Telegram = { WebApp: { initData: initData(uid, name), initDataUnsafe: {}, ready() {}, expand() {}, setHeaderColor() {}, setBackgroundColor() {}, HapticFeedback: { impactOccurred() {}, notificationOccurred() {} }, openLink() {}, openTelegramLink() {} } };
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

const setMoves = (uid, arr) => sql(`UPDATE chess_games SET moves=REPLACE('[${arr.map((m) => '!' + m + '!').join(',')}]', '!', char(34)) WHERE user_id=${uid}`);

(async () => {
  const uid = 7501;
  await asUser(uid, 'Шахматист').get('/api/me');
  await asUser(777, 'Админ').get('/api/me');
  sql(`UPDATE users SET balance=50000000 WHERE user_id=${uid}`);
  await asUser(777, 'Админ').post('/api/v2/w2/admin/mode', { key: 'cashback' });
  const { w, M, $, $$ } = await open(uid, 'Шахматист');
  await M.loadMe(); await sleep(300);
  const pcs = () => $$('#ch-board .ch-pc').length;
  const sq = (s) => $$(`#ch-board [data-sq="${s}"]`)[0];

  console.log('\n== карточка и экран');
  await M.showTab('games'); await sleep(400);
  const card = $$('#games .hub-card[data-tab="chess"]')[0];
  check('карточка «Шахматы» в хабе игр', !!card && /Шахматы/.test(card.textContent) && /10 уровней/.test(card.textContent) && /x4,5/.test(card.textContent), card && card.textContent);
  card.click(); await sleep(1000);
  check('экран шахмат открыт', !$('chess').classList.contains('hidden'));
  const lv = $$('#ch-levels .ch-lv');
  check('10 уровней с множителями x1,1 … x4,5', lv.length === 10 && /x1,1/.test(lv[0].textContent) && /x4,5/.test(lv[9].textContent) && /Чемпион/.test(lv[9].textContent));
  check('доска: 64 клетки и 32 фигуры в начальной позиции', $$('#ch-board .ch-sq').length === 64 && pcs() === 32);
  check('a1 — тёмное поле, h1 — светлое', sq('a1').classList.contains('dk') && !sq('h1').classList.contains('dk'));
  lv[2].click(); await sleep(100);
  check('выбран уровень 3: «Победа … x1,35»', /x1,35/.test($('ch-win').textContent), $('ch-win').textContent);

  console.log('\n== партия');
  $('ch-bet').value = '1000000';
  $$('[data-action="ch-start"]')[0].click(); await sleep(1200);
  check('партия началась: доска, ставка, приз 1 350 000', !$('ch-game').classList.contains('hidden') && /1\s000\s000/.test($('ch-stake').textContent) && /1\s350\s000/.test($('ch-prize').textContent), $('ch-prize').textContent);
  check('статус «Твой ход»', /Твой ход/.test($('ch-status').textContent), $('ch-status').textContent);
  check('правило на экране выбора: «5 минут на партию»', /5 минут/.test($$('.ch-rule')[0].textContent));
  check('часы «⏱ 5:00»/«4:59» идут на моём ходу', /⏱ (5:00|4:5\d)/.test($('ch-clock').textContent) && $('ch-clock').classList.contains('run'), $('ch-clock').textContent);
  check('белые снизу: e2 в нижней половине', $$('#ch-board .ch-sq').indexOf(sq('e2')) >= 48);
  sq('e2').click(); await sleep(100);
  check('выбор e2: подсветка e3 и e4', sq('e2').classList.contains('sel') && sq('e3').classList.contains('dot') && sq('e4').classList.contains('dot') && !sq('e5').classList.contains('dot'));
  sq('e4').click(); await sleep(2500);
  check('ход e4 и ответ бота: в списке «1. e4 …»', /1\.\s*e4\s+\S+/.test($('ch-moves').textContent), $('ch-moves').textContent);
  check('снова «Твой ход»', /Твой ход/.test($('ch-status').textContent), $('ch-status').textContent);

  console.log('\n== мат боту');
  setMoves(uid, ['e2e4','e7e5','f1c4','b8c6','d1h5','g8f6']);
  await M.showTab('chess'); await sleep(1200);
  check('после возврата на экран партия восстановлена (6 ходов)', /3\.\s*Qh5\s+Nf6/.test($('ch-moves').textContent), $('ch-moves').textContent);
  sq('h5').click(); await sleep(100);
  check('ферзь h5 может бить f7', sq('f7').classList.contains('cap'));
  sq('f7').click(); await sleep(2000);
  check('результат: «Победа (мат)! +1 350 000 PTS»', /Победа \(мат\)! \+1\s350\s000 PTS/.test($('ch-res').textContent), $('ch-res').textContent);
  check('кнопка «Новая партия», «Сдаться» скрыта', !$('ch-again').classList.contains('hidden') && $('ch-resign').classList.contains('hidden'));
  check('последние партии: 🏆 Победа · мат', /Победа · мат/.test($('ch-recent').textContent), $('ch-recent').textContent);

  console.log('\n== превращение пешки');
  $('ch-again').click(); await sleep(200);
  check('«Новая партия» — снова выбор уровня', !$('ch-setup').classList.contains('hidden'));
  $('ch-bet').value = '1000';
  $$('[data-action="ch-start"]')[0].click(); await sleep(1200);
  setMoves(uid, ['a2a4','b7b5','a4b5','a7a6','b5a6','c8b7','a6a7','g8f6']);
  await M.showTab('chess'); await sleep(1200);
  sq('a7').click(); await sleep(100); sq('b8').click(); await sleep(200);
  const promo = $$('#ch-promo [data-action="ch-promo"][data-u]').filter((b) => b.dataset.u);
  check('окно превращения: 4 фигуры', !$('ch-promo').classList.contains('hidden') && promo.length === 4);
  promo.find((b) => b.dataset.u === 'a7b8n').click(); await sleep(2500);
  check('превращение в коня: «axb8=N» в списке ходов', /axb8=N/.test($('ch-moves').textContent), $('ch-moves').textContent);

  console.log('\n== сдаться и возврат 5% (Неделя возврата)');
  sql(`UPDATE chess_games SET bet=2000000 WHERE user_id=${uid}`);
  await M.showTab('chess'); await sleep(1200);
  $('ch-resign').click(); await sleep(300);
  check('диалог «Сдаться?» со ставкой', /Сдаться/.test($('dialog-title').textContent) && /2\s000\s000/.test($('dialog-text').textContent), $('dialog-text').textContent);
  $('dialog-ok').click(); await sleep(800);
  check('поражение: «ставка сгорела»', /Поражение \(сдался\)/.test($('ch-res').textContent), $('ch-res').textContent);
  let seen = '';
  for (let i = 0; i < 16 && !/Неделя возврата/.test(seen); i++) { await sleep(500); seen = $('toast').textContent; }
  check('сразу всплыло «💸 Неделя возврата: 5% проигрыша: +100 000 PTS»', /Неделя возврата.*\+100\s000 PTS/.test(seen), seen);

  console.log('\n== время вышло');
  $('ch-again').click(); await sleep(200);
  $$('[data-action="ch-start"]')[0].click(); await sleep(1500);
  sql(`UPDATE chess_games SET turn_ts=turn_ts-290 WHERE user_id=${uid}`);
  await M.showTab('chess'); await sleep(1200);
  check('меньше 30 секунд — часы красные', $('ch-clock').classList.contains('low') && /⏱ 0:[01]\d/.test($('ch-clock').textContent), $('ch-clock').textContent);
  sql(`UPDATE chess_games SET turn_ts=turn_ts-15 WHERE user_id=${uid}`);
  await M.showTab('chess'); await sleep(2500);
  check('часы дошли до 0:00 — «Время вышло — поражение»', /Время вышло/.test($('ch-res').textContent) && /0:00/.test($('ch-clock').textContent), $('ch-res').textContent + ' | ' + $('ch-clock').textContent);
  check('партия закрыта на сервере', (await asUser(uid, 'Шахматист').get('/api/v2/chess/state')).active === false);

  console.log('\n== игра за чёрных');
  $('ch-again').click(); await sleep(200);
  $$('#ch-colors [data-v="b"]')[0].click(); lv[0].click();
  $$('[data-action="ch-start"]')[0].click(); await sleep(1500);
  check('за чёрных доска перевёрнута: e7 внизу, бот уже сходил', $$('#ch-board .ch-sq').indexOf(sq('e7')) >= 48 && /1\.\s*\S+/.test($('ch-moves').textContent), $('ch-moves').textContent);
  await asUser(uid, 'Шахматист').post('/api/v2/chess/resign');

  console.log('\nОшибки JS:', errors.length ? errors.slice(0, 5) : 'нет');
  check('ошибок JS нет', errors.length === 0, errors.slice(0, 3));
  console.log(`\nИтог: ${okc} ✓, ${bad} ✗`);
  process.exit(bad ? 1 : 0);
})();
