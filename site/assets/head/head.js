/* MaRobo's head page, mission 5 ("A head with feelings").
 *
 * She moves the head with a pad (turn and nod) and three sliders (two eyes, the neck),
 * keeps a pose as one of three faces, and plays the faces. No text she has to read.
 *
 * The page works when the bridge on the Pi serves it (pi/bridge.py, pi/head.py):
 *   moves        one line per change to the Uno over the WebSocket: LOOK h nt nb er el
 *   faces        #FACE 1..3 to play, PUT api/head/face/<n> to keep
 *   following    #FOLLOW ON | OFF
 *   state        the bridge sends "#HEAD {...}" whenever something changed
 * Protocol of the Uno: firmware/README.md. Opened anywhere else (the public website,
 * a plain web server) the controls move on screen only.
 *
 * MIT licence, written from scratch for this project.
 */
(function () {
  'use strict';

  const SERVOS = ['HEAD', 'NECKT', 'NECKB', 'EYER', 'EYEL'];
  const ICONS = ['happy', 'sad', 'curious', 'sleepy', 'angry', 'love', 'silly', 'star'];
  const SPEEDS = ['slow', 'normal', 'fast'];
  const SEND_EVERY_MS = 80;       // at most 12 LOOK lines a second while she drags
  const HOLD_MS = 800;            // hold the arrow this long to keep a pose

  const $ = (id) => document.getElementById(id);
  const ui = {
    link: $('link'), linkText: $('link-text'), status: $('status-text'),
    statusBar: document.querySelector('.status'),
    follow: $('follow'), rest: $('rest'), sleep: $('sleep'), faces: $('faces'),
    cal: document.querySelector('#cal tbody'), turn: $('set-turn'), nod: $('set-nod')
  };

  // What the page knows about the head. The bridge keeps the real copy.
  const head = {
    live: false,                       // served by the bridge, Uno answering
    limits: {},                        // name -> [lowest, rest, highest]
    pose: [90, 90, 90, 90, 90],
    faces: [0, 1, 2].map((i) => ({ name: '', icon: ['sad', 'curious', 'happy'][i], speed: 'normal', pose: null })),
    settings: { follow: { turn: 1, nod: 0 }, flip: {} },
    follow: false, sees: false, awake: false, driver: null, eye: null
  };

  function say(text, warn) {
    ui.status.textContent = text;
    ui.statusBar.classList.toggle('warn', !!warn);
  }

  const limitsOf = (name) => head.limits[name] || [70, 90, 110];
  // A control stands at 0..1; the servo between its lowest and highest.
  function toDegrees(name, share) {
    const [lo, , hi] = limitsOf(name);
    if (head.settings.flip && head.settings.flip[name]) share = 1 - share;
    return Math.round(lo + share * (hi - lo));
  }
  function toShare(name, deg) {
    const [lo, , hi] = limitsOf(name);
    const share = hi > lo ? Math.min(1, Math.max(0, (deg - lo) / (hi - lo))) : 0.5;
    return head.settings.flip && head.settings.flip[name] ? 1 - share : share;
  }

  // ------------------------------------------------------------------ link

  const link = {
    ws: null,
    timer: null,
    bridge: false,
    uno: false,

    show() {
      head.live = this.bridge && this.uno;
      const state = !this.bridge ? 'none' : this.uno ? 'ready' : 'lost';
      ui.link.dataset.state = state;
      ui.linkText.textContent = !this.bridge ? 'On screen only' : this.uno ? 'Connected' : 'No Uno';
      document.body.classList.toggle('demo', !head.live);
    },

    open() {
      clearTimeout(this.timer);
      const ws = new WebSocket((location.protocol === 'https:' ? 'wss://' : 'ws://') + location.host + '/ws');
      this.ws = ws;
      ws.onmessage = (e) => onLine(String(e.data).trim());
      ws.onclose = () => {
        if (this.ws !== ws) return;
        this.ws = null;
        this.uno = false;
        this.show();
        say('Lost the connection to the Pi. Trying again.', true);
        this.timer = setTimeout(() => this.open(), 3000);
      };
    },

    send(line) {
      if (!this.ws || this.ws.readyState !== WebSocket.OPEN) return false;
      this.ws.send(line);
      return true;
    }
  };

  function onLine(line) {
    if (!line) return;
    if (line.startsWith('#BRIDGE UNO-READY')) {
      link.uno = true;
      link.show();
      say('MaRobo is connected through the Pi.');
      loadState();
    } else if (line.startsWith('#BRIDGE UNO-MISSING')) {
      link.uno = false;
      link.show();
      say('The Pi is reachable, but no Uno is plugged into it.', true);
    } else if (line.startsWith('#HEAD ')) {
      try { takeState(JSON.parse(line.slice(6))); } catch (e) { /* not for us */ }
    } else if (line === 'DONE POSE') {
      stopPlaying();
    } else if (line.startsWith('ERR no servo driver')) {
      say('The Uno finds no servo driver. Check the four wires to the PCA9685: 5V, GND, A4 to SDA, A5 to SCL.', true);
    } else if (/^ERR face \d is empty/.test(line)) {
      stopPlaying();
      say('That face is empty. Make a pose, then hold the arrow under the face.', true);
    } else if (line.startsWith('OK LIMIT ')) {
      say('Saved in the Uno: ' + line.slice(3));
    }
  }

  function loadState() {
    return fetch('api/head', { cache: 'no-store' })
      .then((r) => (r.ok ? r.json() : null))
      .then((s) => { if (s) takeState(s); })
      .catch(() => {});
  }

  function takeState(s) {
    const wasAwake = head.awake;
    ['limits', 'faces', 'follow', 'sees', 'awake', 'driver', 'eye'].forEach((k) => { if (k in s) head[k] = s[k]; });
    if (s.settings) head.settings = Object.assign({ flip: {} }, s.settings);
    if (s.pose && !dragging) head.pose = s.pose.slice();
    drawAll();
    if (head.driver === false) {
      say('The Uno finds no servo driver. Check the four wires to the PCA9685: 5V, GND, A4 to SDA, A5 to SCL.', true);
    } else if (head.follow && head.eye === false) {
      say('Following is on, but the eye does not answer. Is the service marobo-eye running?', true);
    } else if (head.follow) {
      say(head.sees ? 'Following: he sees a face.' : 'Following: he sees no face.');
    } else if (wasAwake && !head.awake) {
      say('The head sleeps: the servos are off. A move or a face wakes it.');
    }
  }

  // --------------------------------------------------------------- controls
  //
  // A control is a track with a knob. `axes` says which servo each direction moves.
  // The eye on her left is MaRobo's right eye, because she looks at him from the front.

  let dragging = false;
  const controls = [
    { el: $('ctl-pad'), x: 'HEAD', y: 'NECKT' },
    { el: $('ctl-eye-a'), y: 'EYER' },
    { el: $('ctl-eye-b'), y: 'EYEL' },
    { el: $('ctl-neck'), x: 'NECKB' }
  ];

  function drawControls() {
    controls.forEach((c) => {
      const knob = c.el.querySelector('.knob');
      const x = c.x ? toShare(c.x, head.pose[SERVOS.indexOf(c.x)]) : 0.5;
      const y = c.y ? toShare(c.y, head.pose[SERVOS.indexOf(c.y)]) : 0.5;
      knob.style.left = (x * 100) + '%';
      knob.style.top = ((1 - y) * 100) + '%';
      const one = c.x && c.y ? null : (c.x || c.y);
      if (one) {
        const [lo, , hi] = limitsOf(one);
        c.el.setAttribute('aria-valuemin', lo);
        c.el.setAttribute('aria-valuemax', hi);
        c.el.setAttribute('aria-valuenow', head.pose[SERVOS.indexOf(one)]);
      }
    });
  }

  let sendTimer = null, lastSent = 0, lastLine = '';
  function sendPose() {
    clearTimeout(sendTimer);
    const wait = SEND_EVERY_MS - (performance.now() - lastSent);
    if (wait > 0) { sendTimer = setTimeout(sendPose, wait); return; }
    const line = 'LOOK ' + head.pose.join(' ');
    if (line === lastLine) return;
    lastLine = line;
    lastSent = performance.now();
    if (head.live) { link.send(line); head.awake = true; document.body.classList.remove('asleep'); }
  }

  function setFromPointer(c, e) {
    const r = c.el.querySelector('.track').getBoundingClientRect();
    const share = (v, lo, size) => (size > 0 ? Math.min(1, Math.max(0, (v - lo) / size)) : 0.5);
    if (c.x) head.pose[SERVOS.indexOf(c.x)] = toDegrees(c.x, share(e.clientX, r.left, r.width));
    if (c.y) head.pose[SERVOS.indexOf(c.y)] = toDegrees(c.y, 1 - share(e.clientY, r.top, r.height));
    if (head.follow) { head.follow = false; drawTop(); }   // the bridge ends following on a move by hand
    drawControls();
    sendPose();
  }

  controls.forEach((c) => {
    c.el.addEventListener('pointerdown', (e) => {
      c.el.setPointerCapture(e.pointerId);
      c.el.classList.add('held');
      dragging = true;
      setFromPointer(c, e);
    });
    c.el.addEventListener('pointermove', (e) => { if (c.el.classList.contains('held')) setFromPointer(c, e); });
    const up = () => { c.el.classList.remove('held'); dragging = false; };
    c.el.addEventListener('pointerup', up);
    c.el.addEventListener('pointercancel', up);
    c.el.addEventListener('keydown', (e) => {
      const step = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, 1], ArrowDown: [0, -1] }[e.key];
      if (!step) return;
      e.preventDefault();
      const nudge = (name, by) => {
        if (!name || !by) return;
        const i = SERVOS.indexOf(name), [lo, , hi] = limitsOf(name);
        const way = head.settings.flip && head.settings.flip[name] ? -1 : 1;
        head.pose[i] = Math.min(hi, Math.max(lo, head.pose[i] + 2 * by * way));
      };
      nudge(c.x, step[0] || (c.y ? 0 : step[1]));
      nudge(c.y, step[1] || (c.x ? 0 : step[0]));
      drawControls();
      sendPose();
    });
  });

  // ------------------------------------------------------------------ faces

  const svg = (id) => `<svg aria-hidden="true"><use href="#${id}"/></svg>`;
  ui.faces.innerHTML = [1, 2, 3].map((n) => `
    <div class="face empty" data-n="${n}">
      <button class="play" type="button" aria-label="Play face ${n}">${svg('f-happy')}</button>
      <input type="text" maxlength="24" placeholder="name" aria-label="Name of face ${n}" autocomplete="off" spellcheck="false">
      <div class="tools">
        <button class="small pick" type="button" aria-label="Another picture for face ${n}">${svg('f-happy')}</button>
        <button class="small speed" type="button" aria-label="Speed of face ${n}">${svg('i-normal')}</button>
        <button class="small keep" type="button" aria-label="Hold to keep this pose as face ${n}">${svg('i-save')}</button>
      </div>
    </div>`).join('');
  const faceEls = [...ui.faces.children];

  function drawFaces() {
    faceEls.forEach((el, i) => {
      const f = head.faces[i];
      el.classList.toggle('empty', !f.pose);
      el.querySelectorAll('.play use, .pick use').forEach((u) => u.setAttribute('href', '#f-' + f.icon));
      el.querySelector('.speed use').setAttribute('href', '#i-' + f.speed);
      const input = el.querySelector('input');
      if (document.activeElement !== input) input.value = f.name;
    });
  }

  function storeFace(n, change) {
    Object.assign(head.faces[n - 1], change);
    drawFaces();
    if (!link.bridge) return Promise.resolve(true);
    return fetch('api/head/face/' + n, {
      method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(change)
    }).then((r) => {
      if (!r.ok) say('The Pi did not keep the face.', true);
      return r.ok;
    }).catch(() => { say('The Pi did not keep the face.', true); return false; });
  }

  let playTimer = null;
  function stopPlaying() {
    clearTimeout(playTimer);
    faceEls.forEach((el) => el.classList.remove('playing'));
  }

  function playFace(n) {
    const f = head.faces[n - 1];
    stopPlaying();
    if (!f.pose) {
      say('That face is empty. Make a pose, then hold the arrow under the face.', true);
      return;
    }
    faceEls[n - 1].classList.add('playing');
    playTimer = setTimeout(stopPlaying, 4000);
    if (head.live) {
      link.send('#FACE ' + n);
      say(f.name ? 'Face: ' + f.name : 'Face ' + n);
    } else {
      head.pose = f.pose.slice();        // on screen only
      drawControls();
      playTimer = setTimeout(stopPlaying, 900);
    }
  }

  faceEls.forEach((el, i) => {
    const n = i + 1;
    el.querySelector('.play').addEventListener('click', () => playFace(n));
    el.querySelector('.pick').addEventListener('click', () => {
      const next = ICONS[(ICONS.indexOf(head.faces[i].icon) + 1) % ICONS.length];
      storeFace(n, { icon: next });
    });
    el.querySelector('.speed').addEventListener('click', () => {
      const next = SPEEDS[(SPEEDS.indexOf(head.faces[i].speed) + 1) % SPEEDS.length];
      storeFace(n, { speed: next });
    });
    el.querySelector('input').addEventListener('change', (e) => storeFace(n, { name: e.target.value.trim() }));

    const keep = el.querySelector('.keep');
    let timer = null;
    const end = () => { clearTimeout(timer); keep.classList.remove('holding'); };
    keep.addEventListener('pointerdown', () => {
      keep.classList.add('holding');
      timer = setTimeout(() => {
        end();
        storeFace(n, { pose: head.pose.slice() }).then((ok) => {
          if (!ok) return;
          keep.classList.add('kept');
          setTimeout(() => keep.classList.remove('kept'), 700);
          say('Kept as face ' + n + ': ' + SERVOS.map((s, k) => s + ' ' + head.pose[k]).join(', '));
        });
      }, HOLD_MS);
    });
    ['pointerup', 'pointerleave', 'pointercancel'].forEach((name) => keep.addEventListener(name, end));
    keep.addEventListener('keydown', (e) => {         // keyboard: Enter keeps at once
      if (e.key === 'Enter') storeFace(n, { pose: head.pose.slice() });
    });
  });

  // ------------------------------------------------------- follow, rest, sleep

  function drawTop() {
    ui.follow.setAttribute('aria-pressed', String(head.follow));
    ui.follow.classList.toggle('sees', head.follow && head.sees);
    document.body.classList.toggle('asleep', head.live && !head.awake);
  }

  ui.follow.addEventListener('click', () => {
    if (!head.live) { say('Following needs MaRobo: open this page from the Pi.', true); return; }
    link.send('#FOLLOW ' + (head.follow ? 'OFF' : 'ON'));
  });
  ui.rest.addEventListener('click', () => {
    if (head.live) { link.send('#REST'); return; }
    head.pose = SERVOS.map((s) => limitsOf(s)[1]);
    drawControls();
  });
  ui.sleep.addEventListener('click', () => { if (head.live) link.send('RELAX'); });

  // ----------------------------------------------------- for the adult: limits

  ui.cal.innerHTML = SERVOS.map((s) => `
    <tr data-servo="${s}">
      <td>${s}</td>
      <td><input type="range" min="0" max="180" value="90" aria-label="${s} without limits"> <output>90</output></td>
      <td><input type="number" class="lo" min="0" max="180" aria-label="${s} lowest"> <button type="button" data-take="lo" title="Take the slider value">&larr;</button></td>
      <td><input type="number" class="rest" min="0" max="180" aria-label="${s} rest"> <button type="button" data-take="rest" title="Take the slider value">&larr;</button></td>
      <td><input type="number" class="hi" min="0" max="180" aria-label="${s} highest"> <button type="button" data-take="hi" title="Take the slider value">&larr;</button></td>
      <td><button type="button" class="save">Save</button></td>
      <td><label><input type="checkbox" class="flip"> the other way round</label></td>
    </tr>`).join('');

  function drawCal() {
    [...ui.cal.children].forEach((row) => {
      const name = row.dataset.servo, [lo, rest, hi] = limitsOf(name);
      const set = (cls, v) => { const el = row.querySelector('.' + cls); if (document.activeElement !== el) el.value = v; };
      set('lo', lo); set('rest', rest); set('hi', hi);
      row.querySelector('.flip').checked = !!(head.settings.flip && head.settings.flip[name]);
    });
    ui.turn.value = String(head.settings.follow.turn);
    ui.nod.value = String(head.settings.follow.nod);
  }

  let rawTimer = null;
  ui.cal.addEventListener('input', (e) => {
    if (e.target.type !== 'range') return;
    const row = e.target.closest('tr');
    row.querySelector('output').textContent = e.target.value;
    clearTimeout(rawTimer);
    rawTimer = setTimeout(() => {
      if (head.live) link.send('RAW ' + row.dataset.servo + ' ' + e.target.value);
    }, 150);
  });
  ui.cal.addEventListener('click', (e) => {
    const row = e.target.closest('tr');
    if (!row) return;
    if (e.target.dataset.take) {
      row.querySelector('.' + e.target.dataset.take).value = row.querySelector('input[type="range"]').value;
    } else if (e.target.classList.contains('save')) {
      const v = ['lo', 'rest', 'hi'].map((c) => parseInt(row.querySelector('.' + c).value, 10));
      if (v.some(Number.isNaN) || v[0] < 0 || v[0] > v[1] || v[1] > v[2] || v[2] > 180) {
        say('Limits must be lowest <= rest <= highest, all from 0 to 180.', true);
      } else if (!head.live) {
        say('The limits live in the Uno: open this page from the Pi.', true);
      } else {
        link.send('LIMIT ' + row.dataset.servo + ' ' + v.join(' '));
      }
    }
  });
  function storeSettings(change) {
    Object.assign(head.settings, change);
    drawAll();
    if (!link.bridge) return;
    fetch('api/head/settings', {
      method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(change)
    }).catch(() => say('The Pi did not keep the setting.', true));
  }
  ui.cal.addEventListener('change', (e) => {
    if (!e.target.classList.contains('flip')) return;
    const flip = Object.assign({}, head.settings.flip);
    flip[e.target.closest('tr').dataset.servo] = e.target.checked;
    storeSettings({ flip });
  });
  const followSetting = () => storeSettings({ follow: { turn: parseInt(ui.turn.value, 10), nod: parseInt(ui.nod.value, 10) } });
  ui.turn.addEventListener('change', followSetting);
  ui.nod.addEventListener('change', followSetting);

  // ------------------------------------------------------------------ start

  function drawAll() { drawControls(); drawFaces(); drawTop(); drawCal(); }
  drawAll();
  link.show();

  // The bridge answers bridge.json. Any other web server does not.
  fetch('bridge.json', { cache: 'no-store' })
    .then((r) => (r.ok ? r.json() : null))
    .catch(() => null)
    .then((info) => {
      if (info && info.bridge) {
        link.bridge = true;
        link.show();
        loadState();
        link.open();
      } else {
        say('On screen only: this page moves MaRobo when it is opened from the Pi (marobo.local:8080/head.html).');
      }
    });
})();
