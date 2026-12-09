# Oscar on the Raspberry Pi

`bridge.py` runs on the Pi. It serves the website, block editor included, and passes the editor's commands to the Arduino Uno on the Pi's USB port. The page then works from any computer, tablet or phone on the home network, in any browser. Web Serial is not needed.

```
browser  --WebSocket /ws-->  bridge.py on the Pi  --USB serial 115200-->  Uno
```

The commands are the same as with the Uno on the Mac (see `firmware/README.md`). The block programs do not change.

## Install

From the Mac, in the repo folder. `oscar` is an SSH host alias for the Pi. If it is not set up yet, add this to `~/.ssh/config` on the Mac, with your user name on the Pi:

```
Host oscar
  HostName oscar.local
  User your-user-on-the-pi
```

Then:

```
ssh oscar 'mkdir -p ~/oscar'
scp -r pi site oscar:~/oscar/
ssh -t oscar 'cd ~/oscar/pi && chmod +x install.sh && ./install.sh'
```

The script installs `python3-aiohttp` and `python3-serial` with apt, adds your user to the `dialout` group for the serial port, and sets up the service `oscar-bridge`, which starts at boot.

Then plug the Uno into the Pi and open <http://oscar.local:8080/blocks.html>.

## Update after changes

```
scp -r pi site oscar:~/oscar/
ssh oscar 'sudo systemctl restart oscar-bridge'
```

## When something does not work

| What | Command on the Pi |
|---|---|
| Live log, every line to and from the Uno | `journalctl -u oscar-bridge -f` |
| Is it running? | `systemctl status oscar-bridge` |
| Restart | `sudo systemctl restart oscar-bridge` |
| Does the Pi see the Uno? | `ls /dev/serial/by-id/` |

The log shows each command (`> UP`) and each answer (`< DONE 115`). A `< READY` in the middle of a program means the Uno restarted.

Only one program can hold the Uno's port. While the bridge runs, nothing else on the Pi can use it.

## Flash the Uno without unplugging it

1. On the Mac, in the Arduino IDE: Sketch > Export Compiled Binary. The file lands in `firmware/oscar-uno/build/arduino.avr.uno/oscar-uno.ino.hex`.
2. Copy it over and flash:

```
scp firmware/oscar-uno/build/arduino.avr.uno/oscar-uno.ino.hex oscar:~/oscar/
ssh -t oscar '~/oscar/pi/flash.sh ~/oscar/oscar-uno.ino.hex'
```

`flash.sh` installs avrdude the first time, stops the bridge, flashes, and starts the bridge again.

Port 8080, because `eye_stream.py` (mission 3) uses 8000. Both can run at the same time.

The bridge has no password. Anyone on the home network can open the page and move the arm. Do not forward port 8080 to the internet.

MIT licence, written from scratch for this project.
