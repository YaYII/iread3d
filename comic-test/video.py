import bpy
import bmesh
import math
import os
import random
from mathutils import Vector

OUT = "/Users/yingyang/Documents/project/workbudyy/iread/comic-test/out/vid"
os.makedirs(OUT, exist_ok=True)
QUICK = os.environ.get("QUICK", "0") == "1"

PAPER = "#E9E1CE"
INK = "#20272A"
INDIGO = "#2E4C60"
FONT = "/System/Library/Fonts/Supplemental/Songti.ttc"
FPS = 24
DUR = 6
FRAMES = FPS * DUR


def srgb(hexstr, alpha=None):
    h = hexstr.lstrip("#")
    vals = [int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4)]
    lin = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in vals]
    return tuple(lin) + ((alpha,) if alpha is not None else ())


def mat(name, hexcol, rough=0.95, emit=0.0):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    b = m.node_tree.nodes.get("Principled BSDF")
    b.inputs["Base Color"].default_value = srgb(hexcol, 1.0)
    b.inputs["Roughness"].default_value = rough
    for key in ("Specular IOR Level", "Specular"):
        if key in b.inputs:
            b.inputs[key].default_value = 0.04
    if emit > 0:
        for key in ("Emission Color", "Emission"):
            if key in b.inputs:
                b.inputs[key].default_value = srgb(hexcol, 1.0)
        if "Emission Strength" in b.inputs:
            b.inputs["Emission Strength"].default_value = emit
    return m


def look_at(ob, target):
    d = Vector(target) - ob.location
    ob.rotation_euler = d.to_track_quat("-Z", "Y").to_euler()


def sphere(name, loc, scale, m, rot=(0, 0, 0), seg=48, ring=24):
    bpy.ops.mesh.primitive_uv_sphere_add(segments=seg, ring_count=ring, radius=1.0, location=loc)
    ob = bpy.context.object
    ob.name = name
    ob.scale = scale
    ob.rotation_euler = rot
    ob.data.materials.append(m)
    for p in ob.data.polygons:
        p.use_smooth = True
    return ob


def cyl(name, loc, radius, depth, m, rot=(0, 0, 0), verts=24):
    bpy.ops.mesh.primitive_cylinder_add(vertices=verts, radius=radius, depth=depth, location=loc)
    ob = bpy.context.object
    ob.name = name
    ob.rotation_euler = rot
    ob.data.materials.append(m)
    for p in ob.data.polygons:
        p.use_smooth = True
    return ob


def boat(name, loc, L, W, D, m, rot=(0, 0, 0), rings=16, sides=9):
    me = bpy.data.meshes.new(name)
    bm = bmesh.new()
    secs = []
    for i in range(1, rings):
        t = i / rings
        x = -L / 2 + L * t
        k = math.sin(math.pi * t) ** 0.42
        w = (W / 2) * k
        sheer = D * 0.55 + D * 0.45 * (1 - k) ** 2
        ring = []
        for j in range(sides):
            a = math.pi * j / (sides - 1)
            y = -w * math.cos(a)
            z = sheer - (sheer + D) * math.sin(a) ** 0.85
            ring.append(bm.verts.new((x, y, z)))
        secs.append(ring)
    for i in range(len(secs) - 1):
        for j in range(sides - 1):
            bm.faces.new((secs[i][j], secs[i][j + 1], secs[i + 1][j + 1], secs[i + 1][j]))
    tip_b = bm.verts.new((-L / 2, 0, D * 0.75))
    tip_s = bm.verts.new((L / 2, 0, D * 0.75))
    for j in range(sides - 1):
        bm.faces.new((tip_b, secs[0][j + 1], secs[0][j]))
        bm.faces.new((tip_s, secs[-1][j], secs[-1][j + 1]))
    bm.normal_update()
    bm.to_mesh(me)
    bm.free()
    ob = bpy.data.objects.new(name, me)
    ob.location = loc
    ob.rotation_euler = rot
    bpy.context.scene.collection.objects.link(ob)
    ob.data.materials.append(m)
    for p in ob.data.polygons:
        p.use_smooth = True
    return ob


