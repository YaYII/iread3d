"""
架子床自检：建一张床，四面转一圈 + 一张低位侧看。
运行：
    blender -b --python demo_bed.py -- /tmp/bed
输出：<out>/bed_0001..0004.png（0/90/180/270 度）
"""
import math
import os
import sys

import bmesh
import bpy
from mathutils import Vector

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bedding                                    # noqa: E402


def mat(name, hexcol, rough=0.9, spec=0.2):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    b = m.node_tree.nodes.get("Principled BSDF")
    h = hexcol.lstrip("#")
    rgb = [int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4)]
    b.inputs["Base Color"].default_value = (*rgb, 1.0)
    b.inputs["Roughness"].default_value = rough
    for k in ("Specular IOR Level", "Specular"):
        if k in b.inputs:
            b.inputs[k].default_value = spec
            break
    return m


def main():
    out = (sys.argv[sys.argv.index("--") + 1] if "--" in sys.argv else "/tmp/bed")
    os.makedirs(out, exist_ok=True)
    # **先清掉启动场景的默认立方体/相机/灯** —— 那个 2×2×2 的白方块会
    # 正好卡在床底下，看起来像床身的箱体，查材质槽还查不出来（它没有床的材质）。
    bpy.ops.object.select_all(action="SELECT")
    bpy.ops.object.delete(use_global=False)

    mats = [mat("wood", "#6B3A1F", 0.52), mat("mat", "#BCA76E", 0.92),
            mat("sheet", "#D6CFBE", 0.94), mat("quilt", "#2F3D57", 0.93),
            mat("gauze", "#E8E4D8", 0.95)]
    if os.environ.get("DEBUG_COLORS") == "1":
        for i in range(5):
            b = mats[i].node_tree.nodes.get("Principled BSDF")
            rgb = ((1, 0, 0), (0, 1, 0), (0, 0, 1), (1, 1, 0), (0, 1, 1))[i]
            b.inputs["Base Color"].default_value = (*rgb, 1)
    # **帐是纱，必须半透明。** 不透明的帐就是一堵墙，会把床挡死。
    _g = mats[4]
    _gb = _g.node_tree.nodes.get("Principled BSDF")
    _gb.inputs["Alpha"].default_value = 0.32
    try:
        _g.blend_method = "BLEND"
    except Exception:
        pass
    M = {"wood": 0, "mat": 1, "sheet": 2, "quilt": 3, "gauze": 4}

    bm = bmesh.new()
    bedding.build_bed(bm, origin=(0.0, 0.0, 0.70), mats=M, net=True)
    me = bpy.data.meshes.new("bed")
    bm.to_mesh(me)
    bm.free()
    ob = bpy.data.objects.new("bed", me)
    for m in mats:
        ob.data.materials.append(m)
    bpy.context.collection.objects.link(ob)

    # 地面 + 光
    bpy.ops.mesh.primitive_plane_add(size=12, location=(0, 0, 0))
    bpy.ops.object.light_add(type="AREA", location=(2.6, -3.2, 3.4))
    bpy.context.object.data.energy = 240
    bpy.context.object.data.size = 3.0
    bpy.ops.object.camera_add(location=(2.6, -3.2, 1.35))
    cam = bpy.context.object
    cam.data.lens = 32
    d = Vector((0, 0, 0.9)) - cam.location
    cam.rotation_euler = d.to_track_quat("-Z", "Y").to_euler()
    bpy.context.scene.camera = cam

    sc = bpy.context.scene
    sc.render.engine = "BLENDER_EEVEE"
    sc.render.resolution_x, sc.render.resolution_y = 800, 600
    sc.render.film_transparent = False
    sc.eevee.taa_render_samples = 24

    for i, ang in enumerate((0.0, 90.0, 180.0, 270.0)):
        a = math.radians(ang)
        #  退到 4.6 米、高 1.85、32mm —— 整张床（含床顶 2.15）才进得了画
        cam.location = (4.6 * math.cos(a), 4.6 * math.sin(a) - 0.4, 1.85)
        d = Vector((0, 0, 0.95)) - cam.location
        cam.rotation_euler = d.to_track_quat("-Z", "Y").to_euler()
        sc.render.filepath = os.path.join(out, "bed_%04d" % (i + 1))
        bpy.ops.render.render(write_still=True)
    print("BED DEMO OK ->", out)


main()
