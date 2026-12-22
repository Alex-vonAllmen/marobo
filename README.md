# MaRobo

Build log, plan and files for MaRobo, a 3D-printed, tank-tracked Wall-E replica with a brain a child can talk to and teach.

The robot body follows [chillibasket's open-source Wall-E replica](https://wired.chillibasket.com/3d-printed-wall-e/). This project adds three AI layers on top: face following, a voice loop with a language model, and a game in which a child teaches the robot to recognise her toys.

Website: `https://marobo.vonallmen.co` (not live yet).

## What is in this repository

| Path | Content |
|---|---|
| `site/` | The website. Hand-written HTML pages, one stylesheet, no build step |
| `site/log.html` | Build log. New entries go at the top, from the template in the comment |
| `site/files/` | Our own files: fit model picture, component boxes (STEP), CadQuery script, assembly drawings for the arm (mission 2), the camera eye (mission 3) and the head and neck on the desk stand (missions 3 to 5), and the wiring sheets for missions 2 and 5 (PDF) |
| `site/photos/` | Build photos, one folder per date, prepared with `tools/prep_photos.py` |
| `site/blocks.html` | MaRobo's block editor: picture blocks, for arm, head, sounds and toys. The Pi keeps six programs and runs them. Without the Pi it moves the arm over Web Serial (Chrome or Edge) |
| `site/head.html` | MaRobo's head: she moves it, keeps three faces and plays them (mission 5). Works when the Pi serves it |
| `site/voice.html` | MaRobo's voice: her six sounds and the talk button (missions 6 and 13). Works when the Pi serves it |
| `site/toys.html` | The teach game: she shows MaRobo her toys and sees what he learned from (mission 7). Works when the Pi serves it |
| `site/drive.html` | Driving with a pad, and the settings for motors and distance sensors (missions 9 to 12). Works when the Pi serves it |
| `brain/` | Code for the Mac mini at home: speech to text and the language model, both local. `brain/README.md` has the install steps |
| `pi/` | Code for the Raspberry Pi. The bridge serves the site, passes the pages' commands to the Uno, keeps her faces and sounds, makes the head follow a face, reads the game controller, runs her block programs drives him and lets her talk with him. The eye streams the camera picture, finds faces in it and learns her toys (missions 3, 4 and 7). `pi/README.md` has the install steps |
| `site/assets/` | Stylesheet, fonts (served from the site), the script that shows the latest log entries on the home page |
| `tools/prep_photos.py` | Resizes photos and removes all metadata, including location |
| `deploy/` | Notes for hosting on the server |
| `firmware/` | Arduino code. `firmware/README.md` has wiring, flashing and the command list |
| `deploy/deploy.yml` | GitHub Actions workflow that copies `site/` to the server. Manual trigger only. Moves to `.github/workflows/` once the server is ready |

The Arduino sketch is in `firmware/marobo-uno/`: the arm from mission 2, the head servos from mission 5, and motors, distance sensors, battery and both arms for missions 9 to 12. `firmware/sim/` runs the same sketch on a laptop, with checks.

## View the site locally

```
cd site && python3 -m http.server 8000
```

Then open <http://localhost:8000>. Opening `site/index.html` directly from disk also works, except that the home page then shows a link to the build log instead of the latest entries.

The site makes no requests to other servers.

## Rules for the content

- No name or age of my daughter, and no photo, video or recording of her.
- Location data removed from every photo before it is committed.
- No private file paths, no email address.
- Other people's CAD files are linked, not copied, unless their licence allows it and the licence is stated next to the file.

## Credits

- [chillibasket](https://wired.chillibasket.com/3d-printed-wall-e/) designed the robot and published the CAD files. His [Arduino and web interface code](https://github.com/chillibasket/walle-replica) (GPL-3.0) is not used here. The pin and channel order follows his wiring.
- The remixes used are by JaZzMaN251, ZDC, dmdiego, Guenter, Fendermann and rene1960, listed with links and licences on the site's design changes page.
- [WALL-E-DORA](https://mneuhaus.github.io/wall-e-dora) by mneuhaus is a more advanced build in the same lineage, and the source of the rear battery flap and front power button ideas.
- [Blockly](https://github.com/google/blockly) by Google, Apache License 2.0, in `site/assets/vendor/blockly/`.
- [OpenCV](https://opencv.org) (Apache License 2.0) finds the faces. The face detection model YuNet is by Shiqi Yu and others, MIT licence, in `pi/models/` with its licence file. Toys are recognised with MobileNetV2 from the OpenCV model zoo, Apache License 2.0, sources in `pi/models/README.md`.
- [VL53L0X library](https://github.com/pololu/vl53l0x-arduino) by Pololu reads the distance sensors. It is installed in the Arduino IDE, not copied.
- [whisper.cpp](https://github.com/ggml-org/whisper.cpp) (MIT) and [Ollama](https://ollama.com) (MIT) run on the Mac mini, [Piper](https://github.com/OHF-Voice/piper1-gpl) (GPL-3.0) with the voice "thorsten" (CC0) on the Pi. They are installed, not copied.
- Font: Geist by Vercel, SIL Open Font License 1.1. Look based on the Grounded Precision design system, with Sunflower Yellow and Hot Pink from the build.

## Licence

MIT for the site's text and pictures and for CAD files and code made from scratch for this project. See [LICENSE](LICENSE) for the scope: parts derived from other people's files keep their original licence.

## Disclaimer

This is an unofficial fan build and a personal project. WALL-E is a character owned by Disney and Pixar. This project is not affiliated with or endorsed by either company.
