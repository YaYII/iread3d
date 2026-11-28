# -*- coding: utf-8 -*-
"""
构建人体资产：生成 → 绑骨 → 存 .blend → 渲转面图 + 姿势表。

用法（在 comic-test 目录下）：
    /Applications/Blender.app/Contents/MacOS/Blender -b --python assets/build_human.py
可选环境变量：
    H=1.68        目标身高（米），默认 1.75
    ONLY=pose     只渲姿势（turn / pose / blend）
    ONLY=head     只渲头部三视图（改脸的时候用，省掉转面图和姿势表）
    BG=dark       深色背景
"""
import bpy
import math
import os
import sys
import json
import subprocess

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
COMIC = os.path.dirname(HERE)
if COMIC not in sys.path:
    sys.path.insert(0, COMIC)

import look                                             # noqa: E402
from lib import humanoid as hu                          # noqa: E402
from mathutils import Vector                            # noqa: E402

BLEND = os.path.join(HERE, "blend")
RENDERS = os.path.join(HERE, "renders")
os.makedirs(BLEND, exist_ok=True)
os.makedirs(RENDERS, exist_ok=True)

H = float(os.environ.get("H", "1.75"))
ONLY = os.environ.get("ONLY", "")
SHOT = "human_male_%d" % round(H * 100)

TURN_W, TURN_H = 720, 1180
POSE_W, POSE_H = 780, 1120


def reset():
    bpy.ops.object.select_all(action="SELECT")
    bpy.ops.object.delete()
    for c in (bpy.data.meshes, bpy.data.materials, bpy.data.armatures):
        for b in list(c):
            if b.users == 0:
                c.remove(b)


def add_cam(loc, target, lens=None, ortho=None):
    bpy.ops.object.camera_add(location=loc)
    cam = bpy.context.object
    d = Vector(target) - Vector(loc)
    cam.rotation_euler = d.to_track_quat("-Z", "Y").to_euler()
    cam.data.sensor_fit = "VERTICAL"
    cam.data.sensor_height = 24.0
    if ortho:
        cam.data.type = "ORTHO"
        cam.data.ortho_scale = ortho
    else:
        cam.data.lens = lens
    return cam


def studio():
    """棚拍：一盏主光 + 一盏补光 + 一盏轮廓光。不用 HDRI，看不出从哪来。"""
    sc = bpy.context.scene
    w = bpy.data.worlds.new("W")
    sc.world = w
    w.use_nodes = True
    bg = w.node_tree.nodes["Background"]
    if os.environ.get("BG") == "dark":
        bg.inputs[0].default_value = look.srgb("#2A2A2E")
        bg.inputs[1].default_value = 0.7
    else:
        bg.inputs[0].default_value = look.srgb("#6B6C70")
        bg.inputs[1].default_value = 0.85

    # 地面
    bpy.ops.mesh.primitive_plane_add(size=14.0, location=(0, 0, 0))
    fl = bpy.context.object
    fl.data.materials.append(look.plain("studio_floor", "#5E5F63", rough=0.88))

    def area(loc, energy, size, color="#FFFFFF", target=(0, 0, 1.0)):
        bpy.ops.object.light_add(type="AREA", location=loc)
        L = bpy.context.object
        L.data.energy = energy
        L.data.size = size
        L.data.color = look.srgb(color)[:3]
        d = Vector(target) - Vector(loc)
        L.rotation_euler = d.to_track_quat("-Z", "Y").to_euler()
        return L

    area((-2.30, -2.70, 3.10), 620.0, 2.4, "#FFF3E2")     # 主光，左上前
    area((2.90, -1.90, 1.55), 150.0, 3.0, "#DCE6F2")      # 补光，右下
    area((0.60, 2.90, 2.60), 420.0, 2.0, "#FFE9D2")       # 轮廓，后上方


