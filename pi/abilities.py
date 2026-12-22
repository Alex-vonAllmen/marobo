#!/usr/bin/env python3
"""Fills the list of what MaRobo can do (actions.py) from his parts, and gives the
controller buttons their jobs.

Left and right are his own, up and down as everybody sees them. Which way the servos have
to turn for that is known from following: "For adults" on the head page.

MIT licence, written from scratch for this project.
"""
import asyncio

ICON_WORDS = {'happy': 'froh', 'sad': 'traurig', 'curious': 'neugierig', 'sleepy': 'müde', 'angry': 'wütend',
              'love': 'verliebt', 'silly': 'albern', 'star': 'begeistert',
              'laugh': 'Lachen', 'horn': 'Hupe', 'bell': 'Glocke', 'song': 'Lied', 'animal': 'Tier',
              'heart': 'Herz', 'bolt': 'Blitz',
              'dance': 'Tanz', 'wave': 'Winken', 'moon': 'Gute Nacht', 'party': 'Party', 'ghost': 'Gespenst',
              'rocket': 'Rakete', 'flower': 'Blume', 'music': 'Musik'}
LOOK_SHARE = 0.75            # how far towards a limit he looks
ARM_PAUSE = 0.1


def named(name, icon, taken):
    """A word for one of her things: the name she gave it, else its picture. Never the same twice."""
    word = ' '.join(name.replace(':', ' ').split()) or ICON_WORDS.get(icon, icon)
    first, n = word, 2
    while word in taken:
        word, n = '%s %d' % (first, n), n + 1
    taken.append(word)
    return word


class HeadMoves:
    """Looking around, nodding and shaking the head."""

    def __init__(self, bridge, head):
        self.bridge = bridge
        self.head = head

    def ready(self):
        return self.bridge.ready and self.head.driver

    def place(self, across, down):
        """Where HEAD and NECKT have to go to look `across` (-1 his right, 1 his left) and `down` (-1 up, 1 down)."""
        h = self.head
        out = []
        for i, share in ((0, across * h.settings['follow']['turn']), (1, down * (h.settings['follow']['nod'] or 1))):
            rest = h.rest_of(i)
            lo, _, hi = h.limits.get(('HEAD', 'NECKT')[i], (70, 90, 110))
            out.append(rest + abs(share) * ((hi if share > 0 else lo) - rest))
        return out

    async def awake(self):
        if not self.head.awake:
            self.head.rest()
            await asyncio.sleep(1.2)

    async def look(self, across, down):
        self.head.set_follow(False)
        await self.awake()
        self.head.turn, self.head.nod = self.place(across * LOOK_SHARE, down * LOOK_SHARE)
        self.head.look(self.head.turn, self.head.nod)
        await asyncio.sleep(0.6)

    async def gesture(self, steps, pause):
        """Small moves around where he looks now, then back there."""
        h = self.head
        follow = h.follow
        h.set_follow(False)
        await self.awake()
        turn, nod = h.turn, h.nod
        for across, down in steps:
            x, y = self.place(across, down)
            h.look(turn + x - h.rest_of(0), nod + y - h.rest_of(1))
            await asyncio.sleep(pause)
        h.turn, h.nod = turn, nod
        h.look(turn, nod)
        await asyncio.sleep(pause)
        if follow:
            h.set_follow(True)

    async def nod_yes(self):
        await self.gesture([(0, 0.5), (0, -0.3), (0, 0.5), (0, -0.3)], 0.28)

    async def shake_no(self):
        await self.gesture([(0.45, 0), (-0.45, 0), (0.45, 0), (-0.45, 0)], 0.28)


class ArmMoves:
    """The arm on the desk stand, or both arms of the robot."""

    def __init__(self, bridge, drive=None):
        self.bridge = bridge
        self.drive = drive

    def two(self):
        return bool(self.drive and self.drive.body in ('BENCH', 'ROBOT'))

    async def move(self, up, side='both'):
        word = 'UP' if up else 'DOWN'
        if not self.two():                                  # on the desk there is only one
            await self.bridge.ask(word, r'DONE \d')
            return
        names = {'left': ['ARML'], 'right': ['ARMR']}.get(side, ['ARML', 'ARMR'])
        await asyncio.gather(*(self.bridge.ask('%s %s' % (n, word), r'DONE %s ' % n) for n in names))

    async def wave(self):
        for up in (True, False, True, False):
            await self.move(up, 'right')
            await asyncio.sleep(ARM_PAUSE)

    async def hug(self):
        await self.move(True)
        await asyncio.sleep(1.2)
        await self.move(False)


