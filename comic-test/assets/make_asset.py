# -*- coding: utf-8 -*-
"""
把素材库里的单件模型导出成可直接引用的 .blend。

用法（在 comic-test 目录下）：
    blender -b --python assets/make_asset.py -- boat_wooden umbrella_oilpaper
    blender -b --python assets/make_asset.py -- all
    blender -b --python assets/make_asset.py -- list

产物：
    assets/blend/<id>.blend     干净资产：只有几何（网格/骨架/空物体），没有灯、没有地板、没有相机
    assets/renders/asset_<id>.png  缩略图

为什么先存 .blend 再布灯：
    资产文件里带三盏面光和一块 14 米地板，别人引进来第一件事是删灯。
    所以顺序是 建模型 → 存干净文件 → 再布灯出缩略图。
"""
import bpy
import os
import sys
import math
import json
import subprocess

HERE = os.path.dirname(os.path.abspath(__file__))
COMIC = os.path.dirname(HERE)
LIBDIR = os.path.join(HERE, "lib")
for p in (HERE, COMIC, LIBDIR):
    if p not in sys.path:
        sys.path.insert(0, p)

os.environ.setdefault("ASSET_ONLY", "1")
os.environ.setdefault("SHOT", "0")

import look                                             # noqa: E402
import library as lb                                    # noqa: E402
from mathutils import Vector                            # noqa: E402

BLEND = os.path.join(HERE, "blend")
RENDERS = os.path.join(HERE, "renders")
os.makedirs(BLEND, exist_ok=True)
os.makedirs(RENDERS, exist_ok=True)


def argv():
    a = sys.argv
    return a[a.index("--") + 1:] if "--" in a else []


def clear():
    bpy.ops.object.select_all(action="SELECT")
    bpy.ops.object.delete()


def world_bbox(objs):
    # bound_box 要等 depsgraph 求值一次才是真实值，否则每个物体都报 ±1.0
    # （上一个物体的"包围盒 2.00 × 2.00 × 2.03"就是这么来的 —— 量到的是默认值）
    bpy.context.view_layer.update()
    lo = Vector((1e9, 1e9, 1e9))
    hi = Vector((-1e9, -1e9, -1e9))
    n = 0
    for ob in objs:
        if ob.type not in ("MESH", "CURVE", "SURFACE"):
            continue
        if ob.type == "MESH" and len(ob.data.vertices) == 0:
            continue          # 空网格的 bound_box 是 ±1，会把尺寸量成 2 米
        n += 1
        for c in ob.bound_box:
            w = ob.matrix_world @ Vector(c)
            for i in range(3):
                lo[i] = min(lo[i], w[i])
                hi[i] = max(hi[i], w[i])
    if n == 0:
        return None
    return lo, hi


def studio(center, radius, floor_z=0.0, bg="#5F6064", floor_col="#5E5F63"):
    """三灯 + 地板。缩略图只需要看清形体，不要戏剧光。

    floor_z 必须传物体自己的最低点，不能一律用 0：
    远山脊的 base_z 是 -8 m，地板摆在 0 会把它下面 8 米砍掉，
    只剩几个山头露在地平线上 —— 看上去像几何破了，其实是地板挡的。
    """
    sc = bpy.context.scene
    w = bpy.data.worlds.new("W")
    sc.world = w
    w.use_nodes = True
    node = w.node_tree.nodes["Background"]
    node.inputs[0].default_value = look.srgb(bg)
    node.inputs[1].default_value = 0.9

    bpy.ops.mesh.primitive_plane_add(size=radius * 4.0,
                                     location=(center.x, center.y, floor_z))
    bpy.context.object.data.materials.append(look.plain("floor", floor_col, rough=0.9))

    def area(loc, e, s):
        bpy.ops.object.light_add(type="AREA", location=loc)
        L = bpy.context.object
        L.data.energy = e
        L.data.size = s
        d = center - Vector(loc)
        L.rotation_euler = d.to_track_quat("-Z", "Y").to_euler()

    r = max(radius, 0.6)
    area(center + Vector((-1.6, -1.9, 2.0)) * r, 420.0 * r * r, 2.2 * r)
    area(center + Vector((2.0, -1.3, 0.9)) * r, 120.0 * r * r, 2.6 * r)
    area(center + Vector((0.4, 1.9, 1.7)) * r, 300.0 * r * r, 1.8 * r)


