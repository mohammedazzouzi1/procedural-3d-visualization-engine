"""Build and animate the procedural zipper example in Blender."""

import math
import sys
from pathlib import Path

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

ORANGE = (1.0, 0.22, 0.03)
CYAN = (0.05, 0.75, 1.0)
AMBER = (1.0, 0.55, 0.08)
P = 1.0                     # pitch per row
HZ = 0.25                   # half head thickness (z): heads stack L/R/L/R
Z_LO, Z_HI = -20.0, 16.0
BAND = (-3.6, 3.6)          # teeth that get the detail section cut
S_HALF = 1.6                # slider half height


# ---------------------------------------------------------------- helpers
# ---------------------------------------------------------------- materials
M_TOOTH_L = mat('tooth_l', (0.86, 0.64, 0.30), 1.0, 0.28, emit=CYAN, strength=0.0)
M_TOOTH_R = mat('tooth_r', (0.86, 0.64, 0.30), 1.0, 0.28, emit=AMBER, strength=0.0)
M_TAPE = mat('tape', (0.07, 0.16, 0.30), 0.0, 0.85)
M_SLIDER = mat('slider', (0.62, 0.64, 0.68), 1.0, 0.25)
M_WEDGE = mat('wedge', (0.62, 0.64, 0.68), 1.0, 0.25, emit=CYAN, strength=0.0)
M_CUT = mat('cutface', (1.0, 0.16, 0.02), 0.0, 0.55, emit=ORANGE, strength=1.3)
M_CUT2 = mat('cutface2', (1.0, 0.62, 0.12), 0.0, 0.5, emit=AMBER, strength=1.0)
M_LASER = mat('laser', (1.0, 0.3, 0.05), 0, 1, emit=ORANGE, strength=0.0)
set_alpha(M_LASER, 0.10)
M_EDGE = mat('laser_edge', (0, 0, 0), 0, 1, emit=ORANGE, strength=30.0)


# ---------------------------------------------------------------- tooth prototypes (built once, linked copies)
def make_tooth(name, m):
    """Build the left-row tooth with its nib and dimple centered at x = 0."""
    neck = box(-1.5, -0.6, -0.22, 0.22, -HZ * 0.8, HZ * 0.8, name=name)
    head = box(-0.7, 0.55, -0.3, 0.3, -HZ, HZ)
    boolean(neck, head, 'UNION')
    bevel(neck, 0.06, 2)
    apply_mods(neck)
    nib = cyl(0.17, 0.26, (0.0, 0.0, HZ + 0.0), verts=32)
    boolean(neck, nib, 'UNION')
    dim = cyl(0.215, 0.32, (0.0, 0.0, -HZ), verts=32)
    boolean(neck, dim, 'DIFFERENCE')
    smooth(neck)
    link(neck, m)
    return neck


proto_l = make_tooth('proto_l', M_TOOTH_L)
proto_r = make_tooth('proto_r', M_TOOTH_R)
proto_r.scale.x = -1                       # mirror: right row
bpy.context.view_layer.objects.active = proto_r
for o in bpy.context.view_layer.objects:
    o.select_set(o == proto_r)
bpy.ops.object.transform_apply(scale=True)
for p_ in (proto_l, proto_r):
    p_.hide_render = True
    p_.hide_viewport = True
    p_.location.z = -200

tape_proto_l = box(-4.2, -1.3, -0.07, 0.07, -P / 2 - 0.02, P / 2 + 0.02, name='tape_proto_l')
link(tape_proto_l, M_TAPE)
tape_proto_r = box(1.3, 4.2, -0.07, 0.07, -P / 2 - 0.02, P / 2 + 0.02, name='tape_proto_r')
link(tape_proto_r, M_TAPE)
for p_ in (tape_proto_l, tape_proto_r):
    p_.hide_render = True
    p_.hide_viewport = True
    p_.location.z = -200

# detail cutter for the band teeth (amber section)
tooth_section = (-10, 10, -40, -20, -6, 6)
cutter_t = section_cutter('cutter_t', tooth_section, M_CUT2)
M_CUT3 = mat('cutface3', (0.1, 0.7, 1.0), 0.0, 0.5, emit=CYAN, strength=1.0)
cutter_tr = section_cutter('cutter_tr', tooth_section, M_CUT3)

