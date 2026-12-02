# Builds the public 3D model page for oscar.vonallmen.co from the working viewer (site/index.html).
# The site allows only scripts, styles and fonts served from itself: no inline script, no inline style, no import map.
import re, shutil
src = open('site/index.html').read()
css = re.search(r'<style>(.*?)</style>', src, re.S).group(1)
js = re.search(r'<script type="module">(.*?)</script>', src, re.S).group(1)
body = re.search(r'<body>(.*?)<script type="importmap">', src, re.S).group(1)
FONTS = '''@font-face { font-family: "Geist"; font-style: normal; font-display: swap; font-weight: 400; src: url("fonts/geist-sans-latin-400-normal.woff2") format("woff2"); }
@font-face { font-family: "Geist"; font-style: normal; font-display: swap; font-weight: 500; src: url("fonts/geist-sans-latin-500-normal.woff2") format("woff2"); }
@font-face { font-family: "Geist"; font-style: normal; font-display: swap; font-weight: 600; src: url("fonts/geist-sans-latin-600-normal.woff2") format("woff2"); }
@font-face { font-family: "Geist Mono"; font-style: normal; font-display: swap; font-weight: 400; src: url("fonts/geist-mono-latin-400-normal.woff2") format("woff2"); }
@font-face { font-family: "Geist Mono"; font-style: normal; font-display: swap; font-weight: 500; src: url("fonts/geist-mono-latin-500-normal.woff2") format("woff2"); }
'''
css = '/* Oscar the Bot: styles of the 3D model page only. A one-screen tool, so it does not use site.css.\n   Same palette and typeface as the rest of the site. */\n' + FONTS + css.split('*/', 1)[1]
css += '''
.gap-top { margin-top: 10px; }
.back { display: inline-block; margin-bottom: 8px; color: var(--link); font-size: 13px; text-decoration: none; }
.back:hover { text-decoration: underline; }
.plate { background: var(--pink); color: var(--on-colour); font-family: var(--f-mono); font-weight: 500; padding: 1px 6px; border-radius: 3px; letter-spacing: 0.04em; }
#start { position: absolute; inset: 0; display: grid; place-items: center; text-align: center; padding: 24px; }
#start div { max-width: 420px; }
#start p { color: var(--muted); margin: 10px 0 0; font-size: 13px; }
.btn.big { font-size: 15px; padding: 10px 18px; background: var(--sun); color: var(--on-colour); border-color: var(--sun); font-weight: 500; }
.foot { padding: 12px 16px 20px; color: var(--muted); font-size: 12px; }
.foot p { margin: 0 0 6px; } .foot a, details.notes a, .fp a { color: var(--link); }
'''
# --- page text for the public ---
def sub(pat, rep, s, n=1, flags=re.S):
    out, k = re.subn(pat, rep, s, count=n, flags=flags); assert k == n, pat; return out
body = sub(r'<header>.*?<div class="kpis">', '''<header>
    <a class="back" href="index.html">&larr; <span class="plate">OSCAR</span> the Bot</a>
    <h1>3D model</h1>
    <p>The whole robot as it stands on 2 December 2026: chillibasket's Wall-E with the community remixes and our own changes. Click a part to see whose design it is. Units are millimetres.</p>
    <div class="kpis">''', body)
body = sub(r'<span>CAD still open</span>', '<span>change still to design</span>', body)
body = sub(r'<section>\s*<h2>Front panel</h2>.*?</section>', '''<section>
    <h2>Front panel</h2>
    <p class="fp">Our change: a power button under the grille and a small screen in the charge meter window. The screen sits in its own holder, which hooks in from behind. No screws, no glue.</p>
    <p class="fp"><button class="btn" id="fp-show">Show only the front panel parts</button></p>
  </section>''', body)
body = sub(r'<section>\s*<h2>Bow</h2>.*?</section>', '''<section>
    <h2>Bow</h2>
    <p class="fp">A Hot Pink bow on the head. It is two halves, one on each eye, so each half moves with its eye and the bow still looks whole from the front.</p>
    <p class="fp"><button class="btn" id="bow-show">Show only the head</button></p>
  </section>''', body)
body = sub(r'<div class="row" style="margin-top:10px">', '<div class="row gap-top">', body)
body = sub(r'<details class="notes">.*?</details>', '''<details class="notes"><summary>What you are looking at, and whose work it is</summary>
      <ul>
        <li>Grey parts are chillibasket's design, in their assembled positions. His files are under CC BY.</li>
        <li>Blue parts are community remixes: rene1960's neck and eye backs, ZDC's head centre and eye linkages, dmdiego's wheel frames and pinions, JaZzMaN251's soft track links. Each keeps its own licence, shown when you click it.</li>
        <li>Purple and green parts are chillibasket's parts that we changed or merged into one piece.</li>
        <li>Dark pink parts are designed from scratch for Oscar, under the MIT licence.</li>
        <li>Bought parts are simplified. The Raspberry Pi, the camera, the motors and the boards are plain boxes of their outer size. The power button, the screen, the converter and the battery are simple models we drew ourselves. Positions inside the body are not final.</li>
        <li>The battery holder comes from a model without a stated licence, so it is a plain block too.</li>
        <li>Not in the model yet: wiring, distance sensors, microphone, the tray that will hold the electronics.</li>
      </ul>
      <p class="fp"><a href="credits.html">Credits and licences</a> &middot; <a href="design.html">Design changes</a></p>
    </details>''', body)
