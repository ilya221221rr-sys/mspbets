/* ==========================================================
   MSPBETS — 🔴 «Dota 2 Live» (extras/dotalive.py).
   Баннер над лентой матчей → список идущих матчей Dota 2 ИЗ ЛЕНТЫ СТАВОК → экран матча:
   счёт, время, серия, преимущество по золоту (график), башни/бараки/Рошан, мини-карта с героями,
   пики и баны, таблица игроков (K/D/A, добивания, золото, уровень, предметы).
   Экран матча обновляется с частотой кеша сервера (Steam — 5 с, OpenDota — 45 с), список — раз в 15 с,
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
  const LIST_POLL = 15000, BANNER_POLL = 60000;
  // экран матча: как часто обновляется кеш сервера (refresh из ответа: Steam 5 с, OpenDota 45 с), но не чаще 5 с
  const matchPoll = () => Math.max(5, Number((DL.game || {}).refresh) || 15) * 1000;
  const curPoll = () => (DL.view === 'match' ? matchPoll() : LIST_POLL);
  const DL = { view: 'list', id: null, list: null, game: null, got: 0, timer: 0, tick: 0, bannerTimer: 0, constP: null, busy: false };

  // ---------- справочник героев/предметов (лениво, ~25 КБ) ----------
  function loadConst() {
    if (window.DOTA_CONST) return Promise.resolve();
    if (!DL.constP) {
      DL.constP = new Promise((res) => {
        const s = document.createElement('script');
        s.src = '/web/dotaconst.js'; s.async = true;
        s.onload = () => res(); s.onerror = () => { DL.constP = null; res(); };
        document.head.appendChild(s);
      });
    }
    return DL.constP;
  }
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
    <div class="panel-head"><h2><span class="dl-dot"></span> Dota 2 Live</h2><p>Матчи Dota 2 из ленты ставок в прямом эфире: счёт, золото, герои, предметы и карта</p></div>
    <div id="dl-body"></div>`;
  main.insertBefore(sec, $('history') || null);
  const body = () => $('dl-body');

  function footer(d) {
    const src = d.source === 'steam' ? 'Steam' : d.source === 'opendota' ? 'OpenDota' : '—';
    return `<div class="rtp-note">Данные: ${src} · задержка трансляции ~2 мин · обновление каждые ${Math.round(curPoll() / 1000)} с</div>`;
  }

  const hm = (iso) => { const d = new Date(iso); return isNaN(d) ? '' : d.toLocaleTimeString('ru-RU', { hour: '2-digit', minute: '2-digit' }); };
  function cardState(g) {
    if (g.state === 'soon') return `<span class="dl-live soon">⏳ ${new Date(g.starts_at) > Date.now() ? 'Начало в ' + hm(g.starts_at) : 'Ждём трансляцию'}</span>`;
    if (g.state === 'break') return '<span class="dl-live brk">⏸ Карта завершена</span>';
    return `<span class="dl-live"><span class="dl-dot"></span>${g.time > 0 ? clock(curTime(g)) : 'Драфт'}</span>`;
  }

  function renderList() {
    const d = DL.list; if (!d) return;
    if (!d.games.length) {
      body().innerHTML = `<div class="gcard dl-empty">${d.error ? '📡 Не удалось получить данные о матчах — пробуем ещё раз…' : '🌙 Сейчас нет идущих матчей Dota 2 из ленты ставок.<br>Как только начнётся матч, на который принимались ставки, он появится здесь.'}</div>${footer(d)}`;
      return;
    }
    body().innerHTML = d.games.map((g) => {
      const soon = g.state === 'soon';
      const tag = soon ? 'div' : 'button';
      return `
      <${tag} ${soon ? '' : `type="button" data-action="dl-open" data-id="${esc(g.id)}"`} class="gcard dl-card ${g.state}">
        <div class="dl-card-top">${cardState(g)}<small>${esc(g.league || 'Dota 2')}${series(g) ? ' · ' + series(g) : ''}</small></div>
        <div class="dl-row"><span class="dl-tm">${logo(g.radiant, 'r')}<b>${esc(tname(g.radiant, 'r'))}</b></span>
          <span class="dl-sc">${soon ? '<i>vs</i>' : `${g.radiant.score}<i>:</i>${g.dire.score}`}</span>
          <span class="dl-tm right"><b>${esc(tname(g.dire, 'd'))}</b>${logo(g.dire, 'd')}</span></div>
        ${soon ? '<div class="dl-soon-note">Матч из ленты ставок — данные появятся, как только стартует карта</div>'
          : `<div class="dl-heroes"><span>${(g.radiant.heroes || []).map((h) => heroIcon(h)).join('')}</span>${leadPill(g)}<span>${(g.dire.heroes || []).map((h) => heroIcon(h)).join('')}</span></div>`}
      </${tag}>`;
    }).join('') + footer(d);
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

  function minimap(g) {
    const all = [...g.radiant.players.map((p) => [p, 'r']), ...g.dire.players.map((p) => [p, 'd'])].filter(([p]) => p.x != null && p.y != null);
    if (!all.length) return '';
    const B = 8300, pos = (v) => Math.max(4, Math.min(96, 50 + (v / B) * 50));
    const dots = all.map(([p, s], i) => {
      const x = pos(p.x), y = 100 - pos(p.y), h = hero(p.hero), dead = p.respawn > 0;
      return `<g class="dl-pin ${s}${dead ? ' dead' : ''}"><clipPath id="dl-c${i}"><circle cx="${x}" cy="${y}" r="3.7"/></clipPath><circle cx="${x}" cy="${y}" r="4.6"/>${h ? `<image href="${CDN}heroes/icons/${esc(h[1])}.png" x="${x - 3.7}" y="${y - 3.7}" width="7.4" height="7.4" clip-path="url(#dl-c${i})"/>` : ''}${dead ? `<text x="${x}" y="${y + 1.5}">${p.respawn}</text>` : ''}</g>`;
    }).join('');
    return `<div class="gcard dl-mapcard"><div class="dl-sub">Карта</div><svg class="dl-map" viewBox="0 0 100 100">
      <rect x="0" y="0" width="100" height="100" rx="6" class="dl-ground"/><path d="M0,6 L6,0 C30,22 40,40 50,47 C62,56 78,70 100,94 L94,100 C70,78 56,62 47,50 C40,40 22,30 0,6 Z" class="dl-river"/>
      <path d="M9,91 L9,9 L91,9 M9,91 L91,91 L91,9 M9,91 L91,9" class="dl-lane"/>
      <circle cx="9" cy="91" r="7" class="dl-base r"/><circle cx="91" cy="9" r="7" class="dl-base d"/>${dots}</svg></div>`;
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

  function renderMatch() {
    const d = DL.game; if (!d) return;
    const g = d.game, ended = d.ended;
    body().innerHTML = `
      <button type="button" class="dl-back" data-action="dl-back">← Все матчи</button>
      <div class="gcard dl-board${ended ? ' ended' : ''}">
        <div class="dl-league">${esc(g.league || 'Турнир')}${series(g) ? ' · ' + series(g) : ''}</div>
        <div class="dl-score">
          <div class="dl-bt">${logo(g.radiant, 'r')}<b>${esc(tname(g.radiant, 'r'))}</b><small>Radiant</small></div>
          <div class="dl-mid"><div class="dl-big"><span class="r">${g.radiant.score}</span><i>:</i><span class="d">${g.dire.score}</span></div>
            <div class="dl-clock" id="dl-clock">${ended ? 'Карта завершена' : g.time > 0 ? clock(curTime(g)) : 'Драфт'}</div></div>
          <div class="dl-bt">${logo(g.dire, 'd')}<b>${esc(tname(g.dire, 'd'))}</b><small>Dire</small></div>
        </div>
        ${g.lead != null ? `<div class="dl-bar"><i style="width:${Math.max(4, Math.min(96, 50 + (g.lead / 20000) * 50)).toFixed(1)}%"></i></div><div class="dl-barl">${leadPill(g)}</div>` : ''}
        ${g.spectators ? `<div class="dl-spec">👁 ${fmt(g.spectators)} зрителей в клиенте</div>` : ''}
      </div>
      ${eventCard(g.event)}
      ${graph(d.history)}
      ${stats(g)}
      ${minimap(g)}
      ${draft(g)}
      ${team(g.radiant, 'r', g.detailed)}
      ${team(g.dire, 'd', g.detailed)}
      ${g.detailed ? '' : '<div class="rtp-note">Для этого матча доступны только счёт, золото и герои — подробная статистика игроков не передаётся.</div>'}
      ${footer(d)}`;
  }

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
          renderMatch();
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
    DL.view = 'match'; DL.id = el.dataset.id; DL.game = null;
    body().innerHTML = '<div class="skeleton"></div><div class="skeleton"></div>';
    window.scrollTo({ top: 0 });
    try { await refresh(); } catch (e) { fail(e); }
    startPoll();
  };
  M.actions['dl-back'] = async () => {
    DL.view = 'list'; DL.id = null; DL.game = null;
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
