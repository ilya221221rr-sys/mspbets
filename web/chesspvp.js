/* ==========================================================
   MSPBETS — «Шахматы с другом» на PTS (вкладка «👥 С другом» в «Шахматах»).
   Вызов по ссылке t.me/<бот>?startapp=chess_КОД или по @username, блиц / рапид / 1 день на ход.
   Без вебсокетов: партия опрашивается, только пока её экран открыт. Сервер: extras/chesspvp.py.
   Нужен web/chess.js (общая доска window.MSP_CHESS).
   ========================================================== */
(() => {
  'use strict';
  const M = window.MSP, C = window.MSP_CHESS;
  if (!M || !M.U || !C) return;
  const { api, post, ok, fail, fmt, esc, haptic, dialog, toast, U } = M;
  const tg = M.tg;
  const $ = (id) => document.getElementById(id);
  const $$ = (s) => Array.from(document.querySelectorAll(s));
  const box = $('ch-pvp');
  if (!box) return;
  const COL = { w: 'белыми', b: 'чёрными', random: 'случайным цветом' };

  box.innerHTML = `
    <div id="cp-lobby">
      <div class="gcard">
        <div class="sub-head" style="margin-top:0">Новый вызов</div>
        ${U.betBox('cp-bet', 1000)}
        <div class="label" style="margin-top:10px">Я играю</div>
        <div class="ch-colors" id="cp-colors">
          <button type="button" class="ch-col" data-action="cp-color" data-v="w"><span class="ch-pc w">${C.GLYPH.k}${C.VS}</span>Белыми</button>
          <button type="button" class="ch-col" data-action="cp-color" data-v="b"><span class="ch-pc b">${C.GLYPH.k}${C.VS}</span>Чёрными</button>
          <button type="button" class="ch-col active" data-action="cp-color" data-v="random"><span class="ch-pc">🎲</span>Случайно</button>
        </div>
        <div class="label" style="margin-top:10px">Время</div>
        <div class="ch-colors" id="cp-tcs">
          <button type="button" class="ch-col" data-action="cp-tc" data-v="5m">⚡ Блиц<br>5 мин</button>
          <button type="button" class="ch-col active" data-action="cp-tc" data-v="15m">⏱ Рапид<br>15 мин</button>
          <button type="button" class="ch-col" data-action="cp-tc" data-v="1d">✉️ 1 день<br>на ход</button>
        </div>
        <label class="label" for="cp-user" style="margin-top:10px">Кого вызвать (необязательно)</label>
        <input id="cp-user" class="input" type="text" placeholder="@username друга — или отправишь ссылку" autocomplete="off">
        <button class="btn btn-primary btn-block btn-lg" type="button" style="margin-top:10px" data-action="cp-create">Создать вызов</button>
        <div class="rtp-note" id="cp-note">Ставка у обоих одинаковая. Победитель забирает банк минус 5%, ничья — ставки возвращаются. Время ведёт сервер: кончилось — поражение.</div>
      </div>
      <div class="gcard cp-code">
        <input id="cp-code" class="input" type="text" placeholder="Код от друга, например K7QX2M" maxlength="12" autocomplete="off">
        <button class="btn btn-ghost" type="button" data-action="cp-find">Найти</button>
      </div>
      <div id="cp-lists"></div>
    </div>
    <div id="cp-game" class="hidden">
      <button class="btn btn-ghost btn-sm" type="button" data-action="cp-back">← Мои партии</button>
      <div class="gcard" style="margin-top:8px">
        <div class="cp-player" id="cp-top"></div>
        <div class="ch-wrap"><div class="ch-board" id="cp-board"></div><div class="ch-promo hidden" id="cp-promo"></div></div>
        <div class="cp-player" id="cp-bottom"></div>
        <div class="ch-status" id="cp-status"></div>
        <div class="cp-offer hidden" id="cp-offer"></div>
        <div class="ch-moves" id="cp-moves"></div>
        <div class="res-pop" id="cp-res"></div>
        <div class="cp-actions" id="cp-actions">
          <button class="btn btn-ghost" type="button" data-action="cp-draw" data-a="offer">🤝 Ничья</button>
          <button class="btn btn-ghost" type="button" data-action="cp-resign">🏳️ Сдаться</button>
        </div>
        <button class="btn btn-ghost btn-block hidden" type="button" id="cp-share-game" data-action="cp-share-cur">📨 Напомнить другу</button>
      </div>
    </div>`;

  const P = { color: 'random', tc: '15m', list: null, g: null, sel: null, busy: false, fen: null, last: null, at: 0, timer: 0, listTimer: 0, flagging: false };

  // ---------------- лобби ----------------
  const tcIco = (k) => ({ '5m': '⚡', '15m': '⏱', '1d': '✉️' }[k] || '⏱');
  const oppName = (g) => (g.me === 'w' ? g.black : g.white).name || 'Друг';
  function lobbyHTML(d) {
    const act = d.active.map((g) => `<button type="button" class="cp-row${g.my_turn ? ' turn' : ''}" data-action="cp-open" data-id="${g.id}">
        <span class="cp-ic">${tcIco(g.tc)}</span><span class="cp-t"><b>${esc(oppName(g))}</b><small>${esc(g.tc_name)} · банк ${fmt(g.prize)} · ты ${g.me === 'w' ? 'белыми' : 'чёрными'}</small></span>
        <span class="cp-tag">${g.my_turn ? 'Твой ход' : 'Ход соперника'}</span></button>`).join('');
    const inv = d.invites.map((g) => `<div class="cp-row inv"><span class="cp-ic">♟️</span><span class="cp-t"><b>${esc(g.creator_name)} вызывает тебя</b><small>Ставка ${fmt(g.bet)} · ${esc(g.tc_name)} · банк ${fmt(g.prize)}</small></span>
        <span class="cp-btns"><button class="btn btn-sm btn-primary" type="button" data-action="cp-accept" data-code="${g.code}">Принять</button><button class="btn btn-sm btn-ghost" type="button" data-action="cp-decline" data-code="${g.code}">✕</button></span></div>`).join('');
    const mine = d.mine.map((g) => `<div class="cp-row"><span class="cp-ic">⏳</span><span class="cp-t"><b>Вызов ${g.code}</b><small>Ставка ${fmt(g.bet)} · ${esc(g.tc_name)} · ты ${COL[g.creator_color]}${g.invited ? ' · отправлен лично' : ''}</small></span>
        <span class="cp-btns"><button class="btn btn-sm btn-primary" type="button" data-action="cp-share" data-code="${g.code}" data-bet="${g.bet}" data-tc="${esc(g.tc_name)}">📨</button><button class="btn btn-sm btn-ghost" type="button" data-action="cp-cancel" data-id="${g.id}">✕</button></span></div>`).join('');
    const done = d.done.map((g) => `<button type="button" class="cp-row dim" data-action="cp-open" data-id="${g.id}"><span class="cp-ic">${g.outcome === 'win' ? '🏆' : g.outcome === 'loss' ? '💀' : '🤝'}</span>
        <span class="cp-t"><b>${esc(oppName(g))}</b><small>${g.outcome === 'win' ? 'Победа' : g.outcome === 'loss' ? 'Поражение' : g.status === 'aborted' ? 'Отменена' : 'Ничья'} · ${esc(g.reason_ru)}</small></span>
        <b class="${g.outcome === 'win' ? 'gold' : ''}">${g.outcome === 'win' ? '+' + fmt(g.prize - g.bet) : g.outcome === 'loss' ? '−' + fmt(g.bet) : '±0'}</b></button>`).join('');
    const sec = (t, h) => (h ? `<div class="sub-head">${t}</div><div class="gcard cp-list">${h}</div>` : '');
    return sec('Вызовы тебе', inv) + sec('Партии', act) + sec('Твои вызовы — ждут друга', mine) + sec('Последние партии', done) ||
      '<div class="empty" style="margin-top:12px">Партий пока нет — создай вызов и отправь другу ссылку 👆</div>';
  }
  function badge(n) {
    const b = $('ch-pvp-badge'); if (b) { b.textContent = n; b.classList.toggle('hidden', !n); }
    const hub = document.querySelector('#games .hub-card[data-tab="chess"]');
    if (hub) {
      let dot = hub.querySelector('.cp-hubdot');
      if (!dot) { hub.insertAdjacentHTML('beforeend', '<span class="cp-hubdot hidden"></span>'); dot = hub.querySelector('.cp-hubdot'); }
      dot.textContent = n ? `♟️ ${n}` : ''; dot.classList.toggle('hidden', !n);
    }
  }
  async function loadList() {
    try {
      const d = await api('/api/v2/chess/pvp/list');
      P.list = d; badge(d.my_turn + d.invites.length);
      if (d.fee_pct != null) $('cp-note').textContent = `Ставка у обоих одинаковая. Победитель забирает банк минус ${String(d.fee_pct).replace('.', ',')}%, ничья — ставки возвращаются. Время ведёт сервер: кончилось — поражение.`;
      $('cp-lists').innerHTML = lobbyHTML(d);
    } catch (e) { /* тихо */ }
    schedList();
  }
  const visible = () => !$('chess').classList.contains('hidden') && C.mode() === 'pvp';
  function schedList() {
    clearTimeout(P.listTimer);
    const fast = P.list && (P.list.mine.length || P.list.active.some((g) => !g.my_turn && g.tc !== '1d'));
    P.listTimer = setTimeout(() => { if (visible() && !P.g) loadList(); else schedList(); }, fast ? 5000 : 30000);
  }

  M.actions['cp-color'] = (el) => { P.color = el.dataset.v; $$('#cp-colors .ch-col').forEach((b) => b.classList.toggle('active', b === el)); haptic('light'); };
  M.actions['cp-tc'] = (el) => { P.tc = el.dataset.v; $$('#cp-tcs .ch-col').forEach((b) => b.classList.toggle('active', b === el)); haptic('light'); };
  M.actions['cp-create'] = async (el) => {
    el.disabled = true;
    try {
      const r = await post('/api/v2/chess/pvp/create', { bet: U.bet('cp-bet'), color: P.color, tc: P.tc, username: $('cp-user').value.trim() });
      U.setBal(r.balance); haptic('success');
      if (r.game.invited) ok('Вызов отправлен — другу придёт сообщение от бота');
      else share(r.game.code, r.game.bet, r.game.tc_name);
      $('cp-user').value = '';
      await loadList();
    } catch (e) { fail(e); } finally { el.disabled = false; }
  };
  function share(code, bet, tcName) {
    const bot = (P.list && P.list.bot) || 'mspbetsbot';
    const url = `https://t.me/${bot}?startapp=chess_${code}`;
    const text = `♟️ Вызываю тебя на шахматы в MSPBETS! Ставка ${fmt(bet)} PTS, ${tcName}. Код: ${code}`;
    const sh = `https://t.me/share/url?url=${encodeURIComponent(url)}&text=${encodeURIComponent(text)}`;
    try { if (tg && tg.openTelegramLink) { tg.openTelegramLink(sh); return; } } catch (_) { /* ниже — копирование */ }
    U.copyText(`${text}\n${url}`).then((x) => x && ok('Приглашение скопировано — отправь другу'));
  }
  M.actions['cp-share'] = (el) => share(el.dataset.code, Number(el.dataset.bet), el.dataset.tc);
  M.actions['cp-share-cur'] = () => { if (P.g) share(P.g.code, P.g.bet, P.g.tc_name); };
  M.actions['cp-cancel'] = async (el) => {
    const yes = await dialog({ title: 'Отменить вызов?', text: 'Ставка вернётся на баланс.', okText: 'Отменить вызов', cancelText: 'Нет', danger: true });
    if (!yes) return;
    try { const r = await post('/api/v2/chess/pvp/cancel', { id: Number(el.dataset.id) }); U.setBal(r.balance); ok('Вызов отменён, ставка возвращена'); } catch (e) { fail(e); }
    loadList();
  };
  M.actions['cp-decline'] = async (el) => { try { await post('/api/v2/chess/pvp/decline', { code: el.dataset.code }); ok('Вызов отклонён'); } catch (e) { fail(e); } loadList(); };
  async function joinFlow(g) {
    if (g.status !== 'open') { if (g.me) return openGame(g.id); return toast('Этот вызов уже принят или закрыт', 'err'); }
    if (g.mine) { toast('Это твой вызов — отправь ссылку другу', 'err'); return; }
    const my = g.creator_color === 'w' ? 'чёрными' : g.creator_color === 'b' ? 'белыми' : 'случайным цветом';
    const yes = await dialog({ title: `♟️ ${g.creator_name} вызывает на шахматы`, text: `Ставка ${fmt(g.bet)} PTS (спишется сейчас), ${g.tc_name}, ты играешь ${my}.\nПобедитель забирает ${fmt(g.prize)} PTS, ничья — ставки возвращаются.`, okText: 'Принять вызов' });
    if (!yes) return;
    try { const r = await post('/api/v2/chess/pvp/accept', { code: g.code }); U.setBal(r.balance); haptic('success'); ok('Партия началась!'); openGame(r.game.id, r.game); } catch (e) { fail(e); loadList(); }
  }
  M.actions['cp-accept'] = async (el) => { try { joinFlow(await api('/api/v2/chess/pvp/code/' + encodeURIComponent(el.dataset.code))); } catch (e) { fail(e); } };
  M.actions['cp-find'] = async () => {
    const code = $('cp-code').value.trim().toUpperCase(); if (!code) return;
    try { joinFlow(await api('/api/v2/chess/pvp/code/' + encodeURIComponent(code))); $('cp-code').value = ''; } catch (e) { fail(e); }
  };

  // ---------------- партия ----------------
  const clockOf = (g, side) => { let ms = side === 'w' ? g.w_ms : g.b_ms; if (g.running === side) ms -= Date.now() - P.at; return ms; };
  const fmtClock = (g, ms) => (g.tc === '1d' ? (ms >= 3600e3 ? `${Math.floor(ms / 3600e3)} ч ${Math.floor(ms % 3600e3 / 6e4)} мин` : C.mmss(ms)) : C.mmss(ms));
  function playerHTML(g, side) {
    const p = side === 'w' ? g.white : g.black;
    const ms = clockOf(g, side);
    const run = g.status === 'active' && g.running === side;
    return `<span class="ch-pc ${side}">${C.GLYPH.k}${C.VS}</span><b>${esc(p.name || '—')}${side === g.me ? ' <small>(ты)</small>' : ''}</b>
      <span class="ch-clock${run ? ' run' : ''}${run && ms < 30000 ? ' low' : ''}" data-side="${side}">⏱ ${fmtClock(g, Math.max(0, ms))}</span>`;
  }
  function drawClocks() {
    const g = P.g; if (!g) return;
    $$('#cp-game .ch-clock').forEach((el) => {
      const side = el.dataset.side; const ms = clockOf(g, side); const run = g.status === 'active' && g.running === side;
      el.textContent = '⏱ ' + fmtClock(g, Math.max(0, ms)); el.classList.toggle('run', run); el.classList.toggle('low', run && ms < 30000);
      if (run && ms <= 0 && !P.flagging) flag();
    });
    if (g.first_move_deadline && g.status === 'active') {
      const left = g.first_move_deadline - Date.now();
      const st = $('cp-status');
      if (st && !P.busy) st.textContent = (g.my_turn ? '✅ Твой ход' : '⏳ Ход соперника') + ` · первый ход без часов (ещё ${C.mmss(left)})`;
      if (left <= 0 && !P.flagging) flag();
    }
  }
  async function flag() {
    P.flagging = true;
    try { const r = await post('/api/v2/chess/pvp/timeout', { id: P.g.id }); setGame(r.game); } catch (_) { /* следующий опрос */ } finally { setTimeout(() => { P.flagging = false; }, 3000); }
  }
  function render() {
    const g = P.g; if (!g) return;
    const flip = g.me === 'b';
    $('cp-top').innerHTML = playerHTML(g, flip ? 'w' : 'b');
    $('cp-bottom').innerHTML = playerHTML(g, flip ? 'b' : 'w');
    $('cp-board').innerHTML = C.boardHTML({ fen: P.fen || g.fen, flip, legal: P.busy ? [] : g.legal, sel: P.sel, last: P.last || g.last, check: P.busy ? null : g.check, action: 'cp-sq' });
    let st = '';
    if (g.status === 'active') st = P.busy ? '⏳ Отправляю ход…' : g.my_turn ? (g.check ? '⚠️ Шах! Твой ход' : '✅ Твой ход') : '⏳ Ход соперника';
    $('cp-status').textContent = st; $('cp-status').classList.toggle('hidden', !st);
    const mv = g.moves || [];
    let mh = '';
    for (let i = 0; i < mv.length; i += 2) mh += `<span><i>${i / 2 + 1}.</i> ${esc(mv[i])}${mv[i + 1] ? ' ' + esc(mv[i + 1]) : ''}</span>`;
    $('cp-moves').innerHTML = mh || '<span class="muted">Ходов пока нет</span>';
    $('cp-moves').scrollLeft = 1e6;
    const oppSide = g.me === 'w' ? 'b' : 'w';
    const off = $('cp-offer');
    if (g.status === 'active' && g.draw_offer === oppSide) {
      off.innerHTML = '<span>🤝 Соперник предлагает ничью</span><button class="btn btn-sm btn-primary" type="button" data-action="cp-draw" data-a="accept">Принять</button><button class="btn btn-sm btn-ghost" type="button" data-action="cp-draw" data-a="decline">Нет</button>';
      off.classList.remove('hidden');
    } else if (g.status === 'active' && g.draw_offer === g.me) {
      off.innerHTML = '<span>🤝 Ты предложил ничью — ждём ответа</span>'; off.classList.remove('hidden');
    } else off.classList.add('hidden');
    $('cp-actions').classList.toggle('hidden', g.status !== 'active');
    $('cp-share-game').classList.toggle('hidden', !(g.status === 'active' && !g.my_turn && g.tc === '1d'));
    const r = $('cp-res');
    if (g.result) {
      const why = g.reason_ru ? ` (${g.reason_ru})` : '';
      if (g.outcome === 'win') { r.className = 'res-pop win'; r.textContent = `🏆 Победа${why}! +${fmt(g.payout)} PTS`; }
      else if (g.outcome === 'loss') { r.className = 'res-pop lose'; r.textContent = g.reason === 'time' ? '⏱ Время вышло — поражение' : `💀 Поражение${why}`; }
      else { r.className = 'res-pop'; r.textContent = `🤝 ${g.status === 'aborted' ? 'Партия отменена' : 'Ничья'}${why} — ставка ${fmt(g.bet)} PTS возвращена`; }
    } else { r.className = 'res-pop'; r.textContent = ''; }
    drawClocks();
  }
  function setGame(g) {
    const was = P.g;
    P.g = g; P.at = Date.now(); P.fen = null; P.last = null;
    if (was && was.id === g.id) {
      if (!was.result && g.result) { haptic(g.outcome === 'win' ? 'success' : g.outcome === 'loss' ? 'error' : 'medium'); M.loadMe().catch(() => {}); }
      else if ((was.moves || []).length < (g.moves || []).length && g.my_turn) haptic('light');
    }
    render(); schedGame();
  }
  function schedGame() {
    clearTimeout(P.timer);
    const g = P.g; if (!g || g.status !== 'active') return;
    const ms = g.my_turn ? (g.tc === '1d' ? 30000 : 8000) : (g.tc === '1d' ? 20000 : 2500);
    P.timer = setTimeout(async () => {
      if (!P.g || P.busy) return schedGame();
      if (!visible() || $('cp-game').classList.contains('hidden')) return schedGame();
      try { const d = await api('/api/v2/chess/pvp/game/' + P.g.id); if (P.g && d.id === P.g.id && !P.busy) setGame(d); else schedGame(); } catch (_) { schedGame(); }
    }, ms);
  }
  async function openGame(id, g) {
    $('cp-lobby').classList.add('hidden'); $('cp-game').classList.remove('hidden');
    P.sel = null; P.busy = false;
    try { setGame(g && g.fen ? g : await api('/api/v2/chess/pvp/game/' + id)); } catch (e) { fail(e); back(); }
  }
  function back() { clearTimeout(P.timer); P.g = null; $('cp-game').classList.add('hidden'); $('cp-lobby').classList.remove('hidden'); loadList(); }
  M.actions['cp-open'] = (el) => openGame(Number(el.dataset.id));
  M.actions['cp-back'] = back;

  async function send(u) {
    const g = P.g; if (!g || P.busy) return;
    P.busy = true; P.sel = null; P.fen = C.localMove(g.fen, u); P.last = u; render();
    try { const r = await post('/api/v2/chess/pvp/move', { id: g.id, move: u }); P.busy = false; setGame(r.game); haptic('light'); }
    catch (e) { fail(e); P.busy = false; try { setGame(await api('/api/v2/chess/pvp/game/' + g.id)); } catch (_) { render(); } }
  }
  M.actions['cp-sq'] = (el) => {
    const g = P.g; if (!g || P.busy || !g.my_turn) return;
    const sq = el.dataset.sq;
    const lm = {}; (g.legal || []).forEach((u) => { const a = u.slice(0, 2); (lm[a] = lm[a] || []).push(u); });
    if (P.sel) {
      const opts = (lm[P.sel] || []).filter((u) => u.slice(2, 4) === sq);
      if (opts.length > 1 || (opts.length === 1 && opts[0].length > 4)) {
        const white = g.me === 'w'; const pb = $('cp-promo');
        pb.innerHTML = `<div><b>Превратить в</b><div>${['q', 'r', 'b', 'n'].map((p) => { const u = opts.find((o) => o.endsWith(p)); return u ? `<button type="button" data-action="cp-promo" data-u="${u}"><span class="ch-pc ${white ? 'w' : 'b'}">${C.GLYPH[p]}${C.VS}</span></button>` : ''; }).join('')}</div><button type="button" class="btn btn-ghost btn-sm" data-action="cp-promo" data-u="">Отмена</button></div>`;
        pb.classList.remove('hidden'); return;
      }
      if (opts.length === 1) { send(opts[0]); return; }
    }
    P.sel = lm[sq] ? (P.sel === sq ? null : sq) : null;
    if (P.sel) haptic('light');
    render();
  };
  M.actions['cp-promo'] = (el) => { $('cp-promo').classList.add('hidden'); if (el.dataset.u) send(el.dataset.u); else { P.sel = null; render(); } };
  M.actions['cp-resign'] = async () => {
    const g = P.g; if (!g) return;
    const yes = await dialog({ title: '🏳️ Сдаться?', text: `Партия закончится поражением, ставка ${fmt(g.bet)} PTS уйдёт сопернику.`, okText: 'Сдаться', danger: true });
    if (!yes) return;
    try { const r = await post('/api/v2/chess/pvp/resign', { id: g.id }); setGame(r.game); } catch (e) { fail(e); }
  };
  M.actions['cp-draw'] = async (el) => {
    const g = P.g; if (!g) return;
    const a = el.dataset.a;
    if (a === 'offer') { const yes = await dialog({ title: '🤝 Предложить ничью?', text: 'Если соперник согласится, обе ставки вернутся.', okText: 'Предложить' }); if (!yes) return; }
    try { const r = await post('/api/v2/chess/pvp/draw', { id: g.id, action: a }); setGame(r.game); if (a === 'offer' && r.game.status === 'active') ok('Предложение отправлено'); } catch (e) { fail(e); }
  };

  setInterval(() => { if (P.g && visible()) drawClocks(); }, 250);

  // вход в «Шахматы»: если открыт режим «С другом» — обновить список
  window.addEventListener('msp-chess-mode', (e) => { if (e.detail === 'pvp') { if (P.g) openGame(P.g.id); else loadList(); } });
  const prevTab = M.tabs.chess;
  M.tabs.chess = async () => { await prevTab(); if (C.mode() === 'pvp') { if (P.g) openGame(P.g.id); else loadList(); } };

  // ссылка-приглашение t.me/<бот>?startapp=chess_КОД
  try {
    const sp = tg && tg.initDataUnsafe && tg.initDataUnsafe.start_param;
    if (sp && /^chess_[A-Z0-9]{4,12}$/i.test(sp)) {
      setTimeout(async () => {
        await M.showTab('chess'); C.setMode('pvp');
        try { joinFlow(await api('/api/v2/chess/pvp/code/' + encodeURIComponent(sp.slice(6)))); } catch (e) { fail(e); }
      }, 1200);
    }
  } catch (_) { /* нет Telegram */ }
  setTimeout(() => { api('/api/v2/chess/pvp/list').then((d) => { P.list = d; badge(d.my_turn + d.invites.length); }).catch(() => {}); }, 4000);
})();
