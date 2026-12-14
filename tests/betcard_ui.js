// UI-проверка (jsdom): арт по виду спорта в карточке ставки, блок «Движение кэфов» у live-ставки, без выкупа у фрибета,
// победитель завершённой карты в Dota 2 Live (экран матча и список).
// Запуск (свежая база): LOCAL_DB=/tmp/ui/D.db python tests/betcard_serve.py,
//   затем LOCAL_DB=/tmp/ui/D.db NODE_PATH=/tmp/ui/node_modules node tests/betcard_ui.js
const { JSDOM, VirtualConsole } = require('jsdom');
const crypto = require('crypto');
const fs = require('fs');
const { execSync } = require('child_process');
const BASE = 'http://127.0.0.1:8123';
const DB = process.env.LOCAL_DB || '/tmp/ui/D.db';
const STATE = process.env.BC_STATE || '/tmp/ui/bc_state.json';
const PY = process.env.PY || '/tmp/venv/bin/python';
const UID = 7961;
const py = (code) => execSync(`${PY} -c "${code.replace(/"/g, '\\"')}"`).toString().trim();

function seed() {
  return JSON.parse(py(`
import sqlite3, json, datetime as D
c = sqlite3.connect('${DB}'); now = D.datetime.now(D.timezone.utc)
f = lambda m: (now + D.timedelta(minutes=m)).strftime('%Y-%m-%dT%H:%M:%S+00:00')
ids = {}
for k, sport, title, m, st, o1, o2 in (('fb', 'Футбол', 'Arsenal — Chelsea', 600, 'open', 2.0, 3.5), ('cs', 'CS2', 'FaZe Clan — Natus Vincere', -30, 'closed', 1.9, 1.95),
                                        ('dota', 'Dota 2', 'Team Spirit — Tundra Esports', -60, 'closed', 1.7, 2.1)):
    cur = c.execute("INSERT INTO events (sport, title, starts_at, status, odds_1, odds_x, odds_2, created_at) VALUES (?,?,?,?,?,NULL,?,?)", (sport, title, f(m), st, o1, o2, f(0)))
    ids[k] = cur.lastrowid
    h, a = title.split(' — ')
    c.execute("INSERT INTO feed_events (event_id, source, ext_id, league, sport_path, home, away, starts_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?)", (cur.lastrowid, 'panda', 'ps:x:%d' % cur.lastrowid, 'IEM', 'panda/x', h, a, f(m), f(0)))
c.execute("INSERT INTO predictions (user_id, event_id, choice, points, locked_odds, status, created_at) VALUES (?,?,?,?,?,?,?)", (${UID}, ids['fb'], '1', 20000, 2.0, 'pending', f(-5)))
c.execute("INSERT INTO predictions (user_id, event_id, choice, points, locked_odds, status, created_at) VALUES (?,?,?,?,?,?,?)", (${UID}, ids['fb'], '2', 15000, 3.5, 'pending', f(-4)))
ids['fbp'] = c.execute("SELECT MAX(id) FROM predictions").fetchone()[0]
c.execute("INSERT INTO w1_freebets (user_id, amount, source, note, status, created_at, expires_at, bet_kind, bet_id) VALUES (?,?,?,?,?,?,?,?,?)", (${UID}, 15000, 'admin', 't', 'used', f(-4), f(9000), 'single', ids['fbp']))
fbid = c.execute("SELECT MAX(id) FROM w1_freebets").fetchone()[0]
c.execute("INSERT INTO w1_fb_bets (user_id, kind, bet_id, freebet_id, amount, created_at) VALUES (?,?,?,?,?,?)", (${UID}, 'single', ids['fbp'], fbid, 15000, f(-4)))
c.execute("INSERT INTO cs_live_bets (user_id, event_id, market, pick, team, label, map_no, amount, odds, created_at) VALUES (?,?,?,?,?,?,?,?,?,?)", (${UID}, ids['cs'], 'match', 'away', 'Natus Vincere', 'Natus Vincere — победа в матче', 1, 10000, 2.5, f(-3)))
c.execute("INSERT INTO dota_map_results (event_id, map_no, winner, source, created_at) VALUES (?,?,?,?,?)", (ids['dota'], 1, 'away', 'fonbet', f(0)))
c.execute("UPDATE users SET balance=5000000 WHERE user_id=${UID}")
c.commit(); print(json.dumps(ids))`));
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
const until = async (f, ms = 6000) => { for (let t = 0; t < ms; t += 100) { if (f()) return true; await sleep(100); } return false; };

(async () => {
  await fetch(BASE + '/api/me', { headers: { 'X-Telegram-Init-Data': initData(UID, 'Билет') } });
  const ids = seed();
  const csGame = (p) => ({ event_id: ids.cs, title: 'FaZe Clan — Natus Vincere', league: 'IEM', home: { name: 'FaZe Clan', logo: null }, away: { name: 'Natus Vincere', logo: null },
    maps: [1, 0], map_no: 2, rounds: [9, 4], best_of: 3, open: true, age: 1, max: 10000000, min: 100, delay: 5,
    markets: [{ key: 'map', title: 'Победа на карте 2', open: true, reason: null, p: 0.7, odds: { home: 1.32, away: 3.08 } },
      { key: 'match', title: 'Победа в матче', open: true, reason: null, p, odds: { home: 1.15, away: 4.6 } }] });
  const dotaEnded = { id: '7001', league: 'DreamLeague', time: 2300, lead: 9000, best_of: 3, spectators: 500, detailed: false, delay: 0, data_age: 1,
    event: { id: ids.dota, title: 'Team Spirit — Tundra Esports', status: 'closed', swap: false },
    radiant: { name: 'Team Spirit', score: 30, series_wins: 0, players: [], picks: [], bans: [], logo: null, net_worth: null, towers: null, barracks: null },
    dire: { name: 'Tundra Esports', score: 20, series_wins: 0, players: [], picks: [], bans: [], logo: null, net_worth: null, towers: null, barracks: null }, live: null };
  const write = (p) => fs.writeFileSync(STATE, JSON.stringify({ cs: { [ids.cs]: csGame(p) }, dota_games: {}, dota_ended: { 7001: dotaEnded },
    dota_events: [{ id: ids.dota, title: 'Team Spirit — Tundra Esports', status: 'closed', starts_at: new Date(Date.now() - 3600e3).toISOString().replace(/\.\d+Z$/, '+00:00'), league: 'DreamLeague' }] }));
  write(0.8);

  const vc = new VirtualConsole();
  vc.on('jsdomError', (e) => { const m = String(e.detail || e.message || e); if (!/Could not load (img|image)|steamstatic|x\/gg/.test(m)) errors.push('jsdomError: ' + m); });
  vc.on('error', (...a) => errors.push('console.error: ' + a.join(' ')));
  const html = (await fetch(BASE + '/').then((r) => r.text())).replace(/<script src="https:\/\/telegram[^>]*><\/script>/, '').replace(/<link[^>]*fonts[^>]*>/g, '');
  const dom = new JSDOM(html, {
    url: BASE + '/', runScripts: 'dangerously', resources: 'usable', pretendToBeVisual: true, virtualConsole: vc,
    beforeParse(w) {
      w.fetch = (u, o) => fetch(new URL(u, BASE), o);
      w.Telegram = { WebApp: { initData: initData(UID, 'Билет'), initDataUnsafe: {}, ready() {}, expand() {}, setHeaderColor() {}, setBackgroundColor() {}, HapticFeedback: { impactOccurred() {}, notificationOccurred() {}, selectionChanged() {} }, openLink() {}, openTelegramLink() {} } };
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
  const click = (el) => el && el.dispatchEvent(new w.MouseEvent('click', { bubbles: true }));
  const card = $('bet-card');
  const openHist = async (re) => {
    await M.showTab('history'); await sleep(1200);
    const h = $$('#history-list .hist').find((x) => re.test(x.textContent));
    click(h); await sleep(400);
    return h;
  };
  const closeCard = async () => { click(d.querySelector('[data-action="bet-close"]')); await sleep(200); };

  console.log('\n== Карточка: арт по виду спорта');
  await openHist(/Кф 2\.00[\s\S]*Arsenal/);
  const art = card.querySelector('#bet-card-banner .bc-art');
  check('футбол: картинка мяча в шапке (не эмодзи)', card.classList.contains('bc-art-on') && art && art.tagName === 'IMG' && /betart\/football\.webp/.test(art.getAttribute('src')), card.className);
  check('дизайн «билета» включён', card.classList.contains('bc-x'));
  check('обычная ставка: кнопка выкупа видна', !$('bet-cashout-btn').classList.contains('hidden'));
  check('нет live-блока у футбола', !$('bc-move'));
  await closeCard();

  console.log('\n== Фрибет: без выкупа');
  const fh = $$('#history-list .hist').find((x) => /Кф 3\.50/.test(x.textContent));
  check('в списке истории у фрибета нет плашки «Выкуп»', fh && !/Выкуп/.test(fh.textContent), fh && fh.textContent.replace(/\s+/g, ' '));
  click(fh); await sleep(500);
  check('в карточке фрибета нет кнопки выкупа', $('bet-cashout-btn').classList.contains('hidden'));
  await closeCard();

  console.log('\n== Live-ставка CS2: движение кэфов');
  await openHist(/CS2 · Live/);
  await until(() => $('bc-move') && /Движение кэфов/.test($('bc-move').textContent));
  const mv = $('bc-move');
  const art2 = card.querySelector('.bc-art');
  check('CS2: АК в шапке', art2 && /cs2\.webp/.test(art2.getAttribute('src')));
  check('блок «LIVE · Движение кэфов» со счётом «Карты 1:0 · идёт 2-я · раунды 9:4»', mv && /LIVE/.test(mv.textContent) && /Карты\s*1:0/.test(mv.textContent) && /раунды\s*9:4/.test(mv.textContent),
    mv && mv.textContent.replace(/\s+/g, ' '));
  const rows = mv ? [...mv.querySelectorAll('.bc-mv-row')] : [];
  const navi = rows.find((r) => r.classList.contains('mine'));
  check('строка NaVi (твой исход ★): 2.50 → выше, ▲ красным', navi && /Natus Vincere/.test(navi.textContent) && navi.classList.contains('up') && /2\.50/.test(navi.textContent) && navi.querySelector('em.up'),
    navi && navi.outerHTML);
  const faze = rows.find((r) => /FaZe/.test(r.textContent) && !r.classList.contains('mine') && r.closest('.bc-mv-mk').querySelector('.bc-mv-t').textContent.includes('Победа в матче'));
  check('строка FaZe: кэф упал ▼ зелёным', faze && faze.classList.contains('down') && faze.querySelector('em.down'), faze && faze.outerHTML);
  check('итог: «Кэф на Natus Vincere вырос … шансы упали»', /Кэф на\s*Natus Vincere\s*вырос/.test(mv.textContent) && /шансы твоего исхода упали/i.test(mv.textContent));
  check('полоса шансов 80% / 20%', /80%/.test(mv.querySelector('.bc-mv-bar').textContent));
  write(0.15);   // NaVi пошла вперёд
  await until(() => /Кэф на\s*Natus Vincere\s*упал/.test($('bc-move').textContent), 8000);
  check('через 5 с без перезапуска: кэф на NaVi упал — шансы выросли', /Кэф на\s*Natus Vincere\s*упал/.test($('bc-move').textContent) && $('bc-move').querySelector('.bc-mv-row.mine.down'));
  await closeCard();
  await openHist(/Кф 2\.00[\s\S]*Arsenal/);
  check('другая карточка после live — блок убран, арт сменился', !$('bc-move') && /football/.test(card.querySelector('.bc-art').getAttribute('src')));
  await closeCard();

  console.log('\n== Dota 2 Live: победитель карты');
  await M.showTab('dotalive'); await sleep(1200);
  const lc = $$('#dotalive [data-action="dl-open"]')[0];
  check('список: «🏆 Карта 1: победа Tundra Esports»', lc && /Карта 1: победа Tundra Esports/.test($('dotalive').textContent), $('dotalive').textContent.replace(/\s+/g, ' ').slice(0, 300));
  click(lc); await sleep(1500);
  const board = d.querySelector('#dotalive .dl-board');
  check('экран матча: «Карту 1 выиграла Tundra Esports (Dire)»', board && /Карту 1 выиграла\s*Tundra Esports/.test(board.textContent) && /Dire/.test(board.querySelector('.dl-winner').textContent),
    board && board.textContent.replace(/\s+/g, ' '));
  check('у победителя «🏆 Победа», проигравший приглушён', board && board.querySelector('.dl-bt.dl-won') && /Победа/.test(board.querySelector('.dl-bt.dl-won').textContent) && board.querySelector('.dl-bt.dl-lost'));
  check('часы: «Карта 1 завершена», счёт 30:20 на месте', /Карта 1 завершена/.test(board.textContent) && /30\s*:\s*20/.test(board.querySelector('.dl-big').textContent));

  console.log('\n== Ошибки страницы');
  check('без ошибок JS', !errors.length, errors.slice(0, 5));
  console.log(`\nИтог: ${okc} ✓, ${bad} ✗`);
  process.exit(bad ? 1 : 0);
})().catch((e) => { console.log('✗ FAIL crash', e); process.exit(1); });
