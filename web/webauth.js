/* ==========================================================
   MSPBETS — 🌐 вход на САЙТЕ (extras/webauth.py).
   Подключается в <head> ДО app.js. Внутри Telegram Mini App ничего не меняет (только блок «Играть на сайте»
   в профиле — привязка почты и пароля). В обычном браузере:
     * экран входа: «Войти через Telegram» (подтверждение в боте; тот же аккаунт и баланс) или почта + пароль;
     * токен сессии подставляется во ВСЕ запросы к /api/ в тот же заголовок, что у Mini App, — app.js и остальные
       модули работают без изменений; пока игрок не вошёл, их запросы ждут (не падают с ошибкой);
     * бездействие 10 мин — фоновые GET-запросы встают на паузу до первого движения (не грузим сервер вкладкой,
       забытой на компьютере); одинаковые запросы во время паузы склеиваются;
     * ссылки t.me из приложения открываются в новой вкладке, ?startapp=… работает как в Telegram.
   ========================================================== */
(() => {
  'use strict';
  // ---------- Mini App без telegram.org ----------
  // Telegram передаёт данные входа в адресе страницы (#tgWebAppData=…). Если скрипт telegram-web-app.js не загрузился
  // (домен telegram.org режут у части провайдеров, само приложение Telegram при этом работает), раньше открывался экран
  // входа для сайта прямо внутри Telegram: «Войти через Telegram» уводил в бота, приложение закрывалось — и по кругу.
  // Теперь данные берутся из адреса (или из sessionStorage после перезагрузки), а вместо скрипта — маленькая замена
  // с теми методами, которыми пользуется приложение. Вход внутри Telegram — автоматический, как обычно.
  (function tgLaunch() {
    let data = '', platform = 'unknown', version = '6.0';
    try {
      const h = new URLSearchParams((location.hash || '').replace(/^#/, ''));
      data = h.get('tgWebAppData') || '';
      platform = h.get('tgWebAppPlatform') || platform;
      version = h.get('tgWebAppVersion') || version;
      if (data) sessionStorage.setItem('msp_tg_launch', JSON.stringify({ data, platform, version }));
      else {
        const sv = JSON.parse(sessionStorage.getItem('msp_tg_launch') || 'null')
          || (() => { const o = JSON.parse(sessionStorage.getItem('__telegram__initParams') || 'null'); return o && o.tgWebAppData ? { data: o.tgWebAppData, platform: o.tgWebAppPlatform, version: o.tgWebAppVersion } : null; })();
        if (sv && sv.data) ({ data, platform = 'unknown', version = '6.0' } = sv);
      }
    } catch (_) { /* нет sessionStorage / кривой адрес */ }
    if (!data || !/(^|&)hash=/.test(data)) return;
    const wa = window.Telegram && window.Telegram.WebApp;
    if (wa && wa.initData) return;                      // официальный скрипт загрузился — всё как обычно
    const unsafe = {};
    try {
      new URLSearchParams(data).forEach((v, k) => { unsafe[k] = /^(user|receiver|chat)$/.test(k) ? JSON.parse(v) : v; });
    } catch (_) { /* initDataUnsafe — только для удобства, сервер проверяет initData сам */ }
    const send = (type, payload) => {
      const body = JSON.stringify(payload || {});
      try {
        if (window.TelegramWebviewProxy && window.TelegramWebviewProxy.postEvent) window.TelegramWebviewProxy.postEvent(type, body);
        else if (window.external && 'notify' in window.external) window.external.notify(JSON.stringify({ eventType: type, eventData: payload || {} }));
        else if (window.parent && window.parent !== window) window.parent.postMessage(JSON.stringify({ eventType: type, eventData: payload || {} }), '*');
      } catch (_) {}
    };
    const color = (c) => (/^#[0-9a-f]{6}$/i.test(String(c)) ? { color: c } : { color_key: c });
    const shim = {
      initData: data, initDataUnsafe: unsafe, platform, version, colorScheme: 'dark', themeParams: {}, _mspShim: true,
      ready: () => send('web_app_ready'),
      expand: () => send('web_app_expand'),
      setHeaderColor: (c) => send('web_app_set_header_color', color(c)),
      setBackgroundColor: (c) => send('web_app_set_background_color', { color: c }),
      HapticFeedback: {
        impactOccurred: (style) => send('web_app_trigger_haptic_feedback', { type: 'impact', impact_style: style || 'light' }),
        notificationOccurred: (t) => send('web_app_trigger_haptic_feedback', { type: 'notification', notification_type: t || 'success' }),
        selectionChanged: () => send('web_app_trigger_haptic_feedback', { type: 'selection_change' }),
      },
      openLink: (url) => send('web_app_open_link', { url: String(url) }),
      openTelegramLink: (url) => {
        try { const u = new URL(url, 'https://t.me'); send('web_app_open_tg_link', { path_full: u.pathname + u.search }); }
        catch (_) { location.href = url; }
      },
      close: () => send('web_app_close'),
    };
    if (wa) Object.assign(wa, { initData: data, initDataUnsafe: unsafe });   // скрипт есть, но данных не увидел
    else window.Telegram = { ...(window.Telegram || {}), WebApp: shim };
  })();

  const tg = window.Telegram && window.Telegram.WebApp;
  const IN_TG = !!(tg && tg.initData);
  const KEY = 'msp_web_token';
  const PFX = 'web1.';
  const W = (window.MSP_WEB = { inTG: IN_TG, token: null });
  const esc = (v) => String(v ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const $ = (id) => document.getElementById(id);
  const onReady = (fn) => (document.readyState === 'loading' ? document.addEventListener('DOMContentLoaded', fn) : fn());

  // ---------- профиль: блок «Аккаунт / Играть на сайте» (и в Telegram, и на сайте) ----------
  window.addEventListener('load', () => {
    const M = window.MSP;
    if (!M || !M.tabs || !M.tabs.profile) return;
    const orig = M.tabs.profile;
    M.tabs.profile = async (...a) => { const r = await orig(...a); accountCard().catch(() => {}); return r; };
    M.actions['wa-email'] = () => emailDialog();
    M.actions['wa-name'] = () => nameDialog();
    M.actions['wa-logout'] = () => logout();
  });

  async function accountCard() {
    const M = window.MSP, body = $('profile-body');
    if (!M || !body) return;
    const a = await M.api('/api/v2/web/account');
    W.account = a;
    let card = $('wa-acc');
    if (!card) { card = document.createElement('div'); card.id = 'wa-acc'; card.className = 'gcard wa-acc'; }
    const mail = a.email ? `<div class="stat-row"><span>Почта для входа</span><b>${esc(a.email)}</b></div>` : '';
    if (a.on_site) {
      card.innerHTML = `<div class="label">🌐 Аккаунт</div>
        <div class="stat-row"><span>Вход</span><b>${a.kind === 'telegram' ? '✈️ Telegram' : '✉️ Почта'}</b></div>${mail}
        <div class="wa-acc-btns">
          <button type="button" class="btn btn-sm" data-action="wa-email">${a.email ? '🔑 Сменить пароль / почту' : '✉️ Добавить вход по почте'}</button>
          ${a.kind === 'web' ? '<button type="button" class="btn btn-sm" data-action="wa-name">✏️ Имя</button>' : ''}
          <button type="button" class="btn btn-sm btn-danger" data-action="wa-logout">🚪 Выйти</button>
        </div>
        ${a.kind === 'web' ? '<div class="muted-note">Аккаунт сайта. Восстановить пароль можно только у почты, привязанной к Telegram, — не теряйте пароль.</div>' : ''}`;
    } else {
      const site = a.site ? `<b>${esc(a.site.replace(/^https?:\/\//, ''))}</b>` : 'сайт MSPBETS';
      card.innerHTML = `<div class="label">🌐 Играть на сайте</div>
        <div class="muted-note">Открой ${site} в браузере на телефоне или компьютере и нажми «Войти через Telegram» — тот же баланс, ставки и уровень.
        Или привяжи почту и пароль, чтобы входить без Telegram.</div>${mail}
        <div class="wa-acc-btns"><button type="button" class="btn btn-sm" data-action="wa-email">${a.email ? '🔑 Сменить пароль / почту' : '✉️ Привязать почту и пароль'}</button></div>`;
    }
    const menu = body.querySelector('.menu');
    body.insertBefore(card, menu || null);
  }

  async function emailDialog() {
    const M = window.MSP, a = W.account || {};
    const fields = [{ name: 'email', label: 'Почта', value: a.email || '', type: 'email' }];
    if (a.email) fields.push({ name: 'old', label: 'Текущий пароль', type: 'password' });
    fields.push({ name: 'pw', label: 'Новый пароль (от 8 символов)', type: 'password' }, { name: 'pw2', label: 'Повторите пароль', type: 'password' });
    const v = await M.dialog({ title: a.email ? 'Почта и пароль' : 'Вход по почте', text: 'Для входа на сайте MSPBETS без Telegram.', fields, okText: 'Сохранить' });
    if (!v) return;
    if (v.pw !== v.pw2) { M.toast('Пароли не совпадают', 'err'); return; }
    try {
      const r = await M.post('/api/v2/web/email', { email: v.email, password: v.pw, old_password: v.old || '' });
      if (r.token && !IN_TG) setToken(r.token);
      M.ok(r.message || 'Сохранено');
      accountCard().catch(() => {});
    } catch (e) { M.toast(e.message, 'err'); }
  }
  async function nameDialog() {
    const M = window.MSP;
    const v = await M.dialog({ title: 'Имя игрока', fields: [{ name: 'name', label: 'От 2 до 24 символов', value: (M.state && M.state.me && M.state.me.first_name) || '' }], okText: 'Сохранить' });
    if (!v) return;
    try { const r = await M.post('/api/v2/web/name', { name: v.name }); setToken(r.token); M.ok('Имя сохранено'); await M.loadMe().catch(() => {}); M.showTab('profile'); }
    catch (e) { M.toast(e.message, 'err'); }
  }

  if (IN_TG) return;   // ===== дальше — только сайт (обычный браузер) =====

  document.documentElement.classList.add('web');
  try {   // ?startapp=bet_… — как ссылка t.me/<бот>?startapp=… в Telegram
    const sp = new URLSearchParams(location.search).get('startapp');
    if (sp && tg) { tg.initDataUnsafe = tg.initDataUnsafe || {}; tg.initDataUnsafe.start_param = sp; }
  } catch (_) {}
  if (tg) {   // в браузере telegram-web-app.js уводит со страницы — открываем в новой вкладке
    tg.openTelegramLink = (u) => window.open(u, '_blank', 'noopener');
    tg.openLink = (u) => window.open(u, '_blank', 'noopener');
  }

  // ---------- токен ----------
  const valid = (t) => {
    try {
      const b = JSON.parse(atob(t.split('.')[0].replace(/-/g, '+').replace(/_/g, '/')));
      return b.e * 1000 > Date.now() + 60000;
    } catch (_) { return false; }
  };
  let release = null;
  let ready = new Promise((r) => { release = r; });
  function setToken(t) {
    const raw = String(t || '').replace(PFX, '');
    W.token = raw;
    try { localStorage.setItem(KEY, raw); } catch (_) {}
    if (release) { release(); release = null; }
  }
  function logout() {
    try { localStorage.removeItem(KEY); } catch (_) {}
    location.href = location.pathname;
  }
  try { const t = localStorage.getItem(KEY); if (t && valid(t)) setToken(t); else if (t) localStorage.removeItem(KEY); } catch (_) {}

  // ---------- бездействие: пауза фоновых запросов ----------
  const IDLE_MS = 10 * 60 * 1000;
  let last = Date.now(), wake = null, wakeP = null;
  const idle = () => Date.now() - last > IDLE_MS;
  const activity = () => {
    last = Date.now();
    if (wake) { const w = wake; wake = null; wakeP = null; hidePause(); w(); }
  };
  ['pointerdown', 'keydown', 'wheel', 'touchstart', 'scroll'].forEach((e) => window.addEventListener(e, activity, { passive: true, capture: true }));
  let mm = 0;
  window.addEventListener('mousemove', () => { const n = Date.now(); if (n - mm > 2000) { mm = n; activity(); } }, { passive: true });
  document.addEventListener('visibilitychange', () => { if (!document.hidden) activity(); });
  const waitActive = () => { if (!wakeP) { wakeP = new Promise((r) => { wake = r; }); showPause(); } return wakeP; };
  const held = new Map();
  function showPause() {
    onReady(() => {
      let p = $('wa-pause');
      if (!p) { p = document.createElement('button'); p.id = 'wa-pause'; p.type = 'button'; p.className = 'wa-pause'; p.textContent = '⏸ Обновления на паузе — нажмите, чтобы продолжить'; document.body.appendChild(p); }
      p.classList.remove('hidden');
    });
  }
  function hidePause() { const p = $('wa-pause'); if (p) p.classList.add('hidden'); }

  // ---------- fetch: токен в заголовок, ожидание входа, пауза ----------
  const origFetch = window.fetch.bind(window);
  const apiPath = (url) => { try { const u = new URL(url, location.href); return u.origin === location.origin && u.pathname.startsWith('/api/') ? u.pathname : null; } catch (_) { return null; } };
  const isReq = (x) => typeof Request !== 'undefined' && x instanceof Request;
  const PUBLIC = /^\/api\/v2\/web\/(config|register|login|tg\/|reset\/)/;
  window.fetch = async (input, init = {}) => {
    const url = typeof input === 'string' ? input : (input && input.url) || String(input);
    const path = apiPath(url);
    if (!path) return origFetch(input, init);
    const pub = PUBLIC.test(path);
    const send = () => {
      const h = new Headers(init.headers || (isReq(input) ? input.headers : undefined));
      if (W.token && !h.get('X-Telegram-Init-Data')) h.set('X-Telegram-Init-Data', PFX + W.token);
      return origFetch(input, { ...init, headers: h }).then((res) => {
        if (res.status === 401 && !pub && W.token) expired();
        return res;
      });
    };
    if (pub) return send();
    await ready;
    const method = String(init.method || (isReq(input) && input.method) || 'GET').toUpperCase();
    if (method !== 'GET' || !idle()) return send();
    if (held.has(url)) return held.get(url).then((r) => r.clone());
    const p = waitActive().then(send);
    held.set(url, p);
    p.finally(() => held.delete(url)).catch(() => {});
    return p.then((r) => r.clone());
  };
  let expiredOnce = false;
  function expired() {
    if (expiredOnce) return;
    expiredOnce = true;
    try { localStorage.removeItem(KEY); } catch (_) {}
    W.token = null;
    showLogin('Сессия закончилась — войдите снова');
    ready = new Promise((r) => { release = r; });   // новые запросы ждут входа; после входа — перезагрузка (done)
  }

  // ---------- экран входа ----------
  const S = { tab: 'login', code: null, link: null, codeAt: 0, poll: 0, cfg: null, busy: false };
  function showLogin(msg) {
    onReady(() => {
      let o = $('wa');
      if (!o) { o = document.createElement('div'); o.id = 'wa'; o.className = 'wa'; document.body.appendChild(o); }
      o.classList.remove('hidden');
      document.documentElement.classList.add('wa-open');
      render(msg);
      prefetchCode();
      config();
    });
  }
  function hideLogin() {
    const o = $('wa'); if (o) o.classList.add('hidden');
    document.documentElement.classList.remove('wa-open');
    clearInterval(S.poll); S.poll = 0;
  }
  async function jpost(path, body) {
    const res = await window.fetch(path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body || {}) });
    const data = await res.json().catch(() => ({ detail: 'Ошибка сети' }));
    if (!res.ok) throw new Error(data.detail || 'Ошибка');
    return data;
  }
  async function config() {
    if (S.cfg) return;
    try { S.cfg = await (await window.fetch('/api/v2/web/config')).json(); } catch (_) { S.cfg = {}; }
    if (S.cfg.widget && S.cfg.bot) mountWidget(S.cfg.bot);
  }
  // Сайт открыт ссылкой внутри Telegram (встроенный браузер): «Войти через Telegram» закрыл бы его — предлагаем Mini App,
  // там вход автоматический. Android-браузер Telegram помечает себя в User-Agent; для остальных — та же ссылка мелким текстом.
  const IN_TG_BROWSER = /Telegram/i.test(navigator.userAgent || '') || !!window.TelegramWebviewProxy;
  function tgApp() {
    const bot = (S.cfg && S.cfg.bot) || 'mspbetsbot';
    const url = `https://t.me/${encodeURIComponent(bot)}?startapp`;
    return IN_TG_BROWSER
      ? `<div class="wa-inapp"><b>📱 Вы в Telegram</b><small>Откройте MSPBETS как приложение — вход автоматический, ничего подтверждать не нужно.</small>
          <a class="btn btn-primary btn-block" href="${esc(url)}" data-wa="app">Открыть в приложении Telegram</a></div>`
      : `<a class="wa-applink" href="${esc(url)}" target="_blank" rel="noopener" data-wa="app">📱 Играете в Telegram на телефоне? Откройте приложение — вход автоматический</a>`;
  }
  function render(msg) {
    const o = $('wa');
    const reg = S.tab === 'reg', reset = S.tab === 'reset';
    o.innerHTML = `<div class="wa-card" role="dialog" aria-modal="true" aria-label="Вход в MSPBETS">
      <div class="wa-brand"><span class="wa-logo">MSP<b>BETS</b></span><small>Прогнозы на спорт и киберспорт · виртуальные баллы</small></div>
      ${msg ? `<div class="wa-msg">${esc(msg)}</div>` : ''}
      ${tgApp()}
      <a id="wa-tg" class="wa-tg" href="${esc(S.link || '#')}" target="_blank" rel="noopener" data-wa="tg">
        <svg viewBox="0 0 24 24" aria-hidden="true"><path fill="currentColor" d="M21.9 4.3 18.7 19.4c-.2 1.1-.9 1.3-1.8.8l-4.9-3.6-2.4 2.3c-.3.3-.5.5-1 .5l.3-5 9.2-8.3c.4-.4-.1-.6-.6-.2L6.1 13l-4.9-1.5c-1.1-.3-1.1-1.1.2-1.6L20.5 2.6c.9-.3 1.7.2 1.4 1.7Z"/></svg>
        Войти через Telegram</a>
      <div id="wa-tgw" class="wa-tgw"></div>
      <div id="wa-wait" class="wa-wait hidden">⏳ Откройте бота и нажмите <b>«✅ Да, войти»</b>.<br><small>Бот не открылся? <a id="wa-again" href="${esc(S.link || '#')}" target="_blank" rel="noopener">Открыть ещё раз</a></small></div>
      <div class="wa-hint">Тот же аккаунт и баланс, что в приложении в Telegram.</div>
      <div class="wa-or"><span>или по почте</span></div>
      ${reset ? resetHtml() : `
      <div class="wa-tabs"><button type="button" class="${reg ? '' : 'on'}" data-wa-tab="login">Вход</button><button type="button" class="${reg ? 'on' : ''}" data-wa-tab="reg">Регистрация</button></div>
      <form id="wa-form" class="wa-form" novalidate>
        ${reg ? '<input class="input" name="name" autocomplete="nickname" placeholder="Имя в игре" maxlength="24" required>' : ''}
        <input class="input" name="email" type="email" autocomplete="email" placeholder="Почта" required>
        <input class="input" name="password" type="password" autocomplete="${reg ? 'new-password' : 'current-password'}" placeholder="Пароль${reg ? ' (от 8 символов)' : ''}" required>
        ${reg ? '<input class="input" name="password2" type="password" autocomplete="new-password" placeholder="Повторите пароль" required>' : ''}
        <div id="wa-err" class="wa-err" role="alert"></div>
        <button class="btn btn-primary wa-submit" type="submit">${reg ? 'Создать аккаунт' : 'Войти'}</button>
        ${reg ? '' : '<button type="button" class="wa-link" data-wa-tab="reset">Забыли пароль?</button>'}
      </form>`}
      <div class="wa-note">Баллы (PTS) виртуальные: их нельзя купить или вывести. Без реальных денег.</div>
      <div class="wa-note wa-docs">${reg ? 'Создавая аккаунт, вы принимаете' : 'Продолжая, вы принимаете'} <a href="/terms" target="_blank" rel="noopener">Пользовательское соглашение</a>
        и <a href="/privacy" target="_blank" rel="noopener">Политику конфиденциальности</a>.<br>
        <a href="/about" target="_blank" rel="noopener">О проекте</a> · <a href="/rules" target="_blank" rel="noopener">Правила</a> · не букмекер, без денег</div>
    </div>`;
  }
  function resetHtml() {
    return `<form id="wa-reset" class="wa-form" novalidate>
        <div class="wa-sub">Сброс пароля — код придёт в бота (только для почты, привязанной к Telegram-аккаунту).</div>
        <input class="input" name="email" type="email" autocomplete="email" placeholder="Почта" required value="${esc(S.resetMail || '')}">
        ${S.resetSent ? `<input class="input" name="code" inputmode="numeric" maxlength="6" placeholder="Код из бота" required>
        <input class="input" name="password" type="password" autocomplete="new-password" placeholder="Новый пароль (от 8 символов)" required>` : ''}
        <div id="wa-err" class="wa-err" role="alert"></div>
        <button class="btn btn-primary wa-submit" type="submit">${S.resetSent ? 'Сохранить пароль и войти' : 'Получить код в Telegram'}</button>
        <button type="button" class="wa-link" data-wa-tab="login">← Назад ко входу</button>
      </form>`;
  }
  const err = (m) => { const e = $('wa-err'); if (e) e.textContent = m || ''; };

  async function prefetchCode(force) {
    if (!force && S.code && Date.now() - S.codeAt < 240000) return;
    try {
      const r = await jpost('/api/v2/web/tg/start');
      S.code = r.code; S.link = r.link; S.codeAt = Date.now();
      ['wa-tg', 'wa-again'].forEach((id) => { const a = $(id); if (a) a.href = r.link; });
    } catch (e) { S.code = null; }
  }
  setInterval(() => { if ($('wa') && !$('wa').classList.contains('hidden') && !S.poll) prefetchCode(); }, 60000);

  function startPoll() {
    clearInterval(S.poll);
    const code = S.code, t0 = Date.now();
    const w = $('wa-wait'); if (w) w.classList.remove('hidden');
    S.poll = setInterval(async () => {
      if (Date.now() - t0 > 300000) { clearInterval(S.poll); S.poll = 0; if (w) w.classList.add('hidden'); S.code = null; prefetchCode(true); err('Время вышло — нажмите «Войти через Telegram» ещё раз'); return; }
      try {
        const r = await (await window.fetch('/api/v2/web/tg/poll?code=' + encodeURIComponent(code))).json();
        if (r.status === 'ok') { clearInterval(S.poll); S.poll = 0; done(r.token); }
        else if (r.status === 'denied' || r.status === 'expired') {
          clearInterval(S.poll); S.poll = 0; if (w) w.classList.add('hidden'); S.code = null; prefetchCode(true);
          err(r.status === 'denied' ? 'Вход отменён в боте' : 'Ссылка устарела — нажмите ещё раз');
        }
      } catch (_) { /* следующая попытка */ }
    }, 2000);
  }
  function done(token) {
    setToken(token);
    hideLogin();
    if (expiredOnce) location.reload();
  }

  document.addEventListener('click', async (e) => {
    const t = e.target.closest && e.target.closest('[data-wa], [data-wa-tab], #wa-pause');
    if (!t) return;
    if (t.id === 'wa-pause') { activity(); return; }
    if (t.dataset.waTab) { e.preventDefault(); S.tab = t.dataset.waTab; render(); return; }
    if (t.dataset.wa === 'tg') {
      if (!S.code || Date.now() - S.codeAt > 280000) {   // ссылка ещё не готова или устарела
        e.preventDefault();
        await prefetchCode(true);
        err(S.code ? 'Ссылка обновлена — нажмите ещё раз' : 'Сервер не отвечает — попробуйте позже');
        return;
      }
      startPoll();
    }
  });
  document.addEventListener('submit', async (e) => {
    const f = e.target;
    if (!f || (f.id !== 'wa-form' && f.id !== 'wa-reset')) return;
    e.preventDefault();
    if (S.busy) return;
    const v = Object.fromEntries(new FormData(f).entries());
    err('');
    const btn = f.querySelector('.wa-submit');
    S.busy = true; if (btn) btn.disabled = true;
    try {
      if (f.id === 'wa-reset') {
        S.resetMail = v.email;
        if (!S.resetSent) { const r = await jpost('/api/v2/web/reset/start', { email: v.email }); S.resetSent = true; render(r.message); }
        else { const r = await jpost('/api/v2/web/reset/finish', { email: v.email, code: v.code, password: v.password }); S.resetSent = false; done(r.token); }
      } else if (S.tab === 'reg') {
        if (v.password !== v.password2) throw new Error('Пароли не совпадают');
        const r = await jpost('/api/v2/web/register', { name: v.name, email: v.email, password: v.password });
        done(r.token);
      } else {
        const r = await jpost('/api/v2/web/login', { email: v.email, password: v.password });
        done(r.token);
      }
    } catch (x) { err(x.message); }
    finally { S.busy = false; if (btn) btn.disabled = false; }
  });

  // официальный виджет Telegram (если включён на сервере: WEB_TG_WIDGET=1 и домен задан у BotFather)
  function mountWidget(bot) {
    const box = $('wa-tgw');
    if (!box || box.childElementCount) return;
    window.mspTgAuth = async (user) => { try { const r = await jpost('/api/v2/web/tg/widget', user); done(r.token); } catch (x) { err(x.message); } };
    const s = document.createElement('script');
    s.async = true; s.src = 'https://telegram.org/js/telegram-widget.js?22';
    s.setAttribute('data-telegram-login', bot); s.setAttribute('data-size', 'large');
    s.setAttribute('data-onauth', 'mspTgAuth(user)'); s.setAttribute('data-request-access', 'write');
    box.appendChild(s);
  }

  if (!W.token) showLogin();
})();
