/* ==========================================================
   MSPBETS — «Виртуальный футбол» (extras/vfoot.py).
   Тур из 6 матчей реальных клубов меняется каждые 3 минуты. Выбери до 3 исходов, жми «Смотреть» —
   сервер сразу разыгрывает матч, а здесь он идёт текстовой трансляцией 90 минут за 30 секунд.
   Выигрыш уже зачислен на сервере, баланс на экране обновляется в конце трансляции.
   ========================================================== */
(() => {
  'use strict';
  const M = window.MSP;
  if (!M || !M.U) return;
  const { api, post, fail, fmt, esc, haptic, U } = M;
  const $ = (id) => document.getElementById(id);
  const main = document.querySelector('main.main');
  const anchor = $('history');
  if (!main) return;
  const DUR = 30000;
  const GROUPS = [['1', 'X', '2'], ['over', 'under'], ['btts_yes', 'btts_no'], ['late_yes', 'late_no']];
  const SHORT = { 1: 'П1', X: 'Х', 2: 'П2', over: 'ТБ 2,5', under: 'ТМ 2,5', btts_yes: 'Обе да', btts_no: 'Обе нет', late_yes: "Гол 81–90'", late_no: "Без гола 81–90'" };
  const ICON = { goal: '⚽', shot: '🎯', save: '🧤', corner: '🚩', yellow: '🟨', post: '🥅', attack: '⚡', offside: '🚫' };

  const hub = document.querySelector('#games .hub');
  if (hub) hub.insertAdjacentHTML('afterbegin', `<button class="hub-card wide" data-tab="vfoot" style="--hc:#3FA9F5"><span class="vf-new">NEW</span><span class="hub-ico">📺</span><span class="hub-name">Виртуальный футбол</span><span class="hub-sub">Реальные клубы · матч за 30 секунд · исход, тотал, гол в концовке</span></button>`);

  const sec = document.createElement('section');
  sec.id = 'vfoot'; sec.className = 'panel hidden';
  sec.innerHTML = `<button class="back" type="button" data-tab="games">← Игры</button>
    <div class="panel-head"><h2>Виртуальный футбол</h2><p>Выбери матч и до 3 исходов — матч сыграется прямо сейчас, только для тебя</p></div>
    <div id="vf-list-wrap">
      <div class="vf-tour"><span id="vf-tour">Тур</span><span id="vf-timer"></span></div>
      <div id="vf-list"></div>
    </div>
    <div id="vf-live" class="hidden"></div>`;
  main.insertBefore(sec, anchor);

  const VF = { d: null, open: null, picks: {}, timer: 0, live: null, busy: false };

  function renderList() {
    const d = VF.d; if (!d) return;
    $('vf-tour').textContent = `Тур №${d.tour % 10000}`;
    $('vf-list').innerHTML = d.matches.map((m) => {
      const open = VF.open === m.idx;
      const sel = open ? Object.keys(VF.picks) : [];
      return `<div class="gcard vf-match${open ? ' open' : ''}">
        <button type="button" class="vf-head" data-action="vf-open" data-i="${m.idx}"><small>${esc(m.league)}</small><b>${esc(m.home)} — ${esc(m.away)}</b>
          <span class="vf-1x2"><i>П1 ${m.odds['1'].toFixed(2)}</i><i>Х ${m.odds.X.toFixed(2)}</i><i>П2 ${m.odds['2'].toFixed(2)}</i></span></button>
        ${open ? `<div class="vf-markets">${GROUPS.map((g) => `<div class="vf-row">${g.map((k) => `<button type="button" class="vf-odd${sel.includes(k) ? ' on' : ''}" data-action="vf-pick" data-k="${k}"><small>${SHORT[k]}</small><b>${m.odds[k].toFixed(2)}</b></button>`).join('')}</div>`).join('')}
          <div style="margin-top:8px">${U.betBox('vf-bet', 1000)}</div>
          <div class="vf-sum" id="vf-sum"></div>
          <button class="btn btn-primary btn-block btn-lg" type="button" data-action="vf-play" ${sel.length ? '' : 'disabled'}>📺 Смотреть матч</button></div>` : ''}
      </div>`;
    }).join('') + `<div class="rtp-note">Сила клубов — по атаке и обороне, коэффициенты считаются из той же модели (RTP 96%). Матч разыгрывает сервер в момент ставки — общего «живого» матча нет. До 3 исходов на матч, сумма ставки — на каждый исход.</div>`;
    sumLine();
  }
  function sumLine() {
    const el = $('vf-sum'); if (!el) return;
    const n = Object.keys(VF.picks).length;
    let b = 0; try { b = U.bet('vf-bet'); } catch (_) { b = 0; }
    el.textContent = n ? `Исходов: ${n} · всего ${fmt(b * n)} PTS` : 'Выберите от 1 до 3 исходов';
  }
  function tick() {
    if (!VF.d || sec.classList.contains('hidden')) { clearInterval(VF.timer); VF.timer = 0; return; }
    const left = Math.max(0, Math.round((VF.endAt - Date.now()) / 1000));
    $('vf-timer').textContent = `новый тур через ${Math.floor(left / 60)}:${String(left % 60).padStart(2, '0')}`;
    if (!left && !VF.live && !VF.open) load().catch(() => {});
  }
  async function load() {
    VF.d = await api('/api/v2/vfoot/tour');
    VF.endAt = Date.now() + VF.d.ends_in * 1000;
    renderList();
    if (!VF.timer) VF.timer = setInterval(tick, 1000);
    tick();
  }

  M.tabs.vfoot = async () => {
    document.querySelectorAll('.nav-btn').forEach((b) => b.classList.toggle('active', b.dataset.tab === 'games'));
    if (VF.live) return;
    $('vf-list-wrap').classList.remove('hidden'); $('vf-live').classList.add('hidden');
    VF.open = null; VF.picks = {};
    $('vf-list').innerHTML = '<div class="skeleton"></div><div class="skeleton"></div>';
    try { await load(); } catch (e) { fail(e); }
  };
  M.actions['vf-open'] = (el) => { const i = Number(el.dataset.i); VF.open = VF.open === i ? null : i; VF.picks = {}; haptic('light'); renderList(); };
  M.actions['vf-pick'] = (el) => {
    const k = el.dataset.k;
    if (VF.picks[k]) delete VF.picks[k];
    else {
      if (Object.keys(VF.picks).length >= 3) { M.toast('Не больше 3 исходов на матч'); return; }
      VF.picks[k] = 1;
    }
    haptic('light');
    const b = $('vf-bet') ? $('vf-bet').value : null;
    renderList(); if (b != null && $('vf-bet')) $('vf-bet').value = b;
    sumLine();
  };
  sec.addEventListener('input', (e) => { if (e.target && e.target.id === 'vf-bet') sumLine(); });

  M.actions['vf-play'] = async () => {
    if (VF.busy || VF.open == null) return;
    let bet; try { bet = U.bet('vf-bet'); } catch (e) { fail(e); return; }
    const picks = Object.keys(VF.picks).map((market) => ({ market, bet }));
    VF.busy = true;
    try {
      const r = await post('/api/v2/vfoot/play', { tour: VF.d.tour, idx: VF.open, picks });
      haptic('medium');
      U.setBal(r.balance - r.payout); // ставка списана; выигрыш покажем в конце трансляции
      broadcast(r);
    } catch (e) { fail(e); if (/Тур уже/.test(e.message)) load().catch(() => {}); }
    finally { VF.busy = false; }
  };

  function broadcast(r) {
    const m = r.match;
    VF.live = { r, t0: Date.now(), shown: 0, raf: 0, done: false };
    $('vf-list-wrap').classList.add('hidden');
    const box = $('vf-live'); box.classList.remove('hidden');
    box.innerHTML = `<div class="gcard vf-board">
        <div class="vf-league">${esc(m.league)} · 📺 трансляция</div>
        <div class="vf-score"><span class="vf-team">${esc(m.home)}</span><b id="vf-sc">0 : 0</b><span class="vf-team">${esc(m.away)}</span></div>
        <div class="vf-min" id="vf-min">0'</div>
        <div class="vf-bar"><i id="vf-bar"></i></div>
        <div class="vf-picks">${r.picks.map((p) => `<span>${esc(p.name)} · ${p.odds.toFixed(2)} · ${fmt(p.bet)}</span>`).join('')}</div>
      </div>
      <div class="gcard vf-feed" id="vf-feed"><div class="vf-ev muted">Стартовый свисток! ⚽</div></div>
      <div class="res-pop" id="vf-res"></div>
      <button class="btn btn-ghost btn-block" type="button" id="vf-skip" data-action="vf-skip">⏩ Пропустить</button>`;
    step();
  }
  function step() {
    const L = VF.live; if (!L || L.done) return;
    const sim = L.r.sim, ev = sim.events;
    const minute = Math.min(90, Math.floor((Date.now() - L.t0) / DUR * 90));
    const feed = $('vf-feed');
    if (!feed) { L.done = true; return; }
    while (L.shown < ev.length && ev[L.shown].min <= minute) {
      const e = ev[L.shown++];
      if (e.min > 45 && !L.ht) { L.ht = true; feed.insertAdjacentHTML('afterbegin', `<div class="vf-ev muted">Перерыв · ${sim.ht[0]} : ${sim.ht[1]}</div>`); }
      if (e.type === 'goal') { $('vf-sc').textContent = `${e.score[0]} : ${e.score[1]}`; $('vf-sc').classList.remove('flash'); void $('vf-sc').offsetWidth; $('vf-sc').classList.add('flash'); haptic('medium'); }
      feed.insertAdjacentHTML('afterbegin', `<div class="vf-ev${e.type === 'goal' ? ' goal' : ''}"><span class="vf-t">${e.min}'</span>${ICON[e.type] || '•'} ${esc(e.text)}${e.type === 'goal' ? ` <b>${e.score[0]}:${e.score[1]}</b>` : ''}</div>`);
    }
    if (minute > 45 && !L.ht) { L.ht = true; feed.insertAdjacentHTML('afterbegin', `<div class="vf-ev muted">Перерыв · ${sim.ht[0]} : ${sim.ht[1]}</div>`); }
    $('vf-min').textContent = `${minute}'`;
    $('vf-bar').style.width = (minute / 90 * 100) + '%';
    if (minute >= 90) { finish(); return; }
    L.raf = setTimeout(step, 120);
  }
  M.actions['vf-skip'] = () => { const L = VF.live; if (!L || L.done) return; clearTimeout(L.raf); L.t0 = Date.now() - DUR; step(); };
  function finish() {
    const L = VF.live; if (!L || L.done) return;
    L.done = true; clearTimeout(L.raf);
    const r = L.r, [gh, ga] = r.sim.score;
    $('vf-feed').insertAdjacentHTML('afterbegin', `<div class="vf-ev end">Финальный свисток · ${gh} : ${ga}</div>`);
    const lines = r.picks.map((p) => `<div class="vf-pr ${p.win ? 'win' : 'lose'}">${p.win ? '✅' : '❌'} ${esc(p.name)} · ${p.odds.toFixed(2)}<b>${p.win ? '+' + fmt(p.payout) : '−' + fmt(p.bet)}</b></div>`).join('');
    const rs = $('vf-res');
    rs.className = 'res-pop ' + (r.payout ? 'win' : 'lose');
    rs.innerHTML = `<div>${r.payout ? `Выигрыш +${fmt(r.payout)} PTS` : 'Ставка не зашла'}</div>${lines}`;
    $('vf-skip').outerHTML = `<button class="btn btn-primary btn-block btn-lg" type="button" data-action="vf-again">Ещё матч</button>`;
    U.after({ balance: r.balance, unlocked: r.unlocked });
    if (r.payout) haptic('success');
    post('/api/v2/vfoot/watched', {}).catch(() => {}); // после этого — сверка бонусов (кэшбэк, карты)
  }
  M.actions['vf-again'] = () => { VF.live = null; M.tabs.vfoot(); };
  // ушёл с вкладки во время трансляции — досчитаем сразу, чтобы баланс не «завис»
  document.addEventListener('click', (e) => {
    const t = e.target.closest && e.target.closest('[data-tab]');
    if (t && t.dataset.tab !== 'vfoot' && VF.live && !VF.live.done) { clearTimeout(VF.live.raf); VF.live.t0 = Date.now() - DUR; step(); VF.live = null; }
    else if (t && t.dataset.tab !== 'vfoot' && VF.live && VF.live.done) VF.live = null;
  }, true);
})();