def rain_mesh(name, count, x_range, y_range, z_range, width, m):
    me = bpy.data.meshes.new(name)
    bm = bmesh.new()
    rnd = random.Random(7)
    for _ in range(count):
        x = rnd.uniform(*x_range)
        y = rnd.uniform(*y_range)
        z = rnd.uniform(*z_range)
        h = rnd.uniform(0.22, 0.55)
        v = [bm.verts.new((x - width, y, z)), bm.verts.new((x + width, y, z)),
             bm.verts.new((x + width, y, z - h)), bm.verts.new((x - width, y, z - h))]
        bm.faces.new(v)
    bm.to_mesh(me)
    bm.free()
    ob = bpy.data.objects.new(name, me)
    bpy.context.scene.collection.objects.link(ob)
    ob.data.materials.append(m)
    return ob


bpy.ops.wm.read_factory_settings(use_empty=True)
try:
    bpy.context.preferences.edit.keyframe_new_interpolation_type = "LINEAR"
except Exception:
    pass
scene = bpy.context.scene
scene.render.fps = FPS
scene.frame_start = 1
scene.frame_end = FRAMES

M_INK = mat("ink", INK)

w = bpy.data.worlds.new("W")
scene.world = w
w.use_nodes = True
bg = w.node_tree.nodes.get("Background")
bg.inputs["Color"].default_value = srgb(PAPER, 1.0)
bg.inputs["Strength"].default_value = 1.05

bpy.ops.object.light_add(type="SUN", location=(0, 0, 10))
sun = bpy.context.object
sun.data.energy = 1.5
sun.data.angle = math.radians(25)
sun.data.color = srgb("#FFF7E8")
sun.rotation_euler = (math.radians(58), 0, math.radians(-22))

m_water = bpy.data.materials.new("water")
m_water.use_nodes = True
wb = m_water.node_tree.nodes.get("Principled BSDF")
wb.inputs["Base Color"].default_value = srgb("#9BA79C", 1.0)
wb.inputs["Roughness"].default_value = 0.16
for k in ("Specular IOR Level", "Specular"):
    if k in wb.inputs:
        wb.inputs[k].default_value = 0.55

m_far = mat("far", "#9FB0B2")
m_m1 = mat("m1", "#7B8F96")
m_m2 = mat("m2", "#98A9AC")
m_m3 = mat("m3", "#B4C1C0")
m_rain = mat("rain", "#8FA0A2", emit=0.35)

bpy.ops.mesh.primitive_plane_add(size=400, location=(0, 60, 0))
bpy.context.object.data.materials.append(m_water)

sphere("m_far_edge", (0, 150, -2.0), (120.0, 24.0, 3.2), m_m3)
sphere("m0", (24, 145, -3.0), (70.0, 22.0, 11.0), m_m2)
sphere("m1", (-14, 132, -2.6), (62.0, 20.0, 9.5), m_m1)
sphere("m2", (38, 118, -2.4), (50.0, 18.0, 7.0), m_m3)
sphere("m3", (-52, 108, -2.2), (42.0, 16.0, 6.2), m_m2)
sphere("bank", (6, 62, -1.4), (34.0, 7.0, 1.5), m_far)

boats = []
BOAT_DEF = [(-3.2, 2.0, 0.0, 4.3, 1.18, 0.46, 0.10),
            (2.4, 7.6, 0.0, 3.5, 0.98, 0.40, -0.24),
            (6.8, 13.2, 0.0, 3.0, 0.86, 0.34, 0.32)]