def setup_render(w, h, samples=64):
    sc = bpy.context.scene
    sc.render.engine = "BLENDER_EEVEE"

    def opt(fn, *a):
        """逐条设，失败只丢这一条。

        上一版是整段塞在一个 try 里，而 Blender 5.2 删掉了
        `eevee.shadow_normal_bias` —— 第一条就抛，后面两条
        （use_raytracing / use_fast_gi）**从来没生效过**。
        屏幕上那些"胸口竖带、胯部方块"就是没关掉的空间 GI。
        """
        try:
            fn(*a)
        except Exception as e:
            print("eevee opt skip:", getattr(fn, "__name__", fn), e)

    opt(setattr, sc.eevee, "taa_render_samples", samples)
    opt(setattr, sc.eevee, "use_shadows", True)
    opt(setattr, sc.eevee, "shadow_ray_count", 3)
    opt(setattr, sc.eevee, "shadow_step_count", 8)
    # 掠射光下的自遮挡条纹 = 阴影贴图 acne。5.2 没有 normal_bias 了，
    # 只能靠提高阴影图分辨率压：shadow_maximum_resolution 是"一根像素
    # 最多覆盖多少米"，默认 1 mm，脸的特写要 0.2 mm。
    opt(setattr, sc.eevee, "shadow_resolution_scale", 1.0)
    for L in sc.objects:
        if L.type == "LIGHT":
            opt(setattr, L.data, "shadow_maximum_resolution", 0.0002)
            opt(setattr, L.data, "shadow_filter_radius", 1.4)
    # 屏幕空间步进追踪在这具曲面上留硬边矩形亮斑 —— 关掉，只留阴影贴图。
    opt(setattr, sc.eevee, "use_raytracing", False)
    # fast_gi 会沿屏幕空间打出两条笔直的明暗带 —— 关掉。
    opt(setattr, sc.eevee, "use_fast_gi", False)

    sc.render.resolution_x = w
    sc.render.resolution_y = h
    sc.render.resolution_percentage = 100
    sc.render.film_transparent = False
    sc.render.image_settings.file_format = "PNG"
    sc.render.image_settings.color_mode = "RGB"
    sc.view_settings.view_transform = "AgX"
    try:
        sc.view_settings.look = "AgX - Punchy"
    except Exception:
        pass


def shoot(cam, path):
    bpy.context.scene.camera = cam
    bpy.context.scene.render.filepath = path
    bpy.ops.render.render(write_still=True)
    print("  ->", os.path.basename(path))


# =====================================================================
reset()
HUM = hu.build(H=H, name="human")
parts = HUM["parts"]
arm = HUM["arm"]

nv = sum(len(o.data.vertices) for o in parts.values() if o is not None)
nf = sum(len(o.data.polygons) for o in parts.values() if o is not None)
print("VERTS", nv, "FACES", nf, "BONES", len(arm.data.bones))

# 资产 .blend 必须在布灯之前存 —— 存进去的应该是**干净的角色**：
# 只有网格、骨架、root 空物体。上一版是布完灯、铺完地板才存，
# 结果库里每个 .blend 都带着 3 盏面光和一块 14 米的地板，
# 别人引进来第一件事是删灯。
if ONLY not in ("pose",):
    bpy.ops.wm.save_as_mainfile(filepath=os.path.join(BLEND, SHOT + ".blend"))
    print("SAVED", SHOT + ".blend")

studio()

# ---------------- 转面图 ----------------
if ONLY in ("", "turn", "blend"):
    setup_render(TURN_W, TURN_H, samples=48)
    views = [("1", (0.00, -6.0, 0.90)), ("2", (-4.3, -4.3, 0.95)),
             ("3", (-6.0, 0.0, 0.90)), ("4", (0.0, 6.0, 0.90))]
    for (nm, loc) in views:
        cam = add_cam(loc, (0, 0, 0.90), ortho=2.02)
        shoot(cam, os.path.join(RENDERS, "turn_%s.png" % nm))
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-framerate", "1", "-start_number", "1",
                    "-i", os.path.join(RENDERS, "turn_%d.png"),
                    "-vf", "tile=4x1", "-frames:v", "1",
                    os.path.join(RENDERS, "human_turnaround.png")], check=False)

# 局部探针：问题出在头还是在手，看全图是看不出来的
# ONLY=head 只跑头部三张 —— 改脸的时候要反复看，不该连带渲转面图和姿势表
HEAD_PROBES = [("head_f", (0.00, -3.0, 1.625), (0, 0, 1.625), 0.26),
               ("head_34", (-2.1, -2.2, 1.640), (0, 0, 1.625), 0.26),
               ("head_s", (-3.0, 0.0, 1.625), (0, 0, 1.625), 0.26),
               # 特写：眼睛和嘴各一张。整头图里这两处只有 30 px，
               # 判断"像不像"必须放大 —— 前几轮都是凭整头图猜，白改了好几版。
               ("eye", (0.032, -1.2, 1.633), (0.032, 0.0, 1.633), 0.085),
               ("mouth", (0.0, -1.2, 1.566), (0.0, 0.0, 1.566), 0.105),
               # 耳：侧后方 40°，整只耳进画面。改耳必须看这张，
               # 正面图里耳只有 20 px，什么也看不出来。
               ("ear", (2.60, 0.35, 1.628), (0.070, 0.014, 1.619), 0.095)]

