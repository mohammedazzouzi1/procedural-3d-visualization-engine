"""Build and animate the procedural bicycle freewheel example in Blender."""

import math
import sys
from pathlib import Path

import bmesh
import bpy
from bpy_extras.object_utils import world_to_camera_view
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from viz_engine.blender.render import FPS, VISUAL_TAIL, configure_render, scene_args, scene_frame_count, write_scene
from viz_engine.blender.timing import ease, lin, pulse, seg
from viz_engine.blender.toolkit import (
    apply_mods, area, bevel, boolean, box, camera_keyframe, camera_rig, cyl, empty, grid_backdrop, kf,
    linearize_keyframes, link, mat, section_cutter, section_plane, set_alpha, smooth, socket_kf,
)

args, TIM, narration = scene_args(Path(__file__).with_name("episode.json"))
L, W = narration.L, narration.W
LINES = narration.lines
DUR = TIM["duration"] + VISUAL_TAIL
NF = scene_frame_count(TIM["duration"])
TAU = math.tau

bpy.ops.wm.read_factory_settings(use_empty=True)
scn = bpy.context.scene
scn.frame_start, scn.frame_end = 0, NF - 1
configure_render(scn, args.preview)

# ---------------------------------------------------------------- helpers
RED = (1.0, 0.12, 0.10)
ORANGE = (1.0, 0.22, 0.03)
CYAN = (0.05, 0.75, 1.0)
AMBER = (1.0, 0.55, 0.08)


def keep(o, p):
    """parent o to p, keeping o's current world transform"""
    bpy.context.view_layer.update()
    o.parent = p
    o.matrix_parent_inverse = p.matrix_world.inverted()
    return o


def prism(name, pts, z0, z1):
    """extrude a CCW plan polygon (x, y) between z0 and z1"""
    me = bpy.data.meshes.new(name)
    n = len(pts)
    vs = [(x, y, z0) for x, y in pts] + [(x, y, z1) for x, y in pts]
    fs = [tuple(reversed(range(n))), tuple(range(n, 2 * n))]
    for i in range(n):
        j = (i + 1) % n
        fs.append((i, j, n + j, n + i))
    me.from_pydata(vs, [], fs)
    me.validate()
    o = bpy.data.objects.new(name, me)
    bpy.context.collection.objects.link(o)
    return o


def coil(name, radius, length, turns, wire, axis='z'):
    me = bpy.data.meshes.new(name)
    vs, es = [], []
    n = int(turns * 24)
    for i in range(n + 1):
        u = i / n
        a = TAU * turns * u
        if axis == 'z':
            vs.append((radius * math.cos(a), radius * math.sin(a), u * length))
        else:
            vs.append((u * length, radius * math.cos(a), radius * math.sin(a)))
        if i:
            es.append((i - 1, i))
    me.from_pydata(vs, es, [])
    o = bpy.data.objects.new(name, me)
    bpy.context.collection.objects.link(o)
    o.modifiers.new('skin', 'SKIN')
    for v in o.data.skin_vertices[0].data:
        v.radius = (wire, wire)
    o.modifiers.new('sub', 'SUBSURF').levels = 1
    return o


# ---------------------------------------------------------------- materials
M_RING = mat('ring', (0.62, 0.64, 0.68), 1.0, 0.25, emit=CYAN, strength=0.0)
M_SHELL = mat('shell', (0.20, 0.22, 0.26), 1.0, 0.35)
M_DRV = mat('driver', (0.30, 0.42, 0.58), 1.0, 0.3)
M_PAWL = mat('pawl', (0.92, 0.58, 0.18), 1.0, 0.3, emit=AMBER, strength=0.0)
M_SPRING = mat('spring', (0.85, 0.85, 0.88), 1.0, 0.25, emit=RED, strength=0.0)
M_STEEL = mat('steel', (0.62, 0.64, 0.67), 1.0, 0.3)
M_DARK = mat('dark', (0.10, 0.11, 0.13), 1.0, 0.35)
M_SPOKE = mat('spoke', (0.75, 0.77, 0.80), 1.0, 0.2)
M_CAP = mat('cap', (0.08, 0.09, 0.11), 0.0, 0.5)
M_CUT = mat('cutface', (1.0, 0.16, 0.02), 0.0, 0.55, emit=ORANGE, strength=1.3)
M_LASER = mat('laser', (1.0, 0.3, 0.05), 0, 1, emit=ORANGE, strength=0.0)
set_alpha(M_LASER, 0.10)
M_EDGE = mat('laser_edge', (0, 0, 0), 0, 1, emit=ORANGE, strength=30.0)

