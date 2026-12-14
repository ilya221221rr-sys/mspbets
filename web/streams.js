/* ==========================================================
   MSPBETS — 📺 трансляции Dota 2 / CS2 (extras/streams.py).
   • Карточки киберспорта в ленте: кнопка «📺 Эфир · RU» (за час до начала и пока идёт матч).
   • Dota 2 Live и CS2 Live: та же кнопка (MSP.streams.btn(id) — её рисуют dotalive.js / cslive.js).
   • Плеер — отдельный закреплённый блок поверх приложения: live-экраны перерисовываются раз в 5 с, а плеер
     живёт сам по себе и не перезапускается. Можно свернуть в угол и ставить, не теряя эфир.
   • Языки — переключатель под плеером (выбор запоминается). Видео идёт напрямую с Twitch / YouTube / Kick / VK.
   • Админу: «🛠 Ссылки на эфир» — добавить свою ссылку или удалить.
   app.js не трогаем: кнопки добавляются наблюдателем за #event-list, обработчики — через MSP.actions.
   ========================================================== */
(() => {
  'use strict';
  const M = window.MSP;
  if (!M) return;
  const { api, post, ok, fail, toast, esc, haptic } = M;
  const $ = (id) => document.getElementById(id);
  const S = { avail: {}, admin: false, at: 0, loading: null, ev: null, idx: 0, mini: false, adminOpen: false, src: '' };
  const PLAT = { twitch: 'Twitch', youtube: 'YouTube', kick: 'Kick', vk: 'VK Видео', other: 'сайте' };
  const PARENTS = () => [...new Set([location.hostname, 'mspbets.onrender.com', 'web.telegram.org', 'webk.telegram.org', 'webz.telegram.org'].filter(Boolean))];

  // ---------------- что доступно ----------------
  function loadAvail(force) {
    if (!force && Date.now() - S.at < 60000) return Promise.resolve(S.avail);
    if (S.loading) return S.loading;
    S.loading = api('/api/v2/stream/available').then((d) => { S.avail = (d && d.events) || {}; S.admin = !!(d && d.admin); S.at = Date.now(); return S.avail; })
      .catch(() => S.avail).finally(() => { S.loading = null; });
    return S.loading;
  }
  function label(a) {
    if (!a.n) return '📺 Добавить эфир <small>(админ)</small>';
    return `${a.live ? '<i class="stm-dot"></i>' : '📺 '}Смотреть эфир${a.ru ? ' · <b>RU</b>' : ''}${a.n > 1 ? ` <small>${a.n} эфира</small>` : ''}`;
  }
  /** HTML кнопки для live-экранов (dotalive.js / cslive.js). Пусто, если эфира нет. */
  function btn(id) {
    const a = S.avail[String(id)];
    return a ? `<button type="button" class="stm-btn stm-in" data-action="stream-open" data-id="${Number(id)}">${label(a)}</button>` : '';
  }
  M.streams = { btn, has: (id) => !!S.avail[String(id)], load: (force) => loadAvail(force).then((a) => { inject(); return a; }) };

  function inject() {
    document.querySelectorAll('#event-list .match').forEach((card) => {
      const a = S.avail[card.dataset.id];
      let b = card.querySelector('.stm-btn');
      if (!a) { if (b) b.remove(); return; }
      const html = label(a);
      if (b) { if (b.dataset.h !== html) { b.innerHTML = html; b.dataset.h = html; } return; }
      const before = card.querySelector('.ai-btn');
      const node = document.createElement('button');
      node.type = 'button'; node.className = 'stm-btn'; node.dataset.action = 'stream-open'; node.dataset.id = card.dataset.id;
      node.innerHTML = html; node.dataset.h = html;
      if (before) before.before(node); else card.appendChild(node);
    });
  }
  const list = $('event-list');
  if (list) {
    let t = 0;
    const run = () => { clearTimeout(t); t = setTimeout(async () => { await loadAvail(); inject(); }, 120); };
    new MutationObserver(run).observe(list, { childList: true, subtree: true });
    run();
    setInterval(() => { if (!document.hidden) loadAvail(true).then(inject); }, 120000);
  } else loadAvail();

  // ---------------- плеер ----------------
  function embedSrc(s) {
    if (!s || !s.embed) return '';
    if (s.platform === 'twitch') return s.embed + PARENTS().map((h) => '&parent=' + encodeURIComponent(h)).join('');
    return s.embed;
  }
  function ensure() {
    let d = $('stm-dock');
    if (d) return d;
    d = document.createElement('div');
    d.id = 'stm-dock'; d.className = 'stm-dock hidden';
    d.setAttribute('role', 'region'); d.setAttribute('aria-label', 'Трансляция матча');
    d.innerHTML = `<div class="stm-frame" id="stm-frame"></div>
      <div class="stm-bar"><div class="stm-title" id="stm-title"></div>
        <button type="button" class="stm-ib" data-action="stream-mini" aria-label="Свернуть" title="Свернуть / развернуть" id="stm-mini-b">▁</button>
        <button type="button" class="stm-ib" data-action="stream-close" aria-label="Закрыть" title="Закрыть">✕</button></div>
      <div class="stm-more" id="stm-more"></div>`;
    document.body.appendChild(d);
    const sp = document.createElement('div'); sp.id = 'stm-spacer'; sp.className = 'stm-spacer hidden';
    const top = document.querySelector('.topbar');
    if (top && top.parentNode) top.after(sp); else document.body.prepend(sp);
    window.addEventListener('resize', place);
    return d;
  }
  function place() {
    const d = $('stm-dock'), sp = $('stm-spacer');
    if (!d) return;
    const open = !d.classList.contains('hidden');
    const top = document.querySelector('.topbar');
    d.style.top = !S.mini && top ? Math.max(0, top.getBoundingClientRect().bottom) + 'px' : '';
    if (sp) { sp.classList.toggle('hidden', !open || S.mini); sp.style.height = open && !S.mini ? d.offsetHeight + 'px' : '0'; }
  }

  function render() {
    const d = ensure(), ev = S.ev;
    if (!ev) return;
    const st = ev.streams || [], s = st[S.idx];
    d.classList.toggle('mini', S.mini);
    $('stm-mini-b').textContent = S.mini ? '⤢' : '▁';
    $('stm-title').innerHTML = `${ev.live ? '<i class="stm-dot"></i>' : '📺 '}<b>${esc(ev.title)}</b>${s ? `<small>${esc(PLAT[s.platform] || '')} · ${esc(s.lang_label)}</small>` : ''}`;
    const fr = $('stm-frame'), src = embedSrc(s);
    if (src) {
      if (S.src !== src) {    // iframe пересоздаём только при смене эфира — иначе видео не перезапускается
        fr.innerHTML = `<iframe src="${esc(src)}" title="Трансляция: ${esc(ev.title)}" allow="autoplay; fullscreen; picture-in-picture; encrypted-media"
          allowfullscreen referrerpolicy="strict-origin-when-cross-origin" scrolling="no"></iframe>`;
        S.src = src;
      }
    } else {
      S.src = '';
      fr.innerHTML = s
        ? `<div class="stm-empty"><b>Этот эфир не встраивается</b><small>${esc(PLAT[s.platform] || 'Сайт')} не даёт показать плеер внутри приложения</small>
           <button type="button" class="btn btn-primary" data-action="stream-ext">Открыть на ${esc(PLAT[s.platform] || 'сайте')} ↗</button></div>`
        : `<div class="stm-empty"><b>📡 Эфира пока нет</b><small>Турнир ещё не дал ссылку на трансляцию. Загляни ближе к началу матча.</small></div>`;
    }
    const langs = st.map((x, i) => `<button type="button" class="chip${i === S.idx ? ' active' : ''}" data-action="stream-lang" data-i="${i}" title="${esc(PLAT[x.platform] || '')}${x.official ? ' · официальный' : ''}">${esc(x.lang_label)}${x.platform !== 'twitch' ? ' · ' + esc((PLAT[x.platform] || '').split(' ')[0]) : ''}${x.src === 'admin' ? ' ★' : ''}</button>`).join('');
    const admin = ev.admin ? `<button type="button" class="stm-adm-t" data-action="stream-admin">🛠 Ссылки на эфир (видно только админу)</button>
      <div class="stm-adm${S.adminOpen ? '' : ' hidden'}">
        <div class="stm-adm-row"><input id="stm-url" class="input" type="url" placeholder="twitch.tv/… · youtube.com/watch?v=… · kick.com/… · live.vkvideo.ru/…" aria-label="Ссылка на эфир">
          <select id="stm-lang" class="input" aria-label="Язык"><option value="ru">RU</option><option value="en">EN</option><option value="uk">UA</option></select></div>
        <button type="button" class="btn btn-primary" data-action="stream-add">Добавить эфир</button>
        ${st.filter((x) => x.src === 'admin').map((x) => `<div class="stm-adm-l"><span>★ ${esc(x.lang_label)} · ${esc(x.url)}</span><button type="button" class="stm-ib" data-action="stream-del" data-lid="${x.id}" aria-label="Удалить">✕</button></div>`).join('')}
        <small>Ручные ссылки показываются первыми. Встраиваются Twitch, YouTube (ссылка на видео или /channel/UC…), Kick и VK Видео; остальное — кнопкой «Открыть».</small>
      </div>` : '';
    $('stm-more').innerHTML = (st.length > 1 ? `<div class="stm-langs">${langs}</div>` : '') +
      (s ? `<div class="stm-note">Трансляция отстаёт от игры на 1–3 минуты (так задаёт турнир). Звук включается в плеере. <button type="button" class="stm-link" data-action="stream-ext">Открыть на ${esc(PLAT[s.platform] || 'сайте')} ↗</button></div>` : '') + admin;
    d.classList.remove('hidden');
    requestAnimationFrame(place);
  }
  function pick(st) {
    const pref = localStorage.getItem('stm-lang');
    let i = pref ? st.findIndex((x) => x.lang === pref && x.embed) : -1;
    if (i < 0) i = st.findIndex((x) => x.embed);
    return Math.max(0, i);
  }
  async function open(id, keepIdx) {
    const d = await api('/api/v2/stream/event/' + id);
    const cur = S.ev && S.ev.event_id === d.event_id && S.ev.streams[S.idx];
    S.ev = d;
    if (keepIdx && cur) { const i = d.streams.findIndex((x) => x.url === cur.url); S.idx = i >= 0 ? i : pick(d.streams); } else S.idx = pick(d.streams);
    return d;
  }

  M.actions['stream-open'] = async (el) => {
    haptic('light');
    const id = Number(el.dataset.id);
    if (S.ev && S.ev.event_id === id && !$('stm-dock').classList.contains('hidden')) { S.mini = false; render(); return; }
    try {
      const d = await open(id);
      if (!d.streams.length && !d.admin) { toast('📡 Эфира пока нет — турнир ещё не дал ссылку'); return; }
      S.mini = false; S.src = ''; S.adminOpen = !d.streams.length;
      render();
    } catch (e) { fail(e); }
  };
  M.actions['stream-lang'] = (el) => {
    const s = S.ev && S.ev.streams[Number(el.dataset.i)];
    if (!s) return;
    S.idx = Number(el.dataset.i); haptic('light');
    if (s.lang) localStorage.setItem('stm-lang', s.lang);
    render();
  };
  M.actions['stream-mini'] = () => { S.mini = !S.mini; haptic('light'); render(); };
  M.actions['stream-close'] = () => {
    const d = $('stm-dock'); if (!d) return;
    d.classList.add('hidden'); $('stm-frame').innerHTML = ''; S.src = ''; S.ev = null; S.mini = false; place();
  };
  M.actions['stream-ext'] = () => { const s = S.ev && S.ev.streams[S.idx]; if (s) M.openLink(s.url); };
  M.actions['stream-admin'] = () => { S.adminOpen = !S.adminOpen; render(); };
  M.actions['stream-add'] = async () => {
    const url = ($('stm-url') || {}).value || '', lang = ($('stm-lang') || {}).value || 'ru';
    if (!url.trim()) { toast('Вставь ссылку на эфир'); return; }
    try {
      const r = await post('/api/v2/stream/admin/add', { event_id: S.ev.event_id, url, lang });
      ok(r.message);
      await open(S.ev.event_id); S.src = ''; render(); loadAvail(true).then(inject);
    } catch (e) { fail(e); }
  };
  M.actions['stream-del'] = async (el) => {
    try {
      await post('/api/v2/stream/admin/del', { id: Number(el.dataset.lid) });
      ok('Ссылка удалена');
      await open(S.ev.event_id, true); render(); loadAvail(true).then(inject);
    } catch (e) { fail(e); }
  };
})();