def setup_render():
    sc = bpy.context.scene
    sc.render.engine = "BLENDER_EEVEE"
    for k, v in (("taa_render_samples", 32), ("use_shadows", True),
                 ("shadow_ray_count", 3), ("use_fast_gi", False),
                 ("use_raytracing", False)):
        try:
            setattr(sc.eevee, k, v)
        except Exception:
            pass
    try:
        sc.eevee.shadow_normal_bias = 0.06
    except Exception:
        pass
    sc.render.resolution_x, sc.render.resolution_y = 720, 860
    sc.render.film_transparent = False
    sc.render.image_settings.file_format = "PNG"
    sc.view_settings.view_transform = "AgX"
    try:
        sc.view_settings.look = "AgX - Punchy"
    except Exception:
        pass


def shot(center, radius, path):
    d = radius * 3.4
    loc = center + Vector((-0.78, -0.86, 0.42)).normalized() * d
    bpy.ops.object.camera_add(location=loc)
    cam = bpy.context.object
    cam.rotation_euler = (center - loc).to_track_quat("-Z", "Y").to_euler()
    cam.data.type = "ORTHO"
    cam.data.ortho_scale = radius * 2.30
    bpy.context.scene.camera = cam
    bpy.context.scene.render.filepath = path
    bpy.ops.render.render(write_still=True)


def export(entry):
    aid = entry["id"]
    print("\n=== %s  %s" % (aid, entry["cn"]))
    ns = {"film": None, "look": look, "hu": None, "bpy": bpy}
    try:
        import film
        ns["film"] = film
    except Exception as e:
        print("  !! 无法 import film:", e)
        return None
    # **clear 必须在 import film 之后。**
    # film.py 是"import 即执行"：模块顶层就是 `if SHOT == "0":` 那一整场舆图。
    # 原来 clear() 在前面 —— 先把空场景清了一遍，再 import 把整张地图连同
    # 案面、纸、墨、灯全部建出来，于是 eval 出来的伞和那几百个地图物件一起
    # 被存进了 blend。后果是 s7 里凭空多出一块"画着房子和小河的白板"
    # （2026-11-27 就此排查了一个小时），资产文件也从 233 KB 涨到 4.1 MB。
    clear()
    if "hu." in entry["build"]:
        import humanoid
        ns["hu"] = humanoid
    try:
        eval(entry["build"], ns)
    except Exception as e:
        print("  !! 构造失败:", type(e).__name__, e)
        return None

    made = [o for o in bpy.context.scene.objects]
    bb = world_bbox(made)
    if bb is None:
        print("  !! 没有生成几何")
        return None
    lo, hi = bb
    size = hi - lo
    center = (lo + hi) * 0.5
    radius = max(size.x, size.y, size.z) * 0.5
    print("  bbox %.2f × %.2f × %.2f  center (%.2f, %.2f, %.2f)"
          % (size.x, size.y, size.z, center.x, center.y, center.z))

    bpy.ops.wm.save_as_mainfile(filepath=os.path.join(BLEND, aid + ".blend"))
    print("  saved blend/%s.blend  (%d objects)" % (aid, len(made)))

    # 深色资产要给深底，否则缩略图里只有几道高光浮着（雨就是这样）
    bg = entry.get("bg", "#5F6064")
    studio(center, radius, floor_z=lo.z, bg=bg,
           floor_col=entry.get("floor", "#5E5F63"))
    setup_render()
    shot(center, radius, os.path.join(RENDERS, "asset_%s.png" % aid))
    print("  thumb renders/asset_%s.png" % aid)
    return dict(id=aid, file="blend/%s.blend" % aid, thumb="renders/asset_%s.png" % aid,
                bbox=[round(v, 3) for v in (size.x, size.y, size.z)],
                center=[round(v, 3) for v in (center.x, center.y, center.z)],
                objects=len(made))