# ---------------------------------------------------------------- constants (axis = world Y, visual angle CCW from camera)
NT = 36
P = TAU / NT
R_TIP, R_ROOT, R_OUT = 5.5, 6.0, 7.4
H = R_ROOT - R_TIP
R_DRV = 4.85
R_PIV = 4.55
PL = 1.7                              # pawl length pivot -> tip
PSI = [math.pi / 2 + k * TAU / 3 for k in range(3)]
R_SPR = 11.0                          # sprocket pitch radius (larger than the flange, so it shows)
Y_SPR = 7.9


def r_in(u):
    return R_TIP + H * ((u / P) % 1.0)


def pawl_pts(psi, al):
    """tip and upper-edge point of a pawl (driver frame, visual polar)"""
    out = []
    for t_, n_ in ((PL, 0.0),):
        px_ = R_PIV * math.cos(psi) + t_ * (math.cos(al) * -math.sin(psi) + math.sin(al) * math.cos(psi)) \
            + n_ * (-math.sin(al) * -math.sin(psi) + math.cos(al) * math.cos(psi))
        pz_ = R_PIV * math.sin(psi) + t_ * (math.cos(al) * math.cos(psi) + math.sin(al) * math.sin(psi)) \
            + n_ * (-math.sin(al) * math.cos(psi) + math.cos(al) * math.sin(psi))
        out.append((math.hypot(px_, pz_), math.atan2(pz_, px_)))
    return out


def al_max():
    lo, hi = 0.0, 1.4
    for _ in range(40):
        mid = (lo + hi) / 2
        if pawl_pts(math.pi / 2, mid)[0][0] < R_ROOT - 0.06:
            lo = mid
        else:
            hi = mid
    return lo


AL_MAX = al_max()


# ---------------------------------------------------------------- ring (wheel side): internal sawtooth + shell + flange + spokes
ring_e = empty('ring_e')
rm = bpy.data.meshes.new('ring')
inner = []
for k in range(NT):
    for j in range(7):
        a = k * P + P * j / 6.0 * 0.985
        inner.append((R_TIP + H * j / 6.0, a))
n = len(inner)
vs = []
for yy in (-0.6, 0.6):
    vs += [(r * math.cos(a), yy, r * math.sin(a)) for r, a in inner]
    vs += [(R_OUT * math.cos(a), yy, R_OUT * math.sin(a)) for r, a in inner]
fs = []
for i in range(n):
    j = (i + 1) % n
    fi, fo, bi, bo = i, n + i, 2 * n + i, 3 * n + i
    fj, foj, bj, boj = j, n + j, 2 * n + j, 3 * n + j
    fs += [(fi, fo, foj, fj), (bi, bj, boj, bo), (fi, fj, bj, bi), (fo, bo, boj, foj)]
rm.from_pydata(vs, [], fs)
rm.validate()
ring = bpy.data.objects.new('ring', rm)
bpy.context.collection.objects.link(ring)
link(ring, M_RING)
ring.parent = ring_e
shell = cyl(R_OUT, 3.6, (0, 2.4, 0), verts=96, name='shell')
shell.rotation_euler.x = math.pi / 2
sh_in = cyl(R_TIP - 0.05, 4.0, (0, 2.4, 0), verts=96)
sh_in.rotation_euler.x = math.pi / 2
boolean(shell, sh_in)
fl = cyl(10.5, 0.7, (0, 4.4, 0), verts=96, name='flange')
fl.rotation_euler.x = math.pi / 2
fh = cyl(R_TIP - 0.05, 2.0, (0, 4.4, 0), verts=96)
fh.rotation_euler.x = math.pi / 2
boolean(fl, fh)
for k in range(18):
    a = k * TAU / 18
    hole = cyl(0.28, 2.0, (9.4 * math.cos(a), 4.4, 9.4 * math.sin(a)), verts=12)
    hole.rotation_euler.x = math.pi / 2
    boolean(fl, hole, solver='FLOAT')
