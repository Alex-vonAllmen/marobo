# MaRobo on the Raspberry Pi

`bridge.py` runs on the Pi. It serves the website, block editor included, and passes the editor's commands to the Arduino Uno on the Pi's USB port. The page then works from any computer, tablet or phone on the home network, in any browser. Web Serial is not needed.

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

The block editor saves her program in the browser, per address. A program saved at `oscar.local:8080` does not show up at `marobo.local:8080`; rebuild it, it is a few blocks.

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

The script installs `python3-aiohttp` and `python3-serial` with apt, adds your user to the `dialout` group for the serial port, and sets up the service `marobo-bridge`, which starts at boot.

Then plug the Uno into the Pi and open <http://marobo.local:8080/blocks.html>.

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

The log shows each command (`> UP`) and each answer (`< DONE 115`). A `< READY` in the middle of a program means the Uno restarted.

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

`eye_stream.py` streams the camera to <http://marobo.local:8000> as a mirror image and looks for faces in it. Nothing is recorded or saved. Both pages have no text.

| Address | Mission | What she does there |
|---|---|---|
| <http://marobo.local:8000> | 3 | Looks through the eye and zooms in. Tap the picture to zoom in on that spot, the big + and − buttons zoom in and out, the pink round arrow goes back to the whole picture. The dots at the bottom show how far in she is. At the last two steps every camera pixel is a sharp square |
| <http://marobo.local:8000/find> | 4 | Hide and seek. A pink box follows her face. The eye at the top left is open and yellow while MaRobo sees a face, and shut and grey while he does not |

The round yellow button at the bottom left of each page leads to the other one.

Install it as a service that starts at boot, from the Mac in the repo folder. Run the same two lines again after every update of `pi/`:

```
scp -r pi marobo:~/marobo/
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

The bridge has no password. Anyone on the home network can open the page and move the arm. Do not forward port 8080 to the internet.

MIT licence, written from scratch for this project.
