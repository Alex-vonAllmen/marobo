# MaRobo on the Raspberry Pi

`bridge.py` runs on the Pi. It serves the website, block editor and head page included, and passes their commands to the Arduino Uno on the Pi's USB port. The pages then work from any computer, tablet or phone on the home network, in any browser. Web Serial is not needed. Since mission 5 the bridge also keeps her faces, makes the head follow a face and reads the game controller (`head.py`, `gamepad.py`). Since mission 6 it plays and records her sounds (`sound.py`) and lets her talk with MaRobo (`voice.py`).

```
browser  --WebSocket /ws-->  bridge.py on the Pi  --USB serial 115200-->  Uno
```

The commands are the same as with the Uno on the Mac (see `firmware/README.md`). The block programs do not change.

## Rename from Oscar (10 Dec 2026)

For a Pi that was set up when the robot was still called Oscar (host `oscar.local`, folder `~/oscar`, service `oscar-bridge`). Once, from the Mac, in the repo folder:

```
scp pi/rename-to-marobo.sh oscar:~/
ssh -t oscar 'bash ~/rename-to-marobo.sh'
```

The script removes the old service, moves `~/oscar` to `~/marobo`, sets the host name to `marobo` and reboots. Meanwhile, in `~/.ssh/config` on the Mac, change `Host oscar` to `Host marobo` and `HostName oscar.local` to `HostName marobo.local`. Then install the bridge as below (the folder exists already), and flash the Uno with sketch 0.1.6 (see "Flash the Uno without unplugging it"). The first `ssh marobo` asks to confirm the host key once, because the name is new.

Programs were kept in the browser then, per address. A program saved at `oscar.local:8080` does not show up at `marobo.local:8080`; rebuild it, it is a few blocks.

## Install

From the Mac, in the repo folder. `marobo` is an SSH host alias for the Pi. If it is not set up yet, add this to `~/.ssh/config` on the Mac, with your user name on the Pi:

```
Host marobo
  HostName marobo.local
  User your-user-on-the-pi
```

Then:

```
ssh marobo 'mkdir -p ~/marobo'
scp -r pi site marobo:~/marobo/
ssh -t marobo 'cd ~/marobo/pi && chmod +x install.sh && ./install.sh'
```

The script installs `python3-aiohttp`, `python3-serial` and `python3-evdev` with apt, adds your user to the groups `dialout` (serial port) and `input` (game controller), and sets up the service `marobo-bridge`, which starts at boot.

Then plug the Uno into the Pi and open <http://marobo.local:8080/blocks.html>, <http://marobo.local:8080/head.html> or <http://marobo.local:8080/voice.html>.

## Update after changes

```
scp -r pi site marobo:~/marobo/
ssh marobo 'sudo systemctl restart marobo-bridge'
```

## When something does not work

| What | Command on the Pi |
|---|---|
| Live log, every line to and from the Uno | `journalctl -u marobo-bridge -f` |
| Is it running? | `systemctl status marobo-bridge` |
| Restart | `sudo systemctl restart marobo-bridge` |
| Does the Pi see the Uno? | `ls /dev/serial/by-id/` |

The log shows each command (`> UP`) and each answer (`< DONE 115`). A `< READY` in the middle of a program means the Uno restarted. `LOOK` lines come many times a second while the head follows or a slider is dragged, so they are left out. To see them, add `--verbose` to the `ExecStart` line in `/etc/systemd/system/marobo-bridge.service`.

Only one program can hold the Uno's port. While the bridge runs, nothing else on the Pi can use it.

## Flash the Uno without unplugging it

1. On the Mac, in the Arduino IDE: Sketch > Export Compiled Binary. The file lands in `firmware/marobo-uno/build/arduino.avr.uno/marobo-uno.ino.hex`.
2. Copy it over and flash:

```
scp firmware/marobo-uno/build/arduino.avr.uno/marobo-uno.ino.hex marobo:~/marobo/
ssh -t marobo '~/marobo/pi/flash.sh ~/marobo/marobo-uno.ino.hex'
```

`flash.sh` installs avrdude the first time, stops the bridge, flashes, and starts the bridge again.

