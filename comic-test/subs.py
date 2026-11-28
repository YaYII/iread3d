# -*- coding: utf-8 -*-
"""
字幕 / 字卡：用 Blender 渲染成带 alpha 的 PNG，交给 ffmpeg 按时间窗口叠加。
好处是文字完全脱离 3D 场景 —— 相机怎么动都不影响排版，改字只需重渲一张。
用法： blender -b --python subs.py

配色规则（2026-11-25 定）：画面从纸白底改成写实暗调后，墨字在湿泥/暗墙上
读不出来。判据是**局部对比**而不是"深色还是浅色"：
  · 压在亮天空上的片头字 → 墨色（实测 3.6:1，像印在照片上的字）
  · 压在 60–150 之间跳动的正片上 → 米色 + 柔边暗衬底（见 add_shadow）
衬底只改 PNG 的 alpha，不压整条画面，所以不会把镜头压灰。
"""
import bpy
import math
import os
import subprocess

FONT = "/System/Library/Fonts/Supplemental/Songti.ttc"
HERE = os.path.dirname(os.path.abspath(__file__)) if "__file__" in globals() else os.getcwd()
OUT = os.path.join(HERE, "subs")
os.makedirs(OUT, exist_ok=True)

RES_X, RES_Y = 1920, 1080
PX_PER_UNIT = 100.0          # ortho_scale 19.2 → 1920px
INK = "#241F19"
PAPER = "#EFE6D2"

scene = bpy.context.scene
bpy.ops.object.select_all(action="SELECT")
bpy.ops.object.delete()


def srgb(hexstr):
    h = hexstr.lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4))
    return tuple((c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4) for c in (r, g, b)) + (1.0,)


def flat_mat(name, hexcol):
    m = bpy.data.materials.new(name)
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
    em.inputs["Color"].default_value = srgb(hexcol)
    tr = nt.nodes.new("ShaderNodeBsdfTransparent")
    mx = nt.nodes.new("ShaderNodeMixShader")
    mx.inputs[0].default_value = 1.0
    nt.links.new(tr.outputs["BSDF"], mx.inputs[1])
    nt.links.new(em.outputs["Emission"], mx.inputs[2])
    nt.links.new(mx.outputs["Shader"], out.inputs["Surface"])
    return m


def luma(hexcol):
    h = hexcol.lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def add_shadow(path, tight=(5.0, 0.50), wide=(22.0, 0.24)):
    """给浅色字加柔边暗衬底。两层：tight 定义笔画边缘，wide 把整行从杂乱背景
    （书页竖栏、碎石、水面反光）里托出来。只作用于 alpha，不碰字色。
    没有衬底时，米色字压在本片最亮的一格（书页 p90≈150）上会被冲掉。"""
    ts, ta = tight
    ws, wa = wide
    tmp = path + ".sh.png"
    fc = (
        "[0:v]format=rgba,split=3[t][m1][m2];"
        "[m1]alphaextract,gblur=sigma=%.1f:sigmaV=%.1f,format=gray[k1];"
        "[m2]alphaextract,gblur=sigma=%.1f:sigmaV=%.1f,format=gray[k2];"
        "color=c=black:s=%dx%d,format=rgba[b1];"
        "color=c=black:s=%dx%d,format=rgba[b2];"
        "[b1][k1]alphamerge,colorchannelmixer=aa=%.2f[s1];"
        "[b2][k2]alphamerge,colorchannelmixer=aa=%.2f[s2];"
        "[s2][s1]overlay=0:0:format=auto[sd];"
        "[sd][t]overlay=0:0:format=auto[o]"
        % (ts, ts, ws, ws, RES_X, RES_Y, RES_X, RES_Y, ta, wa)
    )
    r = subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", path,
                        "-filter_complex", fc, "-map", "[o]",
                        "-frames:v", "1", "-pix_fmt", "rgba", tmp],
                       capture_output=True, text=True)
    if r.returncode == 0 and os.path.exists(tmp):
        os.replace(tmp, path)
    else:
        if os.path.exists(tmp):
            os.remove(tmp)
        print("SHADOW SKIP", path, r.stderr[-300:])


