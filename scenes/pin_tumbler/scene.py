"""Build and animate the procedural pin-tumbler lock example in Blender."""

import math
import sys
from pathlib import Path

import bmesh
import bpy
from bpy_extras.object_utils import world_to_camera_view
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from viz_engine.blender.render import FPS, VISUAL_TAIL, configure_render, scene_args, scene_frame_count, write_scene
from viz_engine.blender.timing import ease, seg, smooth_crossings
from viz_engine.blender.toolkit import (
    area, bevel, boolean, box, camera_keyframe, camera_rig, cyl, grid_backdrop, kf, linearize_keyframes,
    link, mat, section_cutter, section_plane, set_alpha, smooth, socket_kf,
)

args, TIM, narration = scene_args(Path(__file__).with_name("episode.json"))
L, W = narration.L, narration.W
LINES = narration.lines
DUR = TIM["duration"] + VISUAL_TAIL
NF = scene_frame_count(TIM["duration"])

bpy.ops.wm.read_factory_settings(use_empty=True)
scn = bpy.context.scene
scn.frame_start, scn.frame_end = 0, NF - 1
configure_render(scn, args.preview)

# ---------------------------------------------------------------- materials
ORANGE = (1.0, 0.22, 0.03)     # cutaway orange #FF5A1F (linear-ish)
CYAN = (0.05, 0.75, 1.0)       # signal cyan #3DD9FF
RED = (1.0, 0.04, 0.03)
WHITE = (1.0, 1.0, 1.0)

M_STEEL = mat('steel', (0.42, 0.45, 0.50), 0.85, 0.32)
M_HOUSING = mat('housing', (0.30, 0.33, 0.38), 0.75, 0.38, coat=0.3)
M_BRASS = mat('brass', (0.95, 0.62, 0.22), 0.9, 0.28)
M_PLUG = mat('plug', (0.80, 0.52, 0.18), 0.85, 0.33)
M_KEY = mat('key', (0.85, 0.86, 0.90), 0.95, 0.18)
M_WRONG = mat('wrongkey', (0.22, 0.23, 0.27), 0.9, 0.35)
M_SPRING = mat('spring', (0.55, 0.58, 0.62), 1.0, 0.25, emit=CYAN, strength=0.0)
M_CUT = mat('cutface', (1.0, 0.16, 0.02), 0.0, 0.55, emit=ORANGE, strength=1.3)
M_CUT2 = mat('cutface_plug', (1.0, 0.66, 0.16), 0.0, 0.5, emit=(1.0, 0.55, 0.08), strength=0.6)
M_SHEAR = mat('shear', (0, 0, 0), 0, 1, emit=CYAN, strength=0.0)
M_RING = mat('ring', (0, 0, 0), 0, 1, emit=CYAN, strength=8.0)
M_LASER = mat('laser', (1.0, 0.3, 0.05), 0, 1, emit=ORANGE, strength=0.0)
set_alpha(M_LASER, 0.16)


# ---------------------------------------------------------------- geometry
PIN_X = [0.6 + i * 1.0 for i in range(5)]
R_PLUG, R_PIN, TOP = 0.995, 0.17, 3.45
REST = -0.30                         # key-pin tip resting height with no key
K_RIGHT = [0.05, 0.30, -0.10, 0.20, 0.00]
K_WRONG = [0.28, 0.02, 0.14, -0.08, 0.30]
KEY_PIN_LEN = [1.0 - k for k in K_RIGHT]
DRIVER_LEN = 0.85
PEAK = 0.42

# housing: barrel + tower, plug bore + chambers
house = cyl(1.5, 6.25, (2.675, 0, 0), 'X', verts=64, name='housing')
tower = box(0.1, 5.1, -0.62, 0.62, 0.0, 3.75)
boolean(house, tower, 'UNION')
boolean(house, cyl(1.0, 7.5, (2.6, 0, 0), 'X', verts=64))
for x in PIN_X:
    boolean(house, cyl(R_PIN + 0.03, TOP, (x, 0, TOP / 2), verts=32))
link(house, M_HOUSING)
smooth(house, angle=35)

# plug with flange, keyway and pin holes
plug = cyl(R_PLUG, 6.05, (2.575, 0, 0), 'X', verts=64, name='plug')
boolean(plug, cyl(1.22, 0.15, (-0.525, 0, 0), 'X', verts=64), 'UNION')
boolean(plug, box(-1, 6, -0.11, 0.11, -0.78, 0.48))
for x in PIN_X:
    boolean(plug, cyl(R_PIN + 0.03, 1.2, (x, 0, 0.6), verts=32))