Port 8080, because `eye_stream.py` (mission 3) uses 8000. Both can run at the same time.

## MaRobo's eye (missions 3 and 4)

`eye_stream.py` streams the camera to <http://marobo.local:8000> as a mirror image and looks for faces in it. Nothing is recorded or saved, except the pictures she takes in the teach game. Both pages have no text.

| Address | Mission | What she does there |
|---|---|---|
| <http://marobo.local:8000> | 3 | Looks through the eye and zooms in. Tap the picture to zoom in on that spot, the big + and − buttons zoom in and out, the pink round arrow goes back to the whole picture. The dots at the bottom show how far in she is. At the last two steps every camera pixel is a sharp square |
| <http://marobo.local:8000/find> | 4 | Hide and seek. A pink box follows her face. The eye at the top left is open and yellow while MaRobo sees a face, and shut and grey while he does not |

The round yellow button at the bottom left of each page leads to the other one.

Install it as a service that starts at boot, from the Mac in the repo folder. Run the same two lines again after every update of `pi/`:

```
scp -r pi site marobo:~/marobo/
ssh -t marobo 'cd ~/marobo/pi && chmod +x install-eye.sh && ./install-eye.sh'
```

The script installs `python3-picamera2`, `python3-opencv` and `opencv-data` with apt. OpenCV is a few hundred megabytes, so the first run takes some minutes. At the end it prints which face detector the service loaded.

If the camera sits upside down in the eye, run `./install-eye.sh --rotate 180` instead. `--no-mirror` shows the picture the way the camera sees it.

Only one program can use the camera. To run `eye_stream.py` by hand, stop the service first: `sudo systemctl stop marobo-eye`.

| What | Command on the Pi |
|---|---|
| Live log | `journalctl -u marobo-eye -f` |
| Restart | `sudo systemctl restart marobo-eye` |
| Does the Pi see the camera? | `rpicam-hello --list-cameras` |
| Which detector runs? | `journalctl -u marobo-eye \| grep "Face detection"` |

### Hide and seek (mission 4)

One try goes like this:

1. She taps a card at the bottom: hat, hands in front of the face, head turned sideways, dark room, or the star for her own idea.
2. Three yellow dots go out one by one. That is her time to get ready.
3. A pink ring runs around the eye for six seconds. MaRobo looks for her.
4. A big eye shows the result, and the card gets a tally mark: top row if he saw her for more than half of the six seconds, bottom row if she fooled him.

The round buttons: the five dots show the points he looks for in a face (two eyes, nose tip, two mouth corners). The arrow takes the last tally mark back. Holding the bin for a second and a half wipes the tally. Keys for the adult: `1` to `5` start a try, `Backspace` takes a mark back, `p` shows the points, `d` shows the detector, its time per picture and the score of the face, `Esc` stops a try.

The tally is kept in the browser she plays in, not on the Pi. Another computer or tablet starts with an empty tally.

What to expect, so the experiments work. All of this comes from how the detector is built, and from a test with one photo. None of it is tried on the Pi yet:

- Hands or a hat over eyes and nose: lost. A hat that leaves the face free: found.
- Sideways: found for longer than you would think. Fully turned away: lost.
- Dark: lost when the picture is nearly black. Dim light is usually enough for him.
- A face in a picture book or on a toy can count as a face. That is a good one for the star card.
- Other faces in the picture get a thin white box. The pink box is on the biggest face.

### How the face detection works

`face_finder.py` uses OpenCV, on the Pi. No picture leaves the Pi, and no picture or face position is stored.