for o in (shell, fl):
    link(o, M_SHELL)
    keep(o, ring_e)
for k in range(18):
    a = k * TAU / 18 + 0.06
    sp = cyl(0.13, 46.0, (0, 0, 0), verts=8, name='spoke')
    sp.rotation_euler = (0.0, -(a + math.pi / 2) + math.pi / 2, 0.0)
    r0 = 9.4
    sp.rotation_euler = (0.0, math.pi / 2 - a, 0.0)
    sp.location = ((r0 + 23.0) * math.cos(a), 4.4 + (0.9 if k % 2 else -0.9) * 0.0, (r0 + 23.0) * math.sin(a))
    link(sp, M_SPOKE)
    keep(sp, ring_e)

# ---------------------------------------------------------------- driver (chain side): disk with pawl pockets, tube, sprocket
drv_e = empty('drv_e')
drv = cyl(R_DRV, 0.9, (0, 0, 0), verts=96, name='driver')
drv.rotation_euler.x = math.pi / 2
for psi in PSI:
    pk = box(-0.55, PL + 0.4, -1, 1, -0.55, 0.62)
    pk.rotation_euler.y = -(psi + math.pi / 2)
    pk.location = (R_PIV * math.cos(psi), 0, R_PIV * math.sin(psi))
    boolean(drv, pk)
bore = cyl(1.35, 2, (0, 0, 0), verts=48)
bore.rotation_euler.x = math.pi / 2
boolean(drv, bore)
tube = cyl(2.3, 7.6, (0, 4.2, 0), verts=64, name='tube')
tube.rotation_euler.x = math.pi / 2
tb = cyl(1.35, 8.0, (0, 4.2, 0), verts=48)
tb.rotation_euler.x = math.pi / 2
boolean(tube, tb)
spr_pts = []
NS = 22
for k in range(NS):
    for j in range(4):
        a = (k + j / 4.0) * TAU / NS
        r = (R_SPR + 0.55) if j in (1, 2) else (R_SPR - 0.45)
        if j == 0:
            r = R_SPR - 0.6
        spr_pts.append((r * math.cos(a), r * math.sin(a)))
spr = prism('sprocket', spr_pts, -0.3, 0.3)
for v in spr.data.vertices:
    v.co.y, v.co.z = v.co.z + Y_SPR, v.co.y
bm_ = bmesh.new()
bm_.from_mesh(spr.data)
bmesh.ops.recalc_face_normals(bm_, faces=bm_.faces)
bm_.to_mesh(spr.data)
bm_.free()
sh_ = cyl(2.0, 2, (0, Y_SPR, 0), verts=48)
sh_.rotation_euler.x = math.pi / 2
boolean(spr, sh_)
link(drv, M_DRV)
link(tube, M_DRV)
link(spr, M_DARK)
for o in (drv, tube, spr):
    keep(o, drv_e)

pawl_pivs, springs = [], []
for i, psi in enumerate(PSI):
    pv = empty(f'pawl_piv{i}', loc=(R_PIV * math.cos(psi), 0.0, R_PIV * math.sin(psi)))
    keep(pv, drv_e)
    pv.location = (R_PIV * math.cos(psi), 0.0, R_PIV * math.sin(psi))
    pw = box(-0.32, PL, -0.42, 0.42, -0.17, 0.17, name=f'pawl{i}')
    boss = cyl(0.3, 0.84, (0, 0, 0), verts=24)
    boss.rotation_euler.x = math.pi / 2
    boolean(pw, boss, 'UNION')
    bevel(pw, 0.03, 2)
    apply_mods(pw)
    link(pw, M_PAWL)
    pw.parent = pv
    sp = coil(f'spring{i}', 0.17, 1.0, 4.5, 0.05, axis='z')
    link(sp, M_SPRING)
    pawl_pivs.append(pv)
    springs.append(sp)