link(plug, M_PLUG)
smooth(plug, angle=35)

# section cutter (live, animated) + laser sheet
bounds = (-4.5, 9.5, -6, 0, -5.5, 6.5)
cutter = section_cutter('cutter', bounds, M_CUT)
cutter2 = section_cutter('cutter_plug', bounds, M_CUT2)
bevel(house, 0.035)
boolean(house, cutter, keep=True, transfer=True)
boolean(plug, cutter2, keep=True, transfer=True)

laser = section_plane('laser', (2.6, -1.7, 1.1), 7.4, 5.4, M_LASER)
edge = box(-0.9, 6.3, -0.012, 0.012, -0.012, 0.012, name='laser_edge')
edge.location = (0, -1.7, 1.1)
M_EDGE = mat('laser_edge', (0, 0, 0), 0, 1, emit=ORANGE, strength=30.0)
link(edge, M_EDGE)
edge.visible_shadow = False


def pin_mesh(name, length, tip):
    me = bpy.data.meshes.new(name)
    bm = bmesh.new()
    body_z0 = 0.12 if tip else 0.0
    bmesh.ops.create_cone(bm, cap_ends=True, segments=32, radius1=R_PIN, radius2=R_PIN, depth=length - body_z0,
                          matrix=__import__('mathutils').Matrix.Translation((0, 0, body_z0 + (length - body_z0) / 2)))
    if tip:
        bmesh.ops.create_cone(bm, cap_ends=True, segments=32, radius1=0.04, radius2=R_PIN, depth=0.12,
                              matrix=__import__('mathutils').Matrix.Translation((0, 0, 0.06)))
    bm.to_mesh(me)
    bm.free()
    o = bpy.data.objects.new(name, me)
    bpy.context.collection.objects.link(o)
    for p in me.polygons:
        p.use_smooth = True
    bev = o.modifiers.new('bev', 'BEVEL')
    bev.width, bev.segments, bev.limit_method = 0.02, 2, 'ANGLE'
    return o


def spring(name, height):
    cu = bpy.data.curves.new(name, 'CURVE')
    cu.dimensions = '3D'
    cu.bevel_depth = 0.028
    cu.bevel_resolution = 3
    sp = cu.splines.new('POLY')
    turns, n = 9, 9 * 24
    sp.points.add(n)
    for i in range(n + 1):
        a = i / n
        th = a * turns * 2 * math.pi
        sp.points[i].co = (0.13 * math.cos(th), 0.13 * math.sin(th), a * height, 1)
    o = bpy.data.objects.new(name, cu)
    bpy.context.collection.objects.link(o)
    o.data.materials.append(M_SPRING)
    return o


# plug pivot (rotation axis = X through origin): plug, key pins, keys, gap rings follow it
pivot = bpy.data.objects.new('pivot', None)
bpy.context.collection.objects.link(pivot)
plug.parent = pivot
key_pins, drivers, springs, rings = [], [], [], []
SPRING_H0 = 1.2
for i, x in enumerate(PIN_X):
    kp = link(pin_mesh(f'keypin{i}', KEY_PIN_LEN[i], True), M_BRASS)
    kp.parent = pivot
    kp.location = (x, 0, REST)
    key_pins.append(kp)
    dp = link(pin_mesh(f'driver{i}', DRIVER_LEN, False), M_STEEL)
    dp.location = (x, 0, REST + KEY_PIN_LEN[i])
    drivers.append(dp)
    s = spring(f'spring{i}', SPRING_H0)
    s.location = (x, 0, 0)
    springs.append(s)
    bpy.ops.mesh.primitive_torus_add(major_radius=0.27, minor_radius=0.03, location=(x, -0.05, 0))
    rg = bpy.context.active_object
    rg.name = f'ring{i}'
    link(rg, M_RING)
    rg.parent = pivot
    rings.append(rg)

# shear line bar (origin at left end, scale.x draws it on)
shear = box(0.0, 1.0, -0.035, 0.0, -0.022, 0.022, name='shear')
for v in shear.data.vertices:
    v.co.y -= 0.0
shear.location = (-0.45, -0.205, 1.0)
shear.scale = (6.05, 1, 1)
link(shear, M_SHEAR)
shear.parent = pivot
shear.visible_shadow = False