teeth = []   # (pivot, side, zc)
for side, proto, tproto, z0 in (('L', proto_l, tape_proto_l, 0.0), ('R', proto_r, tape_proto_r, P / 2)):
    k0, k1 = int(math.floor((Z_LO - z0) / P)), int(math.ceil((Z_HI - z0) / P))
    for k in range(k0, k1 + 1):
        zc = z0 + k * P
        piv = empty(f'piv_{side}{k}', loc=(0, 0, zc))
        in_band = BAND[0] <= zc <= BAND[1]
        if in_band:
            t = bpy.data.objects.new(f't_{side}{k}', proto.data.copy())
        else:
            t = bpy.data.objects.new(f't_{side}{k}', proto.data)
        bpy.context.collection.objects.link(t)
        t.parent = piv
        if in_band:
            md = t.modifiers.new('cut', 'BOOLEAN')
            md.operation, md.solver, md.material_mode = 'DIFFERENCE', 'EXACT', 'TRANSFER'
            md.object = cutter_t if side == 'L' else cutter_tr
        teeth.append((piv, side, zc))

# continuous tapes: one strip per side, each row of vertices hooked to its tooth pivot
bpy.context.view_layer.update()
for side in ('L', 'R'):
    rows = sorted([(zc, piv) for piv, sd, zc in teeth if sd == side], key=lambda r: r[0])
    sg = -1 if side == 'L' else 1
    xs = [sg * v for v in (1.15, 2.0, 3.0, 4.0)]
    me = bpy.data.meshes.new(f'tape_{side}')
    verts, faces = [], []
    for i, (zc, _) in enumerate(rows):
        verts += [(x, 0.0, zc) for x in xs]
        if i:
            a, b = (i - 1) * 4, i * 4
            for j in range(3):
                faces.append((a + j, a + j + 1, b + j + 1, b + j))
    me.from_pydata(verts, [], faces)
    tape = bpy.data.objects.new(f'tape_{side}', me)
    bpy.context.collection.objects.link(tape)
    for i, (zc, piv) in enumerate(rows):
        vg = tape.vertex_groups.new(name=f'r{i}')
        vg.add(list(range(i * 4, i * 4 + 4)), 1.0, 'REPLACE')
        hk = tape.modifiers.new(f'h{i}', 'HOOK')
        hk.object, hk.vertex_group = piv, f'r{i}'
        hk.matrix_inverse = piv.matrix_world.inverted()
    so = tape.modifiers.new('sol', 'SOLIDIFY')
    so.thickness, so.offset = 0.14, 0.0
    tape.data.materials.append(M_TAPE)
    for poly in tape.data.polygons:
        poly.use_smooth = True

# ---------------------------------------------------------------- slider (local: centre at origin)
slider = empty('slider')


def plate(name, y0, y1):
    # trapezoid plate: bottom half-width 2.5, top half-width 3.5, z in [-S_HALF, S_HALF]
    me = bpy.data.meshes.new(name)
    hw0, hw1 = 2.5, 3.5
    vs = []
    for y in (y0, y1):
        vs += [(-hw0, y, -S_HALF), (hw0, y, -S_HALF), (hw1, y, S_HALF), (-hw1, y, S_HALF)]
    faces = [(0, 1, 2, 3), (7, 6, 5, 4), (0, 4, 5, 1), (1, 5, 6, 2), (2, 6, 7, 3), (3, 7, 4, 0)]
    me.from_pydata(vs, [], faces)
    o = bpy.data.objects.new(name, me)
    bpy.context.collection.objects.link(o)
    bevel(o, 0.12, 3, 30)
    apply_mods(o)
    return o


front = plate('slider_front', -0.62, -0.36)
back = plate('slider_back', 0.36, 0.62)
# side flanges: hold the tooth necks inside the Y channel (left/right walls, open slots for the tapes)
flanges = []
for sgn in (-1, 1):
    me = bpy.data.meshes.new('flange')
    vs = []
    for y in (-0.62, 0.62):
        vs += [(sgn * 2.3, y, -S_HALF), (sgn * 2.5, y, -S_HALF), (sgn * 3.5, y, S_HALF), (sgn * 3.3, y, S_HALF)]
    faces = [(0, 1, 2, 3), (7, 6, 5, 4), (0, 4, 5, 1), (1, 5, 6, 2), (2, 6, 7, 3), (3, 7, 4, 0)]
    me.from_pydata(vs, [], faces)
    fo = bpy.data.objects.new('flange', me)
    bpy.context.collection.objects.link(fo)
    for poly in fo.data.polygons:
        poly.use_smooth = False
    flanges.append(fo)
