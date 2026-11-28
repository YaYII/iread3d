# -*- coding: utf-8 -*-
"""
素材库自测：不碰 film.py，只用 pull 从 assets/blend 里拼一个完整镜头。

    blender -b --python assets/demo_pull.py

证明三件事：
  1. 一件资产不跑整镜就能拿到（append 一个 .blend，材质跟着来）；
  2. 人体拼进来之后还能现场摆姿势（22 骨 + 累乘四元数）；
  3. 道具能按**骨骼算出来的手部位置**摆上去 —— 不用手调坐标。

拼的是 s2 那一幕的味道：老人撑伞立在岸边，船泊在旁边，雨落下来。
"""
import bpy
import os
import sys
import math
from mathutils import Vector

HERE = os.path.dirname(os.path.abspath(__file__))
COMIC = os.path.dirname(HERE)
for p in (HERE, COMIC, os.path.join(HERE, "lib")):
    if p not in sys.path:
        sys.path.insert(0, p)

import pull                                             # noqa: E402
import look                                             # noqa: E402

RENDER = os.path.join(HERE, "renders", "demo_pull.png")

# ------------------------------------------------------------------ 清场
bpy.ops.object.select_all(action="SELECT")
bpy.ops.object.delete()

# ------------------------------------------------------------------ 取件
man = pull.add("human_male_175", at=(0.0, 0.0, 0.0), rot=(0, 0, 0.0))

# 右手抬到撑伞的位置，左手自然垂着
arm = pull.pose(man, [("clavicle.R", (1, 0, 0), -14),
                      ("upper_arm.R", (1, 0, 0), -72), ("upper_arm.R", (0, 0, 1), 10),
                      ("upper_arm.R", (0, 1, 0), -14), ("forearm.R", (1, 0, 0), -62),
                      ("upper_arm.L", (1, 0, 0), 8), ("forearm.L", (1, 0, 0), -20)])
bpy.context.view_layer.update()

# 手掌根的世界坐标 —— 伞柄就落在这里，不用试
grip = arm.matrix_world @ arm.pose.bones["hand.R"].head
print("右手位置 (%.2f, %.2f, %.2f)" % (grip.x, grip.y, grip.z))
# 伞柄立在他手下面的地上：伞面中心 h=1.95，正好落在头顶上方 0.4 m，
# 而 1.56 m 的右手正在柄上 —— 这两个数是同一套比例，不用调
pull.add("umbrella_held", at=(grip.x, grip.y, 0.0))

pull.add("boat_wooden", at=(3.6, 0.4, 0.0), rot=(0, 0, 0.28))
pull.add("stone_scatter", at=(0.0, 0.0, 0.0))
pull.add("rain", at=(0.0, 0.0, 0.0))
print("取件完成：%d 个物体，%d 个材质" % (len(bpy.data.objects), len(bpy.data.materials)))

# ------------------------------------------------------------------ 地
bpy.ops.mesh.primitive_plane_add(size=40.0, location=(0, 0, 0))
bpy.context.object.data.materials.append(look.mud("ground"))

# ------------------------------------------------------------------ 灯与机位
w = bpy.data.worlds.new("W")
bpy.context.scene.world = w
w.use_nodes = True
w.node_tree.nodes["Background"].inputs[0].default_value = look.srgb("#4A5058")
w.node_tree.nodes["Background"].inputs[1].default_value = 0.7

bpy.ops.object.light_add(type="AREA", location=(-3.2, -4.2, 5.4))
key = bpy.context.object
key.data.energy, key.data.size = 1600.0, 5.0
key.rotation_euler = ((Vector((-3.2, -4.2, 5.4)) - Vector((0, 0, 1.2)))
                      .to_track_quat("Z", "Y").to_euler())

target = Vector((1.4, 0.2, 1.00))
loc = Vector((4.4, -7.4, 2.30))
bpy.ops.object.camera_add(location=loc)
cam = bpy.context.object
cam.rotation_euler = (loc - target).to_track_quat("Z", "Y").to_euler()
cam.data.lens = 42.0
bpy.context.scene.camera = cam

sc = bpy.context.scene
sc.render.engine = "BLENDER_EEVEE"
sc.render.resolution_x, sc.render.resolution_y = 1280, 720
sc.eevee.taa_render_samples = 32
try:
    sc.eevee.shadow_normal_bias = 0.06
    sc.eevee.use_fast_gi = False
    sc.eevee.use_raytracing = False
except Exception:
    pass
sc.view_settings.view_transform = "AgX"
try:
    sc.view_settings.look = "AgX - Punchy"
except Exception:
    pass
sc.render.filepath = RENDER
bpy.ops.render.render(write_still=True)
print("WROTE", RENDER)