# key profile in key-local x (x = world x when fully inserted)
def profile_points(depths):
    pts = [(-0.62, PEAK)]
    for i, x in enumerate(PIN_X):
        pts += [(x - 0.32, PEAK), (x - 0.07, depths[i]), (x + 0.07, depths[i]), (x + 0.32, PEAK)]
    pts += [(PIN_X[-1] + 0.45, PEAK), (5.22, -0.30)]
    out = []
    for p in pts:   # merge equal peaks
        if out and abs(out[-1][0] - p[0]) < 1e-6:
            continue
        out.append(p)
    return out


def profile_at(pts, x):
    if x < pts[0][0] or x > pts[-1][0]:
        return None
    for (x0, z0), (x1, z1) in zip(pts, pts[1:]):
        if x0 <= x <= x1:
            return z0 + (z1 - z0) * (x - x0) / (x1 - x0 + 1e-9)
    return None


def key_object(name, depths, m):
    pts = profile_points(depths)
    poly = pts + [(5.22, -0.52), (4.95, -0.70), (-0.62, -0.70)]
    me = bpy.data.meshes.new(name)
    bm = bmesh.new()
    T = 0.085
    front = [bm.verts.new((x, -T, z)) for x, z in poly]
    back = [bm.verts.new((x, T, z)) for x, z in poly]
    bm.faces.new(front[::-1])
    bm.faces.new(back)
    n = len(poly)
    for i in range(n):
        j = (i + 1) % n
        bm.faces.new((front[i], front[j], back[j], back[i]))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(me)
    bm.free()
    blade = bpy.data.objects.new(name, me)
    bpy.context.collection.objects.link(blade)
    neck = box(-1.05, -0.62, -0.10, 0.10, -0.82, 0.62)
    bow = cyl(1.25, 0.2, (-2.25, 0, -0.1), 'Y', verts=64, name='bow')
    boolean(bow, cyl(0.32, 1, (-2.95, 0, -0.1), 'Y', verts=32))
    for o in (neck, bow):
        boolean(blade, o, 'UNION')
    bev = blade.modifiers.new('bev', 'BEVEL')
    bev.width, bev.segments, bev.limit_method = 0.03, 2, 'ANGLE'
    link(blade, m)
    blade.parent = pivot
    return blade, pts


key_r, prof_r = key_object('key_right', K_RIGHT, M_KEY)
key_w, prof_w = key_object('key_wrong', K_WRONG, M_WRONG)

grid_backdrop(scn, (2.5, 7.0, 0), 400, frequency=1.0, threshold=0.965)

area('key', (-3, -7, 8), 1400, 6, (1.0, 0.95, 0.9), target=(2.5, 0, 0.8))
area('fill', (8, -8, 1), 500, 6, (0.85, 0.9, 1.0), target=(2.5, 0, 0.8))
area('rim', (4, 5, 7), 1600, 4, (0.35, 0.75, 1.0), target=(2.5, 0, 0.8))
area('under', (2, -6, -6), 300, 5, (1.0, 0.7, 0.5), target=(2.5, 0, 0.8))

# camera rig
cam, tgt = camera_rig(scn, clip_start=0.1)

# ---------------------------------------------------------------- timeline
def ease_out(a):
    a = min(1.0, max(0.0, a))
    return 1 - (1 - a) ** 3


OFF = -14.0
t_shear_line = W('shear', 'line')
t_cant = W('shear', "can")
t_stuck = W('wrong', 'stuck')
t_spin = W('turn', 'spins')
t_align_line = W('align', 'line')
t_springs = W('pins', 'springs')
t_end = TIM['duration']

KEY_R = [(0, OFF), (L('answer') - 0.05, OFF), (L('answer') + 0.75, -6.9), (L('pins') - 0.1, -6.9), (L('pins') + 0.6, OFF),
         (L('wrong', 'end') + 0.45, OFF), (L('lift') + 0.30, -6.4),
         (L('lift') + 0.45, -6.4), (L('lift', 'end') + 0.05, 0.0),
         (t_end - 1.35, 0.0), (t_end - 0.55, OFF)]
KEY_W = [(0, OFF), (L('shear', 'end') - 0.25, OFF), (L('shear', 'end') + 0.3, -6.4), (t_stuck - 0.25, 0.0),
         (L('wrong', 'end') - 0.05, 0.0), (L('wrong', 'end') + 0.45, OFF)]


def key_dx(keys, t):
    # insertion segment uses gentler ease so the pins ride visibly
    return seg(t, keys)


