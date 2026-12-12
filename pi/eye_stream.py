#!/usr/bin/env python3
"""MaRobo's eye: live camera picture in the browser (mission 3).

Runs on the Pi as the service marobo-eye (see install-eye.sh), or by hand:
    python3 ~/marobo/pi/eye_stream.py [--port 8000] [--no-mirror] [--rotate 180]
Open in any browser on the home network: http://marobo.local:8000

The page has no text, so she can use it without reading:
  - tap the picture: zoom in on that spot (2x per tap)
  - big + and - buttons: zoom in and out
  - round arrow button: back to the whole picture
  - the dots at the bottom show how far in she is
At the last steps each camera pixel is drawn as a sharp square, which is the
point of mission 3: a camera picture is made of small squares.

Local network only. Nothing is recorded or saved; frames exist only in memory.
Only one program can use the camera. Stop the service before running this by
hand: sudo systemctl stop marobo-eye
MIT licence, see LICENSE in the repository.
"""
import argparse
import io
import logging
from http import server
from socketserver import ThreadingMixIn
from threading import Condition

from libcamera import Transform, controls
from picamera2 import Picamera2
from picamera2.encoders import JpegEncoder
from picamera2.outputs import FileOutput

SIZE = (1280, 720)
MAX_ZOOM = 16  # at 16x one camera pixel is about 15 to 20 screen pixels wide

PAGE = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, user-scalable=no">
<title>MaRobo's eye</title>
<style>
:root{--yellow:#FEC600;--pink:#F5547C;--ink:#1a1a1a}
html,body{margin:0;height:100%;background:var(--ink);overflow:hidden;
  -webkit-user-select:none;user-select:none;-webkit-tap-highlight-color:transparent}
#view{position:fixed;inset:0;overflow:hidden;cursor:zoom-in;touch-action:none}
#eye{position:absolute;left:0;top:0;max-width:none;
  image-rendering:crisp-edges;image-rendering:pixelated}
#eye.moving{transition:left .35s ease,top .35s ease,width .35s ease,height .35s ease}
.btns{position:fixed;right:24px;bottom:24px;display:flex;flex-direction:column;gap:18px}
button{width:96px;height:96px;border-radius:50%;border:6px solid var(--ink);
  background:var(--yellow);color:var(--ink);font:900 64px/1 system-ui,sans-serif;
  box-shadow:0 4px 0 rgba(0,0,0,.45);cursor:pointer;padding:0}
button:active{transform:translateY(3px);box-shadow:0 1px 0 rgba(0,0,0,.45)}
#home{background:var(--pink);font-size:52px}
#dots{position:fixed;left:50%;bottom:28px;transform:translateX(-50%);display:flex;gap:14px}
#dots i{width:22px;height:22px;border-radius:50%;background:rgba(255,255,255,.25)}
#dots i.on{background:var(--pink)}
</style></head>
<body>
<div id="view"><img id="eye" src="/stream.mjpg" alt="MaRobo's eye" draggable="false"></div>
<div id="dots"></div>
<div class="btns">
  <button id="in" aria-label="Zoom in">+</button>
  <button id="out" aria-label="Zoom out">&minus;</button>
  <button id="home" aria-label="Whole picture">&#8634;</button>
</div>
<script>
const W0 = __W__, H0 = __H__, MAX = __MAX__;
const view = document.getElementById('view'), eye = document.getElementById('eye');
const dots = document.getElementById('dots');
const steps = [];
for (let z = 1; z <= MAX; z *= 2) steps.push(z);
steps.forEach(() => dots.appendChild(document.createElement('i')));
let step = 0, fx = 0.5, fy = 0.5;

