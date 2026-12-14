// UI-проверка (jsdom) 📺 трансляций: кнопка на карточках ленты, закреплённый плеер (Twitch с parent=, выбор языка, свернуть,
// не перезапускается при перерисовке CS2 live), кнопка в CS2 live и Dota 2 Live, ручные ссылки админа.
// Запуск (свежая база): LOCAL_DB=/tmp/ui/S.db python tests/streams_serve.py,
//   затем LOCAL_DB=/tmp/ui/S.db NODE_PATH=/tmp/ui/node_modules node tests/streams_ui.js
const { JSDOM, VirtualConsole } = require('jsdom');
const crypto = require('crypto');
const fs = require('fs');
const { execSync } = require('child_process');
const BASE = 'http://127.0.0.1:8123';
const DB = process.env.LOCAL_DB || '/tmp/ui/S.db';
const STATE = process.env.STM_STATE || '/tmp/ui/stm_state.json';
const PY = process.env.PY || '/tmp/venv/bin/python';
const UID = 7962, ADM = 777;
const py = (code) => execSync(`${PY} -c "${code.replace(/"/g, '\\"')}"`).toString().trim();

function seed() {
  return JSON.parse(py(`
import sqlite3, json, datetime as D
c = sqlite3.connect('${DB}'); now = D.datetime.now(D.timezone.utc)
f = lambda m: (now + D.timedelta(minutes=m)).strftime('%Y-%m-%dT%H:%M:%S+00:00')
ids = {}
for k, sport, title, m, st, ext in (('soon', 'CS2', 'Vitality — MOUZ', 30, 'open', 'ps:csgo:9002'), ('cs', 'CS2', 'FaZe Clan — Natus Vincere', -30, 'closed', 'ps:csgo:9001'),
                                    ('dota', 'Dota 2', 'Team Spirit — Tundra Esports', -60, 'closed', 'ps:dota2:8001'), ('none', 'Dota 2', 'Liquid — Falcons', 20, 'open', 'ps:dota2:8002'),
                                    ('fb', 'Футбол', 'Arsenal — Chelsea', 40, 'open', 'espn:x:1')):
    cur = c.execute("INSERT INTO events (sport, title, starts_at, status, odds_1, odds_x, odds_2, created_at) VALUES (?,?,?,?,?,NULL,?,?)", (sport, title, f(m), st, 1.9, 1.95, f(0)))
    ids[k] = cur.lastrowid
    h, a = title.split(' — ')
    c.execute("INSERT INTO feed_events (event_id, source, ext_id, league, sport_path, home, away, starts_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?)", (cur.lastrowid, 'panda', ext, 'IEM', 'panda/x', h, a, f(m), f(0)))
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

async function page(uid, name, opened) {
  const vc = new VirtualConsole();
  vc.on('jsdomError', (e) => { const m = String(e.detail || e.message || e); if (!/Could not load (img|image|iframe)|steamstatic|x\/gg|twitch|kick|youtube/.test(m)) errors.push(`[${uid}] jsdomError: ` + m); });
  vc.on('error', (...a) => errors.push(`[${uid}] console.error: ` + a.join(' ')));
  const html = (await fetch(BASE + '/').then((r) => r.text())).replace(/<script src="https:\/\/telegram[^>]*><\/script>/, '').replace(/<link[^>]*fonts[^>]*>/g, '');
  const dom = new JSDOM(html, {
    url: BASE + '/', runScripts: 'dangerously', resources: 'usable', pretendToBeVisual: true, virtualConsole: vc,
    beforeParse(w) {
      w.fetch = (u, o) => fetch(new URL(u, BASE), o);
      w.Telegram = { WebApp: { initData: initData(uid, name), initDataUnsafe: {}, ready() {}, expand() {}, setHeaderColor() {}, setBackgroundColor() {}, HapticFeedback: { impactOccurred() {}, notificationOccurred() {}, selectionChanged() {} }, openLink(u) { opened.push(u); }, openTelegramLink() {} } };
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
  await fetch(BASE + '/api/me', { headers: { 'X-Telegram-Init-Data': initData(UID, 'Зритель') } });
  await fetch(BASE + '/api/me', { headers: { 'X-Telegram-Init-Data': initData(ADM, 'Админ') } });
  const ids = seed();
  const S = (raw, lang, main = false) => ({ raw_url: raw, language: lang, main, official: true });
  const csGame = { event_id: ids.cs, title: 'FaZe Clan — Natus Vincere', league: 'IEM', home: { name: 'FaZe Clan', logo: null }, away: { name: 'Natus Vincere', logo: null },
    maps: [1, 0], map_no: 2, rounds: [9, 4], best_of: 3, open: true, age: 1, max: 10000000, min: 100, delay: 5,
    markets: [{ key: 'match', title: 'Победа в матче', open: true, reason: null, p: 0.7, odds: { home: 1.3, away: 3.2 } }] };
  const dotaEnded = { id: '7101', league: 'DreamLeague', time: 2300, lead: 9000, best_of: 3, spectators: 500, detailed: false, delay: 0, data_age: 1,
    event: { id: ids.dota, title: 'Team Spirit — Tundra Esports', status: 'closed', swap: false },
    radiant: { name: 'Team Spirit', score: 30, series_wins: 0, players: [], picks: [], bans: [], logo: null, net_worth: null, towers: null, barracks: null },
    dire: { name: 'Tundra Esports', score: 20, series_wins: 0, players: [], picks: [], bans: [], logo: null, net_worth: null, towers: null, barracks: null }, live: null };
  let csRounds = [9, 4];
  const write = () => fs.writeFileSync(STATE, JSON.stringify({
    'csgo|upcoming': { 9002: [S('https://www.twitch.tv/eslcs', 'en', true), S('https://www.twitch.tv/csru_hub', 'ru'), S('https://youtube.com/@eslcs', 'en')] },
    'csgo|running': { 9001: [S('https://kick.com/pgl_cs', 'en', true)] },
    'dota2|running': { 8001: [S('https://www.twitch.tv/dota2ruhub', 'ru', true)] },
    'dota2|upcoming': {},
    cs: { [ids.cs]: { ...csGame, rounds: csRounds } }, dota_games: {}, dota_ended: { 7101: dotaEnded },
    dota_events: [{ id: ids.dota, title: 'Team Spirit — Tundra Esports', status: 'closed', starts_at: new Date(Date.now() - 3600e3).toISOString().replace(/\.\d+Z$/, '+00:00'), league: 'DreamLeague' }],
  }));
  write();

  const opened = [];
  const w = await page(UID, 'Зритель', opened);
  const d = w.document, M = w.MSP;
  const $ = (id) => d.getElementById(id), $$ = (s) => [...d.querySelectorAll(s)];
  const click = (el) => el && el.dispatchEvent(new w.MouseEvent('click', { bubbles: true }));
  const card = (id) => d.querySelector(`#event-list .match[data-id="${id}"]`);
  await M.streams.load(true); await sleep(2500); await M.streams.load(true);   // первый запрос запускает фоновую загрузку PandaScore
  await until(() => card(ids.soon) && card(ids.soon).querySelector('.stm-btn'), 8000);

  console.log('\n== Лента: кнопка «Смотреть эфир»');
  const b = card(ids.soon) && card(ids.soon).querySelector('.stm-btn');
  check('CS2 через 30 мин: «📺 Смотреть эфир · RU · 3 эфира»', b && /Смотреть эфир/.test(b.textContent) && /RU/.test(b.textContent) && /3 эфира/.test(b.textContent), b && b.textContent);
  check('кнопка стоит перед «ИИ-анализ»', b && b.nextElementSibling && b.nextElementSibling.classList.contains('ai-btn'));
  check('у футбола и у матча без эфира кнопки нет (не админ)', card(ids.fb) && !card(ids.fb).querySelector('.stm-btn') && card(ids.none) && !card(ids.none).querySelector('.stm-btn'));

  console.log('\n== Плеер');
  click(b); await until(() => $('stm-dock') && !$('stm-dock').classList.contains('hidden'));
  const dock = $('stm-dock');
  let ifr = dock && dock.querySelector('iframe');
  check('плеер открылся, по умолчанию русский эфир (Twitch csru_hub)', ifr && /player\.twitch\.tv\/\?channel=csru_hub/.test(ifr.getAttribute('src')), ifr && ifr.getAttribute('src'));
  check('Twitch: parent= для текущего домена и web.telegram.org', ifr && /parent=127\.0\.0\.1/.test(ifr.src) && /parent=web\.telegram\.org/.test(ifr.src) && /parent=mspbets\.onrender\.com/.test(ifr.src));
  check('iframe: autoplay + fullscreen разрешены', ifr && /autoplay/.test(ifr.getAttribute('allow')) && ifr.hasAttribute('allowfullscreen'));
  const chips = $$('#stm-dock .stm-langs .chip');
  check('переключатель: RU · EN · EN·YouTube', chips.length === 3 && /^RU/.test(chips[0].textContent) && /^EN/.test(chips[1].textContent) && /YouTube/.test(chips[2].textContent), chips.map((c) => c.textContent));
  check('заголовок: матч, площадка, язык', /Vitality — MOUZ/.test($('stm-title').textContent) && /Twitch · RU/.test($('stm-title').textContent));
  check('пометка о задержке эфира', /отстаёт от игры на 1–3 минуты/.test(dock.textContent));
  check('над лентой появился отступ под плеер', !$('stm-spacer').classList.contains('hidden'));
  click(chips[1]); await sleep(150);
  ifr = dock.querySelector('iframe');
  check('EN → эфир eslcs, выбор запомнен', /channel=eslcs/.test(ifr.src) && w.localStorage.getItem('stm-lang') === 'en');
  click($$('#stm-dock .stm-langs .chip')[2]); await sleep(150);
  check('YouTube @handle не встраивается → «Открыть на YouTube ↗»', !dock.querySelector('iframe') && /не встраивается/.test(dock.textContent));
  click(dock.querySelector('.stm-empty [data-action="stream-ext"]'));
  check('«Открыть» → Telegram.openLink с адресом эфира', opened.at(-1) === 'https://youtube.com/@eslcs', opened);
  click($$('#stm-dock .stm-langs .chip')[1]); await sleep(150);
  const keep = dock.querySelector('iframe');
  click(d.querySelector('[data-action="stream-mini"]')); await sleep(150);
  check('«Свернуть» → окошко в углу, видео то же (iframe не пересоздан)', dock.classList.contains('mini') && dock.querySelector('iframe') === keep && $('stm-spacer').classList.contains('hidden'));
  click(d.querySelector('[data-action="stream-mini"]')); await sleep(150);
  check('«Развернуть» обратно', !dock.classList.contains('mini') && dock.querySelector('iframe') === keep);

  console.log('\n== CS2 live в ленте');
  await M.cslive.load();
  await until(() => d.querySelector(`.csl-card[data-e="${ids.cs}"] .stm-btn`), 8000);
  const cb = d.querySelector(`.csl-card[data-e="${ids.cs}"] .stm-btn`);
  check('в карточке CS2 live — кнопка эфира (live-точка)', cb && /Смотреть эфир/.test(cb.textContent) && cb.querySelector('.stm-dot'), cb ? cb.outerHTML : ($('cs-live') || {}).outerHTML + ' | avail=' + JSON.stringify(M.streams.has(ids.cs)) + ' hidden=' + $('matches').className);
  click(cb); await sleep(600);
  ifr = dock.querySelector('iframe');
  check('Kick → player.kick.com/pgl_cs, «Kick · EN»', ifr && /player\.kick\.com\/pgl_cs/.test(ifr.src) && /Kick · EN/.test($('stm-title').textContent), ifr && ifr.src);
  const live = ifr;
  csRounds = [10, 4]; write();
  await sleep(5200); await M.cslive.load();   // кеш cslive 5 с
  await until(() => /10:4/.test((d.querySelector(`.csl-card[data-e="${ids.cs}"]`) || {}).textContent || ''), 9000);
  check('CS2 live перерисовался (раунды 10:4), а плеер не перезапущен', /10:4/.test(d.querySelector(`.csl-card[data-e="${ids.cs}"]`).textContent) && dock.querySelector('iframe') === live);
  check('ни у одной карточки не пропала кнопка после перерисовки', !!d.querySelector(`.csl-card[data-e="${ids.cs}"] .stm-btn`));

  console.log('\n== Dota 2 Live');
  await M.showTab('dotalive'); await sleep(1500);
  check('в списке матчей метка «📺 эфир»', /📺 эфир/.test($('dotalive').textContent), $('dotalive').textContent.replace(/\s+/g, ' ').slice(0, 200));
  click($$('#dotalive [data-action="dl-open"]')[0]); await sleep(1500);
  const db = d.querySelector('#dotalive .stm-btn');
  check('экран матча: кнопка эфира под табло', db && db.previousElementSibling && db.previousElementSibling.classList.contains('dl-board'), db && db.previousElementSibling && db.previousElementSibling.className);
  click(db); await sleep(600);
  check('Dota: русский Twitch dota2ruhub (единственный — без переключателя)', /channel=dota2ruhub/.test(dock.querySelector('iframe').src) && !dock.querySelector('.stm-langs'));
  check('плеер виден и на вкладке Dota 2 Live', !dock.classList.contains('hidden'));
  click(d.querySelector('[data-action="stream-close"]')); await sleep(150);
  check('✕ — плеер закрыт, видео остановлено (iframe удалён), отступ убран', dock.classList.contains('hidden') && !dock.querySelector('iframe') && $('stm-spacer').classList.contains('hidden'));
  check('игроку не видно админ-блока', !/Ссылки на эфир/.test(dock.textContent));

  console.log('\n== Админ: ручная ссылка');
  const ow = [];
  const a = await page(ADM, 'Админ', ow);
  const ad = a.document, A$ = (id) => ad.getElementById(id);
  const aclick = (el) => el && el.dispatchEvent(new a.MouseEvent('click', { bubbles: true }));
  await a.MSP.streams.load(true);
  await until(() => ad.querySelector(`#event-list .match[data-id="${ids.none}"] .stm-btn`), 8000);
  const nb = ad.querySelector(`#event-list .match[data-id="${ids.none}"] .stm-btn`);
  check('админу на матче без эфира — «📺 Добавить эфир (админ)»', nb && /Добавить эфир/.test(nb.textContent), nb && nb.textContent);
  check('у футбола и админу кнопки нет', !ad.querySelector(`#event-list .match[data-id="${ids.fb}"] .stm-btn`));
  aclick(nb); await until(() => A$('stm-dock') && !A$('stm-dock').classList.contains('hidden'));
  check('окно: «Эфира пока нет» и форма ссылки сразу раскрыта', /Эфира пока нет/.test(A$('stm-dock').textContent) && !ad.querySelector('.stm-adm').classList.contains('hidden'));
  A$('stm-url').value = 'live.vkvideo.ru/dota2ru'; A$('stm-lang').value = 'ru';
  aclick(ad.querySelector('[data-action="stream-add"]'));
  await until(() => A$('stm-dock').querySelector('iframe'), 4000);
  const ai = A$('stm-dock').querySelector('iframe');
  check('добавлен VK Видео → плеер live.vkvideo.ru/app/embed/dota2ru', ai && ai.src === 'https://live.vkvideo.ru/app/embed/dota2ru', ai && ai.src);
  check('ссылка в списке со ★ и кнопкой удалить', /★ RU · https:\/\/live\.vkvideo\.ru\/dota2ru/.test(A$('stm-dock').textContent) && ad.querySelector('[data-action="stream-del"]'));
  await until(() => /Смотреть эфир/.test((ad.querySelector(`#event-list .match[data-id="${ids.none}"] .stm-btn`) || {}).textContent || ''), 4000);
  check('кнопка на карточке сменилась на «Смотреть эфир · RU»', /Смотреть эфир · RU/.test(ad.querySelector(`#event-list .match[data-id="${ids.none}"] .stm-btn`).textContent));
  A$('stm-url').value = 'javascript:alert(1)';
  aclick(ad.querySelector('[data-action="stream-add"]')); await sleep(600);
  check('мусор вместо ссылки — ошибка, ничего не добавлено', /не похоже на ссылку/.test(A$('toast').textContent) && ad.querySelectorAll('[data-action="stream-del"]').length === 1, A$('toast').textContent);
  aclick(ad.querySelector('[data-action="stream-del"]'));
  await until(() => /Эфира пока нет/.test(A$('stm-dock').textContent), 4000);
  check('удалена → снова «Эфира пока нет»', /Эфира пока нет/.test(A$('stm-dock').textContent) && !A$('stm-dock').querySelector('iframe'));

  await M.streams.load(true);
  check('игрок: у матча без эфира кнопки нет и после удаления', !(M.streams.has(ids.none)));

  console.log('\n== Ошибки страницы');
  check('без ошибок JS', !errors.length, errors.slice(0, 5));
  console.log(`\nИтог: ${okc} ✓, ${bad} ✗`);
  process.exit(bad ? 1 : 0);
})().catch((e) => { console.log('✗ FAIL crash', e); process.exit(1); });