axle = cyl(1.25, 18.0, (0, 3.0, 0), verts=40, name='axle')
axle.rotation_euler.x = math.pi / 2
link(axle, M_STEEL)
smooth(axle)

# chain: links along top run, around the +x side of the sprocket, bottom run
CH_X0 = -42.0
CH_PATH = [(CH_X0, R_SPR), (0.0, R_SPR)]
L_TOP = -CH_X0
L_ARC = math.pi * R_SPR
L_TOT = 2 * L_TOP + L_ARC
CH_PITCH = TAU * R_SPR / NS


def chain_at(s):
    s = s % L_TOT
    if s < L_TOP:
        return (CH_X0 + s, R_SPR), 0.0
    if s < L_TOP + L_ARC:
        a = math.pi / 2 - (s - L_TOP) / R_SPR
        return (R_SPR * math.cos(a), R_SPR * math.sin(a)), a - math.pi / 2
    return (-(s - L_TOP - L_ARC), -R_SPR), math.pi


links = []
NL = int(L_TOT / CH_PITCH)
CH_PITCH = L_TOT / NL
for i in range(NL):
    lk = box(-CH_PITCH * 0.5, CH_PITCH * 0.5, -0.45, 0.45, -0.38, 0.38, name=f'link{i}')
    bevel(lk, 0.28, 3)
    apply_mods(lk)
    hole = box(-CH_PITCH * 0.28, CH_PITCH * 0.28, -1, 1, -0.16, 0.16)
    boolean(lk, hole)
    link(lk, M_DARK if i % 2 else M_STEEL)
    links.append(lk)

# static dust cap in front, cut away by the laser
cap = cyl(7.7, 0.6, (0, -1.1, 0), verts=96, name='cap')
cap.rotation_euler.x = math.pi / 2
ch_ = cyl(1.3, 2, (0, -1.1, 0), verts=40)
ch_.rotation_euler.x = math.pi / 2
boolean(cap, ch_)
link(cap, M_CAP)
cutter = section_cutter('cutter', (-12, 12, -20, 0, -12, 12), M_CUT)
CUT_Y0 = cutter.location.y
boolean(cap, cutter, keep=True, transfer=True)

laser = section_plane('laser', (0, -3.0, 0), 16.5, 16.5, M_LASER)
bpy.ops.mesh.primitive_cube_add(size=1)
edge = bpy.context.active_object
edge.name = 'laser_edge'
edge.scale = (16.6, 0.02, 0.02)
link(edge, M_EDGE)
edge.visible_shadow = False

grid_backdrop(scn, (0, 30.0, 0), 600)

cam, tgt = camera_rig(scn)

area('key', (-12, -22, 14), 9000, 16, (1.0, 0.96, 0.92), target=(0, 0, -1))
area('fill', (16, -18, -6), 3500, 16, (0.85, 0.9, 1.0), target=(0, 0, -1))
area('rim', (6, 16, 14), 6000, 12, (0.35, 0.75, 1.0), target=(0, 4, 0))
area('back', (18, 26, 2), 5000, 14, (1.0, 0.95, 0.9), target=(0, 7, 0))
# ---------------------------------------------------------------- kinematics
t_end = TIM['duration']
EVX = {
    'ticking': W('hook', 'ticking'), 'clutch': W('hook', 'clutch'), 'spin': W('q', 'spin'), 'still': W('q', 'still'),
    'chain': W('pawls', 'chain'), 'pawls': W('pawls', 'pawls'), 'teeth': W('ring', 'teeth'),
    'springs': W('spring', 'springs'), 'pressed': W('spring', 'pressed'), 'coast': W('coast', 'coast'),
    'slide': W('coast', 'slide'), 'push': W('coast', 'push'), 'drops': W('tick', 'drops'), 'tick': W('tick', 'tick'),
    'start': W('pedal', 'start'), 'catch': W('pedal', 'catch'), 'steep': W('pedal', 'steep'), 'now': W('pedal', 'now'),
    'thirty': W('engage', 'thirty-six'), 'ten': W('engage', 'ten'),
}


