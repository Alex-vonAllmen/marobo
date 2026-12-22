/* MaRobo's drive page, missions 9 to 12.
 *
 * A pad for driving, a stop button, "come to me", and for the adult everything that has to
 * be set once: what the Uno is built into, top speed, distance to a wall, the floor.
 * The page repeats what the pad wants ten times a second. When it stops, for any reason,
 * the Pi stops him half a second later (pi/drive.py), and without the Pi the Uno does
 * (firmware/README.md).
 *
 * MIT licence, written from scratch for this project.
 */
(function () {
  'use strict';

  const EVERY_MS = 100;
  const FULL_MV = 12300, EMPTY_MV = 9900;
  const $ = (id) => document.getElementById(id);
  const ui = {
    link: $('link'), linkText: $('link-text'), status: $('status-text'), statusBar: document.querySelector('.status'),
    pad: $('pad'), knob: $('knob'), stop: $('stop'), come: $('come'), battery: $('battery'), now: $('now'), body: $('body'),
    cap: $('cap'), capNow: $('cap-now'), wall: $('wall'), floor: $('floor'), quarter: $('quarter'), try: $('try')
  };
  const WHY = {
    WALL: 'Something is in front of him. Backwards and turning work.',
    EDGE: 'An edge. Only straight backwards works.',
    SENSOR: 'A distance sensor does not answer, so he does not drive forward.',
    FLOOR: 'The floor was not measured yet: "For adults", then "Measure the floor".',
    BLOCKED: 'A motor is blocked. Let go, look at the tracks, then try again.',
    SILENT: 'The connection was gone for a moment, so he stopped.'
  };
  let state = { body: null, why: 'FREE', wall: -1, floor: -1, battery: 0, safe: null, quarter: 0.9, controller: false };
  let bridge = false, ws = null, wish = null;

  function say(text, warn) {
    ui.status.textContent = text;
    ui.statusBar.classList.toggle('warn', !!warn);
  }
  const live = () => !!ws && ws.readyState === WebSocket.OPEN;
  const drives = () => live() && (state.body === 'BENCH' || state.body === 'ROBOT');
  function send(line) {
    if (live()) { ws.send(line); return true; }
    say('This page works with MaRobo when it is opened from the Pi (marobo.local:8080/drive.html).', true);
    return false;
  }

  // ------------------------------------------------------------------ the pad

  function place(x, y) {
    ui.knob.style.left = (50 + x * 34) + '%';
    ui.knob.style.top = (50 - y * 34) + '%';
  }
  function take(e) {
    const r = ui.pad.getBoundingClientRect();
    let x = (e.clientX - r.left - r.width / 2) / (r.width * 0.34);
    let y = -(e.clientY - r.top - r.height / 2) / (r.height * 0.34);
    const far = Math.hypot(x, y);
    if (far > 1) { x /= far; y /= far; }
    place(x, y);
    wish = far < 0.15 ? [0, 0] : [Math.round(x * 100), Math.round(y * 100)];
  }
  function letGo() {
    if (!wish) return;
    wish = null;
    place(0, 0);
    if (live()) ws.send('#DRIVE');
  }
  ui.pad.addEventListener('pointerdown', (e) => {
    e.preventDefault();
    try { ui.pad.setPointerCapture(e.pointerId); } catch (err) { /* not a real pointer */ }
    if (bridge && live() && !drives()) say('No motors: the Uno is set to the desk rig. See "For adults".', true);
    take(e);
  });
  ui.pad.addEventListener('pointermove', (e) => { if (wish) take(e); });
  ['pointerup', 'pointercancel', 'lostpointercapture'].forEach((n) => ui.pad.addEventListener(n, letGo));
  ui.pad.addEventListener('contextmenu', (e) => e.preventDefault());
  window.addEventListener('blur', letGo);
  document.addEventListener('visibilitychange', () => { if (document.hidden) letGo(); });
  setInterval(() => { if (wish && drives()) ws.send(`#DRIVE ${wish[0]} ${wish[1]}`); }, EVERY_MS);

  ui.stop.addEventListener('click', () => { letGo(); if (send('STOP')) send('#HALT'); });
  ui.come.addEventListener('click', () => send('#COME'));

  // ------------------------------------------------------------------ drawing

  function draw() {
    document.body.dataset.why = state.why;
    document.body.classList.toggle('demo', !drives());
    const share = (state.battery - EMPTY_MV) / (FULL_MV - EMPTY_MV);
    const bars = state.battery > 5000 ? Math.max(1, Math.min(4, Math.ceil(share * 4))) : 0;
    [...ui.battery.children].forEach((b, i) => b.classList.toggle('on', i < bars));
    ui.battery.classList.toggle('low', bars === 1);
    ui.battery.setAttribute('aria-label', bars ? 'Battery ' + bars + ' of 4' : 'Battery not measured');
    const mm = (v) => (v < 0 ? 'no sensor' : v > 2000 ? 'nothing in reach' : v + ' mm');
    ui.now.textContent = `In front: ${mm(state.wall)}   Floor: ${mm(state.floor)}${state.safe && state.safe[2] ? ' (measured ' + state.safe[2] + ' mm)' : ' (not measured yet)'}   ` +
      `Battery: ${state.battery ? (state.battery / 1000).toFixed(1) + ' V' : 'not measured'}   State: ${state.why}`;
    const active = document.activeElement;
    if (state.body && active !== ui.body) ui.body.value = state.body;
    if (state.safe) {
      if (active !== ui.cap) { ui.cap.value = state.safe[0]; ui.capNow.textContent = Math.round(state.safe[0] / 2.55) + ' %'; }
      if (active !== ui.wall) ui.wall.value = state.safe[1];
    }
    if (active !== ui.quarter) ui.quarter.value = state.quarter;
  }

  // ------------------------------------------------------------------ for the adult

  ui.body.addEventListener('change', () => {
    if (ui.body.value === 'BENCH' && !window.confirm('Are both tracks in the air? On the bench he drives without looking.')) { ui.body.value = state.body || 'DESK'; return; }
    if (send('BODY ' + ui.body.value)) ui.body.blur();
  });
  ui.cap.addEventListener('input', () => { ui.capNow.textContent = Math.round(ui.cap.value / 2.55) + ' %'; });
  ui.cap.addEventListener('change', () => { send('CAP ' + ui.cap.value); ui.cap.blur(); });
  ui.wall.addEventListener('change', () => { send('WALL ' + Math.round(ui.wall.value)); ui.wall.blur(); });
  ui.floor.addEventListener('click', () => {
    letGo();
    setTimeout(() => send('FLOOR'), 600);   // he has to stand before he measures
  });
  ui.quarter.addEventListener('change', () => {
    fetch('api/drive/settings', { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ quarter: parseFloat(ui.quarter.value) }) })
      .then((r) => { if (!r.ok) throw new Error(); ui.quarter.blur(); }).catch(() => say('The Pi did not keep that.', true));
  });
  ui.try.addEventListener('click', () => {
    if (!drives()) { say('No motors here.', true); return; }
    fetch('api/programs/run', { method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ scripts: [{ when: 'start', steps: [{ do: 'turn', right: true, dots: 2 }] }] }) }).catch(() => say('The Pi did not answer.', true));
  });

  // ------------------------------------------------------------------ link

  function onLine(line) {
    if (line.startsWith('#DRIVE {')) {
      const before = state.why;
      state = JSON.parse(line.slice(7));
      draw();
      if (state.why !== before) say(WHY[state.why] || 'Drag the knob to drive. Let go to stop.', state.why !== 'FREE');
    } else if (line.startsWith('OK FLOOR ')) say('The floor is ' + line.split(' ')[2] + ' mm away. Kept.');
    else if (line.startsWith('ERR ')) say(line.slice(4), true);
    else if (line.startsWith('#BRIDGE UNO-MISSING')) say('The Pi is reachable, but no Uno is plugged into it.', true);
  }
  function showLink() {
    ui.link.dataset.state = !bridge ? 'none' : live() ? 'ready' : 'lost';
    ui.linkText.textContent = !bridge ? 'On screen only' : live() ? 'Connected' : 'No connection';
    draw();
  }
  function connect() {
    const socket = new WebSocket((location.protocol === 'https:' ? 'wss://' : 'ws://') + location.host + '/ws');
    ws = socket;
    socket.onopen = showLink;
    socket.onmessage = (e) => onLine(String(e.data).trim());
    socket.onclose = () => { if (ws === socket) { ws = null; letGo(); showLink(); say('Lost the connection to the Pi. He stops by himself.', true); setTimeout(connect, 2000); } };
  }
  showLink();
  fetch('bridge.json', { cache: 'no-store' }).then((r) => (r.ok ? r.json() : null)).catch(() => null).then((info) => {
    if (info && info.bridge) { bridge = true; connect(); }
    else say('On screen only: this page drives MaRobo when it is opened from the Pi (marobo.local:8080/drive.html).');
  });
})();
