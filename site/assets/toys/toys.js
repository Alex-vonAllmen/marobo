/* MaRobo's teach game, mission 7 ("Teach him your toys").
 *
 * Left: what he sees, with the square he looks at, and what he thinks it is: her own
 * picture of the toy and one to five dots for how sure he is. Right: her toys. Hold the
 * camera button and turn the toy: he takes three pictures a second. Hold the red dot and
 * say the name. Tap a toy to see the pictures he learned from and throw out bad ones.
 * The card with the hand is the empty place. No text she has to read.
 *
 * Works when the bridge on the Pi serves the page (pi/bridge.py, pi/teach.py). The learning
 * runs next to the camera, pi/toys.py. No picture leaves the Pi except to this page.
 *
 * MIT licence, written from scratch for this project.
 */
(function () {
  'use strict';

  const PICTURE_EVERY_MS = 330;
  const GOOD = 20;                 // so many pictures are a good number
  const SAY_FROM = 0.5;            // he says a name aloud from this certainty
  const EMPTY = 't0';
  const $ = (id) => document.getElementById(id);
  const ui = {
    link: $('link'), linkText: $('link-text'), status: $('status-text'), statusBar: document.querySelector('.status'),
    eye: $('eye'), frame: $('frame'), guess: $('guess'), guessImg: $('guess-img'), guessIcon: $('guess-icon'),
    sure: [...$('sure').children], loud: $('loud'), toys: $('toys'), tray: $('tray'), trayPictures: $('tray-pictures'),
    trayBack: $('tray-back'), trayBin: $('tray-bin')
  };
  let state = { toys: [{ id: EMPTY, name: '', pictures: [], voice: false }], ready: false, room: true, most: 40 };
  let bridge = false, ws = null, open = null, seen = null, saidLast = null, saidAt = 0, stamp = Date.now();

  function say(text, warn) {
    ui.status.textContent = text;
    ui.statusBar.classList.toggle('warn', !!warn);
  }
  const svg = (id) => `<svg aria-hidden="true"><use href="#${id}"/></svg>`;
  const picture = (toy, n) => `api/toys/${toy}/${n}.jpg?${stamp}`;
  const needsPi = () => say('This page works with MaRobo when it is opened from the Pi (marobo.local:8080/toys.html).', true);

  async function call(method, path, body) {
    if (!bridge) { needsPi(); throw new Error('no bridge'); }
    const r = await fetch('api/toys' + path, { method, headers: body ? { 'Content-Type': 'application/json' } : {},
      body: body ? JSON.stringify(body) : undefined, cache: 'no-store' });
    if (!r.ok) {
      const why = await r.json().catch(() => ({}));
      throw new Error(why.error || 'the eye does not answer');
    }
    return r.json();
  }
  async function reload() {
    try { state = await call('GET', ''); draw(); } catch (e) { say('The eye does not answer. Is the service marobo-eye running?', true); }
  }

  // Calls down() when a button is pressed and up() once when it is let go, wherever that is.
  function hold(el, down, up) {
    let held = false;
    const end = () => { if (held) { held = false; el.classList.remove('held'); up(); } };
    el.addEventListener('pointerdown', (e) => {
      if (e.button) return;
      e.preventDefault();
      try { el.setPointerCapture(e.pointerId); } catch (err) { /* not a real pointer */ }
      held = true;
      el.classList.add('held');
      down();
    });
    ['pointerup', 'pointercancel', 'lostpointercapture', 'blur'].forEach((n) => el.addEventListener(n, end));
    el.addEventListener('keydown', (e) => {
      if ((e.key === ' ' || e.key === 'Enter') && !e.repeat && !held) { e.preventDefault(); held = true; el.classList.add('held'); down(); }
    });
    el.addEventListener('keyup', (e) => { if (e.key === ' ' || e.key === 'Enter') { e.preventDefault(); end(); } });
    el.addEventListener('contextmenu', (e) => e.preventDefault());
    window.addEventListener('pagehide', end);
  }

  // ------------------------------------------------------------------ teaching

  const shooting = new Set();
  async function shoot(id) {
    shooting.add(id);
    while (shooting.has(id)) {
      const start = performance.now();
      try {
        const { picture: n } = await call('POST', `/${id}/pictures`);
        const toy = state.toys.find((t) => t.id === id);
        if (!toy) break;
        toy.pictures.push(n);
        drawCard(toy);
        ui.frame.classList.add('flash');
        setTimeout(() => ui.frame.classList.remove('flash'), 120);
        if (toy.pictures.length === GOOD) say('Twenty pictures. That is a good number. Different sides and places help most.');
      } catch (e) {
        shooting.delete(id);
        say(e.message === 'enough pictures' ? 'He has enough pictures of this one. Throw out bad ones to make room.' : 'No picture: ' + e.message, true);
      }
      await new Promise((r) => setTimeout(r, Math.max(0, PICTURE_EVERY_MS - (performance.now() - start))));
    }
    reload();
  }

  function card(toy) {
    const el = document.createElement('div');
    el.className = 'toy';
    el.dataset.id = toy.id;
    const empty = toy.id === EMPTY;
    el.innerHTML = `
      <button class="open" type="button" aria-label="${empty ? 'The empty place' : 'The pictures of this toy'}"></button>
      <span class="count" role="img"></span>
      ${empty ? '' : '<input type="text" maxlength="24" placeholder="name" aria-label="Name of the toy" autocomplete="off" spellcheck="false">'}
      <div class="tools">
        <button class="small cam" type="button" aria-label="Hold to take pictures">${svg('i-camera')}</button>
        ${empty ? '' : '<button class="small rec" type="button" aria-label="Hold and say its name"><i></i></button>'}
      </div>`;
    el.querySelector('.count').innerHTML = '<i></i>'.repeat(GOOD);
    el.querySelector('.open').addEventListener('click', () => openTray(toy.id));
    hold(el.querySelector('.cam'), () => shoot(toy.id), () => shooting.delete(toy.id));
    if (!empty) {
      hold(el.querySelector('.rec'), () => send(`#NAME ${toy.id} ON`), () => send(`#NAME ${toy.id} OFF`));
      el.querySelector('input').addEventListener('change', (e) =>
        call('PUT', '/' + toy.id, { name: e.target.value.trim() }).then(reload).catch(() => say('The Pi did not keep the name.', true)));
    }
    return el;
  }

  function drawCard(toy) {
    const el = ui.toys.querySelector(`[data-id="${toy.id}"]`);
    if (!el) return;
    const n = toy.pictures.length, face = el.querySelector('.open');
    el.classList.toggle('empty', !n);
    const want = n && toy.id !== EMPTY ? picture(toy.id, toy.pictures[0]) : '';    // the empty place keeps its hand
    if (face.dataset.src !== want || !face.firstChild) {
      face.dataset.src = want;
      face.innerHTML = want ? `<img alt="" src="${want}">` : svg(toy.id === EMPTY ? 'i-hand' : 'i-what');
    }
    [...el.querySelector('.count').children].forEach((dot, i) => dot.classList.toggle('on', i < n));
    el.querySelector('.count').setAttribute('aria-label', n + ' pictures');
    const input = el.querySelector('input');
    if (input && document.activeElement !== input) input.value = toy.name;
    const rec = el.querySelector('.rec');
    if (rec) rec.classList.toggle('has', !!toy.voice);
  }

  function draw() {
    const ids = state.toys.map((t) => t.id);
    [...ui.toys.children].forEach((el) => { if (!ids.includes(el.dataset.id)) el.remove(); });
    state.toys.forEach((toy) => {
      if (!ui.toys.querySelector(`[data-id="${toy.id}"]`)) ui.toys.append(card(toy));
      drawCard(toy);
    });
    if (state.room) {
      const add = document.createElement('button');
      add.type = 'button';
      add.className = 'toy add';
      add.dataset.id = 'add';
      add.setAttribute('aria-label', 'A new toy');
      add.innerHTML = svg('i-plus');
      add.addEventListener('click', () => call('POST', '').then(reload).catch((e) => bridge && say(e.message, true)));
      ui.toys.append(add);
    }
    if (open) drawTray();
    if (bridge && !state.ready) { say('He is looking at his pictures again. One moment.'); setTimeout(reload, 1500); }
  }

  // ------------------------------------------------------------------ the pictures he learned from

  function openTray(id) {
    const toy = state.toys.find((t) => t.id === id);
    if (!toy || (!toy.pictures.length && id === EMPTY)) return;
    open = id;
    ui.tray.hidden = false;
    drawTray();
  }
  function closeTray() { open = null; ui.tray.hidden = true; }
  function drawTray() {
    const toy = state.toys.find((t) => t.id === open);
    if (!toy) { closeTray(); return; }
    const have = [...ui.trayPictures.children].map((el) => el.dataset.key).join();
    if (have === toy.pictures.map((n) => toy.id + n).join()) return;
    ui.trayPictures.replaceChildren(...toy.pictures.map((n) => {
      const b = document.createElement('button');
      b.type = 'button';
      b.dataset.key = toy.id + n;
      b.setAttribute('aria-label', 'Picture ' + n + '. Tap twice to throw it out');
      b.innerHTML = `<img alt="" loading="lazy" src="${picture(toy.id, n)}"><span class="bin">${svg('i-bin')}</span>`;
      b.addEventListener('click', () => {
        if (!b.classList.contains('ask')) {
          [...ui.trayPictures.children].forEach((x) => x.classList.toggle('ask', x === b));
          return;
        }
        call('DELETE', `/${toy.id}/pictures/${n}`).then(reload).catch(() => say('The picture is still there.', true));
      });
      return b;
    }));
  }
  ui.trayBack.addEventListener('click', closeTray);
  let binTimer = null;
  hold(ui.trayBin, () => {
    binTimer = setTimeout(() => {
      const id = open;
      closeTray();
      call('DELETE', '/' + id).then(() => { stamp = Date.now(); return reload(); }).catch(() => say('The toy is still there.', true));
    }, 1500);
  }, () => clearTimeout(binTimer));

  // ------------------------------------------------------------------ what he thinks it is

  function show(event) {
    seen = event;
    const toy = event.toy && state.toys.find((t) => t.id === event.toy);
    const has = toy && toy.pictures.length;
    ui.guess.dataset.know = toy ? 'toy' : event.empty ? 'empty' : 'none';
    ui.guessImg.hidden = !has;
    ui.guessIcon.parentElement.style.display = has ? 'none' : '';
    ui.guessIcon.setAttribute('href', event.empty ? '#i-hand' : '#i-what');
    if (has) {
      const src = picture(toy.id, toy.pictures[0]);
      if (ui.guessImg.getAttribute('src') !== src) ui.guessImg.src = src;
    }
    const dots = toy ? Math.max(1, Math.min(5, Math.round(event.sure * 5))) : 0;
    ui.sure.forEach((d, i) => d.classList.toggle('on', i < dots));
    [...ui.toys.children].forEach((el) => el.classList.toggle('seen', !!toy && el.dataset.id === toy.id));
    if (toy && event.sure >= SAY_FROM && ui.loud.getAttribute('aria-pressed') === 'true' && !shooting.size
        && toy.id !== saidLast && Date.now() - saidAt > 2500 && (toy.voice || toy.name)) {
      saidLast = toy.id;
      saidAt = Date.now();
      send('#TOY ' + toy.id);
    }
    if (!toy && event.sure === 0 && Date.now() - saidAt > 4000) saidLast = null;     // gone: he may say it again
    if (event.change !== undefined && event.change !== state.change && !shooting.size) { state.change = event.change; reload(); }
  }
  ui.loud.addEventListener('click', () => ui.loud.setAttribute('aria-pressed', String(ui.loud.getAttribute('aria-pressed') !== 'true')));

  // ------------------------------------------------------------------ link

  function send(line) {
    if (ws && ws.readyState === WebSocket.OPEN) { ws.send(line); return true; }
    needsPi();
    return false;
  }
  function showLink() {
    const live = !!ws && ws.readyState === WebSocket.OPEN;
    ui.link.dataset.state = !bridge ? 'none' : live ? 'ready' : 'lost';
    ui.linkText.textContent = !bridge ? 'On screen only' : live ? 'Connected' : 'No connection';
  }
  function connect() {
    const socket = new WebSocket((location.protocol === 'https:' ? 'wss://' : 'ws://') + location.host + '/ws');
    ws = socket;
    socket.onopen = showLink;
    socket.onmessage = (e) => {
      const line = String(e.data).trim();
      if (line.startsWith('#NAMED ')) reload();
      else if (line === 'ERR no microphone') say('MaRobo has no microphone. Is the mute switch on?', true);
      else if (line === 'ERR nothing to hear') say('Nothing to hear. Hold the red dot while you speak.', true);
    };
    socket.onclose = () => { if (ws === socket) { ws = null; showLink(); setTimeout(connect, 3000); } };
  }

  draw();
  showLink();
  fetch('bridge.json', { cache: 'no-store' }).then((r) => (r.ok ? r.json() : null)).catch(() => null).then(async (info) => {
    if (!info || !info.bridge) { needsPi(); return; }
    bridge = true;
    connect();
    await reload();
    if (state.eye) { ui.eye.src = `http://${location.hostname}:${state.eye}/stream.mjpg`; ui.eye.hidden = false; }
    const guesses = new EventSource('api/toys/guesses');
    guesses.onmessage = (e) => show(JSON.parse(e.data));
  });
})();