# the wedge (point of the Y): diamond post between the plates, pointing down
me = bpy.data.meshes.new('wedge')
vs = []
for y in (-0.38, 0.38):
    vs += [(0.0, y * 0.9, -0.05), (0.4, y * 0.9, 0.75), (0.0, y * 0.9, S_HALF), (-0.4, y * 0.9, 0.75)]
faces = [(0, 1, 2, 3), (7, 6, 5, 4), (0, 4, 5, 1), (1, 5, 6, 2), (2, 6, 7, 3), (3, 7, 4, 0)]
me.from_pydata(vs, [], faces)
wedge = bpy.data.objects.new('wedge', me)
bpy.context.collection.objects.link(wedge)
link(wedge, M_WEDGE)
# pull tab on the front plate
tab = box(-0.5, 0.5, -1.05, -0.85, -4.6, -1.3, name='pull_tab')
bevel(tab, 0.15, 4)
apply_mods(tab)
hole = box(-0.25, 0.25, -2, 2, -4.1, -3.3)
boolean(tab, hole)
bridge = box(-0.35, 0.35, -0.9, -0.6, -1.75, -1.1, name='bridge')
boolean(tab, bridge, 'UNION')
for o in [front, back, tab] + flanges:
    link(o, M_SLIDER)
    smooth(o)
for o in [front, back, tab, wedge] + flanges:
    o.parent = slider

# main section cutter: slices the slider (front half) to reveal the Y channel
cutter = section_cutter('cutter', (-1.95, 1.95, -10, 0, -1.25, 2.6), M_CUT, slider)
CUT_Y0 = cutter.location.y
boolean(front, cutter, keep=True, transfer=True)

laser = section_plane('laser', (0, 0, 0.675), 3.9, 3.85, M_LASER, slider)
bpy.ops.mesh.primitive_cube_add(size=1)
edge = bpy.context.active_object
edge.name = 'laser_edge'
edge.scale = (4.0, 0.02, 0.02)
link(edge, M_EDGE)
edge.visible_shadow = False
edge.parent = slider


grid_backdrop(scn, (0, 30.0, 0), 600)

area('key', (-12, -18, 12), 9000, 16, (1.0, 0.96, 0.92), target=(0, 0, -2))
area('fill', (16, -16, -6), 3500, 16, (0.85, 0.9, 1.0), target=(0, 0, -2))
area('rim', (6, 14, 12), 6000, 12, (0.35, 0.75, 1.0), target=(0, 0, -2))
area('low', (-6, -14, -20), 3000, 12, (1.0, 0.95, 0.9), target=(0, 0, -8))

cam, tgt = camera_rig(scn)


# ---------------------------------------------------------------- timeline
t_end = TIM['duration']
ZS0 = -8.0
ev = {
    'slider': W('slider', 'slider'), 'pull_up': W('zip', 'pull'), 'tooth': W('zip', 'one'),
    'nest_drop': W('nest', 'drops'), 'locks': W('nest', 'locks'), 'sideways': W('hold', 'sideways'),
    'holds': W('hold', 'holds'), 'down': W('open', 'slide'), 'pries': W('open', 'pries'),
}
ZS = [(0, ZS0), (ev['slider'] - 0.1, ZS0), (ev['slider'] + 1.2, -5.0), (ev['pull_up'], -5.0),
      (L('zip', 'end') + 0.2, 8.0), (ev['down'], 8.0), (L('open', 'end') + 0.1, ZS0)]
ZS_FN = {1: ease, 3: lin, 5: lin}


def zs_at(t):
    if t <= ZS[0][0]:
        return ZS[0][1]
    for i, ((t0, v0), (t1, v1)) in enumerate(zip(ZS, ZS[1:])):
        if t0 <= t <= t1:
            fn = ZS_FN.get(i, ease)
            return v0 + (v1 - v0) * fn((t - t0) / (t1 - t0 + 1e-9))
    return ZS[-1][1]


