# Public version of the web model for marobo.vonallmen.co.
# Bought parts and the MakerWorld holder become plain boxes, working notes are dropped, every part gets a credit line.
import json, base64, numpy as np, collections
d = json.load(open('site/model.json')); raw = base64.b64decode(d['bin']); G = d['geoms']
def verts(g):
    q = np.frombuffer(raw, dtype='<u2', count=g['vn']*3, offset=g['vo']).reshape(-1, 3).astype(float)
    return np.array(g['mn']) + q / 65535.0 * np.array(g['ext'])
def bbox(p):
    v = verts(G[p['geom']])
    if p.get('matrix'):
        m = np.array(p['matrix'], float).reshape(4, 4); v = v @ m[:3, :3].T + m[:3, 3]
    return np.r_[v.min(0), v.max(0)]
out_bin = bytearray(); geoms = {}; parts = []
def pad():
    while len(out_bin) % 4: out_bin.append(0)
def copy_geom(gid):
    if gid in geoms: return
    g = G[gid]; pad(); vo = len(out_bin); out_bin.extend(raw[g['vo']:g['vo'] + g['vn']*6]); pad(); io = len(out_bin)
    out_bin.extend(raw[g['io']:g['io'] + g['inn'] * (4 if g['i32'] else 2)]); geoms[gid] = dict(g, vo=vo, io=io)
BOX_I = np.array([0,2,1, 1,2,3, 4,5,6, 5,7,6, 0,1,4, 1,5,4, 2,6,3, 3,6,7, 0,4,2, 2,4,6, 1,3,5, 3,7,5], dtype='<u2')
def box_geom(gid, b):
    q = np.array([[x, y, z] for z in (0, 65535) for y in (0, 65535) for x in (0, 65535)], dtype='<u2')
    pad(); vo = len(out_bin); out_bin.extend(q.tobytes()); pad(); io = len(out_bin); out_bin.extend(BOX_I.tobytes())
    geoms[gid] = dict(vo=vo, vn=8, io=io, inn=36, i32=False, mn=[round(float(x), 2) for x in b[:3]], ext=[round(float(x), 2) for x in (b[3:] - b[:3])])
CB = 'Design: chillibasket, CC BY.'
def credit(p):
    n, s = p['name'], p['status']
    if 'MakerWorld' in n or n == 'battery pin holder': return 'From MakerWorld model 449236. No licence is stated there, so it is shown as a plain block.'
    if s == 'own': return 'Designed for MaRobo. MIT licence.'
    if s == 'mod': return 'chillibasket part (CC BY), changed for MaRobo.'
    if s == 'merged': return 'chillibasket parts (CC BY), merged into one piece for MaRobo.'
    if s in ('remix', 'remix_stock'):
        if 'dmdiego' in n: return 'Remix by dmdiego, CC BY.'
        if 'ZDC' in n: return 'Remix by ZDC, CC BY.'
        if 'TPU' in n: return 'Remix by JaZzMaN251, CC BY-SA.'
        if n.startswith(('neck-', 'eye-back')): return 'Remix by rene1960, CC BY.'
        raise SystemExit('no credit for ' + n)
    return CB
DROP = {'HAT reserve (empty)'}
# Drawn by us from data sheets or measurements, no maker CAD inside: shown as modelled.
OWN_DRAWN = {'Power switch 701930': 'Bought part. Drawn by us from its data sheet.', 'TFT picture area': 'The picture area of the screen.', 'Buck converter 5 V 8 A': 'Bought part. Simple block model drawn by us.', 'Bosch GBA 12V 3.0Ah': 'Bought part. Shape modelled by us from the battery itself.'}
bought = collections.defaultdict(list)
for p in d['parts']:
    if p['name'] in DROP: continue
    if p['name'] in OWN_DRAWN:
        copy_geom(p['geom']); q = {k: p[k] for k in ('name', 'group', 'printed', 'color', 'geom', 'matrix', 'tag', 'opacity') if k in p}; q['status'] = 'bought'; q['note'] = OWN_DRAWN[p['name']]; parts.append(q); continue
    if p['status'] in ('part', 'new') or 'MakerWorld' in p['name']: bought[p['name']].append(p); continue
    copy_geom(p['geom']); q = {k: p[k] for k in ('name', 'group', 'status', 'printed', 'color', 'geom', 'matrix', 'tag', 'opacity') if k in p}; q['note'] = credit(p); parts.append(q)
k = 0
for name, ps in bought.items():
    bs = [bbox(p) for p in ps]; cl = []                                       # one box per separate instance (two motors, one Pi)
    for b in bs:
        hit = [c for c in cl if all(b[i] < c[i+3] + 2 and b[i+3] > c[i] - 2 for i in range(3))]
        for c in hit: cl.remove(c); b = np.r_[np.minimum(b[:3], c[:3]), np.maximum(b[3:], c[3:])]
        cl.append(b)
    holder = 'MakerWorld' in name
    for b in cl:
        if name.startswith('TFT module'): b = b.copy(); b[5] -= 0.3      # keep the box just behind the picture area
        gid = 'box%d' % k; k += 1; box_geom(gid, b)
        parts.append(dict(name='battery holder' if holder else name, group=ps[0]['group'], status='remix_stock' if holder else 'bought', printed=bool(holder), color='#44474d' if holder else '#6d7a86', geom=gid, matrix=None, tag=None, opacity=1,
                          note=credit(ps[0]) if holder else 'Bought part, shown as a plain box of its outer size.'))
blob = base64.b64encode(bytes(out_bin)).decode()
json.dump(dict(geoms=geoms, parts=parts, bin=blob), open('pub/assets/model/marobo-model.json', 'w'), separators=(',', ':'))
import os, gzip
s = open('pub/assets/model/marobo-model.json', 'rb').read(); print('parts', len(parts), 'geoms', len(geoms), 'MB %.2f' % (len(s)/1e6), 'gzip MB %.2f' % (len(gzip.compress(s))/1e6))
print(collections.Counter(p['status'] for p in parts)); print(collections.Counter(p['note'][:44] for p in parts))
print('printed', sum(1 for p in parts if p['printed'])); assert '/Users/' not in s.decode() and 'files/' not in s.decode()