for i, (x, y, z, L, W, D, rz) in enumerate(BOAT_DEF):
    ob = boat(f"boat_{i}", (x, y, z), L, W, D, M_INK, rot=(0, 0, rz))
    boats.append((ob, x, y, z, rz, i))
    px = x - (L / 2 + 0.35) * math.cos(rz)
    py = y + (L / 2 + 0.35) * math.sin(rz)
    cyl(f"post_{i}", (px, py, 0.55), 0.045, 1.10, M_INK, verts=10)
    a = Vector((x - (L / 2 - 0.1) * math.cos(rz), y + 0.05, D * 0.7))
    b = Vector((px, py, 1.02))
    d = b - a
    rope = cyl(f"rope_{i}", ((a.x + b.x) / 2, (a.y + b.y) / 2, (a.z + b.z) / 2),
               0.010, d.length, M_INK, verts=6)
    rope.rotation_mode = "QUATERNION"
    rope.rotation_quaternion = d.to_track_quat("Z", "Y")

RAIN_H = 8.0
r1 = rain_mesh("rain_a", 700, (-9, 9), (-7, 22), (0.2, RAIN_H + 0.2), 0.0035, m_rain)
r2 = rain_mesh("rain_b", 700, (-9, 9), (-7, 22), (RAIN_H + 0.2, RAIN_H * 2 + 0.2), 0.0035, m_rain)
for rb in (r1, r2):
    rb.location = (0, 0, 0)
    rb.keyframe_insert("location", frame=1)
    rb.location = (0, 0, -RAIN_H)
    rb.keyframe_insert("location", frame=FRAMES + 1)

# boat bobbing
for ob, x, y, z, rz, i in boats:
    phase = i * 2.1
    amp = 0.028 - i * 0.004
    for f in range(1, FRAMES + 2, 4):
        t = (f - 1) / FPS
        ob.location = (x, y, z + amp * math.sin(t * 2.2 + phase))
        ob.rotation_euler = (amp * 0.9 * math.sin(t * 2.0 + phase + 0.6), 0,
                             rz + amp * 1.6 * math.sin(t * 1.7 + phase))
        ob.keyframe_insert("location", frame=f)
        ob.keyframe_insert("rotation_euler", frame=f)

# camera
bpy.ops.object.camera_add(location=(0.2, -6.6, 1.30))
cam = bpy.context.object
cam.data.lens = 46
look_at(cam, (-0.4, 14, 1.30))
scene.camera = cam
cam.keyframe_insert("location", frame=1)
cam.location = (-0.05, -4.85, 1.42)
cam.keyframe_insert("location", frame=FRAMES)
tgt = bpy.data.objects.new("tgt", None)
scene.collection.objects.link(tgt)
tgt.location = (-0.4, 14, 1.30)
c = cam.constraints.new("TRACK_TO")
c.target = tgt
c.track_axis = "TRACK_NEGATIVE_Z"
c.up_axis = "UP_Y"

# title
font = bpy.data.fonts.load(FONT)


def text_obj(name, body, size, loc):
    bpy.ops.object.text_add(location=loc)
    ob = bpy.context.object
    ob.name = name
    ob.data.font = font
    ob.data.body = body
    ob.data.size = size
    ob.data.align_x = "CENTER"
    ob.data.align_y = "CENTER"
    ob.rotation_euler = (math.radians(90), 0, 0)
    m = bpy.data.materials.new(name + "_m")
    m.use_nodes = True
    for attr, val in (("surface_render_method", "BLENDED"), ("blend_method", "BLEND")):
        if hasattr(m, attr):
            try:
                setattr(m, attr, val)
            except Exception:
                pass
    nt = m.node_tree
    for n in list(nt.nodes):
        if n.type != "OUTPUT_MATERIAL":
            nt.nodes.remove(n)
    out = nt.nodes.get("Material Output")
    em = nt.nodes.new("ShaderNodeEmission")
    em.inputs["Strength"].default_value = 1.0
    em.inputs["Color"].default_value = srgb(INK, 1.0)
    tr = nt.nodes.new("ShaderNodeBsdfTransparent")
    mx = nt.nodes.new("ShaderNodeMixShader")
    mx.inputs[0].default_value = 0.0
    nt.links.new(tr.outputs["BSDF"], mx.inputs[1])
    nt.links.new(em.outputs["Emission"], mx.inputs[2])
    nt.links.new(mx.outputs["Shader"], out.inputs["Surface"])
    ob.data.materials.append(m)
    return ob, mx