def catalog(rows):
    """写一份人看的清单（Markdown）。json 给程序，md 给人。"""
    p = os.path.join(HERE, "CATALOG.md")
    out = ["# 素材库清单", "",
           "> 由 `assets/make_asset.py` 自动生成，别手改；改 `assets/library.py` 再重跑。",
           "",
           "**已导出 %d / %d 件**。标「有 blend」的直接 `pull.add(id)` 取；"
           "标「内联」的还锁在 film.py 的镜头分支里，要先用一次才拿得到。" % (
               len([e for e in rows if e.get("file")]), len(rows)),
           "",
           "| 分类 | id | 中文名 | 尺寸 (米) | 原点 | 状态 | 用在 |",
           "|---|---|---|---|---|---|---|"]
    for c in lb.CATS:
        group = [e for e in rows if e["cat"] == c]
        if not group:
            continue
        out.append("| **%s** | | | | | | |" % c)
        for e in group:
            bb = e.get("bbox")
            size = " × ".join("%.2f" % v for v in bb) if bb else (
                " × ".join("%.2f" % v for v in e["size"]) if e.get("size") else "—")
            st = "有 blend" if e.get("file") else ("内联" if e["status"] == "inline" else "—")
            out.append("| | `%s` | %s | %s | %s | %s | %s |" % (
                e["id"], e["cn"], size, e.get("origin") or "—", st, e.get("used") or "—"))
    out += ["", "## 每件的注意事项", ""]
    for e in rows:
        if e.get("note"):
            out.append("- **`%s`** %s —— %s" % (e["id"], e["cn"], e["note"]))
    with open(p, "w") as f:
        f.write("\n".join(out) + "\n")
    print("CATALOG written %s" % p)


def main():
    args = argv()
    if not args or args[0] == "list":
        for c in lb.CATS:
            rows = lb.by_cat(c)
            if rows:
                print("\n[%s]  %d 件" % (c, len(rows)))
                for e in rows:
                    print("  %-20s %-28s %s" % (e["id"], e["cn"], e["status"]))
        return
    todo = lb.ready() if args[0] == "all" else [lb.by_id(a) for a in args]
    todo = [e for e in todo if e]
    out = []
    for e in todo:
        if not e.get("build"):
            print("skip %s（没有构造表达式，属于环境预设）" % e["id"])
            continue
        r = export(e)
        if r:
            out.append(r)

    # 回填到 library.json —— 必须先读旧文件再合并，
    # 否则只导一件就会把另外十件的 bbox/thumb 全洗掉（旧字段是实测值，源表里没有）
    p = os.path.join(HERE, "library.json")
    prev = {}
    if os.path.exists(p):
        try:
            with open(p) as f:
                for e in json.load(f).get("assets", []):
                    prev[e.get("id")] = e
        except Exception:
            prev = {}
    data = lb.dump()
    got = {r["id"]: r for r in out}
    for e in data["assets"]:
        old = prev.get(e["id"], {})
        for k in ("file", "thumb", "bbox", "center", "objects", "exported"):
            if k in old:
                e.setdefault(k, old[k])
        if e["id"] in got:
            e.update({k: v for k, v in got[e["id"]].items() if k != "id"})
            e["status"] = "ready"
    data["exported"] = len([e for e in data["assets"] if e.get("file")])
    with open(p, "w") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    print("\nWROTE library.json  exported=%d" % len(got))
    catalog(data["assets"])

    # 缩略图联系表
    pngs = [os.path.join(RENDERS, "asset_%s.png" % r["id"]) for r in out]
    if len(pngs) >= 2:
        pngs = [p for p in pngs if os.path.exists(p)]
        cols = min(4, len(pngs))
        rows = int(math.ceil(len(pngs) / float(cols)))
        cmd = ["ffmpeg", "-y", "-v", "error"]
        for p in pngs:
            cmd += ["-i", p]
        # 空位补一张同色底：不补的话 xstack 留的是纯黑方块，看着像丢了图
        n_full = cols * rows
        blank = ["-f", "lavfi", "-i", "color=c=0x3E4044:s=720x860:d=1"]
        cmd += blank * (n_full - len(pngs))
        pad = "".join("[%d:v]" % i for i in range(n_full))
        layout = "|".join("%d_%d" % ((i % cols) * 720, (i // cols) * 860)
                          for i in range(n_full))
        cmd += ["-filter_complex",
                "%sxstack=inputs=%d:layout=%s[o]" % (pad, n_full, layout),
                "-map", "[o]", "-frames:v", "1",
                os.path.join(RENDERS, "library_sheet.png")]
        subprocess.run(cmd, check=False)
        print("sheet renders/library_sheet.png")


main()
print("DONE")