def wiggle(t, t0, amp=0.045, dur=0.5):
    if not (t0 <= t <= t0 + dur):
        return 0.0
    a = (t - t0) / dur
    return -amp * math.sin(a * math.pi * 5) * (1 - a)


ROT = [(0, 0.0), (t_spin - 0.1, 0.0), (t_spin + 0.55, -math.pi / 2 - 0.06), (t_spin + 0.75, -math.pi / 2),
       (t_end - 2.25, -math.pi / 2), (t_end - 1.55, 0.0)]
CUT = [(0, -1.75), (0.15, -1.75), (1.15, 0.0), (t_end - 0.6, 0.0), (t_end + 0.55, -1.75)]

CAM = [  # time, cam loc, target, lens
    (0.0, (-3.2, -12.6, 5.40), (2.3, 0, 0.00), 50),
    (L('pins') - 0.2, (-0.9, -12.6, 3.60), (2.4, 0, 0.05), 50),
    (L('pins') + 0.5, (2.5, -9.6, 1.80), (2.6, 0, 0.35), 50),
    (L('shear', 'end') - 0.3, (2.3, -9.8, 2.00), (2.55, 0, 0.40), 50),
    (L('shear', 'end') + 0.4, (1.0, -13.0, 2.60), (1.15, 0, 0.05), 50),
    (min(L('lift') - 0.05, L('wrong', 'end') + 0.5), (0.9, -13.2, 2.40), (1.1, 0, 0.05), 50),
    (L('lift'), (1.5, -11.5, 2.30), (1.6, 0, 0.25), 50),
    (L('lift', 'end'), (2.5, -9.2, 1.70), (2.6, 0, 0.40), 50),
    (t_spin - 0.15, (2.5, -9.0, 1.70), (2.6, 0, 0.40), 50),
    (min(t_spin + 0.9, L('profile') + 0.25), (-4.3, -9.8, 4.00), (0.9, 0, 0.15), 50),
    (L('profile') + 0.3, (-5.2, -11.0, 4.40), (1.1, 0, -0.05), 50),
    (L('profile', 'end'), (1.2, -15.0, 4.60), (1.6, 0, 2.60), 50),
    (L('return', 'end'), (8.2, -13.5, 5.00), (2.0, 0, 0.55), 50),
    (t_end + 0.6, (-3.2, -12.6, 5.40), (2.3, 0, 0.00), 50),
]


def cam_at(t):
    if t <= CAM[0][0]:
        return CAM[0][1:]
    for a, b in zip(CAM, CAM[1:]):
        if a[0] <= t <= b[0]:
            u = ease((t - a[0]) / (b[0] - a[0] + 1e-9))
            lerp = lambda p, q: tuple(p[i] + (q[i] - p[i]) * u for i in range(3))
            return lerp(a[1], b[1]), lerp(a[2], b[2]), a[3] + (b[3] - a[3]) * u
    return CAM[-1][1:]


def pin_bottom(i, t):
    z = REST
    for prof, keys in ((prof_r, KEY_R), (prof_w, KEY_W)):
        dx = key_dx(keys, t)
        h = profile_at(prof, PIN_X[i] - dx)
        if h is not None:
            z = max(z, h)
    return z


def shear_state(t):
    if t < t_shear_line:
        return 0.0, CYAN, 0.0
    draw = ease_out((t - t_shear_line) / 0.45)
    col, st = CYAN, 7.0
    if t_stuck - 0.05 <= t <= t_stuck + 0.55 and int((t - t_stuck) * 8) % 2 == 0:
        col, st = RED, 14.0
    if t_cant - 0.02 <= t <= t_cant + 0.5 and int((t - t_cant) * 8) % 2 == 0:
        col, st = RED, 14.0
    if t_align_line <= t <= t_align_line + 0.7:
        col, st = WHITE, 16.0 - 8 * (t - t_align_line)
    vis = 1.0 - ease((t - (t_end - 2.4)) / 0.4)
    return draw * vis, col, st


anchors = {'fps': FPS, 'frames': NF, 'events': {
    'hook': 0.0, 'shear_line': t_shear_line, 'cant': t_cant, 'stuck': t_stuck, 'spin': t_spin,
    'align_line': t_align_line, 'springs': t_springs}, 'lines': {k: [v['start'], v['end']] for k, v in LINES.items()},
    'pts': []}