def spread(z, zs):
    """x offset of a tooth at height z for slider centre zs (0 = closed)."""
    lo, hi = zs - S_HALF + 0.3, zs - 0.1
    if z <= lo:
        return 0.0
    if z <= hi:
        return 1.0 * ease((z - lo) / (hi - lo))
    return min(6.0, 1.0 + (z - hi) * 0.32)


def hold_jitter(t):
    t0, t1 = ev['sideways'] + 0.1, L('hold', 'end') + 0.2
    if t0 <= t <= t1:
        a = (t - t0) / (t1 - t0)
        return 0.05 * math.sin(a * math.pi) * (1 + 0.4 * math.sin(t * 40))
    return 0.0


CUT = [(0, -3.0), (0.15, -3.0), (1.15, -0.30), (t_end - 0.6, -0.30), (t_end + 0.6, -3.0)]
TCUT = [(0, -30.0), (L('teeth') + 0.4, -30.0), (L('teeth') + 1.0, 0.0), (L('teeth', 'end') + 0.2, 0.0),
        (L('teeth', 'end') + 0.6, -30.0), (L('nest') - 0.3, -30.0), (L('nest') + 0.3, 0.0),
        (L('hold', 'end') + 0.2, 0.0), (L('hold', 'end') + 0.6, -30.0)]


def shot(name, t):
    zs = zs_at(t)
    if name == 'OPEN':
        return (9.0, -30.0, 2.0), (0.0, 0, -2.5)
    if name == 'WIDE':
        return (5.0, -36.0, 0.0), (0.0, 0, -2.0)
    if name == 'SLIDER':
        return (3.0, -13.0, zs + 3.0), (0.0, 0, zs + 0.6)
    if name == 'BAND':
        return (2.6, -7.6, 1.6), (0.0, 0, -0.6)
    if name == 'BAND_T':
        return (2.4, -8.4, -1.6), (0.0, 0, -3.0)
    if name == 'BANDWIDE':
        return (3.5, -12.0, 2.5), (0.0, 0, -0.2)
    if name == 'ORBIT':
        return (-15.0, -30.0, 3.0), (0.0, 0, -2.0)
    raise KeyError(name)


CAMS = [(0.0, 'OPEN'), (min(1.6, L('teeth') - 0.3), 'OPEN'), (min(2.6, L('teeth') - 0.15), 'SLIDER'),
        (L('teeth') - 0.1, 'SLIDER'), (L('teeth') + 0.5, 'BAND_T'),
        (L('stagger') + 0.1, 'BAND_T'), (L('stagger') + 0.8, 'BANDWIDE'), (L('channel') - 0.1, 'BANDWIDE'),
        (L('channel') + 0.6, 'SLIDER'), (L('nest') - 0.4, 'SLIDER'), (L('nest') + 0.3, 'BAND'),
        (L('hold', 'end'), 'BAND'), (L('open') + 0.4, 'SLIDER'), (L('release'), 'SLIDER'), (L('release') + 0.9, 'WIDE'),
        (L('tapes') + 0.3, 'WIDE'), (L('tapes', 'end'), 'ORBIT'), (L('overview') + 0.7, 'OPEN'), (t_end + 1.0, 'OPEN')]


def cam_at(t):
    if t <= CAMS[0][0]:
        return shot(CAMS[0][1], t)
    for (t0, a), (t1, b) in zip(CAMS, CAMS[1:]):
        if t0 <= t <= t1:
            u = ease((t - t0) / (t1 - t0 + 1e-9))
            la, ta = shot(a, t)
            lb, tb = shot(b, t)
            return (tuple(la[i] + (lb[i] - la[i]) * u for i in range(3)),
                    tuple(ta[i] + (tb[i] - ta[i]) * u for i in range(3)))
    return shot(CAMS[-1][1], t)


