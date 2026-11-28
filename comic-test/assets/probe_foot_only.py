"""脚部专项探针：只建「左小腿 + 左脚」，融合后渲三个角度。

和 `probe_hand_only.py` 同一个道理：全量 build() 要一分钟起，改脚不能每轮
都等它。这里的机位是给**脚**选的：
  · 内侧视（−X 看过去）—— 内侧纵弓只有这个角度看得见；
  · 前上斜 —— 五个趾的分叉、趾缝、跖骨头穹顶；
  · 正俯视 —— 足背的宽窄收放、五趾长短差。
"""
import os
import sys
import subprocess

import bpy
from mathutils import Vector

HERE = os.path.dirname(os.path.abspath(__file__))
COMIC = "/Users/yingyang/Documents/project/workbudyy/iread/comic-test"
for p in (os.path.join(COMIC, "assets", "lib"), COMIC):
    if p not in sys.path:
        sys.path.insert(0, p)

import look                                                  # noqa: E402
import humanoid as hu                                        # noqa: E402

OUT = "/tmp/footchk"
os.makedirs(OUT, exist_ok=True)

bpy.ops.object.select_all(action="SELECT")
bpy.ops.object.delete()
for c in (bpy.data.meshes, bpy.data.materials, bpy.data.armatures):
    for b in list(c):
        if b.users == 0:
            c.remove(b)

P = hu._abduct(dict(hu.BASE), 8.0)
m_skin = look.skin("probe_skin", base="#9A7059", rough=0.56, sss=0.17, bump=0.20)

root = bpy.data.objects.new("probe_root", None)
bpy.context.collection.objects.link(root)

legs = hu.build_leg(P, [m_skin], root)
feet = hu.build_foot(P, [m_skin], root)
keep = [legs["shin_L"]] + [o for o in feet if o.name.endswith("_L")]
for o in list(legs.values()) + feet:
    if o not in keep:
        bpy.data.objects.remove(o, do_unlink=True)

body = hu.fuse(keep, voxel=0.0018, smooth_factor=0.18, smooth_iters=10,
               name="footchk")
print("VERTS", len(body.data.vertices), "FACES", len(body.data.polygons))

# ---- 灯 ----
sc = bpy.context.scene
w = bpy.data.worlds.new("W")
sc.world = w
w.use_nodes = True
bg = w.node_tree.nodes["Background"]
bg.inputs[0].default_value = look.srgb("#6B6C70")
bg.inputs[1].default_value = 0.55


def area(loc, energy, size, color="#FFFFFF", target=(0.10, -0.03, 0.05)):
    bpy.ops.object.light_add(type="AREA", location=loc)
    L = bpy.context.object
    L.data.energy = energy
    L.data.size = size
    L.data.color = look.srgb(color)[:3]
    d = Vector(target) - Vector(loc)
    L.rotation_euler = d.to_track_quat("-Z", "Y").to_euler()


area((-1.4, -2.0, 2.0), 420.0, 1.8, "#FFF3E2")
area((1.9, -1.4, 1.1), 120.0, 2.2, "#DCE6F2")
area((0.6, 2.2, 1.7), 300.0, 1.6, "#FFE9D2")

# 地面：不加就看不出足弓离地多少
bpy.ops.mesh.primitive_plane_add(size=3.0, location=(0.10, -0.03, 0.0))
gm = bpy.context.object
mat = bpy.data.materials.new("gm")
mat.use_nodes = True
bsdf = mat.node_tree.nodes["Principled BSDF"]
bsdf.inputs["Base Color"].default_value = look.srgb("#3E4045")
bsdf.inputs["Roughness"].default_value = 0.85
gm.data.materials.append(mat)

sc.render.engine = "BLENDER_EEVEE"
sc.render.resolution_x = 780
sc.render.resolution_y = 780
sc.render.film_transparent = False
sc.view_settings.view_transform = "AgX"
try:
    sc.view_settings.look = "AgX - Punchy"
except TypeError:
    pass
for fn, *a in ((setattr, sc.eevee, "taa_render_samples", 48),
               (setattr, sc.eevee, "use_shadows", True),
               (setattr, sc.eevee, "shadow_ray_count", 3),
               (setattr, sc.eevee, "shadow_step_count", 8),
               (setattr, sc.eevee, "shadow_resolution_scale", 1.0),
               (setattr, sc.eevee, "use_raytracing", False),
               (setattr, sc.eevee, "use_fast_gi", False)):
    try:
        fn(*a)
    except Exception as e:
        print("skip", e)

for L in bpy.data.lights:
    for k, v in (("shadow_maximum_resolution", 0.0002),
                 ("shadow_filter_radius", 1.4)):
        try:
            setattr(L, k, v)
        except AttributeError:
            pass


def shoot(loc, tgt, osc, path):
    bpy.ops.object.camera_add(location=loc)
    cam = bpy.context.object
    cam.data.type = "ORTHO"
    cam.data.ortho_scale = osc
    d = Vector(tgt) - Vector(loc)
    cam.rotation_euler = d.to_track_quat("-Z", "Y").to_euler()
    sc.camera = cam
    sc.render.filepath = path
    bpy.ops.render.render(write_still=True)
    print("  ->", os.path.basename(path))


C = (0.100, -0.048, 0.042)
shoot((-1.30, -0.048, 0.045), C, 0.30, os.path.join(OUT, "inner.png"))   # 内侧视：足弓
shoot((0.42, -0.60, 0.30), C, 0.32, os.path.join(OUT, "obl.png"))       # 前上斜：趾缝
shoot((0.100, -0.048, 1.10), C, 0.30, os.path.join(OUT, "top.png"))     # 俯视：足背

subprocess.run(["ffmpeg", "-y", "-v", "error",
                "-i", os.path.join(OUT, "inner.png"),
                "-i", os.path.join(OUT, "obl.png"),
                "-i", os.path.join(OUT, "top.png"),
                "-filter_complex", "hstack=inputs=3", "-frames:v", "1",
                os.path.join(OUT, "foot3.png")], check=False)
print("DONE", os.path.join(OUT, "foot3.png"))