if ONLY in ("", "turn", "blend", "head"):
    setup_render(880, 880, samples=32)
    probes = list(HEAD_PROBES)
    if ONLY != "head":
        probes += [("shoulder", (0.17, -2.6, 1.30), (0.17, 0.0, 1.30), 0.54),
                   # 手要侧着看。手腕下垂、掌心朝大腿时，正面只能看见食指那一侧，
                   # 四根指头前后叠在一起 —— "手是个锥子"有一半是因为看错了角度。
                   ("hand", (2.55, -1.30, 0.80), (0.20, 0.0, 0.775), 0.30),
                   ("foot", (0.10, -2.4, 0.10), (0.10, -0.03, 0.06), 0.34)]
    for (nm, loc, tgt, osc) in probes:
        cam = add_cam(loc, tgt, ortho=osc)
        shoot(cam, os.path.join(RENDERS, "probe_%s.png" % nm))
    if ONLY == "head":
        subprocess.run(["ffmpeg", "-y", "-v", "error",
                        "-i", os.path.join(RENDERS, "probe_head_f.png"),
                        "-i", os.path.join(RENDERS, "probe_head_34.png"),
                        "-i", os.path.join(RENDERS, "probe_head_s.png"),
                        "-filter_complex", "hstack=inputs=3", "-frames:v", "1",
                        os.path.join(RENDERS, "human_head.png")], check=False)
        subprocess.run(["ffmpeg", "-y", "-v", "error",
                        "-i", os.path.join(RENDERS, "probe_eye.png"),
                        "-i", os.path.join(RENDERS, "probe_mouth.png"),
                        "-i", os.path.join(RENDERS, "probe_ear.png"),
                        "-filter_complex", "hstack=inputs=3", "-frames:v", "1",
                        os.path.join(RENDERS, "human_detail.png")], check=False)
    else:
        subprocess.run(["ffmpeg", "-y", "-v", "error",
                        "-i", os.path.join(RENDERS, "probe_head_f.png"),
                        "-i", os.path.join(RENDERS, "probe_head_34.png"),
                        "-i", os.path.join(RENDERS, "probe_head_s.png"),
                        "-i", os.path.join(RENDERS, "probe_shoulder.png"),
                        "-i", os.path.join(RENDERS, "probe_hand.png"),
                        "-i", os.path.join(RENDERS, "probe_foot.png"),
                        "-filter_complex", "hstack=inputs=3[a];"
                        "[3][4][5]hstack=inputs=3[b];[a][b]vstack", "-frames:v", "1",
                        os.path.join(RENDERS, "human_probe.png")], check=False)

# ---------------- 姿势表 ----------------
if ONLY in ("", "pose", "blend"):
    setup_render(POSE_W, POSE_H, samples=40)
    cam = add_cam((-3.05, -4.30, 1.42), (0, 0, 0.94), lens=62)
    names = ["stand", "umbrella", "lantern", "stride", "bow", "reach"]
    for i, nm in enumerate(names, 1):
        hu.apply_pose(arm, hu.POSES[nm])
        bpy.context.view_layer.update()
        shoot(cam, os.path.join(RENDERS, "pose_%d.png" % i))
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-framerate", "1", "-start_number", "1",
                    "-i", os.path.join(RENDERS, "pose_%d.png"),
                    "-vf", "tile=3x2", "-frames:v", "1",
                    os.path.join(RENDERS, "human_poses.png")], check=False)
    hu.apply_pose(arm, [])

# ---------------- 清单 ----------------
man = {
    "id": SHOT,
    "kind": "character",
    "file": "blend/%s.blend" % SHOT,
    "height_m": H,
    "heads_tall": 7.5,
    "verts": nv,
    "faces": nf,
    "bones": [b.name for b in arm.data.bones],
    "parts": sorted([k for k, v in parts.items() if v is not None]),
    "facing": "-Y",
    "origin": "脚底中心, z=0",
    "units": "meter",
    "scaled_by_root": "root 空物体等比缩放，比例不变",
    "poses": list(hu.POSES.keys()),
}
with open(os.path.join(HERE, "manifest_%s.json" % SHOT), "w") as f:
    json.dump(man, f, ensure_ascii=False, indent=2)
print("MANIFEST ok")
print("ALL DONE")