def pawl_ok(beta, al):
    return all(r <= r_in(phi - beta) - 0.01 for r, phi in pawl_pts(math.pi / 2, al))


def pawl_step(beta, al):
    """Find the pawl angle where the spring and tooth profile meet."""
    if pawl_ok(beta, al):
        while al < AL_MAX and pawl_ok(beta, min(AL_MAX, al + 0.004)):
            al = min(AL_MAX, al + 0.004)
        return al
    while al > 0.0 and not pawl_ok(beta, al):
        al = max(0.0, al - 0.002)
    return al


def find_drop(b0):
    al = pawl_step(b0, 0.0)
    b = b0
    while b < b0 + 2.5 * P:
        b += P / 600
        a2 = pawl_step(b, al)
        if a2 - al > 0.3 * AL_MAX:
            return b
        al = a2
    raise RuntimeError('no drop found')


PHI_MAX = pawl_pts(math.pi / 2, AL_MAX)[0][1]
EPS = 0.012

RK = [(0.0, 0.0), (L('q', 'end') + 0.2, L('q', 'end') + 0.2)]
th_s = RK[-1][1] + 0.3 * (L('spring', 'end') - RK[-1][0])
RK.append((L('spring', 'end'), th_s))
B_DROP = find_drop(th_s + 0.9 * P)  # beta at which the tip falls off a tooth
RK += [(EVX['coast'], B_DROP - 0.85 * P), (EVX['tick'], B_DROP + 0.004), (L('pedal'), B_DROP + 0.004 + 0.18)]
RK_FN = {2: ease, 3: lin, 4: lin}


def rk_at(t):
    for i, ((t0, v0), (t1, v1)) in enumerate(zip(RK, RK[1:])):
        if t0 <= t <= t1:
            return v0 + (v1 - v0) * RK_FN.get(i, lin)((t - t0) / (t1 - t0 + 1e-9))
    return RK[-1][1]


T_PED_END = L('engage', 'end') + 0.4


def simulate(t_ped0):
    dt = 1.0 / FPS
    th_r = 0.0
    w_r = 0.0
    locked, b_lock, w_lock = False, 0.0, 0.0
    lock_t = None
    out, locks_ = [], []
    prev_d = 0.0
    for f in range(NF):
        t = f / FPS
        if t <= t_ped0:
            th_d = 0.0
        elif t >= T_PED_END:
            th_d = TAU
        else:
            th_d = TAU * ease((t - t_ped0) / (T_PED_END - t_ped0))
        w_d = (th_d - prev_d) / dt
        prev_d = th_d
        if t < L('pedal'):
            new_r = rk_at(t)
            w_r = (new_r - th_r) / dt if f else 0.0
            th_r = new_r
        elif locked:
            if w_d < w_lock - 0.02:
                locked = False
                w_r = w_lock
                th_r = th_r + w_r * dt
            else:
                th_r = th_d + b_lock
                w_lock = max(w_lock, w_d)
        else:
            w_r *= 0.9985
            cand = th_r + w_r * dt
            beta_prev = th_r - (th_d - w_d * dt)
            beta_c = cand - th_d
            kf_ = math.ceil((PHI_MAX + EPS - beta_prev) / P)
            b_f = PHI_MAX + EPS - kf_ * P
            if beta_c < b_f:
                locked, b_lock, w_lock = True, b_f, w_d
                th_r = th_d + b_f
                locks_.append(round(t, 3))
                if lock_t is None:
                    lock_t = t
            else:
                th_r = cand
        out.append((th_r, th_d))
    return out, locks_, lock_t


t_ped0 = L('pedal') + 0.1
for _ in range(4):
    _, _, lt = simulate(t_ped0)
    if lt is None:
        break
    t_ped0 += (EVX['catch'] + 0.15) - lt
    t_ped0 = max(L('pedal') + 0.05, t_ped0)
SIM, locks, lock_t = simulate(t_ped0)