- The detector is YuNet, a small neural network. Its model file is in `pi/models/` (232 kB, MIT licence, from the [OpenCV model zoo](https://github.com/opencv/opencv_zoo/tree/main/models/face_detection_yunet)). It gives a box and five points per face.
- The picture is shrunk to 640 × 360 before the search, about 12 times a second. On the computer this was written on, one search took about 20 ms. The time on the Pi 5 is not measured yet. Press `d` on the page to see it.
- Detection only runs while a page or the head listens on `/faces`. With only the zoom page open, the Pi does no face detection.
- `./install-eye.sh --detector haar` switches to the classic detector from 2001. It gives no points and loses a tilted or turned head much sooner. Good for comparing the two with her. `--detector off` switches detection off.
- If OpenCV or the model file is missing, the eye still works. The hide-and-seek page then shows a pale eye and the cards do nothing.

`/faces` is a stream of events, one line of JSON per searched picture. `eye_stream.py` describes the fields at its top. The head uses the same stream to follow her in mission 5.

Try the pages without the Pi, on the Mac, with any photo of a face:

```
pip install opencv-python
python3 pi/tests/fake_eye.py photo.jpg
```

Then open <http://localhost:8000/find>. `python3 pi/face_finder.py photo.jpg out.jpg` runs the detector on one photo, and `python3 pi/tests/test_face_finder.py` runs the checks.

## Teach him your toys (mission 7)

<http://marobo.local:8080/toys.html>. No text she has to read. The page comes from the bridge, the learning runs in the eye service next to the camera (`toys.py`).

Tried in a browser with a pretend camera that showed real photos of things in a hand. Not tried with the Pi's camera and real toys.

| Part of the page | What it does |
|---|---|
| Picture with the yellow square | What he sees. He looks only at the square, about 15 cm wide at 35 cm from the eye |
| Big round picture and five dots | What he thinks it is, and how sure he is. A question mark: he does not know it |
| Loudspeaker | He says the name aloud when he recognises a toy |
| Card with the hand | The empty place. Take ten pictures without a toy first, with an empty hand in some of them |
| Plus | A new toy, eight at most |
| Yellow camera button | Hold it and turn the toy: three pictures a second, 40 at most. The small dots count to 20 |
| Red dot | Hold it and say the name. If the brain on the Mac mini is there, it writes the name down as well |
| The toy's picture | Opens the pictures he learned from. Tap one twice to throw it out. Hold the bin to forget the whole toy |

How it works stands at the top of `toys.py`. In short: a finished network turns each picture into 1280 numbers, and he compares new numbers with those of her pictures. Nothing is trained, so a new picture counts at once.

What to expect, from 960 photos of eight things in a hand, taken in six rooms (data set CORe50), taught in one room and tested in the others:

- Five things with 20 pictures each: the right one came first in 95 of 100 looks. With 5 pictures each: 92.
- Shown a thing he was never taught, he claimed to know it in about 2 of 10 single looks. The page averages six looks, which helps.
- He goes by the whole square, so a wall that is in all pictures of one toy becomes part of that toy. That is a good way to fool him, and new pictures in another place repair it.
- Two toys of the same shape and colour are hard.

Controller and voice: "Was ist das?" makes him look and answer. Her toys are kept in `~/marobo/data/toys`, the recorded names in `~/marobo/data/sounds`. These are the only camera pictures that are saved, and they never leave the Pi. Her face can be in one if she holds a toy in front of it.

Checks: `python3 pi/tests/test_toys.py`.

## MaRobo's head (mission 5)

Not run on the real head yet: the head is not built. Everything here was tried with a pretend Uno (`firmware/sim/`) and a pretend camera. The controller part was not tried at all, see below.

### Set up

1. Wire the servo driver: `firmware/WIRING-mission-5.md`.
2. Flash the sketch, 0.2.0 or newer (see "Flash the Uno without unplugging it").
3. From the Mac, in the repo folder. `install.sh` runs again because of the new package and group:

```
scp -r pi site marobo:~/marobo/
ssh -t marobo 'cd ~/marobo/pi && ./install.sh'
```

4. Find the limits of the five servos: `firmware/README.md`, "Head limits". Until then the head only moves between 70 and 110 degrees.

### The head page

<http://marobo.local:8080/head.html>. No text she has to read.

| Part of the page | What it does |
|---|---|
| Big square with a yellow knob | Left and right turns the head, up and down nods it |
| Slider left and right of the square | One eye each. The left slider is the eye on the left as she looks at MaRobo |
| Long slider below | The lower neck joint |
| Three round faces, pink, yellow, blue | Tap: MaRobo makes that face. A dashed circle is a face she has not made yet |
| Small picture button under a face | Tap for the next of eight pictures: happy, sad, curious, sleepy, angry, in love, silly, stars |
| Button with arrows under a face | How fast the head moves into the face: one, two or three arrows |
| Button with the down arrow, in the face's colour | Hold it for a second: the pose the head has now is kept as this face |
| Name field | For the name she gives the face. You type it |
| Top: face in a frame | Following on and off. Pink while on, with a yellow ring while he sees a face |
| Top: target | Back to the rest pose |
| Top: moon | Sleep. The servos get no signal. Any move or face wakes them |
| "For adults" at the bottom | Servo limits, and which way the head turns when it follows |

How she makes a face: move the head with the square and the sliders until it looks right, then hold the down arrow under the pink, yellow or blue face. A slow sad face and a fast happy one are the same kind of thing: a pose and a speed that she chose.

Her faces are kept on the Pi in `~/marobo/data/head.json`, with the settings. Copying `pi/` and `site/` again does not touch that folder. To start over, delete the file and restart the bridge.

### Following

Following needs the eye service from mission 4 on the same Pi. With following on, the bridge listens to the face positions and turns the head, a little with each picture, until the biggest face is in the middle. No picture goes to the bridge, only positions.

- If the head turns away from her: "For adults" on the head page, set "Following, turn" to "the other way".
- Nodding along is off at the start. The same place switches it on, in either direction.
- If nobody is there for three seconds, the head goes slowly back to its rest pose.
- Moving the head by hand on the page ends following.
- A face played while following is on changes the whole pose, and following then goes on from there.

How well it follows on the real head is not known yet. The numbers that set it are at the top of `head.py`: `GAIN` (how hard it corrects), `DEAD_ACROSS` (how far off the middle a face may be before the head moves) and `LOST_AFTER`.

### Game controller

Written from the documentation of the Linux input system. I had no controller to try it with, so expect to adjust the button names.

Pair the 8BitDo SN30 Pro once, on the Pi. As far as I know its manual: switch it on with B + Start (the mode for Android and Linux), then hold the small pair button on top for three seconds until the lights run.

```
bluetoothctl
  scan on              # wait for a line with 8BitDo and its address
  pair XX:XX:XX:XX:XX:XX
  trust XX:XX:XX:XX:XX:XX
  connect XX:XX:XX:XX:XX:XX
  quit
```

After that it connects by itself when it is switched on. The bridge finds it within three seconds and logs `game controller: <name>`.

| Button | Does |
|---|---|
| Y (left) | Face 1, pink |
| X (top) | Face 2, yellow |
| A (right) | Face 3, blue |
| B (bottom) | Rest pose. Also ends programs, sounds and talking |
| Start | Following on and off |
| Select | Sleep |
| L (upper left shoulder) | Hold it and speak |
| R, L2, R2 | Her programs 1, 2 and 3 |
| Cross: up, right, down, left | Her sounds 1 to 4 |
| Left stick | Turns and nods the head while following is off. With motors: drives |
| Right stick | With motors: the head |

Coloured stickers on Y, X and A make the buttons match the faces on the page.

The letters are where 8BitDo prints them. Linux names buttons by position (`BTN_WEST`, `BTN_NORTH`, `BTN_EAST`, `BTN_SOUTH`), and controllers do not agree on which is which. To see what yours sends:

```
sudo systemctl stop marobo-bridge
python3 ~/marobo/pi/gamepad.py        # press each button, it prints the name
sudo systemctl start marobo-bridge
```

Then put the names into `"buttons"` in `~/marobo/data/head.json` and restart the bridge. The file is written the first time a face or a setting is saved. Example:

```
"buttons": {"BTN_WEST": "face1", "BTN_NORTH": "face2", "BTN_EAST": "face3",
            "BTN_SOUTH": "rest", "BTN_START": "follow", "BTN_SELECT": "relax",
            "BTN_TL": "talk", "PAD_UP": "sound1"}
```

A button that is not in the file keeps its job from the table. `"nothing"` takes a job away. The jobs are `face1` to `face3`, `rest`, `follow`, `relax`, `talk`, `sound1` to `sound6`, `program1` to `program3`.

Bluetooth and 2.4 GHz Wi-Fi share one radio on the Pi. If the controller lags, put the Pi on the 5 GHz network.

### When something does not work

| What you see | Look at |
|---|---|
| Status line: "The Uno finds no servo driver" | The four wires between Uno and driver board, `firmware/WIRING-mission-5.md` section 4 |
| The page moves its knobs, the servos do nothing, no error | The servo supply. The Uno cannot tell whether the servos have power |
| A servo hums or gets warm | Its limit is too wide, or the head is too heavy for it. Press the moon, then find the limits again |
| Following is on, the head does not move | `journalctl -u marobo-bridge -f`: "cannot hear the eye" means the service `marobo-eye` is not running |
| The controller does nothing | The bridge log shows each button press and what it did, or "nothing" for a button without a job |

Try it without the hardware, on the Mac: `firmware/sim/README.md` has a pretend Uno for the bridge. `python3 pi/tests/test_head.py` checks the faces, the following and the button handling without any hardware.

## Driving (missions 9 to 13)

<http://marobo.local:8080/drive.html>, or the left stick of the controller. Needs sketch 0.3.0 on the Uno and the motors. Nothing of this has run on real motors yet. Before the first drive: `firmware/README.md`, "Driving", with the order of work and the tests.

| Part of the page | What it does |
|---|---|
| Yellow pad with the pink knob | Drag it to drive, let go to stop |
| Robot from above | A red wall or a red edge lights up when the Uno has stopped him |
| Red square | Stop. Also ends a running program |
| Pink button | He turns until he sees a face and drives to it |
| "For adults" | What the Uno is built into, top speed, distance to a wall, measuring the floor, the time for a quarter turn, and what the sensors see |

As soon as the Uno is set to the bench or the robot, three things change by themselves: the left stick drives and the right stick moves the head, the block editor gets blocks for driving, turning and for each arm, and he understands "Komm zu mir!", "Fahr zurück", "Dreh dich" and "Umarme mich".

Who stops him, from the inside out:

1. The Uno: wall, edge, dead sensor, blocked motor, silence of the Pi.
2. The Pi: a controller that disconnects, a controller that has said nothing for three seconds, a page that closes, B, the talk button, "Stopp", and the end of a program.

Three seconds, because Bluetooth can take up to 20 seconds to notice that a controller is gone. The price: a stick that is held perfectly still counts as gone after three seconds. Moving it a little drives on. The number is `STICK_SILENT` in `drive.py`.

"Komm zu mir!" uses the camera only. It needs light and her face, and it ends when the face fills a fifth of the picture or the front sensor sees something. The numbers at the top of `drive.py` are guesses until he has tracks.

When the battery is low he says that he is hungry.

Checks: `python3 pi/tests/test_drive.py`. Try it without the robot: `python3 firmware/sim/fake_uno.py --robot 1 --wall 900`, see `firmware/sim/README.md`.

### Before the battery goes in: the card

The wiring for the robot cuts the power without warning, and the plan was to run the Pi with a read-only card for that. Her faces, sounds, toys and programs are in `~/marobo/data` and have to stay writable. Files there are written so that a cut leaves the old or the new version, never half of one (`store.py`). For the robot, put `data` on a small partition or USB stick of its own and make only the rest read-only. That is not done yet.

## Her block programs (missions 2, 5 and 11)

<http://marobo.local:8080/blocks.html>. Opened from the Pi, the page only builds the program. The Pi keeps it and runs it (`programs.py`). A program therefore goes on when the page is closed or the tablet sleeps. It ends with the stop button, with B on the controller, when somebody starts to talk with him, or after ten minutes.

Tried in a browser with a pretend Uno and a pretend camera. Not tried with the real head.

| Part of the page | What it does |
|---|---|
| Six coloured squares on the right | Six programs. Tap one to open it. Dashed: still empty. What is on the page is kept by itself |
| The open square, tapped again | Another picture for it |
| Name field | You type it. The language model uses it: "Mach den Tassentanz!" |
| Play and stop | The block that is running lights up |

| Block | Does |
|---|---|
| Yellow arm | Arm up, arm down |
| Grey face, arrows, target | One of her three faces. Look somewhere. Nod or shake the head. Follow a face, or stop |
| Orange loudspeaker, speech bubble | One of her six sounds. Say a German sentence that you type |
| Blue hourglass, green arrow | Wait. Repeat |
| Teal eye with a round top | Each time he sees this: a face, or one of the toys she taught him. The program then stays awake until she stops it |
| Teal hourglass with eye | Wait until he sees this |
| Teal eye with two mouths | If he sees it now, the upper blocks. If not, the lower ones |
| Pink tracks | Drive, or turn on the spot. One dot short, three dots long. Only with motors |

New toys and sounds appear in the menus when the page is loaded again.

On the controller, R starts program 1, L2 program 2 and R2 program 3. Change that in `head.json` as described below: `program1` to `program3`.

A program that was built before this version and was kept in the browser moves into the first square when the page is opened from the Pi for the first time.

Without the Pi (the Uno on the Mac, or the public website) the page works as before: the arm blocks move the arm, the new blocks only wait a moment.

Checks: `python3 pi/tests/test_programs.py`. The programs are files in `~/marobo/data/programs`.

## MaRobo's voice (missions 6 and 13)

Tried with real speech recognition, a real language model and the real German voice on another computer. Not tried on the Pi: the amplifier, the speaker, the USB microphone, and a child's voice.

### Set up

1. Wire the amplifier with the power off: VIN to pin 4, GND to pin 6, BCLK to pin 12, LRC to pin 35, DIN to pin 40. The speaker goes to + and -. The microphone goes into a USB socket.
2. From the Mac, in the repo folder:

```
scp -r pi site marobo:~/marobo/
ssh -t marobo 'cd ~/marobo/pi && ./install.sh && ./install-voice.sh'
ssh -t marobo 'sudo reboot'
```

`install-voice.sh` switches the amplifier on in `/boot/firmware/config.txt`, installs [Piper](https://github.com/OHF-Voice/piper1-gpl) into a folder of its own and downloads the German voice "thorsten". After the restart, `ssh marobo 'python3 ~/marobo/pi/sound.py'` shows the speaker and the microphone it found.

3. For talking, set up the brain on the Mac mini: `brain/README.md`. Her six sounds work without it.

### The voice page

<http://marobo.local:8080/voice.html>. No text she has to read.

| Part of the page | What it does |
|---|---|
| Big yellow button | Hold it and speak. Pink with an ear: he listens. Three dots: he thinks. Green: he speaks |
| Six coloured squares | Tap: MaRobo plays her sound. Dashed: nothing recorded yet |
| Red dot | Hold it and make a sound. Let go, and he plays it back. Silence at both ends is cut off. A slip of the finger does not wipe the old sound |
| Small picture button | Another picture for the sound |
| Name field | You type it. The language model uses the name: "Mach die Hupe!" |
| "For adults" at the bottom | Volume, what is missing, and a line to ask him in writing |

The recording runs through MaRobo's own microphone. A browser would give a page the computer's microphone only over HTTPS.

Her sounds are kept in `~/marobo/data/sounds`. What she says to him is never written to the card.

### How he sounds

`~/marobo/data/voice.json`, for example `{"pitch": 1.3, "slow": 1.1}`, then restart the bridge. Pitch 1.0 is the voice as recorded, 1.18 is the default, higher is more like a small robot.

### When something does not work

| What you see | Look at |
|---|---|
| "No speaker found" | `aplay -l` on the Pi has to list MAX98357A. If not: restart after `install-voice.sh`, then the three signal wires |
| "No microphone found" | The mute switch, then `arecord -l` |
| He says "Mein Gehirn ist gerade nicht da" | The voice page, "For adults", says why |
| He always hears nothing | Speak closer. Record a sound on the page to hear how loud the microphone is |

Try it without the hardware: `python3 pi/tests/test_voice.py`.

## Network

The bridge has no password. Anyone on the home network can open the pages, drive him, move the arms and the head and use the microphone while a button on the page is held. Websites from elsewhere that are open in a browser at home cannot: the bridge accepts only its own pages. Do not forward port 8080 to the internet.

MIT licence, written from scratch for this project.
