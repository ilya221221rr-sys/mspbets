/* ==========================================================
   MSPBETS — 🔴 «Dota 2 Live» (extras/dotalive.py).
   Баннер над лентой матчей → список идущих матчей Dota 2 ИЗ ЛЕНТЫ СТАВОК → экран матча:
   счёт, время, серия, преимущество по золоту (график), башни/бараки/Рошан, мини-карта с героями,
   пики и баны, таблица игроков (K/D/A, добивания, золото, уровень, предметы).
   Экран матча обновляется с частотой кеша сервера (Steam — 5 с, OpenDota — 45 с), список — раз в 5 с,
   баннер — раз в минуту; только пока экран открыт и приложение на переднем плане.
   app.js не трогаем: баннер вставляется в #matches, вкладка — через MSP.tabs.
   ========================================================== */
(() => {
  'use strict';
  const M = window.MSP;
  if (!M || !M.U) return;
  const { api, fail, fmt, esc, haptic } = M;
  const $ = (id) => document.getElementById(id);
  const main = document.querySelector('main.main');
  const matches = $('matches');
  if (!main || !matches) return;

  const CDN = 'https://cdn.cloudflare.steamstatic.com/apps/dota2/images/dota_react/';
  const LIST_POLL = 10000, BANNER_POLL = 60000;   // опрос списка — раз в 10 с (сервер кэширует /api/events 10 с)
  // экран матча: как часто обновляется кеш сервера (refresh из ответа: Steam 5 с, OpenDota 45 с), но не чаще 5 с
  const matchPoll = () => Math.max(5, Number((DL.game || {}).refresh) || 15) * 1000;
  const curPoll = () => (DL.view === 'match' ? matchPoll() : LIST_POLL);
  const DL = { view: 'list', id: null, list: null, game: null, got: 0, timer: 0, tick: 0, bannerTimer: 0, constP: null, mapP: null, busy: false,
    slip: null, odds: {}, my: null, myAt: 0, myEv: 0, placing: false };

  // ---------- справочник героев/предметов (лениво, ~25 КБ) ----------
  // + координаты объектов карты текущего патча (web/dotamap.js, ~3 КБ; картинка карты кешируется на неделю)
  function loadScript(src, ready, key) {
    if (ready()) return Promise.resolve();
    if (!DL[key]) {
      DL[key] = new Promise((res) => {
        const s = document.createElement('script');
        s.src = src; s.async = true;
        s.onload = () => res(); s.onerror = () => { DL[key] = null; res(); };
        document.head.appendChild(s);
      });
    }
    return DL[key];
  }
  const loadConst = () => Promise.all([loadScript('/web/dotaconst.js', () => window.DOTA_CONST, 'constP'),
    loadScript('/web/dotamap.js', () => window.DOTA_MAP, 'mapP')]);
  const hero = (id) => ((window.DOTA_CONST || {}).heroes || {})[id] || null;
  const item = (id) => ((window.DOTA_CONST || {}).items || {})[id] || null;
  const heroName = (id) => (hero(id) || ['Герой #' + id])[0];
  const heroIcon = (id, cls) => {
    const h = hero(id);
    if (!id) return `<i class="dl-hico empty ${cls || ''}"></i>`;
    return h ? `<img class="dl-hico ${cls || ''}" src="${CDN}heroes/icons/${esc(h[1])}.png" alt="" title="${esc(h[0])}" loading="lazy" referrerpolicy="no-referrer">`
      : `<i class="dl-hico empty ${cls || ''}" title="${esc(heroName(id))}"></i>`;
  };
  const heroPic = (id) => {
    const h = hero(id);
    return h ? `<img class="dl-hpic" src="${CDN}heroes/${esc(h[1])}.png" alt="" loading="lazy" referrerpolicy="no-referrer">` : '<i class="dl-hpic empty"></i>';
  };
  const itemIcon = (id) => {
    const it = id ? item(id) : null;
    return it ? `<img class="dl-item" src="${CDN}items/${esc(it[1])}.png" alt="" title="${esc(it[0])}" loading="lazy" referrerpolicy="no-referrer">` : '<i class="dl-item empty"></i>';
  };

  // ---------- форматирование ----------
  const clock = (s) => { s = Math.round(s || 0); const neg = s < 0; s = Math.abs(s); return (neg ? '-' : '') + Math.floor(s / 60) + ':' + String(s % 60).padStart(2, '0'); };
  const kfmt = (n) => { const a = Math.abs(n || 0); return a >= 1000 ? (a / 1000).toFixed(a >= 10000 ? 0 : 1).replace('.0', '') + 'k' : String(a); };
  const tname = (s, side) => (s && s.name) || (side === 'r' ? 'Radiant' : 'Dire');
  const initials = (n) => String(n || '?').replace(/[^\p{L}\p{N}\s]/gu, '').trim().split(/\s+/).filter(Boolean).map((w) => w[0]).join('').slice(0, 2).toUpperCase() || '?';
  const logo = (s, side) => (s.logo && /^https?:\/\//.test(s.logo)
    ? `<span class="dl-logo ${side}"><img src="${esc(s.logo)}" alt="" loading="lazy" referrerpolicy="no-referrer" onerror="this.parentNode.textContent='${esc(initials(tname(s, side)))}'"></span>`
    : `<span class="dl-logo ${side}">${esc(initials(tname(s, side)))}</span>`);
  const series = (g) => {
    const bo = g.best_of ? `BO${g.best_of}` : '';
    const sw = (g.radiant.series_wins || g.dire.series_wins) ? `серия ${g.radiant.series_wins}:${g.dire.series_wins}` : '';
    return [bo, sw].filter(Boolean).join(' · ');
  };
  const leadPill = (g) => {
    if (g.lead == null) return '';
    if (Math.abs(g.lead) < 300) return '<span class="dl-lead even">Золото ровно</span>';
    const r = g.lead > 0;
    return `<span class="dl-lead ${r ? 'r' : 'd'}">${esc(tname(r ? g.radiant : g.dire, r ? 'r' : 'd'))} +${kfmt(g.lead)}</span>`;
  };
  const curTime = (g, ended) => (ended || !g.time ? g.time : g.time + (Date.now() - DL.got) / 1000);

  // ---------- баннер над лентой ----------
  const banner = document.createElement('button');
  banner.type = 'button'; banner.className = 'dl-banner hidden'; banner.dataset.tab = 'dotalive';
  matches.insertBefore(banner, matches.querySelector('.toolbar') || $('event-list'));

  function plural(n) { const a = n % 10, b = n % 100; return a === 1 && b !== 11 ? 'матч' : a >= 2 && a <= 4 && (b < 12 || b > 14) ? 'матча' : 'матчей'; }
  async function loadBanner() {
    if (document.hidden || matches.classList.contains('hidden')) return;
    try {
      const d = await api('/api/v2/dotalive/count');
      if (!d.total) { banner.classList.add('hidden'); return; }
      const t = d.top[0];
      const sub = d.live ? `${d.live} ${plural(d.live)} из ленты идут прямо сейчас` : `${d.total} ${plural(d.total)} из ленты вот-вот начнутся`;
      banner.innerHTML = `<span class="dl-dot"></span><span class="dl-b-txt"><b>LIVE · Dota 2</b><small>${sub}</small></span>
        ${t ? `<span class="dl-b-top">${esc(tname(t.radiant, 'r'))} <b>${t.state === 'soon' ? 'vs' : t.radiant.score + ':' + t.dire.score}</b> ${esc(tname(t.dire, 'd'))}</span>` : ''}<span class="dl-b-go">›</span>`;
      banner.classList.remove('hidden');
    } catch (_) { /* баннер не обязателен */ }
  }
  loadBanner();
  DL.bannerTimer = setInterval(loadBanner, BANNER_POLL);
  document.addEventListener('visibilitychange', () => { if (!document.hidden) { loadBanner(); if (!sec.classList.contains('hidden')) refresh(); } });

  // ---------- экран ----------
  const sec = document.createElement('section');
  sec.id = 'dotalive'; sec.className = 'panel hidden';
  sec.innerHTML = `<button class="back" type="button" data-tab="matches">← Матчи</button>
    <div class="panel-head"><h2><span class="dl-dot"></span> Dota 2 Live</h2><p>Матчи Dota 2 из ленты ставок в прямом эфире: счёт, золото, карта, герои — и live-ставки</p></div>
    <div id="dl-body"></div>`;
  main.insertBefore(sec, $('history') || null);
  const body = () => $('dl-body');

  function footer(d) {
    const src = d.source === 'steam' ? 'Steam' : d.source === 'opendota' ? 'OpenDota' : '—';
    const g = DL.view === 'match' && d.game ? d.game : null;
    const lag = g && g.delay ? `задержка данных ${delayTxt(g.delay)} (задаёт организатор турнира)` : 'задержку данных задаёт организатор турнира (обычно 2–15 мин)';
    const fast = g && g.rt ? ' (+ быстрые данные realtime)' : '';
    const age = g && g.data_age != null && !(DL.game || {}).ended ? ` · данные менялись ${g.data_age} с назад` : '';
    return `<div class="rtp-note">Данные: ${src}${fast} · ${lag} · обновление каждые ${Math.round(curPoll() / 1000)} с${age}</div>`;
  }
  const delayTxt = (s) => (s < 90 ? `~${s} с` : `~${Math.round(s / 60)} мин`);
  // данные Steam идут с задержкой DotaTV, официальный стрим — почти без неё: честно предупреждаем
  const lagCard = (g, ended) => (!ended && g.delay >= 180 ? `<div class="gcard dl-lag">⏱ <div><b>Данные отстают от трансляции на ${delayTxt(g.delay)}</b>
    <small>Так настроил организатор турнира (задержка DotaTV). Счёт, золото и карта здесь — это игра ${delayTxt(g.delay)} назад; официальный стрим идёт почти без задержки.</small></div></div>` : '');

  // ---------- 🔧 проверка источников кэфов с сервера (только админ, extras/oddsprobe.py) ----------
  const isAdmin = () => !!(M.state && M.state.me && M.state.me.is_admin);
  // Панель проверки — один постоянный DOM-узел: список матчей перерисовывается каждые 5 с, а проверка идёт до ~20 с,
  // поэтому узел не пересоздаётся, а переносится в новую разметку (результат, поле копирования и выделение сохраняются).
  const probeBtn = () => (isAdmin() ? '<div id="dl-probe-slot"></div>' : '');
  function probeEl() {
    if (!DL.probeEl) {
      DL.probeEl = document.createElement('div');
      DL.probeEl.className = 'dl-probe-wrap';
      DL.probeEl.innerHTML = '<button type="button" class="btn dl-probe-btn" data-action="dl-probe">🔧 Проверить источники кэфов (видно только админу)</button><div id="dl-probe"></div>';
    }
    return DL.probeEl;
  }
  function mountProbe() {
    const slot = $('dl-probe-slot');
    if (slot) slot.replaceWith(probeEl());
  }
  const probeHtml = (r) => `<div class="gcard dl-probe"><div class="dl-sub">Источники кэфов с сервера <small>${esc(r.region || '')}</small></div>
        ${r.results.map((x) => `<div class="dl-pr ${x.ok ? 'ok' : 'bad'}"><b>${x.ok ? '✅' : x.status === 200 ? '⚠️' : '❌'} ${esc(x.name)}</b>
          <small>${x.error ? esc(x.error) : `код ${x.status} · ${x.ms} мс · ${fmt(x.bytes)} байт · «Dota» ×${x.dota}${x.note ? ' · ' + esc(x.note) : ''}`}</small>
          ${x.snippet ? `<pre>${esc(x.snippet.slice(0, 400))}</pre>` : ''}</div>`).join('')}
        <button type="button" class="btn btn-primary" data-action="dl-probe-send">📨 Прислать файлом в Telegram</button>
        <button type="button" class="btn" data-action="dl-probe-copy">📋 Скопировать текстом</button>
        <div id="dl-probe-txt"></div>
        <div class="rtp-note">Бот пришлёт файл в личку — перешли его в чат разработки. По нему делается разбор кэфов.</div></div>`;
  M.actions['dl-probe'] = async () => {
    const root = probeEl(), btn = root.querySelector('.dl-probe-btn'), box = root.querySelector('#dl-probe');
    if (DL.probeBusy) return;
    DL.probeBusy = true; btn.disabled = true;
    box.innerHTML = '<div class="gcard dl-probe"><div class="skeleton"></div><small class="dl-probe-hint">Сервер опрашивает сайты и проверяет, обновляются ли кэфы Fonbet — до 40 секунд…</small></div>';
    try {
      const r = await api('/api/v2/dotalive/admin/oddsprobe');
      DL.probe = r;
      box.innerHTML = probeHtml(r);
    } catch (e) { box.innerHTML = ''; fail(e); }
    finally { DL.probeBusy = false; btn.disabled = false; }
  };
  M.actions['dl-probe-send'] = async (el) => {
    el.disabled = true;
    try { await M.post('/api/v2/dotalive/admin/oddsprobe/send', {}); M.ok('Файл отправлен ботом в личку — перешли его в чат разработки'); }
    catch (e) { fail(e); }
    finally { el.disabled = false; }
  };
  // Копирование в Telegram WebView часто запрещено (а execCommand молча ничего не делает), поэтому всегда показываем поле
  // с текстом: если буфер не сработал — выделяешь и копируешь вручную.
  M.actions['dl-probe-copy'] = async () => {
    const txt = JSON.stringify(DL.probe || {}, null, 1);
    const box = probeEl().querySelector('#dl-probe-txt');
    if (box) {
      box.innerHTML = '<textarea class="dl-probe-ta" readonly></textarea><small class="dl-probe-hint">Если не скопировалось само: нажми в поле → «Выделить всё» → «Копировать».</small>';
      const ta = box.querySelector('textarea'); ta.value = txt;
      ta.focus(); ta.select(); try { ta.setSelectionRange(0, txt.length); } catch (_) {}
    }
    let done = false;
    try { if (navigator.clipboard && navigator.clipboard.writeText) { await navigator.clipboard.writeText(txt); done = true; } } catch (_) {}
    if (!done) { try { done = !!document.execCommand('copy'); } catch (_) {} }
    if (done) M.ok('Скопировано — отправь в чат разработки'); else M.toast('Буфер недоступен — скопируй из поля вручную или пришли файлом', 'err');
  };

  const hm = (iso) => { const d = new Date(iso); return isNaN(d) ? '' : d.toLocaleTimeString('ru-RU', { hour: '2-digit', minute: '2-digit' }); };
  function cardState(g) {
    if (g.state === 'soon') return `<span class="dl-live soon">⏳ ${new Date(g.starts_at) > Date.now() ? 'Начало в ' + hm(g.starts_at) : 'Ждём трансляцию'}</span>`;
    if (g.state === 'break') {
      const n = (g.radiant.series_wins || 0) + (g.dire.series_wins || 0) + 1;
      return g.winner ? `<span class="dl-live brk">🏆 Карта ${n}: победа ${esc(g.winner.name)}</span>` : `<span class="dl-live brk">⏸ Карта ${n} завершена</span>`;
    }
    return `<span class="dl-live"><span class="dl-dot"></span>${g.time > 0 ? clock(curTime(g)) : 'Драфт'}</span>`;
  }

  function renderList() {
    const d = DL.list; if (!d) return;
    if (!d.games.length) {
      body().innerHTML = `<div class="gcard dl-empty">${d.error ? '📡 Не удалось получить данные о матчах — пробуем ещё раз…' : '🌙 Сейчас нет идущих матчей Dota 2 из ленты ставок.<br>Как только начнётся матч, на который принимались ставки, он появится здесь.'}</div>${footer(d)}${probeBtn()}`;
      mountProbe();
      return;
    }
    body().innerHTML = d.games.map((g) => {
      const soon = g.state === 'soon';
      const tag = soon ? 'div' : 'button';
      return `
      <${tag} ${soon ? '' : `type="button" data-action="dl-open" data-id="${esc(g.id)}"`} class="gcard dl-card ${g.state}">
        <div class="dl-card-top">${cardState(g)}${g.live_bet ? '<span class="dl-tag bet">📈 ставки live</span>' : ''}${g.event && M.streams && M.streams.has(g.event.id) ? '<span class="dl-tag stm">📺 эфир</span>' : ''}<small>${esc(g.league || 'Dota 2')}${series(g) ? ' · ' + series(g) : ''}</small></div>
        <div class="dl-row"><span class="dl-tm">${logo(g.radiant, 'r')}<b>${esc(tname(g.radiant, 'r'))}</b></span>
          <span class="dl-sc">${soon ? '<i>vs</i>' : `${g.radiant.score}<i>:</i>${g.dire.score}`}</span>
          <span class="dl-tm right"><b>${esc(tname(g.dire, 'd'))}</b>${logo(g.dire, 'd')}</span></div>
        ${soon ? '<div class="dl-soon-note">Матч из ленты ставок — данные появятся, как только стартует карта</div>'
          : `<div class="dl-heroes"><span>${(g.radiant.heroes || []).map((h) => heroIcon(h)).join('')}</span>${leadPill(g)}<span>${(g.dire.heroes || []).map((h) => heroIcon(h)).join('')}</span></div>`}
      </${tag}>`;
    }).join('') + footer(d) + probeBtn();
    mountProbe();
  }

  function graph(hist) {
    if (!hist || hist.length < 2) return '';
    const t0 = hist[0][0], t1 = hist[hist.length - 1][0], span = Math.max(1, t1 - t0);
    const max = Math.max(2000, ...hist.map((p) => Math.abs(p[1])));
    const pts = hist.map(([t, v]) => [((t - t0) / span) * 100, 20 - (v / max) * 18]);
    const line = pts.map((p, i) => (i ? 'L' : 'M') + p[0].toFixed(2) + ',' + p[1].toFixed(2)).join(' ');
    return `<div class="gcard dl-graph"><div class="dl-sub">Преимущество по золоту <small>±${kfmt(max)}</small></div>
      <svg viewBox="0 0 100 40" preserveAspectRatio="none"><defs><linearGradient id="dl-gg" x1="0" y1="0" x2="0" y2="40" gradientUnits="userSpaceOnUse">
        <stop offset="0" stop-color="#4ade80" stop-opacity=".55"/><stop offset=".5" stop-color="#4ade80" stop-opacity=".08"/><stop offset=".5" stop-color="#f87171" stop-opacity=".08"/><stop offset="1" stop-color="#f87171" stop-opacity=".55"/></linearGradient></defs>
        <line x1="0" y1="20" x2="100" y2="20" class="dl-zero"/><path d="${line} L100,20 L0,20 Z" fill="url(#dl-gg)"/><path d="${line}" class="dl-gline"/></svg>
      <div class="dl-axis"><span>${clock(t0)}</span><span>${clock(t1)}</span></div></div>`;
  }

  // ---------- мини-карта текущего патча (web/dotamap.js: башни, бараки, троны, Рошан, Торментор, аванпосты…) ----------
  // Рошан: до 15:00 — верхняя яма; потом днём сверху, ночью снизу (день/ночь по 5 минут, игра начинается днём).
  // Торментор всегда на противоположной стороне, первое появление — в 15:00. В данных Steam Торментора нет — место по циклу.
  const roshPit = (t) => (t < 900 || Math.floor(t / 300) % 2 === 0 ? 'top' : 'bot');
  const alive = (mask, bit) => mask == null || ((mask >> bit) & 1) === 1;
  function mapPos(x, y) {
    const c = (window.DOTA_MAP || {}).crop || [-8700, 8700, -8800, 8600];
    const cl = (v) => Math.max(1.5, Math.min(98.5, v));
    return [cl(((x - c[0]) / (c[1] - c[0])) * 100), cl(((c[3] - y) / (c[3] - c[2])) * 100)];
  }
  function minimap(g, ended) {
    const MAP = window.DOTA_MAP;
    if (!MAP) return '';
    const t = Math.max(0, Math.round(curTime(g, ended) || 0));
    const R = g.radiant, D = g.dire, side = (k) => (k === 'r' ? R : D);
    const out = [];
    // нейтральные объекты
    (MAP.outposts || []).forEach(([x, y]) => out.push(`<g class="dl-o outpost"><title>Аванпост</title><rect x="${x - 1.3}" y="${y - 1.3}" width="2.6" height="2.6" rx=".6" transform="rotate(45 ${x} ${y})"/></g>`));
    (MAP.lotus || []).forEach(([x, y]) => out.push(`<g class="dl-o lotus"><title>Лотосовый пруд</title><circle cx="${x}" cy="${y}" r="1.3"/></g>`));
    (MAP.gates || []).forEach(([x, y]) => out.push(`<g class="dl-o gate"><title>Twin Gate (портал)</title><circle cx="${x}" cy="${y}" r="1.4"/><circle cx="${x}" cy="${y}" r=".55" class="in"/></g>`));
    (MAP.shrines || []).forEach(([x, y]) => out.push(`<g class="dl-o shrine"><title>Святилище мудрости</title><path d="M${x},${y - 1.5} L${x + 1.3},${y + 1} L${x - 1.3},${y + 1} Z"/></g>`));
    // Рошан и Торментор
    const pit = roshPit(t), rd = g.roshan > 0;
    ['top', 'bot'].forEach((k) => {
      const p = (MAP.roshan || {})[k]; if (!p) return;
      const on = k === pit, [x, y] = p;
      out.push(`<g class="dl-o rosh${on ? ' on' : ''}${on && rd ? ' dead' : ''}"><title>${on ? (rd ? 'Рошан убит' : 'Рошан здесь') : 'Пустая яма Рошана'}</title><circle cx="${x}" cy="${y}" r="${on ? 2.9 : 2}"/><text x="${x}" y="${y + 1}">R</text>${on && rd ? `<text class="tm" x="${x}" y="${y + 5.6}">${clock(g.roshan)}</text>` : ''}</g>`);
    });
    const tpit = pit === 'top' ? 'bot' : 'top';
    ['top', 'bot'].forEach((k) => {
      const p = (MAP.tormentor || {})[k]; if (!p) return;
      const on = t >= 900 ? k === tpit : k === 'top', soon = t < 900, [x, y] = p;
      out.push(`<g class="dl-o torm${on ? ' on' : ''}${on && soon ? ' soon' : ''}"><title>${on ? (soon ? 'Торментор появится в 15:00' : 'Торментор (по циклу дня и ночи)') : 'Пустое ущелье Торментора'}</title><circle cx="${x}" cy="${y}" r="${on ? 2.6 : 1.8}"/><text x="${x}" y="${y + 1}">T</text>${on && soon ? `<text class="tm" x="${x}" y="${y + 5.4}">15:00</text>` : ''}</g>`);
    });
    // здания
    (MAP.forts || []).forEach((f) => {
      const s = side(f.team), [x, y] = f.p;
      const bare = s.tower_mask != null && !alive(s.tower_mask, 9) && !alive(s.tower_mask, 10);
      out.push(`<g class="dl-b fort ${f.team}${bare ? ' threat' : ''}"><title>Трон ${esc(tname(s, f.team))}${bare ? ' — обе башни пали!' : ''}</title><rect x="${x - 2.4}" y="${y - 2.4}" width="4.8" height="4.8" rx="1" transform="rotate(45 ${x} ${y})"/></g>`);
    });
    (MAP.barracks || []).forEach((b) => {
      const s = side(b.team), up = alive(s.barracks_mask, b.bit), [x, y] = b.p;
      out.push(`<g class="dl-b rax ${b.team}${up ? '' : ' down'}"><title>Барак (${b.kind === 'melee' ? 'ближний' : 'дальний'}) — ${up ? 'цел' : 'разрушен'}</title><rect x="${x - 1}" y="${y - 0.75}" width="2" height="1.5" rx=".3"/></g>`);
    });
    (MAP.towers || []).forEach((tw) => {
      const s = side(tw.team), up = alive(s.tower_mask, tw.bit), [x, y] = tw.p;
      out.push(`<g class="dl-b tower ${tw.team}${up ? '' : ' down'}"><title>Башня T${tw.tier} — ${up ? 'цела' : 'разрушена'}</title><circle cx="${x}" cy="${y}" r="1.25"/>${up ? '' : `<path d="M${x - 0.8},${y - 0.8} L${x + 0.8},${y + 0.8} M${x + 0.8},${y - 0.8} L${x - 0.8},${y + 0.8}"/>`}</g>`);
    });
    // герои
    const all = [...R.players.map((p) => [p, 'r']), ...D.players.map((p) => [p, 'd'])].filter(([p]) => p.x != null && p.y != null);
    all.forEach(([p, k], i) => {
      const [x, y] = mapPos(p.x, p.y), h = hero(p.hero), dead = p.respawn > 0;
      out.push(`<g class="dl-pin ${k}${dead ? ' dead' : ''}"><title>${esc(heroName(p.hero))}${dead ? ` — возродится через ${p.respawn} с` : ''}</title><clipPath id="dl-c${i}"><circle cx="${x}" cy="${y}" r="2.5"/></clipPath><circle cx="${x}" cy="${y}" r="3.1"/>${h ? `<image href="${CDN}heroes/icons/${esc(h[1])}.png" x="${x - 2.5}" y="${y - 2.5}" width="5" height="5" clip-path="url(#dl-c${i})"/>` : ''}${dead ? `<text x="${x}" y="${y + 1}">${p.respawn}</text>` : ''}</g>`);
    });
    const night = t >= 300 && Math.floor(t / 300) % 2 === 1;
    const towersTxt = (s) => (s.towers != null ? `${s.towers}/11 башен · ${s.barracks}/6 бараков` : '');
    return `<div class="gcard dl-mapcard"><div class="dl-sub">Карта <small>патч ${esc(MAP.patch)} · ${t > 0 ? (night ? '🌙 ночь' : '☀️ день') : 'до старта'}</small></div>
      <div class="dl-mapbox"><img src="${esc(MAP.img)}" alt="" class="dl-mapimg" decoding="async"><svg class="dl-map" viewBox="0 0 100 100">${out.join('')}</svg></div>
      <div class="dl-maplegend"><span><i class="lg tw r"></i>${esc(tname(R, 'r'))}: ${towersTxt(R) || '—'}</span><span><i class="lg tw d"></i>${esc(tname(D, 'd'))}: ${towersTxt(D) || '—'}</span>
        <span><i class="lg rosh"></i>Рошан ${rd ? `убит · ${clock(g.roshan)}` : pit === 'top' ? '· верхняя яма' : '· нижняя яма'}</span><span><i class="lg torm"></i>Торментор ${t < 900 ? 'с 15:00' : tpit === 'top' ? '· слева сверху' : '· справа снизу'}</span>
        <span><i class="lg fort"></i>Трон</span><span><i class="lg rax"></i>Бараки</span><span><i class="lg outpost"></i>Аванпост</span><span><i class="lg gate"></i>Twin Gate</span><span><i class="lg lotus"></i>Лотос</span><span><i class="lg dead"></i>Разрушено</span></div></div>`;
  }

  function stats(g) {
    if (!g.detailed) return '';
    const r = g.radiant, d = g.dire;
    const row = (label, a, b) => `<div class="dl-st"><b class="r">${a}</b><span>${label}</span><b class="d">${b}</b></div>`;
    return `<div class="gcard dl-stats">
      ${row('Убийства', r.score, d.score)}
      ${r.net_worth != null ? row('Золото команды', kfmt(r.net_worth), kfmt(d.net_worth)) : ''}
      ${r.towers != null ? row('Башни', `${r.towers}/11`, `${d.towers}/11`) : ''}
      ${r.barracks != null ? row('Бараки', `${r.barracks}/6`, `${d.barracks}/6`) : ''}
      ${g.roshan != null ? `<div class="dl-rosh">${g.roshan > 0 ? `🐲 Рошан возродится через ${clock(g.roshan)}` : '🐲 Рошан жив'}</div>` : ''}</div>`;
  }

  function draft(g) {
    const has = (s) => (s.picks && s.picks.length) || (s.bans && s.bans.length);
    if (!has(g.radiant) && !has(g.dire)) return '';
    const side = (s, k) => `<div class="dl-draft-side ${k}"><b>${esc(tname(s, k))}</b><div>${(s.picks || []).map((h) => heroIcon(h, 'pick')).join('')}</div><div class="dl-bans">${(s.bans || []).map((h) => heroIcon(h, 'ban')).join('')}</div></div>`;
    return `<div class="gcard dl-draft"><div class="dl-sub">Пики и баны</div>${side(g.radiant, 'r')}${side(g.dire, 'd')}</div>`;
  }

  function team(s, k, detailed) {
    const rows = s.players.map((p) => detailed ? `
      <div class="dl-pl${p.respawn > 0 ? ' dead' : ''}">${heroPic(p.hero)}
        <div class="dl-pl-main"><div class="dl-pl-name"><b>${esc(p.name || heroName(p.hero))}</b><small>${esc(heroName(p.hero))} · ур. ${p.lvl}${p.respawn > 0 ? ` · ☠ ${p.respawn} с` : ''}</small></div>
          <div class="dl-items">${(p.items || []).map(itemIcon).join('')}</div></div>
        <div class="dl-pl-num"><b>${p.k}/${p.d}/${p.a}</b><small>${p.lh}/${p.dn} · ${kfmt(p.nw)}</small></div>
      </div>` : `
      <div class="dl-pl">${heroPic(p.hero)}<div class="dl-pl-main"><div class="dl-pl-name"><b>${esc(p.name || heroName(p.hero))}</b><small>${p.hero ? esc(heroName(p.hero)) : 'выбирает героя'}</small></div></div></div>`).join('');
    return `<div class="gcard dl-team ${k}"><div class="dl-team-head">${logo(s, k)}<b>${esc(tname(s, k))}</b><span>${k === 'r' ? 'Radiant' : 'Dire'}</span>
      ${detailed ? '<small class="dl-cols">У/С/П · добив. · золото</small>' : ''}</div>${rows || '<div class="empty">Состав появится после драфта</div>'}</div>`;
  }

  function eventCard(ev) {
    if (!ev) return '';
    const open = ev.status === 'open';
    return `<div class="gcard dl-event"><span>🎯</span><div><b>Матч из ленты ставок</b><small>${open ? 'Приём ставок ещё открыт' : 'Приём ставок закрыт — расчёт автоматически после матча'}</small></div>
      ${open ? `<button type="button" class="btn btn-primary" data-action="dl-bet" data-id="${ev.id}">Поставить</button>` : ''}</div>`;
  }

  // ---------- 📈 live-ставки (extras/dotabet.py) ----------
  const ST_RU = { pending: ['⏳', 'В игре'], won: ['✅', 'Выигрыш'], lost: ['❌', 'Проигрыш'], refund: ['↩️', 'Возврат'] };
  function myBets() {
    const b = (DL.my || []);
    if (!b.length) return '';
    return `<div class="dl-my"><div class="dl-sub">Мои live-ставки на этот матч</div>${b.map((x) => {
      const st = ST_RU[x.status] || ['', x.status];
      return `<div class="dl-my-row ${x.status}"><span>${st[0]}</span><div><b>${esc(x.label)}</b><small>${fmt(x.amount)} × ${Number(x.odds).toFixed(2)} · ${x.status === 'won' ? '+' + fmt(x.payout) : x.status === 'refund' ? 'возврат ' + fmt(x.payout) : x.status === 'lost' ? 'не сыграла' : 'выплата ' + fmt(x.potential)}</small></div><em>${st[1]}</em></div>`;
    }).join('')}</div>`;
  }
  function betCard(g, ended) {
    const L = g.live;
    if (!L || !g.event) return '';
    const flashes = {};
    const head = `<div class="dl-sub">📈 Live-ставки <small>${L.source === 'fonbet' ? 'кэфы с live-линии букмекера' : 'кэфы обновляются каждые ~5 с'} · до ${fmt(L.max)} PTS</small></div>`;
    let inner;
    if (!L.open && L.reason && L.markets.every((m) => !m.open)) {
      inner = `<div class="dl-bclosed">🔒 ${esc(L.reason)}</div>`;
    } else {
      inner = (L.suspended ? `<div class="dl-susp">⏸ Приём приостановлен: ${esc(L.why || 'резкое событие')} — ${L.susp_left || 1} с</div>` : '') +
        L.markets.map((m) => {
          if (!m.open || !m.odds) return `<div class="dl-mk"><div class="dl-mk-t">${esc(m.title)}</div><div class="dl-bclosed sm">🔒 ${esc(m.reason || 'Закрыт')}</div></div>`;
          const btn = (k) => {
            const id = m.key + k, o = m.odds[k], was = DL.odds[id];
            const dir = was && o !== was ? (o > was ? 'up' : 'down') : '';
            flashes[id] = o;
            const sel = DL.slip && DL.slip.market === m.key && DL.slip.pick === k;
            return `<button type="button" class="dl-odd ${k} ${dir}${sel ? ' sel' : ''}" data-action="dl-pick" data-m="${m.key}" data-p="${k}" ${L.suspended ? 'disabled' : ''}>
              <span>${esc(tname(k === 'r' ? g.radiant : g.dire, k))}</span><b>${o.toFixed(2)}${dir === 'up' ? ' ▲' : dir === 'down' ? ' ▼' : ''}</b></button>`;
          };
          return `<div class="dl-mk"><div class="dl-mk-t">${esc(m.title)}</div><div class="dl-mk-row">${btn('r')}${btn('d')}</div></div>`;
        }).join('');
    }
    Object.assign(DL.odds, flashes);
    // админу — состояние линии букмекера: как давно пришёл снимок, версия пакета и когда кэфы последний раз менялись
    const FST = { searching: 'ищем матч в линии', absent: 'матча нет в линии', offline: 'нет свежего снимка' };
    const dbg = !isAdmin() || L.source !== 'fonbet' ? ''
      : L.fon_age != null
        ? `<div class="dl-fon-dbg">🔧 линия: снимок ${L.fon_age} с назад · версия ${esc(String(L.fon_pv ?? '—'))} · кэфы менялись ${L.fon_chg ?? '—'} с назад${L.fon_bust ? ' · обход кеша' : ''}</div>`
        : L.fon_status ? `<div class="dl-fon-dbg">🔧 линия: ${esc(FST[L.fon_status] || L.fon_status)}${L.fon_last_ok != null ? ` · последний удачный снимок ${L.fon_last_ok} с назад` : ''}${L.fon_err ? ` · ${esc(String(L.fon_err))}` : ''}</div>` : '';
    const more = g.event.id ? `<button type="button" class="esm-more" data-action="esm-open" data-id="${g.event.id}">🎮 Ещё рынки: счёт серии, тотал карт, карты</button>` : '';
    return `<div class="gcard dl-bet">${head}${inner}${more}${dbg}<div id="dl-slip-slot"></div>${myBets()}
      <div class="dl-bnote">Ставка принимается через ${L.delay || 5} с по свежим данным: если кэф за это время упадёт — попросим подтвердить заново. Расчёт — автоматически после карты / матча.</div></div>`;
  }
  // купон: живёт отдельно от перерисовки (сохраняем ввод суммы и отсчёт)
  const slipEl = document.createElement('div');
  slipEl.className = 'dl-slip';
  function curMarket() {
    const L = DL.game && DL.game.game && DL.game.game.live, s = DL.slip;
    if (!L || !s) return null;
    return L.markets.find((m) => m.key === s.market) || null;
  }
  function renderSlip() {
    const s = DL.slip, slot = $('dl-slip-slot');
    if (!s || !slot) { slipEl.remove(); return; }
    const g = DL.game.game, L = g.live, m = curMarket();
    const o = m && m.open && m.odds ? m.odds[s.pick] : null;
    const reason = !m ? 'Рынок недоступен' : L.suspended ? 'Приём приостановлен' : !m.open ? (m.reason || 'Рынок закрыт') : '';
    const was = s.odds, changed = o && was && o !== was && !s.wait;
    if (o && !s.wait) s.odds = o;
    const team = tname(s.pick === 'r' ? g.radiant : g.dire, s.pick);
    const bal = Math.floor((M.state && M.state.me && M.state.me.balance) || 0);
    const prev = slipEl.querySelector('#dl-amt');
    const amt = prev ? prev.value : String(s.amount || Math.min(1000000, L.max));
    slipEl.innerHTML = `<div class="dl-slip-head"><b>${esc(team)}</b><small>${esc(m ? m.title : '')}</small><button type="button" class="dl-x" data-action="dl-slip-x" aria-label="Закрыть">✕</button></div>
      <div class="dl-slip-odds">Кэф <b>${s.odds ? s.odds.toFixed(2) : '—'}</b>${changed ? ` <em class="${o > was ? 'up' : 'down'}">${o > was ? '▲' : '▼'} было ${was.toFixed(2)}</em>` : ''}</div>
      <div class="amount-row"><input id="dl-amt" class="input" type="number" inputmode="numeric" min="${L.min}" max="${L.max}" value="${esc(amt)}"></div>
      <div class="dl-chips">${[100000, 1000000, 5000000].map((v) => `<button type="button" class="chip" data-action="dl-amt" data-v="${v}">${v >= 1e6 ? v / 1e6 + 'M' : v / 1e3 + 'K'}</button>`).join('')}<button type="button" class="chip" data-action="dl-amt" data-v="max">MAX</button></div>
      <div class="dl-slip-pay" id="dl-pay"></div>
      ${s.wait ? `<div class="dl-wait">⏳ Принимаем ставку… <b id="dl-wait">${Math.max(1, Math.ceil((s.waitUntil - Date.now()) / 1000))}</b></div>`
        : `<button type="button" class="btn btn-primary dl-place" data-action="dl-place" ${reason ? 'disabled' : ''}>${reason ? esc(reason) : 'Поставить'}</button>`}`;
    slot.appendChild(slipEl);
    const inp = slipEl.querySelector('#dl-amt');
    const pay = () => { const a = Math.floor(Number(inp.value) || 0); $('dl-pay').textContent = s.odds && a > 0 ? `Возможная выплата: ${fmt(Math.floor(a * Math.round(s.odds * 100) / 100))} PTS` : ''; s.amount = a; };
    inp.oninput = pay; pay();
    if (bal) inp.dataset.bal = bal;
  }

  function renderMatch() {
    const d = DL.game; if (!d) return;
    const g = d.game, ended = d.ended, win = ended ? d.winner : null;
    const mapNo = (g.radiant.series_wins || 0) + (g.dire.series_wins || 0) + 1;
    const focused = document.activeElement && document.activeElement.id === 'dl-amt';
    slipEl.remove();
    body().innerHTML = `
      <button type="button" class="dl-back" data-action="dl-back">← Все матчи</button>
      <div class="gcard dl-board${ended ? ' ended' : ''}">
        <div class="dl-league">${esc(g.league || 'Турнир')}${series(g) ? ' · ' + series(g) : ''}</div>
        <div class="dl-score">
          <div class="dl-bt${win ? (win.side === 'r' ? ' dl-won' : ' dl-lost') : ''}">${logo(g.radiant, 'r')}<b>${esc(tname(g.radiant, 'r'))}</b><small>${win && win.side === 'r' ? '🏆 Победа' : 'Radiant'}</small></div>
          <div class="dl-mid"><div class="dl-big"><span class="r">${g.radiant.score}</span><i>:</i><span class="d">${g.dire.score}</span></div>
            <div class="dl-clock" id="dl-clock">${ended ? `Карта ${mapNo} завершена` : g.time > 0 ? clock(curTime(g)) : 'Драфт'}</div></div>
          <div class="dl-bt${win ? (win.side === 'd' ? ' dl-won' : ' dl-lost') : ''}">${logo(g.dire, 'd')}<b>${esc(tname(g.dire, 'd'))}</b><small>${win && win.side === 'd' ? '🏆 Победа' : 'Dire'}</small></div>
        </div>
        ${ended ? (win ? `<div class="dl-winner">🏆 Карту ${mapNo} выиграла <b>${esc(win.name)}</b> <span>(${win.side === 'r' ? 'Radiant' : 'Dire'})</span></div>`
          : '<div class="dl-winner wait">⏳ Победитель карты уточняется — появится, как только придут данные</div>') : ''}
        ${g.lead != null ? `<div class="dl-bar"><i style="width:${Math.max(4, Math.min(96, 50 + (g.lead / 20000) * 50)).toFixed(1)}%"></i></div><div class="dl-barl">${leadPill(g)}</div>` : ''}
        ${g.spectators ? `<div class="dl-spec">👁 ${fmt(g.spectators)} зрителей в клиенте</div>` : ''}
      </div>
      ${g.event && g.event.id && M.streams ? M.streams.btn(g.event.id) : ''}
      ${lagCard(g, ended)}
      ${eventCard(g.event)}
      ${betCard(g, ended)}
      ${minimap(g, ended)}
      ${graph(d.history)}
      ${stats(g)}
      ${draft(g)}
      ${team(g.radiant, 'r', g.detailed)}
      ${team(g.dire, 'd', g.detailed)}
      ${g.detailed ? '' : '<div class="rtp-note">Для этого матча доступны только счёт, золото и герои — подробная статистика игроков не передаётся.</div>'}
      ${footer(d)}`;
    renderSlip();
    if (focused) { const i = $('dl-amt'); if (i) i.focus(); }
  }

  async function loadMy(force) {
    const g = DL.game && DL.game.game, eid = g && g.event && g.event.id;
    if (!eid || !g.live) return;
    if (!force && DL.myEv === eid && Date.now() - DL.myAt < 60000) return;
    try { const r = await api('/api/v2/dotalive/mybets?event_id=' + eid); DL.my = r.bets; DL.myAt = Date.now(); DL.myEv = eid; renderMatch(); } catch (_) { /* не критично */ }
  }

  M.actions['dl-pick'] = (el) => {
    const m = el.dataset.m, p = el.dataset.p;
    haptic('light');
    if (DL.slip && DL.slip.wait) return;
    const L = DL.game && DL.game.game.live, mk = L && L.markets.find((x) => x.key === m);
    DL.slip = { market: m, pick: p, odds: mk && mk.odds ? mk.odds[p] : null, amount: DL.slip ? DL.slip.amount : 0 };
    renderMatch();
    setTimeout(() => { const i = $('dl-amt'); if (i) i.scrollIntoView({ behavior: 'smooth', block: 'center' }); }, 50);
  };
  M.actions['dl-slip-x'] = () => { if (DL.slip && DL.slip.wait) return; DL.slip = null; renderMatch(); };
  M.actions['dl-amt'] = (el) => {
    const i = $('dl-amt'); if (!i) return;
    const L = DL.game.game.live, bal = Number(i.dataset.bal) || L.max;
    i.value = el.dataset.v === 'max' ? Math.max(L.min, Math.min(L.max, bal)) : el.dataset.v;
    i.dispatchEvent(new Event('input'));
  };
  M.actions['dl-place'] = async () => {
    const s = DL.slip; if (!s || DL.placing) return;
    const L = DL.game.game.live, amount = Math.floor(Number(($('dl-amt') || {}).value) || 0);
    if (amount < L.min || amount > L.max) { fail(new Error(`Ставка от ${fmt(L.min)} до ${fmt(L.max)} PTS`)); return; }
    DL.placing = true;
    const mid = DL.id;
    try {
      let odds = s.odds;
      for (let attempt = 0; attempt < 3; attempt++) {
        const st = await M.post('/api/v2/dotalive/bet/start', { mid, market: s.market, pick: s.pick, odds, amount });
        if (st.changed) {
          const yes = await M.dialog({ title: 'Кэф изменился', text: `Новый кэф: ${st.odds.toFixed(2)} (был ${odds.toFixed(2)}). Поставить ${fmt(amount)} PTS по новому кэфу?`, okText: 'Поставить', cancelText: 'Отмена' });
          if (!yes) return;
          odds = st.odds; continue;
        }
        s.wait = true; s.waitUntil = Date.now() + (st.wait || 5) * 1000; s.odds = odds; renderMatch();
        const tick = setInterval(() => { const w = $('dl-wait'); if (w) w.textContent = Math.max(1, Math.ceil((s.waitUntil - Date.now()) / 1000)); }, 250);
        let r;
        try {
          await M.sleep(Math.max(0, s.waitUntil - Date.now()) + 150);
          r = await M.post('/api/v2/dotalive/bet/confirm', { token: st.token });
          while (r && r.wait && !r.ok) { await M.sleep(r.wait * 1000 + 100); r = await M.post('/api/v2/dotalive/bet/confirm', { token: st.token }); }
        } finally { clearInterval(tick); s.wait = false; }
        if (r.changed) {
          renderMatch();
          const yes = await M.dialog({ title: 'Кэф изменился', text: `За 5 секунд кэф упал: ${r.was.toFixed(2)} → ${r.odds.toFixed(2)}. Поставить ${fmt(amount)} PTS по новому кэфу?`, okText: 'Поставить', cancelText: 'Отмена' });
          if (!yes) return;
          odds = r.odds; continue;
        }
        if (r.ok) {
          if (M.U && M.U.after) M.U.after(r);
          haptic('success'); M.ok(`📈 Ставка принята: ${r.label} · кф ${r.odds.toFixed(2)}`);
          DL.slip = null; await loadMy(true); renderMatch();
        }
        return;
      }
    } catch (e) { if (DL.slip) DL.slip.wait = false; fail(e); renderMatch(); }
    finally { DL.placing = false; }
  };

  // ---------- загрузка и опрос ----------
  async function refresh() {
    if (DL.busy) return;
    DL.busy = true;
    try {
      await loadConst();
      if (DL.view === 'match' && DL.id) {
        try {
          const prev = DL.game && DL.game.game;
          DL.game = await api('/api/v2/dotalive/match/' + encodeURIComponent(DL.id));
          const g = DL.game.game;
          // Steam ещё не обновил время — не сбрасываем отсчёт, иначе часы прыгнут назад
          if (!(prev && prev.id === g.id && prev.time === g.time)) DL.got = Date.now();
          if (!prev || prev.id !== g.id) { DL.odds = {}; if (!DL.slip || !DL.slip.wait) DL.slip = null; }
          renderMatch();
          loadMy(false);
        }
        catch (e) { if (/не найден/i.test(e.message || '')) { DL.view = 'list'; DL.id = null; await refresh2(); } else throw e; }
      } else await refresh2();
    } finally { DL.busy = false; }
  }
  async function refresh2() { DL.list = await api('/api/v2/dotalive/list'); DL.got = Date.now(); renderList(); }

  function startPoll() {
    stopPoll();
    const loop = async () => {
      if (sec.classList.contains('hidden')) { stopPoll(); return; }
      if (!document.hidden) { try { await refresh(); } catch (_) { /* следующая попытка по таймеру */ } }
      if (DL.timer) DL.timer = setTimeout(loop, curPoll());
    };
    DL.timer = setTimeout(loop, curPoll());
    DL.tick = setInterval(() => {
      const el = $('dl-clock');
      if (DL.view === 'match' && el && DL.game && !DL.game.ended && DL.game.game.time > 0) el.textContent = clock(curTime(DL.game.game));
    }, 1000);
  }
  function stopPoll() { clearTimeout(DL.timer); clearInterval(DL.tick); DL.timer = DL.tick = 0; }

  const prevLeave = M.leave;
  M.leave = (name) => { if (name !== 'dotalive') stopPoll(); if (name === 'matches') setTimeout(loadBanner, 50); if (prevLeave) prevLeave(name); };

  M.tabs.dotalive = async () => {
    document.querySelectorAll('.nav-btn').forEach((b) => b.classList.toggle('active', b.dataset.tab === 'matches'));
    if (!DL.list && DL.view === 'list') body().innerHTML = '<div class="skeleton"></div><div class="skeleton"></div>';
    try { await refresh(); } catch (e) { fail(e); }
    startPoll();
  };
  M.actions['dl-open'] = async (el) => {
    haptic('light');
    DL.view = 'match'; DL.id = el.dataset.id; DL.game = null; DL.slip = null; DL.odds = {}; DL.my = null; DL.myEv = 0;
    body().innerHTML = '<div class="skeleton"></div><div class="skeleton"></div>';
    window.scrollTo({ top: 0 });
    try { await refresh(); } catch (e) { fail(e); }
    startPoll();
  };
  M.actions['dl-back'] = async () => {
    DL.view = 'list'; DL.id = null; DL.game = null; DL.slip = null;
    window.scrollTo({ top: 0 });
    try { await refresh(); } catch (e) { fail(e); }
    startPoll();
  };
  M.actions['dl-bet'] = async (el) => {
    const id = Number(el.dataset.id);
    await M.showTab('matches');
    setTimeout(() => { const c = document.querySelector(`.match[data-id="${id}"]`); if (c) { c.scrollIntoView({ behavior: 'smooth', block: 'center' }); c.classList.add('dl-flash'); setTimeout(() => c.classList.remove('dl-flash'), 1600); } }, 300);
  };
  M.dotaLive = { refresh, state: DL };
})();
