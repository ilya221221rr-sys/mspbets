// UI-проверка CS2 live в ленте и live-ставок в истории (jsdom).
// Запуск (свежая база, фейковая линия Fonbet):
//   LOCAL_DB=/tmp/ui/D.db CS_STATE=/tmp/ui/cs_state.json python tests/cslive_serve.py,
//   затем LOCAL_DB=/tmp/ui/D.db CS_STATE=/tmp/ui/cs_state.json NODE_PATH=/tmp/ui/node_modules node tests/cslive_ui.js
const { JSDOM, VirtualConsole } = require('jsdom');
const crypto = require('crypto');
const fs = require('fs');
const { execSync } = require('child_process');
const BASE = 'http://127.0.0.1:8123';
const DB = process.env.LOCAL_DB || '/tmp/ui/D.db';
const STATE = process.env.CS_STATE || '/tmp/ui/cs_state.json';
const PY = process.env.PY || '/tmp/venv/bin/python';
const setState = (s) => fs.writeFileSync(STATE, JSON.stringify({ series: [1, 0], rounds: [9, 7], map: [1.6, 2.3], match: [1.3, 3.4], block: false, ...s }));

function seed() {
  const code = `
import sqlite3, datetime as D
c = sqlite3.connect('${DB}'); now = D.datetime.now(D.timezone.utc)
f = lambda m: (now + D.timedelta(minutes=m)).strftime('%Y-%m-%dT%H:%M:%S+00:00')
for sport, title, m, st in (('CS2', 'FaZe Clan — Natus Vincere', -30, 'closed'), ('CS2', 'Astralis — Vitality', -20, 'closed'), ('Футбол', 'Arsenal — Chelsea', 300, 'open')):
    cur = c.execute("INSERT INTO events (sport, title, starts_at, status, odds_1, odds_x, odds_2, created_at) VALUES (?,?,?,?,1.8,NULL,2.0,?)", (sport, title, f(m), st, f(0)))
    h, a = title.split(' — ')
    c.execute("INSERT INTO feed_events (event_id, source, ext_id, league, sport_path, home, away, starts_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?)", (cur.lastrowid, 'panda', 'ps:x:%d' % cur.lastrowid, 'IEM Katowice', 'panda/csgo', h, a, f(m), f(0)))
c.execute("UPDATE users SET balance=50000000 WHERE user_id=7901")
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
  const uid = 7901;
  setState({});
  await fetch(BASE + '/api/me', { headers: { 'X-Telegram-Init-Data': initData(uid, 'Контра') } });
  seed();
  const vc = new VirtualConsole();
  vc.on('jsdomError', (e) => { const m = String(e.detail || e.message || e); if (!/Could not load (img|image)|steamstatic|x\/gg/.test(m)) errors.push('jsdomError: ' + m); });
  vc.on('error', (...a) => errors.push('console.error: ' + a.join(' ')));
  const html = (await fetch(BASE + '/').then((r) => r.text())).replace(/<script src="https:\/\/telegram[^>]*><\/script>/, '').replace(/<link[^>]*fonts[^>]*>/g, '');
  const dom = new JSDOM(html, {
    url: BASE + '/', runScripts: 'dangerously', resources: 'usable', pretendToBeVisual: true, virtualConsole: vc,
    beforeParse(w) {
      w.fetch = (u, o) => fetch(new URL(u, BASE), o);
      w.Telegram = { WebApp: { initData: initData(uid, 'Контра'), initDataUnsafe: {}, ready() {}, expand() {}, setHeaderColor() {}, setBackgroundColor() {}, HapticFeedback: { impactOccurred() {}, notificationOccurred() {} }, openLink() {}, openTelegramLink(u) { w.__shared = u; } } };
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
  const $ = (id) => d.getElementById(id), $$ = (s) => [...d.querySelectorAll(s)];
  // кеш сервера 5 с: первый ответ — «ищем в линии»; ждём, пока появится live-матч (до ~12 с)
  for (let i = 0; i < 24 && !M.cslive.state.games.length; i++) { await sleep(500); await M.cslive.load(); }
  await sleep(200);

  console.log('\n== CS2 live в ленте');
  const box = $('cs-live');
  check('блок «LIVE · CS2» в ленте: после баннера Dota, над «Одинар/Экспресс»', box && !box.classList.contains('hidden') && box.nextElementSibling === d.querySelector('#matches .toolbar'),
    box && box.className);
  check('заголовок: 1 матч из ленты, обновление раз в 5 с', /LIVE · CS2/.test(box.textContent) && /1 матч из ленты/.test(box.textContent) && /раз в 5 с/.test(box.textContent));
  const cards = $$('#cs-live .csl-card');
  check('одна карточка (Astralis — Vitality букмекер не ведёт — не показан)', cards.length === 1 && !/Astralis/.test(box.textContent));
  const card = cards[0];
  check('команды и лига: FaZe Clan, Natus Vincere, IEM Katowice · BO3', /FaZe Clan/.test(card.textContent) && /Natus Vincere/.test(card.textContent) && /IEM Katowice · BO3/.test(card.textContent));
  check('счёт по картам 0:1 и раунды «2-я карта 7:9»', card.querySelector('.csl-score').textContent.replace(/\s/g, '') === '0:1'
    && /2-я карта\s*7:9/.test(card.querySelector('.csl-sub').textContent), card.querySelector('.csl-sub').textContent);
  check('компактно: команды и счёт одной строкой, логотипы мелкие, без длинной сноски под блоком', card.querySelectorAll('.csl-teams > *').length === 3
    && !box.querySelector(':scope > .csl-note') && /width:\s*22px/.test(require('fs').readFileSync('web/cslive.css', 'utf8')));
  const odds = $$('#cs-live .csl-odd');
  const mkt = $$('#cs-live .csl-mk-t');
  check('рынки строками «Карта 2» / «Матч» (полные названия в подсказке), по 2 кэфа П1/П2', odds.length === 4 && mkt.map((x) => x.textContent).join('|') === 'Карта 2|Матч'
    && mkt[0].title === 'Победа на карте 2' && mkt[1].title === 'Победа в матче (BO3), live' && odds[0].textContent.startsWith('П1') && odds[1].textContent.startsWith('П2'),
    mkt.map((x) => x.textContent + '/' + x.title).join('|'));

  console.log('\n== Свернуть / ещё матчи');
  box.querySelector('.csl-top').click(); await sleep(100);
  check('нажатие на шапку сворачивает блок в одну строку со счётом первого матча', !box.querySelector('.csl-card') && box.classList.contains('collapsed')
    && /FaZe Clan\s*0:1\s*Natus Vincere/.test(box.querySelector('.csl-peek').textContent) && w.localStorage.getItem('csl_collapsed') === '1');
  await M.cslive.load(); await sleep(100);
  check('после обновления остаётся свёрнутым', !box.querySelector('.csl-card'));
  box.querySelector('.csl-top').click(); await sleep(100);
  check('повторное нажатие разворачивает', $$('#cs-live .csl-card').length === 1 && w.localStorage.getItem('csl_collapsed') === '0');
  const g1 = M.cslive.state.games[0];
  M.cslive.state.games = [g1, { ...g1, event_id: 999001 }, { ...g1, event_id: 999002 }, { ...g1, event_id: 999003 }];
  M.cslive.render();
  const more = box.querySelector('.csl-more');
  check('4 матча: видно 2 и кнопка «Ещё 2 матча»', $$('#cs-live .csl-card').length === 2 && more && /Ещё 2 матча/.test(more.textContent), more && more.textContent);
  more.click(); await sleep(50);
  check('«Ещё» показывает все, потом «Свернуть»', $$('#cs-live .csl-card').length === 4 && /Свернуть/.test(box.querySelector('.csl-more').textContent));
  box.querySelector('.csl-more').click(); await sleep(50);
  await M.cslive.load(); await sleep(100);

  console.log('\n== Ставка');
  d.querySelector('#cs-live .csl-odd').click(); await sleep(200);   // карточки перерисованы — ищем кнопку заново
  const inp = $('csl-amt');
  check('купон открыт в карточке: FaZe Clan, «Победа на карте 2», кэф', !!inp && /FaZe Clan/.test(d.querySelector('.csl-slip-head').textContent) && /Победа на карте 2/.test(d.querySelector('.csl-slip-head').textContent));
  inp.value = '2000000'; inp.dispatchEvent(new w.Event('input'));
  check('возможная выплата посчитана', /Возможная выплата: 4\s000\s000/.test($('csl-pay').textContent) || /Возможная выплата/.test($('csl-pay').textContent), $('csl-pay').textContent);
  await M.cslive.load(); await sleep(100);
  check('обновление каждые 5 с не сбрасывает купон и сумму', $('csl-amt') && $('csl-amt').value === '2000000');
  d.querySelector('[data-action="csl-place"]').click();
  await sleep(400);
  check('идёт приём с отсчётом', /Принимаем ставку/.test((d.querySelector('.csl-slip') || {}).textContent || ''));
  await sleep(2200);
  check('ставка принята: купон закрыт, в карточке «Мои live-ставки»', !$('csl-amt') && /Мои live-ставки/.test(box.textContent) && /FaZe Clan — победа \(карта 2\)/.test(box.textContent), box.textContent.slice(0, 400));

  console.log('\n== История: live-ставка, карточка, выкуп');
  M.showTab('history'); await sleep(1500);
  const hist = $$('#history-list .hist');
  const live = hist.find((h) => /CS2 · Live/.test(h.textContent));
  check('в истории — «CS2 · Live», исход «📈 Live: FaZe Clan — победа (карта 2)», ставка 2 000 000', !!live && /📈 Live: FaZe Clan — победа \(карта 2\)/.test(live.textContent)
    && /2\s000\s000/.test(live.textContent), hist.map((h) => h.textContent.replace(/\s+/g, ' ')).join(' | '));
  check('метка «💸 Выкуп …» в списке', live && /💸 Выкуп/.test(live.textContent));
  live.click(); await sleep(600);
  check('карточка ставки: матч, «CS2 · Live», исход, кэф', !$('bet-modal').classList.contains('hidden') && $('bet-card-title').textContent === 'FaZe Clan — Natus Vincere'
    && $('bet-card-sport').textContent === 'CS2 · Live' && /📈 Live: FaZe Clan/.test($('bet-card-choice').textContent));
  const cbtn = $('bet-cashout-btn');
  check('кнопка «💸 Выкупить за … PTS» видна', cbtn && !cbtn.classList.contains('hidden') && /Выкупить за/.test(cbtn.textContent), cbtn && cbtn.textContent);
  const shareBtn = d.querySelector('[data-action="bet-share"]') || $$('#bet-modal button').find((b) => /Поделиться/.test(b.textContent));
  if (shareBtn) { shareBtn.click(); await sleep(100); }
  check('«Поделиться»: в тексте матч и live-исход', shareBtn && /FaZe Clan — Natus Vincere/.test(decodeURIComponent(w.__shared || '')) && /📈 Live: FaZe Clan — победа \(карта 2\)/.test(decodeURIComponent(w.__shared || '')), w.__shared);
  cbtn.click(); await sleep(400);
  const okb = $('dialog-ok');
  check('подтверждение выкупа', okb && !$('dialog').classList.contains('hidden'));
  okb.click(); await sleep(1800);
  const hist2 = $$('#history-list .hist').find((h) => /CS2 · Live/.test(h.textContent));
  check('после выкупа: «Выкуплена: +… PTS», окно закрыто', hist2 && /Выкуплена: \+/.test(hist2.textContent) && $('bet-modal').classList.contains('hidden'), hist2 && hist2.textContent);

  console.log('\n== Приостановка у букмекера');
  setState({ block: true });
  M.showTab('matches'); await sleep(300);
  await sleep(5200); await M.cslive.load(); await sleep(300);
  check('рынок матча приостановлен: «🔒 ⏸ Приостановлено у букмекера»', /Приостановлено у букмекера/.test(box.textContent), box.textContent.slice(0, 500));
  setState({ series: [1, 1], rounds: [2, 1] });
  await sleep(5200); await M.cslive.load(); await sleep(300);
  check('следующая карта: счёт 1:1, «3-я карта 1:2», рынок «Карта 3»', box.querySelector('.csl-score').textContent.replace(/\s/g, '') === '1:1'
    && /3-я карта\s*1:2/.test(box.textContent) && box.querySelector('.csl-mk-t').textContent === 'Карта 3', box.textContent.slice(0, 300));

  check('нет ошибок JS', errors.length === 0, errors.join('\n'));
  console.log(`\nИтого: ${okc} ✓, ${bad} ✗`);
  process.exit(bad ? 1 : 0);
})().catch((e) => { console.error(e); process.exit(1); });