ticks = []
prev = None
for f in range(NF):
    t = f / FPS
    zs = zs_at(t)
    slider.location.z = zs
    kf(slider, 'location', f, 2)
    jit = hold_jitter(t)
    for piv, side, zc in teeth:
        sgn = -1.0 if side == 'L' else 1.0
        dx = spread(zc, zs)
        slope = 0.0 if dx <= 0.0 else (0.32 if zc > zs - 0.1 else 0.6 * dx)
        piv.location.x = sgn * (dx + jit)
        piv.rotation_euler.y = -sgn * math.atan(min(0.32, slope)) * 0.9
        kf(piv, 'location', f, 0)
        kf(piv, 'rotation_euler', f, 1)
    if prev is not None:     # a tooth pair closes/opens when the slider throat passes it
        lo_prev, lo_now = prev - S_HALF + 0.3, zs - S_HALF + 0.3
        for _, side, zc in teeth:
            if min(lo_prev, lo_now) < zc <= max(lo_prev, lo_now):
                ticks.append(round(t, 3))
    prev = zs
    cy = seg(t, CUT)
    cutter.location.y = CUT_Y0 + cy
    kf(cutter, 'location', f, 1)
    sweeping = -2.9 < cy < -0.32
    laser.location.y = cy - 0.01
    kf(laser, 'location', f, 1)
    laser.hide_render = not sweeping
    kf(laser, 'hide_render', f)
    socket_kf(M_LASER, 'Emission Strength', f, 1.0 if sweeping else 0.0)
    edge.location = (0, cy - 0.02, 0.675 + 1.5 * math.sin(t * 7.0))
    kf(edge, 'location', f)
    edge.hide_render = not sweeping
    kf(edge, 'hide_render', f)
    cutter_t.location.y = seg(t, TCUT) - 10.0
    kf(cutter_t, 'location', f, 1)
    cutter_tr.location.y = cutter_t.location.y
    kf(cutter_tr, 'location', f, 1)
    st = pulse(t, L('stagger') + 0.3, L('stagger', 'end') + 0.2, 0.3)
    socket_kf(M_TOOTH_L, 'Emission Strength', f, 0.9 * st)
    socket_kf(M_TOOTH_R, 'Emission Strength', f, 0.9 * st)
    socket_kf(M_WEDGE, 'Emission Strength', f, 2.0 * max(pulse(t, ev['pries'] - 0.1, L('open', 'end') + 0.3),
                                                         pulse(t, W('channel', 'y-shaped'), L('channel', 'end') + 0.3)))
    loc, tg = cam_at(t)
    dist = (Vector(loc) - Vector(tg)).length
    ph = TAU * t / DUR
    loc = (loc[0] + 0.018 * dist * math.sin(3 * ph), loc[1], loc[2] + 0.012 * dist * math.sin(2 * ph + 1.0))
    camera_keyframe(cam, tgt, f, loc, tg)

linearize_keyframes()


# ---------------------------------------------------------------- anchors
def px(p):
    v = world_to_camera_view(scn, cam, Vector(p))
    return [round(v.x * 1080, 1), round((1 - v.y) * 1920, 1)]


piv_by = {(side, round(zc, 2)): piv for piv, side, zc in teeth}
anchors = {'fps': FPS, 'frames': NF, 'events': ev, 'ticks': sorted(set(ticks)),
           'lines': {k: [v['start'], v['end']] for k, v in LINES.items()}, 'pts': []}
for f in range(NF):
    scn.frame_set(f)
    zs = slider.location.z
    pl0 = piv_by[('L', 0.0)].matrix_world
    pr0 = piv_by[('R', 0.5)].matrix_world
    pl3 = piv_by[('L', -3.0)].matrix_world
    pr3 = piv_by[('R', -2.5)].matrix_world
    anchors['pts'].append({
        'nib': px(pl0 @ Vector((0.0, 0.0, HZ + 0.12))),
        'dimple': px(pr0 @ Vector((0.0, 0.0, -HZ + 0.1))),
        'nib_lo': px(pl3 @ Vector((0.0, 0.0, HZ + 0.12))),
        'dimple_lo': px(pr3 @ Vector((0.0, 0.0, -HZ + 0.1))),
        'tooth_l': px(pl0 @ Vector((-1.0, -0.3, 0.0))),
        'tooth_r': px(pr0 @ Vector((1.0, -0.3, 0.0))),
        'wedge': px((0.0, 0.0, zs + 0.5)),
        'channel': px((-1.9, 0.0, zs + 0.9)),
        'slider': px((0.0, -0.6, zs)),
        'chain': px((0.0, -0.3, zs - 4.0)),
    })

write_scene(scn, args, anchors)
