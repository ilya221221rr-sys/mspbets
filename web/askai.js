/* ==========================================================
   MSPBETS — «Спросить ИИ» в «Поддержке»: вопросы по матчу или своей ставке.
   • В чате поддержки — кнопка 🎯 рядом с 📎: выбрать «Матч» (поиск, Live / Скоро) или «Ставку» (последние, вкл. live).
   • Над полем ввода — плашка «🔗 …» и готовые вопросы. Пока плашка висит, вопросы уходят ИИ-аналитику
     (POST /api/v2/askai/ask), ✕ — открепить, чат снова обычная поддержка.
   • «💬 Спросить ИИ» на карточке матча и в карточке ставки — открывает «Поддержку» с уже прикреплённым.
   • window.AskAI.open({kind:'match', id}) / ({kind:'bet', bet_kind, id}).
   Подключается после support.js; старые файлы не меняет (перехват submit формы и кнопки «Позвать человека»).
   Бэкенд: extras/askai.py.
   ========================================================== */
(() => {
  'use strict';
  const M = window.MSP;
  if (!M) return;
  const { api, post, ok, fail, esc, haptic, fmt } = M;
  const $ = (id) => document.getElementById(id);
  const KEY = 'askai_ctx';
  const KIND_RU = { single: 'Ординар', express: 'Экспресс', dotalive: 'Live Dota 2', cslive: 'Live CS2', market: 'Доп. рынок', mx: 'Экспресс+', esm: 'Киберспорт' };
  const ST_RU = { pending: 'в игре', won: 'выигрыш', lost: 'проигрыш', void: 'возврат', cashed: 'выкуп', refund: 'возврат' };

  let ctx = null;          // {kind, bet_kind, id, label, chips}
  let busy = false;
  try { ctx = JSON.parse(localStorage.getItem(KEY) || 'null'); } catch (_) { ctx = null; }

  // ---------------- разметка в форме поддержки ----------------
  function mount() {
    const form = $('sup-form');
    if (!form || $('askai-bar')) return !!form;
    const bar = document.createElement('div');
    bar.id = 'askai-bar';
    bar.className = 'askai-bar hidden';
    bar.innerHTML = `
      <div class="askai-chip"><span class="askai-chip-ico">🔗</span><span id="askai-label" class="askai-chip-t"></span>
        <button type="button" class="askai-x" data-action="askai-detach" aria-label="Открепить">✕</button></div>
      <div id="askai-quick" class="askai-quick"></div>
      <div class="askai-hint">Вопросы сейчас — ИИ-аналитику по этому ${'<span id="askai-what">матчу</span>'}. ✕ — обычная поддержка.</div>`;
    form.insertBefore(bar, $('sup-text'));
    const row = form.querySelector('.row');
    const btn = document.createElement('button');
    btn.type = 'button'; btn.id = 'askai-pick'; btn.className = 'btn btn-ghost askai-pick';
    btn.dataset.action = 'askai-pick'; btn.title = 'Прикрепить матч или ставку'; btn.textContent = '🎯';
    if (row) row.insertBefore(btn, $('sup-send'));

    // строка «🔗 …» в своих сообщениях — аккуратной плашкой
    const thread = $('sup-thread');
    if (thread) new MutationObserver(() => decorate(thread)).observe(thread, { childList: true });
    render();
    if (ctx) attach(ctx);                 // освежить подпись и готовые вопросы
    return true;
  }

  // перехват (фаза capture на document — раньше обработчиков support.js):
  // при прикреплённом матче/ставке вопрос уходит ИИ-аналитику, «Позвать человека» — с карточкой
  document.addEventListener('submit', (e) => {
    const form = e.target;
    if (!ctx || !form || form.id !== 'sup-form') return;
    if (form.querySelector('.sup-attach.on')) return;   // фото — в обычную поддержку
    e.preventDefault(); e.stopImmediatePropagation();
    const ta = $('sup-text'); const text = ta.value.trim();
    if (!text) return;
    ta.value = '';
    ask({ text }).catch(() => { ta.value = text; });
  }, true);
  document.addEventListener('click', (e) => {
    if (!ctx || !e.target.closest || !e.target.closest('#sup-human')) return;
    e.preventDefault(); e.stopImmediatePropagation();
    callHuman();
  }, true);

  function decorate(box) {
    box.querySelectorAll('.sup-msg > div:not(.sup-who):not(.askai-done)').forEach((d) => {
      const t = d.textContent || '';
      if (!t.startsWith('🔗 ')) return;
      const nl = t.indexOf('\n');
      const head = nl > 0 ? t.slice(2, nl).trim() : t.slice(2).trim();
      const rest = nl > 0 ? t.slice(nl + 1) : '';
      d.classList.add('askai-done');
      d.innerHTML = `<span class="askai-tag">🔗 ${esc(head)}</span>${rest ? `<span class="askai-q">${esc(rest).replace(/\n/g, '<br>')}</span>` : ''}`;
    });
  }

  function render() {
    const bar = $('askai-bar');
    if (!bar) return;
    bar.classList.toggle('hidden', !ctx);
    const pick = $('askai-pick');
    if (pick) pick.classList.toggle('on', !!ctx);
    const ta = $('sup-text');
    if (!ctx) { if (ta) ta.placeholder = 'Напишите сообщение...'; return; }
    $('askai-label').textContent = ctx.label || '…';
    $('askai-what').textContent = ctx.kind === 'match' ? 'матчу' : 'ставке';
    $('askai-quick').innerHTML = (ctx.chips || []).map((c) => `<button type="button" class="chip askai-q-btn" data-action="askai-chip" data-chip="${esc(c.id)}">${esc(c.text)}</button>`).join('');
    if (ta) ta.placeholder = ctx.kind === 'match' ? 'Спросите про матч: кто фаворит, форма, кэфы…' : 'Спросите про ставку: шанс, выкуп, почему не зашла…';
  }

  function save() { try { ctx ? localStorage.setItem(KEY, JSON.stringify(ctx)) : localStorage.removeItem(KEY); } catch (_) {} }
  const body = () => ({ kind: ctx.kind, bet_kind: ctx.bet_kind, id: ctx.id });

  async function attach(t) {
    const c = { kind: t.kind, bet_kind: t.bet_kind, id: Number(t.id), label: t.label || '…', chips: t.chips || [] };
    ctx = c; save(); render();
    try {
      const r = await post('/api/v2/askai/ctx', { kind: c.kind, bet_kind: c.bet_kind, id: c.id });
      if (ctx !== c) return;
      c.label = r.label; c.chips = r.chips || []; save(); render();
    } catch (e) { if (ctx === c) { ctx = null; save(); render(); } fail(e); }
  }
  function detach() { ctx = null; save(); render(); haptic('light'); }

  // ---------------- вопрос ----------------
  function bubble(html, cls) {
    const box = $('sup-thread');
    if (!box) return null;
    if (box.querySelector('.empty') && box.children.length === 1) box.innerHTML = '';
    box.insertAdjacentHTML('beforeend', html);
    box.scrollTop = box.scrollHeight;
    return box.lastElementChild;
  }

  async function reload() { try { if (M.tabs.support) await M.tabs.support(); } catch (_) {} }

  async function ask(q) {
    if (!ctx || busy) return;
    busy = true;
    const send = $('sup-send');
    if (send) send.disabled = true;
    const text = q.text || ((ctx.chips || []).find((c) => c.id === q.chip) || {}).text || '';
    bubble(`<div class="sup-msg own"><div class="sup-who">Вы</div><div><span class="askai-tag">🔗 ${esc(ctx.label)}</span><span class="askai-q">${esc(text)}</span></div><time>сейчас</time></div>`);
    bubble('<div class="sup-msg ai sup-typing"><div class="sup-who">🤖 ИИ-аналитик</div><div class="dots"><i></i><i></i><i></i></div><small class="askai-wait">Собираю кэфы, форму и live-данные…</small></div>');
    try {
      await post('/api/v2/askai/ask', { ...body(), text: q.text, chip: q.chip });
      haptic('success');
    } catch (e) { fail(e); throw e; }
    finally { busy = false; if (send) send.disabled = false; await reload(); }
  }

  async function callHuman() {
    const b = $('sup-human'); if (b) b.disabled = true;
    try { const r = await post('/api/v2/askai/human', body()); ok(r.message || 'Готово'); haptic('success'); }
    catch (e) { fail(e); }
    finally { if (b) b.disabled = false; await reload(); }
  }

  // ---------------- выбор матча / ставки ----------------
  const picker = { tab: 'match', mtab: 'all', q: '', seq: 0, timer: 0 };
  function ensureModal() {
    let m = $('askai-modal');
    if (m) return m;
    m = document.createElement('div');
    m.id = 'askai-modal'; m.className = 'modal hidden'; m.dataset.action = 'askai-backdrop';
    m.innerHTML = `
      <div class="sheet askai-sheet" role="dialog" aria-modal="true" aria-label="Прикрепить матч или ставку">
        <div class="sheet-head">
          <div class="sheet-title">🎯 Спросить ИИ про…</div>
          <button class="icon-btn" type="button" data-action="askai-close" aria-label="Закрыть"><svg class="ico"><use href="#i-x"/></svg></button>
        </div>
        <div class="askai-seg">
          <button type="button" class="askai-seg-b" data-action="askai-tab" data-t="match">⚽ Матч</button>
          <button type="button" class="askai-seg-b" data-action="askai-tab" data-t="bet">🎫 Ставка</button>
        </div>
        <div id="askai-mtools" class="askai-mtools">
          <input id="askai-q" class="input" type="search" maxlength="60" placeholder="Поиск: команда, лига, вид спорта">
          <div class="askai-mtabs">
            <button type="button" class="chip" data-action="askai-mtab" data-m="all">Все</button>
            <button type="button" class="chip" data-action="askai-mtab" data-m="live">🔴 Live</button>
            <button type="button" class="chip" data-action="askai-mtab" data-m="soon">Скоро</button>
          </div>
        </div>
        <div id="askai-list" class="askai-list"></div>
      </div>`;
    document.body.appendChild(m);
    $('askai-q').addEventListener('input', (e) => {
      picker.q = e.target.value; clearTimeout(picker.timer); picker.timer = setTimeout(loadList, 300);
    });
    return m;
  }
  function openPicker(tab) {
    ensureModal().classList.remove('hidden');
    picker.tab = tab || picker.tab;
    loadList();
  }
  const closePicker = () => { const m = $('askai-modal'); if (m) m.classList.add('hidden'); };

  function when(iso) {
    if (!iso) return '';
    const d = new Date(iso);
    if (isNaN(d)) return '';
    return d.toLocaleString('ru-RU', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' });
  }
  const odd = (v) => (v ? Number(v).toFixed(2) : '—');

  async function loadList() {
    const m = ensureModal();
    m.querySelectorAll('.askai-seg-b').forEach((b) => b.classList.toggle('active', b.dataset.t === picker.tab));
    m.querySelectorAll('.askai-mtabs .chip').forEach((b) => b.classList.toggle('active', b.dataset.m === picker.mtab));
    $('askai-mtools').classList.toggle('hidden', picker.tab !== 'match');
    const box = $('askai-list');
    const my = ++picker.seq;
    box.innerHTML = '<div class="skeleton"></div><div class="skeleton"></div>';
    try {
      if (picker.tab === 'match') {
        const r = await api(`/api/v2/askai/matches?tab=${picker.mtab}&q=${encodeURIComponent(picker.q.trim())}`);
        if (my !== picker.seq) return;
        box.innerHTML = r.matches.length ? r.matches.map((x) => `
          <button type="button" class="askai-item" data-action="askai-pick-match" data-id="${x.id}" data-label="${esc(x.title)}">
            <div class="askai-item-top"><span class="askai-sport">${esc(x.sport)}${x.league ? ' · ' + esc(x.league) : ''}</span>
              ${x.live ? '<span class="askai-live">LIVE</span>' : `<span class="askai-time">${esc(when(x.starts_at))}</span>`}</div>
            <div class="askai-item-t">${esc(x.title)}</div>
            <div class="askai-item-o">П1 ${odd(x.odds[0])}${x.odds[1] ? ` · X ${odd(x.odds[1])}` : ''} · П2 ${odd(x.odds[2])}</div>
          </button>`).join('') : '<div class="empty">Матчей не найдено</div>';
      } else {
        const r = await api('/api/v2/askai/bets');
        if (my !== picker.seq) return;
        box.innerHTML = r.bets.length ? r.bets.map((b) => `
          <button type="button" class="askai-item" data-action="askai-pick-bet" data-kind="${esc(b.kind)}" data-id="${b.id}">
            <div class="askai-item-top"><span class="askai-sport">${esc(KIND_RU[b.kind] || b.kind)} #${b.id}</span>
              <span class="askai-st st-${esc(b.status)}">${esc(ST_RU[b.status] || b.status)}</span></div>
            <div class="askai-item-t">${esc(b.title)}</div>
            <div class="askai-item-o">${esc(b.pick)} · ${fmt(b.amount)} PTS × ${odd(b.odds)}${b.cashout_offer ? ` · выкуп ${fmt(b.cashout_offer)}` : ''}</div>
          </button>`).join('') : '<div class="empty">Ставок пока нет</div>';
      }
    } catch (e) { if (my === picker.seq) box.innerHTML = `<div class="empty">${esc(e.message || 'Ошибка')}</div>`; }
  }

  // ---------------- точки входа на карточках ----------------
  async function open(t) {
    closePicker();
    if (M.showTab) await M.showTab('support');
    mount();
    await attach(t);
    const ta = $('sup-text'); if (ta) ta.focus({ preventScroll: true });
  }

  function addMatchButtons(root) {
    root.querySelectorAll('article.match .ai-btn').forEach((b) => {
      if (b.nextElementSibling && b.nextElementSibling.classList.contains('askai-card-btn')) return;
      b.insertAdjacentHTML('afterend', `<button type="button" class="askai-card-btn" data-action="askai-from-match" data-id="${esc(b.dataset.id)}">💬 Спросить ИИ про матч</button>`);
    });
  }
  const list = $('event-list');
  if (list) { addMatchButtons(list); new MutationObserver(() => addMatchButtons(list)).observe(list, { childList: true, subtree: true }); }

  const wrap = document.querySelector('#bet-modal .bet-wrap');
  if (wrap && !$('askai-bet-btn')) {
    const b = document.createElement('button');
    b.id = 'askai-bet-btn'; b.type = 'button'; b.className = 'btn btn-ghost btn-block askai-bet-btn';
    b.dataset.action = 'askai-from-bet'; b.textContent = '💬 Спросить ИИ про ставку';
    const share = wrap.querySelector('[data-action="share"]');
    wrap.insertBefore(b, share || null);
  }

  // ---------------- действия ----------------
  const A = M.actions;
  A['askai-pick'] = () => { haptic('light'); openPicker(); };
  A['askai-close'] = closePicker;
  A['askai-backdrop'] = (el, e) => { if (e.target === el) closePicker(); };
  A['askai-tab'] = (el) => { picker.tab = el.dataset.t; loadList(); };
  A['askai-mtab'] = (el) => { picker.mtab = el.dataset.m; loadList(); };
  A['askai-pick-match'] = (el) => { closePicker(); attach({ kind: 'match', id: el.dataset.id, label: el.dataset.label }); };
  A['askai-pick-bet'] = (el) => { closePicker(); attach({ kind: 'bet', bet_kind: el.dataset.kind, id: el.dataset.id }); };
  A['askai-detach'] = detach;
  A['askai-chip'] = (el) => { haptic('light'); ask({ chip: el.dataset.chip }).catch(() => {}); };
  A['askai-from-match'] = (el) => {
    haptic('light');
    const ev = (M.state.events || []).find((e) => e.id === Number(el.dataset.id));
    open({ kind: 'match', id: el.dataset.id, label: ev ? ev.title : '' });
  };
  A['askai-from-bet'] = () => {
    const h = M.state.bet;
    if (!h) return;
    haptic('light');
    const m = $('bet-modal'); if (m) m.classList.add('hidden');
    open({ kind: 'bet', bet_kind: h.kind, id: h.id, label: h.title });
  };

  // форма поддержки создаётся в support.js — монтируемся сразу или при первом открытии
  if (!mount()) {
    const prev = M.tabs.support;
    M.tabs.support = async () => { if (prev) await prev(); mount(); };
  }
  window.AskAI = { open, attach, detach, get ctx() { return ctx; } };
})();
