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

## MaRobo's eye (mission 3)

`eye_stream.py` streams the camera to <http://marobo.local:8000> as a mirror image. Nothing is recorded or saved. The page has no text: tap the picture to zoom in on that spot, the big + and − buttons zoom in and out, the pink round arrow goes back to the whole picture. The dots at the bottom show how far in she is. At the last two steps every camera pixel is a sharp square.

Install it as a service that starts at boot, from the Mac in the repo folder:

```
scp -r pi marobo:~/marobo/
ssh -t marobo 'cd ~/marobo/pi && chmod +x install-eye.sh && ./install-eye.sh'
```

If the camera sits upside down in the eye, run `./install-eye.sh --rotate 180` instead. `--no-mirror` shows the picture the way the camera sees it.

Only one program can use the camera. To run `eye_stream.py` by hand, stop the service first: `sudo systemctl stop marobo-eye`. Face detection in mission 4 needs the camera too, so it will take over this service rather than run beside it.

| What | Command on the Pi |
|---|---|
| Live log | `journalctl -u marobo-eye -f` |
| Restart | `sudo systemctl restart marobo-eye` |
| Does the Pi see the camera? | `rpicam-hello --list-cameras` |

The bridge has no password. Anyone on the home network can open the page and move the arm. Do not forward port 8080 to the internet.

MIT licence, written from scratch for this project.