function layout(animate) {
  eye.classList.toggle('moving', !!animate);
  const W = innerWidth, H = innerHeight;
  const base = Math.min(W / W0, H / H0);
  const w = W0 * base * steps[step], h = H0 * base * steps[step];
  let left = W / 2 - fx * w, top = H / 2 - fy * h;
  left = w <= W ? (W - w) / 2 : Math.min(0, Math.max(W - w, left));
  top = h <= H ? (H - h) / 2 : Math.min(0, Math.max(H - h, top));
  // keep the focus point where the picture really is after clamping
  fx = (W / 2 - left) / w; fy = (H / 2 - top) / h;
  Object.assign(eye.style, {width: w + 'px', height: h + 'px', left: left + 'px', top: top + 'px'});
  [...dots.children].forEach((d, i) => d.classList.toggle('on', i <= step));
  view.style.cursor = step < steps.length - 1 ? 'zoom-in' : 'default';
}
function zoom(delta) {
  step = Math.max(0, Math.min(steps.length - 1, step + delta));
  if (step === 0) { fx = 0.5; fy = 0.5; }
  layout(true);
}
view.addEventListener('click', e => {
  if (step >= steps.length - 1) return;
  const r = eye.getBoundingClientRect();
  fx = (e.clientX - r.left) / r.width; fy = (e.clientY - r.top) / r.height;
  zoom(1);
});
document.getElementById('in').onclick = () => zoom(1);
document.getElementById('out').onclick = () => zoom(-1);
document.getElementById('home').onclick = () => zoom(-steps.length);
addEventListener('keydown', e => {
  if (e.key === '+' || e.key === '=') zoom(1);
  if (e.key === '-') zoom(-1);
  if (e.key === '0' || e.key === 'Escape') zoom(-steps.length);
});
addEventListener('resize', () => layout(false));
// If the Pi restarts, pick the picture up again by itself.
eye.addEventListener('error', () => setTimeout(() => { eye.src = '/stream.mjpg?' + Date.now(); }, 2000));
layout(false);
</script>
</body></html>
"""
PAGE = (PAGE.replace("__W__", str(SIZE[0])).replace("__H__", str(SIZE[1]))
        .replace("__MAX__", str(MAX_ZOOM)).encode())


class Frames(io.BufferedIOBase):
    def __init__(self):
        self.frame = None
        self.condition = Condition()

    def write(self, buf):
        with self.condition:
            self.frame = buf
            self.condition.notify_all()


class Handler(server.BaseHTTPRequestHandler):
    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path in ("/", "/index.html"):
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(PAGE)))
            self.end_headers()
            self.wfile.write(PAGE)
        elif path == "/stream.mjpg":
            self.send_response(200)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=FRAME")
            self.end_headers()
            try:
                while True:
                    with frames.condition:
                        frames.condition.wait()
                        frame = frames.frame
                    self.wfile.write(b"--FRAME\r\n")
                    self.send_header("Content-Type", "image/jpeg")
                    self.send_header("Content-Length", str(len(frame)))
                    self.end_headers()
                    self.wfile.write(frame)
                    self.wfile.write(b"\r\n")
            except (BrokenPipeError, ConnectionResetError):
                pass  # browser tab closed
        else:
            self.send_error(404)

    def log_message(self, fmt, *args):
        logging.info("%s %s", self.client_address[0], fmt % args)


class Server(ThreadingMixIn, server.HTTPServer):
    allow_reuse_address = True
    daemon_threads = True


parser = argparse.ArgumentParser(description="MaRobo's eye: live camera picture in the browser")
parser.add_argument("--port", type=int, default=8000)
parser.add_argument("--no-mirror", action="store_true",
                    help="show the picture the way the camera sees it, not as a mirror image")
parser.add_argument("--rotate", type=int, choices=(0, 180), default=0,
                    help="180 if the camera sits upside down in the eye")
args = parser.parse_args()

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
frames = Frames()

mirror = not args.no_mirror  # a mirror image, like looking into a mirror
upside_down = args.rotate == 180
cam = Picamera2()
cam.configure(cam.create_video_configuration(
    main={"size": SIZE},
    sensor={"output_size": (2304, 1296)},  # full field of view
    transform=Transform(hflip=mirror != upside_down, vflip=upside_down),
))
cam.set_controls({"AfMode": controls.AfModeEnum.Continuous})
cam.start_recording(JpegEncoder(q=80), FileOutput(frames))

try:
    logging.info("MaRobo's eye is open: http://marobo.local:%d", args.port)
    Server(("", args.port), Handler).serve_forever()
except KeyboardInterrupt:
    pass
finally:
    cam.stop_recording()
    logging.info("MaRobo's eye is closed")
