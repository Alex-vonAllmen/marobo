/* MaRobo's block editor, missions 2, 5 and 11.
 *
 * Picture blocks for a child who cannot read yet: arm, faces, her sounds, looking, waiting,
 * repeating, and what to do when he sees a face or one of her toys.
 *
 * Two ways to use it:
 *   From the Pi    (pi/bridge.py) The page only builds the program. The Pi keeps six of them
 *                  and runs them itself (pi/programs.py), so they go on when the page is
 *                  closed and can be started from the controller or by voice. The page sends
 *                  the program as steps, see compile() below, and lights up the block that
 *                  the Pi says is running.
 *   Without the Pi The program runs here in the page. The arm blocks go to an Uno on this
 *                  computer over Web Serial, one text line each, and the page waits for the
 *                  Uno's DONE. Everything else only takes a moment. Without an Uno the arm on
 *                  screen moves instead. Protocol: firmware/README.md.
 *
 * MIT licence, written from scratch for this project. Blockly is Apache-2.0, see
 * assets/vendor/blockly/LICENSE.
 */
(function () {
  'use strict';

  // ------------------------------------------------------------------ settings

  const BAUD = 115200;
  const STORAGE_KEY = 'marobo-blocks-v1';
  const PLACE_KEY = 'marobo-place';  // which of the six programs was open last
  const PLACES = 6;
  const MOVE_TIMEOUT_MS = 4000;     // a move that takes longer than this is an error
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

  // Line drawings on a 64 x 64 grid, the same as on the other pages.
  const L = (d, colour) => `<path d="${d}" fill="none" stroke="${colour || C.ink}" stroke-width="5" stroke-linecap="round" stroke-linejoin="round"/>`;
  const drawing = (body, size) => svgUri(size, size, `<g transform="scale(${size / 64})" fill="${C.ink}">${body}</g>`);
  const lines = (html) => html.replace(/class="l"/g, `fill="none" stroke="${C.ink}" stroke-width="5" stroke-linecap="round" stroke-linejoin="round"`);
  const EYE_OPEN = L('M6 32c8-13 17-19 26-19s18 6 26 19c-8 13-17 19-26 19S14 45 6 32z') + '<circle cx="32" cy="32" r="9"/>';
  const EYE_SHUT = L('M6 28c8 11 17 16 26 16s18-5 26-16M14 40l-5 8M26 45l-2 9M38 45l2 9M50 40l5 8');
  Object.assign(ICON, {
    speaker: drawing(L('M8 25v14h9l13 11V14L17 25zM40 23c5 5 5 13 0 18M48 15c10 10 10 24 0 34'), 48),
    say: drawing(L('M10 10h44v30H30L18 52V40h-8zM20 22h24M20 30h14'), 48),
    eyeOpen: drawing(EYE_OPEN, 48),
    eyeShut: drawing(EYE_SHUT, 40),
    follow: drawing(L('M8 22V8h14M42 8h14v14M56 42v14H42M22 56H8V42M22 39c6 6 14 6 20 0') + '<circle cx="24" cy="27" r="3.5"/><circle cx="40" cy="27" r="3.5"/>', 48)
  });

  const LOOKS = [['left', 'M54 32H12M28 14L10 32l18 18'], ['right', 'M10 32h42M36 14l18 18-18 18'], ['up', 'M32 54V12M14 28l18-18 18 18'],
    ['down', 'M32 10v42M14 36l18 18 18-18'], ['middle', 'M32 8v10M32 46v10M8 32h10M46 32h10M32 26a6 6 0 1 0 0.1 0z']]
    .map(([where, d]) => [{ src: drawing(L(d), 44), width: 44, height: 44, alt: 'look ' + where }, where]);
  const GESTURES = [
    [{ src: drawing(L('M32 6v52M20 18L32 6l12 12M20 46l12 12 12-12'), 44), width: 44, height: 44, alt: 'nod: yes' }, 'yes'],
    [{ src: drawing(L('M6 32h52M18 20L6 32l12 12M46 20l12 12-12 12'), 44), width: 44, height: 44, alt: 'shake the head: no' }, 'no']];
  const ON_OFF = [
    [{ src: drawing(EYE_OPEN, 40), width: 40, height: 40, alt: 'on' }, 'on'],
    [{ src: drawing(EYE_SHUT, 40), width: 40, height: 40, alt: 'off' }, 'off']];

  // Her six sounds, in the colours of the voice page. The pictures are the ones she chose there.
  const SOUND_PICTURES = {
    laugh: '<path class="l" d="M14 24l8-6 8 6M34 24l8-6 8 6"/><path d="M14 34h36c0 11-8 18-18 18s-18-7-18-18z"/>',
    horn: '<path class="l" d="M14 26v12h8l24 12V14L22 26zM22 38v12h8"/><path class="l" d="M54 26c3 4 3 8 0 12"/>',
    bell: '<path class="l" d="M12 46h40c-5-4-6-9-6-17a14 14 0 0 0-28 0c0 8-1 13-6 17zM32 8v6M27 54h10"/>',
    song: '<path class="l" d="M24 46V14l26-5v32"/><circle cx="17" cy="46" r="8"/><circle cx="43" cy="41" r="8"/>',
    animal: '<circle cx="16" cy="28" r="6"/><circle cx="27" cy="16" r="6"/><circle cx="40" cy="16" r="6"/><circle cx="50" cy="28" r="6"/><path d="M33 28c8 0 16 11 14 18-2 6-9 4-14 4s-12 2-14-4c-2-7 6-18 14-18z"/>',
    star: '<path d="M32 6l8 17 18 2-13 13 3 19-16-9-16 9 3-19L6 25l18-2z"/>',
    heart: '<path d="M32 54L11 33a12.5 12.5 0 0 1 21-13 12.5 12.5 0 0 1 21 13z"/>',
    bolt: '<path d="M37 5L13 37h15l-4 22 26-33H34z"/>'
  };
  const SOUND_COLOURS = [C.pink, C.sun, C.ocean, C.pine, '#E8893A', C.snow];
  let mySounds = Object.keys(SOUND_PICTURES).slice(0, 6).map((icon) => ({ icon, name: '' }));
  let myToys = [];                                   // [{ id, name, pictures }], from the teach game
  function soundOptions() {
    return mySounds.map((sound, i) => {
      const light = i === 2 || i === 3;
      const body = lines(SOUND_PICTURES[sound.icon] || SOUND_PICTURES.star);
      return [{
        src: svgUri(52, 52, `<rect x="2" y="2" width="48" height="48" rx="11" fill="${SOUND_COLOURS[i]}" stroke="${C.ink}" stroke-width="4"/>` +
          `<g transform="translate(10 10) scale(.5)" fill="${light ? C.snow : C.ink}">${light ? body.replaceAll(C.ink, C.snow) : body}</g>`),
        width: 52, height: 52, alt: sound.name || 'sound ' + (i + 1)
      }, String(i + 1)];
    });
  }
  // What he can see: any face, or one of her toys.
  function seenOptions() {
    const face = [{ src: drawing(`<circle cx="32" cy="32" r="27" fill="${C.snow}" stroke="${C.ink}" stroke-width="5"/><circle cx="23" cy="27" r="4"/><circle cx="41" cy="27" r="4"/>` + L('M21 39c6 6 16 6 22 0'), 52), width: 52, height: 52, alt: 'a face' }, 'face'];
    return [face].concat(myToys.map((toy) => [
      { src: `api/toys/${toy.id}/${toy.pictures[0]}.jpg`, width: 52, height: 52, alt: toy.name || 'toy ' + toy.id }, toy.id]));
  }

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
      extensions: ['marobo_sides'],
      tooltip: 'Arm up'
    },
    {
      type: 'marobo_arm_down',
      message0: '%1',
      args0: [img(ICON.armDown, 72, 64, 'arm down')],
      previousStatement: null,
      nextStatement: null,
      style: 'arm_blocks',
      extensions: ['marobo_sides'],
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

  // Blocks whose menu changes with what she has recorded and taught.
  const picture = (src, size, alt) => new Blockly.FieldImage(src, size, size, alt);
  function define(type, style, build, tip, hat) {
    Blockly.Blocks[type] = {
      init() {
        build(this);
        if (!hat) this.setPreviousStatement(true);
        this.setNextStatement(true);
        this.setStyle(style);
        this.setTooltip(tip);
      }
    };
  }
  define('marobo_sound', 'sound_blocks', (b) => b.appendDummyInput()
    .appendField(picture(ICON.speaker, 48, 'play')).appendField(new Blockly.FieldDropdown(soundOptions), 'N'),
  'Play one of her sounds. She records them on the voice page');
  define('marobo_say', 'sound_blocks', (b) => b.appendDummyInput()
    .appendField(picture(ICON.say, 48, 'say')).appendField(new Blockly.FieldTextInput('Hallo!'), 'TEXT'),
  'Say something in German. For somebody who can write');
  define('marobo_look', 'face_blocks', (b) => b.appendDummyInput()
    .appendField(new Blockly.FieldDropdown(LOOKS), 'WHERE'), 'Turn the head');
  define('marobo_gesture', 'face_blocks', (b) => b.appendDummyInput()
    .appendField(new Blockly.FieldDropdown(GESTURES), 'WHAT'), 'Nod for yes or shake the head for no');
  define('marobo_follow', 'face_blocks', (b) => b.appendDummyInput()
    .appendField(picture(ICON.follow, 48, 'follow')).appendField(new Blockly.FieldDropdown(ON_OFF), 'ON'),
  'Follow a face with the head, or stop doing it');
  define('marobo_wait_for', 'see_blocks', (b) => b.appendDummyInput()
    .appendField(picture(ICON.wait, 48, 'wait')).appendField(picture(ICON.eyeOpen, 40, 'until he sees'))
    .appendField(new Blockly.FieldDropdown(seenOptions), 'WHAT'), 'Wait until he sees this');
  define('marobo_if', 'see_blocks', (b) => {
    b.appendDummyInput().appendField(picture(ICON.eyeOpen, 48, 'if he sees')).appendField(new Blockly.FieldDropdown(seenOptions), 'WHAT');
    b.appendStatementInput('DO');
    b.appendDummyInput().appendField(picture(ICON.eyeShut, 40, 'if not'));
    b.appendStatementInput('ELSE');
  }, 'If he sees this now: the upper blocks. If not: the lower blocks');
  define('marobo_when', 'when_blocks', (b) => b.appendDummyInput()
    .appendField(picture(ICON.eyeOpen, 48, 'when he sees')).appendField(new Blockly.FieldDropdown(seenOptions), 'WHAT'),
  'Each time he sees this, he does the blocks underneath. The program stays awake until she presses stop', true);

  // Driving. In the toolbox only when MaRobo has his tracks.
  const DOTS = [[dots(1, 22), '1'], [dots(2, 22), '2'], [dots(3, 22), '3']];
  const WAYS = [
    [{ src: drawing(L('M32 56V10M14 28l18-18 18 18'), 48), width: 48, height: 48, alt: 'forwards' }, 'forward'],
    [{ src: drawing(L('M32 8v46M14 36l18 18 18-18'), 48), width: 48, height: 48, alt: 'backwards' }, 'back']];
  const TURNS = [
    [{ src: drawing(L('M52 54V34a18 18 0 0 0-18-18H12M24 4L12 16l12 12'), 48), width: 48, height: 48, alt: 'turn left' }, 'left'],
    [{ src: drawing(L('M12 54V34a18 18 0 0 1 18-18h22M40 4l12 12-12 12'), 48), width: 48, height: 48, alt: 'turn right' }, 'right']];
  const TRACKS = drawing(L('M20 8h24a12 12 0 0 1 12 12v24a12 12 0 0 1-12 12H20A12 12 0 0 1 8 44V20A12 12 0 0 1 20 8z') + '<circle cx="22" cy="42" r="6"/><circle cx="42" cy="42" r="6"/><circle cx="32" cy="22" r="6"/>', 48);
  define('marobo_drive', 'drive_blocks', (b) => b.appendDummyInput().appendField(picture(TRACKS, 44, 'drive'))
    .appendField(new Blockly.FieldDropdown(WAYS), 'WAY').appendField(new Blockly.FieldDropdown(DOTS), 'DOTS'),
  'Drive: one dot short, three dots long. He stops by himself at a wall and at an edge');
  define('marobo_turn', 'drive_blocks', (b) => b.appendDummyInput().appendField(picture(TRACKS, 44, 'drive'))
    .appendField(new Blockly.FieldDropdown(TURNS), 'WAY').appendField(new Blockly.FieldDropdown(DOTS), 'DOTS'),
  'Turn on the spot: an eighth, a quarter, half a turn');

  // Which arm. The menu shows only when he has two.
  let twoArms = false;
  const arms = (left, right) => ({ src: drawing(L('M22 22h20v24H22z') + L('M22 28L8 ' + (left ? '14' : '40'), left ? C.pink : C.mist) + L('M42 28l14 ' + (right ? '-14' : '12'), right ? C.pink : C.mist), 44), width: 44, height: 44 });
  const SIDES = [[Object.assign(arms(true, true), { alt: 'both arms' }), 'both'],
    [Object.assign(arms(true, false), { alt: 'the arm on the left' }), 'right'],      // seen from the front, his right arm is on the left
    [Object.assign(arms(false, true), { alt: 'the arm on the right' }), 'left']];
  Blockly.Extensions.register('marobo_sides', function () {
    const field = new Blockly.FieldDropdown(SIDES);
    this.inputList[0].appendField(field, 'SIDE');
    field.setVisible(twoArms);
  });

  const theme = Blockly.Theme.defineTheme('marobo', {
    base: Blockly.Themes.Classic,
    blockStyles: {
      start_blocks: { colourPrimary: C.pink, colourSecondary: '#F98AA6', colourTertiary: '#B8284F', hat: 'cap' },
      arm_blocks:   { colourPrimary: C.sun,  colourSecondary: '#FFDB5C', colourTertiary: '#B88F00' },
      wait_blocks:  { colourPrimary: C.ocean, colourSecondary: '#6F93AA', colourTertiary: '#2B4A5E' },
      loop_blocks:  { colourPrimary: C.pine, colourSecondary: '#4B6A5C', colourTertiary: '#0E1F17' },
      face_blocks:  { colourPrimary: '#8A938E', colourSecondary: '#B3BAB6', colourTertiary: '#5E6762' },
      sound_blocks: { colourPrimary: '#E8893A', colourSecondary: '#F2B07A', colourTertiary: '#A85A17' },
      see_blocks:   { colourPrimary: '#7FB3A6', colourSecondary: '#A9CEC5', colourTertiary: '#4C7D71' },
      drive_blocks: { colourPrimary: '#F98AA6', colourSecondary: '#FBB4C6', colourTertiary: '#B8284F' },
      when_blocks:  { colourPrimary: '#7FB3A6', colourSecondary: '#A9CEC5', colourTertiary: '#4C7D71', hat: 'cap' }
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
      { kind: 'block', type: 'marobo_look' },
      { kind: 'block', type: 'marobo_gesture' },
      { kind: 'block', type: 'marobo_sound' },
      { kind: 'block', type: 'marobo_wait' },
      { kind: 'block', type: 'marobo_repeat' },
      { kind: 'block', type: 'marobo_when' },
      { kind: 'block', type: 'marobo_wait_for' },
      { kind: 'block', type: 'marobo_if' },
      { kind: 'block', type: 'marobo_follow' },
      { kind: 'block', type: 'marobo_say' }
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
  let loading = false;               // while a program is being put on the page, nothing is saved
  workspace.addChangeListener((e) => {
    if (e.isUiEvent || loading) return;
    clearTimeout(saveTimer);
    saveTimer = setTimeout(save, 400);
  });
  function save() {
    clearTimeout(saveTimer);
    saveTimer = null;
    if (places.on) return places.keep();
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(Blockly.serialization.workspaces.save(workspace)));
    } catch (err) { /* storage unavailable: the program just isn't kept */ }
    return Promise.resolve();
  }

  // Her program as steps, the way the Pi wants it (pi/programs.py).
  function compile() {
    const chain = (block) => {
      const out = [];
      for (; block; block = block.getNextBlock()) if (block.isEnabled()) out.push(Object.assign({ id: block.id }, step(block)));
      return out;
    };
    const step = (b) => {
      const v = (name) => b.getFieldValue(name);
      switch (b.type) {
        case 'marobo_arm_up': return { do: 'arm', up: true, side: v('SIDE') };
        case 'marobo_arm_down': return { do: 'arm', up: false, side: v('SIDE') };
        case 'marobo_drive': return { do: 'drive', forward: v('WAY') === 'forward', dots: Number(v('DOTS')) };
        case 'marobo_turn': return { do: 'turn', right: v('WAY') === 'right', dots: Number(v('DOTS')) };
        case 'marobo_face': return { do: 'face', n: Number(v('FACE')) };
        case 'marobo_look': return { do: 'look', where: v('WHERE') };
        case 'marobo_gesture': return { do: 'gesture', yes: v('WHAT') === 'yes' };
        case 'marobo_sound': return { do: 'sound', n: Number(v('N')) };
        case 'marobo_say': return { do: 'say', text: v('TEXT') };
        case 'marobo_follow': return { do: 'follow', on: v('ON') === 'on' };
        case 'marobo_wait': return { do: 'wait', ms: Number(v('TIME')) };
        case 'marobo_wait_for': return { do: 'wait_for', what: v('WHAT') };
        case 'marobo_if': return { do: 'if', what: v('WHAT'), steps: chain(b.getInputTargetBlock('DO')), else: chain(b.getInputTargetBlock('ELSE')) };
        case 'marobo_repeat': return { do: 'repeat', times: v('TIMES') === 'forever' ? null : Number(v('TIMES')), steps: chain(b.getInputTargetBlock('DO')) };
        default: return { do: 'wait', ms: 0 };
      }
    };
    const scripts = [{ when: 'start', id: ensureStart().id, steps: chain(ensureStart().getNextBlock()) }];
    workspace.getTopBlocks(true).filter((b) => b.type === 'marobo_when').forEach((b) =>
      scripts.push({ when: 'sees', what: b.getFieldValue('WHAT'), id: b.id, steps: chain(b.getNextBlock()) }));
    return scripts;
  }

  // ------------------------------------------------ the six programs on the Pi

  const PLACE_ICONS = {
    dance: L('M24 58l6-18-10-8 4-16 14 6 12-8M30 40l12 6v12') + '<circle cx="30" cy="9" r="6"/>',
    wave: L('M20 34V16a4 4 0 0 1 8 0v14V11a4 4 0 0 1 8 0v19V14a4 4 0 0 1 8 0v24c0 11-5 18-15 18-8 0-11-5-14-11l-6-11c-2-5 4-7 7-3z'),
    moon: L('M46 40A20 20 0 0 1 26 12a22 22 0 1 0 28 28 20 20 0 0 1-8 0z'),
    party: L('M10 56l12-34 22 22zM38 8v8M52 14l-6 6M56 28h-8M44 26c4-4 4-8 2-12'),
    ghost: L('M12 56V28a20 20 0 0 1 40 0v28l-8-6-6 6-6-6-6 6-6-6z') + '<circle cx="25" cy="28" r="4"/><circle cx="39" cy="28" r="4"/>',
    rocket: L('M32 6c10 8 12 20 10 34H22C20 26 22 14 32 6zM22 32l-10 12 10-2M42 32l10 12-10-2M28 48l4 10 4-10') + '<circle cx="32" cy="24" r="4"/>',
    flower: '<circle cx="32" cy="24" r="6"/>' + L('M32 18c-6-14 6-14 0 0M38 22c12-9 14 3 0 4M36 29c10 10-2 14-4 1M28 29c-10 10 2 14 4 1M26 22c-12-9-14 3 0 4M32 34v24M32 50c6-6 10-6 14-6'),
    music: L('M24 46V14l26-5v32') + '<circle cx="17" cy="46" r="8"/><circle cx="43" cy="41" r="8"/>'
  };
  const PLACE_COLOURS = [C.pink, C.sun, C.ocean, '#7FB3A6', '#E8893A', C.snow];

  const places = {
    on: false,            // true when the Pi keeps the programs
    n: 1,
    list: Array.from({ length: PLACES }, (_, i) => ({ name: '', icon: Object.keys(PLACE_ICONS)[i], there: false })),

    async start() {
      const get = (url) => fetch(url, { cache: 'no-store' }).then((r) => (r.ok ? r.json() : null)).catch(() => null);
      const [state, sound, toys, drive] = await Promise.all([get('api/programs'), get('api/sound'), get('api/toys'), get('api/drive')]);
      if (!state) return;
      if (drive && (drive.body === 'ROBOT' || drive.body === 'BENCH')) this.grow();
      if (sound) mySounds = sound.sounds;
      if (toys) myToys = toys.toys.filter((t) => t.id !== 't0' && t.pictures.length);
      this.list = state.places;
      let last = 1;
      try { last = Number(localStorage.getItem(PLACE_KEY)) || 1; } catch (e) { /* no storage */ }
      const fromBrowser = Blockly.serialization.workspaces.save(workspace);
      const nothingYet = !state.places.some((p) => p.there) && !!ensureStart().getNextBlock();
      this.on = true;
      document.body.classList.add('has-places');
      await this.open(Math.min(PLACES, Math.max(1, last)));
      if (nothingYet && !ensureStart().getNextBlock()) {      // her program from before moves in
        this.put(fromBrowser);
        await this.keep();
      }
      this.draw();
    },

    // He has tracks and two arms: more blocks.
    grow() {
      twoArms = true;
      const at = toolbox.contents.findIndex((b) => b.type === 'marobo_face');
      toolbox.contents.splice(at, 0, { kind: 'block', type: 'marobo_drive' }, { kind: 'block', type: 'marobo_turn' });
      workspace.updateToolbox(toolbox);
      document.body.classList.add('robot');
    },

    put(blocks) {
      loading = true;
      workspace.clear();
      if (blocks) { try { Blockly.serialization.workspaces.load(blocks, workspace); } catch (e) { workspace.clear(); } }
      ensureStart();
      workspace.clearUndo();
      workspace.scrollX = 0; workspace.scrollY = 0;
      workspace.render();
      setTimeout(() => { loading = false; }, 60);        // Blockly reports the changes a moment later
    },

    async open(n) {
      if (saveTimer) await save();
      const p = await fetch('api/programs/' + n, { cache: 'no-store' }).then((r) => (r.ok ? r.json() : null)).catch(() => null);
      if (!p) { say('The Pi did not answer. The program on the page stays.', true); return; }
      this.n = n;
      try { localStorage.setItem(PLACE_KEY, String(n)); } catch (e) { /* no storage */ }
      this.put(p.blocks);
      this.draw();
    },

    send(change) {
      return fetch('api/programs/' + this.n, { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(change) })
        .then((r) => { if (!r.ok) throw new Error(); return r.json(); })
        .then((state) => { this.list = state.places; this.draw(); })
        .catch(() => say('The Pi did not keep the program.', true));
    },
    keep() { return this.send({ blocks: Blockly.serialization.workspaces.save(workspace), scripts: compile() }); },

    draw() {
      ui.places.replaceChildren(...this.list.map((p, i) => {
        const b = document.createElement('button');
        b.type = 'button';
        b.className = 'place' + (p.there ? '' : ' empty') + (i + 1 === this.n ? ' open' : '') + (running === i + 1 ? ' runs' : '');
        b.style.setProperty('--c', PLACE_COLOURS[i]);
        b.title = p.name || 'Program ' + (i + 1);
        b.setAttribute('aria-label', b.title);
        b.innerHTML = `<svg viewBox="0 0 64 64" aria-hidden="true">${PLACE_ICONS[p.icon] || ''}</svg>`;
        b.addEventListener('click', () => {
          if (i + 1 !== this.n) this.open(i + 1);
          else {                                            // tapping the open one gives it the next picture
            const all = Object.keys(PLACE_ICONS);
            this.send({ icon: all[(all.indexOf(p.icon) + 1) % all.length] });
          }
        });
        return b;
      }));
      if (document.activeElement !== ui.placeName) ui.placeName.value = this.list[this.n - 1].name;
    }
  };

  // ---------------------------------------------------------------- page bits

  const $ = (id) => document.getElementById(id);
  const ui = {
    play: $('play'), stop: $('stop'), connect: $('connect'), linkText: $('link-text'),
    status: $('status-text'), statusBar: document.querySelector('.status'),
    arm: $('arm'), panel: document.querySelector('.marobo'), modeNote: $('mode-note'),
    places: $('places'), placeName: $('place-name')
  };
  ui.placeName.addEventListener('change', () => { if (places.on) places.send({ name: ui.placeName.value.trim() }); });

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
        else if (line.startsWith('#PROG ')) onProgram(JSON.parse(line.slice(6)));
        else if (!line.startsWith('#')) this.handleLine(line);   // the other # lines are for other pages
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
          if (running === null) say('MaRobo is connected through the Pi. Press play.');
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
      if (this.mode === 'bridge' && /^OK ARM \d/.test(line)) screenArm.moveTo(parseInt(line.split(' ')[2], 10));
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
    .then((info) => {
      if (info && info.bridge) { setupBridge(); places.start(); } else setupSerial();
    });

  // -------------------------------------------------------------------- runner

  class Stopped extends Error {}

  let run = null; // { stopped, stopReason, wake }

  function moveArm(cmd) {
    const deg = cmd === 'UP' ? SIM.up : SIM.down;
    if (!link.ready) return screenArm.moveTo(deg);
    // Both waiters exist before any reply is read: OK and DONE can arrive in one chunk.
    const ok = link.send(cmd, /^OK ARM /, 1500);
    const arrive = link.expect(/^DONE \d/, MOVE_TIMEOUT_MS);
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
      case 'marobo_if':
        await doChain(block.getInputTargetBlock('DO'));    // on screen he sees everything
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
      default:                                             // blocks that need the Pi: only a moment
        await pause(600);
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

  // ------------------------------------------------ running on the Pi

  let running = null;               // number of the program that runs on the Pi, null: none
  let asked = false;                // this page has pressed play or stop and waits
  function onProgram(state) {
    const was = running;
    places.list = state.places;
    running = state.running;
    const here = running !== null && (running === places.n || running === 0);
    workspace.highlightBlock(here && state.block ? state.block : null);
    ui.play.classList.toggle('running', running !== null);
    ui.stop.disabled = running === null;
    if (running !== null && was === null) say('MaRobo runs the program.');
    if (running === null && was !== null) {
      const why = state.why;
      if (/MODE KNOB/.test(why)) say('The knob took over.', true);
      else if (/READY/.test(why)) say('MaRobo restarted while moving. The servo probably needs its own 5 V supply (see firmware/README.md).', true);
      else if (/face \d is empty/.test(why)) say('That face is empty. Open the head page, make a pose and keep it first.', true);
      else if (why) say('Stopped. ' + why, true);
      else say('Done. Press play again.');
    }
    if (places.on) places.draw();
  }
  async function playOnPi() {
    if (asked) return;
    asked = true;
    try {
      const r = await fetch('api/programs/run', { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ scripts: compile(), n: places.n }) });
      if (!r.ok) say('The Pi does not understand this program: ' + (await r.text()), true);
      else if (!(await r.json()).started) say('Drag picture blocks under the pink start block first.');
    } catch (e) {
      say('The Pi did not answer.', true);
    }
    asked = false;
  }
  function stopOnPi() { if (link.ws && link.ws.readyState === WebSocket.OPEN) link.ws.send('#HALT'); }

  async function play() {
    if (places.on) { playOnPi(); return; }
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
    else if (error) say(`Stopped: ${error.message}. MaRobo did not answer in time.`, true);
    else say(link.ready ? 'Done. Press play again.' : 'Done on screen.');
  }

  ui.play.addEventListener('click', play);
  ui.stop.addEventListener('click', () => (places.on ? stopOnPi() : stopRun('Stopped.')));

  // Space bar runs and stops, for the adult at the keyboard.
  document.addEventListener('keydown', (e) => {
    if (e.code !== 'Space' || e.target.closest('input, textarea')) return;
    e.preventDefault();
    if (places.on && running !== null) stopOnPi();
    else if (run) stopRun('Stopped.');
    else play();
  });
})();