def shot(name):
    return {
        'OPEN': ((12.0, -27.0, 9.0), (0.0, 2.0, -3.4)),
        'FACE': ((0.6, -26.0, 2.0), (0.0, 0.0, -2.8)),
        'PAWL': ((-1.0, -11.5, 7.2), (-0.9, 0.0, 3.2)),
        'SPRING': ((-0.6, -8.5, 6.6), (-0.7, 0.0, 3.6)),
        'CHAIN': ((16.0, -24.0, 22.0), (1.0, 6.0, 0.5)),
        'WIDE': ((-20.0, -40.0, 10.0), (0.0, 2.0, -4.2)),
    }[name]


CAMS = [(0.0, 'OPEN'), (L('hook', 'end') - 0.4, 'OPEN'), (L('q') + 0.9, 'CHAIN'), (L('q', 'end'), 'CHAIN'),
        (L('pawls') + 1.0, 'FACE'), (EVX['pawls'] - 0.2, 'FACE'), (L('pawls', 'end'), 'PAWL'), (L('ring'), 'PAWL'),
        (L('ring') + 0.8, 'FACE'), (L('ring', 'end'), 'FACE'), (L('spring') + 0.7, 'SPRING'), (L('spring', 'end'), 'SPRING'),
        (L('coast') + 0.5, 'PAWL'), (L('tick', 'end') + 0.1, 'PAWL'), (L('pedal') + 0.5, 'FACE'), (EVX['now'] - 0.1, 'FACE'),
        (EVX['now'] + 0.9, 'OPEN'), (L('pedal', 'end'), 'OPEN'), (L('engage') + 0.6, 'FACE'), (L('engage', 'end'), 'FACE'),
        (L('overview') + 0.5, 'WIDE'), (t_end + 0.3, 'OPEN'), (t_end + 1.0, 'OPEN')]


def cam_at(t):
    if t <= CAMS[0][0]:
        return shot(CAMS[0][1])
    for (t0, a), (t1, b) in zip(CAMS, CAMS[1:]):
        if t0 <= t <= t1:
            u = ease((t - t0) / (t1 - t0 + 1e-9))
            la, ta = shot(a)
            lb, tb = shot(b)
            return (tuple(la[i] + (lb[i] - la[i]) * u for i in range(3)),
                    tuple(ta[i] + (tb[i] - ta[i]) * u for i in range(3)))
    return shot(CAMS[-1][1])