def add_abilities(actions, bridge, head, sound, voice, teach=None, programs=None, drive=None):
    moves, arm = HeadMoves(bridge, head), ArmMoves(bridge, drive)

    def faces():
        if not moves.ready():
            return []
        taken = []
        return [('gesicht:' + word, 'macht das Gesicht "%s", das sie erfunden hat' % word, lambda n=n: head.play(n))
                for n, face in enumerate(head.faces, 1) if face['pose']
                for word in [named(face['name'], face['icon'], taken)]]

    def sounds():
        taken = []
        return [('geraeusch:' + word, 'spielt ihr Geräusch "%s" ab' % word, lambda n=n: sound.play(n))
                for n, slot in enumerate(sound.settings['sounds'], 1) if sound.has(n) and sound.speaker
                for word in [named(slot['name'], slot['icon'], taken)]]

    def head_moves():
        if not moves.ready():
            return []
        found = [('schau:links', 'dreht den Kopf nach links', lambda: moves.look(1, 0)),
                 ('schau:rechts', 'dreht den Kopf nach rechts', lambda: moves.look(-1, 0)),
                 ('schau:hoch', 'schaut nach oben', lambda: moves.look(0, -1)),
                 ('schau:runter', 'schaut nach unten', lambda: moves.look(0, 1)),
                 ('schau:geradeaus', 'schaut geradeaus', lambda: moves.look(0, 0)),
                 ('kopf:nicken', 'nickt, das heisst ja', moves.nod_yes),
                 ('kopf:schuetteln', 'schüttelt den Kopf, das heisst nein', moves.shake_no),
                 ('schlaf', 'schläft ein und lässt den Kopf hängen', head.relax)]
        if head.eye is not False:
            found += [('folge:an', 'schaut dem Kind ab jetzt nach, wohin es auch geht', lambda: head.set_follow(True)),
                      ('folge:aus', 'schaut dem Kind nicht mehr nach', lambda: head.set_follow(False))]
        return found

    def arm_moves():
        if not bridge.ready:
            return []
        if arm.two():
            return [('arm:winken', 'winkt mit einem Arm', arm.wave),
                    ('arm:umarmen', 'hebt beide Arme für eine Umarmung', arm.hug),
                    ('arm:hoch', 'hebt beide Arme', lambda: arm.move(True)),
                    ('arm:runter', 'senkt beide Arme', lambda: arm.move(False))]
        return [('arm:winken', 'winkt mit dem Arm', arm.wave),
                ('arm:hoch', 'hebt den Arm', lambda: arm.move(True)),
                ('arm:runter', 'senkt den Arm', lambda: arm.move(False))]

    actions.add_many(faces)
    actions.add_many(sounds)
    actions.add_many(head_moves)
    actions.add_many(arm_moves)
    if teach:
        actions.add_many(lambda: [
            ('spielzeug:ansehen', 'schaut an, was das Kind vor das Auge hält, und sagt, welches Spielzeug es ist',
             teach.what_is_this)] if any(t['pictures'] for t in teach.toys) else [])
        voice.facts.append(teach.facts)
    if programs:
        programs.moves, programs.arm = moves, arm

        def her_programs():
            taken = []
            return [('programm:' + word, 'startet ihr Programm "%s", das sie selbst gebaut hat' % word,
                     lambda n=n: programs.start(n) and None)
                    for n, place in enumerate(programs.places, 1) if programs.there(n)
                    for word in [named(place['name'], place['icon'], taken)]]
        actions.add_many(her_programs)
        actions.on_hold.insert(0, programs.stop)
        for n in range(1, 4):
            head.add_button('program%d' % n, lambda n=n: programs.start(n))
    if drive:
        async def lost():
            await voice.speak('Ich sehe dich nicht. Wo bist du?')
        drive.lost = lost

        def driving():
            if not drive.can():
                return []
            return [('fahre:komm', 'fährt zum Kind hin', lambda: drive.come(lost)),
                    ('fahre:vor', 'fährt ein Stück vorwärts', lambda: drive.straight(True, 2)),
                    ('fahre:zurueck', 'fährt ein Stück rückwärts', lambda: drive.straight(False, 1)),
                    ('fahre:links', 'dreht sich nach links', lambda: drive.turn(False, 2)),
                    ('fahre:rechts', 'dreht sich nach rechts', lambda: drive.turn(True, 2)),
                    ('fahre:drehen', 'dreht sich einmal um sich selbst', drive.spin)]

        def hungry(how):
            if how == 'EMPTY':
                actions.hold()
            bridge.background(voice.speak('Ich habe Hunger. Gibst du mir einen neuen Akku?' if how == 'LOW' else
                                          'Mein Akku ist leer. Ich gehe gleich aus.'))
        actions.add_many(driving)
        actions.on_hold.insert(0, drive.stop)
        drive.on_battery.append(hungry)
        if programs:
            dots = lambda s: s['dots'] if s.get('dots') in (1, 2, 3) and s['dots'] is not True else 1
            programs.add_step('drive', lambda s: {'forward': s.get('forward') is not False, 'dots': dots(s)},
                              lambda s: drive.straight(s['forward'], s['dots']), drive.stop)
            programs.add_step('turn', lambda s: {'right': s.get('right') is True, 'dots': dots(s)},
                              lambda s: drive.turn(s['right'], s['dots']))
            drive.on_touch.append(programs.stop)
    actions.add('stopp', 'hält sofort an und hört mit allem auf', lambda: None)   # voice.py does the stopping

    actions.on_hold.append(sound.silence)
    actions.on_stop.append(lambda: head.set_follow(False))
    head.on_rest += [voice.hush, actions.stop]

    for n in range(1, 7):
        head.add_button('sound%d' % n, lambda n=n: bridge.background(sound.play(n)))
    head.add_button('talk', voice.press, voice.release)
