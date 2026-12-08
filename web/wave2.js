/* ==========================================================
   MSPBETS — MSP 4.0 (вторая волна):
     • 📅 режим недели — баннер в «Играх»
     • 👹 личный босс недели — 5 этапов, награды PTS + карты
     • 🃏 карты усилений — карта дня, инвентарь, активация на ставку / раунд / час
     • 🎓 мастерство в каждой игре — 20 уровней, награды, звания
     • ❄️ переключатель снежинок в профиле (зимняя тема)
     • 🛠 админка: режим недели и «всем по 1 000 000»
   Подключается после остальных скриптов и использует мост window.MSP. Сервер: extras/wave2.py.
   ========================================================== */
(() => {
  'use strict';
  const M = window.MSP;
  if (!M || !M.U) return;
  const { api, post, ok, fail, fmt, esc, haptic, dialog, U } = M;
  const $ = (id) => document.getElementById(id);
  const $$ = (s, r = document) => Array.from(r.querySelectorAll(s));
  const main = document.querySelector('main.main');
  const anchor = $('history');
  if (!main) return;
  const navTo = (tab) => $$('.nav-btn').forEach((b) => b.classList.toggle('active', b.dataset.tab === tab));
  const short = (n) => { n = Number(n) || 0; const f = (v) => (Math.round(v * 10) / 10).toString().replace('.', ','); return n >= 1e9 ? f(n / 1e9) + 'B' : n >= 1e6 ? f(n / 1e6) + 'M' : n >= 1e3 ? f(n / 1e3) + 'K' : String(n); };
  const plural = (n, a, b, c) => { const m10 = n % 10, m100 = n % 100; return m10 === 1 && m100 !== 11 ? a : m10 >= 2 && m10 <= 4 && (m100 < 10 || m100 >= 20) ? b : c; };
  const left = (iso) => { const ms = new Date(iso) - Date.now(); if (!(ms > 0)) return 'заканчивается'; const d = Math.floor(ms / 864e5), h = Math.floor(ms % 864e5 / 36e5), m = Math.floor(ms % 36e5 / 6e4); return d ? `${d} д ${h} ч` : h ? `${h} ч ${m} мин` : `${m} мин`; };
  const loading = '<div class="skeleton"></div><div class="skeleton"></div>';
  const panel = (id, html) => { const s = document.createElement('section'); s.id = id; s.className = 'panel hidden'; s.innerHTML = html; main.insertBefore(s, anchor); return s; };
  const back = '<button class="back" type="button" data-tab="games">← Игры</button>';
  const head = (t, p) => `<div class="panel-head"><h2>${t}</h2>${p ? `<p>${p}</p>` : ''}</div>`;
  const RAR = { common: 'Обычная', rare: 'Редкая', epic: 'Эпическая', legendary: 'Легендарная' };

  const S = { d: null, at: 0, p: null };
  function load(force) {
    if (!force && S.d && Date.now() - S.at < 15000) return Promise.resolve(S.d);
    if (S.p) return S.p;
    S.p = api('/api/v2/w2/summary').then((d) => { S.d = d; S.at = Date.now(); hubRender(); return d; }).finally(() => { S.p = null; });
    return S.p;
  }
  const setState = (part, val) => { if (S.d) { S.d[part] = Object.assign(S.d[part] || {}, val); hubRender(); } };

  // ==========================================================
  //  Хаб игр: баннер режима недели + карточки
  // ==========================================================
  const hub = document.querySelector('#games .hub');
  if (hub) {
    hub.insertAdjacentHTML('beforebegin', '<div id="w2-week" class="w2-week hidden"></div>');
    hub.insertAdjacentHTML('afterbegin', `
      <button class="hub-card wide" data-tab="w2-boss" style="--hc:#ff4d4d" id="w2-hub-boss"><span class="w2-dot hidden"></span><span class="hub-ico">👹</span><span class="hub-name">Босс недели</span><span class="hub-sub">Ставки и игры наносят урон · 5 этапов наград</span><div class="w2-hpmini"><i style="width:100%"></i></div></button>
      <button class="hub-card" data-tab="w2-cards" style="--hc:#b26bff" id="w2-hub-cards"><span class="w2-dot hidden"></span><span class="hub-ico">🃏</span><span class="hub-name">Карты усилений</span><span class="hub-sub">×2, страховки, +кэф</span></button>
      <button class="hub-card" data-tab="w2-mastery" style="--hc:#ffb020" id="w2-hub-mastery"><span class="w2-dot hidden"></span><span class="hub-ico">🎓</span><span class="hub-name">Мастерство</span><span class="hub-sub">20 уровней в каждой игре</span></button>`);
  }
  const dot = (id, n) => { const el = $(id) && $(id).querySelector('.w2-dot'); if (el) { el.textContent = n; el.classList.toggle('hidden', !n); } };
  function hubRender() {
    const d = S.d; if (!d) return;
    const w = $('w2-week');
    if (w && d.mode) { w.classList.remove('hidden'); w.innerHTML = `<span class="w2-wi">${d.mode.icon}</span><div><b>${esc(d.mode.name)}</b><small>${esc(d.mode.text)}</small></div><span class="w2-left">⏳ ${left(d.mode.ends_at)}</span>`; }
    const b = d.boss;
    if (b && $('w2-hub-boss')) {
      const el = $('w2-hub-boss');
      el.querySelector('.hub-ico').textContent = b.boss.icon;
      el.querySelector('.hub-name').textContent = 'Босс недели: ' + b.boss.name;
      el.querySelector('.hub-sub').textContent = b.defeated ? 'Повержен! Новый босс — в понедельник' : `Этап ${b.stage + 1}/${b.max_stage} · осталось ${short(b.hp_left)} HP · ⏳ ${left(b.ends_at)}`;
      el.querySelector('.w2-hpmini i').style.width = (b.defeated ? 0 : b.hp_pct) + '%';
      dot('w2-hub-boss', b.ready + (b.prev ? b.prev.stages.length : 0));
    }
    const c = d.cards;
    if (c && $('w2-hub-cards')) {
      $('w2-hub-cards').querySelector('.hub-sub').textContent = c.active.length ? `Активна: ${c.active[0].icon} ${c.active[0].name}` : c.total ? `В инвентаре: ${c.total}` : '×2, страховки, +кэф';
      dot('w2-hub-cards', c.daily_ready ? '🎁' : 0);
    }
    const m = d.mastery;
    if (m && $('w2-hub-mastery')) {
      $('w2-hub-mastery').querySelector('.hub-sub').textContent = m.best ? `${m.best.icon} ${m.best.name}: ${m.best.level} ур. · ${m.best.title}` : '20 уровней в каждой игре';
      dot('w2-hub-mastery', m.ready);
    }
  }
  M.tabs.games = ((orig) => async () => { const p = orig ? orig() : null; load().catch(() => {}); return p; })(M.tabs.games);

  // окно «выпала карта»
  const cardTile = (c, extra = '') => `<div class="w2-card w2-rar-${c.rarity}"><span class="w2-ci">${c.icon}</span><b>${esc(c.name)}</b><span><span class="w2-tag">${esc(c.rarity_name || RAR[c.rarity])}</span></span><p>${esc(c.text || '')}</p>${c.cap ? `<small class="w2-cap">до +${fmt(c.cap)} PTS</small>` : ''}${extra}</div>`;
  function reveal(title, cards) {
    if (!cards || !cards.length) return;
    haptic('success');
    const el = document.createElement('div');
    el.className = 'w2-reveal';
    el.innerHTML = `<h3>${esc(title)}</h3><div class="w2-row">${cards.map((c) => cardTile(c)).join('')}</div><button class="btn btn-primary" type="button">Отлично!</button>`;
    el.addEventListener('click', (e) => { if (e.target === el || e.target.tagName === 'BUTTON') el.remove(); });
    document.body.appendChild(el);
  }

  // ==========================================================
  //  👹 Босс недели
  // ==========================================================
  panel('w2-boss', back + head('Босс недели', 'Твой личный босс: каждая ставка и каждый раунд в играх наносят ему урон') + '<div id="w2-boss-body">' + loading + '</div>');
  function stageRow(s, week, n) {
    const act = s.status === 'ready' ? `<button class="btn btn-sm btn-success" type="button" data-action="w2-boss-claim" data-week="${week}" data-n="${s.n}">Забрать</button>`
      : s.status === 'claimed' ? '<span class="pill">Получено ✓</span>' : '<span class="muted-note" style="border:0;background:none;width:auto">🔒</span>';
    return `<div class="w2-stage ${s.status}"><span class="w2-sn">${s.status === 'claimed' ? '✓' : s.n}</span>
      <div class="w2-st">Этап ${s.n}${n ? ` из ${n}` : ''} · урон ${short(s.need)}<small>+${fmt(s.reward)} PTS и карта: <span class="w2-rar-${s.card_rarity}"><span class="w2-tag">${esc(s.card_rarity_name)}</span></span></small></div>${act}</div>`;
  }
  function renderBoss() {
    const b = S.d && S.d.boss; const box = $('w2-boss-body'); if (!b || !box) return;
    const prev = b.prev && b.prev.stages.length ? `<div class="sub-head">Не забрано с прошлой недели · ${b.prev.boss.icon} ${esc(b.prev.boss.name)}</div>
      <div class="gcard">${b.prev.stages.map((s) => stageRow(s, b.prev.week)).join('')}<div class="muted-note" style="margin-top:8px">Награды прошлой недели можно забрать до конца этой.</div></div>` : '';
    box.innerHTML = `
      <div class="gcard w2-boss ${b.defeated ? 'dead' : ''}">
        <div class="w2-boss-ico">${b.boss.icon}</div>
        <h3>${esc(b.boss.name)}</h3>
        <div class="w2-sub">${b.defeated ? 'Повержен! Новый босс появится в понедельник' : `Этап ${b.stage + 1} из ${b.max_stage}`} · ⏳ ${left(b.ends_at)}</div>
        <div class="w2-hp"><i style="width:${b.defeated ? 0 : b.hp_pct}%"></i></div>
        <div class="w2-hp-t"><span>❤️ ${b.defeated ? 0 : fmt(b.hp_left)} HP</span><span>⚔️ Нанесено: ${fmt(b.dmg)}</span></div>
      </div>
      ${S.d.mode && S.d.mode.key === 'boss' ? `<div class="w2-week"><span class="w2-wi">👹</span><div><b>Неделя охоты</b><small>Весь урон по боссу ×2</small></div></div>` : ''}
      <div class="sub-head">Этапы и награды</div>
      <div class="gcard">${b.stages.map((s) => stageRow(s, b.week, b.max_stage)).join('')}</div>
      ${prev}
      <div class="muted-note">⚔️ ${esc(b.rules)} Карта «Удар ×3» утраивает урон на час. Урон засчитывается в течение минуты после ставки или раунда; ставка на матч бьёт сразу, а выигрыш — после расчёта.</div>`;
  }
  M.tabs['w2-boss'] = async () => { navTo('games'); renderBoss(); await load(true); renderBoss(); };
  M.actions['w2-boss-claim'] = async (el) => {
    el.disabled = true;
    try {
      const r = await post('/api/v2/w2/boss/claim', { week: el.dataset.week, stage: Number(el.dataset.n) });
      U.setBal(r.balance); setState('boss', r.state); S.d.boss = r.state; renderBoss();
      ok('👹 ' + r.message); reveal(`Этап ${el.dataset.n} пройден! +${fmt(r.reward)} PTS`, [r.card]);
      load(true).catch(() => {});
    } catch (e) { fail(e); el.disabled = false; }
  };

  // ==========================================================
  //  🃏 Карты усилений
  // ==========================================================
  panel('w2-cards', back + head('Карты усилений', 'Активируй карту перед ставкой или игрой — бонус придёт отдельной строкой в журнале') + '<div id="w2-cards-body">' + loading + '</div>');
  function renderCards() {
    const c = S.d && S.d.cards; const box = $('w2-cards-body'); if (!c || !box) return;
    const n = c.daily_count || 1;
    const daily = `<div class="gcard w2-daily ${c.daily_ready ? '' : 'off'}"><span class="w2-gift">🎁</span><div style="flex:1"><b>Карта дня</b><div class="muted-note" style="border:0;background:none;padding:0;margin:2px 0 0">${c.daily_ready ? `Бесплатно: ${n} ${plural(n, 'случайная карта', 'случайные карты', 'случайных карт')}` : 'Получено — следующая завтра'}</div></div>
      <button class="btn ${c.daily_ready ? 'btn-primary' : 'btn-ghost'}" type="button" data-action="w2-daily" ${c.daily_ready ? '' : 'disabled'}>${c.daily_ready ? 'Забрать' : '✓'}</button></div>`;
    const act = c.active.length ? `<div class="sub-head">Активные</div>${c.active.map((a) => `<div class="w2-active w2-rar-${a.rarity}"><span class="w2-ci">${a.icon}</span>
      <div class="w2-at"><b>${esc(a.name)}</b><small>${a.slot === 'timed' ? `⏳ ещё ${left(a.expires_at)}` : esc(a.wait)}</small></div>
      ${a.can_cancel ? `<button class="btn btn-sm btn-ghost" type="button" data-action="w2-card-cancel" data-id="${a.id}">Вернуть</button>` : ''}</div>`).join('')}` : '';
    const busy = (slot, type) => c.active.some((a) => (slot === 'timed' ? a.type === type : a.slot === slot));
    const inv = c.items.length ? `<div class="w2-grid">${c.items.map((it) => cardTile(it, `<span class="w2-cnt">×${it.count}</span>
      <button class="btn btn-sm ${busy(it.slot, it.type) ? 'btn-ghost' : 'btn-primary'}" type="button" data-action="w2-card-use" data-t="${it.type}" ${busy(it.slot, it.type) ? 'disabled' : ''}>${busy(it.slot, it.type) ? 'Занято' : 'Активировать'}</button>`)).join('')}</div>`
      : '<div class="empty">Карт пока нет — забери карту дня, бей босса и качай мастерство</div>';
    const recent = c.recent.length ? `<div class="sub-head">Последние срабатывания</div><div class="gcard">${c.recent.map((r) => `<div class="w2-recent"><span>${r.icon} ${esc(r.name)}</span><b class="${r.bonus ? 'gold' : ''}">${r.bonus ? '+' + fmt(r.bonus) : 'без бонуса'}</b></div>`).join('')}</div>` : '';
    const cat = (S.d.catalog || []).map((x) => `<div class="w2-recent"><span>${x.icon} ${esc(x.name)} <span class="w2-rar-${x.rarity}"><span class="w2-tag">${esc(x.rarity_name)}</span></span></span><small class="muted-note" style="border:0;background:none;width:auto;padding:0">${x.slot === 'sport' ? 'матч' : x.slot === 'game' ? 'игра' : 'час'}</small></div>`).join('');
    box.innerHTML = `${daily}${act}<div class="sub-head">Инвентарь · ${c.total}</div>${inv}${recent}
      <details class="acc" style="margin-top:12px"><summary>📖 Все карты и откуда они берутся</summary><div class="acc-body">${cat}
        <div class="muted-note" style="margin-top:8px">Карты дают: карта дня, этапы босса недели, уровни мастерства и случайное выпадение за ставки и игры от 1 000 PTS (до 3 в день).
        «На матч» — срабатывает на следующую ставку на матч (не фрибетом), «на игру» — на следующий раунд, начатый после активации, «на час» — действует 60 минут.
        Матч отменён — карта вернётся. Одновременно: одна карта на матч, одна на игру и любые разные часовые.</div></div></details>`;
  }
  M.tabs['w2-cards'] = async () => { navTo('games'); renderCards(); await load(true); renderCards(); };
  M.actions['w2-daily'] = async (el) => {
    el.disabled = true;
    try {
      const r = await post('/api/v2/w2/cards/daily');
      S.d.cards = Object.assign(S.d.cards, r.state, { daily_ready: false }); renderCards(); hubRender();
      reveal(r.cards.length > 1 ? 'Карты дня!' : 'Карта дня!', r.cards);
    } catch (e) { fail(e); el.disabled = false; }
  };
  M.actions['w2-card-use'] = async (el) => {
    const it = (S.d.cards.items || []).find((x) => x.type === el.dataset.t); if (!it) return;
    const yes = await dialog({ title: `${it.icon} ${it.name}`, text: it.text + (it.cap ? `\nБонус — не больше ${fmt(it.cap)} PTS.` : ''), okText: 'Активировать' });
    if (!yes) return;
    try { const r = await post('/api/v2/w2/cards/activate', { type: it.type }); haptic('success'); ok(r.message); S.d.cards = Object.assign(S.d.cards, r.state); renderCards(); hubRender(); } catch (e) { fail(e); }
  };
  M.actions['w2-card-cancel'] = async (el) => {
    try { const r = await post('/api/v2/w2/cards/cancel', { id: Number(el.dataset.id) }); ok('Карта вернулась в инвентарь'); S.d.cards = Object.assign(S.d.cards, r.state); renderCards(); hubRender(); } catch (e) { fail(e); }
  };

  // ==========================================================
  //  🎓 Мастерство
  // ==========================================================
  panel('w2-mastery', back + head('Мастерство', 'В каждой игре свой уровень от 1 до 20: награды PTS, карты и звания') + '<div id="w2-mastery-body">' + loading + '</div>');
  function renderMastery() {
    const m = S.d && S.d.mastery; const box = $('w2-mastery-body'); if (!m || !box) return;
    const all = m.games.reduce((a, g) => a + g.ready_pts, 0);
    const boost = S.d.mode && (S.d.mode.key === 'mastery' || S.d.mode.key === 'tower') ? `<div class="w2-week"><span class="w2-wi">${S.d.mode.icon}</span><div><b>${esc(S.d.mode.name)}</b><small>${esc(S.d.mode.text)}</small></div></div>` : '';
    box.innerHTML = `${boost}${m.ready ? `<button class="btn btn-success btn-block btn-lg" type="button" data-action="w2-mastery-claim" data-g="" style="margin-bottom:12px">Забрать всё: +${fmt(all)} PTS</button>` : ''}
      <div class="gcard">${m.games.map((g) => {
        const pct = g.max ? 100 : Math.min(100, (g.xp - g.xp_base) / Math.max(1, g.xp_next - g.xp_base) * 100);
        return `<div class="w2-m"><span class="w2-mi">${g.icon}<em>${g.level}</em></span>
          <div class="w2-mt"><b>${esc(g.name)}</b><span class="w2-title">${esc(g.title)}</span>
          <div class="w2-bar"><i style="width:${pct}%"></i></div>
          <small>${g.max ? 'Максимальный уровень 🏆' : `${fmt(g.xp)} / ${fmt(g.xp_next)} опыта · за ${g.level + 1} ур.: +${fmt(g.next_reward)}${g.next_card ? ' и карта' : ''}`}</small></div>
          ${g.ready ? `<button class="btn btn-sm btn-success" type="button" data-action="w2-mastery-claim" data-g="${g.game}">+${short(g.ready_pts)}</button>` : ''}</div>`;
      }).join('')}</div>
      <div class="muted-note">🎓 ${esc(m.rules)} Звания: 5 — Знаток, 10 — Мастер, 15 — Гроссмейстер, 20 — Легенда.</div>`;
  }
  M.tabs['w2-mastery'] = async () => { navTo('games'); renderMastery(); await load(true); renderMastery(); };
  M.actions['w2-mastery-claim'] = async (el) => {
    el.disabled = true;
    try {
      const r = await post('/api/v2/w2/mastery/claim', el.dataset.g ? { game: el.dataset.g } : {});
      U.setBal(r.balance); S.d.mastery = r.state; renderMastery(); hubRender(); ok('🎓 ' + r.message);
      if (r.cards && r.cards.length) reveal('Награда за мастерство!', r.cards);
    } catch (e) { fail(e); el.disabled = false; }
  };

  // ==========================================================
  //  Профиль: пункты меню + ❄️ снежинки
  // ==========================================================
  if (M.tabs.profile) {
    M.tabs.profile = ((orig) => async () => {
      const p = await orig();
      const body = $('profile-body'); if (!body) return p;
      const menu = body.querySelector('.menu');
      if (menu && !menu.querySelector('[data-tab="w2-boss"]')) {
        menu.insertAdjacentHTML('afterbegin', `<button data-tab="w2-boss"><span class="i">👹</span>Босс недели<small>награды за урон</small></button>
          <button data-tab="w2-cards"><span class="i">🃏</span>Карты усилений</button>
          <button data-tab="w2-mastery"><span class="i">🎓</span>Мастерство в играх</button>`);
      }
      const hide = body.querySelector('[data-action="toggle-hide"]');
      if (hide && window.MSP_WINTER && !$('w2-snow')) {
        hide.closest('.toggle').insertAdjacentHTML('afterend', `<div class="toggle" id="w2-snow"><span>❄️ Снежинки</span><button class="sw ${window.MSP_WINTER.snow() ? 'on' : ''}" data-action="w2-snow" aria-label="переключить снег"></button></div>`);
      }
      return p;
    })(M.tabs.profile);
  }
  M.actions['w2-snow'] = (el) => {
    if (!window.MSP_WINTER) return;
    const on = window.MSP_WINTER.setSnow(!window.MSP_WINTER.snow());
    el.classList.toggle('on', on); haptic('light');
    ok(on ? '❄️ Снежинки включены' : 'Снежинки выключены');
  };

  // ==========================================================
  //  🛠 Админка: режим недели + «всем по 1 000 000»
  // ==========================================================
  const admDrop = $('admin-dropdown-points');
  const admAnchor = admDrop ? admDrop.closest('details') : document.querySelector('#admin details.acc');
  if (admAnchor) {
    admAnchor.insertAdjacentHTML('afterend', `
      <details class="acc" id="w2-adm-mode"><summary>📅 Режим недели</summary><div class="acc-body">
        <div id="w2-adm-mode-cur" class="w2-adm-stats">Загрузка...</div>
        <select id="w2-adm-mode-sel" class="input"></select>
        <button class="btn btn-primary btn-block" type="button" data-action="w2-adm-mode" style="margin-top:8px">Сохранить режим этой недели</button>
      </div></details>
      <details class="acc" id="w2-adm-reset"><summary>⚠️ Всем по 1 000 000 баллов</summary><div class="acc-body">
        <div id="w2-adm-reset-stats" class="w2-adm-stats">Загрузка...</div>
        <div class="muted-note" style="margin-bottom:8px">Баланс КАЖДОГО игрока станет ровно 1 000 000 PTS: у кого больше — срежется, у кого меньше — поднимется. Открытые ставки, фрибеты, скины и карты не трогаются. Отменить нельзя.</div>
        <button class="btn btn-block w2-danger" type="button" data-action="w2-adm-reset">Сбросить балансы всем</button>
      </div></details>`);
    async function admLoad() {
      try {
        const [m, p] = await Promise.all([api('/api/v2/w2/admin/mode'), api('/api/v2/w2/admin/reset/preview')]);
        const cur = m.modes.find((x) => x.key === m.current) || {};
        $('w2-adm-mode-cur').innerHTML = `Сейчас: <b>${cur.icon || ''} ${esc(cur.name || m.current)}</b> (${esc(m.week)})${m.forced_env ? '<br>⚠️ задан переменной W2_MODE на сервере' : ''}`;
        $('w2-adm-mode-sel').innerHTML = `<option value="">🔄 Авто (по кругу): ${esc((m.modes.find((x) => x.key === m.auto) || {}).name || '')}</option>` +
          m.modes.map((x) => `<option value="${x.key}" ${x.key === m.current ? 'selected' : ''}>${x.icon} ${esc(x.name)} — ${esc(x.text)}</option>`).join('');
        $('w2-adm-reset-stats').innerHTML = `Игроков: <b>${fmt(p.users)}</b> · всего PTS: <b>${fmt(p.total)}</b><br>Больше 1 млн: <b>${fmt(p.above)}</b> · меньше: <b>${fmt(p.below)}</b> · самый большой баланс: <b>${fmt(p.max)}</b><br>После сброса всего PTS: <b>${fmt(p.after_total)}</b>`;
        S.confirm = p.confirm;
      } catch (e) { const t = $('w2-adm-reset-stats'); if (t) t.textContent = e.message; }
    }
    M.actions['w2-adm-mode'] = async () => {
      try { const r = await post('/api/v2/w2/admin/mode', { key: $('w2-adm-mode-sel').value }); ok(r.message); admLoad(); load(true).catch(() => {}); } catch (e) { fail(e); }
    };
    M.actions['w2-adm-reset'] = async () => {
      const word = S.confirm || 'МИЛЛИОН';
      const v = await dialog({ danger: true, title: '⚠️ Сбросить балансы всем?', text: `Баланс каждого игрока станет ровно 1 000 000 PTS. Это нельзя отменить.\nДля подтверждения введите слово ${word}.`,
        fields: [{ name: 'w', label: `Слово ${word}`, value: '' }], okText: 'Сбросить' });
      if (!v) return;
      try { const r = await post('/api/v2/w2/admin/reset', { confirm: v.w }); haptic('success'); ok(r.message); admLoad(); if (M.loadMe) M.loadMe().catch(() => {}); } catch (e) { fail(e); }
    };
    M.tabs.admin = ((orig) => async () => { const p = orig ? orig() : null; admLoad(); return p; })(M.tabs.admin);
  }

  // ==========================================================
  //  Журнал: подписи для новых видов операций
  // ==========================================================
  const KIND = { w2_card: ['🃏', 'Карта усиления'], w2_boss: ['👹', 'Босс недели'], w2_mastery: ['🎓', 'Мастерство'], w2_week: ['📅', 'Режим недели'], admin_reset: ['🔄', 'Сброс балансов'] };
  const ledger = $('ledger-list');
  if (ledger) {
    const fix = () => $$('#ledger-list .tx').forEach((tx) => {
      if (tx.dataset.w2) return;
      tx.dataset.w2 = '1';
      const small = tx.querySelector('.tt small'), ic = tx.querySelector('.ic');
      if (!small || !ic) return;
      const k = Object.keys(KIND).find((x) => small.textContent.startsWith(x + ' ·'));
      if (k) { ic.textContent = KIND[k][0]; small.textContent = small.textContent.replace(k, KIND[k][1]); }
    });
    new MutationObserver(fix).observe(ledger, { childList: true });
  }

  // ==========================================================
  //  Бонусы сразу после раунда: «Неделя возврата» 5%, карты, урон боссу.
  //  Сервер досчитывает их сверкой; здесь мы просим сверку сразу и показываем начисление.
  // ==========================================================
  const SY = { since: null, t: 0, busy: false };
  const GAME_RE = /\/api\/v2\/((games|ng|tower|roulette|crash|chess|penalty)\/|vfoot\/watched)/; // vfoot — после трансляции, чтобы бонус не выдал счёт
  async function syncNow(retry = true) {
    if (SY.busy) { clearTimeout(SY.t); SY.t = setTimeout(() => syncNow(retry), 1500); return; }
    SY.busy = true;
    try {
      if (SY.since == null) { SY.since = (await post('/api/v2/w2/sync', {})).top; }
      const r = await post('/api/v2/w2/sync', { since: SY.since });
      SY.since = r.top;
      if (r.credits && r.credits.length) {
        const sum = r.credits.reduce((a, c) => a + c.amount, 0);
        const notes = [...new Set(r.credits.map((c) => c.note))];
        ok(`${notes.length === 1 ? notes[0] : (r.credits.some((c) => c.kind === 'w2_week') ? '💸 Бонусы режима недели и карт' : '🃏 Бонусы карт')}: +${fmt(sum)} PTS`);
        U.setBal(r.balance); haptic('success');
        if (S.d) S.at = 0;
      } else if (!r.ran && retry) { clearTimeout(SY.t); SY.t = setTimeout(() => syncNow(false), 3500); }
    } catch (_) { /* не мешаем игре */ } finally { SY.busy = false; }
  }
  const _fetch = window.fetch;
  window.fetch = function (u, o) {
    const p = _fetch.apply(this, arguments);
    try {
      const url = typeof u === 'string' ? u : (u && u.url) || '';
      if (o && String(o.method || '').toUpperCase() === 'POST' && GAME_RE.test(url)) {
        p.then((res) => { if (res && res.ok) { clearTimeout(SY.t); SY.t = setTimeout(() => syncNow(true), 1200); } }).catch(() => {});
      }
    } catch (_) { /* ignore */ }
    return p;
  };
  post('/api/v2/w2/sync', {}).then((r) => { if (SY.since == null) SY.since = r.top; }).catch(() => {});

  setTimeout(() => load().catch(() => {}), 3000);
})();
