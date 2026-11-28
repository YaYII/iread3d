"""手部专项探针：只建「前臂 + 手」，融合后渲三个角度。

全量 build() 要一分钟起，改手的迭代不能每轮都等它。
"""
import os
import sys
import subprocess
import math

import bpy
from mathutils import Vector

HERE = os.path.dirname(os.path.abspath(__file__))
COMIC = "/Users/yingyang/Documents/project/workbudyy/iread/comic-test"
for p in (os.path.join(COMIC, "assets", "lib"), COMIC):
    if p not in sys.path:
        sys.path.insert(0, p)

import look                                                  # noqa: E402
import humanoid as hu                                        # noqa: E402

OUT = "/tmp/handchk"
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

src = list(hu.build_arm(P, [m_skin], root).values()) + hu.build_hand(P, [m_skin], root)
body = hu.fuse(src, voxel=0.0016, smooth_factor=0.18, smooth_iters=10, name="handchk")
print("VERTS", len(body.data.vertices), "FACES", len(body.data.polygons))

# ---- 灯 ----
sc = bpy.context.scene
w = bpy.data.worlds.new("W")
sc.world = w
w.use_nodes = True
bg = w.node_tree.nodes["Background"]
bg.inputs[0].default_value = look.srgb("#6B6C70")
bg.inputs[1].default_value = 0.55


def area(loc, energy, size, color="#FFFFFF", target=(0.28, 0, 0.76)):
    bpy.ops.object.light_add(type="AREA", location=loc)
    L = bpy.context.object
    L.data.energy = energy
    L.data.size = size
    L.data.color = look.srgb(color)[:3]
    d = Vector(target) - Vector(loc)
    L.rotation_euler = d.to_track_quat("-Z", "Y").to_euler()


area((-1.4, -2.0, 2.0), 420.0, 1.8, "#FFF3E2")     # 主光，左上前
area((1.9, -1.4, 0.9), 120.0, 2.2, "#DCE6F2")      # 补光，右前下
area((0.6, 2.2, 1.7), 300.0, 1.6, "#FFE9D2")       # 轮廓，后上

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

# 掠射角自遮挡条纹 = 阴影贴图 acne。5.2 没有 normal_bias，只能把阴影图
# 分辨率顶到 0.2 mm。**不加这个，指尖和指背会出现假的暗带与尖刺**，
# 而且很容易被当成几何问题去改模型 —— 上一轮就这么白改了四版。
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


C = (0.2790, 0.004, 0.752)
shoot((2.40, 0.02, 0.755), C, 0.255, os.path.join(OUT, "dors.png"))    # 背面（+X）
shoot((0.279, -2.40, 0.755), C, 0.255, os.path.join(OUT, "rad.png"))   # 桡侧（−Y，看拇指）
shoot((-1.55, -1.85, 0.75), C, 0.255, os.path.join(OUT, "obl.png"))    # 掌侧斜 —— 拇指只有从这个角度才看得见

subprocess.run(["ffmpeg", "-y", "-v", "error",
                "-i", os.path.join(OUT, "dors.png"),
                "-i", os.path.join(OUT, "rad.png"),
                "-i", os.path.join(OUT, "obl.png"),
                "-filter_complex", "hstack=inputs=3", "-frames:v", "1",
                os.path.join(OUT, "hand3.png")], check=False)
print("DONE", os.path.join(OUT, "hand3.png"))