CUTK = [(0, -3.0), (0.15, -3.0), (1.15, -0.72), (t_end - 0.6, -0.72), (t_end + 0.6, -3.0)]
ticks = []
prev_al = None
for f in range(NF):
    t = f / FPS
    th_r, th_d = SIM[f]
    beta = th_r - th_d
    al = pawl_step(beta, prev_al if prev_al is not None else 0.0)
    if prev_al is not None and al - prev_al > 0.15 * AL_MAX:
        ticks.append(round(t, 3))
    prev_al = al
    ring_e.rotation_euler.y = -th_r
    kf(ring_e, 'rotation_euler', f, 1)
    drv_e.rotation_euler.y = -th_d
    kf(drv_e, 'rotation_euler', f, 1)
    for i, psi in enumerate(PSI):
        pv = pawl_pivs[i]
        pv.rotation_euler.y = -(psi + math.pi / 2 - al)
        kf(pv, 'rotation_euler', f, 1)
        tt = Vector((-math.sin(psi), 0, math.cos(psi)))
        rr = Vector((math.cos(psi), 0, math.sin(psi)))
        arm = math.cos(al) * tt + math.sin(al) * rr
        nn = -math.sin(al) * tt + math.cos(al) * rr
        piv = R_PIV * rr
        top = piv + 1.05 * arm - 0.17 * nn
        base = piv + 1.05 * tt - 0.5 * rr
        dvec = top - base
        sp = springs[i]
        if f == 0:
            sp.parent = drv_e
            sp.rotation_mode = 'QUATERNION'
        sp.location = base
        sp.rotation_quaternion = dvec.to_track_quat('Z', 'Y')
        sp.scale = (1.0, 1.0, max(0.05, dvec.length))
        kf(sp, 'location', f)
        kf(sp, 'rotation_quaternion', f)
        kf(sp, 'scale', f)
    for i, lk in enumerate(links):
        (x, z), vis = chain_at(i * CH_PITCH - th_d * R_SPR + 0.37)
        lk.location = (x, Y_SPR, z)
        lk.rotation_euler = (0.0, -vis, 0.0)
        kf(lk, 'location', f)
        kf(lk, 'rotation_euler', f, 1)
    cy = seg(t, CUTK)
    cutter.location.y = CUT_Y0 + cy
    kf(cutter, 'location', f, 1)
    sweeping = -2.95 < cy < -0.74
    laser.location.y = cy - 0.01
    kf(laser, 'location', f, 1)
    laser.hide_render = not sweeping
    kf(laser, 'hide_render', f)
    socket_kf(M_LASER, 'Emission Strength', f, 1.0 if sweeping else 0.0)
    edge.location = (0, cy - 0.02, 7.5 * math.sin(t * 7.0))
    kf(edge, 'location', f)
    edge.hide_render = not sweeping
    kf(edge, 'hide_render', f)
    tick_glow = max([pulse(t, tk - 0.02, tk + 0.25, 0.08) for tk in ticks[-3:]] + [0.0])
    lock_glow = max([pulse(t, tl - 0.03, tl + 0.7, 0.1) for tl in locks] + [0.0])
    socket_kf(M_PAWL, 'Emission Strength', f, 1.6 * max(pulse(t, EVX['pawls'] - 0.1, L('pawls', 'end') + 0.2),
                                                        pulse(t, L('coast'), L('tick', 'end')), tick_glow, lock_glow))
    socket_kf(M_RING, 'Emission Strength', f, 0.9 * max(pulse(t, EVX['teeth'] - 0.1, L('ring', 'end') + 0.2), lock_glow,
                                                        pulse(t, EVX['thirty'] - 0.1, L('engage', 'end') + 0.2)))
    socket_kf(M_SPRING, 'Emission Strength', f, 2.0 * pulse(t, EVX['springs'] - 0.1, L('spring', 'end') + 0.2))
    loc, tg = cam_at(t)
    dist = (Vector(loc) - Vector(tg)).length
    ph = TAU * t / DUR
    sh = 0.0
    for t0 in locks[:1]:
        if t0 <= t <= t0 + 0.4:
            sh += 0.012 * dist * math.exp(-(t - t0) * 9) * math.sin((t - t0) * 60)
    loc = (loc[0] + 0.018 * dist * math.sin(3 * ph) + sh, loc[1], loc[2] + 0.012 * dist * math.sin(2 * ph + 1.0) + 0.5 * sh)
    camera_keyframe(cam, tgt, f, loc, tg)
EVX['locks'] = locks
EVX['ticks'] = ticks
EVX['t_ped0'] = t_ped0
print('lock_t', lock_t, 'B_DROP', B_DROP, 'AL_MAX', AL_MAX)
linearize_keyframes()


# ---------------------------------------------------------------- anchors
def px(p):
    v = world_to_camera_view(scn, cam, Vector(p))
    return [round(v.x * 1080, 1), round((1 - v.y) * 1920, 1)]


anchors = {'fps': FPS, 'frames': NF, 'events': EVX, 'ticks': ticks,
           'lines': {k: [v['start'], v['end']] for k, v in LINES.items()}, 'pts': []}
for f in range(NF):
    scn.frame_set(f)
    mp = pawl_pivs[0].matrix_world
    anchors['pts'].append({
        'pawl': px(mp @ Vector((0.9, -0.45, 0.0))),
        'tip': px(mp @ Vector((PL, -0.45, 0.0))),
        'spring': px(springs[0].matrix_world @ Vector((0.0, 0.0, 0.5))),
        'tooth': px((5.75 * math.cos(0.5), -0.65, 5.75 * math.sin(0.5))),
        'driver': px((-2.6, -0.5, -2.4)),
        'spoke': px((14.0 * math.cos(-0.5), 4.4, 14.0 * math.sin(-0.5))),
        'chain': px((-7.0, Y_SPR, R_SPR + 0.4)),
        'sprocket': px((R_SPR * math.cos(-0.6), Y_SPR, R_SPR * math.sin(-0.6))),
        'center': px((0.0, -0.5, 0.0)),
    })

write_scene(scn, args, anchors)