t1, e1 = text_obj("title", "青灯渡异录", 2.55, (0, 30, 5.20))
t2, e2 = text_obj("subtitle", "第 一 章 · 渡 口 卖 伞 人", 0.80, (0, 30, 3.02))

for mx, start in ((e1, 24), (e2, 38)):
    mx.inputs[0].default_value = 0.0
    mx.inputs[0].keyframe_insert("default_value", frame=start)
    mx.inputs[0].default_value = 1.0
    mx.inputs[0].keyframe_insert("default_value", frame=start + 26)


def make_paper_image():
    import numpy as np
    W = scene.render.resolution_x
    H = scene.render.resolution_y
    rng = np.random.default_rng(11)
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    blotch = (0.018 * np.sin(xx / 143.0 + 0.7) * np.sin(yy / 97.0 + 1.3)
              + 0.014 * np.sin(xx / 61.0 - 2.1) * np.sin(yy / 233.0 + 0.4))
    grain = rng.normal(0.0, 0.028, (H, W)).astype(np.float32)
    v = np.clip(1.0 + blotch + grain, 0.87, 1.09)
    px = np.empty((H, W, 4), dtype=np.float32)
    px[..., 0] = v
    px[..., 1] = v * 0.994
    px[..., 2] = v * 0.975
    px[..., 3] = 1.0
    img = bpy.data.images.new("papertex", W, H, alpha=False, float_buffer=False)
    img.pixels.foreach_set(px.ravel())
    return img


ng = bpy.data.node_groups.new("PaperComp", "CompositorNodeTree")
scene.compositing_node_group = ng
ng.interface.new_socket(name="Image", in_out="OUTPUT", socket_type="NodeSocketColor")
nodes, links = ng.nodes, ng.links
rl = nodes.new("CompositorNodeRLayers")
tex = nodes.new("CompositorNodeImage")
tex.image = make_paper_image()
try:
    mix = nodes.new("CompositorNodeMixRGB")
    mix.blend_type = "MULTIPLY"
    mix.inputs[0].default_value = 0.85
    a_in, b_in, out_sock = mix.inputs[1], mix.inputs[2], mix.outputs[0]
except Exception:
    mix = nodes.new("ShaderNodeMix")
    mix.data_type = "RGBA"
    mix.blend_type = "MULTIPLY"
    mix.inputs[0].default_value = 0.85
    a_in, b_in, out_sock = mix.inputs[6], mix.inputs[7], mix.outputs[2]
outn = nodes.new("NodeGroupOutput")
links.new(rl.outputs["Image"], a_in)
links.new(tex.outputs["Image"], b_in)
links.new(out_sock, outn.inputs[0])

scene.render.engine = "BLENDER_EEVEE"
try:
    scene.eevee.taa_render_samples = 24
except Exception:
    pass
scene.render.resolution_x = 1920
scene.render.resolution_y = 1080
scene.render.resolution_percentage = 100
scene.render.film_transparent = False
scene.render.image_settings.file_format = "PNG"
scene.render.image_settings.color_mode = "RGB"
try:
    scene.view_settings.view_transform = "Standard"
    scene.view_settings.look = "None"
except Exception:
    pass

if QUICK:
    scene.frame_set(70)
    scene.render.filepath = os.path.join(OUT, "preview.png")
    bpy.ops.render.render(write_still=True)
    print("PREVIEW DONE")
else:
    scene.render.filepath = os.path.join(OUT, "frame_")
    bpy.ops.render.render(animation=True)
    print("ANIM DONE")
