/* MaRobo's block editor, missions 2 and 5.
 *
 * Picture blocks (start, arm up, arm down, wait, repeat, show a face) for a child who cannot read yet.
 * The program runs here in the page. Each move goes to the Arduino Uno over Web Serial
 * as one text line (UP, DOWN) and the page waits for the Uno's DONE before the next block.
 * Protocol: firmware/README.md. Without a connection the arm on screen moves instead.
 *
 * Served by the bridge on the Pi (pi/bridge.py), the page sends the same lines over a
 * WebSocket instead, and the Uno is plugged into the Pi. See the link section below.
 *
 * The face block (mission 5) plays one of her three faces. They are made on head.html and kept
 * on the Pi, so the block sends "#FACE 2" to the bridge, which sends the pose to the Uno, and
 * waits for the Uno's DONE POSE. Without the bridge the block only waits a moment.
 *
 * MIT licence, written from scratch for this project. Blockly is Apache-2.0, see
 * assets/vendor/blockly/LICENSE.
 */
(function () {
  'use strict';

  // ------------------------------------------------------------------ settings

  const BAUD = 115200;
  const STORAGE_KEY = 'marobo-blocks-v1';
  const MOVE_TIMEOUT_MS = 4000;     // a move that takes longer than this is an error
  const FACE_TIMEOUT_MS = 6000;     // a slow face on a head that has to wake up first
  const READY_TIMEOUT_MS = 3500;    // Uno boot after the port opens (it resets)
  // Same values as the Uno sketch. The on-screen arm uses them when no Uno is connected.
  const SIM = { up: 115, down: 165, start: 165, degPerSec: 250 };
  // The arm on screen, matched to the calibration on the desk stand (9 Dec 2026):
  // at the rest angle the arm sits a little below horizontal, about 10 degrees above
  // the point where the hand touches the desk. A higher servo angle lowers the arm.
  const SCREEN = { restAngle: 165, restTilt: 5, higherLowers: true };

  // Arduino Uno Rev3 and the usual clones (CH340, FTDI, Arduino.org)
  const USB_FILTERS = [
    { usbVendorId: 0x2341 }, { usbVendorId: 0x2A03 },
    { usbVendorId: 0x1A86 }, { usbVendorId: 0x0403 }
  ];

  const C = {
    pine: '#1F3A2E', ocean: '#3E6680', snow: '#F6F4EE', ink: '#0E1714',
    mist: '#C9CFCB', sun: '#FEC600', pink: '#F5547C'
  };

  // -------------------------------------------------------------------- icons

  const svgUri = (w, h, body) =>
    'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(
      `<svg xmlns="http://www.w3.org/2000/svg" width="${w}" height="${h}" viewBox="0 0 ${w} ${h}">${body}</svg>`);

  const ICON = {
    start: svgUri(56, 56,
      `<circle cx="28" cy="28" r="24" fill="${C.snow}"/>` +
      `<path d="M21 15 L42 28 L21 41 Z" fill="${C.ink}"/>`),

    armUp: svgUri(72, 64,
      `<g fill="none" stroke="${C.ink}" stroke-linecap="round" stroke-linejoin="round">` +
      `<path d="M16 48 L38 18" stroke-width="10"/>` +
      `<path d="M38 18 l-2 -10 M38 18 l9 -6 M38 18 l10 2" stroke-width="4"/>` +
      `<path d="M60 52 V14 M51 23 L60 14 L69 23" stroke-width="5"/></g>` +
      `<circle cx="16" cy="48" r="8" fill="${C.snow}" stroke="${C.ink}" stroke-width="3"/>`),

    armDown: svgUri(72, 64,
      `<g fill="none" stroke="${C.ink}" stroke-linecap="round" stroke-linejoin="round">` +
      `<path d="M16 16 L38 46" stroke-width="10"/>` +
      `<path d="M38 46 l-2 10 M38 46 l9 6 M38 46 l10 -2" stroke-width="4"/>` +
      `<path d="M60 12 V50 M51 41 L60 50 L69 41" stroke-width="5"/></g>` +
      `<circle cx="16" cy="16" r="8" fill="${C.snow}" stroke="${C.ink}" stroke-width="3"/>`),

    wait: svgUri(48, 56,
      `<g fill="none" stroke="${C.snow}" stroke-width="4" stroke-linecap="round" stroke-linejoin="round">` +
      `<path d="M10 6 H38 M10 50 H38"/>` +
      `<path d="M14 6 C14 20 34 20 34 28 C34 36 14 36 14 50"/>` +
      `<path d="M34 6 C34 20 14 20 14 28 C14 36 34 36 34 50"/></g>` +
      `<path d="M17 47 Q24 38 31 47 Z" fill="${C.sun}"/>`),

    repeat: svgUri(56, 56,
      `<g fill="none" stroke="${C.snow}" stroke-width="5" stroke-linecap="round" stroke-linejoin="round">` +
      `<path d="M46 30 A18 18 0 1 1 36 13"/>` +
      `<path d="M28 6 L38 13 L29 21"/></g>`)
  };

  // One of her three faces, in the colour of its place on the head page.
  function faceIcon(colour, line) {
    return {
      src: svgUri(56, 56,
        `<circle cx="28" cy="28" r="24" fill="${colour}" stroke="${C.ink}" stroke-width="4"/>` +
        `<circle cx="20" cy="23" r="3.5" fill="${line}"/><circle cx="36" cy="23" r="3.5" fill="${line}"/>` +
        `<path d="M18 33 C23 40 33 40 38 33" fill="none" stroke="${line}" stroke-width="4" stroke-linecap="round"/>`),
      width: 56, height: 56
    };
  }
  const FACES = [
    Object.assign(faceIcon(C.pink, C.ink), { alt: 'face 1, pink' }),
    Object.assign(faceIcon(C.sun, C.ink), { alt: 'face 2, yellow' }),
    Object.assign(faceIcon(C.ocean, C.snow), { alt: 'face 3, blue' })
  ];

  // A row of yellow dots: how many times, or how long.
  function dots(n, size) {
    const r = size / 2, gap = 6, pad = 3;
    const w = n * size + (n - 1) * gap + pad * 2, h = size + pad * 2;
    let body = '';
    for (let i = 0; i < n; i++) {
      body += `<circle cx="${pad + r + i * (size + gap)}" cy="${pad + r}" r="${r - 1}" ` +
              `fill="${C.sun}" stroke="${C.ink}" stroke-width="2"/>`;
    }
    return { src: svgUri(w, h, body), width: w, height: h, alt: String(n) };
  }

  const FOREVER = {
    src: svgUri(64, 32,
      `<path d="M14 16 C14 6 26 6 32 16 C38 26 50 26 50 16 C50 6 38 6 32 16 C26 26 14 26 14 16 Z" ` +
      `fill="none" stroke="${C.sun}" stroke-width="6" stroke-linejoin="round"/>` +
      `<path d="M14 16 C14 6 26 6 32 16 C38 26 50 26 50 16 C50 6 38 6 32 16 C26 26 14 26 14 16 Z" ` +
      `fill="none" stroke="${C.ink}" stroke-width="1.5" stroke-linejoin="round"/>`),
    width: 64, height: 32, alt: 'forever'
  };

  // ------------------------------------------------------------------- blocks

  const img = (src, w, h, alt) => ({ type: 'field_image', src, width: w, height: h, alt });

  Blockly.defineBlocksWithJsonArray([
    {
      type: 'marobo_start',
      message0: '%1',
      args0: [img(ICON.start, 56, 56, 'start')],
      nextStatement: null,
      style: 'start_blocks',
      tooltip: 'Start: MaRobo does the blocks underneath, top to bottom'
    },
    {
      type: 'marobo_arm_up',
      message0: '%1',
      args0: [img(ICON.armUp, 72, 64, 'arm up')],
      previousStatement: null,
      nextStatement: null,
      style: 'arm_blocks',
      tooltip: 'Arm up'
    },
    {
      type: 'marobo_arm_down',
      message0: '%1',
      args0: [img(ICON.armDown, 72, 64, 'arm down')],
      previousStatement: null,
      nextStatement: null,
      style: 'arm_blocks',
      tooltip: 'Arm down'
    },
    {
      type: 'marobo_wait',
      message0: '%1 %2',
      args0: [
        img(ICON.wait, 48, 56, 'wait'),
        { type: 'field_dropdown', name: 'TIME', options: [
          [dots(1, 22), '500'], [dots(2, 22), '1000'], [dots(3, 22), '2000']
        ] }
      ],
      previousStatement: null,
      nextStatement: null,
      style: 'wait_blocks',
      tooltip: 'Wait: one dot short, three dots long'
    },
    {
      type: 'marobo_repeat',
      message0: '%1 %2',
      args0: [
        img(ICON.repeat, 56, 56, 'repeat'),
        { type: 'field_dropdown', name: 'TIMES', options: [
          [dots(2, 22), '2'], [dots(3, 22), '3'], [dots(5, 22), '5'], [FOREVER, 'forever']
        ] }
      ],
      message1: '%1',
      args1: [{ type: 'input_statement', name: 'DO' }],
      previousStatement: null,
      nextStatement: null,
      style: 'loop_blocks',
      tooltip: 'Repeat the blocks inside'
    },
    {
      type: 'marobo_face',
      message0: '%1',
      args0: [
        { type: 'field_dropdown', name: 'FACE', options: [[FACES[0], '1'], [FACES[1], '2'], [FACES[2], '3']] }
      ],
      previousStatement: null,
      nextStatement: null,
      style: 'face_blocks',
      tooltip: 'Show one of her faces. She makes them on the head page'
    }
  ]);

  const theme = Blockly.Theme.defineTheme('marobo', {
    base: Blockly.Themes.Classic,
    blockStyles: {
      start_blocks: { colourPrimary: C.pink, colourSecondary: '#F98AA6', colourTertiary: '#B8284F', hat: 'cap' },
      arm_blocks:   { colourPrimary: C.sun,  colourSecondary: '#FFDB5C', colourTertiary: '#B88F00' },
      wait_blocks:  { colourPrimary: C.ocean, colourSecondary: '#6F93AA', colourTertiary: '#2B4A5E' },
      loop_blocks:  { colourPrimary: C.pine, colourSecondary: '#4B6A5C', colourTertiary: '#0E1F17' },
      face_blocks:  { colourPrimary: '#8A938E', colourSecondary: '#B3BAB6', colourTertiary: '#5E6762' }
    },
    componentStyles: {
      workspaceBackgroundColour: C.snow,
      flyoutBackgroundColour: '#EFEDE6',
      flyoutOpacity: 1,
      scrollbarColour: C.mist,
      scrollbarOpacity: 0.8,
      insertionMarkerColour: C.ink,
      insertionMarkerOpacity: 0.25,
      cursorColour: C.ocean
    },
    fontStyle: { family: 'Geist, sans-serif', weight: '600', size: 14 },
    startHats: true
  });

  const toolbox = {
    kind: 'flyoutToolbox',
    contents: [
      { kind: 'block', type: 'marobo_arm_up' },
      { kind: 'block', type: 'marobo_arm_down' },
      { kind: 'block', type: 'marobo_face' },
      { kind: 'block', type: 'marobo_wait' },
      { kind: 'block', type: 'marobo_repeat' }
    ]
  };

  const workspace = Blockly.inject('workspace', {
    toolbox,
    theme,
    renderer: 'zelos',
    media: 'assets/vendor/blockly/media/',
    trashcan: true,
    sounds: true,
    move: { scrollbars: true, drag: true, wheel: true },
    zoom: { controls: true, wheel: false, startScale: 1.2, maxScale: 2, minScale: 0.6, scaleSpeed: 1.15 }
  });

  workspace.addChangeListener(Blockly.Events.disableOrphans);

  // ---------------------------------------------------------- start block, saving

  function startBlock() {
    return workspace.getBlocksByType('marobo_start', false)[0] || null;
  }

  function ensureStart() {
    let s = startBlock();
    if (!s) {
      s = workspace.newBlock('marobo_start');
      s.initSvg();
      s.render();
      s.moveBy(40, 40);
    }
    s.setDeletable(false);
    return s;
  }

  function load() {
    let saved = null;
    try {
      // The robot was called Oscar until 10 Dec 2026. Carry a program saved under the
      // old key over once, with the block types renamed.
      const old = localStorage.getItem('oscar-blocks-v1');
      if (old && !localStorage.getItem(STORAGE_KEY)) {
        localStorage.setItem(STORAGE_KEY, old.replace(/"oscar_/g, '"marobo_'));
        localStorage.removeItem('oscar-blocks-v1');
      }
    } catch (e) { /* storage blocked: start empty */ }
    try { saved = JSON.parse(localStorage.getItem(STORAGE_KEY)); } catch (e) { saved = null; }
    if (saved) {
      try { Blockly.serialization.workspaces.load(saved, workspace); } catch (e) { workspace.clear(); }
    }
    ensureStart();
  }

  let saveTimer = null;
  workspace.addChangeListener((e) => {
    if (e.isUiEvent) return;
    clearTimeout(saveTimer);
    saveTimer = setTimeout(() => {
      try {
        localStorage.setItem(STORAGE_KEY, JSON.stringify(Blockly.serialization.workspaces.save(workspace)));
      } catch (err) { /* storage unavailable: the program just isn't kept */ }
    }, 400);
  });

  load();

  // ---------------------------------------------------------------- page bits

  const $ = (id) => document.getElementById(id);
  const ui = {
    play: $('play'), stop: $('stop'), connect: $('connect'), linkText: $('link-text'),
    status: $('status-text'), statusBar: document.querySelector('.status'),
    arm: $('arm'), panel: document.querySelector('.marobo'), modeNote: $('mode-note')
  };

  function say(text, warn) {
    ui.status.textContent = text;
    ui.statusBar.classList.toggle('warn', !!warn);
  }

  // --------------------------------------------------------- arm on the screen

  const screenArm = {
    angle: SIM.start,
    target: SIM.start,
    raf: 0,
    last: 0,
    waiters: [],

    draw() {
      const rot = SCREEN.restTilt + (this.angle - SCREEN.restAngle) * (SCREEN.higherLowers ? 1 : -1);
      ui.arm.setAttribute('transform', `rotate(${rot.toFixed(1)} 87 140)`);
    },

    // Animate towards a target at the Uno's speed. Resolves on arrival.
    moveTo(deg) {
      this.target = deg;
      if (!this.raf) {
        this.last = performance.now();
        this.raf = requestAnimationFrame((t) => this.step(t));
      }
      return new Promise((resolve) => this.waiters.push(resolve));
    },

    step(t) {
      const dt = (t - this.last) / 1000;
      this.last = t;
      const max = SIM.degPerSec * dt;
      const d = this.target - this.angle;
      this.angle += Math.abs(d) <= max ? d : Math.sign(d) * max;
      this.draw();
      if (this.angle === this.target) {
        this.raf = 0;
        const w = this.waiters; this.waiters = [];
        w.forEach((r) => r());
      } else {
        this.raf = requestAnimationFrame((tt) => this.step(tt));
      }
    },

    // Jump without animation (used when the Uno reports where it is).
    set(deg) { this.angle = this.target = deg; this.draw(); }
  };
  screenArm.draw();

  // ------------------------------------------------------------------- link
  //
  // Two ways to reach the Uno, same protocol:
  //   serial  Web Serial in Chrome or Edge, Uno plugged into this computer.
  //   bridge  The page comes from the Pi (pi/bridge.py), Uno plugged into the Pi.
  //           One WebSocket message per line. Lines starting with #BRIDGE come
  //           from the bridge itself, all others from the Uno.

  const hasSerial = 'serial' in navigator;

  const link = {
    mode: 'serial',          // serial | bridge
    port: null,
    reader: null,
    writer: null,
    readClosed: null,
    ws: null,
    wsTimer: null,
    state: 'none',          // none | busy | ready | lost
    buffer: '',
    waiters: [],            // { match, resolve, reject, timer }
    onEvent: null,          // unprompted lines: READY, MODE KNOB, LOST

    setState(s, text) {
      this.state = s;
      ui.connect.dataset.state = s;
      ui.linkText.textContent = text;
      ui.panel.classList.toggle('live', s === 'ready');
      ui.modeNote.textContent = s === 'ready'
        ? (this.mode === 'bridge' ? 'MaRobo is connected through the Pi' : 'MaRobo is connected')
        : 'On screen only';
    },

    // ---- Web Serial

    async open(port) {
      if (this.port) await this.close();
      this.setState('busy', 'Connecting');
      try {
        await port.open({ baudRate: BAUD });
      } catch (e) {
        this.setState('lost', 'Connect');
        say('Could not open the port. Is the Arduino IDE Serial Monitor still open? Close it and try again.', true);
        return false;
      }
      this.port = port;
      const decoder = new TextDecoderStream();
      this.readClosed = port.readable.pipeTo(decoder.writable).catch(() => {});
      this.reader = decoder.readable.getReader();
      this.writer = port.writable.getWriter();
      this.buffer = '';
      this.readLoop();

      // The Uno resets when the port opens and says READY. If it did not reset, PING it.
      try {
        await this.expect(/^READY /, READY_TIMEOUT_MS);
      } catch (e) {
        try {
          await this.send('PING', /^PONG /, 1500);
        } catch (e2) {
          await this.close();
          this.setState('lost', 'Connect');
          say('The port opened, but MaRobo did not answer. Is the marobo-uno sketch flashed?', true);
          return false;
        }
      }
      this.setState('ready', 'Connected');
      say('MaRobo is connected. Press play.');
      return true;
    },

    async close() {
      const port = this.port;
      this.port = null;
      this.failAll('closed');
      try { if (this.reader) await this.reader.cancel(); } catch (e) { /* already gone */ }
      try { if (this.readClosed) await this.readClosed; } catch (e) { /* ignore */ }
      try { if (this.writer) this.writer.releaseLock(); } catch (e) { /* ignore */ }
      this.reader = this.writer = this.readClosed = null;
      try { if (port) await port.close(); } catch (e) { /* unplugged */ }
    },

    async readLoop() {
      const reader = this.reader;
      try {
        for (;;) {
          const { value, done } = await reader.read();
          if (done) break;
          this.buffer += value;
          let i;
          while ((i = this.buffer.indexOf('\n')) >= 0) {
            const line = this.buffer.slice(0, i).replace(/\r$/, '').trim();
            this.buffer = this.buffer.slice(i + 1);
            if (line) this.handleLine(line);
          }
        }
      } catch (e) {
        // The device went away while reading.
      }
      if (this.reader === reader && this.port) {
        await this.close();
        this.setState('lost', 'Connect');
        say('Lost the connection to MaRobo. Check the USB cable, then press connect.', true);
        if (this.onEvent) this.onEvent('LOST');
      }
    },

    // ---- bridge on the Pi

    openBridge() {
      clearTimeout(this.wsTimer);
      if (this.ws) { try { this.ws.close(); } catch (e) { /* ignore */ } }
      this.setState('busy', 'Connecting');
      const ws = new WebSocket((location.protocol === 'https:' ? 'wss://' : 'ws://') + location.host + '/ws');
      this.ws = ws;
      ws.onmessage = (e) => {
        const line = String(e.data).trim();
        if (!line) return;
        if (line.startsWith('#BRIDGE')) this.bridgeLine(line);
        else if (!line.startsWith('#')) this.handleLine(line);   // #HEAD lines are for the head page
      };
      ws.onclose = () => {
        if (this.ws !== ws) return;
        this.ws = null;
        this.failAll('closed');
        const was = this.state;
        this.setState('lost', 'Reconnect');
        if (was === 'ready') {
          say('Lost the connection to the Pi. Trying again.', true);
          if (this.onEvent) this.onEvent('LOST');
        }
        this.wsTimer = setTimeout(() => this.openBridge(), 3000);
      };
    },

    async bridgeLine(line) {
      console.log('[marobo] bridge:', line);
      if (line.startsWith('#BRIDGE UNO-READY')) {
        // The bridge holds the port open, so the Uno does not reset for us. Ask it.
        try {
          await this.send('PING', /^PONG /, 2500);
          this.setState('ready', 'Connected');
          say('MaRobo is connected through the Pi. Press play.');
        } catch (e) {
          this.setState('lost', 'Reconnect');
          say('The Pi sees the Uno, but the Uno does not answer. Is the marobo-uno sketch flashed?', true);
        }
      } else if (line.startsWith('#BRIDGE UNO-MISSING')) {
        const was = this.state;
        this.failAll('closed');
        this.setState('lost', 'No Uno');
        say('The Pi is reachable, but no Uno is plugged into it.', true);
        if (was === 'ready' && this.onEvent) this.onEvent('LOST');
      }
    },

    // ---- common

    handleLine(line) {
      console.log('[marobo] <', line);
      const w = this.waiters.find((x) => x.match.test(line));
      if (w) {
        this.waiters.splice(this.waiters.indexOf(w), 1);
        clearTimeout(w.timer);
        w.resolve(line);
        return;
      }
      if (line.startsWith('ERR')) {
        this.failAll(line);
        return;
      }
      if (this.onEvent && (line.startsWith('READY') || line === 'MODE KNOB')) this.onEvent(line);
    },

    expect(match, timeout) {
      return new Promise((resolve, reject) => {
        const w = { match, resolve, reject };
        w.timer = setTimeout(() => {
          const i = this.waiters.indexOf(w);
          if (i >= 0) this.waiters.splice(i, 1);
          reject(new Error('timeout'));
        }, timeout);
        this.waiters.push(w);
      });
    },

    failAll(reason) {
      const ws = this.waiters; this.waiters = [];
      ws.forEach((w) => { clearTimeout(w.timer); w.reject(new Error(reason)); });
    },

    // Send one line, resolve with the first reply that matches.
    async send(cmd, match, timeout) {
      const p = this.expect(match, timeout);
      console.log('[marobo] >', cmd);
      try {
        if (this.mode === 'bridge') {
          if (!this.ws || this.ws.readyState !== WebSocket.OPEN) throw new Error('not connected');
          this.ws.send(cmd);
        } else {
          if (!this.writer) throw new Error('not connected');
          await this.writer.write(new TextEncoder().encode(cmd + '\n'));
        }
      } catch (e) {
        this.failAll(e.message);
        throw e;
      }
      return p;
    },

    get ready() { return this.state === 'ready'; }
  };

  function setupSerial() {
    if (!hasSerial) {
      ui.connect.disabled = true;
      link.setState('none', 'Chrome or Edge only');
      say('This browser cannot talk to MaRobo. Open the page in Chrome or Edge, or from the Pi. The arm on screen still works.', true);
      return;
    }
    link.setState('none', 'Connect');

    ui.connect.addEventListener('click', async () => {
      if (link.state === 'busy') return;
      let port;
      try {
        port = await navigator.serial.requestPort({ filters: USB_FILTERS });
      } catch (e) {
        return; // the chooser was closed
      }
      await link.open(port);
    });

    navigator.serial.addEventListener('disconnect', (e) => {
      if (e.target === link.port || e.port === link.port) {
        link.close().then(() => {
          link.setState('lost', 'Connect');
          say('MaRobo was unplugged.', true);
          if (link.onEvent) link.onEvent('LOST');
        });
      }
    });

    // Reconnect without the chooser to a board this page was allowed before.
    navigator.serial.addEventListener('connect', async (e) => {
      if (!link.port) await link.open(e.target || e.port);
    });
    navigator.serial.getPorts().then((ports) => {
      if (ports.length === 1 && !link.port) link.open(ports[0]);
    });
  }

  function setupBridge() {
    link.mode = 'bridge';
    ui.connect.disabled = false;
    ui.connect.title = 'Reconnect to the Pi';
    ui.connect.addEventListener('click', () => link.openBridge());
    link.openBridge();
  }

  // The bridge answers bridge.json. A plain web server (the Mac) does not.
  fetch('bridge.json', { cache: 'no-store' })
    .then((r) => (r.ok ? r.json() : null))
    .catch(() => null)
    .then((info) => { if (info && info.bridge) setupBridge(); else setupSerial(); });

  // -------------------------------------------------------------------- runner

  class Stopped extends Error {}

  let run = null; // { stopped, stopReason, wake }

  function moveArm(cmd) {
    const deg = cmd === 'UP' ? SIM.up : SIM.down;
    if (!link.ready) return screenArm.moveTo(deg);
    // Both waiters exist before any reply is read: OK and DONE can arrive in one chunk.
    const ok = link.send(cmd, /^OK ARM /, 1500);
    const arrive = link.expect(/^DONE \d/, MOVE_TIMEOUT_MS);   // the head says DONE POSE, DONE HEAD 90
    arrive.catch(() => {}); // reported through ok, or below
    return ok.then((line) => {
      const target = parseInt(line.split(' ')[2], 10);
      if (!Number.isNaN(target)) screenArm.moveTo(target);
      return arrive;
    }).then((done) => {
      const at = parseInt(done.split(' ')[1], 10);
      if (!Number.isNaN(at)) screenArm.set(at);
    });
  }

  // Her faces are kept on the Pi. Without the bridge there is nothing to show.
  function showFace(n) {
    if (!link.ready || link.mode !== 'bridge') return pause(900);
    const ok = link.send('#FACE ' + n, /^OK POSE /, 1500);
    const arrive = link.expect(/^DONE POSE/, FACE_TIMEOUT_MS);
    arrive.catch(() => {});
    return ok.then(() => arrive);
  }

  function pause(ms) {
    return new Promise((resolve, reject) => {
      const t = setTimeout(() => { run.wake = null; resolve(); }, ms);
      run.wake = () => { clearTimeout(t); reject(new Stopped()); };
    });
  }

  function check() { if (run.stopped) throw new Stopped(); }

  async function doChain(block) {
    while (block) {
      check();
      if (block.isEnabled()) await doBlock(block);
      block = block.getNextBlock();
    }
  }

  async function doBlock(block) {
    workspace.highlightBlock(block.id);
    switch (block.type) {
      case 'marobo_arm_up':
        await moveArm('UP');
        break;
      case 'marobo_arm_down':
        await moveArm('DOWN');
        break;
      case 'marobo_face':
        await showFace(block.getFieldValue('FACE'));
        break;
      case 'marobo_wait':
        await pause(parseInt(block.getFieldValue('TIME'), 10));
        break;
      case 'marobo_repeat': {
        const times = block.getFieldValue('TIMES');
        const body = block.getInputTargetBlock('DO');
        const n = times === 'forever' ? Infinity : parseInt(times, 10);
        for (let i = 0; i < n; i++) {
          check();
          await doChain(body);
          workspace.highlightBlock(block.id);
          await pause(30); // keeps an empty forever loop from freezing the page
        }
        break;
      }
      default:
        break;
    }
  }

  function stopRun(reason) {
    if (!run) return;
    run.stopped = true;
    run.stopReason = reason || null;
    if (run.wake) run.wake();
    link.failAll('stopped');
  }

  link.onEvent = (what) => {
    if (!run) {
      if (what.startsWith('READY') && link.ready) say('MaRobo restarted. If that happens while the arm moves, the servo needs its own 5 V supply.', true);
      return;
    }
    if (what === 'MODE KNOB') stopRun('The knob took over.');
    else if (what.startsWith('READY')) stopRun('MaRobo restarted while moving. The servo probably needs its own 5 V supply (see firmware/README.md).');
    else if (what === 'LOST') stopRun('Lost the connection.');
  };

  async function play() {
    if (run) return;
    const start = ensureStart();
    run = { stopped: false, stopReason: null, wake: null };
    ui.play.classList.add('running');
    ui.play.disabled = true;
    ui.stop.disabled = false;
    say(link.ready ? 'MaRobo is moving.' : 'Moving the arm on screen. Connect MaRobo to move the real one.');

    let error = null;
    try {
      await doChain(start.getNextBlock());
    } catch (e) {
      if (!(e instanceof Stopped) && !run.stopped) error = e;
    }

    const reason = run.stopReason;
    workspace.highlightBlock(null);
    run = null;
    ui.play.classList.remove('running');
    ui.play.disabled = false;
    ui.stop.disabled = true;

    if (reason) say(reason, true);
    else if (error && /^ERR face/.test(error.message)) say('That face is empty. Open the head page, make a pose and keep it first.', true);
    else if (error) say(`Stopped: ${error.message}. MaRobo did not answer in time.`, true);
    else say(link.ready ? 'Done. Press play again.' : 'Done on screen.');
  }

  ui.play.addEventListener('click', play);
  ui.stop.addEventListener('click', () => stopRun('Stopped.'));

  // Space bar runs and stops, for the adult at the keyboard.
  document.addEventListener('keydown', (e) => {
    if (e.code !== 'Space' || e.target.closest('input, textarea')) return;
    e.preventDefault();
    if (run) stopRun('Stopped.'); else play();
  });
})();
