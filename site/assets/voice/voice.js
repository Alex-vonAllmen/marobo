/* MaRobo's voice page, missions 6 and 13.
 *
 * One big button: held, MaRobo listens. Let go, he thinks and answers. Next to it her six
 * sounds: tap to play, hold the red dot to record. No text she has to read.
 *
 * Works when the bridge on the Pi serves the page (pi/bridge.py):
 *   talking      #TALK ON | OFF             pi/voice.py
 *   sounds       #SOUND n, #REC n ON | OFF  pi/sound.py
 *   state        "#VOICE {...}" and "#SOUND {...}" whenever something changed
 * The recording runs through the robot's microphone, not the computer's.
 *
 * MIT licence, written from scratch for this project.
 */
(function () {
  'use strict';

  const ICONS = ['laugh', 'horn', 'bell', 'song', 'animal', 'star', 'heart', 'bolt'];
  const $ = (id) => document.getElementById(id);
  const ui = {
    link: $('link'), linkText: $('link-text'), status: $('status-text'), statusBar: document.querySelector('.status'),
    talk: $('talk'), talkUse: $('talk-use'), sounds: $('sounds'), checks: $('checks'), volume: $('volume'),
    ask: $('ask'), askText: $('ask-text'), said: $('said')
  };
  let voice = { phase: 'idle', brain: null, note: '', voice: false };
  let sound = { speaker: false, mic: false, volume: 0.6, recording: 0,
    sounds: ICONS.slice(0, 6).map((icon) => ({ name: '', icon, there: false })) };
  let bridge = false, uno = false, ws = null, timer = null;

  function say(text, warn) {
    ui.status.textContent = text;
    ui.statusBar.classList.toggle('warn', !!warn);
  }
  const svg = (id) => `<svg aria-hidden="true"><use href="#${id}"/></svg>`;

  // ------------------------------------------------------------------ link

  function open() {
    clearTimeout(timer);
    const socket = new WebSocket((location.protocol === 'https:' ? 'wss://' : 'ws://') + location.host + '/ws');
    ws = socket;
    socket.onopen = () => { showLink(); say('Hold the big button and speak. Hold a red dot to record a sound.'); };
    socket.onmessage = (e) => onLine(String(e.data).trim());
    socket.onclose = () => {
      if (ws !== socket) return;
      ws = null;
      showLink();
      say('Lost the connection to the Pi. Trying again.', true);
      timer = setTimeout(open, 3000);
    };
  }
  const live = () => !!ws && ws.readyState === WebSocket.OPEN;
  function send(line) {
    if (live()) { ws.send(line); return true; }
    say('This page works with MaRobo when it is opened from the Pi (marobo.local:8080/voice.html).', true);
    return false;
  }
  function showLink() {
    ui.link.dataset.state = !bridge ? 'none' : live() ? 'ready' : 'lost';
    ui.linkText.textContent = !bridge ? 'On screen only' : live() ? 'Connected' : 'No connection';
    document.body.classList.toggle('demo', !live());
  }
  function onLine(line) {
    if (line.startsWith('#VOICE ')) { voice = JSON.parse(line.slice(7)); draw(); }
    else if (line.startsWith('#SOUND ')) { sound = Object.assign(sound, JSON.parse(line.slice(7))); draw(); }
    else if (line.startsWith('#BRIDGE UNO-READY')) uno = true, draw();
    else if (line.startsWith('#BRIDGE UNO-MISSING')) uno = false, draw();
    else if (line === 'ERR no microphone') say('MaRobo has no microphone. Is the mute switch on?', true);
    else if (line === 'ERR nothing to hear') say('Nothing to hear. The old sound stays.', true);
    else if (/^ERR sound \d is empty/.test(line)) say('No sound there yet. Hold the red dot to record one.', true);
  }

  // ------------------------------------------------------------------ hold buttons

  // Calls down() when a button is pressed and up() exactly once when it is let go, wherever that is.
  function hold(el, down, up) {
    let held = false;
    const end = () => { if (held) { held = false; up(); } };
    el.addEventListener('pointerdown', (e) => {
      if (e.button) return;
      e.preventDefault();
      try { el.setPointerCapture(e.pointerId); } catch (err) { /* not a real pointer */ }
      held = down() !== false;
    });
    ['pointerup', 'pointercancel', 'lostpointercapture'].forEach((n) => el.addEventListener(n, end));
    el.addEventListener('keydown', (e) => {
      if ((e.key === ' ' || e.key === 'Enter') && !e.repeat && !held) { e.preventDefault(); held = down() !== false; }
    });
    el.addEventListener('keyup', (e) => { if (e.key === ' ' || e.key === 'Enter') { e.preventDefault(); end(); } });
    el.addEventListener('blur', end);
    el.addEventListener('contextmenu', (e) => e.preventDefault());
    window.addEventListener('pagehide', end);
  }

  hold(ui.talk, () => send('#TALK ON'), () => send('#TALK OFF'));

  // ------------------------------------------------------------------ her sounds

  ui.sounds.innerHTML = [1, 2, 3, 4, 5, 6].map((n) => `
    <div class="sound empty">
      <button class="play" type="button" aria-label="Play sound ${n}">${svg('s-star')}</button>
      <input type="text" maxlength="24" placeholder="name" aria-label="Name of sound ${n}" autocomplete="off" spellcheck="false">
      <div class="tools">
        <button class="small rec" type="button" aria-label="Hold to record sound ${n}"><i></i></button>
        <button class="small pick" type="button" aria-label="Another picture for sound ${n}">${svg('s-star')}</button>
      </div>
    </div>`).join('');
  const cards = [...ui.sounds.children];

  function store(n, change) {
    Object.assign(sound.sounds[n - 1], change);
    draw();
    if (!bridge) return;
    fetch('api/sound/' + n, { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(change) })
      .then((r) => { if (!r.ok) throw new Error(); })
      .catch(() => say('The Pi did not keep that.', true));
  }
  cards.forEach((el, i) => {
    const n = i + 1;
    el.querySelector('.play').addEventListener('click', () => send('#SOUND ' + n));
    el.querySelector('.pick').addEventListener('click', () =>
      store(n, { icon: ICONS[(ICONS.indexOf(sound.sounds[i].icon) + 1) % ICONS.length] }));
    el.querySelector('input').addEventListener('change', (e) => store(n, { name: e.target.value.trim() }));
    hold(el.querySelector('.rec'), () => send(`#REC ${n} ON`), () => send(`#REC ${n} OFF`));
  });

  // ------------------------------------------------------------------ drawing

  function draw() {
    document.body.dataset.phase = voice.phase;
    document.body.classList.toggle('mute', live() && !sound.mic);
    ui.talkUse.setAttribute('href', '#p-' + voice.phase);
    cards.forEach((el, i) => {
      const s = sound.sounds[i];
      el.classList.toggle('empty', !s.there);
      el.classList.toggle('recording', sound.recording === i + 1);
      el.querySelectorAll('use').forEach((u) => u.setAttribute('href', '#s-' + s.icon));
      const input = el.querySelector('input');
      if (document.activeElement !== input) input.value = s.name;
    });
    if (document.activeElement !== ui.volume) ui.volume.value = sound.volume;
    const checks = [
      [uno, 'Uno connected', 'No Uno. He can talk but not move'],
      [sound.speaker, 'Speaker found', 'No speaker found. Wiring and set-up: pi/README.md'],
      [sound.mic, 'Microphone found', 'No microphone found, or its mute switch is on'],
      [voice.voice, 'Voice installed', 'No voice yet: run pi/install-voice.sh on the Pi'],
      [voice.brain, 'The brain on the Mac mini answers', 'No brain: ' + (voice.note || 'not asked yet')]
    ];
    ui.checks.replaceChildren(...checks.map(([ok, yes, no]) => {
      const li = document.createElement('li');
      li.className = ok ? 'ok' : '';
      li.textContent = ok ? yes : no;
      return li;
    }));
  }

  // ------------------------------------------------------------------ for the adult

  ui.volume.addEventListener('change', () => {
    if (!bridge) return;
    fetch('api/sound/settings', { method: 'PUT', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ volume: parseFloat(ui.volume.value) }) }).catch(() => say('The Pi did not keep that.', true));
  });
  ui.ask.addEventListener('submit', (e) => {
    e.preventDefault();
    const text = ui.askText.value.trim();
    if (!text || !bridge) return;
    const start = performance.now();
    ui.said.hidden = false;
    ui.said.textContent = 'Thinking.';
    fetch('api/voice/ask', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ text }) })
      .then((r) => r.json())
      .then((a) => {
        ui.said.textContent = a.fehler ? 'No answer: ' + a.fehler
          : `${a.antwort || '(he says nothing)'}\nDoes: ${(a.aktionen || []).join(', ') || 'nothing'}\nThinking: ${((a.ms && a.ms.denken) || 0) / 1000} s, with speaking ${Math.round((performance.now() - start) / 100) / 10} s`;
        ui.askText.select();
      })
      .catch(() => { ui.said.textContent = 'The Pi did not answer.'; });
  });

  // ------------------------------------------------------------------ start

  draw();
  showLink();
  fetch('bridge.json', { cache: 'no-store' }).then((r) => (r.ok ? r.json() : null)).catch(() => null).then((info) => {
    if (info && info.bridge) { bridge = true; open(); }
    else say('On screen only: this page works with MaRobo when it is opened from the Pi (marobo.local:8080/voice.html).');
  });
})();