body = sub(r'<div id="tree" aria-label="Parts"></div>', '''<div id="tree" aria-label="Parts"></div>
  <div class="foot">
    <p>This is an unofficial fan build and a personal project. WALL-E is a character owned by Disney and Pixar. This site is not affiliated with or endorsed by either company.</p>
    <p>The model is a collection. Every part keeps the licence of its designer. <a href="credits.html#licence">Licences</a></p>
  </div>''', body)
body = sub(r'<div id="load">Loading the model</div>', '''<div id="start"><div><button class="btn big" id="start-btn">Load the 3D model</button><p>About 1.2 MB. It runs in your browser, nothing is loaded from other servers.</p></div></div>''', body)
# --- script ---
js = sub(r"import \* as THREE from 'three';", "import * as THREE from './three.module.min.js';", js)
js = sub(r"from '\./lib/OrbitControls\.js'", "from './OrbitControls.js'", js)
js = sub(r"  part: .*?\n  new: .*?\n", "  bought:      { label: 'Bought part, simplified', color: '#6D7A86' },\n", js)
js = sub(r"label: 'Remix, drawn as stock'", "label: 'Remix, simplified'", js)
js = sub(r"label: 'CAD change open'", "label: 'Change still to design'", js)
js = sub(r"label: 'Hardware from stock file'", "label: 'Screws and small hardware'", js)
js = sub(r"fetch\('\./model\.json'\)", "fetch(new URL('./oscar-model.json', import.meta.url))", js)
js = sub(r"throw new Error\('model\.json ' \+ res\.status\)", "throw new Error('status ' + res.status)", js)
js = sub(r"b\.innerHTML = `<span class=\"dot\" style=\"background:\$\{s\.color\}\"></span>\$\{s\.label\} <i>\$\{n\}</i>`;",
         "const dt = document.createElement('span'); dt.className = 'dot'; dt.style.background = s.color; const ct = document.createElement('i'); ct.textContent = n; b.append(dt, ' ' + s.label + ' ', ct);", js)
js = sub(r"'own', 'part', 'new'\]", "'own']", js)
js = sub(r"p\.status === 'new' \? 'Bought part'", "p.status === 'bought' ? 'Bought part'", js)
js = sub(r"\$\('load'\)\.remove\(\);", "$('start').remove();", js)
js = sub(r"load\(\)\.catch\(err => \{ \$\('load'\)\.textContent = 'The model could not be loaded: ' \+ err\.message; \}\);",
         "$('start-btn').onclick = () => { const s = $('start').firstElementChild; s.textContent = 'Loading the model'; load().catch(err => { s.textContent = 'The model could not be loaded: ' + err.message; }); };", js)
assert 'innerHTML' not in js and 'style=' not in body, 'inline style left'
js = '// Oscar the Bot: 3D model viewer. Uses three.js (MIT licence), served from this site.\n' + js.lstrip('\n')
html = '''<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>3D model | Oscar the Bot</title>
<meta name="description" content="Oscar in 3D: chillibasket's Wall-E with the community remixes and our own changes. Turn it, cut it open, and see whose design each part is.">
<link rel="preload" href="assets/fonts/geist-sans-latin-400-normal.woff2" as="font" type="font/woff2" crossorigin>
<link rel="icon" href="assets/icons/favicon.svg" type="image/svg+xml">
<link rel="icon" href="assets/icons/favicon-32.png" sizes="32x32" type="image/png">
<link rel="apple-touch-icon" href="assets/icons/apple-touch-icon.png">
<link rel="stylesheet" href="assets/model.css">
</head>
<body>''' + body.rstrip() + '\n<script type="module" src="assets/model/viewer.js"></script>\n</body>\n</html>\n'
open('pub/model.html', 'w').write(html); open('pub/assets/model.css', 'w').write(css); open('pub/assets/model/viewer.js', 'w').write(js)
shutil.copy('site/lib/three.module.min.js', 'pub/assets/model/three.module.min.js')
oc = open('site/lib/OrbitControls.js').read(); assert oc.count("} from 'three';") == 1
open('pub/assets/model/OrbitControls.js', 'w').write('// three.js OrbitControls (MIT licence). One change for this site: the import path below, because the site allows no import map.\n' + oc.replace("} from 'three';", "} from './three.module.min.js';"))
print('ok', len(html), len(css), len(js)); print(re.findall(r"from '[^']*'", js)[:4], re.search(r'license[^\n]{0,80}', open('site/lib/three.module.min.js').read()[:400], re.I))