font = bpy.data.fonts.load(FONT)


def make_text(body, size, z, color, tracking=1.10):
    bpy.ops.object.text_add(location=(0, 0, z))
    ob = bpy.context.object
    ob.data.font = font
    ob.data.body = body
    ob.data.size = size
    ob.data.align_x = "CENTER"
    ob.data.align_y = "CENTER"
    ob.data.space_character = tracking
    ob.rotation_euler = (math.radians(90), 0, 0)
    ob.data.materials.append(flat_mat("m_" + body[:6], color))
    return ob


def make_rule(z, half_w, h, color):
    bpy.ops.mesh.primitive_plane_add(size=1.0, location=(0, 0, z))
    ob = bpy.context.object
    ob.scale = (half_w * 2, h, 1)
    ob.rotation_euler = (math.radians(90), 0, 0)
    ob.data.materials.append(flat_mat("m_rule", color))
    return ob


# --- 相机 ---
bpy.ops.object.camera_add(location=(0, -10, 0), rotation=(math.radians(90), 0, 0))
cam = bpy.context.object
cam.data.type = "ORTHO"
cam.data.ortho_scale = RES_X / PX_PER_UNIT
scene.camera = cam

# --- 世界：纯黑，透明底 ---
w = bpy.data.worlds.new("W")
scene.world = w
w.use_nodes = True
w.node_tree.nodes["Background"].inputs[1].default_value = 0.0

scene.render.engine = "BLENDER_EEVEE"
scene.eevee.taa_render_samples = 12
scene.render.resolution_x = RES_X
scene.render.resolution_y = RES_Y
scene.render.resolution_percentage = 100
scene.render.film_transparent = True
scene.render.image_settings.file_format = "PNG"
scene.render.image_settings.color_mode = "RGBA"
try:
    scene.view_settings.view_transform = "Standard"
    scene.view_settings.look = "None"
except Exception:
    pass

# ======================================================================
# 版式（z 单位 = 100px，0 为画面中心）
# ======================================================================
JOBS = [
    # (文件名, [(文本, 字号, z, 颜色)], 是否有分隔线)
    ("title", [("青灯渡异录", 1.30, 1.86, INK)], True),
    ("tsub", [("第一章 · 渡口卖伞人", 0.32, 0.58, INK)], False),
    ("l1", [("渡口泊着几条空船，缆绳在水里一浮一沉", 0.385, -3.45, PAPER)], False),
    ("l2", [("油纸伞一色靛青，撑开晾着，像一排停在雨里的鸟", 0.385, -3.45, PAPER)], False),
    ("l3", [("凡借出去又回来的，都要留一笔，算它走过一趟", 0.385, -3.45, PAPER)], False),
    ("l4", [("青瓷罩里的火苗稳稳的，没明，也没暗", 0.385, -3.45, PAPER)], False),
    ("l5", [("芦渡，伞一柄，未还", 0.58, -2.55, PAPER)], False),
    ("end_main", [("青灯渡异录", 0.94, 0.42, PAPER)], False),
    ("end_sub", [("第一章 · 渡口卖伞人", 0.30, -0.44, PAPER)], False),
    ("end_credit", [("纯程序化渲染 · Blender 5.2 + numpy 合成配乐", 0.21, -3.85, "#B9AE97")], False),
]

for name, items, rule in JOBS:
    for ob in list(scene.objects):
        if ob.type in ("FONT", "MESH"):
            bpy.data.objects.remove(ob, do_unlink=True)
    for body, size, z, color in items:
        make_text(body, size, z, color)
    if rule:
        make_rule(0.94, 2.40, 0.0055, INK)
    scene.render.filepath = os.path.join(OUT, name + ".png")
    bpy.ops.render.render(write_still=True)
    # 浅色字才需要衬底；墨字压在亮天空上，加暗衬底反而糊
    if any(luma(c) > 0.60 for _, _, _, c in items):
        add_shadow(scene.render.filepath)
    print("SUB OK", name, "shadow" if any(luma(c) > 0.60 for _, _, _, c in items) else "ink")

print("ALL SUBS DONE")
