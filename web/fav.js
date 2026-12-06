/* ==========================================================
   MSPBETS — «⭐ Мои команды»: любимые клубы, фильтр «⭐ Мои» в ленте матчей,
   экран управления и уведомление от бота примерно за час до матча (extras/favteams.py).
   app.js не трогаем: звёздочки дорисовываются после каждой отрисовки ленты (MutationObserver).
   ========================================================== */
(() => {
  'use strict';
  const M = window.MSP;
  if (!M || !M.U) return;
  const { api, post, ok, fail, esc, haptic, state } = M;
  const $ = (id) => document.getElementById(id);
  const list = $('event-list'), chips = $('sport-filter');
  const main = document.querySelector('main.main');
  if (!list || !chips || !main) return;

  const keyOf = (s) => String(s || '').replace(/\s+/g, ' ').trim().toLowerCase().replace(/ё/g, 'е');
  const teamsOf = (t) => { const p = String(t || '').split(/\s+[—–-]\s+/); return p.length === 2 ? p.map((x) => x.trim()) : []; };
  const FV = { keys: new Set(), teams: [], notify: true, max: 30, upcoming: [], on: false, loaded: false };
  const SPORT_ICON = { Футбол: '⚽', Хоккей: '🏒', Баскетбол: '🏀', Теннис: '🎾', 'Dota 2': '🐉', CS2: '🔫', 'Американский футбол': '🏈' };
  const isFavEvent = (title) => teamsOf(title).some((t) => FV.keys.has(keyOf(t)));

  // ---------- экран «Мои команды» ----------
  const sec = document.createElement('section');
  sec.id = 'fav'; sec.className = 'panel hidden';
  sec.innerHTML = `<button class="back" type="button" data-tab="matches">← Матчи</button>
    <div class="panel-head"><h2>⭐ Мои команды</h2><p>Отмечай любимые клубы — их матчи будут в фильтре «⭐ Мои», а бот напомнит примерно за час до начала</p></div>
    <div class="gcard">
      <label class="fv-switch"><input type="checkbox" id="fv-notify"><span class="fv-sw"></span><span><b>Напоминать о матчах</b><small>Сообщение в боте за ~1 час: кэфы и кнопка «Сделать ставку»</small></span></label>
    </div>
    <div class="gcard" style="margin-top:10px">
      <input id="fv-q" class="input" type="search" placeholder="Найти команду: Зенит, Spirit, Lakers…" autocomplete="off">
      <div id="fv-found" class="fv-found"></div>
    </div>
    <div class="sub-head">Избранное <span class="muted" id="fv-count"></span></div>
    <div class="gcard fv-list" id="fv-list"></div>
    <div class="sub-head">Ближайшие матчи (3 дня)</div>
    <div class="gcard fv-list" id="fv-up"></div>`;
  main.insertBefore(sec, $('history') || null);

  function renderScreen() {
    $('fv-notify').checked = !!FV.notify;
    $('fv-count').textContent = FV.teams.length ? `${FV.teams.length} / ${FV.max}` : '';
    $('fv-list').innerHTML = FV.teams.map((t) => `<div class="fv-row"><span class="fv-ic">${SPORT_ICON[t.sport] || '🏆'}</span><span class="fv-t"><b>${esc(t.team)}</b><small>${esc(t.sport || '')}</small></span>
      <button type="button" class="fv-star on" data-action="fv-toggle" data-team="${esc(t.team)}" data-sport="${esc(t.sport || '')}" aria-label="Убрать">★</button></div>`).join('') ||
      '<div class="empty">Пока пусто. Найди команду в поиске выше или нажми ☆ рядом с названием в ленте матчей</div>';
    $('fv-up').innerHTML = FV.upcoming.map((e) => {
      const tm = e.teams.length ? e.teams.map((t) => (FV.keys.has(keyOf(t)) ? `<b class="gold">${esc(t)}</b>` : esc(t))).join(' — ') : esc(e.title);
      const odds = [e.odds_1, e.odds_x, e.odds_2].filter((o) => o).map((o) => Number(o).toFixed(2)).join(' · ');
      return `<button type="button" class="fv-row fv-ev" data-action="fv-go" data-id="${e.id}"><span class="fv-ic">${SPORT_ICON[e.sport] || '🏆'}</span>
        <span class="fv-t"><span>${tm}</span><small>${esc(when(e.starts_at))}${odds ? ' · ' + odds : ''}</small></span><span class="fv-go">›</span></button>`;
    }).join('') || `<div class="empty">${FV.teams.length ? 'В ближайшие 3 дня матчей твоих команд нет' : 'Добавь команды — и здесь появятся их матчи'}</div>`;
  }
  function when(iso) {
    const d = new Date(iso); if (isNaN(d)) return '';
    const day = new Date(d); day.setHours(0, 0, 0, 0);
    const today = new Date(); today.setHours(0, 0, 0, 0);
    const diff = Math.round((day - today) / 864e5);
    const hm = d.toLocaleTimeString('ru-RU', { hour: '2-digit', minute: '2-digit' });
    return (diff === 0 ? 'Сегодня' : diff === 1 ? 'Завтра' : d.toLocaleDateString('ru-RU', { day: 'numeric', month: 'short' })) + ', ' + hm;
  }
  function apply(d) {
    FV.teams = d.teams || []; FV.keys = new Set(d.keys || []); FV.notify = d.notify !== false; FV.max = d.max || 30;
    FV.upcoming = d.upcoming || []; FV.loaded = true;
  }
  async function load() {
    try { apply(await api('/api/v2/fav')); } catch (_) { /* тихо */ }
    decorate(); renderScreen();
  }
  M.tabs.fav = load;

  let qTimer = 0;
  $('fv-q').addEventListener('input', () => {
    clearTimeout(qTimer);
    const q = $('fv-q').value.trim();
    if (q.length < 2) { $('fv-found').innerHTML = ''; return; }
    qTimer = setTimeout(async () => {
      try {
        const d = await api('/api/v2/fav/search?q=' + encodeURIComponent(q));
        if ($('fv-q').value.trim() !== q) return;
        $('fv-found').innerHTML = d.items.map((t) => { const on = FV.keys.has(keyOf(t.team)); return `<div class="fv-row"><span class="fv-ic">${SPORT_ICON[t.sport] || '🏆'}</span><span class="fv-t"><b>${esc(t.team)}</b><small>${esc(t.sport || '')}</small></span>
          <button type="button" class="fv-star${on ? ' on' : ''}" data-action="fv-toggle" data-team="${esc(t.team)}" data-sport="${esc(t.sport || '')}">${on ? '★' : '☆'}</button></div>`; }).join('') ||
          '<div class="empty">Не нашли. Команда появится, когда в ленте будет её матч</div>';
      } catch (e) { fail(e); }
    }, 300);
  });
  $('fv-notify').addEventListener('change', async (e) => {
    const on = e.target.checked;
    try { await post('/api/v2/fav/notify', { on }); FV.notify = on; ok(on ? 'Будем напоминать о матчах твоих команд' : 'Напоминания выключены'); } catch (err) { e.target.checked = !on; fail(err); }
  });

  async function toggle(team, sport) {
    try {
      const r = await post('/api/v2/fav/toggle', { team, sport });
      apply(r.state); haptic(r.on ? 'success' : 'light');
      ok(r.on ? `⭐ ${team} — в избранном` : `${team} убрана из избранного`);
      if (FV.on && !FV.keys.size) FV.on = false;
      if (M.renderEvents && $('matches') && !$('matches').classList.contains('hidden')) M.renderEvents(); else decorate();
      renderScreen();
      const q = $('fv-q'); if (q.value.trim().length >= 2) q.dispatchEvent(new Event('input'));
    } catch (e) { fail(e); }
  }
  M.actions['fv-toggle'] = (el) => toggle(el.dataset.team, el.dataset.sport);
  M.actions['fv-star'] = (el) => {
    const art = el.closest('article.match');
    const ev = art && state.events.find((e) => e.id === Number(art.dataset.id));
    toggle(el.dataset.team, ev ? ev.sport : '');
  };
  M.actions['fv-chip'] = () => {
    haptic('light');
    if (!FV.keys.size) { M.showTab('fav'); return; }
    FV.on = !FV.on;
    if (FV.on) state.filter = 'all';
    M.renderEvents();
  };
  M.actions['fv-open'] = () => M.showTab('fav');
  M.actions['fv-go'] = (el) => goEvent(Number(el.dataset.id));
  // любой обычный фильтр по виду спорта выключает «⭐ Мои»
  document.addEventListener('click', (e) => { const c = e.target.closest('[data-action="filter"]'); if (c) FV.on = false; }, true);

  // ---------- лента: звёздочки, чип «⭐ Мои», фильтр ----------
  function decorate() {
    list.querySelectorAll('article.match').forEach((art) => {
      art.querySelectorAll('.team-name').forEach((n) => {
        const team = n.textContent.trim(), box = n.parentElement;
        let b = box.querySelector('.fv-star');
        if (!b) { box.classList.add('fv-tm'); box.insertAdjacentHTML('beforeend', '<button type="button" class="fv-star" data-action="fv-star"></button>'); b = box.querySelector('.fv-star'); }
        const on = FV.keys.has(keyOf(team));
        b.dataset.team = team; b.classList.toggle('on', on); b.textContent = on ? '★' : '☆';
        b.setAttribute('aria-label', on ? 'Убрать из моих команд' : 'В мои команды');
      });
      const title = Array.from(art.querySelectorAll('.team-name')).map((n) => n.textContent.trim()).join(' — ');
      const fav = isFavEvent(title);
      art.classList.toggle('fv-match', fav);
      art.classList.toggle('fv-hide', FV.on && !fav);
    });
    list.querySelectorAll('section.lg').forEach((g) => g.classList.toggle('fv-hide', FV.on && !g.querySelector('article.match:not(.fv-hide)')));
    let empty = list.querySelector('.fv-empty');
    const anyVisible = !!list.querySelector('article.match:not(.fv-hide)');
    if (FV.on && !anyVisible && list.querySelector('article.match')) {
      if (!empty) { list.insertAdjacentHTML('beforeend', '<div class="empty fv-empty">У твоих команд нет матчей в ближайшие 3 дня.<br><button type="button" class="btn btn-ghost btn-sm" data-action="fv-open" style="margin-top:8px">⭐ Изменить список</button></div>'); }
    } else if (empty) empty.remove();
    chip();
  }
  function chip() {
    if (!chips.querySelector('.chip')) { const c = chips.querySelector('.fv-chip'); if (c) c.remove(); return; }
    let c = chips.querySelector('.fv-chip');
    if (!c) { chips.insertAdjacentHTML('afterbegin', '<button type="button" class="chip fv-chip" data-action="fv-chip"></button>'); c = chips.querySelector('.fv-chip'); }
    const n = list.querySelectorAll('article.match.fv-match').length;
    c.textContent = FV.keys.size ? `⭐ Мои${n ? ' · ' + n : ''}` : '⭐ Мои команды';
    c.classList.toggle('active', FV.on);
    if (FV.on) chips.querySelectorAll('.chip:not(.fv-chip)').forEach((x) => x.classList.remove('active'));
    let gear = chips.querySelector('.fv-gear');
    if (FV.keys.size && !gear) { c.insertAdjacentHTML('afterend', '<button type="button" class="chip fv-gear" data-action="fv-open" aria-label="Настроить мои команды">✎</button>'); }
    else if (!FV.keys.size && gear) gear.remove();
  }
  new MutationObserver(() => decorate()).observe(list, { childList: true });
  new MutationObserver(() => { if (!chips.querySelector('.fv-chip')) chip(); }).observe(chips, { childList: true });

  // ---------- переход к матчу (из экрана и по ссылке из бота startapp=ev_<id>) ----------
  async function goEvent(id) {
    FV.on = false; state.filter = 'all';
    await M.showTab('matches');
    const ev = state.events.find((e) => e.id === id);
    if (!ev) { M.toast('Матч уже начался или закрыт', 'err'); return; }
    state.collapsed = state.collapsed || {};
    Object.keys(state.collapsed).forEach((k) => { if (k === ev.sport + '||' + (ev.league || '')) state.collapsed[k] = false; });
    M.renderEvents();
    const art = list.querySelector(`article.match[data-id="${id}"]`);
    if (art) { M.favLastGo = id; art.scrollIntoView({ behavior: 'smooth', block: 'center' }); art.classList.add('fv-flash'); setTimeout(() => art.classList.remove('fv-flash'), 2400); }
  }
  M.favGo = goEvent;
  try {
    const sp = M.tg && M.tg.initDataUnsafe && M.tg.initDataUnsafe.start_param;
    const m = sp && /^ev_(\d+)$/.exec(sp);
    if (m) setTimeout(() => goEvent(Number(m[1])), 1200);
  } catch (_) { /* нет Telegram */ }

  setTimeout(load, 1500);
})();
