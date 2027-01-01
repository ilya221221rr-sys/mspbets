/* ==========================================================
   MSPBETS — аукцион режима: 🏺 Золотой фарфор, 🎲 Семёрка, 🌗 Свет и Тень.
   Клиент только рисует: фазы, торги и ход решает сервер (extras/auctionmodes.py).
   Режим забирается на аукционе (ставки escrow), победителю — эксклюзив на 3 дня.
   ========================================================== */
(() => {
  'use strict';
  const M = window.MSP;
  if (!M || !M.U) return;
  const { api, post, toast, ok, fail, esc, haptic, sleep, state, U } = M;
  const $ = (id) => document.getElementById(id);
  const $$ = (s, r) => Array.from((r || document).querySelectorAll(s));
  const main = document.querySelector('main.main');
  const anchor = $('history');
  if (!main) return;
  const panel = (id, html) => { const s = document.createElement('section'); s.id = id; s.className = 'panel hidden'; s.innerHTML = html; main.insertBefore(s, anchor); };
  const back = '<button class="back" type="button" data-tab="games">← Игры</button>';
  const fmt = M.fmt;

  // ---------- карточки в хабе игр ----------
  const hub = document.querySelector('#games .hub');
  if (hub) {
    hub.insertAdjacentHTML('afterbegin', `
      <button class="hub-card wide" data-tab="auction" style="--hc:#FFD166"><span class="ng-new">NEW</span><span class="hub-ico">🏺</span><span class="hub-name">Аукцион режима</span><span class="hub-sub">RTP 99% · ×1,98 · забери режим на 3 дня</span></button>
      <button class="hub-card" data-tab="auction" data-am-mode="porcelain" style="--hc:#E8C77A"><span class="hub-ico">🏺</span><span class="hub-name">Золотой фарфор</span><span class="hub-sub">Торги · RTP 99%</span></button>
      <button class="hub-card" data-tab="auction" data-am-mode="seven" style="--hc:#FF8FA3"><span class="hub-ico">🎲</span><span class="hub-name">Семёрка</span><span class="hub-sub">Торги · RTP 99%</span></button>
      <button class="hub-card" data-tab="auction" data-am-mode="lightshadow" style="--hc:#8E8ECB"><span class="hub-ico">🌗</span><span class="hub-name">Свет и Тень</span><span class="hub-sub">Торги · RTP 99%</span></button>`);
  }
  const navGames = () => $$('.nav-btn').forEach((b) => b.classList.toggle('active', b.dataset.tab === 'games'));

  const AM = {
    cfg: null,        // /api/v2/am/config
    mode: null,       // выбранная вкладка режима
    busy: false,
    timer: 0,
    refresh: 0,
    lastCountdown: -1,
    lastPhase: null,
  };

  // ---------- панель ----------
  panel('auction', `${back}
    <div class="panel-head"><h2>🏺 Аукцион режима</h2><p>Три режима с RTP 99% — забери один из них на аукционе и играйте эксклюзивно 3 дня.</p></div>

    <div class="am-status" id="am-status"></div>

    <div class="label">Режим</div>
    <div class="tw-levels" id="am-modes"></div>

    <div class="gcard" id="am-mode-card"></div>

    <div class="gcard" id="am-actions"></div>

    <div class="am-history" id="am-history"></div>
    <div class="rtp-note" id="am-rules"></div>`);

  const MODE_INFO = {
    porcelain: { name: 'Золотой фарфор', icon: '🏺', color: '#E8C77A',
      desc: 'Режим аукциона «Золотой фарфор» — 50% шанс, выплата ×1,98 по ставке. Забран на аукционе — играет только победитель 3 дня.' },
    seven: { name: 'Семёрка', icon: '🎲', color: '#FF8FA3',
      desc: 'Режим аукциона «Семёрка» — 50% шанс, выплата ×1,98 по ставке. Забран на аукционе — играет только победитель 3 дня.' },
    lightshadow: { name: 'Свет и Тень', icon: '🌗', color: '#8E8ECB',
      desc: 'Режим аукциона «Свет и Тень» — 50% шанс, выплата ×1,98 по ставке. Забран на аукционе — играет только победитель 3 дня.' },
  };

  // ---------- рендер ----------
  const phaseLabel = (p) => (p === 'auction' ? '🔨 Аукцион' : '⚔️ Игра');
  const phaseCls = (p) => (p === 'auction' ? 'auction' : 'active');

  function renderModes() {
    const cfg = AM.cfg;
    const cur = cfg ? cfg.mode_key : null;
    $('am-modes').innerHTML = cfg.modes.map((m) => `
      <button type="button" class="tw-lv${AM.mode === m.key ? ' active' : ''}${cur === m.key ? ' cur' : ''}" data-action="am-mode" data-v="${m.key}" style="--mc:${MODE_INFO[m.key].color}">
        <b>${MODE_INFO[m.key].icon} ${m.name}</b><small>${m.icon && m.icon !== MODE_INFO[m.key].icon ? '' : ''}${cur === m.key ? '· сейчас в цикле' : 'RTP 99%'}</small></button>`).join('');
  }

  function renderStatus() {
    const cfg = AM.cfg;
    const el = $('am-status');
    if (!cfg) { el.innerHTML = '<div class="res-pop">Загрузка цикла аукциона…</div>'; return; }
    const m = MODE_INFO[cfg.mode_key];
    const secs = Math.max(0, cfg.remaining_seconds);
    const h = Math.floor(secs / 3600), mn = Math.floor((secs % 3600) / 60), s = secs % 60;
    const t = `${String(h).padStart(2, '0')}:${String(mn).padStart(2, '0')}:${String(s).padStart(2, '0')}`;
    let top = '';
    if (cfg.phase === 'auction') {
      top = cfg.top_bid > 0
        ? `Текущая вершина: <b>${fmt(cfg.top_bid)} PTS</b>${cfg.top_bidder_name ? ` · ${esc(cfg.top_bidder_name)}` : ''}`
        : 'Пока нет ставок — будьте первым';
    } else {
      const me = state.me && state.me.user_id;
      if (cfg.winner_uid === me) top = `🏆 Вы выиграли аукцион (${fmt(cfg.winner_bid)} PTS) — режим только для вас`;
      else top = `🏆 Режим забран${cfg.winner_uid ? ` пользователем #${cfg.winner_uid}` : ''} (${fmt(cfg.winner_bid)} PTS)`;
    }
    el.innerHTML = `
      <div class="am-line"><span class="am-badge ${phaseCls(cfg.phase)}">${phaseLabel(cfg.phase)}</span>
        <span class="am-mode-name">${m.icon} ${m.name}</span>
        <span class="am-cycle">цикл №${cfg.cycle}</span>
        <span class="am-timer" id="am-timer">⏳ ${t}</span></div>
      <div class="am-top">${top}</div>`;
  }

  function renderModeCard() {
    const cfg = AM.cfg;
    const key = AM.mode;
    const info = MODE_INFO[key];
    const cur = cfg && cfg.mode_key === key;
    const phase = cfg ? cfg.phase : null;
    $('am-mode-card').innerHTML = `
      <div class="am-mode-card" style="--mc:${info.color}">
        <div class="am-mode-ico">${info.icon}</div>
        <div class="am-mode-body">
          <b>${info.name}</b>
          <small>${info.desc}</small>
        </div>
        <span class="am-state ${cur ? phaseCls(phase) : ''}">${!cfg ? '' : cur ? (phase === 'auction' ? 'аукцион' : 'игра') : 'в очереди'}</span>
      </div>
      <div class="rtp-note">50% шанс · выплата ×1,98 · RTP 99% · минимум ставка ${cfg ? fmt(cfg.min_bid) : '—'} PTS</div>`;
  }

  function renderActions() {
    const cfg = AM.cfg;
    const el = $('am-actions');
    if (!cfg) { el.innerHTML = ''; return; }
    const cur = cfg.mode_key === AM.mode;
    const me = state.me && state.me.user_id;
    if (!cur) {
      el.innerHTML = `<div class="res-pop">Сейчас на аукционе режим «${MODE_INFO[cfg.mode_key].name}». Выбранный режим — в очереди цикла.</div>`;
      return;
    }
    if (cfg.phase === 'auction') {
      const top = cfg.top_bid;
      const next = top > 0 ? top + 50000 : cfg.min_bid;
      el.innerHTML = `
        <div class="label">Ставка на аукцион, PTS (мин. ${fmt(cfg.min_bid)})</div>
        ${U.betBox('am-bid', Math.max(cfg.min_bid, next))}
        <div class="am-quick" id="am-quick">
          <button class="chip" type="button" data-action="am-bid-quick" data-v="min">Мин.</button>
          <button class="chip" type="button" data-action="am-bid-quick" data-v="next">+50k от вершины</button>
          <button class="chip" type="button" data-action="am-bid-quick" data-v="half">½ от баланса</button>
          <button class="chip" type="button" data-action="am-bid-quick" data-v="max">MAX</button>
        </div>
        <button class="btn btn-primary btn-block btn-lg" style="margin-top:10px" data-action="am-bid">🔨 Поставить на аукцион</button>
        <div class="rtp-note">Ставка заходит в эйскроу: если не выиграете аукцион — вернётся в полном объёме.</div>`;
      return;
    }
    // active
    if (cfg.winner_uid === me) {
      el.innerHTML = `
        <div class="res-pop win">🏆 Режим «${MODE_INFO[AM.mode].name}» только для вас — сделайте ход</div>
        ${U.betBox('am-bet', cfg.min_bet)}
        <div class="am-sides" id="am-sides">
          <button class="btn btn-primary btn-block" type="button" data-action="am-play" data-side="a">🅰 Сторона А</button>
          <button class="btn btn-primary btn-block" type="button" data-action="am-play" data-side="b">🅱 Сторона Б</button>
        </div>
        <div class="rtp-note">50% шанс · выплата ×1,98 по ставке · RTP 99%</div>`;
    } else {
      el.innerHTML = `<div class="res-pop">⏳ Режим уже забран другим игроком — дождитесь следующего аукциона.</div>`;
    }
  }

  function renderHistory() {
    const cfg = AM.cfg;
    $('am-history').innerHTML = '<div class="label">История циклов</div><div class="am-hist-list" id="am-hist-list"><div class="res-pop">Загрузка…</div></div>';
    api('/api/v2/am/history?limit=10').then((d) => {
      const list = $('am-hist-list');
      if (!list) return;
      if (!d.history.length) { list.innerHTML = '<div class="res-pop">Циклы ещё не начались</div>'; return; }
      list.innerHTML = d.history.map((h) => {
        const info = MODE_INFO[h.mode_key] || { name: h.mode, icon: '⚙️' };
        const kind = h.kind === 'auction_won' ? '🔨 забран' : '🏁 закончен';
        return `<div class="am-hist-item"><span class="am-hist-ico">${info.icon || '⚙️'}</span>
          <b>${esc(h.mode)}</b><small>${kind} · цикл №${h.cycle} · ${fmt(h.winner_bid)} PTS${h.winner_uid ? ` · #${h.winner_uid}` : ''}</small></div>`;
      }).join('');
    }).catch(() => { const l = $('am-hist-list'); if (l) l.innerHTML = ''; });
  }

  function renderAll() {
    renderStatus(); renderModes(); renderModeCard(); renderActions();
  }

  // ---------- действия ----------
  M.actions['am-mode'] = (el) => {
    AM.mode = el.dataset.v;
    haptic('light');
    renderModes(); renderModeCard(); renderActions();
  };

  M.actions['am-bid-quick'] = (el) => {
    const inp = $('am-bid');
    if (!inp) return;
    const cfg = AM.cfg;
    const bal = Math.floor((state.me && state.me.balance) || 0);
    const cur = Math.floor(Number(inp.value)) || cfg.min_bid;
    const v = el.dataset.v;
    if (v === 'min') inp.value = cfg.min_bid;
    else if (v === 'next') inp.value = cfg.top_bid > 0 ? cfg.top_bid + 50000 : Math.max(cfg.min_bid, cfg.top_bid + 50000);
    else if (v === 'half') inp.value = Math.max(cfg.min_bid, Math.floor(bal / 2));
    else inp.value = Math.max(cfg.min_bid, bal);
    haptic('light');
  };

  M.actions['am-bid'] = async (el) => {
    if (AM.busy) return;
    AM.busy = true;
    const btn = el;
    btn.disabled = true;
    try {
      const bid = U.bet('am-bid');
      const r = await post('/api/v2/am/bid', { bid });
      haptic('medium');
      AM.cfg = r;
      U.after(r);
      renderAll();
      ok(`Ставка ${fmt(r.bid)} PTS принята · вершина аукциона`);
    } catch (e) {
      fail(e);
    } finally {
      AM.busy = false;
      btn.disabled = false;
    }
  };

  M.actions['am-play'] = async (el) => {
    if (AM.busy) return;
    AM.busy = true;
    const btn = el;
    btn.disabled = true;
    try {
      const side = el.dataset.side;
      const bet = U.bet('am-bet');
      const r = await post('/api/v2/am/play', { side, bet });
      haptic(r.win ? 'success' : 'error');
      if (!document.documentElement.classList.contains('lite')) await sleep(350);
      AM.cfg = r;
      U.after(r);
      renderAll();
      const elRes = $('am-actions');
      if (elRes) {
        const note = document.createElement('div');
        note.className = 'res-pop ' + (r.win ? 'win' : 'lose');
        note.textContent = r.win ? `+${fmt(r.payout)} PTS · ×1,98 по ставке ${fmt(bet)}` : 'Проигрыш — ставка сгорила';
        elRes.insertBefore(note, elRes.firstChild);
        setTimeout(() => note.remove(), 2600);
      }
    } catch (e) {
      fail(e);
    } finally {
      AM.busy = false;
      btn.disabled = false;
    }
  };

  // ---------- загрузка и таб ----------
  const load = async () => {
    try { AM.cfg = await api('/api/v2/am/config'); }
    catch (e) { fail(e); return; }
    renderAll();
    renderHistory();
  };

  M.tabs.auction = async () => {
    navGames();
    if (!AM.mode) AM.mode = AM.cfg && AM.cfg.mode_key ? AM.cfg.mode_key : 'porcelain';
    await load();
    AM.timer = setInterval(() => {
      if (document.hidden) return;
      const t = $('am-timer');
      if (!t || !AM.cfg) return;
      const rem = Math.max(0, AM.cfg.remaining_seconds - 1);
      AM.cfg.remaining_seconds = rem;
      const h = Math.floor(rem / 3600), mn = Math.floor((rem % 3600) / 60), s = rem % 60;
      t.textContent = `⏳ ${String(h).padStart(2, '0')}:${String(mn).padStart(2, '0')}:${String(s).padStart(2, '0')}`;
      if (rem === 0) { load(); } // фаза закончилась — перезагрузить цикл
    }, 1000);
    AM.refresh = setInterval(() => { if (!document.hidden) { load(); } }, 15000);
  };

  // закрытие: остановить таймеры
  const oldLeave = M.leave;
  M.leave = (name) => {
    if (name === 'auction') { clearInterval(AM.timer); clearInterval(AM.refresh); }
    if (oldLeave) oldLeave(name);
  };
})();
