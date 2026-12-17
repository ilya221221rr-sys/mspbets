/* ==========================================================
   MSPBETS — 🛡 проверка аккаунта (extras/verify.py).
   Игрок: баннер + окно «Проверка аккаунта» → камера → задание (прямо, потом влево / вправо / открыть рот в случайном
   порядке). Лицо ищет модель на телефоне (web/vendor/faceapi — грузится только здесь), на сервер уходят 4 кадра.
   Админ: «🛡 Верификации» — настройки, ручное назначение, список с кадрами, «Снять»; выбор при крупной выдаче баллов.
   app.js не трогаем: блоки добавляются сами, ответ 403 «🛡…» ловится обёрткой fetch.
   ========================================================== */
(() => {
  'use strict';
  const M = window.MSP;
  if (!M) return;
  const { api, post, ok, fail, fmt, esc } = M;
  const $ = (id) => document.getElementById(id);
  const VENDOR = '/web/vendor/faceapi';
  const STEP = {
    center: ['🙂', 'Смотрите прямо в камеру'],
    left: ['⬅️', 'Медленно поверните голову влево'],
    right: ['➡️', 'Теперь поверните голову вправо'],
    mouth: ['😮', 'Откройте рот'],
  };
  const HOLD = 3;          // столько кадров подряд условие должно держаться
  const STEP_SEC = 25;     // на шаг
  const S = { st: null, cfg: null, open: false, run: null };

  // ---------------------------------------------------------------- математика (чистые функции — в тестах)
  const dist = (a, b) => Math.hypot(a.x - b.x, a.y - b.y);
  // 0.5 — прямо. Кадр с фронтальной камеры не зеркальный: поворот головы ВЛЕВО (для игрока) двигает нос вправо по кадру.
  const yawRatio = (p) => (p[30].x - p[0].x) / ((p[16].x - p[0].x) || 1);
  const mouthRatio = (p) => dist(p[62], p[66]) / (dist(p[60], p[64]) || 1);
  function judge(step, p) {
    const y = yawRatio(p), m = mouthRatio(p);
    if (step === 'center') return y > 0.4 && y < 0.6 && m < 0.35;
    if (step === 'left') return y > 0.66;
    if (step === 'right') return y < 0.34;
    if (step === 'mouth') return m > 0.38 && y > 0.3 && y < 0.7;
    return false;
  }
  window.MSPVerify = { yawRatio, mouthRatio, judge };

  // ---------------------------------------------------------------- окно
  const root = document.createElement('div');
  root.id = 'vfy'; root.className = 'vfy hidden';
  root.setAttribute('role', 'dialog'); root.setAttribute('aria-modal', 'true'); root.setAttribute('aria-labelledby', 'vfy-title');
  document.body.appendChild(root);
  const bar = document.createElement('button');
  bar.type = 'button'; bar.id = 'vfy-bar'; bar.className = 'vfy-bar hidden'; bar.dataset.action = 'vfy-open';
  bar.innerHTML = '🛡 <b>Нужна проверка аккаунта</b> — ставки и игры закрыты. <u>Пройти</u>';
  document.body.appendChild(bar);

  function show(html) { root.innerHTML = `<div class="vfy-card">${html}</div>`; root.classList.remove('hidden'); S.open = true; }
  function hide() { stopCam(); root.classList.add('hidden'); root.innerHTML = ''; S.open = false; }

  function intro() {
    const st = S.st || {};
    show(`<div class="vfy-ico">🛡</div>
      <h3 id="vfy-title" class="vfy-h">Проверка аккаунта</h3>
      <p class="vfy-reason">${esc(st.reason_text || 'Нужно подтвердить, что аккаунтом пользуется живой человек')}</p>
      <p class="vfy-p">Пока проверка не пройдена, ставки, мини-игры, кейсы и другие операции с баллами недоступны.
        Нужна фронтальная камера: посмотрите прямо, поверните голову и откройте рот — меньше минуты. Паспорт не нужен.</p>
      <label class="vfy-consent"><input type="checkbox" id="vfy-agree">
        <span>Согласен(на): 4 кадра с камеры увидит только администратор MSPBETS, они удаляются через ${st.frames_days || 7} дней
        и не используются для распознавания личности. <a href="/privacy" target="_blank" rel="noopener">Политика конфиденциальности</a></span></label>
      <div class="vfy-btns"><button class="btn btn-primary" type="button" data-action="vfy-go" id="vfy-go" disabled>📷 Начать проверку</button>
        <button class="btn btn-ghost" type="button" data-action="vfy-close">Позже</button></div>`);
  }

  // ---------------------------------------------------------------- статус
  async function refresh() {
    try { S.st = await api('/api/v2/verify/status'); } catch (_) { return; }
    bar.classList.toggle('hidden', !S.st.required);
    if (!S.st.required && S.open && !S.run) hide();
  }
  function need() {
    bar.classList.remove('hidden');
    if (!S.open) { refresh().then(() => { if (S.st && S.st.required && !S.open) intro(); }); }
  }
  // 403 «🛡…» от любого запроса → окно проверки
  if (typeof window.fetch === 'function') {
    const of = window.fetch;
    window.fetch = function () {
      const p = of.apply(this, arguments);
      p.then((res) => {
        if (res && res.status === 403 && res.clone) res.clone().json().then((j) => { if (j && typeof j.detail === 'string' && j.detail.startsWith('🛡')) need(); }).catch(() => {});
      }).catch(() => {});
      return p;
    };
  }
  setTimeout(refresh, 1500);
  document.addEventListener('visibilitychange', () => { if (!document.hidden) refresh(); });

  // ---------------------------------------------------------------- камера и модель
  let libP = null;
  function loadLib() {
    if (libP) return libP;
    libP = new Promise((resolve, reject) => {
      if (window.faceapi) return resolve(window.faceapi);
      const s = document.createElement('script');
      s.src = VENDOR + '/face-api.js'; s.async = true;
      s.onload = () => (window.faceapi ? resolve(window.faceapi) : reject(new Error('Модель не загрузилась')));
      s.onerror = () => reject(new Error('Не удалось загрузить модель — проверьте интернет'));
      document.head.appendChild(s);
    }).then(async (fa) => {
      try { await fa.tf.ready(); } catch (_) { /* выберет сам */ }
      await fa.nets.tinyFaceDetector.loadFromUri(VENDOR + '/models');
      await fa.nets.faceLandmark68TinyNet.loadFromUri(VENDOR + '/models');
      return fa;
    });
    libP.catch(() => { libP = null; });
    return libP;
  }
  function stopCam() {
    if (S.run) { S.run.stop = true; if (S.run.stream) S.run.stream.getTracks().forEach((t) => t.stop()); }
    S.run = null;
  }
  function grab(video) {
    const w = 320, h = Math.round(320 * (video.videoHeight || 240) / (video.videoWidth || 320));
    const c = document.createElement('canvas'); c.width = w; c.height = h;
    c.getContext('2d').drawImage(video, 0, 0, w, h);
    return c.toDataURL('image/jpeg', 0.72);
  }
  const wait = (ms) => new Promise((r) => setTimeout(r, ms));

  async function go() {
    show(`<h3 id="vfy-title" class="vfy-h">Проверка аккаунта</h3>
      <div class="vfy-cam"><video id="vfy-video" playsinline muted autoplay></video><i class="vfy-oval"></i></div>
      <div class="vfy-dots" id="vfy-dots"></div>
      <div class="vfy-step" id="vfy-step"><span>⏳</span>Загружаем камеру и модель…</div>
      <div class="vfy-hint" id="vfy-hint" aria-live="polite"></div>
      <div class="vfy-btns vfy-col"><button class="btn btn-ghost" type="button" data-action="vfy-close">Отмена</button></div>`);
    const run = S.run = { stop: false, stream: null };
    let ch, fa;
    try {
      if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) throw new Error('camera');
      const camP = navigator.mediaDevices.getUserMedia({ video: { facingMode: 'user', width: { ideal: 640 }, height: { ideal: 480 } }, audio: false });
      [run.stream, fa, ch] = await Promise.all([camP.catch(() => { throw new Error('camera'); }), loadLib(), post('/api/v2/verify/start', {})]);
    } catch (e) {
      if (run.stream) run.stream.getTracks().forEach((t) => t.stop());
      return result(false, e.message === 'camera'
        ? 'Не удалось открыть камеру. Разрешите доступ к камере для Telegram (или браузера) в настройках телефона и попробуйте снова.'
        : e.message);
    }
    if (run.stop) { run.stream.getTracks().forEach((t) => t.stop()); return; }
    const video = $('vfy-video');
    video.srcObject = run.stream;
    try { await video.play(); } catch (_) { /* autoplay */ }
    for (let i = 0; i < 40 && !video.videoWidth; i++) await wait(100);
    const opts = new fa.TinyFaceDetectorOptions({ inputSize: 224, scoreThreshold: 0.5 });
    const frames = [], metrics = { faces_max: 0, backend: (fa.tf.getBackend && fa.tf.getBackend()) || '' }, t0 = Date.now();
    const dots = $('vfy-dots');
    dots.innerHTML = ch.steps.map((s, i) => `<i data-i="${i}">${STEP[s][0]}</i>`).join('');
    for (let i = 0; i < ch.steps.length; i++) {
      const step = ch.steps[i];
      $('vfy-step').innerHTML = `<span>${STEP[step][0]}</span>${STEP[step][1]}`;
      dots.querySelectorAll('i').forEach((d, k) => { d.className = k < i ? 'done' : k === i ? 'now' : ''; });
      let streak = 0;
      const until = Date.now() + STEP_SEC * 1000;
      while (true) {
        if (run.stop) return;
        if (Date.now() > until) return result(false, 'Не успели выполнить шаг. Попробуйте ещё раз — при хорошем свете получается быстрее.');
        let dets = [];
        try { dets = await fa.detectAllFaces(video, opts).withFaceLandmarks(true); } catch (_) { dets = []; }
        if (run.stop) return;
        metrics.faces_max = Math.max(metrics.faces_max, dets.length);
        const hint = $('vfy-hint');
        if (dets.length !== 1) {
          streak = 0;
          hint.textContent = dets.length ? 'В кадре должен быть один человек' : 'Лицо не найдено — нужен свет, держите телефон перед собой';
        } else {
          const d = dets[0], p = d.landmarks.positions;
          if (d.detection.box.width < (video.videoWidth || 320) * 0.18) { streak = 0; hint.textContent = 'Поднесите телефон ближе'; }
          else if (judge(step, p)) {
            streak += 1; hint.textContent = 'Отлично, держите…';
            if (streak >= HOLD) {
              frames.push({ step, jpeg: grab(video) });
              metrics['yaw_' + step] = Math.round(yawRatio(p) * 100) / 100;
              metrics['mouth_' + step] = Math.round(mouthRatio(p) * 100) / 100;
              break;
            }
          } else { streak = 0; hint.textContent = ''; }
        }
        await wait(110);
      }
    }
    metrics.ms = Date.now() - t0;
    $('vfy-step').innerHTML = '<span>⏳</span>Отправляем…';
    try {
      await post('/api/v2/verify/submit', { nonce: ch.nonce, frames, metrics });
      stopCam();
      result(true);
    } catch (e) { result(false, e.message); }
  }

  function result(good, why) {
    stopCam();
    if (good) {
      S.st = { required: false }; bar.classList.add('hidden');
      show(`<div class="vfy-ico">✅</div><h3 id="vfy-title" class="vfy-h">Проверка пройдена</h3>
        <p class="vfy-p">Спасибо! Ставки и игры снова доступны.</p>
        <div class="vfy-btns vfy-col"><button class="btn btn-primary" type="button" data-action="vfy-close">Продолжить</button></div>`);
      try { M.haptic && M.haptic('success'); } catch (_) { /* */ }
      if (M.loadMe) M.loadMe().catch(() => {});
      return;
    }
    show(`<div class="vfy-ico">😕</div><h3 id="vfy-title" class="vfy-h">Не получилось</h3>
      <p class="vfy-p">${esc(why || 'Попробуйте ещё раз')}</p>
      <div class="vfy-btns"><button class="btn btn-primary" type="button" data-action="vfy-go">Попробовать снова</button>
        <button class="btn btn-ghost" type="button" data-action="vfy-close">Позже</button></div>`);
  }

  root.addEventListener('change', (e) => { if (e.target.id === 'vfy-agree') $('vfy-go').disabled = !e.target.checked; });
  M.actions['vfy-open'] = () => { refresh().then(() => { if (S.st && S.st.required) intro(); }); };
  M.actions['vfy-go'] = () => { go().catch((e) => result(false, e.message)); };
  M.actions['vfy-close'] = () => hide();
  // кнопки окна живут вне #app — свои обработчики (как у глобального data-action)
  const clickAct = (e) => {
    const el = e.target.closest('[data-action]');
    if (!el || !el.dataset.action.startsWith('vfy-')) return;
    const fn = M.actions[el.dataset.action];
    if (fn) { e.preventDefault(); e.stopPropagation(); fn(el); }
  };
  root.addEventListener('click', clickAct);
  bar.addEventListener('click', clickAct);

  // ================================================================ админка
  const adm = $('admin');
  if (!adm) return;
  const isAdmin = () => !!(M.state && M.state.me && M.state.me.is_admin);
  const box = document.createElement('details');
  box.className = 'acc'; box.id = 'vfa-acc';
  box.innerHTML = `<summary>🛡 Верификации <span class="vfa-count" id="vfa-count"></span></summary>
    <div class="acc-body">
      <div class="vfa-sec">Настройки</div>
      <div class="vfa-cfg" id="vfa-cfg"><small class="vfa-hint">Загрузка…</small></div>
      <div class="vfa-sec">Назначить проверку</div>
      <div class="vfa-row"><input id="vfa-target" class="input" placeholder="ID или @username" aria-label="Игрок">
        <button class="btn btn-primary" type="button" data-action="vfa-assign">🛡 Назначить</button></div>
      <input id="vfa-note" class="input vfa-note" placeholder="Причина (видна только админам), необязательно" aria-label="Причина">
      <div class="vfa-tabs"><button class="seg-btn active" type="button" data-action="vfa-tab" data-v="active">Активные</button>
        <button class="seg-btn" type="button" data-action="vfa-tab" data-v="all">Все</button></div>
      <div id="vfa-list" class="vfa-list"></div>
    </div>`;
  const anchor = adm.querySelector('details.acc');
  if (anchor) anchor.before(box); else adm.appendChild(box);
  let tab = 'active';
  const STATUS = { pending: '⏳ ждёт проверки', passed: '✅ прошёл сам', off: '🔓 снята админом' };
  const dt = (s) => { try { return new Date(s.endsWith('Z') || /[+-]\d\d:\d\d$/.test(s) ? s : s + 'Z').toLocaleString('ru-RU', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' }); } catch (_) { return s; } };

  function renderCfg(c) {
    S.cfg = c;
    $('vfa-cfg').innerHTML = `
      <label class="vfa-chk"><input type="checkbox" id="vfa-auto" ${c.auto ? 'checked' : ''}> Автопроверка крупных выигрышей</label>
      <div class="vfa-grid">
        <label>Выигрыш от, PTS<input class="input" id="vfa-win_min" type="number" min="1000" value="${c.win_min}"></label>
        <label>и больше баланса в, раз<input class="input" id="vfa-win_mult" type="number" min="0" step="0.5" value="${c.win_mult}"></label>
        <label>за, секунд<input class="input" id="vfa-window" type="number" min="10" max="3600" value="${c.window}"></label>
        <label>Выдача админом от, PTS<input class="input" id="vfa-grant_min" type="number" min="1000" value="${c.grant_min}"></label>
      </div>
      <label class="vfa-chk"><input type="checkbox" id="vfa-match_wins" ${c.match_wins ? 'checked' : ''}> Считать выплаты по ставкам на матчи</label>
      <button class="btn btn-ghost vfa-save" type="button" data-action="vfa-save">Сохранить настройки</button>`;
  }

  function item(v) {
    const who = `${esc(v.name)}${v.username ? ' @' + esc(v.username) : ''} · ID ${v.user_id}`;
    return `<div class="vfa-item ${v.status}" data-id="${v.id}">
      <div class="vfa-top"><b>${who}</b><span class="vfa-st">${STATUS[v.status] || esc(v.status)}</span></div>
      <small>${esc(v.reason_text)} · ${dt(v.created_at)}${v.balance != null ? ' · баланс ' + fmt(v.balance) : ''}</small>
      ${v.note ? `<small class="vfa-n">${esc(v.note)}</small>` : ''}
      ${v.resolved_at ? `<small>Решено: ${dt(v.resolved_at)}${v.how === 'auto' ? ' · сам, по камере' : v.resolved_by ? ' · админ ' + v.resolved_by : ''}</small>` : ''}
      <div class="vfa-btns">
        ${v.status === 'pending' ? `<button class="btn btn-primary" type="button" data-action="vfa-off" data-id="${v.id}">🔓 Снять</button>`
          : `<button class="btn btn-ghost" type="button" data-action="vfa-again" data-u="${v.user_id}">🛡 Назначить снова</button>`}
        ${v.has_frames ? `<button class="btn btn-ghost" type="button" data-action="vfa-frames" data-id="${v.id}">📷 Кадры</button>` : ''}
      </div><div class="vfa-frames" id="vfa-fr-${v.id}"></div></div>`;
  }

  async function load() {
    const out = $('vfa-list');
    if (!out.innerHTML) out.innerHTML = '<div class="skeleton"></div>';
    try {
      const d = await api('/api/v2/verify/admin/list?status=' + tab);
      renderCfg(d.cfg);
      $('vfa-count').textContent = d.active ? `· ${d.active}` : '';
      out.innerHTML = d.items.length ? d.items.map(item).join('') : `<small class="vfa-hint">${tab === 'active' ? 'Активных проверок нет' : 'Проверок ещё не было'}</small>`;
    } catch (e) { out.innerHTML = `<small class="vfa-hint">${esc(e.message)}</small>`; }
  }
  box.addEventListener('toggle', () => { if (box.open) load(); });
  box.addEventListener('keydown', (e) => { if (e.target.id === 'vfa-target' && e.key === 'Enter') { e.preventDefault(); M.actions['vfa-assign'](); } });

  M.actions['vfa-tab'] = (el) => { tab = el.dataset.v; box.querySelectorAll('.vfa-tabs .seg-btn').forEach((b) => b.classList.toggle('active', b === el)); $('vfa-list').innerHTML = ''; load(); };
  M.actions['vfa-assign'] = async () => {
    try { const r = await post('/api/v2/verify/admin/assign', { target: $('vfa-target').value, note: $('vfa-note').value }); ok(r.message); $('vfa-target').value = ''; $('vfa-note').value = ''; load(); } catch (e) { fail(e); }
  };
  M.actions['vfa-again'] = async (el) => {
    try { const r = await post('/api/v2/verify/admin/assign', { target: el.dataset.u }); ok(r.message); load(); } catch (e) { fail(e); }
  };
  M.actions['vfa-off'] = async (el) => {
    try { const r = await post('/api/v2/verify/admin/off', { id: Number(el.dataset.id) }); ok(r.message); load(); } catch (e) { fail(e); }
  };
  M.actions['vfa-frames'] = async (el) => {
    const out = $('vfa-fr-' + el.dataset.id);
    if (out.innerHTML) { out.innerHTML = ''; return; }
    try {
      const d = await api('/api/v2/verify/admin/frames/' + el.dataset.id);
      out.innerHTML = d.frames.map((f) => `<figure><img alt="${esc(f.step)}" src="data:image/jpeg;base64,${f.jpeg}"><figcaption>${STEP[f.step] ? STEP[f.step][0] + ' ' + esc(f.step) : esc(f.step)}</figcaption></figure>`).join('');
    } catch (e) { fail(e); }
  };
  M.actions['vfa-save'] = async () => {
    const num = (id) => Number($('vfa-' + id).value);
    try {
      const r = await post('/api/v2/verify/admin/settings', { auto: $('vfa-auto').checked, match_wins: $('vfa-match_wins').checked,
        win_min: num('win_min'), win_mult: num('win_mult'), window: num('window'), grant_min: num('grant_min') });
      renderCfg(r.cfg); ok('Настройки проверки сохранены');
    } catch (e) { fail(e); }
  };

  // ---------------------------------------------------------------- крупная выдача баллов: выбор админа
  const GRANT = { 'admin-points-form': ['admin-target', 'admin-points-amount', 'admin-points-action'],
    'admin-dropdown-points': ['drop-user-id', 'drop-points-amount', 'drop-points-action'] };
  const preload = () => { if (!S.cfg && isAdmin()) api('/api/v2/verify/admin/list?status=active&limit=1').then((d) => { S.cfg = d.cfg; }).catch(() => {}); };
  document.addEventListener('focusin', (e) => { if (e.target.closest && e.target.closest('#admin-points-form, #admin-dropdown-points')) preload(); });
  function chooser(target, amount) {
    return new Promise((resolve) => {
      show(`<div class="vfy-ico">💸</div><h3 id="vfy-title" class="vfy-h">Крупное начисление</h3>
        <p class="vfy-p">Игроку <b>${esc(target)}</b> — <b>${fmt(amount)} PTS</b>. Поставить ему проверку аккаунта?</p>
        <div class="vfy-btns vfy-col">
          <button class="btn btn-primary" type="button" data-c="verify">🛡 Выдать и поставить проверку</button>
          <button class="btn btn-ghost" type="button" data-c="plain">💸 Просто выдать</button>
          <button class="btn btn-ghost" type="button" data-c="">Отмена</button></div>`);
      root.querySelectorAll('[data-c]').forEach((b) => b.addEventListener('click', () => { hide(); resolve(b.dataset.c); }, { once: true }));
    });
  }
  document.addEventListener('submit', async (ev) => {
    const ids = ev.target && GRANT[ev.target.id];
    if (!ids) return;
    const [tId, aId, actId] = ids;
    const target = ($(tId) || {}).value || '', amount = Number(($(aId) || {}).value), action = ($(actId) || {}).value;
    const limit = (S.cfg && S.cfg.grant_min) || 100000000;
    if (action !== 'add' || !(amount >= limit)) return;          // обычная выдача — как раньше (app.js)
    ev.preventDefault(); ev.stopImmediatePropagation();
    const c = await chooser(target, amount);
    if (!c) return;
    try {
      const r = await post('/api/v2/verify/admin/grant', { target, amount, verify: c === 'verify' });
      ok(r.message);
      if (ev.target.id === 'admin-points-form') ev.target.reset();
      if (M.loadMe) M.loadMe().catch(() => {});
    } catch (e) { fail(e); }
  }, true);
})();