# The tip crossing each pin station is a cue for the sound mix.
anchors['ticks'] = [
    time
    for track, segment in ((KEY_W, 2), (KEY_R, 7))
    for time in smooth_crossings(track[segment], track[segment + 1], (x - 5.22 for x in PIN_X))
]

for f in range(NF):
    t = f / FPS
    # keys
    for key, keys in ((key_r, KEY_R), (key_w, KEY_W)):
        dx = key_dx(keys, t)
        key.location = (dx, 0, 0)
        kf(key, 'location', f, 0)
        key.hide_render = dx <= OFF + 0.01
        kf(key, 'hide_render', f)
    # pins + springs
    for i in range(5):
        zb = pin_bottom(i, t)
        key_pins[i].location.z = zb
        kf(key_pins[i], 'location', f, 2)
        top = zb + KEY_PIN_LEN[i]
        drivers[i].location.z = top
        kf(drivers[i], 'location', f, 2)
        s0 = top + DRIVER_LEN
        springs[i].location.z = s0
        springs[i].scale.z = (TOP - s0) / SPRING_H0
        kf(springs[i], 'location', f, 2)
        kf(springs[i], 'scale', f, 2)
        rings[i].location.z = top
        show = (L('split') + 0.1 <= t <= L('split', 'end') + 0.1) or (t_align_line - 0.2 <= t <= L('turn') - 0.05)
        rings[i].scale = (1, 1, 1) if show else (0, 0, 0)
        kf(rings[i], 'location', f, 2)
        kf(rings[i], 'scale', f)
    # plug rotation + wiggles
    rot = seg(t, ROT) + wiggle(t, t_cant) + wiggle(t, t_stuck)
    pivot.rotation_euler.x = rot
    kf(pivot, 'rotation_euler', f, 0)
    # cutter + laser
    cy = seg(t, CUT)
    for c_ in (cutter, cutter2):
        c_.location.y = cy - 3.0
        kf(c_, 'location', f, 1)
    laser.location.y = cy - 0.01
    kf(laser, 'location', f, 1)
    edge.location = (0, cy - 0.02, 1.1 + 2.6 * math.sin(t * 9.0))
    kf(edge, 'location', f)
    edge.hide_render = not (-1.6 < cy < -0.02)
    kf(edge, 'hide_render', f)
    sweeping = -1.6 < cy < -0.02
    socket_kf(M_LASER, 'Emission Strength', f, 4.0 if sweeping else 0.0)
    laser.hide_render = not sweeping
    kf(laser, 'hide_render', f)
    # shear line
    sx, col, st = shear_state(t)
    shear.scale.x = max(1e-4, sx * 6.05)
    kf(shear, 'scale', f, 0)
    socket_kf(M_SHEAR, 'Emission Color', f, (*col, 1))
    socket_kf(M_SHEAR, 'Emission Strength', f, st)
    shear.hide_render = sx < 1e-3
    kf(shear, 'hide_render', f)
    # spring glow pulse on "springs"
    socket_kf(M_SPRING, 'Emission Strength', f, 2.5 * max(0.0, 1 - abs(t - t_springs - 0.25) / 0.6))
    # camera
    loc, tg, lens = cam_at(t)
    camera_keyframe(cam, tgt, f, loc, tg, lens)

# make every fcurve linear (values are baked per frame)
linearize_keyframes()


# ---------------------------------------------------------------- 2D anchors for overlays
def px(p):
    v = world_to_camera_view(scn, cam, Vector(p))
    return [round(v.x * 1080, 1), round((1 - v.y) * 1920, 1)]


for f in range(NF):
    scn.frame_set(f)
    dg = bpy.context.evaluated_depsgraph_get()
    i = 2
    pts = {
        'spring': px(springs[i].matrix_world @ Vector((0, 0, SPRING_H0 * 0.5))),
        'driver': px(drivers[i].matrix_world @ Vector((0, 0, DRIVER_LEN * 0.5))),
        'keypin': px(key_pins[i].matrix_world @ Vector((0, 0, KEY_PIN_LEN[i] * 0.5))),
        'shear_l': px((-0.45, -0.2, 1.0)), 'shear_r': px((5.6, -0.2, 1.0)),
        'lock_top': px((2.6, 0, 3.75)), 'lock_bottom': px((2.6, 0, -1.5)),
        'bow': px(key_r.matrix_world @ Vector((-2.25, 0, -0.1))),
        'gaps': [px(rings[k].matrix_world @ Vector((0, 0, 0))) for k in range(5)],
    }
    anchors['pts'].append(pts)

write_scene(scn, args, anchors)
