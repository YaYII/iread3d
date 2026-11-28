# -*- coding: utf-8 -*-
"""
《青灯渡异录》第一章 · 六镜试片
纯 Blender 脚本驱动，无任何生成模型。
用法： SHOT=1 blender -b --python film.py       (SHOT=1..6, SHOT=0 出预览帧)
"""
import bpy
import bmesh
import math
import os
import random
import sys
from mathutils import Euler, Matrix, Vector

HERE = os.path.dirname(os.path.abspath(__file__)) if "__file__" in globals() else os.getcwd()
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import look                                                    # noqa: E402

# 素材库取件（pull.add）。只 import 不取件 —— 60 MB 的 .blend 是懒加载的，
# 不调用 add() 的镜头一点代价都不付。
_ASSETS = os.path.join(HERE, "assets")
if _ASSETS not in sys.path:
    sys.path.insert(0, _ASSETS)
import pull                                                    # noqa: E402
import humanoid                                                # noqa: E402

SHOT = os.environ.get("SHOT", "1")
QUICK = os.environ.get("QUICK", "0") == "1"
CAMDBG = os.environ.get("CAMDBG", "0") == "1"
# 写实层开关。关掉就回到第一版的"墨色剪影 + 纸纹"外观，
# 方便对照——同一套几何，两种成片。
REAL = os.environ.get("REAL", "1") == "1"

# ---- 雨场：s7 与 s8 必须共用同一组数（见 shore_village 的注释）----
# 这一组是 s7/s8 **接片上共用的那两层**，必须逐字一致（末帧就是首帧）。
# 只裹着镜头脚下那条河：s7 在这条河上待 24 秒，雨得围着它。
# s8 从 51 米高处俯冲下来，画面远处是村子（x −44~−9），
# 那个距离上这两层细到 0.1 像素、本来就看不见 —— 所以 s8 另加一层
# `rain_high` 管远景，这一组原样不动。别把范围扩大到村子：
# 域一大，镜头就跑到边缘，s7 身边立刻少一半雨。
VRAIN_N = 3800
VRAIN_X = (-20.0, 10.0)
VRAIN_Y = (-14.0, 22.0)
VRAIN_W = 0.0020

# 风向**全片统一**：这一场雨在一夜之内，不能每个镜头各刮一个方向。
# 0.085 / 0.030 是「落 8 米横飘 0.72 米」≈ 5°，斜得看得见，又不至于像暴风雨。
WIND = (0.085, 0.030)
WIND_SPEED = 7.4            # m/s，真雨 7~9

OUTDIR = os.path.join(HERE, os.environ.get("OUTROOT", "film"))
os.makedirs(OUTDIR, exist_ok=True)

FPS = 24
# **测试用 720，出片用 1080。** 像素数差 2.25 倍，时间也差不多差 2.25 倍：
#   1080p 每帧 ~8 s，720p ~3.5 s（同为 32 采样）。`RES=720` 切低，`RES=1080` 切回。
_RQ = os.environ.get("RES", "1080")
RES_X, RES_Y = (1280, 720) if _RQ == "720" else (1920, 1080)
DUR = {"0": 144, "1": 288, "2": 264, "3": 240, "4": 240, "5": 288, "6": 120,
       "7": 576,      # 24 s —— 20 s 走 20 m 是 1 m/s，一路小跑，看不出"逐步揭示"
       "8": 192}      # 8 s 俯冲：接在 s7 前，和它拼成一次 32 s 不切的开场

# ---------------- palette ----------------
PAPER = "#E8E0CC"
INK = "#1A1712"
INDIGO = "#3D5560"

scene = bpy.context.scene
scene.render.fps = FPS

# 清空启动场景（默认 Cube / Camera / Light 会挡在镜头正前方）
bpy.ops.object.select_all(action="SELECT")
bpy.ops.object.delete()
for db in (bpy.data.meshes, bpy.data.materials, bpy.data.lights, bpy.data.cameras):
    for x in list(db):
        if x.users == 0:
            db.remove(x)


def srgb(hexstr, alpha=None):
    h = hexstr.lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4))
    lin = [(c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4) for c in (r, g, b)]
    return (lin[0], lin[1], lin[2], 1.0 if alpha is None else alpha)


def _shade(hexcol, k):
    """把颜色整体提亮/压暗 k 倍（线性空间），用来从一个基色派生出明暗两档。"""
    c = srgb(hexcol)
    return (min(1.0, c[0] * k), min(1.0, c[1] * k), min(1.0, c[2] * k), 1.0)


def _hex_of(hexcol, k):
    c = _shade(hexcol, k)
    # 回到 0-255 的 hex，look.py 的工厂都吃 hex
    out = []
    for v in c[:3]:
        s = v ** (1 / 2.2)
        out.append(max(0, min(255, int(round(s * 255)))))
    return "#%02X%02X%02X" % tuple(out)


# 名字 → 材质族。这里是整套改造的枢纽：
# 第一版所有东西都是一个近黑的反照率，靠轮廓说话；
# 现在要按名字判断它到底是什么东西，再给它一套对应的实体材质。
def _family(name):
    n = name.lower()
    if n.startswith("fz_"):
        n = n[3:]                      # 人物部件单独走 figure_mats，不该到这里
    if "rain" in n:
        return "rain"
    if "glow" in n:
        return "glow"
    if "skin" in n:
        return "skin"
    if "hair" in n or "beard" in n:
        return "hair"
    if "celadon" in n or "inkpot" in n or "porcelain" in n:
        return "ceramic"
    if n in ("ink", "inkbrush"):
        return "ink"
    if "umbrella" in n:
        return "paper"
    if n.startswith("um_rib") or n.startswith("rib") or "spoke" in n:
        return "bamboo"                    # 伞骨是竹子，不是纸 —— 同名族会一起变蓝
    if "rattan" in n or "bamboo" in n:
        return "bamboo"
    if "rope" in n:
        return "rope"
    if ("wood" in n or "table" in n or "trim" in n or "fit" in n
            or "post" in n or "hull" in n or "plank" in n):
        return "wood"
    if ("robe" in n or "skirt" in n or "sleeve" in n or "collar" in n
            or "inner" in n or "cover" in n or "cloth" in n or "silk" in n
            or "bag" in n):
        return "cloth"
    if "wall" in n or "plaster" in n:
        return "plaster"
    if "ground" in n or "mud" in n or "bank" in n or "shore" in n:
        return "mud"
    if "stone" in n or "rock" in n:
        return "stone"
    if "water" in n:
        return "water"
    if "paper" in n:
        return "page"
    if "mist" in n or "haze" in n or "far" in n or n in ("m0", "m1", "m2", "m3"):
        return "haze"
    return "plain"


_MAT_CACHE = {}


def _look_mat(name, hexcol, rough, emit, metal):
    """按材质族造一个写实材质。同一族 + 同一基色共用一个，避免重复建几百个节点树。"""
    fam = _family(name)
    key = (fam, hexcol, round(rough, 2), emit, metal)
    if key in _MAT_CACHE:
        return _MAT_CACHE[key]
    mnm = "%s_%s" % (fam, hexcol.lstrip("#"))
    if emit > 0 and fam == "glow":
        m = look.lantern_paper(mnm)
    elif fam == "rain":
        # 颜色要跟着调用方给：以前写死默认值，五个镜头的雨一个色
        m = look.rain_material(mnm, tint=_hex_of(hexcol, 1.02))
    elif fam == "wood":
        # 1.55/0.55 的明暗跨度过大：木纹会变成一条条橙黄的高光，
        # 一条用了几十年的船壳读成刚上过清漆的新杉木。
        m = look.wood(mnm, dark=_hex_of(hexcol, 0.62), light=_hex_of(hexcol, 1.22),
                      rough=rough, wet=0.55)
    elif fam == "bamboo":
        # -0.15 那一档是"上过漆的竹"的假设。船篷和伞骨都是素竹，
        # 粗糙度不该被压掉；压掉的直接后果是篾片出现一道镜面高光，
        # 26 片排在一起就成了一排黄铜条。
        m = look.bamboo(mnm, body=_hex_of(hexcol, 1.25),
                        node_col=_hex_of(hexcol, 0.45),
                        rough=max(0.42, rough - 0.04))
    elif fam == "rope":
        m = look.cloth(mnm, base=_hex_of(hexcol, 0.9), weave=_hex_of(hexcol, 1.35),
                       rough=0.9, weave_scale=340.0, sheen=0.2)
    elif fam == "cloth":
        # sheen 是布料的"绒毛散射"，给 0.42 在明亮的阴天里会把深色衣袍
        # 整体提亮到中灰 —— 一块靛蓝的布，读出来像洗白的麻。0.14 才留住颜色。
        m = look.cloth(mnm, base=_hex_of(hexcol, 0.85), weave=_hex_of(hexcol, 1.3),
                       rough=rough, sheen=0.14)
    elif fam == "paper":
        m = look.oiled_paper(mnm, base=hexcol, edge=_hex_of(hexcol, 1.5),
                             rough=rough, trans=0.05)
    elif fam == "plaster":
        m = look.plaster(mnm, base=_hex_of(hexcol, 1.0), rough=rough)
    elif fam == "mud":
        m = look.mud(mnm, dry=_hex_of(hexcol, 1.35), wet=_hex_of(hexcol, 0.55),
                     puddle=0.9, stones=1.0)
    elif fam == "stone":
        m = look.stone(mnm, base=_hex_of(hexcol, 1.2), rough=rough)
    elif fam == "water":
        m = look.water(mnm, tint=_hex_of(hexcol, 0.55))
    elif fam == "page":
        m = look.paper_page(mnm, base=hexcol)
    elif fam == "skin":
        m = look.skin(mnm, base=_hex_of(hexcol, 1.0), rough=rough)
    elif fam == "hair":
        m = look.hair(mnm, base=_hex_of(hexcol, 1.6),
                      streak=_hex_of(hexcol, 3.2), rough=rough)
    elif fam == "ceramic":
        m = look.plain(mnm, hexcol, rough=max(0.12, rough))
    elif fam == "haze":
        # 远山：不要纹理，要的是大气透视 —— 靠雾和天空自己拉开距离
        m = look.plain(mnm, hexcol, rough=1.0)
    else:
        m = look.plain(mnm, hexcol, rough=rough, metal=metal)
    _MAT_CACHE[key] = m
    return m


def mat(name, hexcol, rough=0.95, emit=0.0, metal=0.0):
    if REAL:
        return _look_mat(name, hexcol, rough, emit, metal)
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    b = m.node_tree.nodes.get("Principled BSDF")
    b.inputs["Base Color"].default_value = srgb(hexcol)
    b.inputs["Roughness"].default_value = rough
    b.inputs["Metallic"].default_value = metal
    if emit > 0:
        for k in ("Emission Color", "Emission"):
            if k in b.inputs:
                b.inputs[k].default_value = srgb(hexcol)
        if "Emission Strength" in b.inputs:
            b.inputs["Emission Strength"].default_value = emit
    return m


# 船体主色：不是"墨"，是淋了雨的深色老木。
# 这一改，整条船的读法就变了 —— 从"一块剪影"变成"一根根钉起来的板"。
M_INK = mat("hull_wood", "#6A5136", rough=0.55)


def look_at(ob, target):
    d = Vector(target) - ob.location
    ob.rotation_euler = d.to_track_quat("-Z", "Y").to_euler()


def _bake_scale(ob):
    """把物体的缩放烘进网格。

    为什么必须这么做：所有程序化材质都用 Object 坐标取纹理。
    如果尺寸放在 ob.scale 上，Object 坐标永远归一化到 ±1，
    一块 40 米长的墙和一颗 10 厘米的钉子会得到同样多的噪声周期 ——
    墙上的灰泥会变成一团团"乌云"。烘进网格后，纹理尺度就是真实的米。
    """
    sc = tuple(ob.scale)
    if abs(sc[0] - 1.0) > 1e-6 or abs(sc[1] - 1.0) > 1e-6 or abs(sc[2] - 1.0) > 1e-6:
        ob.data.transform(Matrix.Diagonal(Vector(sc)).to_4x4())
        ob.scale = (1.0, 1.0, 1.0)


def sphere(name, loc, scale, m, rot=(0, 0, 0), seg=40, ring=20, parent=None):
    bpy.ops.mesh.primitive_uv_sphere_add(segments=seg, ring_count=ring, radius=1.0, location=loc)
    ob = bpy.context.object
    ob.name = name
    ob.scale = scale
    _bake_scale(ob)
    ob.rotation_euler = rot
    ob.data.materials.append(m)
    for p in ob.data.polygons:
        p.use_smooth = True
    if parent is not None:
        ob.parent = parent
    return ob


def cube(name, loc, scale, m, rot=(0, 0, 0), parent=None):
    bpy.ops.mesh.primitive_cube_add(size=1.0, location=loc)
    ob = bpy.context.object
    ob.name = name
    ob.scale = scale
    _bake_scale(ob)
    ob.rotation_euler = rot
    ob.data.materials.append(m)
    if parent is not None:
        ob.parent = parent
    return ob


def cyl(name, loc, radius, depth, m, rot=(0, 0, 0), verts=20, parent=None):
    bpy.ops.mesh.primitive_cylinder_add(vertices=verts, radius=radius, depth=depth, location=loc)
    ob = bpy.context.object
    ob.name = name
    ob.rotation_euler = rot
    ob.data.materials.append(m)
    for p in ob.data.polygons:
        p.use_smooth = True
    if parent is not None:
        ob.parent = parent
    return ob


def cone(name, loc, r1, r2, depth, m, rot=(0, 0, 0), verts=48, parent=None):
    bpy.ops.mesh.primitive_cone_add(vertices=verts, radius1=r1, radius2=r2, depth=depth, location=loc)
    ob = bpy.context.object
    ob.name = name
    ob.rotation_euler = rot
    ob.data.materials.append(m)
    for p in ob.data.polygons:
        p.use_smooth = True
    if parent is not None:
        ob.parent = parent
    return ob


# =====================================================================
#  程序化零件库
#  整部片子是「墨色剪影 + 纸纹」，部件不能靠颜色分层 —— 全靠轮廓线、
#  高光位置、以及真实的构造几何。下面这几把刷子提供 bmesh 级的原语，
#  一个零件一个网格，几十个零件也不会把场景拖垮。
# =====================================================================

_WOOD = {}


def wood_mats():
    """船用木作：压条 / 附件 / 篷席 / 绳索 / 灯。

    上一版这五档靠"粗糙度不同、反光度不同"来区分，因为全是同一个近黑色。
    写实版改成真的不同材料：压条是硬木（细纹、微亮），附件是松木（浅、哑），
    篷席是竹篾（有节、偏黄），绳索是麻（起毛、几乎全漫反射）。
    """
    if not _WOOD:
        _WOOD["trim"] = mat("wood_trim", "#6B5334", rough=0.42)
        _WOOD["fit"] = mat("wood_fit", "#7A6446", rough=0.62)
        _WOOD["mat"] = mat("rattan_mat", "#7C6C4C", rough=0.66)
        _WOOD["rope"] = mat("rope", "#8A7A56", rough=0.92)
        # 灯球：现在镜头会真的算它的照明，亮度可以低一些，
        # 靠暖色 + 透光（油纸）交代"这是一盏纸灯"
        _WOOD["glow"] = mat("lamp_glow", "#F1D2A2", rough=0.92, emit=1.12)
    return _WOOD


def bm_finish(bm, name, mats, parent=None, smooth=False, recalc=True):
    """bmesh 收尾：统一法线 → 出网格 → 建对象。mats 的顺序就是 material_index 的索引。"""
    if recalc:
        bmesh.ops.recalc_face_normals(bm, faces=list(bm.faces))
    me = bpy.data.meshes.new(name)
    bm.normal_update()
    bm.to_mesh(me)
    bm.free()
    if smooth:
        for p in me.polygons:
            p.use_smooth = True
    ob = bpy.data.objects.new(name, me)
    bpy.context.collection.objects.link(ob)
    for mm in mats:
        ob.data.materials.append(mm)
    if parent is not None:
        ob.parent = parent
    return ob


def empty_root(name, loc, rot=(0, 0, 0)):
    """组根节点：伞 / 人物都挂在这个空物体下，动它就整组动"""
    e = bpy.data.objects.new(name, None)
    e.empty_display_size = 0.12
    bpy.context.collection.objects.link(e)
    e.location = loc
    e.rotation_euler = rot
    return e


def bm_tube(bm, pts, r, mi=0, sides=6, closed=False, caps=True):
    """沿折线扫一根管。r 可以是标量也可以是逐点半径 —— 袖子、伞骨、缆绳都用它。"""
    P = [Vector(p) for p in pts]
    n = len(P)
    if n < 2:
        return
    rr = [float(r)] * n if isinstance(r, (int, float)) else [float(x) for x in r]
    rings = []
    for i in range(n):
        if closed:
            t = P[(i + 1) % n] - P[(i - 1) % n]
        else:
            t = P[min(i + 1, n - 1)] - P[max(i - 1, 0)]
        if t.length < 1e-9:
            t = Vector((0.0, 0.0, 1.0))
        t.normalize()
        up = Vector((0.0, 0.0, 1.0))
        if abs(t.dot(up)) > 0.96:
            up = Vector((0.0, 1.0, 0.0))
        n1 = t.cross(up)
        if n1.length < 1e-9:
            n1 = Vector((1.0, 0.0, 0.0))
        n1.normalize()
        n2 = t.cross(n1).normalized()
        ring = []
        for k in range(sides):
            a = 2.0 * math.pi * k / sides
            ring.append(bm.verts.new(P[i] + n1 * (rr[i] * math.cos(a))
                                     + n2 * (rr[i] * math.sin(a))))
        rings.append(ring)
    m = n if closed else n - 1
    for i in range(m):
        A, B = rings[i], rings[(i + 1) % n]
        for k in range(sides):
            f = bm.faces.new((A[k], A[(k + 1) % sides], B[(k + 1) % sides], B[k]))
            f.material_index = mi
    if caps and not closed:
        f = bm.faces.new(tuple(rings[0][::-1]))
        f.material_index = mi
        f = bm.faces.new(tuple(rings[-1]))
        f.material_index = mi


def bm_loft(bm, rings, mi=0, cap_start=False, cap_end=False):
    """把一串同点数的环连成筒。裙、身、袖、胡须全是这么长的。"""
    vr = [[bm.verts.new(Vector(p)) for p in ring] for ring in rings]
    for i in range(len(vr) - 1):
        a, b = vr[i], vr[i + 1]
        c = len(a)
        for k in range(c):
            f = bm.faces.new((a[k], a[(k + 1) % c], b[(k + 1) % c], b[k]))
            f.material_index = mi
    if cap_start:
        f = bm.faces.new(tuple(vr[0][::-1]))
        f.material_index = mi
    if cap_end:
        f = bm.faces.new(tuple(vr[-1]))
        f.material_index = mi
    return vr


def bm_ball(bm, c, r, mi=0, seg=18, ring=12, smooth=True):
    """椭球：逐圈放点再扇形封两极。灯球、手柄球、袖口结都用它。
    r 可以是标量或 (rx, ry, rz)。自建面是为了逐面控制 smooth ——
    船体是硬边平面着色，灯球必须圆，两者混在同一网格里。"""
    c = Vector(c)
    rx, ry, rz = (r, r, r) if isinstance(r, (int, float)) else tuple(r)
    rows = []
    for i in range(1, ring):
        ph = math.pi * i / ring
        s, zz = math.sin(ph), rz * math.cos(ph)
        rows.append([bm.verts.new((c.x + rx * s * math.cos(2.0 * math.pi * k / seg),
                                   c.y + ry * s * math.sin(2.0 * math.pi * k / seg),
                                   c.z + zz)) for k in range(seg)])
    for i in range(len(rows) - 1):
        A, B = rows[i], rows[i + 1]
        for k in range(seg):
            f = bm.faces.new((A[k], A[(k + 1) % seg], B[(k + 1) % seg], B[k]))
            f.material_index = mi
            f.smooth = smooth
    top = bm.verts.new((c.x, c.y, c.z + rz))
    bot = bm.verts.new((c.x, c.y, c.z - rz))
    for k in range(seg):
        f = bm.faces.new((top, rows[0][(k + 1) % seg], rows[0][k]))
        f.material_index = mi
        f.smooth = smooth
        f = bm.faces.new((bot, rows[-1][k], rows[-1][(k + 1) % seg]))
        f.material_index = mi
        f.smooth = smooth


def bm_box(bm, c, size, mi=0, rot=None):
    """注意：size 是全长，不是半径"""
    res = bmesh.ops.create_cube(bm, size=1.0)
    vs = res["verts"]
    M = Matrix.Translation(Vector(c))
    if rot is not None:
        M = M @ Euler(rot, "XYZ").to_matrix().to_4x4()
    M = M @ Matrix.Diagonal(Vector((size[0], size[1], size[2], 1.0)))
    bmesh.ops.transform(bm, matrix=M, verts=vs)
    fs = set()
    for v in vs:
        fs.update(v.link_faces)
    for f in fs:
        f.material_index = mi


def bm_slab(bm, a, b, u, hw, ht, mi=0):
    """沿 a→b 铺一块扁板，宽沿 u、厚沿 u×ab —— 桨叶、腰带、发带、下摆都能用"""
    a, b = Vector(a), Vector(b)
    d = b - a
    if d.length < 1e-9:
        return
    d.normalize()
    v = d.cross(Vector(u))
    if v.length < 1e-9:
        return
    v.normalize()
    w = v.cross(d).normalized()
    vs = []
    for p in (a, b):
        for su, sv in ((hw, ht), (hw, -ht), (-hw, -ht), (-hw, ht)):
            vs.append(bm.verts.new(p + w * su + v * sv))
    A, B = vs[:4], vs[4:]
    for k in range(4):
        f = bm.faces.new((A[k], A[(k + 1) % 4], B[(k + 1) % 4], B[k]))
        f.material_index = mi
    f = bm.faces.new(tuple(A[::-1]))
    f.material_index = mi
    f = bm.faces.new(tuple(B))
    f.material_index = mi


def ellipse_ring(cx, cy, z, rx, ry, n, phase=0.0, wob=0.0, freq=12):
    """一圈椭圆点，可加花瓣状的径向起伏（裙褶就靠它）"""
    pts = []
    for k in range(n):
        a = 2.0 * math.pi * k / n + phase
        m = 1.0 + wob * math.cos(freq * a)
        pts.append(Vector((cx + rx * m * math.cos(a), cy + ry * m * math.sin(a), z)))
    return pts


def boat(name, loc, L, W, D, m, rot=(0, 0, 0), rings=18, sides=9,
         gear=True, canopy=False, lantern=False):
    """木船：壳体 + 船舷压条 + 护舷木 + 座板 + 船底板 + 橹 + 系缆桩与缆环
    可选竹编船篷。全部塞进一个网格，因为调用方要整体做浮动关键帧。"""
    wm = wood_mats()
    sc = max(0.58, W / 1.18)
    bm = bmesh.new()

    def sec(t):
        k = math.sin(math.pi * t) ** 0.42
        w = (W / 2) * k
        # 舷弧（sheer）：船的两头必须翘起来。
        # 上一版 0.45*(1-k)^2 只抬了 0.2D，从侧面看就是一条直线 ——
        # 直线船舷的船，是"一块漂着的木板"。真实的木船，首尾各翘起半个吃水。
        sh = D * 0.50 + D * 0.62 * (1 - k) ** 1.7
        return -L / 2 + L * t, w, sh

    # ---- 壳体 ----
    secs = []
    for i in range(1, rings):
        t = i / rings
        x, w, sheer = sec(t)
        ring = []
        for j in range(sides):
            a = math.pi * j / (sides - 1)
            ring.append(bm.verts.new((x, -w * math.cos(a),
                                      sheer - (sheer + D) * math.sin(a) ** 0.85)))
        secs.append(ring)
    for i in range(len(secs) - 1):
        for j in range(sides - 1):
            f = bm.faces.new((secs[i][j], secs[i][j + 1], secs[i + 1][j + 1], secs[i + 1][j]))
            f.material_index = 0
    # 首尾的收口顶点必须落在**端部截面的舷弧高度**上。
    # 写死 D*0.72 的话，舷弧一抬高，船头就变成一个翘起来又突然断掉的刀尖。
    tip_b = bm.verts.new((-L / 2, 0, sec(1.0 / rings)[2] * 0.96))
    tip_s = bm.verts.new((L / 2, 0, sec(1.0 - 1.0 / rings)[2] * 0.96))
    for j in range(sides - 1):
        f = bm.faces.new((tip_b, secs[0][j + 1], secs[0][j]))
        f.material_index = 0
        f = bm.faces.new((tip_s, secs[-1][j], secs[-1][j + 1]))
        f.material_index = 0

    # ---- 首尾柱（stem / stern post）----
    # 船壳收敛成一个点，从侧面看就是一片**背光的三角面**，读作"船头被切了一刀"。
    # 真实木船的船头是一根竖直的柱子，两侧船壳贴到柱子上 —— 补上这根柱子之后，
    # 那片三角面才有"壳贴着柱子"的从属关系，而且轮廓上多了一条受光的竖边。
    #
    # 材质必须用 plain，不能走 wood 族：木纹的 Mapping 是按"船身长轴"给的
    # （scale 1,12,12），套在这根竖直的柱子上，纹理沿 Z 的变化快 12 倍，
    # 一圈圈横向条纹 —— 一根 8×40 px 的"小梯子"。涂过沥青的首尾柱正好是素的。
    m_stem = mat("stem_tar", "#4A3A28", rough=0.52)
    for sgn, tt in ((-1, 1.0 / rings), (1, 1.0 - 1.0 / rings)):
        sh = sec(tt)[2]
        x = sgn * (L / 2 - 0.006)
        bm_tube(bm, [(x, 0.0, -D * 0.90),
                     (x - sgn * 0.004, 0.0, sh * 0.52),
                     (x - sgn * 0.010, 0.0, sh + 0.020)],
                [0.030 * sc, 0.033 * sc, 0.024 * sc], 5, sides=7)

    # ---- 船舷压条：全片最有力的一根轮廓线 ----
    NS = 26
    for sgn in (-1, 1):
        pts = []
        for i in range(NS):
            t = 0.014 + 0.972 * i / (NS - 1)
            x, w, sh = sec(t)
            pts.append(Vector((x, sgn * (w + 0.005), sh - 0.007)))
        bm_tube(bm, pts, 0.020 * sc, 1, sides=6)

    # ---- 护舷木：舷侧一道横线，木船的身份特征 ----
    zs = -D * 0.30
    for sgn in (-1, 1):
        pts = []
        for i in range(NS):
            t = 0.055 + 0.890 * i / (NS - 1)
            x, w, sh = sec(t)
            s = min(1.0, max(1e-4, (sh - zs) / (sh + D)))
            y = w * math.cos(math.asin(s ** (1.0 / 0.85)))
            pts.append(Vector((x, sgn * (y + 0.005), zs)))
        bm_tube(bm, pts, 0.015 * sc, 2, sides=5)

    if gear:
        # ---- 座板 ×3：从水线看过去能横切舱内，船才不是个空壳 ----
        # 宽度要按座板两端各自的船宽取小值，否则平板四角会捅穿船壳，
        # 舷侧上就会多出两个小方疙瘩
        for t in (0.27, 0.52, 0.77):
            hws = []
            for tt in (t - 0.024, t, t + 0.024):
                _, w2, sh2 = sec(tt)
                s2 = min(1.0, (0.105 * D) / (sh2 + D))
                hws.append(w2 * math.cos(math.asin(s2 ** (1.0 / 0.85))))
            _, _, sh = sec(t)
            bm_box(bm, (sec(t)[0], 0.0, sh - 0.105 * D),
                   (0.095 * (L / 4.3), 2.0 * min(hws) * 1.006, 0.030 * sc), 2)

        # ---- 船底板三条，留缝 ----
        for j in (-1, 0, 1):
            bm_box(bm, (0.0, j * 0.16 * W, -D + 0.030 * sc),
                   (0.54 * L, 0.085 * W, 0.016 * sc), 2)

        # ---- 橹：斜搁在舱里，桨叶探出船首 ----
        p0 = Vector((-0.36 * L, -0.22 * W, 0.34 * D))
        p1 = Vector((0.36 * L, 0.18 * W, 0.40 * D))
        bm_tube(bm, [p0, p0.lerp(p1, 0.5), p1], 0.013 * sc, 2, sides=6)
        d = (p1 - p0).normalized()
        u = d.cross(Vector((0.0, 0.0, 1.0)))
        if u.length < 1e-6:
            u = Vector((1.0, 0.0, 0.0))
        u.normalize()
        bm_slab(bm, p0.lerp(p1, 0.735), p0.lerp(p1, 0.995), u, 0.055 * sc, 0.005, 2)

        # ---- 船首缆桩 + 铁环 ----
        x, w, sh = sec(0.90)
        bm_box(bm, (x, 0.0, sh + 0.045 * sc), (0.052, 0.046, 0.095 * sc), 2)
        ring = [Vector((x + 0.020 + 0.034 * math.cos(a), 0.0,
                        sh + 0.085 * sc + 0.034 * math.sin(a)))
                for a in [2.0 * math.pi * k / 10 for k in range(10)]]
        bm_tube(bm, ring, 0.006 * sc, 2, sides=4, closed=True, caps=False)

    # ---- 竹编船篷：三段可折叠的乌篷，二十六片竹片扎在拱箍上 ----
    #  三个要点：① 拱必须是“圆心在舷下”的圆弧 —— 半椭圆在根部切线竖直，
    #  远看就是一只集装箱；② 竹片要窄（26 片 ≈ 5 cm 一片），16 片时每片
    #  11 cm，远看是三块漆板；③ 三段要套接，不能留缝，缝会读成百叶窗。
    if canopy:
        CW = 1.002          # 篷脚要落在船舷压条上，悬空就会漏出一道缝
        AR = 0.300          # 拱高 = AR × 船宽

        def canopy_circle(sh, w, off=0.0):
            Wc = max(1e-4, w * CW)
            hh = AR * W
            R = (Wc * Wc + hh * hh) / (2.0 * hh) + off
            zc = sh + 0.004 + hh - R + off
            return zc, R, math.asin(min(1.0, Wc / R))

        def canopy_arc(x, sh, w, hk, u, off=0.0):
            """u ∈ [0,1] 沿拱从右舷走到左舷。给定舷边半宽 Wc 和拱高 hh，
            反解圆半径与圆心高度，弧就以 28° 左右向外张开落地。"""
            zc, R, ph = canopy_circle(sh, w, off)
            th = (2.0 * u - 1.0) * ph
            return Vector((x, -R * math.sin(th), zc + R * math.cos(th)))

        # 三段等高套接，接缝靠双箍交代 —— 做高差会在接缝处露出一圈黑缝，
        # 那圈缝远看就是两块拼起来的板。
        segs = [(-0.160, -0.005, 1.0), (-0.016, 0.122, 1.0), (0.116, 0.262, 1.0)]
        NSL = 26
        for (ta, tb, hk) in segs:
            xa, xb = ta * L, tb * L
            xs = [xa + (xb - xa) * i / 3.0 for i in range(4)]
            for j in range(NSL):
                u0 = j / NSL + 0.0012
                u1 = (j + 1) / NSL - 0.0012
                # 竹篾是压着叠起来的：偶数片抬 2.5 mm，每一道接缝都有自阴影，
                # 全部共面就退化成一张印了条文的纸板
                lift = 0.0025 if j % 2 == 0 else 0.0
                fr = []
                for x in xs:
                    _, w, sh = sec((x + L / 2) / L)
                    fr.append([canopy_arc(x, sh, w, hk, u, off=lift) for u in (u0, u1)])
                for i in range(len(fr) - 1):
                    A, B = fr[i], fr[i + 1]
                    f = bm.faces.new((bm.verts.new(A[0]), bm.verts.new(A[1]),
                                      bm.verts.new(B[1]), bm.verts.new(B[0])))
                    f.material_index = 3 if j % 2 == 0 else 2
            # 每段首尾各一道拱箍，套接处自然成双圈
            for x in (xa + 0.004, xb - 0.004):
                _, w, sh = sec((x + L / 2) / L)
                arc = [canopy_arc(x, sh, w, hk, j / 14.0, off=0.006) for j in range(15)]
                bm_tube(bm, arc, 0.0070 * sc, 1, sides=5)
            # 脊压条：沿拱顶一根细竹，微微上拱才不是一条直线
            ridge = [canopy_arc(x, sec((x + L / 2) / L)[2],
                                sec((x + L / 2) / L)[1], hk, 0.5, off=0.007)
                     + Vector((0, 0, 0.003 * math.sin(math.pi * i / 3.0)))
                     for i, x in enumerate(xs)]
            bm_tube(bm, ridge, [0.0100 * sc, 0.0112 * sc, 0.0102 * sc, 0.0084 * sc],
                    1, sides=5)

        # 前后篷口封板：先铺一张扇形底板，再压十二道横竹篾 ——
        # 单一张光板在背光侧是一片黑板，看不出是不是洞；横篾一压，
        # 观众立刻认出这是乌篷的篷门，而不是一只开口的管子。
        for (x, hk, mi) in ((segs[0][0] * L + 0.020, 1.0, 3),
                            (segs[-1][1] * L - 0.020, 1.0, 3)):
            _, w, sh = sec((x + L / 2) / L)
            pts = [canopy_arc(x, sh, w, hk, j / 12.0) for j in range(13)]
            ctr = bm.verts.new((x, 0.0, pts[6].z - 0.006))
            vs = [bm.verts.new(p) for p in pts]
            for j in range(12):
                f = bm.faces.new((ctr, vs[j], vs[j + 1]))
                f.material_index = mi
            # 横竹篾：从舷边一道一道压到拱顶，靠圆反解出每道的宽度
            zc, R, ph = canopy_circle(sh, w)
            z0 = sh + 0.004
            ztop = zc + R
            xs_face = x - 0.010 if x < 0 else x + 0.010
            for k in range(12):
                zz = z0 + (ztop - z0 - 0.016) * (k + 0.5) / 12.0
                half = math.sqrt(max(0.0, R * R - (zz - zc) ** 2))
                if half < 0.012:
                    continue
                bm_tube(bm, [(xs_face, -half * 0.995, zz), (xs_face, half * 0.995, zz)],
                        [0.0165 * sc, 0.0165 * sc], 3, sides=4)

    # ---- 灯杆：竹竿挑一盏青灯。杆、斜撑、扎绳、灯球全在船体里，
    #      灯球靠自发光材质发亮，跟着船走，不用另做关键帧 ----
    if lantern:
        px = -0.36 * L
        bz = 0.16 * D / 0.46
        az = 1.006                      # 杆顶（横臂起点）高度
        # 底脚木楔：没有它，杆就是插进船板里的一根棍
        bm_box(bm, (px, 0.0, bz + 0.028), (0.088 * sc, 0.074 * sc, 0.070 * sc), 2)
        # 杆身：下粗上细，还向舷外倾一点
        bm_tube(bm, [(px, 0.0, bz + 0.016), (px - 0.018, 0.0, 0.520),
                     (px - 0.042, 0.0, az)],
                [0.0182 * sc, 0.0156 * sc, 0.0122 * sc], 2, sides=7)
        # 横臂：略上扬，越到梢头越细
        bm_tube(bm, [(px - 0.044, 0.0, az), (px + 0.110, 0.0, az + 0.022),
                     (px + 0.262, 0.0, az + 0.030)],
                [0.0130 * sc, 0.0110 * sc, 0.0090 * sc], 2, sides=6)
        # 转角缠绳：三道细箍 + 一块加厚的扎结，直角就有了手工感
        for dx in (0.002, 0.026, 0.050):
            bm_tube(bm, [(px + dx, -0.020 * sc, az + 0.006),
                         (px + dx, 0.0, az + 0.003),
                         (px + dx, 0.020 * sc, az + 0.006)],
                    0.0040, 3, sides=4)
        bm_box(bm, (px + 0.026, 0.0, az + 0.002), (0.042, 0.048 * sc, 0.036), 3)
        # 斜撑：短木从杆身撑到横臂，三角形才立得住
        bm_tube(bm, [(px - 0.016, 0.0, 0.742), (px + 0.126, 0.0, az + 0.024)],
                0.0066 * sc, 2, sides=5)
        # 吊绳 → 上灯盖 → 灯球 → 下灯盖（灯球的上下极在 0.918 / 0.796）
        bm_tube(bm, [(px + 0.264, 0.0, az + 0.030), (px + 0.268, 0.0, 0.948)],
                0.0030, 3, sides=4)
        bm_tube(bm, [(px + 0.268, 0.0, 0.952), (px + 0.268, 0.0, 0.912)],
                [0.0180 * sc, 0.0148 * sc], 2, sides=8)
        bm_tube(bm, [(px + 0.268, 0.0, 0.800), (px + 0.268, 0.0, 0.786)],
                [0.0152 * sc, 0.0118 * sc], 2, sides=8)
        bm_ball(bm, (px + 0.268, 0.0, 0.857), (0.049, 0.049, 0.061), 4,
                seg=18, ring=12)

    # 六个槽位固定顺序：0 船壳 / 1 硬木 / 2 松木 / 3 竹篾 / 4 灯纸 / 5 沥青首尾柱。
    # 以前 glow 是按需 append 的，索引会随参数漂移 —— 首尾柱要加材质时就会串位。
    mats = [m, wm["trim"], wm["fit"], wm["mat"], wm["glow"], m_stem]
    ob = bm_finish(bm, name, mats, smooth=False)
    ob.location = loc
    ob.rotation_euler = rot
    return ob


def rod(name, p0, p1, r, m, verts=8, parent=None):
    """两点之间架一根圆柱 —— 伞骨用"""
    a, b = Vector(p0), Vector(p1)
    d = b - a
    bpy.ops.mesh.primitive_cylinder_add(vertices=verts, radius=r, depth=max(1e-5, d.length),
                                        location=(a + b) / 2.0)
    ob = bpy.context.object
    ob.name = name
    ob.rotation_euler = d.to_track_quat("Z", "Y").to_euler()
    ob.data.materials.append(m)
    if parent is not None:
        ob.parent = parent
    return ob


# =====================================================================
#  油纸伞
#  一把真伞的构成为：分片的伞面 + 沿口包边 + 伞骨 + 伞头 + 下巢撑骨 +
#  竹节伞杆 + 手柄。少了伞骨它只是个三角锥，少了包边沿口就没有厚度。
# =====================================================================

def umbrella(name, base, h, r, canopy_h, m_canopy, m_rib, m_wood, m_rope,
             rot=(0, 0, 0), ribs=12, closed=False, stand=False):
    """h 是伞面中心离地高度；base 是伞柄落地点 —— 倾斜必须绕这一点转，
    否则伞会连着柄一起飘在半空中。"""
    root = empty_root(name, base, rot)
    apex = h + canopy_h * 0.5
    rim = h - canopy_h * 0.5
    dth = 2.0 * math.pi / ribs

    if closed:
        # ---------- 收拢 ----------
        bm = bmesh.new()
        # 收拢的伞是一整根细长的捆扎物，不是杆顶挂个布包 —— 布要包住大半个杆
        prof = [(h + 0.190, 0.009), (h + 0.130, 0.022), (h + 0.050, 0.040),
                (h - 0.050, 0.052), (h - 0.200, 0.050), (h - 0.350, 0.038),
                (h - 0.500, 0.024), (h - 0.600, 0.008)]
        PL = 9
        rings = []
        for zz, rr in prof:
            ring = []
            for k in range(PL * 3):
                a = 2.0 * math.pi * k / (PL * 3)
                mm = 1.0 + 0.22 * math.cos(PL * a)
                ring.append((rr * mm * math.cos(a), rr * mm * math.sin(a), zz))
            rings.append(ring)
        bm_loft(bm, rings, 0)
        bm_finish(bm, name + "_silk", [m_canopy], parent=root, smooth=True)
        # 捆绳两道：收拢的伞是靠绳捆住的，没有绳就是一捆布
        bm = bmesh.new()
        for zc, rc in ((h - 0.075, 0.056), (h - 0.300, 0.049)):
            ring = [Vector((rc * math.cos(a), rc * math.sin(a), zc))
                    for a in [2.0 * math.pi * k / 12 for k in range(12)]]
            bm_tube(bm, ring, 0.0065, 0, sides=4, closed=True, caps=False)
        bm_finish(bm, name + "_tie", [m_rope], parent=root)
    else:
        # ---------- 撑开：伞面 ----------
        bm = bmesh.new()
        U, V, V0 = 6, 12, 0.05
        for i in range(ribs):
            th0 = dth * i
            grid = []
            for a in range(U + 1):
                u = a / U
                th = th0 + dth * u
                row = []
                for b in range(V + 1):
                    v = V0 + (1.0 - V0) * b / V
                    # 两根竹骨之间纸往下塌一点点 —— **只有一点点**。
                    # 上一版这里是 `sin(pi*u)` 打到 6.2% 的半径收缩，沿口又收到
                    # 10.5%，于是每一片纸的中段都被拽进去一截：整把伞的轮廓
                    # 变成二十四个花瓣，沿口一圈深波浪，读出来是"睡莲叶"或
                    # "铁皮灯罩"，不是伞。真油纸伞的纸是糊在骨上的，绷得很紧，
                    # 沿口由一圈竹骨顶着，**外轮廓几乎是正圆**。
                    sg = math.sin(math.pi * u) ** 1.6
                    wr = (0.0026 * math.sin(math.pi * 3.0 * u + i * 1.9) * v ** 1.2
                          + 0.0010 * math.sin(math.pi * 11.0 * u + i * 0.8) * v ** 1.8
                          + 0.0007 * math.sin(math.pi * 6.0 * v + i * 1.3) * v)
                    rr = r * v * (1.0 - 0.011 * sg) + wr * 0.4
                    # 骨棱：纸是"糊"在竹骨上的，所以每一道骨的位置都有
                    # 一条微微鼓起的窄脊 —— 从伞面这一侧看得见，从下面看
                    # 就是竹骨本身。没有这条脊，二十几片纸会读成一整块曲面。
                    lift = 0.0024 * v * (abs(2.0 * u - 1.0) ** 4)
                    # 母线：**近伞沿往下兜**。写成 `canopy_h * v` 是正圆锥，
                    # 正圆锥从侧面看就是一只斗笠；伞沿必须比伞头更陡，
                    # 纸在骨端是往下垂的 —— 这一条曲线是"伞"和"帽"的分界。
                    pf = 0.70 * v + 0.30 * v * v
                    zz = apex - canopy_h * pf - 0.018 * canopy_h * sg + wr + lift
                    row.append(bm.verts.new((rr * math.cos(th), rr * math.sin(th), zz)))
                grid.append(row)
            # 各片之间不共享顶点 —— 平滑着色到这里自然形成硬边，
            # 于是伞面上看得见二十几道棱，正是油纸伞该有的样子
            for a in range(U):
                for b in range(V):
                    f = bm.faces.new((grid[a][b], grid[a][b + 1],
                                      grid[a + 1][b + 1], grid[a + 1][b]))
                    f.material_index = 0
        # 沿口包边：**必须严格贴住纸边**，公式要和上面 v=1 那一行一模一样，
        # 差一点就是沿口和纸之间裂开一道缝（s7 第一次渲出来沿口是断的）。
        rimP = []
        for i in range(ribs):
            th0 = dth * i
            for a in range(U):
                u = a / U
                th = th0 + dth * u
                sg = math.sin(math.pi * u) ** 1.6
                rimP.append(Vector((r * (1.0 - 0.011 * sg) * math.cos(th),
                                    r * (1.0 - 0.011 * sg) * math.sin(th),
                                    rim - 0.018 * canopy_h * sg)))
        bm_tube(bm, rimP, 0.0046, 1, sides=4, closed=True, caps=False)
        # 伞骨：粗了就是"塑料骨架"，在逆光里是一圈铁丝。真竹骨在纸下只透出
        # 一道细棱，并且必须收在纸沿以内 —— 露头就成了一圈尖刺。
        for i in range(ribs):
            th = dth * i
            p0 = Vector((0.020 * r * math.cos(th), 0.020 * r * math.sin(th), apex - 0.012))
            p1 = Vector((r * 0.992 * math.cos(th), r * 0.992 * math.sin(th), rim - 0.001))
            bm_tube(bm, [p0, p1], 0.0030, 1, sides=4)

        bm_finish(bm, name + "_silk", [m_canopy, m_rib], parent=root, smooth=True)

        # ---------- 骨架 ----------
        bm = bmesh.new()
        bm_tube(bm, [(0, 0, apex - 0.02), (0, 0, apex + 0.070)], 0.019, 0, sides=8)
        bm_tube(bm, [(0, 0, apex + 0.070), (0, 0, apex + 0.094)], [0.019, 0.006], 0, sides=8)
        bm_tube(bm, [(0, 0, rim - 0.046), (0, 0, rim + 0.004)], 0.019, 0, sides=10)
        for i in range(ribs):
            th = dth * i
            p0 = Vector((0.017 * math.cos(th), 0.017 * math.sin(th), rim - 0.042))
            p1 = Vector((r * 0.52 * math.cos(th), r * 0.52 * math.sin(th),
                         apex - canopy_h * 0.445))
            # 撑骨是伞底下唯一一大片"杆子"。0.0042 配 24 根，低机位从伞下往上看
            # 就是一只蜘蛛 —— s7 里那三柄伞全毁在这二十四根黑棍上。
            bm_tube(bm, [p0, p1], 0.0024, 1, sides=3)
        bm_finish(bm, name + "_frame", [m_wood, m_rib], parent=root)

    # ---------- 伞杆 + 竹节 + 手柄 ----------
    bm = bmesh.new()
    bm_tube(bm, [(0, 0, 0.020), (0, 0, apex + 0.055)], 0.0125, 0, sides=8)
    for zz in (0.26, 0.52, 0.78, 1.04):
        if zz < h:
            bm_tube(bm, [(0, 0, zz - 0.006), (0, 0, zz + 0.006)], 0.0162, 0, sides=8)
    bm_finish(bm, name + "_shaft", [m_wood], parent=root)
    cyl(name + "_knob", (0, 0, 0.020), 0.026, 0.040, m_wood, verts=14, parent=root)

    # ---------- 伞架：地面上一只木圈，撑开的伞才站得住 ----------
    if stand:
        # 木伞架：一圈矮胖的木环 + 四根辐条 + 中心一个束住伞杆的木套。
        # 细环悬在离地 2 cm 处，远看就是一只铁丝呼拉圈。
        bm = bmesh.new()
        ring = [Vector((0.172 * math.cos(a), 0.172 * math.sin(a), 0.016))
                for a in [2.0 * math.pi * k / 18 for k in range(18)]]
        bm_tube(bm, ring, 0.023, 0, sides=5, closed=True, caps=False)
        for k in range(4):
            a = 2.0 * math.pi * k / 4 + 0.4
            bm_tube(bm, [(0.026 * math.cos(a), 0.026 * math.sin(a), 0.014),
                         (0.172 * math.cos(a), 0.172 * math.sin(a), 0.016)],
                    [0.016, 0.013], 0, sides=4)
        bm_tube(bm, [(0.0, 0.0, 0.002), (0.0, 0.0, 0.062)],
                [0.034, 0.030], 0, sides=10)
        bm_finish(bm, name + "_stand", [m_wood], parent=root)
    return root


# =====================================================================
#  汉服人物
#  水墨剪影里，人靠三样东西认出来：交领右衽的 V、广袖的外张、腰带。
#  所以这三样必须做真几何；脸只做必要的几笔 —— 眉、眼、鼻、须。
# =====================================================================

_FM = None


def figure_mats():
    """汉服老人。

    上一版是"墨色人形"：所有部件一个黑，靠高光位置分层。
    写实版必须给每种布一个颜色 —— 老人穿的是洗旧的靛蓝外袍、
    褐色的下裳、浅色的里襟和领，头发花白。
    这些颜色一给，人立刻从"剪影"变成"某个人"。
    """
    global _FM
    if _FM is None:
        _FM = {
            "robe": mat("fz_robe", "#313A44", rough=0.94),
            "skirt": mat("fz_skirt", "#423A30", rough=0.93),
            "sleeve": mat("fz_sleeve", "#3C444C", rough=0.92),
            "trim": mat("fz_trim", "#6A5A42", rough=0.66),
            "collar": mat("fz_collar", "#B7A685", rough=0.72),
            "inner": mat("fz_inner", "#D6CBB0", rough=0.92),
            "skin": mat("fz_skin", "#9C7460", rough=0.56),
            "skin2": mat("fz_skin2", "#8A6450", rough=0.60),
            # 老人的须发是花白，不是雪白 —— 给到 #6E6459 经 hair() 提亮后
            # 会变成一头白发，远看像顶着一顶白帽子。
            "hair": mat("fz_hair", "#4A423A", rough=0.58),
            # 眼睛必须单独给：上一版借用了 hair 的颜色，结果两只眼睛是**白的**。
            # 脸上一共就这几个像素，眼睛一亮，整张脸就假了。
            "eye": mat("fz_eye", "#241E19", rough=0.26),
            "brow": mat("fz_brow", "#6B6157", rough=0.55),
        }
    return _FM


def hanfu(prefix, base, facing=0.0, s=1.0, beard=True):
    """一个跪坐的老人。面朝本地 -Y，base 是落地点。"""
    F = figure_mats()
    root = empty_root(prefix, base, (0, 0, facing))
    # 环向采样 96：下裙有 18 道褶，N=28 时每道褶只摊到 1.5 个点 ——
    # 褶皱被采样率吃掉，裙子渲染出来是一个光滑的钟形罩，人才像模特架。
    # 褶的宽度必须大于等于两三个顶点，它才有明暗；否则只是"轮廓上有一点起伏"。
    N = 96
    ZW = 0.600 * s          # 腰
    ZH = 0.004 * s          # 下摆

    # 上衣的横剖面表 —— 交领要贴着胸口的曲面铺，所以得能查任意高度的半径
    prof = [(0.596, 0.148, 0.118, 0.000), (0.700, 0.168, 0.122, -0.008),
            (0.790, 0.192, 0.126, -0.016), (0.845, 0.190, 0.120, -0.020),
            (0.880, 0.170, 0.110, -0.023), (0.902, 0.126, 0.100, -0.025),
            (0.912, 0.098, 0.092, -0.026)]

    def torso_at(z):
        zz = z / s
        if zz <= prof[0][0]:
            return prof[0][1] * s, prof[0][2] * s, prof[0][3] * s
        for i in range(len(prof) - 1):
            z0, rx0, ry0, yo0 = prof[i]
            z1, rx1, ry1, yo1 = prof[i + 1]
            if z0 <= zz <= z1:
                f = (zz - z0) / (z1 - z0)
                return ((rx0 + (rx1 - rx0) * f) * s, (ry0 + (ry1 - ry0) * f) * s,
                        (yo0 + (yo1 - yo0) * f) * s)
        z1, rx1, ry1, yo1 = prof[-1]
        return rx1 * s, ry1 * s, yo1 * s

    def chest(th, z, out=0.0):
        """th=0 指正前方（-Y），向 +X 为正"""
        rx, ry, yo = torso_at(z)
        return Vector((math.sin(th) * (rx + out), -math.cos(th) * (ry + out) + yo, z))

    # ---------------- 下裙：十八道褶，膝前两个鼓包 ----------------
    bm = bmesh.new()
    rings = []
    NZ = 9
    for i in range(NZ):
        f = i / (NZ - 1)
        z = ZW - (ZW - ZH) * f ** 0.88
        rx = (0.150 + 0.118 * f ** 0.82) * s
        ry = (0.122 + 0.176 * f ** 0.82) * s
        ring = []
        for k in range(N):
            a = 2.0 * math.pi * k / N
            lb = 0.0
            for th0 in (-1.16, -1.98):     # 两个膝盖把裙摆顶出去
                d = math.atan2(math.sin(a - th0), math.cos(a - th0))
                lb += 0.10 * f ** 0.7 * math.exp(-(d / 0.50) ** 2)
            mm = 1.0 + 0.135 * f * math.cos(18.0 * a + 0.35) + 0.030 * f * math.cos(7.0 * a - 1.1) + lb
            ring.append((rx * mm * math.cos(a), ry * mm * math.sin(a) - 0.02 * s * f, z))
        rings.append(ring)
    bm_loft(bm, rings, 0)
    bm_finish(bm, prefix + "_skirt", [F["skirt"]], parent=root, smooth=True)

    # ---------------- 上衣 ----------------
    bm = bmesh.new()
    rings = [ellipse_ring(0.0, yo * s, z * s, rx * s, ry * s, N)
             for (z, rx, ry, yo) in prof]
    bm_loft(bm, rings, 0, cap_start=True, cap_end=True)
    bm_finish(bm, prefix + "_body", [F["robe"]], parent=root, smooth=True)

    # ---------------- 交领右衽 ----------------
    # 里襟是一块浅色，外襟是两片斜压上去的深色 —— 两色交界就是领缘
    bm = bmesh.new()

    def band(thA, thB, z0, z1, out, mi, nu=10, nt=4):
        g = []
        for i in range(nu + 1):
            u = i / nu
            z = z0 + (z1 - z0) * u
            a, b = thA(u), thB(u)
            g.append([bm.verts.new(chest(a + (b - a) * j / nt, z, out))
                      for j in range(nt + 1)])
        for i in range(nu):
            for j in range(nt):
                f = bm.faces.new((g[i][j], g[i][j + 1], g[i + 1][j + 1], g[i + 1][j]))
                f.material_index = mi

    Z0, Z1 = 0.612 * s, 0.876 * s

    def wv(u):
        return 0.030 + 0.205 * u ** 1.12

    # 里襟 / 领缘 / 外襟三层的出挑厚度不一样，领口才会有真正的台阶与阴影 ——
    # 三层齐平的话，同色布料压在一起，正面看就是一块黑板。
    # 里襟只到胸口（0.700）：交领就是两襟在胸下相交，浅色一直拉到腰上
    # 会读成一块围兜。
    band(lambda u: -wv(u), lambda u: wv(u), 0.700 * s, Z1, 0.004 * s, 2, nu=9, nt=6)
    for sgn in (1, -1):
        band(lambda u: sgn * wv(u), lambda u: sgn * (wv(u) + 0.062), Z0, Z1, 0.014 * s, 1)
        e0 = lambda u, sg=sgn: sg * (wv(u) + 0.062)
        e1 = lambda u, sg=sgn: sg * (wv(u) + 0.660)
        a_, b_ = (e0, e1) if sgn > 0 else (e1, e0)
        band(a_, b_, Z0, Z1, 0.008 * s, 0, nu=12, nt=5)
    bm_finish(bm, prefix + "_collar", [F["robe"], F["collar"], F["inner"]],
              parent=root, smooth=True)

    # ---------------- 腰带 ----------------
    bm = bmesh.new()
    bm_loft(bm, [ellipse_ring(0, -0.004 * s, z * s, rx * s, ry * s, N)
                 for (z, rx, ry) in ((0.566, 0.158, 0.128), (0.600, 0.166, 0.136),
                                     (0.636, 0.160, 0.130))], 0)
    bm_finish(bm, prefix + "_sash", [F["trim"]], parent=root, smooth=True)
    bm = bmesh.new()
    bm_box(bm, (0.052 * s, -0.140 * s, 0.598 * s),
           (0.070 * s, 0.030 * s, 0.058 * s), 0, rot=(0, 0, 0.5))
    for dx, sway in ((0.030, 0.016), (0.074, -0.010)):
        bm_slab(bm, (dx * s, -0.146 * s, 0.582 * s),
                ((dx + sway) * s, -0.150 * s, 0.430 * s),
                Vector((1.0, 0.0, 0.0)), 0.026 * s, 0.005 * s, 0)
    bm_finish(bm, prefix + "_knot", [F["trim"]], parent=root, smooth=True)

    # ---------------- 广袖 ----------------
    # 袖根细、袖口张，这是汉服最外张的一段轮廓；袖口要垂到膝上，
    # 端在胸口的那叫马褂，不是汉服。
    bm = bmesh.new()
    cuff_dir = []
    for sgn in (1, -1):
        path = [(sgn * 0.120, -0.008, 0.848), (sgn * 0.166, -0.052, 0.700),
                (sgn * 0.196, -0.128, 0.520), (sgn * 0.212, -0.176, 0.356)]
        path = [(x * s, y * s, z * s) for (x, y, z) in path]
        bm_tube(bm, path, [0.060 * s, 0.062 * s, 0.082 * s, 0.108 * s], 0, sides=14)
        d = (Vector(path[3]) - Vector(path[2])).normalized()
        cuff_dir.append((Vector(path[3]), d))
    bm_finish(bm, prefix + "_sleeve", [F["sleeve"]], parent=root, smooth=True)
    # 袖缘
    bm = bmesh.new()
    for c, d in cuff_dir:
        bm_tube(bm, [c + d * 0.004, c + d * 0.030], 0.112 * s, 0, sides=14)
    bm_finish(bm, prefix + "_cuff", [F["trim"]], parent=root, smooth=True)
    # 手不单独做：袖口垂到膝上、双手拢在袖里（袖手）才是这位老人该有的姿势。
    # 袖管自带端盖，加上袖缘，袖口本身就是一个合拢的口子 —— 早先那两只
    # 椭圆“手”贴在袖口下缘，近景看就是两枚鸡蛋。

    # ---------------- 颈 / 头 ----------------
    # 两处硬伤都是量出来的：①头原先只比肩高 2 cm，脖子根本没露出来；
    # ②眉、眼、鼻的 y 全落在椭球内部（表面在 -0.136，我写的是 -0.108），
    # 所以近景是一张白脸。脸上所有东西都必须由 hp() 从曲面上取点。
    HY, HZ = -0.050, 1.046
    HR = (0.077, 0.086, 0.096)

    def hp(x, z, out=0.0):
        dx = (x * s) / (HR[0] * s)
        dz = (z * s - HZ * s) / (HR[2] * s)
        k = max(0.0, 1.0 - dx * dx - dz * dz)
        return (x * s, HY * s - (HR[1] * s + out * s) * math.sqrt(k), z * s)

    cyl(prefix + "_neck", (0, (HY + 0.016) * s, 0.896 * s), 0.045 * s, 0.118 * s,
        F["skin2"], verts=20, parent=root)
    head = sphere(prefix + "_head", (0, HY * s, HZ * s),
                  (HR[0] * s, HR[1] * s, HR[2] * s), F["skin"], seg=40, ring=24, parent=root)
    for v in head.data.vertices:                 # 收下颌，别留一颗球
        if v.co.z < 0:
            f = 1.0 - 0.34 * (-v.co.z) ** 0.9
            v.co.x *= f
            v.co.y *= 1.0 - 0.18 * (-v.co.z)
    # ---------------- 头发 ----------------
    # 三版才做对，记下来：
    #   v1 一整颗椭球罩在头上 → 白布帽；
    #   v2 把额线以下的顶点推回头骨里 → 判据用了米制的 v.co 却按 ±1 写，
    #      整顶头发被推后 0.31 m，渲染出来是**光头**；
    #   v3 判据归一化之后，推到位的顶点和没推的顶点在球面上交替出现，
    #      发际线变成一排**锯齿**。
    # 结论：头发的边界不能靠"裁剪一个球"得到，必须**按发际线曲面直接生成**——
    # 绕头一圈算出这条曲线的高度，再从曲线往头顶 loft 成一片壳。
    # 发际线用绕头角度参数 t（0 正前 → 1 正后）定：正中最高、两鬓落到耳上、
    # 后脑一直包到后颈。
    HCX, HCY, HCZ = 0.0, (HY + 0.004) * s, (HZ + 0.004) * s
    HA, HB, HCC = HR[0] * 1.045 * s, HR[1] * 1.045 * s, HR[2] * 1.045 * s
    NPHI, NR = 44, 14
    bmh = bmesh.new()
    hrings = []
    for i in range(NR):
        u = (i / float(NR)) ** 0.72
        ring = []
        for k in range(NPHI):
            ph = math.tau * k / NPHI
            t = 0.5 * (1.0 - math.cos(ph))
            line = 0.40 * math.cos(math.pi * t) - 0.02
            nz = line + (1.0 - line) * u
            rr = math.sqrt(max(0.0, 1.0 - nz * nz))
            ring.append(bmh.verts.new((HCX + HA * rr * math.sin(ph),
                                       HCY - HB * rr * math.cos(ph),
                                       HCZ + HCC * nz)))
        hrings.append(ring)
    for i in range(NR - 1):
        for k in range(NPHI):
            bmh.faces.new((hrings[i][k], hrings[i][(k + 1) % NPHI],
                           hrings[i + 1][(k + 1) % NPHI], hrings[i + 1][k]))
    pole = bmh.verts.new((HCX, HCY, HCZ + HCC))
    for k in range(NPHI):
        bmh.faces.new((hrings[-1][k], hrings[-1][(k + 1) % NPHI], pole))
    bm_finish(bmh, prefix + "_hair", [F["hair"]], parent=root, smooth=True)
    sphere(prefix + "_bun", (0, (HY + 0.052) * s, 1.098 * s), (0.038 * s, 0.036 * s, 0.034 * s),
           F["hair"], seg=24, ring=16, parent=root)
    cone(prefix + "_nose", hp(0.0, 1.036, 0.002), 0.013 * s, 0.004 * s, 0.030 * s,
         F["skin"], rot=(math.pi / 2, 0, 0), verts=12, parent=root)
    for sgn in (1, -1):
        sphere(prefix + "_eye%d" % sgn, hp(sgn * 0.030, 1.054, -0.001),
               (0.013 * s, 0.004 * s, 0.0058 * s), F["eye"], rot=(0, 0, sgn * 0.10),
               seg=16, ring=10, parent=root)
    bm = bmesh.new()
    for sgn in (1, -1):
        # 眉用细管而不是扁板：扁板的宽窄方向会随走向翻掉，一条眉毛会立成一道竖痕
        bm_tube(bm, [hp(sgn * 0.008, 1.070, 0.001), hp(sgn * 0.030, 1.072, 0.003),
                     hp(sgn * 0.054, 1.062, 0.001)],
                [0.0030 * s, 0.0044 * s, 0.0028 * s], 0, sides=5)
    bm_finish(bm, prefix + "_brows", [F["brow"]], parent=root)
    # 耳朵：两颗扁球。没有它，侧脸就是一颗鸡蛋 —— 而侧脸恰恰是镜 2 的角度。
    for sgn in (1, -1):
        sphere(prefix + "_ear%d" % sgn, (sgn * 0.0745 * s, (HY + 0.010) * s, 1.030 * s),
               (0.011 * s, 0.019 * s, 0.026 * s), F["skin2"],
               rot=(0, sgn * 0.18, 0), seg=20, ring=14, parent=root)
    # 嘴：一条压进去的暗缝，胡须以上。不做唇，唇在这个尺度上只会变成一坨色块。
    bm = bmesh.new()
    bm_tube(bm, [hp(-0.020, 0.998, -0.003), hp(0.0, 0.996, -0.002),
                 hp(0.020, 0.998, -0.003)],
            [0.0022 * s, 0.0030 * s, 0.0022 * s], 0, sides=5)
    bm_finish(bm, prefix + "_mouth", [F["eye"]], parent=root)
    # 发带：不是横在额头上的一圈（那像帽箍），是束在发髻根上的一根
    bm = bmesh.new()
    circ = [Vector((0.041 * s * math.cos(a), (HY + 0.052) * s + 0.039 * s * math.sin(a),
                    1.074 * s)) for a in [2.0 * math.pi * k / 16 for k in range(16)]]
    bm_tube(bm, circ, 0.0058 * s, 0, sides=5, closed=True, caps=False)
    for sgn in (1, -1):
        bm_tube(bm, [(sgn * 0.026 * s, (HY + 0.076) * s, 1.066 * s),
                     (sgn * 0.034 * s, (HY + 0.096) * s, 1.000 * s),
                     (sgn * 0.046 * s, (HY + 0.112) * s, 0.930 * s)],
                [0.009 * s, 0.010 * s, 0.008 * s], 0, sides=5)
    bm_finish(bm, prefix + "_band", [F["trim"]], parent=root, smooth=True)

    # ---------------- 胡须 ----------------
    # 短而宽的一团会读成围在脖子上的围巾；老人该是一把垂到胸前、越往下越细的长须
    if beard:
        bm = bmesh.new()
        bprof = [(-0.104, 0.952, 0.016, 0.011), (-0.120, 0.930, 0.030, 0.021),
                 (-0.134, 0.906, 0.039, 0.025), (-0.146, 0.872, 0.033, 0.021),
                 (-0.152, 0.836, 0.024, 0.016), (-0.149, 0.802, 0.013, 0.010)]
        bm_loft(bm, [ellipse_ring(0.0, y * s, z * s, rx * s, ry * s, 14)
                     for (y, z, rx, ry) in bprof], 0, cap_end=True)
        # 八字胡：鼻下一撇，往两边垂 —— 少这一笔，脸就只是“有眉有眼”
        for sgn in (1, -1):
            bm_tube(bm, [(sgn * 0.004 * s, -0.112 * s, 1.008 * s),
                         (sgn * 0.020 * s, -0.106 * s, 1.000 * s),
                         (sgn * 0.032 * s, -0.096 * s, 0.984 * s)],
                    [0.0075 * s, 0.0070 * s, 0.0042 * s], 0, sides=6)
        bm_finish(bm, prefix + "_beard", [F["hair"]], parent=root, smooth=True)
    return root


def rain_mesh(name, count, xr, yr, zr, width, m, hmin=0.18, hmax=0.42,
              slant=(0.0, 0.0), width_fn=None):
    """一次性建出雨丝网格，靠整体位移做循环。

    雨滴是**纺锤**（上下收尖），不是矩形条 —— 3 mm 宽在 1080p 里只有 1 个像素，
    矩形的上下两端是刀切的直角，一屏几千根这样的直角短棒读出来是"胶片划痕"。

    但纺锤只解决了"每一根好看"，没解决**转镜头**：

    **一张只在 x-z 平面的四边形，法线朝 ±y。** 镜头朝 y 看时它是完整的雨丝，
    镜头转到朝 x 看时它成了一条边 —— 整场雨凭空消失；转到 45° 时只剩一半宽。
    s7 一镜到底要转 160°，于是雨在这 24 秒里一会儿密一会儿稀，像在"开关"。
    这就是"雨下得很奇怪"的真正原因，不是密度也不是速度。

    改法：每滴做成**十字交叉的两张四边形**（共用首尾两点，8 个字面变 2 个面）。
    任意方位角上都至少有一张接近正对镜头，雨量才是恒定的。

    `slant` 是风：雨丝本身必须**顺着下落方向斜**，同时位移也要走这个方向 ——
    只斜几何不斜位移，雨丝会横着"飘"；只斜位移不斜几何，看上去还是垂直的。

    `width_fn(x, y, z)` 是**按距离定宽**，替代固定的 `width`。
    雨丝一根根是同一个宽度，但投影宽度 = 宽度 / 距离：2 毫米在 5 米视距上
    是 1.5 像素（s7 的样子），在 60 米外是 0.1 像素 —— TAA 八个采样摊下来
    只剩背景的 12%，等于没画。s8 从 51 米俯冲，画面里的村子始终在 50~80 米，
    按物理宽度做，雨就只肯落在镜头脚下那片水面上，村子上空一片干。
    这不是参数没调对，是几何尺寸和像素尺寸本来就不是一回事。
    """
    verts, faces = [], []
    import random
    rnd = random.Random(7)
    dv = Vector((slant[0], slant[1], -1.0)).normalized()
    u1 = dv.cross(Vector((0.0, 0.0, 1.0)))
    if u1.length < 1e-6:
        u1 = Vector((1.0, 0.0, 0.0))
    u1.normalize()
    u2 = dv.cross(u1).normalized()
    for _ in range(count):
        x = rnd.uniform(*xr)
        y = rnd.uniform(*yr)
        z = rnd.uniform(*zr)
        h = rnd.uniform(hmin, hmax)
        _w0 = width if width_fn is None else width_fn(x, y, z)
        w = _w0 * rnd.uniform(0.65, 1.45)     # 粗细不均，雨才不是一片平行线
        belly = 0.50 + rnd.uniform(-0.09, 0.09)  # 正中。偏上 38% 时近看是一颗水滴
        p0 = Vector((x, y, z))
        pb = p0 + dv * (h * belly)
        p1 = p0 + dv * h
        i = len(verts)
        verts += [tuple(p0), tuple(p1),
                  tuple(pb - u1 * w), tuple(pb + u1 * w),
                  tuple(pb - u2 * w), tuple(pb + u2 * w)]
        faces.append((i, i + 2, i + 1, i + 3))
        faces.append((i, i + 4, i + 1, i + 5))
    me = bpy.data.meshes.new(name)
    me.from_pydata(verts, [], faces)
    me.update()
    ob = bpy.data.objects.new(name, me)
    bpy.context.collection.objects.link(ob)
    ob.data.materials.append(m)
    return ob


def _path_pts(POS, sub=4):
    """把机位折线按每段 `sub` 份线性插值，用来量"雨丝离镜头多远"。"""
    pts = []
    for i in range(len(POS) - 1):
        for k in range(sub):
            u = k / float(sub)
            pts.append(tuple(POS[i][j] * (1.0 - u) + POS[i + 1][j] * u
                             for j in range(3)))
    pts.append(tuple(POS[-1]))
    return pts


def _rain_width_fn(points, px=1.8):
    """按「到机位路径的最近距离」定雨丝宽度，使它在画面上恒定约 `px` 像素。

    画面上的雨从来是"一像素宽的亮线"，不是"几毫米的水"：
    2 mm 在 s7 的 5 米视距上恰好 1.5 像素，放到 60 米外的村子上只剩 0.1
    像素 —— TAA 八个采样摊下来化成背景 12% 的灰，等于没画。
    所以宽度必须 ∝ 距离。3.88e-4 是 46 mm / 1920 px 下一像素的角尺寸。

    **`rain_mesh` 里的 `w` 是半宽**（顶点在 `pb ± u1*w`，全宽是 `2w`）。
    早先这里按全宽算，于是每根雨丝宽了一倍：目标 1.8 px 的线在画面上是
    3.6 px，再乘 0.65~1.45 的粗细随机、再被 TAA 摊开，量出来是 6~14 px ——
    宽 6 长 30 的白棒子，就是"雨下得奇怪"里最扎眼的那一条。
    """
    ang = 3.88e-4 * px * 0.5

    def f(x, y, z):
        d = min((x - p[0]) ** 2 + (y - p[1]) ** 2 + (z - p[2]) ** 2 for p in points)
        return max(0.0012, min(0.060, ang * math.sqrt(d)))
    return f


def rain_anim(meshes, frames, height, slant=(0.0, 0.0), speed=7.6):
    """多段雨丝错位循环下落。自由落体是匀速直线：插值必须 LINEAR。

    **雨"下得奇怪"的第二个原因在这里。** 上一版是「从 0 线性降到 −height，
    全程只降一次」—— height = 5 m、镜头 10 秒，也就是 **0.5 m/s**。
    真雨是 7~9 m/s。0.5 m/s 配 0.35 的快门只有 7 毫米的位移，
    运动模糊等于没有，一屏几千根纺锤就**钉在空中不动**：它不再像雨，
    像一张贴上去的竖线贴图。而且离得近的、离得远的、飞得快的一概同速。

    改法：真速度 + 周期回绕。网格本来就是**两层错开 height**，
    所以分布以 height 为周期 —— 位移只要按 height 取模，
    回绕那一刻整片雨瞬移 height 米，画面上完全看不出来（同一位置的雨还在）。
    逐帧打关键帧而不是挂 F-Curve 循环修改器：Blender 4.4 之后的
    slotted action 里 `action.fcurves` 已经不一定存在，逐帧写最稳，
    反正一次也就几百个点。
    """
    prev = None
    try:
        prev = bpy.context.preferences.edit.keyframe_new_interpolation_type
        bpy.context.preferences.edit.keyframe_new_interpolation_type = "LINEAR"
    except Exception:
        prev = None
    for ob in meshes:
        for f in range(1, frames + 2):
            d = (speed * (f - 1) / float(FPS)) % height
            ob.location = (slant[0] * d, slant[1] * d, -d)
            ob.keyframe_insert("location", frame=f)
    if prev:
        try:
            bpy.context.preferences.edit.keyframe_new_interpolation_type = prev
        except Exception:
            pass


PRESETS = {
    # 雨、黄昏、渡口：太阳压得很低，天光被云磨平，影子拉长
    "rain_dusk": dict(strength=0.24, elev=15, turbidity=10.0, overcast=0.62,
                      sun=5.0, sun_angle=2.2, sun_color="#FFE3C4",
                      fog=0.0026, fog_h=30.0, ground="#4C483C"),
    # 白天、伞摊：稍亮，影子短一些
    "rain_day": dict(strength=0.30, elev=26, turbidity=8.0, overcast=0.55,
                     sun=7.0, sun_angle=1.2, sun_color="#FFF0D8",
                     fog=0.0016, fog_h=26.0, ground="#55503F"),
    # 近景：光要能从伞骨之间穿过去
    "overcast_close": dict(strength=0.28, elev=22, turbidity=9.0, overcast=0.60,
                           sun=6.4, sun_angle=1.6, sun_color="#FFEBD2",
                           fog=0.0018, fog_h=18.0, ground="#514C3E"),
    # 夜：天光只剩一点点冷蓝，全靠灯
    "night": dict(strength=0.045, elev=8, turbidity=6.0, overcast=0.25,
                  sun=0.0, fog=0.0012, fog_h=14.0, ground="#1A1E20",
                  exposure=0.35),
    # 离岸：日落之后，天的下缘还有一点橙
    "dusk_river": dict(strength=0.22, elev=6, turbidity=12.0, overcast=0.38,
                       sun=3.4, sun_angle=2.8, sun_color="#FFD2A0",
                       fog=0.0032, fog_h=34.0, ground="#3E3E38"),
    "card": dict(strength=0.02, elev=10, turbidity=6.0, overcast=0.20,
                 sun=0.0, fog=0.0, ground="#1A1712"),
}


def setup_env(preset="rain_dusk", azim=145.0, **kw):
    """一个镜头一套"天"。

    上一版每个镜头只有 `setup_world(纸色, 强度)` + `setup_light(强度, 角度)`：
    环境是平的，光是一个方向照下来，物件全靠轮廓读。
    这一版必须有：物理天空（决定环境色和软硬度）、真太阳（决定投影方向
    和边缘软硬）、体积雾（决定远近）—— 这三样一齐，画面才有"深度"，
    不再是一排贴在纸上的剪影。

    方位角约定：azim 是太阳所在的方位，145° 左右是"右侧偏后"，
    影子会朝镜头左前方铺开，最能在画面里读出体积。
    """
    if not REAL:
        return
    p = dict(PRESETS[preset])
    p.update(kw)
    ground = p.pop("ground", "#4C483C")
    exposure = p.pop("exposure", 0.0)
    fog = p.pop("fog", 0.0022)
    fog_h = p.pop("fog_h", 26.0)
    look.setup_sky(elev=p["elev"], rot=azim, turbidity=p["turbidity"],
                   strength=p["strength"], ground=ground, overcast=p["overcast"])
    if p["sun"] > 0:
        look.setup_sun(energy=p["sun"], elev=p["elev"], azim=azim,
                       color=p["sun_color"], angle=p["sun_angle"])
    if fog > 0:
        look.add_fog(density=fog, size=1800, height=fog_h)
    scene.view_settings.exposure = exposure


def setup_world(color=PAPER, strength=1.0, ambient=0.30):
    """旧版：相机看到亮纸底，环境光只有 ambient 倍。
    写实模式下让位给 setup_env，函数留着是为了 REAL=0 时能一键回到旧观感。"""
    if REAL:
        return
    w = bpy.data.worlds.new("W")
    scene.world = w
    w.use_nodes = True
    nt = w.node_tree
    for n in list(nt.nodes):
        if n.type != "OUTPUT_WORLD":
            nt.nodes.remove(n)
    out = nt.nodes.get("World Output")
    vis = nt.nodes.new("ShaderNodeBackground")
    vis.inputs[0].default_value = srgb(color)
    vis.inputs[1].default_value = strength
    amb = nt.nodes.new("ShaderNodeBackground")
    amb.inputs[0].default_value = srgb(color)
    amb.inputs[1].default_value = strength * ambient
    lp = nt.nodes.new("ShaderNodeLightPath")
    mix = nt.nodes.new("ShaderNodeMixShader")
    nt.links.new(lp.outputs["Is Camera Ray"], mix.inputs[0])
    nt.links.new(amb.outputs[0], mix.inputs[1])
    nt.links.new(vis.outputs[0], mix.inputs[2])
    nt.links.new(mix.outputs[0], out.inputs["Surface"])


def setup_light(energy=2.0, rot=(50, 0, -30), color="#FFF7E8", angle=25):
    if REAL:
        return
    bpy.ops.object.light_add(type="SUN", location=(0, 0, 10))
    s = bpy.context.object
    s.data.energy = energy
    s.data.angle = math.radians(angle)
    s.data.color = srgb(color)[:3]
    s.rotation_euler = (math.radians(rot[0]), math.radians(rot[1]), math.radians(rot[2]))
    return s


def make_paper_image():
    import numpy as np
    W, H = RES_X, RES_Y
    rng = np.random.default_rng(11)
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    blotch = (0.016 * np.sin(xx / 143.0 + 0.7) * np.sin(yy / 97.0 + 1.3)
              + 0.012 * np.sin(xx / 61.0 - 2.1) * np.sin(yy / 233.0 + 0.4))
    grain = rng.normal(0.0, 0.024, (H, W)).astype(np.float32)
    v = np.clip(1.0 + blotch + grain, 0.88, 1.08)
    px = np.empty((H, W, 4), dtype=np.float32)
    px[..., 0] = v
    px[..., 1] = v * 0.994
    px[..., 2] = v * 0.975
    px[..., 3] = 1.0
    img = bpy.data.images.new("papertex", W, H, alpha=False, float_buffer=False)
    img.pixels.foreach_set(px.ravel())
    return img


def add_paper_overlay():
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
        mix.inputs[0].default_value = 0.82
        a_in, b_in, out_sock = mix.inputs[1], mix.inputs[2], mix.outputs[0]
    except Exception:
        mix = nodes.new("ShaderNodeMix")
        mix.data_type = "RGBA"
        mix.blend_type = "MULTIPLY"
        mix.inputs[0].default_value = 0.82
        a_in, b_in, out_sock = mix.inputs[6], mix.inputs[7], mix.outputs[2]
    outn = nodes.new("NodeGroupOutput")
    links.new(rl.outputs["Image"], a_in)
    links.new(tex.outputs["Image"], b_in)
    links.new(out_sock, outn.inputs[0])


def setup_render(shot, frames):
    engine = os.environ.get("ENGINE", "eevee").lower()
    samples = int(os.environ.get("SAMPLES", "0")) or None
    if engine == "cycles":
        scene.render.engine = "CYCLES"
        cy = scene.cycles
        cy.device = "GPU"
        try:
            prefs = bpy.context.preferences.addons["cycles"].preferences
            prefs.compute_device_type = "METAL"
            prefs.get_devices()
            for d in prefs.devices:
                d.use = True
        except Exception as e:
            print("metal dev skip:", e)
        cy.samples = samples or 64
        cy.use_denoising = True
        cy.use_adaptive_sampling = True
        cy.adaptive_threshold = 0.02
        cy.max_bounces = 6
        cy.diffuse_bounces = 2
        cy.glossy_bounces = 2
        cy.transmission_bounces = 2
        cy.volume_bounces = 1
        cy.caustics_reflective = False
        cy.caustics_refractive = False
        cy.blur_glossy = 1.0
        scene.render.use_persistent_data = True
    else:
        scene.render.engine = "BLENDER_EEVEE"
        ee = scene.eevee
        try:
            # **这一行就是渲染时间的全部。** 实测（1080p / 同一帧）：
            #   64 采样 14.7 s · 32 采样 8.0 s · 16 采样 4.5 s —— 近似线性，
            #   约 0.23 s/采样。体积雾 64→16 只省 0.1 s，关屏幕空间光追
            #   只省 0.2 s，165 万多边形不值一提。
            # **32 与 64 逐像素比：平均差 0.0003，差>2% 的像素占 0.03%。**
            # 所以出片用 32，肉眼无差，省 45% 时间。要极限质量再 `SAMPLES=64`。
            ee.taa_render_samples = samples or 32
            ee.use_shadows = True
            ee.shadow_ray_count = 2
            ee.shadow_step_count = 8
            ee.use_raytracing = True
            ee.ray_tracing_method = "SCREEN"
            ee.use_fast_gi = True
        except Exception as e:
            print("eevee opt skip:", e)
    scene.render.resolution_x = RES_X
    scene.render.resolution_y = RES_Y
    scene.render.resolution_percentage = 100
    scene.render.film_transparent = False
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGB"
    scene.frame_start = 1
    scene.frame_end = frames
    # AgX：写实必须给它，Standard 会把所有高光直接切平成白斑
    try:
        scene.view_settings.view_transform = "AgX"
        scene.view_settings.look = "AgX - Punchy"
        if not REAL:
            scene.view_settings.exposure = 0.0
    except Exception:
        try:
            scene.view_settings.view_transform = "Filmic"
        except Exception:
            pass
    # 运动模糊：慢镜头运动时避免频闪
    try:
        scene.render.use_motion_blur = True
        scene.eevee.motion_blur_steps = 1
        scene.render.motion_blur_shutter = 0.35
    except Exception:
        pass
    # 纸纹叠加是"国画"滤镜：一层 4% 的纸纤维乘在成片上。
    # 写实模式下它会把所有投影磨平，必须关掉 —— 现在的"纸感"来自渲染本身。
    if not REAL:
        add_paper_overlay()
    cd = getattr(scene.camera, "data", None)
    if cd is not None and hasattr(cd, "dof"):
        print("DOFDBG use=%s f=%.2f dist=%.2f" % (cd.dof.use_dof, cd.dof.aperture_fstop, cd.dof.focus_distance))
    scene.render.filepath = os.path.join(OUTDIR, "s%s" % shot, "f_")


def ease(t):
    return t * t * (3.0 - 2.0 * t)


def cam_rig(start, end, tgt_start, tgt_end, frames, lens=50, shake=0.0035, ease_in=True,
            fstop=0.0, focus=None):
    """相机沿路径缓动，TRACK_TO 跟随一个空物体；加极轻微手持抖动。

    fstop：景深。这是"实拍感"最便宜的一枪 —— 真实的 50 mm 镜头开 f/2.8 时，
    三米外的墙一定是糊的。没有景深，远处的背景板会跟伞一样锐利，
    画面立刻变成"渲染图"；有了景深，同一块米色墙就只是"墙"。
    focus 是合焦距离（米）；不给就每帧跟着目标点走。
    """
    bpy.ops.object.camera_add(location=start)
    cam = bpy.context.object
    cam.data.lens = lens
    look_at(cam, tgt_start)
    scene.camera = cam
    tgt = bpy.data.objects.new("cam_tgt", None)
    scene.collection.objects.link(tgt)
    tgt.location = tgt_start
    c = cam.constraints.new("TRACK_TO")
    c.target = tgt
    c.track_axis = "TRACK_NEGATIVE_Z"
    c.up_axis = "UP_Y"
    if fstop > 0:
        cd = cam.data
        try:
            cd.dof.use_dof = True
            cd.dof.aperture_fstop = fstop
            cd.dof.aperture_blades = 7
            cd.dof.aperture_rotation = 0.28
        except Exception as e:
            print("dof skip:", e)
    S, E, TS, TE = Vector(start), Vector(end), Vector(tgt_start), Vector(tgt_end)
    for f in range(1, frames + 1):
        raw = (f - 1) / max(1, frames - 1)
        t = ease(raw) if ease_in else raw
        p = S.lerp(E, t)
        tt = (f - 1) / FPS
        # 呼吸式手持抖动：几个无理频率叠加，避免机械感
        jx = shake * (math.sin(tt * 7.31) * 0.6 + math.sin(tt * 11.73 + 1.2) * 0.4)
        jz = shake * (math.sin(tt * 5.77 + 2.4) * 0.6 + math.sin(tt * 9.13) * 0.4)
        cam.location = (p.x + jx, p.y, p.z + jz)
        cam.keyframe_insert("location", frame=f)
        tgt.location = TS.lerp(TE, t)
        tgt.keyframe_insert("location", frame=f)
        if fstop > 0:
            d = focus if focus else (Vector(cam.location) - tgt.location).length
            cam.data.dof.focus_distance = d
            cam.data.dof.keyframe_insert("focus_distance", frame=f)
    return cam, tgt


def _cr4(P, i, u):
    """Catmull-Rom：第 i 段上 u∈[0,1] 处的点。两端夹住，不外推。"""
    p0 = P[max(0, i - 1)]
    p1 = P[min(len(P) - 1, i)]
    p2 = P[min(len(P) - 1, i + 1)]
    p3 = P[min(len(P) - 1, i + 2)]
    u2, u3 = u * u, u * u * u
    return 0.5 * ((2.0 * p1) + (-p0 + p2) * u
                  + (2.0 * p0 - 5.0 * p1 + 4.0 * p2 - p3) * u2
                  + (-p0 + 3.0 * p1 - 3.0 * p2 + p3) * u3)


def _mono(xs, ys):
    """单调三次 Hermite（Fritsch–Carlson）→ 可调用 f(x)。

    为什么必须是**单调**的：分段各自 ease 会在每个控制点上"停一下"，
    观众听得见节拍；普通三次样条又会在停顿点冲过头 —— s 短暂倒退，
    镜头往回走一小步，一镜到底立刻破功。Fritsch–Carlson 保证 s' >= 0：
    只减速，不停死，不倒冲。
    """
    n = len(xs)
    h = [xs[i + 1] - xs[i] for i in range(n - 1)]
    d = [(ys[i + 1] - ys[i]) / h[i] for i in range(n - 1)]
    m = [0.0] * n
    m[0], m[-1] = d[0], d[-1]
    for i in range(1, n - 1):
        m[i] = 0.0 if d[i - 1] * d[i] <= 0.0 else (d[i - 1] + d[i]) * 0.5
    for i in range(n - 1):
        if abs(d[i]) < 1e-12:
            m[i] = m[i + 1] = 0.0
            continue
        a, b = m[i] / d[i], m[i + 1] / d[i]
        r = a * a + b * b
        if r > 9.0:
            q = 3.0 / math.sqrt(r)
            m[i], m[i + 1] = q * a * d[i], q * b * d[i]

    def f(x):
        if x <= xs[0]:
            return ys[0]
        if x >= xs[-1]:
            return ys[-1]
        i = 0
        while i < n - 2 and x > xs[i + 1]:
            i += 1
        hh = h[i]
        u = (x - xs[i]) / hh
        u2, u3 = u * u, u * u * u
        return ((2 * u3 - 3 * u2 + 1) * ys[i] + (u3 - 2 * u2 + u) * hh * m[i]
                + (-2 * u3 + 3 * u2) * ys[i + 1] + (u3 - u2) * hh * m[i + 1])
    return f


def aim(pos, yaw, pitch, dist):
    """按偏航角 / 俯角在 `dist` 处取一个目标点。

    运镜**只能由角度定义**。直接写目标点有两个后果：一是改对焦距离会带着
    画面一起歪（目标点就是视线落点），二是看不出转角是单调的还是中途反打了。
    拆开之后，yaw/pitch 管构图，dist 只管对焦 —— 于是"对焦从灯上拉到人身上"
    可以单独调，运镜一个像素都不动。
    """
    a, p = math.radians(yaw), math.radians(pitch)
    return (pos[0] + dist * math.cos(a) * math.cos(p),
            pos[1] + dist * math.sin(a) * math.cos(p),
            pos[2] + dist * math.sin(p))


class CamPath:
    """一镜到底的机位路径：**路径**和**时间**分开。

    混在一起直接打关键帧，就只能在"路径平滑"和"到点准时"之间二选一 ——
    而一镜到底两样都要。所以这里拆成两层：

    · 路径：控制点 → Catmull-Rom。段长用 24 点细分量出来，
      以**弧长**参数化，于是控制点密的地方不会自动走慢（这是 Follow Path
      最坑的地方：它的参数是曲线自身的 u，与弧长不成比例）。
    · 时间：每个控制点什么时候到（times），再用单调三次把 (t, s) 连起来。
      停顿 = 两个靠得很近的控制点 + 一段长时间，不需要 z 轴都停住。

    用法：
        cp = CamPath(pos, tgt, times)
        p, q = cp.frame(t)          # t ∈ [0,1]
    """

    def __init__(self, pos, tgt, times, sub=24):
        assert len(pos) == len(tgt) == len(times), "控制点/目标/时间必须一一对应"
        self.pos = [Vector(p) for p in pos]
        self.tgt = [Vector(q) for q in tgt]
        self.times = [float(x) for x in times]
        L = []
        for i in range(len(self.pos) - 1):
            acc, prev = 0.0, self.pos[i]
            for k in range(1, sub + 1):
                p = _cr4(self.pos, i, k / float(sub))
                acc += (p - prev).length
                prev = p
            L.append(acc)
        tot = sum(L) or 1.0
        s = [0.0]
        for x in L:
            s.append(s[-1] + x)
        self.s = [x / tot for x in s]
        self._f = _mono(self.times, self.s)
        print("CAMPATH 总长 %.2f m  段长 %s" % (tot, ["%.2f" % v for v in L]))

    def frame(self, t):
        s = self._f(t)
        i = 0
        while i < len(self.s) - 2 and s > self.s[i + 1]:
            i += 1
        span = self.s[i + 1] - self.s[i]
        u = 0.0 if span < 1e-9 else (s - self.s[i]) / span
        return _cr4(self.pos, i, u), _cr4(self.tgt, i, u)


def cam_path(path, frames, lens=46, fstop=0.0, shake=0.0014, report=False):
    """把 CamPath 打成逐帧关键帧。TRACK_TO 跟随一个空物体，和 cam_rig 同一套。

    report=True 会打一张速度表 —— **动起来的东西不能靠看静帧判断**。
    要查的是两列：m/s（位置）和 deg/s（视线角速度）。任何一帧突然跳到
    前一段的两三倍，观众就会觉得"卡了一下"，而静帧上看不出来。
    """
    bpy.ops.object.camera_add(location=path.pos[0])
    cam = bpy.context.object
    cam.data.lens = lens
    look_at(cam, path.tgt[0])
    scene.camera = cam
    tgt = bpy.data.objects.new("cam_tgt", None)
    scene.collection.objects.link(tgt)
    tgt.location = path.tgt[0]
    c = cam.constraints.new("TRACK_TO")
    c.target = tgt
    c.track_axis = "TRACK_NEGATIVE_Z"
    c.up_axis = "UP_Y"
    if fstop > 0:
        cd = cam.data
        cd.dof.use_dof = True
        cd.dof.aperture_fstop = fstop
        cd.dof.aperture_blades = 7
        cd.dof.aperture_rotation = 0.28

    prev_p = None
    prev_d = None
    rows = []
    for f in range(1, frames + 1):
        t = (f - 1) / float(max(1, frames - 1))
        p, q = path.frame(t)
        tt = (f - 1) / FPS
        j = shake
        cam.location = (p.x + j * (math.sin(tt * 7.31) * 0.6 + math.sin(tt * 11.73 + 1.2) * 0.4),
                        p.y + j * (math.sin(tt * 6.13 + 0.7) * 0.5 + math.sin(tt * 9.41) * 0.5),
                        p.z + j * (math.sin(tt * 5.77 + 2.4) * 0.6 + math.sin(tt * 9.13) * 0.4))
        cam.keyframe_insert("location", frame=f)
        tgt.location = q
        tgt.keyframe_insert("location", frame=f)
        if fstop > 0:
            # **必须插帧。** 这里原来只写了值 —— 循环走到最后，`focus_distance`
            # 就停在末帧那一个常量上：s8 全程对焦 8.18 米（末帧水面的距离），
            # 而村子在 60~70 米外，于是整镜 8 秒都是虚的，"俯视看到屋里"
            # 从一开始就不可能成立；s7 同理（末帧 7.60 米，③④ 段该对 2 米）。
            # 46 mm f/4 在 2 米上景深只有 ±0.1 米，这一条错了整段都软。
            cam.data.dof.focus_distance = (Vector(cam.location) - q).length
            cam.data.dof.keyframe_insert("focus_distance", frame=f)
        if report:
            d = (q - p)
            if prev_p is not None:
                v = (p - prev_p).length * FPS
                ang = math.degrees(prev_d.angle(d)) * FPS if prev_d.length > 1e-9 and d.length > 1e-9 else 0.0
                rows.append((f, v, ang))
            prev_p, prev_d = p.copy(), d.copy()
    if report and rows:
        step = max(1, len(rows) // 28)
        print("SPEED  f    m/s   deg/s")
        for f, v, a in rows[::step]:
            print("      %4d  %5.2f  %6.2f" % (f, v, a))
        vmax = max(r[1] for r in rows)
        amax = max(r[2] for r in rows)
        print("MAX   %.2f m/s   %.1f deg/s" % (vmax, amax))
    # 对焦是否真的逐帧插上了 —— 只打首/中/尾三个 design 值做对照
    if fstop > 0:
        try:
            _ad = cam.data.animation_data
            _act = _ad.action if _ad else None
            _n = 0
            if _act:
                for _ly in getattr(_act, "layers", []):
                    for _st in _ly.strips:
                        for _cb in _st.channelbags:
                            _n += len(_cb.fcurves)
            print("FOCUSCURVE curves=%d" % _n)
            for _t in (0.0, 0.5, 1.0):
                _p, _q = path.frame(_t)
                print("     t=%.1f  dist=%.2f m" % (_t, (_p - _q).length))
        except Exception as _e:
            print("FOCUSCURVE fail", _e)
    return cam


def water_mat(hexcol="#9BA79C"):
    if REAL:
        # 这里以前是 mat(...) —— 一个平的 Principled，粗糙度 0.06。
        # 它当然不会反射任何东西：屏幕上那片"水"其实是一块磨砂塑料板。
        # 水必须走 look.water（三层波纹 + 粗糙度扰动 + 菲涅尔）。
        #
        # 第二个坑更隐蔽：调用方给的是"河流在画面上应该是什么颜色"
        # （#B4BEB2 这种浅灰绿），而它被当成 Base Color 用 —— 于是水变成
        # 一块**漫反射**的浅色板，反射再准也被这层底灰罩住，读起来像磨砂玻璃。
        # 水的漫反射率近似为 0：俯视看到的是水体的暗色，亮度全部来自
        # 菲涅尔反射到的天光。所以基色必须压到原值的 16%，只保留色相。
        return look.water("water", tint=_hex_of(hexcol, 0.16))
    m = bpy.data.materials.new("water")
    m.use_nodes = True
    b = m.node_tree.nodes.get("Principled BSDF")
    b.inputs["Base Color"].default_value = srgb(hexcol)
    b.inputs["Roughness"].default_value = 0.16
    for k in ("Specular IOR Level", "Specular"):
        if k in b.inputs:
            b.inputs[k].default_value = 0.55
    return m


def ridge(name, y, h, m, width=420.0, seed=3, depth=1.35, base_z=-8.0, n=240):
    """一道真正的山脊。

    上一版远山是几个压扁的球（sphere 缩放成 120×24×3.2）——
    球的轮廓是椭圆，摆在远处就成了一片片漂浮的"荷叶"，
    边缘还是硬的一刀切。剪影风格里看不出，一上写实就露馅。

    山脊的正确构造：沿 X 铺一条**有高度变化**的脊线，两侧斜坡落到水下，
    于是它同时具备轮廓（脊线）、体积（斜坡）和朝向（受光面/背光面），
    再加上体积雾，才有了"远"。

    2026-11-25 补高频：原来只有 4 个正弦，最长波长 420/1.1≈380 m、
    最短 420/(1.1+2.3*3)/1.5≈28 m。28 m 在 400 m 外只占十几个像素，
    于是整条山脊是**几道大弧**，读成一块糊上去的背景板。
    真实山脊上有冲沟和树线，尺度在 5–20 m —— 补三个八度（波长 ~25/12/6 m），
    幅度递减，n 从 84 提到 240 才采得出来。
    """
    bm = bmesh.new()
    rnd = random.Random(seed)
    ph = [rnd.uniform(0.0, math.tau) for _ in range(7)]
    fr = [rnd.uniform(0.7, 1.5) for _ in range(4)]

    def crest(x):
        u = x / width
        s = 0.0
        for k in range(4):
            s += (0.58 ** k) * math.sin(u * (1.1 + 2.3 * k) * math.tau * fr[k] + ph[k])
        s /= 1.72
        # 大形：两端收低，中间起伏；再加一道很缓的包络，山才不是一排齿
        base = 0.55 + 0.58 * s
        # 高频：冲沟 / 树线。幅度只有主体的 5%，但刚好够让剪影不是一条弧
        d = 0.0
        for k, (fq, am) in enumerate(((16.0, 0.030), (33.0, 0.014))):
            d += am * math.sin(u * fq * math.tau + ph[4 + k] + 0.7 * s)
        return max(0.05, (base + d) * (0.72 + 0.28 * math.cos(u * math.pi)))

    top, fnt, bck = [], [], []
    for i in range(n):
        x = -width * 0.5 + width * i / (n - 1)
        hh = h * crest(x)
        top.append(bm.verts.new((x, y, base_z + hh)))
        fnt.append(bm.verts.new((x, y - hh * depth, base_z)))
        bck.append(bm.verts.new((x, y + hh * depth * 0.8, base_z)))
    for i in range(n - 1):
        bm.faces.new((top[i], top[i + 1], fnt[i + 1], fnt[i]))
        bm.faces.new((top[i + 1], top[i], bck[i], bck[i + 1]))
    bm.normal_update()
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
    return bm_finish(bm, name, [m], smooth=True)


def eave(name, x0, x1, y, z, m_tile, m_wood, tile_w=0.165, depth=0.62,
          rise=0.32, drip=True):
    """檐口：一排筒瓦 + 一道封檐板 + 一排滴水瓦。

    为什么值得单独做一个函数：一堵墙上端只要有一道瓦口，
    这块平面就从"背景板"变成"街的一侧"——因为瓦口本身有厚度、有投影、
    有向下的暗部，它把墙的顶给了个交代。没有它，墙怎么看都像贴图。
    """
    n = max(2, int((x1 - x0) / tile_w))
    bm = bmesh.new()
    # 封檐板：略微前倾的一块厚板
    a = Vector((x0, y - 0.02, z - 0.02))
    b = Vector((x1, y - 0.02, z - 0.02))
    bm_slab(bm, a, b, Vector((0.0, 1.0, 0.0)), 0.055, 0.035, 0)
    # 屋面：一整块斜板。
    # 少了这块板，从檐下往上看就是"一排悬空的瓦管 + 瓦缝里透出的天"——
    # 上一版就是这样，看着像铁皮棚。瓦是铺在屋面之上的，屋面必须先有。
    q = [bm.verts.new(p) for p in
         ((x0, y - 0.085, z - 0.045), (x1, y - 0.085, z - 0.045),
          (x1, y + depth, z + rise - 0.045), (x0, y + depth, z + rise - 0.045))]
    bm.faces.new(q)
    # 筒瓦：沿坡面一根根并排的半圆脊
    for i in range(n):
        x = x0 + (i + 0.5) * (x1 - x0) / n
        p0 = Vector((x, y - 0.070, z - 0.018))
        p1 = Vector((x, y + depth, z + rise - 0.018))
        bm_tube(bm, [p0, (p0 + p1) * 0.5, p1],
                [tile_w * 0.46, tile_w * 0.50, tile_w * 0.48], 0, sides=7)
    if drip:
        # 滴水瓦：檐口一排小圆头，是筒瓦最容易被认出来的一笔
        for i in range(n):
            x = x0 + (i + 1) * (x1 - x0) / n
            bm_tube(bm, [Vector((x, y - 0.075, z - 0.030)),
                         Vector((x, y - 0.125, z - 0.080))],
                    [tile_w * 0.34, tile_w * 0.20], 0, sides=6)
    bm_finish(bm, name, [m_tile, m_wood], smooth=True)


def river_bed(tone=("#9FB0B2", "#7B8F96", "#98A9AC", "#B4C1C0"), water="#9BA79C"):
    """远山 + 水面 + 岸线，复用于镜 1 / 镜 5。

    四道山脊由远到近、由高到低，再叠上体积雾 —— 这是唯一能让
    "远处"真的远的办法：一层比一层淡，一层比一层糊。
    """
    m_water = water_mat(water)
    bpy.ops.mesh.primitive_plane_add(size=1400, location=(0, 300, 0))
    bpy.context.object.data.materials.append(m_water)
    m_far = mat("far", tone[0])
    m1 = mat("m1", tone[1])
    m2 = mat("m2", tone[2])
    m3 = mat("m3", tone[3])
    ridge("ridge_3", 430.0, 62.0, m3, width=1500.0, seed=17, depth=2.2, n=64)
    ridge("ridge_2", 300.0, 40.0, m2, width=1100.0, seed=8, depth=1.9, n=72)
    ridge("ridge_1", 210.0, 26.0, m1, width=780.0, seed=5, depth=1.5, n=80)
    ridge("ridge_0", 140.0, 13.0, m_far, width=520.0, seed=2, depth=1.2, n=88)
    # 近岸：一道很低的土坡，把水面收住
    ridge("shore", 62.0, 1.9, m_far, width=340.0, seed=23, depth=2.6, n=56)
    return m_far


def wet_ground(size=400, wet="#8C8474", dry="#BDB4A0", radius=2.6):
    """湿地。写实模式下换成 look.mud：碎石 + 积水 + 天光反射，
    半径渐变的"伞下更湿"那套是手绘逻辑，实体世界里积水是由地势决定的。"""
    bpy.ops.mesh.primitive_plane_add(size=size, location=(0, 0, 0))
    ob = bpy.context.object
    ob.name = "ground"
    if REAL:
        ob.data.materials.append(mat("ground", wet, rough=0.9))
        return ob
    m = bpy.data.materials.new("wetground")
    m.use_nodes = True
    nt = m.node_tree
    bsdf = nt.nodes.get("Principled BSDF")
    tc = nt.nodes.new("ShaderNodeTexCoord")
    # 用向量长度做半径，比 Spherical 渐变可靠（后者中心一段是平的，整片会一样深）
    vl = nt.nodes.new("ShaderNodeVectorMath")
    vl.operation = "LENGTH"
    mr = nt.nodes.new("ShaderNodeMapRange")
    mr.inputs["From Min"].default_value = 0.0
    mr.inputs["From Max"].default_value = radius
    mr.inputs["To Min"].default_value = 0.0
    mr.inputs["To Max"].default_value = 1.0
    ramp = nt.nodes.new("ShaderNodeValToRGB")
    cr = ramp.color_ramp
    cr.elements[0].position = 0.0
    cr.elements[0].color = srgb(wet)
    cr.elements[1].position = 0.72
    cr.elements[1].color = srgb(dry)
    rr = nt.nodes.new("ShaderNodeValToRGB")
    rr.color_ramp.elements[0].position = 0.0
    rr.color_ramp.elements[0].color = (0.20, 0.20, 0.20, 1)
    rr.color_ramp.elements[1].position = 0.72
    rr.color_ramp.elements[1].color = (0.88, 0.88, 0.88, 1)
    nt.links.new(tc.outputs["Object"], vl.inputs["Vector"])
    nt.links.new(vl.outputs["Value"], mr.inputs["Value"])
    nt.links.new(mr.outputs["Result"], ramp.inputs["Fac"])
    nt.links.new(mr.outputs["Result"], rr.inputs["Fac"])
    nt.links.new(ramp.outputs["Color"], bsdf.inputs["Base Color"])
    nt.links.new(rr.outputs["Color"], bsdf.inputs["Roughness"])
    ob.data.materials.append(m)
    return ob


def scatter_stones(prefix, count, xr, yr, rmin=0.018, rmax=0.070, m=None,
                   seed=7, sink=0.42, flat=0.58, subdiv=1):
    """往地上撒真石头（一个网格，几百颗）。

    平地上最缺的不是纹理，是**尺度参照**：一块 60 米见方的均匀泥地，
    纹理做得再细，看起来还是一张贴图，因为画面里没有一件东西能告诉
    观众"这块地有多大"。撒一把 2–7 厘米的碎石子，尺度立刻就出来了。

    三条铁律：
      · 必须半埋（sink）—— 整颗球坐在地面上是一颗弹珠；
      · 必须压扁（flat）—— 卵石不是球；
      · 必须是单个对象（一个 bmesh 装完），否则几百个物体拖垮渲染。

    位置用 random 的固定种子，每次跑都一样，可复现。
    """
    rnd = random.Random(seed)
    bm = bmesh.new()
    for _ in range(count):
        r = rmin + (rmax - rmin) * rnd.random() ** 2.6
        x = rnd.uniform(*xr)
        y = rnd.uniform(*yr)
        try:
            ret = bmesh.ops.create_icosphere(bm, subdivisions=subdiv, radius=r)
        except TypeError:
            ret = bmesh.ops.create_icosphere(bm, subdivisions=subdiv, diameter=r * 2.0)
        vs = ret["verts"]
        M = (Matrix.Translation((x, y, r * flat - sink * r))
             @ Matrix.Rotation(rnd.uniform(0.0, 6.2832), 4, "Z")
             @ Matrix.Rotation(rnd.uniform(-0.35, 0.35), 4, "X")
             @ Matrix.Diagonal((1.0, rnd.uniform(0.72, 1.15),
                                flat * rnd.uniform(0.80, 1.20), 1.0)))
        bmesh.ops.transform(bm, matrix=M, verts=vs)
    if m is None:
        m = mat("stone_scatter", "#6A6354", rough=0.78)
    ob = bm_finish(bm, prefix, [m], smooth=False)
    return ob


def moor(x, y, L, rz, D=0.46):
    px = x - (L / 2 + 0.35) * math.cos(rz)
    py = y + (L / 2 + 0.35) * math.sin(rz)
    cyl("post_%.2f_%.2f" % (x, y), (px, py, 0.55), 0.045, 1.10, M_INK, verts=10)
    a = Vector((x - (L / 2 - 0.1) * math.cos(rz), y + 0.05, D * 0.7))
    b = Vector((px, py, 1.02))
    d = b - a
    rope = cyl("rope_%.2f_%.2f" % (x, y), ((a.x + b.x) / 2, (a.y + b.y) / 2, (a.z + b.z) / 2),
               0.010, d.length, M_INK, verts=6)
    rope.rotation_mode = "QUATERNION"
    rope.rotation_quaternion = d.to_track_quat("Z", "Y")


# =====================================================================
#  渡口：岸、埠头、灯笼、穿衣的人（SHOT=1）
#
#  这一镜上一版是"整幅水面 + 三条空船、空渡口" —— 可是没有岸就没有渡口，
#  人也无处落脚。所以顺序是：先造岸，再造埠头，最后才把人放上去。
#  人全部来自 assets/blend/human_male_175.blend（标准基模），
#  形体/骨骼/蒙皮由 assets/lib/humanoid.py 保证，这里只负责穿衣和摆姿势。
# =====================================================================

def bank_near(x0=-34.0, x1=34.0, y_back=-54.0, z_top=0.150,
              nx=124, nt=30, seed=31, m=None, wet=False):
    """近岸：从相机脚下一直铺到水边的一块泥岸。

    **岸线不能是直线。** 一条直线在广角里读成"水槽的边"，而且它和水面
    只交成一个锐角，那条缝会亮成一道刀口。这里叠两条正弦做出一段内弯 ——
    渡口就落在内弯上：水缓，船才靠得住。这是地理上的理由，不是装饰。

    z 按"离岸线的距离 d"算，不按参数 t 算：t 的采样是均匀的，坡却要跟着
    真实距离走，否则岸坡会随着网格疏密时陡时缓，读成一张揉皱的纸。
    """
    rnd = random.Random(seed)
    ph = [rnd.uniform(0.0, math.tau) for _ in range(3)]

    def edge(x):
        return 4.32 + 0.60 * math.sin(x * 0.52 + 1.05) + 0.20 * math.sin(x * 1.78 + 0.35)

    def zsurf(d):
        if d <= -0.58:
            return z_top
        if d <= 0.0:
            return z_top * (1.0 - (d + 0.58) / 0.58) ** 1.35
        return -0.66 * (d / 1.45) ** 0.72

    bm = bmesh.new()
    rows = []
    for j in range(nt + 1):
        v = j / nt
        # 采样往水边挤：坡陡、折线密的地方要密
        f = 1.0 - (1.0 - v) ** 1.7
        row = []
        for i in range(nx + 1):
            x = x0 + (x1 - x0) * (i / nx)
            ye = edge(x)
            y = y_back + (ye + 1.45 - y_back) * f
            d = y - ye
            z = zsurf(d)
            if z > -0.03:      # 岸面上一点起伏：均匀的坡在侧光里是一块塑料布
                z += 0.013 * math.sin(x * 3.1 + ph[0]) * math.sin(y * 2.6 + ph[1])
            row.append(bm.verts.new((x, y, z)))
        rows.append(row)
    for j in range(nt):
        for i in range(nx):
            bm.faces.new((rows[j][i], rows[j][i + 1], rows[j + 1][i + 1], rows[j + 1][i]))

    # 散石：平地上最缺的是尺度参照。半埋、压扁、一个网格装完（见 scatter_stones）
    # `wet=True` 把范围放到村子以东那一大片空岸 —— s8 俯冲时画面右下角
    # 有一整块什么都没有的米色平地，一块纯色在 1080p 里就是一张纸板。
    _sxa, _sxb, _sN = (-9.0, 30.0, 300) if wet else (-9.0, 9.0, 150)
    for _ in range(_sN):
        x = rnd.uniform(_sxa, _sxb)
        ye = edge(x)
        y = rnd.uniform(-4.2, ye - 0.30)
        r = 0.020 + 0.048 * rnd.random() ** 2.4
        try:
            ret = bmesh.ops.create_icosphere(bm, subdivisions=1, radius=r)
        except TypeError:
            ret = bmesh.ops.create_icosphere(bm, subdivisions=1, diameter=r * 2.0)
        M = (Matrix.Translation((x, y, zsurf(y - ye) + r * 0.42))
             @ Matrix.Diagonal(Vector((1.0, rnd.uniform(0.8, 1.5), 0.56, 1.0))))
        bmesh.ops.transform(bm, matrix=M, verts=ret["verts"])
    # 水洼：十几片压在岸面上的浅碟。雨天最该有、也最容易忘的东西 ——
    # 湿是"有一层水膜"，洼是"水聚起来"。只有湿没有洼，泥地还是干的。
    if wet:
        _n = 18
        for _k in range(_n):
            cx = rnd.uniform(-6.0, 28.0)
            cy = rnd.uniform(-17.0, 3.0)
            rx = 0.34 + 1.30 * rnd.random() ** 1.8
            ry = rx * rnd.uniform(0.42, 0.86)
            zz = zsurf(cy - edge(cx)) + 0.006
            if zz < -0.02:
                continue
            _ring = []
            for _j in range(16):
                _a = 2.0 * math.pi * _j / 16.0
                _rr = 1.0 + 0.10 * math.sin(3.0 * _a + _k)
                _ring.append(bm.verts.new((cx + rx * _rr * math.cos(_a),
                                           cy + ry * _rr * math.sin(_a), zz)))
            try:
                bm.faces.new(_ring)
            except ValueError:
                pass
    bm_finish(bm, "bank_near",
              [m or mat("bank_mud", "#4A453A", rough=0.97),
               mat("puddle", "#1B2124", rough=0.08)],
              smooth=False)
    print("BANK edge@x0=%.2f  x1.5=%.2f" % (edge(0.0), edge(1.5)))
    return edge


def jetty(x, y0, y1, z=0.665, w=1.06, m_deck=None, m_post=None):
    """木埠头：一排板、两条纵梁、六对桩、头上横梁、岸边两级踏步。

    **板缝必须留 0.014，而且板要铺在纵梁之上。** 贴死的一排板是一块木板，
    不是一排板；缝里要能看见下面那条暗，眼睛才知道它是拼起来的。
    """
    m_deck = m_deck or mat("jetty_deck", "#5C4B36", rough=0.78)
    m_post = m_post or mat("jetty_post", "#41352A", rough=0.86)
    bm = bmesh.new()
    for sx in (-1, 1):                                     # 纵梁
        bm_box(bm, (x + sx * (w * 0.5 - 0.085), (y0 + y1) * 0.5, z - 0.085),
               (0.085, y1 - y0, 0.145), 1)
    n = max(2, int((y1 - y0) / 0.148))                     # 板
    gap = (y1 - y0) / n
    for i in range(n):
        bm_box(bm, (x, y0 + gap * (i + 0.5), z - 0.013), (w, gap - 0.014, 0.026), 0)
    ny = max(2, int((y1 - y0) / 0.92) + 1)                 # 桩
    for i in range(ny):
        yy = y0 + (y1 - y0) * i / (ny - 1)
        for sx in (-1, 1):
            ztop, zbot = z - 0.155, -0.62
            bm_box(bm, (x + sx * (w * 0.5 - 0.085), yy, (ztop + zbot) * 0.5),
                   (0.105, 0.105, ztop - zbot), 1)
    bm_box(bm, (x, y1 - 0.05, z - 0.185), (w + 0.10, 0.12, 0.11), 1)   # 头上横梁
    for k, (za, zb, ya) in enumerate(((-0.02, 0.34, y0 - 0.42), (0.34, z, y0 - 0.20))):
        bm_box(bm, (x, ya, (za + zb) * 0.5), (w + 0.14, 0.40, zb - za), 1)
    return bm_finish(bm, "jetty", [m_deck, m_post], smooth=False)


def paper_lantern(name, at, r=0.098, h=0.235, energy=26.0,
                  m_paper=None, m_ring=None, color="#FFC08A"):
    """一盏纸灯笼 + 罩子里的一点光。

    罩子是**闭合网格**，把光源整个关在里面 —— 光出不来，画面上只剩一颗白点。
    SHOT=5 的船灯踩过这个坑，解法是 `use_shadow=False`：灯纸自己发光，
    关掉投影不会露馅，光又能照到外面。
    """
    m_paper = m_paper or mat("lantern_paper", "#FFD7A4", rough=0.72, emit=2.6)
    m_ring = m_ring or mat("lantern_ring", "#2E241B", rough=0.85)
    bm = bmesh.new()
    # **十条边在近景里就是折线。** 转台第 1/3/5/7 格一眼看出是十边形，
    # 底口收成一个硬锥面 —— 纸灯笼的圆是它的第一特征，给到 28 边 + 平滑。
    prof = [(0.00, 0.46), (0.16, 0.85), (0.38, 1.00), (0.62, 0.97),
            (0.84, 0.78), (1.00, 0.44)]
    bm_tube(bm, [(at[0], at[1], at[2] - h * 0.5 + t * h) for t, _ in prof],
            [q * r for _, q in prof], 0, sides=28, caps=True)
    # 顶底盘：**必须盖住罩口**（原来 0.72r < 0.92r，盖沿下一条亮缝）
    bm_box(bm, (at[0], at[1], at[2] - h * 0.50), (r * 1.02, r * 1.02, 0.020), 1)
    bm_box(bm, (at[0], at[1], at[2] + h * 0.50), (r * 1.02, r * 1.02, 0.018), 1)
    # 吊环：一个真圆环（管道沿圆周闭合成环），杆插进顶盖
    _rz = at[2] + h * 0.50 + 0.086
    bm_tube(bm, [(at[0] + 0.019 * math.cos(2 * math.pi * k / 12),
                  at[1] + 0.019 * math.sin(2 * math.pi * k / 12), _rz)
                 for k in range(12)], 0.0042, 1, sides=6, closed=True)
    bm_tube(bm, [(at[0], at[1], at[2] + h * 0.44),
                 (at[0], at[1], at[2] + h * 0.50 + 0.070)],
            0.0060, 1, sides=8)
    ob = bm_finish(bm, name, [m_paper, m_ring], smooth=True)

    bpy.ops.object.light_add(type="POINT")
    lp = bpy.context.object
    lp.name = name + "_light"
    lp.location = at
    lp.data.energy = energy
    lp.data.color = srgb(color)[:3]
    lp.data.shadow_soft_size = 0.10
    lp.data.use_shadow = False
    return ob, lp


def _wear(arm, m_coat, m_trouser, m_sash, tag=""):
    """穿衣：**不另建衣壳，把身体复制一层推出去。**

    上一版是拿一圈圈椭圆当衣壳，再靠 `humanoid.bind` 蒙皮。走不通的地方不在
    形状，在权重：一块十厘米半径的袖筒横跨"上臂 / 胸 / 锁骨"，k=4 软混合一掺，
    抬臂时袖子被拉成一块板；改 k=1 硬绑，权重边界又成了一条竖缝，背脊上直接
    裂开。**权重错了，怎么调形状都没用。**

    所以换做法：复制 `body` 网格 → 沿法线外推 13 mm → Mask 挡掉头、脖子、手。
    衣服和皮肤因此是同一份拓扑、同一套权重，动起来严丝合缝，不可能裂、
    不可能穿模、也不可能被身体顶出来。代价是贴身而不是宽袍大袖 —— 但这个
    距离上观众读的是剪影："深色的、有袖口有下摆的轮廓"就够了。

    材质不用另建几何：按面的位置分三档就够读 —— 腰上那 6 cm 是腰带，
    腿骨附近的算裤，其余算上衣。脚也留在衣服里，深色的脚就是鞋，比赤脚强。
    """
    import numpy as np

    # matrix_world 是上次求值的缓存，pull.add 刚写完变换时必须先刷一次。
    bpy.context.view_layer.update()
    src = None
    for o in arm.children_recursive:
        if o.type == "MESH" and o.name.startswith("body"):
            src = o
            break
    if src is None:
        raise RuntimeError("_wear: 骨架下找不到 body")

    ob = src.copy()
    ob.data = src.data.copy()
    ob.name = "wear" + tag
    ob.data.name = "wear" + tag
    for c in src.users_collection:
        c.objects.link(ob)
    me = ob.data

    n = len(me.vertices)
    V = np.empty(n * 3)
    me.vertices.foreach_get("co", V)
    V = V.reshape(-1, 3)
    Mo = np.array(ob.matrix_world)
    Ma = np.array(arm.matrix_world)
    Vw = V @ Mo[:3, :3].T + Mo[:3, 3]

    segs = {}
    for b in arm.data.bones:
        # 用 mathutils 做仿射乘 3 维点：numpy 的 4x4 乘 3 维向量会报维度不符
        segs[b.name] = (np.array(arm.matrix_world @ b.head_local),
                        np.array(arm.matrix_world @ b.tail_local))

    def d_seg(nm, P):
        p0, p1 = segs[nm]
        ab = p1 - p0
        L2 = float(ab @ ab) or 1e-12
        t = np.clip(((P - p0) @ ab) / L2, 0.0, 1.0)
        return np.linalg.norm(P - (p0 + t[:, None] * ab), axis=1)

    # 逐骨跑一遍取最近，别把 22 根骨的距离堆成一个 (n, 22) 矩阵 ——
    # 一百四十万顶点乘 22 是 250 MB，没必要。
    names = [b.name for b in arm.data.bones]
    dmin = np.full(n, 9.9)
    near = np.zeros(n, dtype=np.int16)
    for k, nm in enumerate(names):
        d = d_seg(nm, Vw)
        m = d < dmin
        dmin[m] = d[m]
        near[m] = k

    # 挡掉"脸上和手上"的布：头按骨判**再加一道高度**，否则领口会顺着后脑
    # 一路挖下去，背上开出一个方口；脖子不挡，领子就停在颈根上。
    zl_p = Vw[:, 2] - float(Ma[2, 3])
    is_head = np.isin(near, [names.index(x) for x in ("head",) if x in names])
    is_hand = np.isin(near, [names.index(x) for x in ("hand.L", "hand.R") if x in names])
    hide = [int(i) for i in np.nonzero((is_head & (zl_p > 1.452)) | is_hand)[0]]
    vg = ob.vertex_groups.new(name="_bare")
    if hide:
        vg.add(hide, 1.0, "REPLACE")
    mk = ob.modifiers.new("cloth_mask", "MASK")
    mk.vertex_group = "_bare"
    mk.invert_vertex_group = True     # 组里是"要露出来的"，Mask 默认留组内，得反过来
    dp = ob.modifiers.new("cloth_puff", "DISPLACE")
    dp.direction = "NORMAL"
    dp.mid_level = 0.0
    dp.strength = 0.013

    # —— 下摆：贴身的壳子读不出"这是一件衣服"，唯一的证据是**下摆的余量**。
    #    用第二个 Displace 只推腰以下那一圈（顶点组当权重），得到一圈外张的
    #    摆 —— 剪影上多出一个台阶，眼睛就知道"上衣到这儿为止"。
    #    手臂必须排除（d_arm 卡一刀），否则袖口也跟着鼓成喇叭。
    zl_v = Vw[:, 2] - float(Ma[2, 3])
    d_arm = np.minimum(np.minimum(d_seg("upper_arm.L", Vw), d_seg("upper_arm.R", Vw)),
                       np.minimum(d_seg("forearm.L", Vw), d_seg("forearm.R", Vw)))
    t = np.clip((1.100 - zl_v) / 0.215, 0.0, 1.0)
    w = np.where(d_arm > 0.135, t * t * (3.0 - 2.0 * t), 0.0)
    vh = ob.vertex_groups.new(name="_hem")
    idx = np.nonzero(w > 0.02)[0].tolist()
    for i in idx:
        vh.add([int(i)], float(w[i]), "REPLACE")
    d2 = ob.modifiers.new("cloth_hem", "DISPLACE")
    d2.direction = "NORMAL"
    d2.mid_level = 0.0
    d2.strength = 0.032
    d2.vertex_group = "_hem"

    # —— 材质：按位置分三档
    me.materials.clear()
    for mm in (m_coat, m_trouser, m_sash):
        me.materials.append(mm)
    np_ = len(me.polygons)
    pc = np.empty(np_ * 3)
    me.polygons.foreach_get("center", pc)
    Pw = pc.reshape(-1, 3) @ Mo[:3, :3].T + Mo[:3, 3]
    zl = Pw[:, 2] - float(Ma[2, 3])          # 骨架原点以上的高度（整组只绕 Z 转）
    dleg = np.minimum(d_seg("thigh.L", Pw), d_seg("thigh.R", Pw))
    if "shin.L" in segs:
        dleg = np.minimum(dleg, np.minimum(d_seg("shin.L", Pw), d_seg("shin.R", Pw)))
    # 裤子必须**同时**满足"在腿骨边上"和"在下摆以下" —— 只用前一条，胯上会
    # 被切出几个以大腿骨为圆心的圆斑；只用后一条，小臂垂到腰以下也会变裤色。
    mi = np.where((zl < 0.900) & (dleg < 0.160), 1, 0).astype(np.int32)
    mi[(zl > 1.035) & (zl < 1.100)] = 2      # 腰带
    me.polygons.foreach_set("material_index", mi)
    me.update()
    return ob


def _person(tag, at, rz, H=1.750, col_coat="#544C3D", col_trouser="#4A4335",
            col_sash="#332C23", decimate=None):
    """取一具标准基模 → 穿衣 → 绑蒙皮。返回 (root, arm)。

    root 是 pull 建的空物体把手：**要移动整个人就动 root**（B 的走路位移关键帧
    就打在它上面），要摆姿势用 humanoid.apply_pose(arm, spec)。
    """
    roots = pull.add("human_male_175", at=at, rot=(0, 0, rz), scale=H / 1.750)
    arm = None
    for o in roots:
        if o.type == "ARMATURE":
            arm = o
        for ch in o.children_recursive:
            if ch.type == "ARMATURE":
                arm = ch
    if arm is None:
        raise RuntimeError("%s: 骨架没跟过来" % tag)
    if decimate:
        for o in arm.children_recursive:
            if o.type != "MESH" or not o.data.polygons:
                continue
            md = o.modifiers.new("lod", "DECIMATE")
            md.ratio = decimate
            try:
                bpy.context.view_layer.objects.active = o
                bpy.ops.object.modifier_move_to_index(modifier=md.name, index=0)
                bpy.ops.object.modifier_apply(modifier=md.name)
            except Exception as e:
                print("DECIMATE skip", o.name, e)
                if md.name in o.modifiers:
                    o.modifiers.remove(md)
    _wear(arm, mat(tag + "_coat", col_coat, rough=0.94),
          mat(tag + "_trouser", col_trouser, rough=0.94),
          mat(tag + "_sash", col_sash, rough=0.88), tag=tag)
    print("%s faces=%d" % (tag, sum(len(o.data.polygons) for o in arm.children_recursive
                                    if o.type == "MESH")))
    return roots[0], arm


# —— 步态：一个周期四拍，左右互为镜像。
#    不要让 Blender 在两帧姿势之间插四元数 —— 这里把**角度**插值完再交给
#    apply_pose 建四元数，膝盖该弯的时候才弯。
#    姿势用 dict 表示（key 是 (骨, 轴)，value 是角度），因为走完之后要**停**：
#    从走路混到站立就是对两个 dict 求线性组合，用列表做不了。
X_AX = (1.0, 0.0, 0.0)      # 绕 X 正转 = 肢体向后（+Y）；向前摆用负角
Y_AX = (0.0, 1.0, 0.0)
Z_AX = (0.0, 0.0, 1.0)

_GAIT = [
    # u,   大腿L  膝L   踝L    大腿R  膝R   踝R    左臂  胸拧
    (0.00, -27.0, 5.0, 8.0, 19.0, 22.0, -18.0, 22.0, 5.0),
    (0.25, -3.0, 8.0, 2.0, -6.0, 52.0, -10.0, 2.0, 0.0),
    (0.50, 19.0, 22.0, -18.0, -27.0, 5.0, 8.0, -26.0, -5.0),
    (0.75, -6.0, 52.0, -10.0, -3.0, 8.0, 2.0, -6.0, 0.0),
]

# 抬手招呼。远距离上"抬手"是唯一读得出来的交互信号 —— 表情和视线在
# 四百个像素的人物身上全都不存在，只有剪影的缺口能穿过雨读出去。
# 抬臂上限 90° 的规矩这里放宽到 112°：靠 clavicle 分担 19°，
# 而且这个距离上三角肌塌不塌根本看不见。
_HAIL = {
    ("clavicle.R", X_AX): -19.0, ("clavicle.R", Y_AX): -7.0,
    ("upper_arm.R", X_AX): -112.0, ("upper_arm.R", Y_AX): -12.0,
    ("forearm.R", X_AX): -20.0, ("hand.R", X_AX): -4.0,
}

# 同一件事，换左手。SHOT=7 那个人是**背朝镜头**站在水边招呼对岸的船 ——
# 举右手的话，手臂整个在他身体另一侧，只剩一个肩膀在动。
# 所以抬手这件事必须选**朝向镜头那一侧**的那只手。
_HAIL_L = {
    # 前臂要**比上臂抬得更高**。上臂 -62 / 前臂 -30 是一根几乎伸直的手臂，
    # 那形状是"够东西"，不是"打招呼" —— 打招呼的手永远在肘的上方。
    # 收上臂到 -50、把前臂折到 -62：手到额头高度，剪影是一条 L。
    ("upper_arm.L", X_AX): -50.0, ("upper_arm.L", Y_AX): 12.0,
    ("clavicle.L", X_AX): -8.0, ("forearm.L", X_AX): -62.0,
    ("hand.L", X_AX): -4.0, ("hand.L", Z_AX): -10.0,
    ("chest", Z_AX): -6.0, ("neck", X_AX): -3.0, ("head", X_AX): -6.0,
}


def _gait(u, hail=True):
    """u∈[0,1) → 一个走路姿势（dict）。四拍之间用 smoothstep，不是线性。

    `hail=False` 是"正常走路"：右臂跟着左腿反摆。默认的 `_HAIL` 是 SHOT=1
    专用的 —— 那个人一路走来都在举手招呼。SHOT=7 的过路人要先正常走，
    走到水边才抬手，所以这里必须能关掉。
    """
    u %= 1.0
    ks = _GAIT + [(_GAIT[0][0] + 1.0,) + _GAIT[0][1:]]
    v = list(_GAIT[0][1:])
    for i in range(4):
        if ks[i][0] <= u < ks[i + 1][0]:
            a, b = ks[i], ks[i + 1]
            t = (u - a[0]) / (b[0] - a[0])
            t = t * t * (3.0 - 2.0 * t)
            v = [A + (B - A) * t for A, B in zip(a[1:], b[1:])]
            break
    thL, knL, ftL, thR, knR, ftR, armL, cz = v
    d = {
        ("thigh.L", X_AX): thL, ("shin.L", X_AX): knL, ("foot.L", X_AX): ftL,
        ("thigh.R", X_AX): thR, ("shin.R", X_AX): knR, ("foot.R", X_AX): ftR,
        # 左臂反摆（右手举着招呼，不参与摆动）
        ("upper_arm.L", X_AX): armL, ("forearm.L", X_AX): -22.0 - 0.35 * armL,
        ("spine", X_AX): -3.0, ("chest", Z_AX): cz, ("hips", Z_AX): -cz,
        ("head", Z_AX): -cz * 0.55,
    }
    if hail:
        d.update(_HAIL)
    else:
        # 右臂与左腿同相：左腿在前时右臂在前。角度直接镜像左臂。
        d[("upper_arm.R", X_AX)] = -armL
        d[("forearm.R", X_AX)] = -22.0 + 0.35 * armL
    return d


def _stand_hail():
    """走完站定：膝盖伸直，但右手还举着。"""
    d = {("spine", X_AX): -2.0, ("chest", X_AX): -2.0,
         ("head", X_AX): -5.0, ("neck", X_AX): -3.0}
    d.update(_HAIL)
    return d


def _mix(p, q, a):
    """两个姿势之间线性混合。只在一边出现的骨按 0° 算 —— 所以「站立」
    不需要把几十根骨头都写一遍，写了的才动。"""
    out = {}
    for k in set(p) | set(q):
        out[k] = p.get(k, 0.0) * (1.0 - a) + q.get(k, 0.0) * a
    return out


def _spec(d):
    return [(b, ax, deg) for (b, ax), deg in d.items() if abs(deg) > 1e-6]


# =====================================================================
#  舆图：一张摊在案上的手绘地图（SHOT=0）
#
#  这一镜要干三件事，缺一件就退化成"示意片头"：
#    ① **交代地点** —— 芦渡在江湾内弯上，一条驿道翻山走远。
#    ② **埋 premise** —— 去的那条朱砂路画到了山外；回来的那条，走到江心就断了。
#       没有字，也不解释。整部片子的由头，就是这条没画完的红线。
#    ③ **让"图"变成"真"** —— 全图只有渡口是立体的：房、船、栈桥、旗杆
#       都是两三十毫米的实物，其余全是画的。镜头最后压到渡口：
#       纸面上的一个点，成了可以走进去的地方。
#
#  为什么不用贴图：全片硬约束是"纯程序化"。图上每一根线都是真几何 ——
#  墨线是 0.4 mm 的薄带、水波是半圆环、山是压出来的浅浮雕、字是曲线抽的面。
#  斜光扫过去，折痕、浮雕、笔触各有各的高光，这是扫描件永远给不了的。
MAP_W, MAP_H = 2.20, 1.46
MAP_FONT = "/System/Library/Fonts/Supplemental/Songti.ttc"

# 河道：(x, y, 河宽)。这就是"青溪"，两处弯 —— 内弯处水缓、可渡。
MAP_RIVER = [(-1.150, -0.300, 0.100), (-0.880, -0.338, 0.106),
             (-0.620, -0.320, 0.114), (-0.360, -0.262, 0.120),
             (-0.110, -0.176, 0.118), (0.140, -0.146, 0.108),
             (0.390, -0.190, 0.099), (0.640, -0.278, 0.092),
             (0.880, -0.302, 0.096), (1.150, -0.252, 0.104)]

# 山：(cx, cy, 山宽, 山高, 种子)。表里是**一重山**，不是一座峰 ——
# 一重山自己带二到四个峰。
#
# 「山高」是山脚到脊线在**纸面上**差出的那一截 —— 这就是这座山的高度。
# 先前把山真立起来（挤出 15 mm 的楔形），怎么调都不对：从上方看永远是
# 一片半透明的绿塑料，四个直边、两个竖断面，光一掠各亮一条。
# 舆图上的山，高是**画**出来的，体积一点都不留。
#
# 两重：远山高、宽、cy 靠上（舆图"上方为远"），近山矮、窄、靠水。
# **两重的脚要挨着**（远山脚 0.26–0.30，近山顶 0.29），中间不留一条空纸带 ——
# 拉开距离的一排排小山，读出来是撒了一把扁豆。
# 山高 / 山宽 给到 1:2，先前 1:5 的形只能是片叶子。
MAP_MTN = [(-0.62, 0.300, 0.50, 0.250, 3),
           (-0.06, 0.320, 0.48, 0.262, 5),
           (0.58, 0.298, 0.50, 0.245, 7),
           (0.91, 0.318, 0.16, 0.170, 9),
           (-0.86, 0.176, 0.26, 0.112, 13),
           (-0.50, 0.198, 0.24, 0.100, 15),
           (-0.12, 0.166, 0.22, 0.096, 17),
           (0.24, 0.208, 0.24, 0.104, 19),
           (0.58, 0.170, 0.22, 0.092, 21),
           (0.86, 0.212, 0.20, 0.098, 23)]

_TAU = math.pi * 2.0


def _sheet_z(x, y):
    """纸的起伏：抄纸的起拱 + 四道折痕。

    这两样必须是真的几何 —— 舆图摊在案上，斜光从一侧掠过来，折痕是一道亮线、
    起拱是一片缓坡。整幅是零厚度的平面时，光在上面什么也不发生，读出来
    就是"打印的一张图"而不是"画的一张图"。
    """
    z = (0.0028 * math.sin(math.pi * (x + MAP_W * 0.5) / MAP_W)
         * math.sin(math.pi * (y + MAP_H * 0.5) / MAP_H))
    for yc in (-0.365, 0.0, 0.365):          # 图幅折过两折
        # 0.90 → 0.52 mm。0.9 mm 的脊在掠射光下坡面斜 6°，正好压在明暗交界上：
        # 一亮就是一条纯白，横穿整幅、也从每座山的填色里透出来，读成一道划痕。
        z += 0.00052 * math.exp(-((y - yc) / 0.0080) ** 2)
    z += 0.00044 * math.exp(-((x - 0.02) / 0.0080) ** 2)
    return z


def _lvl(dz):
    """贴在纸面上某一层的高度场。墨线、水波、朱砂路各占一层，互不打架。"""
    return lambda x, y: _sheet_z(x, y) + dz


def _dense(pts, step=0.0024):
    """把折线插到每段不超过 step。

    **这不是美化，是正确性。** 纸上有四道折痕（高斯宽 7.2 mm、高 0.9 mm），
    所有贴在纸面上的东西都按 `_sheet_z` 取高度。一条 4.5 mm 采样、13 mm 一节
    的折线跨过折痕时走的是**弦**，不是**坡** —— 折痕就从底下顶出来。
    河当中浮着的那片"白色羽毛"就是 x = 0.02 那道竖折把水面顶穿了：
    纸的 z 峰是 4.4 mm，而水面只抬到 0.22 mm。跟折痕本身无关，是采样密度。
    """
    if len(pts) < 2:
        return pts
    out = []
    for i in range(len(pts) - 1):
        ax, ay = pts[i][0], pts[i][1]
        bx, by = pts[i + 1][0], pts[i + 1][1]
        d = math.hypot(bx - ax, by - ay)
        n = max(1, int(math.ceil(d / step)))
        for k in range(n):
            f = k / float(n)
            out.append((ax + (bx - ax) * f, ay + (by - ay) * f))
    out.append((pts[-1][0], pts[-1][1]))
    return out


# 贴纸面的一切折线在此之前都要插密。0 = 关（别的镜头没有折痕，不必付这份顶点）。
# SHOT 0 里会打开；每个 `_flat_line` 只有一行判断。
_FOLD_DENSE = 0.0


def _flat_line(bm, pts, hw, mi=0, zf=None, hw_end=None):
    """沿折线摊一条平带。墨线 / 水纹 / 朱砂路全是它。

    用带不用管：真墨不是一根圆柱架在纸上，是渗进纸里的一层。管状在
    掠射光下会在两侧各留一条暗边，散锋的笔触就变成了电线。
    """
    if _FOLD_DENSE > 0.0 and zf is not None:
        pts = _dense(pts, _FOLD_DENSE)
    P = [Vector((p[0], p[1], 0.0)) for p in pts]
    n = len(P)
    if n < 2:
        return
    rows = []
    for i, p in enumerate(P):
        if i == 0:
            d = P[1] - P[0]
        elif i == n - 1:
            d = P[-1] - P[-2]
        else:
            d = P[i + 1] - P[i - 1]
        if d.length < 1e-9:
            d = Vector((1.0, 0.0, 0.0))
        d.normalize()
        nv = Vector((-d.y, d.x, 0.0))
        u = i / (n - 1.0)
        w = hw if hw_end is None else hw * (1.0 - u) + hw_end * u
        zz = zf(p.x, p.y) if zf else 0.0
        rows.append((bm.verts.new(p + nv * w + Vector((0.0, 0.0, zz))),
                     bm.verts.new(p - nv * w + Vector((0.0, 0.0, zz)))))
    for i in range(n - 1):
        # 退化四边形必须丢掉。折线在这里有可能出现两个重合的点（虚线的末节
        # 被 stop 截断时就是），硬连出来的面没有面积，法线是 NaN ——
        # 渲出来是一片横在河里、跟着光变色的薄片。
        a0, a1 = rows[i]
        b0, b1 = rows[i + 1]
        if (a0.co - b0.co).length < 1e-6 or (a1.co - b1.co).length < 1e-6:
            continue
        if (a0.co - a1.co).length < 1e-7 or (b0.co - b1.co).length < 1e-7:
            continue
        f = bm.faces.new((a0, a1, b1, b0))
        f.material_index = mi


def _flat_line3(bm, pts, hw, mi=0, hw_pts=None):
    """三维折线上的平带。山脊线要跟着脊起伏，不能投影到纸面 ——
    投影下去那条线会从山背上滑到山脚，整座山的"骨"就没了。

    `hw_pts`：逐点半宽。一笔下去从来不是等宽的 —— 峰上按得重、收尖处
    提起笔锋。等宽的一笔是绘图仪，不是毛笔；端头拖一条 4 mm 宽的齐口
    出纸面，那个方头最刺眼。
    """
    P = [Vector(p) for p in pts]
    n = len(P)
    if n < 2:
        return
    rows = []
    for i, p in enumerate(P):
        if i == 0:
            d = P[1] - P[0]
        elif i == n - 1:
            d = P[-1] - P[-2]
        else:
            d = P[i + 1] - P[i - 1]
        if d.length < 1e-9:
            d = Vector((1.0, 0.0, 0.0))
        d.normalize()
        nv = Vector((-d.y, d.x, 0.0))
        if nv.length < 1e-9:
            nv = Vector((0.0, 1.0, 0.0))
        nv.normalize()
        w = hw if hw_pts is None else hw_pts[min(len(hw_pts) - 1, i)]
        rows.append((bm.verts.new(p + nv * w), bm.verts.new(p - nv * w)))
    for i in range(n - 1):
        f = bm.faces.new((rows[i][0], rows[i][1], rows[i + 1][1], rows[i + 1][0]))
        f.material_index = mi


def _resample(pts, step):
    """Catmull-Rom 加密后按弧长等距重采样。朱砂路的虚线要匀，
    直接按控制点插值会在弯道处挤成一串点。"""
    P = [Vector((p[0], p[1], 0.0)) for p in pts]
    m = len(P) - 1
    dense = []
    for i in range(m):
        p0, p1 = P[max(0, i - 1)], P[i]
        p2, p3 = P[i + 1], P[min(m, i + 2)]
        for k in range(10):
            f = k / 10.0
            dense.append(0.5 * ((2.0 * p1) + (-p0 + p2) * f
                                + (2.0 * p0 - 5.0 * p1 + 4.0 * p2 - p3) * f * f
                                + (-p0 + 3.0 * p1 - 3.0 * p2 + p3) * f * f * f))
    dense.append(P[-1])
    cum = [0.0]
    for i in range(1, len(dense)):
        cum.append(cum[-1] + (dense[i] - dense[i - 1]).length)
    total = cum[-1]
    out = []
    s = 0.0
    j = 0
    while s <= total:
        while j < len(cum) - 2 and cum[j + 1] < s:
            j += 1
        seg = cum[j + 1] - cum[j]
        f = 0.0 if seg < 1e-12 else (s - cum[j]) / seg
        out.append(dense[j].lerp(dense[j + 1], f))
        s += step
    return out, total


def _dashed(bm, pts, mi_list, w0=0.0019, dash=0.0122, gap=0.0070, zf=None,
            fade=0.0, water=None, mi_water=0, dot=0.00105):
    """虚线的驿道。fade>0 时后段逐段变淡（换材质索引），断在 fade 处。

    **驿道不能过江。** 一列朱红的方点从头到尾连着走，走到水面上还照样走 ——
    那不是路，那是没人真正画过这张图。陆上是驿道（长点，朱砂实色），
    过水是**渡线**（三等分的小圆点，淡一档，比路面细一半）：
    画谱上的"渡"就是这么记的 —— 人不是走过去，是摆过去。
    `water(x, y)` 由调用处给，判一个点是不是落在江面里。
    """
    S, total = _resample(pts, 0.0016)
    if not S:
        return
    CUM = _cum(S)
    s = 0.0
    while s < total:
        e = min(s + dash, total)
        seg = [p for p, l in zip(S, CUM) if s - 1e-9 <= l <= e + 1e-9]
        # 太短的一节不画：末节被截到 1 mm 时，画出来是一粒不该有的色点
        if len(seg) >= 2 and (seg[-1] - seg[0]).length > 0.0014:
            mid = seg[len(seg) // 2]
            if water is not None and water(mid.x, mid.y):
                # 水上一节拆成三点，点距 4 mm
                for j in range(3):
                    t = s + dash * (j + 0.5) / 3.0
                    if t > total:
                        break
                    q = None
                    for p, l in zip(S, CUM):
                        if l >= t:
                            q = p
                            break
                    if q is None:
                        continue
                    ring = [bm.verts.new((q.x + dx, q.y + dy, zf(q.x + dx, q.y + dy)))
                            for (dx, dy) in ((dot, 0.0), (0.0, dot),
                                             (-dot, 0.0), (0.0, -dot))]
                    fc = bm.faces.new(ring)
                    fc.material_index = mi_water
            else:
                k = 0
                if fade > 0.0:
                    u = s / max(1e-9, total)
                    # 前面一直是实色，只有最后 fade 这一段逐节变淡
                    if u > 1.0 - fade:
                        k = min(len(mi_list) - 1,
                                1 + int((u - (1.0 - fade)) / fade * (len(mi_list) - 1)))
                _flat_line(bm, [(p.x, p.y) for p in seg], w0, mi_list[k], zf)
        s += dash + gap


def _cum(S):
    out = [0.0]
    for i in range(1, len(S)):
        out.append(out[-1] + (S[i] - S[i - 1]).length)
    return out


def _mtn_prof(seed, w=0.4):
    """一重山的"骨相"：二到四个圆峰 + 山脚相位。

    抽出来是因为山体和山脊那条墨线必须**用同一组数**。两边各写一遍，
    改了高度忘了同步，线就会从山上飘出去 —— 这种错渲一遍才看得见。

    峰要**圆顶、陡腰**。高斯是软顶软腰，两三个叠起来读成一条起伏的云；
    真山的峰顶是平的（走一段才落），两侧是陡的 —— 指数取 1.7 给的就是这个。

    **峰用 max 不用 sum。** sum 把相邻两峰焊成一团，峰间的谷被填平，
    整条脊就是一根正弦；取 max 才有"一峰接一峰"的凹口。

    峰数由**山宽**定，大约 130 mm 一峰。2 米宽的山给两峰，是两座包；
    200 mm 的山给四峰，就排成一把梳子 —— 一排等间距的尖，最像"锯齿"。
    """
    rnd = random.Random(seed)
    n = max(2, min(4, int(round(w / 0.13))))
    u = rnd.uniform(0.24, 0.36)
    # **主峰偏左三分之一，不在中间。** 峰居中、两侧对称收尖的剪影是"云"。
    # 第四个是 skew：每峰左右两坡的宽窄不等。**对称的峰是"尖牙"** ——
    # 一排等高等宽、左右一样陡的弧，读出来是心电图的锯齿，不是山。
    pk = [(u, 1.00, rnd.uniform(0.105, 0.150), rnd.uniform(-0.32, 0.32))]
    for _ in range(n - 1):
        u2 = u + rnd.uniform(0.17, 0.29)
        if u2 > 0.88:
            break
        if rnd.random() < 0.62:
            pk.append((u2, rnd.uniform(0.56, 0.86), rnd.uniform(0.090, 0.130),
                       rnd.uniform(-0.34, 0.34)))
        else:
            pk.append((u2, rnd.uniform(0.30, 0.54), rnd.uniform(0.075, 0.105),
                       rnd.uniform(-0.34, 0.34)))
        u = u2
    if rnd.random() < 0.50 and pk[0][0] > 0.20:
        pk.insert(0, (pk[0][0] - rnd.uniform(0.13, 0.21),
                      rnd.uniform(0.36, 0.64), rnd.uniform(0.080, 0.115),
                      rnd.uniform(-0.34, 0.34)))
    return pk, rnd.uniform(0.0, _TAU)


def _mtn_top(u, pk, wav):
    """脊线高度（0～1）。末一条是**收尖**。

    端头一刀切平，那个竖断面在掠射光下是一条亮边，整座山立刻变成一片塑料膜。
    收成一点，才是一笔画出去的。左急右缓 —— 两头对称收，剪影就是个透镜。
    """
    hp = 0.0
    for (up, hh, sp, sk) in pk:
        sp = sp * (1.0 + sk if u > up else 1.0 - sk)
        d = (u - up) / sp
        if -4.5 < d < 4.5:
            hp = max(hp, hh * math.exp(-abs(d) ** 1.70))
    # 峰间不落到零：一条山是连续的；也不许停在 0.3 —— 那是云
    t = min(1.0, 0.050 + hp)
    t *= min(1.0, (u / 0.045) ** 0.65) * min(1.0, ((1.0 - u) / 0.065) ** 0.65)
    return t


def _mtn_foot(u, cy, wav, dd):
    """山脚线：不是一条直线。直线会让整重山像一张立起来的纸板。
    起伏按山高给 —— 固定 17 mm 落到一座 92 mm 的矮山上，脚比山还花。"""
    return (cy + dd * 0.155 * math.sin(u * 3.1 + wav)
            + dd * 0.070 * math.sin(u * 7.7 + wav * 2.3)
            + dd * 0.028 * math.sin(u * 17.3 + wav * 3.1))


def _map_mtn(bmf, bmi, cx, cy, w, dd, seed, zf, n=200):
    """一重山：**纸上画的一个形**，不是压出来的一块体积。

    三层：
      1. 淡染（石绿 0.56）铺满整个形；
      2. 深一档压在脚下，边界跟着脊起伏 —— 这是染的"水线"，
         没有它，平面的形是一片没有任何高低的色块；
      3. 墨：脊一笔（峰上 4.5 mm、收尖处 1 mm）、脚一笔、肚里四到七笔皴。

    墨宽必须**逐点变**。等宽的一笔，端头是一只 4 mm 的方头拖出形外，
    那是最刺眼的一处假。
    """
    pk, wav = _mtn_prof(seed, w)
    # 不许顶出内框线（0.658）。超了就是一张画跑到纸外面去了。
    dd = max(0.020, min(dd, 0.600 - cy))
    X, YB, YT, HF = [], [], [], []
    for k in range(n + 1):
        u = k / n
        x = cx - w * 0.5 + w * u
        yb = _mtn_foot(u, cy, wav, dd)
        hf = _mtn_top(u, pk, wav)
        X.append(x)
        YB.append(yb)
        YT.append(yb + dd * hf)
        HF.append(hf)

    # 1 + 2：两层填色
    L, D = [], []
    for k in range(n + 1):
        x, yb, yt = X[k], YB[k], YT[k]
        L.append((bmf.verts.new((x, yb, zf(x, yb))),
                  bmf.verts.new((x, yt, zf(x, yt)))))
        f = 0.34 + 0.14 * math.sin(x * 6.1 + wav * 1.7)
        ym = yb + (yt - yb) * f
        D.append((bmf.verts.new((x, yb, zf(x, yb) + 0.00015)),
                  bmf.verts.new((x, ym, zf(x, ym) + 0.00015))))

    def _strip(COLS, mi):
        for k in range(n):
            a0, a1 = COLS[k]
            b0, b1 = COLS[k + 1]
            # 收尖处两条边并成一点。零面积的四边面法线是 NaN，
            # 跟着光一片一片变色 —— 宁可留 2 mm 的缺口，墨会盖住。
            if abs(a0.co.y - a1.co.y) < 1.2e-6 and abs(b0.co.y - b1.co.y) < 1.2e-6:
                continue
            try:
                fc = bmf.faces.new((a0, a1, b1, b0))
            except ValueError:
                continue
            fc.material_index = mi

    _strip(L, 0)
    _strip(D, 1)

    # 3：墨
    top = [(X[k], YT[k], zf(X[k], YT[k]) + 0.00018) for k in range(n + 1)]
    _flat_line3(bmi, top, 0.00225, 0,
                hw_pts=[0.00050 + 0.00175 * HF[k] ** 0.55 for k in range(n + 1)])
    bot = [(X[k], YB[k], zf(X[k], YB[k]) + 0.00018) for k in range(n + 1)]
    _flat_line3(bmi, bot, 0.00170, 1,
                hw_pts=[0.00085 + 0.00035 * HF[k] for k in range(n + 1)])
    # 皴：从脊上往下带一笔，跟着坡溜。四到七笔，位置由同一个种子给。
    # 三笔太少 —— 宽幅里一重山只剩一个轮廓，读成一只风筝。
    rnd = random.Random(seed * 7 + 11)
    for _ in range(rnd.randint(4, 7)):
        u0 = rnd.uniform(0.20, 0.80)
        ln = rnd.uniform(0.42, 0.78)
        lean = rnd.uniform(-0.055, 0.055)
        p, hw = [], []
        for m in range(7):
            a = m / 6.0
            uu = min(0.975, max(0.025, u0 + lean * a))
            x = cx - w * 0.5 + w * uu
            yb = _mtn_foot(uu, cy, wav, dd)
            yy = yb + dd * _mtn_top(uu, pk, wav) * (1.0 - a * ln)
            p.append((x, yy, zf(x, yy) + 0.00100))
            hw.append(0.00028 + 0.00030 * (1.0 - a))
        _flat_line3(bmi, p, 0.00050, 2, hw_pts=hw)


def _axis(lo, hi, step, knots):
    """一条**不均匀**的采样轴：常规间距 step，折痕附近加密到 3 mm。

    这不是优化，是正确性：折痕的高斯宽 7.2 mm，网格 9 mm 一格 —— 一条折痕
    落在两格中间，峰值就被弦截掉了，纸上根本没有那道折。前几版渲出来折痕
    若有若无，就是因为这张纸其实没有折过。
    """
    xs = []
    n = max(1, int(round((hi - lo) / step)))
    for i in range(n + 1):
        xs.append(lo + (hi - lo) * i / n)
    for k in knots:
        for d in (-0.0105, -0.0060, -0.0030, 0.0, 0.0030, 0.0060, 0.0105):
            v = k + d
            if lo < v < hi:
                xs.append(v)
    xs.sort()
    out = [xs[0]]
    for v in xs[1:]:
        if v - out[-1] > 0.0007:
            out.append(v)
    return out


def _tf(cx, cy, rz, z0=None):
    """局部坐标 → 图面坐标。房、船、桥都先在局部摆好，再整体转一个角。

    **z0 默认取该点纸面的实际高度** —— 纸是起伏的，用绝地 z=0 打底，
    图幅中间那几件就会整段埋进纸里（中间比边缘高 3 mm）。
    （不用 bmesh.ops.transform：那要按 vert 分组，容易把别的零件一起转了）
    """
    c, s = math.cos(rz), math.sin(rz)
    zz0 = _sheet_z(cx, cy) if z0 is None else z0
    return lambda lx, ly, lz: (cx + lx * c - ly * s, cy + lx * s + ly * c, zz0 + lz)


def _map_house(bm, f, w, d, h, mi_wall, mi_roof, ov=None, rh=None, tiles=7,
               mi_stone=None, mi_ridge=None, mi_door=None):
    """硬山小屋。屋面只出两坡、山墙不外挑 —— 悬山会在山面留一道缝，
    三厘米的房子上就是一道黑边。

    光有一个立方体 + 两片斜面的房子，压到特写就是一个白盒子：因为
    **没有檐**。真房子最认得出的是那条压在墙上、带 5% 外挑的暗檐，
    以及墙脚下的一道门。两样都是三毫米级的，但少了它们，房子就只是块砖。

    第三条是**瓦垄**：俯视里能看到的屋面是一整片斜面，没有瓦垄它就只是一块
    深色的平行四边形。九道 0.6 mm 的窄条，每道只凸出 0.3 mm —— 宽幅下看不见，
    终帧里每一道都是一条亮线，那片斜面立刻变成"顶"。

    第四条是**石基**（`mi_stone`）：墙脚那道 2 mm 的暗，是"它站在地上"的
    唯一证据。少了它，墙直接切到纸面 —— 而纸和粉墙本来就是同一个亮度，
    整间房就只剩一片浮在半空的瓦顶。

    第五条（最后才看出来的）是**进深必须大于面宽**。先前 `dk` 给 0.56~0.82，
    一栋房是 6 m × 4 m —— 俯视里是**一块立在边上的板**。真实的水乡人家是
    6 m 面宽、8~10 m 进深。改了这一个数，整排房立刻从"多米诺骨牌"变成"房子"，
    而它比加十道瓦垄都便宜。这是这一镜最贵的一课。

    第六条：**瓦垄要自己那一档颜色**。同一材质的几何，靠顶面和侧面那 0.3 mm
    的高差在 173 px/0.036 m 的终帧里只有半个像素 —— 七道垄一条都看不见，
    屋面还是一块板。差一档颜色，垄才真的在。正脊同理：16 px 宽的横条压在
    脊上，读作一根木头；收窄到 10 px、立起 10 px，才是"脊"。
    """
    ov = w * 0.20 if ov is None else ov
    rh = rh if rh is not None else w * 0.50
    mr = mi_roof if mi_ridge is None else mi_ridge
    md = mi_roof if mi_door is None else mi_door
    if mi_stone is not None:
        bm_box(bm, f(0.0, 0.0, 0.0011), (w * 1.06, d * 1.06, 0.0022), mi_stone)
        # 踏跺：门前那一级石阶。三毫米，但它是"墙脚"和"空地上摆着一个白盒子"
        # 的分界 —— 人是从台阶上进门的。
        bm_box(bm, f(-w * 0.10, -d * 0.5 - 0.0016, 0.0012),
               (w * 0.36, 0.0034, 0.0024), mi_stone)
    bm_box(bm, f(0.0, 0.0, h * 0.5), (w, d, h), mi_wall)
    E1 = bm.verts.new(f(-w * 0.5, d * 0.5 + ov, h))
    E2 = bm.verts.new(f(w * 0.5, d * 0.5 + ov, h))
    E3 = bm.verts.new(f(w * 0.5, -d * 0.5 - ov, h))
    E4 = bm.verts.new(f(-w * 0.5, -d * 0.5 - ov, h))
    R1 = bm.verts.new(f(-w * 0.5, 0.0, h + rh))
    R2 = bm.verts.new(f(w * 0.5, 0.0, h + rh))
    for quad in ((E1, E2, R2, R1), (R1, R2, E3, E4)):
        fc = bm.faces.new(quad)
        fc.material_index = mi_roof
    # 山墙：一道白三角。硬山的山面就是墙，墙一直砌到脊 —— 这是三厘米的
    # 房子上**最认得出"这是房子"的一处**。涂成屋面的深色，整排房就读成
    # 一排水泥墩子。
    for tri in ((R1, E4, E1), (R2, E2, E3)):
        fc = bm.faces.new(tri)
        fc.material_index = mi_wall
    # 瓦垄：南北两坡各七道。**两头都收进屋面以内** —— 先前一直顶到檐口，
    # 每道的端面在檐下排出一串短横线（"||||||"），整排房读成一道虚线。
    ye = d * 0.5 + ov
    for i in range(tiles):
        x = -w * 0.44 + w * 0.88 * (i + 0.5) / tiles
        for sy in (1.0, -1.0):
            bm_slab(bm, f(x, sy * (ye - 0.0014), h + rh * 0.0014 / ye),
                    f(x, sy * 0.0018, h + rh * (1.0 - 0.0018 / ye)),
                    (1.0, 0.0, 0.0), 0.00058, 0.00042, mr)
    # 正脊
    bm_box(bm, f(0.0, 0.0, h + rh + 0.0011), (w * 1.02, 0.0020, 0.0022), mr)
    # 檐口：紧贴檐下的一道暗带，是"墙"与"顶"的分界
    bm_box(bm, f(0.0, -d * 0.5 - ov * 0.45, h - 0.0009),
           (w * 1.02, 0.0016, 0.0016), mr)
    # 门：朝南（镜头这一侧）
    bm_box(bm, f(-w * 0.10, -d * 0.5, h * 0.34),
           (w * 0.26, 0.0010, h * 0.68), md)
    # 窗：一道横窗。有没有它，是"房子"和"门洞"的差别
    bm_box(bm, f(w * 0.27, -d * 0.5, h * 0.62),
           (w * 0.17, 0.0009, h * 0.22), md)
    # 后门：从岸上看过来，看到的是后墙。后墙上有一道窄门，这一排才是"人家
    # 背对着你"，而不是一堵挡在街前的围墙。
    bm_box(bm, f(w * 0.08, d * 0.5, h * 0.30),
           (w * 0.16, 0.0010, h * 0.60), md)
    # 正脊两端各压一块瓦当。少了这两块，屋脊是一条两头齐口的黑杠；
    # 有了它，那条线两头各收一下，才读成"顶"。
    for sx in (-1.0, 1.0):
        bm_box(bm, f(sx * w * 0.50, 0.0, h + rh + 0.0010),
               (w * 0.045, 0.0030, 0.0022), mr)


def _map_boat(bm, f, L, W, D, mi, mi_canopy):
    """一条船：七段放样 + 船篷三道弧。艏艉收到 8% 宽、并抬起 35% 吃水 ——
    从正上方看就是两只尖角，这是"船"和"梭子"的唯一区别。

    **船壳本来就是封顶的** —— 六条边里 k=5 那条正是舷口到舷口的铺板。所以
    俯视看到的是甲板，不是舱里内壁的背面。（先前怀疑水面那片惨白是它，
    加了一块"铺板"才撞出 `face already exists`：那条边早就在了。）

    **篷必须是浅的。** 壳和篷同是深色的时候，俯视里只是一块黑的半圆壳，
    读成"水里泡着的一块铁皮"；而一片浅苇席压在一圈深舷上，眼睛先看见
    一个浅色的拱，再看见两头两个尖 —— 这就是"乌篷船"在纸上的全部。
    """
    rows = []
    sec = 7
    for i in range(sec):
        u = -1.0 + 2.0 * i / (sec - 1.0)
        w = W * 0.5 * (1.0 - 0.80 * u * u) + W * 0.04
        dz = D * 0.35 * u * u              # 舷弧
        ring = []
        for (py, pz) in ((-w, 0.0), (-w, -D * 0.55), (-w * 0.5, -D),
                         (w * 0.5, -D), (w, -D * 0.55), (w, 0.0)):
            ring.append(bm.verts.new(f(u * L * 0.5, py, pz + dz)))
        rows.append(ring)
    for i in range(sec - 1):
        A, B = rows[i], rows[i + 1]
        for k in range(6):
            fc = bm.faces.new((A[k], A[(k + 1) % 6], B[(k + 1) % 6], B[k]))
            fc.material_index = mi
    for end in (rows[0], rows[-1]):
        fc = bm.faces.new(tuple(end))
        fc.material_index = mi
    # 船篷：一片半圆拱壳，不是一根细管。细管在俯视里只是一条线，
    # 读成分数线；拱壳才有"船上有篷"这个信息。
    rings = []
    for xa in (-0.20, 0.04, 0.26):
        ring = []
        for k in range(9):
            a = math.pi * k / 8.0
            ring.append(bm.verts.new(f(xa * L, W * 0.40 * math.cos(a),
                                       D * 0.50 + W * 0.34 * math.sin(a))))
        rings.append(ring)
    for i in range(len(rings) - 1):
        for k in range(8):
            fc = bm.faces.new((rings[i][k], rings[i][k + 1],
                               rings[i + 1][k + 1], rings[i + 1][k]))
            fc.material_index = mi_canopy


def _map_pier(bm, f, L, W, mi_wood, planks=5):
    """栈桥：一排横板 + 三对桩。板之间留缝，缝里是纸的颜色，桥才不是一块木板。

    **别让板高低错开。** 先前每块板 z 抖 ±0.1 mm、一上一落，掠光下明暗相间 ——
    俯视里就是一格一格的钢格栅，整座桥读成一台机器。板面要齐，缝要窄，
    "这是一条木栈道"靠的是两侧的桩，不是靠一格一格的横纹。
    """
    step = L / planks
    for i in range(planks):
        y = -L * 0.5 + step * (i + 0.5)
        bm_box(bm, f(0.0, y, 0.0034),
               (W * (0.94 + 0.05 * (i % 3)), step * 0.945, 0.0011), mi_wood)
    for yy in (-L * 0.34, 0.0, L * 0.34):
        for sx in (-1.0, 1.0):
            bm_box(bm, f(sx * W * 0.36, yy, 0.0014), (0.0020, 0.0020, 0.0028), mi_wood)


def _map_pine(bmf, bmi, x, y, h, zf, mi_f=0, mi_i=0):
    """一棵树：俯视里的一团**苔点**，不是一支朝北的箭。

    舆图上的树就是几笔 —— 一团淡花青，一圈墨，几道短刺。三维的"五团球莲座"
    在广角里还行，压到特写里就是一颗西兰花：侧光下每一团都有自己的明暗交界，
    眼睛立刻数出"这是五个球"。

    **这条是这一版最贵的一课：不要画"侧面看的一棵树"。** 前几版都把松画成
    三层伞（人字），"高"写在 **y** 上 —— 而那正好是镜头的方向。30° 俯角下
    y 被压掉一半，树是朝北躺着的，我们看见的是它的**后脑勺**：一个歪三角。
    山能这么画，因为山宽在 x 上，压扁了还是山；一棵细高的树压扁了只是一支箭。
    改成"一圈墨的圆苔点"仍然不行：15 个点的多边形在 40 px 上是一个多角形的
    色块，读成一片叶子或一块石头。

    所以树是**一堆点**，不是一片形：五六个小圆点聚成一丛，没有轮廓、没有轴，
    放大缩小都不变意思 —— 这就是"米点"在纸上干了八百年的事。
    """
    r = h * 0.34
    p1 = x * 31.0 + y * 17.0
    p2 = x * 13.0 - y * 29.0
    for k in range(6):
        a = _TAU * k / 6.0 + p1
        rr = r * (0.52 + 0.34 * abs(math.sin(k * 1.7 + p2)))
        cx = x + rr * math.cos(a)
        cy = y + rr * math.sin(a) * 0.94
        rad = r * (0.26 + 0.15 * abs(math.sin(k * 2.3 + p1)))
        # 每个点抬 0.02 mm 的台阶：点与点会挨上，同高就是一层 z-fighting 的斑。
        zk = lambda px, py, q=k: zf(px, py) + 0.00002 * q
        ring = [(cx + rad * math.cos(_TAU * j / 7.0),
                 cy + rad * math.sin(_TAU * j / 7.0) * 0.94) for j in range(7)]
        vs = [bmf.verts.new((px, py, zk(px, py))) for (px, py) in ring]
        fc = bmf.faces.new(vs)
        fc.material_index = mi_f


def _map_tree(bm, f, h, mi_trunk, mi_leaf):
    """一棵树。**不能是一根杆顶一颗球** —— 那是图钉。

    俯视里一棵树是一朵**莲座**：五团错位的小冠挤在一起，外轮廓是花的。
    两团球的版本一压到特写就读成两个气球，因为眼睛能数出"两颗"。
    """
    bm_tube(bm, [f(0.0, 0.0, 0.0), f(0.0006, 0.0004, h * 0.46)],
            0.00046, mi_trunk, sides=5)
    for (ox, oy, oz, rr) in ((0.00, 0.00, 0.63, 0.285), (0.20, 0.09, 0.53, 0.205),
                             (-0.17, 0.12, 0.51, 0.195), (0.08, -0.19, 0.49, 0.185),
                             (-0.11, -0.15, 0.45, 0.165)):
        bm_ball(bm, f(ox * h, oy * h, oz * h),
                (rr * h, rr * h * 0.94, rr * h * 0.80), mi_leaf, seg=9, ring=6)


def _map_pagoda(bm, f, tiers, h, w, mi_body, mi_roof):
    """一座塔：四层，下面三层一圈出檐，顶上收成一根刹。

    **塔要收分。** 先前的每层同宽、檐只出 14%、五层一样高 —— 侧面看是
    五道等距的横棱，读成一把梯子。真塔自下而上层层收窄，檐出挑到
    四成半，越往上收得越急；一眼认出"塔"的就是这条收分的斜线。
    """
    # 塔身与檐**同一个深色**。先前塔身用米白、檐用深色，一层白一层黑叠上去，
    # 中景里就是一格一格的黑白条纹，整座塔读成一把折尺。舆图上的塔是一个
    # 收分的剪影，檐只在轮廓上咬出几个齿 —— 白墙在这里是害。
    for i in range(tiers):
        u = i / float(max(1, tiers - 1))
        hh = h * (1.0 - u * 0.34) * 0.23
        ww = w * (1.0 - u * 0.46)
        zz = h * 0.06 + h * 0.82 * u
        bm_box(bm, f(0.0, 0.0, zz + hh * 0.5), (ww * 0.62, ww * 0.62, hh), mi_roof)
        bm_box(bm, f(0.0, 0.0, zz + hh * 0.90), (ww * 1.45, ww * 1.45, h * 0.030), mi_roof)
    bm_tube(bm, [f(0.0, 0.0, h * 0.90), f(0.0, 0.0, h * 1.06)],
            w * 0.020, mi_roof, sides=5)


def _map_field(bm_w, bm_i, cx, cy, w, h, ang, zf_w, zf_i, mi_w=0, mi_i=0, rows=3,
               nu=6, nv=5):
    """一丘田：一片极淡的赭 + 一圈细线 + 两三道垄。

    舆图上大片空白最假。田不需要多，十来丘散在岸上，纸面立刻有了"人烟"。

    **田埂是一根线，不是一圈台沿。** 先前埂给了 1.5 mm 宽、垄 1.1 mm 宽，
    还比填色面高 0.4 mm —— 30° 侧光下那一圈抬起来的边框拦出一道影，
    每一丘读成一只瓦楞纸箱。田埂收到 0.7 mm、垄 0.5 mm，抬 0.12 mm 只为不打架。

    填色面**必须切成网格**。四个角一张面，z 只取四个角的高度 —— 田宽 50 mm，
    底下那道折痕高 0.9 mm，整片田就是一架在折痕上的桥，折痕从田当中顶出来。
    """
    c, s = math.cos(ang), math.sin(ang)

    def P(lx, ly):
        return (cx + lx * c - ly * s, cy + lx * s + ly * c)

    grid = []
    for j in range(nv + 1):
        ly = -h * 0.5 + h * j / nv
        row = []
        for i in range(nu + 1):
            px, py = P(-w * 0.5 + w * i / nu, ly)
            row.append(bm_w.verts.new((px, py, zf_w(px, py))))
        grid.append(row)
    for j in range(nv):
        for i in range(nu):
            fc = bm_w.faces.new((grid[j][i], grid[j][i + 1],
                                 grid[j + 1][i + 1], grid[j + 1][i]))
            fc.material_index = mi_w
    quad = [P(-w * 0.5, -h * 0.5), P(w * 0.5, -h * 0.5),
            P(w * 0.5, h * 0.5), P(-w * 0.5, h * 0.5)]
    _flat_line(bm_i, quad + [quad[0]], 0.00034, mi_i, zf_i)
    for k in range(1, rows + 1):
        ly = -h * 0.5 + h * k / (rows + 1.0)
        _flat_line(bm_i, [P(-w * 0.47, ly), P(w * 0.47, ly)], 0.00026, mi_i, zf_i)


def _map_reed(bm, x, y, ang, ln, mi, zf, blades=5):
    """一丛芦草：几笔向外撇的短撇。

    这是"芦渡"这个名字在图上的落点 —— 岸上有芦，地名才不是空注。
    """
    for k in range(blades):
        a = math.radians(ang + (-0.50 + 1.00 * k / max(1, blades - 1)))
        d = Vector((math.cos(a), math.sin(a), 0.0))
        nv = Vector((-d.y, d.x, 0.0))
        pts = []
        for m in range(4):
            t = m / 3.0
            q = Vector((x, y, 0.0)) + d * (ln * t) + nv * (ln * 0.30 * t * t * (1 if k % 2 else -1))
            pts.append((q.x, q.y))
        _flat_line(bm, pts, 0.00058 * (1.0 - 0.42 * abs(k - (blades - 1) * 0.5) / 2.2), mi, zf)



def _map_pole(bm, f, h, mi_pole, mi_flag):
    """渡口的旗杆：一根细杆 + 一面三角小旗。

    杆要细 —— 0.7 mm 的杆在这个尺度上已经是一根 2 px 的黑线；
    再加粗，终帧里就是一根压在画面正中、比房子还显眼的黑杠。
    """
    bm_tube(bm, [f(0.0, 0.0, 0.0), f(0.0, 0.0, h)], 0.00070, mi_pole, sides=6)
    a = bm.verts.new(f(0.0, 0.0, h - 0.0008))
    b = bm.verts.new(f(0.0, 0.0, h - 0.0092))
    c = bm.verts.new(f(0.0076, 0.0, h - 0.0050))
    fc = bm.faces.new((a, b, c))
    fc.material_index = mi_flag


def _map_glyph(ch, size, font):
    """一个字 → 网格。字形也是真几何：曲线抽面，不是贴图。

    extrude 0.22 mm —— 笔画因此有侧壁。斜光扫过时笔画边缘有一道极细的亮边，
    这就是"墨积在纸上"和"贴了一层字"的差别。
    """
    cu = bpy.data.curves.new("mg", type="FONT")
    cu.body = ch
    cu.font = font
    cu.size = size
    cu.align_x = "CENTER"
    cu.align_y = "CENTER"
    cu.resolution_u = 6
    cu.extrude = 0.00022
    ob = bpy.data.objects.new("mg", cu)
    scene.collection.objects.link(ob)
    bpy.context.view_layer.update()
    dg = bpy.context.evaluated_depsgraph_get()
    me = bpy.data.meshes.new_from_object(ob.evaluated_get(dg))
    bpy.data.objects.remove(ob, do_unlink=True)
    bpy.data.curves.remove(cu)
    return me


def _map_text(bm, chars, x, y, size, mi, font, gap=1.16, zf=None):
    """竖排。宋体没有竖排，只能一个字一个网格往下摞。"""
    for i, ch in enumerate(chars):
        me = _map_glyph(ch, size, font)
        cy = y - i * size * gap
        zz = (zf(x, cy) if zf else 0.0) + 0.00050
        nv, nf = len(bm.verts), len(bm.faces)
        bm.from_mesh(me)
        bm.verts.ensure_lookup_table()
        bm.faces.ensure_lookup_table()
        new_v = [bm.verts[j] for j in range(nv, len(bm.verts))]
        bmesh.ops.translate(bm, vec=(x, cy, zz), verts=new_v)
        for j in range(nf, len(bm.faces)):
            bm.faces[j].material_index = mi
        bpy.data.meshes.remove(me)


def _map_paper(name, base="#D9C9A6", age="#A8865A", rough=0.95):
    """旧图幅的纸。比 `raw_paper` 多一层**年岁**。

    `raw_paper` 做的是"一张纸" —— 浆絮、纤维、灰，三层都对，但它没有时间。
    手卷压了三百年：边缘先黄、四角先脏、被反复翻过的地方反而发亮。这一圈
    黄边是"一张纸"和"一张旧纸"的全部差别，而且它只能靠**位置**算 ——
    换成噪声只会给一片均匀的霉斑，不会沿边。

    宽幅镜头下（1 px ≈ 1.4 mm）纸纹全糊成一片，唯一还能读的就是这圈黄边和
    那几道折痕。它们是这一镜里"物件感"的全部来源。
    """
    m, nt, b = look._new(name)
    vec, _o = look._coord(nt)

    pulp = look._noise(nt, vec, scale=2.2, detail=7.0, rough=0.60)
    col = look._ramp(nt, pulp.outputs["Fac"],
                     [(0.22, look._hex_mul(base, 0.84)),
                      (0.54, base),
                      (0.88, look._hex_mul(base, 1.09))])
    fib = look._noise(nt, vec, scale=620.0, detail=7.0, rough=0.84, distortion=0.9)
    fmask = look._ramp(nt, fib.outputs["Fac"],
                       [(0.560, "#000000"), (0.720, "#2A2A2A"), (0.895, "#FFFFFF")])
    scr = nt.nodes.new("ShaderNodeMixRGB")
    scr.blend_type = "SCREEN"
    scr.inputs["Fac"].default_value = 0.26
    nt.links.new(col, scr.inputs["Color1"])
    nt.links.new(fmask, scr.inputs["Color2"])

    # 沿边发黄：Generated 坐标 → 到最近一条边的距离 → 一条内宽 9% 的渐变
    def _m(op, a, c=None):
        n = nt.nodes.new("ShaderNodeMath")
        n.operation = op
        for i, src in enumerate((a, c)):
            if src is None:
                continue
            if isinstance(src, (int, float)):
                n.inputs[i].default_value = float(src)
            else:
                nt.links.new(src, n.inputs[i])
        return n.outputs[0]

    tc = nt.nodes.new("ShaderNodeTexCoord")
    sep = nt.nodes.new("ShaderNodeSeparateXYZ")
    nt.links.new(tc.outputs["Generated"], sep.inputs["Vector"])
    u, v = sep.outputs["X"], sep.outputs["Y"]
    dmin = _m("MINIMUM", _m("MINIMUM", u, _m("SUBTRACT", 1.0, u)),
              _m("MINIMUM", v, _m("SUBTRACT", 1.0, v)))
    t = _m("POWER", _m("MINIMUM", _m("MULTIPLY", dmin, 8.0), 1.0), 0.60)
    inv = _m("MULTIPLY", _m("SUBTRACT", 1.0, t), 0.88)

    mulc = nt.nodes.new("ShaderNodeMixRGB")
    mulc.blend_type = "MULTIPLY"
    mulc.inputs["Fac"].default_value = 1.0
    nt.links.new(scr.outputs["Color"], mulc.inputs["Color1"])
    nt.links.new(look._const(nt, age), mulc.inputs["Color2"])

    mix = nt.nodes.new("ShaderNodeMixRGB")
    nt.links.new(inv, mix.inputs["Fac"])
    nt.links.new(scr.outputs["Color"], mix.inputs["Color1"])
    nt.links.new(mulc.outputs["Color"], mix.inputs["Color2"])
    nt.links.new(mix.outputs["Color"], b.inputs["Base Color"])

    grain = look._noise(nt, vec, scale=420.0, detail=4.0, rough=0.7)
    rr = look._ramp(nt, grain.outputs["Fac"],
                    [(0.30, look._grey(rough - 0.05)), (0.74, look._grey(min(1.0, rough + 0.06)))])
    nt.links.new(rr, b.inputs["Roughness"])
    nt.links.new(look._bump(nt, fib.outputs["Fac"], 0.44, 0.0014), b.inputs["Normal"])
    look._set(b, spec=0.10)
    m.diffuse_color = srgb(base)
    return m


def _wash(name, hexcol, alpha=None, rough=0.96):
    """在纸上"洗"出来的一层颜色：石青、花青、赭石都是这么上的。

    alpha 是这一层的关键 —— 纸的纤维必须从颜色底下透出来。给一个不透明的
    平色块，特写里就是一片塑料膜，前面那些纸纹全白做了。
    """
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    nt = m.node_tree
    b = nt.nodes.get("Principled BSDF")
    b.inputs["Base Color"].default_value = srgb(hexcol)
    b.inputs["Roughness"].default_value = rough
    if "Specular IOR Level" in b.inputs:
        b.inputs["Specular IOR Level"].default_value = 0.06
    if alpha is None:
        # 不透明的一层：Alpha 钉死 1.0，并且**不碰** blend 模式。
        # 写 None 是 TypeError（就是这一处把整条渲染打断的），写半透明则是
        # 塑料膜 —— 折痕从水底下透出来，边缘还会发亮。
        b.inputs["Alpha"].default_value = 1.0
    else:
        b.inputs["Alpha"].default_value = float(alpha)
        for attr, val in (("surface_render_method", "BLENDED"), ("blend_method", "BLEND")):
            if hasattr(m, attr):
                try:
                    setattr(m, attr, val)
                except Exception:
                    pass
    if alpha is None:
        # 不透明的那几层（江水）必须自己带一点粗糙度和凹凸，否则就是一张
        # 塑料膜：0.96 的粗糙度 + 完全平的表面 = 没有任何可读的表面细节。
        vec, _o = look._coord(nt)
        fib = look._noise(nt, vec, scale=210.0, detail=6.0, rough=0.80)
        nt.links.new(look._bump(nt, fib.outputs["Fac"], 0.30, 0.0012),
                     b.inputs["Normal"])
        rr = look._ramp(nt, fib.outputs["Fac"],
                        [(0.30, look._grey(rough - 0.06)), (0.74, look._grey(rough))])
        nt.links.new(rr, b.inputs["Roughness"])
    m.diffuse_color = srgb(hexcol)
    return m


# =====================================================================
#  岸上的水乡街（SHOT=7 与 SHOT=8 共用同一份，逐字一致）
#
#  为什么必须"同一份函数"：s8 的最后一帧要和 s7 的第一帧**看起来是同一
#  个地方**。两个镜头各写一遍村子，瓦垄差 3 厘米、灯暗 4 瓦，观众在接片点
#  上就会看到一次"闪"。所以村子的每一个数只在这里出现一次。
#
#  为什么是"临河一排 + 一条巷"而不是"一堆房子"：
#    · 水乡的房子是**排**出来的，山墙共用、正脊等距、檐口连成一条线；
#      散点摆出来的东西读成"模型"，读不成"村子"。
#    · 前排的正立面必须**朝河**。朝河才有敞厅：门板白天整扇卸下来做生意，
#      屋里就是街面的延伸。这是"看得见屋里面"在这个地方成立的理由，
#      不是为了让镜头好看才开个洞。
#    · 一条 2.6 米的巷从街面直通到河埠头 —— 巷子两侧的山墙一夹，
#      从高处往下看才有"进深"，从巷里往外看才有"出口"。
# =====================================================================

def shore_village(z0=0.150, y_front=1.20, depth=7.60, x0=-44.0, x1=-9.00,
                  alley=(-16.20, -13.60), seed=17):
    """在 `bank_near` 的岸面上排一排临河房子，返回屋内灯的列表。

    坐标：岸在 y < 4.3 一侧，**房子正面朝 +y（朝河）**，屋身往 -y 退。
    y_front = 1.20 是一道 2.5 米宽的沿河街 —— 伞摊、跪着的老人、
    走过的人都站在那条街上，所以街必须真的空着。
    """
    rnd = random.Random(seed)
    # ---- 材料：名字必须落在 look.py 的族里 --------------------------
    # 白墙是"白"，不是"亮"。早先 #B3AB99 在 47° 俯视的深瓦里是整片画面
    # 唯一的亮块，一排房子读成一串白鳍；雨夜的白墙本来就吸了水、发灰。
    m_wall = look.plaster("v_plaster", base="#9C968A", rough=0.94)
    m_foot = look.stone("v_footing", base="#6E6A60", rough=0.90)
    # 瓦：哑光、压深 —— 但**不能太哑**。雨天的小瓦是一层水膜，
    # rough 0.9 时它是块黑板，rough 0.5 才有那一道顺着坡走的斜光。
    # 这是"从天上看得清屋顶"最便宜的一步：形状没变，只是给了它一个高光。
    m_tile = look.plaster("v_tile", base="#3C3C38", rough=0.52)
    # **瓦垄必须有第二档颜色。** 0.02 米的起伏在 50 米高的俯视里是半个像素，
    # 同材质怎么加都看不见 —— 屋顶就是一整块灰。让垄与垄之间差一档明度，
    # 一排房子从天上下来时才有一条条横向的亮线。（和 s0 舆图里
    # `map_tile_d` 是同一条经验，只是那次是 0.3 毫米）
    m_tile2 = look.plaster("v_tile2", base="#4A4840", rough=0.48)
    m_beam = look.wood("v_beam", dark="#241C15", light="#4A3A28",
                       rough=0.80, wet=0.55)
    m_door = look.wood("v_door", dark="#2A2119", light="#5A4530",
                       rough=0.78, wet=0.50)
    m_floor = look.stone("v_floor", base="#57534A", rough=0.86)
    m_dark = look.plaster("v_dark", base="#191512", rough=0.98)
    m_glow = look.lantern_paper("v_glow", strength=2.2)
    mi = dict(wall=0, foot=1, tile=2, beam=3, door=4, floor=5, dark=6, glow=7,
              tile2=8)
    mats = [m_wall, m_foot, m_tile, m_beam, m_door, m_floor, m_dark, m_glow,
            m_tile2]

    bm = bmesh.new()
    lights = []

    def vbox(bm_, c, half, mi_, rot=None):
        """`bm_box` 的 `size` 是**全长**，不是半径。这里一律按半尺寸写
        （w/2、d/2 更好对），所以套一层。

        这个坑一整版没被发现：直接按半尺寸传给 `bm_box`，于是石基只有 3 米宽、
        墙只有 0.13 米厚、7.6 米的进深变成 3.8 米 —— 屋顶悬在空中，
        从天上看就是几块浮着的灰板，接缝处能看见地面。
        """
        bm_box(bm_, c, (half[0] * 2.0, half[1] * 2.0, half[2] * 2.0), mi_, rot)

    def house(xa, xb, open_front, gable_a=False, gable_b=False):
        w = xb - xa
        cx = (xa + xb) * 0.5
        yf, yb = y_front, y_front - depth
        # 檐高与坡高都**一间一间地变**。全排一个高度时，十六间房的
        # 屋面会在同一条线上相接，从天上下来就是一整块 35 米长的铁皮顶；
        # 差 0.6 米，屋脊就一段一段地断开，才数得出"这是几户人家"。
        # 上一版只给了 ±0.3，从 49 米上看过去屋脊几乎还是一条直线 ——
        # 3.4 米高的房子，屋脊差 0.3 米是 1.5 个像素。这里拉到 ±0.6。
        h = 3.40 + rnd.uniform(-0.58, 0.62)
        ov = 0.58                                     # 檐口出挑
        rise = depth * (0.240 + rnd.uniform(-0.030, 0.048))
        eave = z0 + h
        ridge = eave + rise
        ym = (yf + yb) * 0.5

        # 石基：往外多出一指，房子才"坐"在地上而不是插进去
        vbox(bm, (cx, (yf + yb) * 0.5, z0 + 0.14),
               (w * 0.5 + 0.075, depth * 0.5 + 0.075, 0.145), mi["foot"])
        # 地面
        vbox(bm, (cx, ym, z0 + 0.155), (w * 0.5, depth * 0.5, 0.012), mi["floor"])

        # 侧墙：**只砌到檐口**。上一版把它砌到屋脊以上 0.42 米、还拉满
        # 整个 7.6 米进深 —— 从天上看就是一整面巨大的白板，屋顶全被它挡住。
        # 山墙高出屋顶的那一段是"马头墙"，它必须**跟着屋面一级一级退**，
        # 所以那是另一件事（见下面 gable）。
        for s in (-1.0, 1.0):
            vbox(bm, (cx + s * (w * 0.5 - 0.13), ym, z0 + (eave - z0) * 0.5),
                 (0.13, depth * 0.5, (eave - z0) * 0.5), mi["wall"])
        # 后墙
        vbox(bm, (cx, yb + 0.13, z0 + (eave - z0) * 0.5),
               (w * 0.5, 0.13, (eave - z0) * 0.5), mi["wall"])

        # 正立面：敞厅 or 门+窗
        fh = eave - z0
        if open_front:
            # 敞厅：整间卸掉门板，只留两根檐柱和一道门槛
            for s in (-1.0, 1.0):
                vbox(bm, (cx + s * (w * 0.5 - 0.16), yf - 0.16, z0 + fh * 0.5),
                       (0.16, 0.16, fh * 0.5), mi["beam"])
            # 门楣（上面那一横 + 一截白墙到檐口）
            vbox(bm, (cx, yf - 0.16, z0 + 2.62 + (fh - 2.62) * 0.5),
                   (w * 0.5, 0.14, (fh - 2.62) * 0.5), mi["wall"])
            vbox(bm, (cx, yf - 0.16, z0 + 2.62), (w * 0.5, 0.17, 0.075), mi["beam"])
            vbox(bm, (cx, yf - 0.10, z0 + 0.175), (w * 0.5 - 0.2, 0.10, 0.028),
                   mi["foot"])                      # 门槛
        else:
            vbox(bm, (cx, yf - 0.13, z0 + fh * 0.5),
                   (w * 0.5, 0.13, fh * 0.5), mi["wall"])
            # 门洞 + 半开的门扇
            #
            # **所有贴脸的东西必须画在 yf 之外。** 正墙的盒心在 yf−0.13、
            # 半厚 0.13，于是墙面占满 [yf−0.26, yf] 这一整段；而门洞板
            # 原先在 yf−0.10（半厚 0.035）、窗纸在 yf−0.155 —— 两个都落在
            # 墙体内部，被墙**整个包住**。从河上看过去，五间房子全是
            # 一面空白灰墙，只有三间敞厅有内容；从天上下来更是一排白盒子。
            # 那一版一直以为是"细节不够"，其实是细节根本没露出来。
            # 现在门洞/门框/窗纸/窗棂一律比墙面凸出 1.6~5.5 cm。
            dw, dh = min(1.05, w * 0.30), 2.12
            vbox(bm, (cx - w * 0.16, yf + 0.020, z0 + dh * 0.5),
                   (dw * 0.5, 0.035, dh * 0.5), mi["dark"])
            vbox(bm, (cx - w * 0.16, yf + 0.026, z0 + dh + 0.02),
                   (dw * 0.5 + 0.055, 0.055, 0.05), mi["door"])
            vbox(bm, (cx - w * 0.16 + dw * 0.5, yf + 0.026, z0 + dh * 0.5),
                   (0.05, 0.05, dh * 0.5), mi["door"])
            vbox(bm, (cx - w * 0.16 - dw * 0.5, yf + 0.026, z0 + dh * 0.5),
                   (0.05, 0.05, dh * 0.5), mi["door"])
            # 门扇：绕左框转开 62°，从街上看见屋里的一个斜口
            ang = math.radians(62.0)
            hx = cx - w * 0.16 - dw * 0.5
            for k in range(6):
                t = (k + 0.5) / 6.0
                px = hx + dw * t * math.cos(ang)
                py = yf + 0.026 - dw * t * math.sin(ang)
                vbox(bm, (px, py, z0 + dh * 0.5), (dw / 11.0, 0.022, dh * 0.5),
                       mi["door"], rot=(0, 0, ang))
            # 窗：木格 + 里面的窗纸（灯亮着）
            wx = cx + w * 0.22
            wz0, wz1 = 1.46, 2.28
            vbox(bm, (wx, yf + 0.004, (wz0 + wz1) * 0.5),
                   (0.60, 0.012, (wz1 - wz0) * 0.5), mi["glow"])
            for dz in (wz0, (wz0 + wz1) * 0.5, wz1):
                vbox(bm, (wx, yf + 0.030, dz), (0.64, 0.030, 0.035), mi["door"])
            for dx in (-0.60, -0.20, 0.20, 0.60):
                vbox(bm, (wx + dx, yf + 0.030, (wz0 + wz1) * 0.5),
                       (0.028, 0.030, (wz1 - wz0) * 0.5), mi["door"])

        # 露在外面的山墙端面必须有事：勒脚 + 一扇小窗。
        # 一整面 6 米见方的白粉墙在河对岸看过去就是一块幕布 ——
        # s7 起手那一帧右边缘原本就是它，把半个画面堵死了。
        for side, flag in ((xa, gable_a), (xb, gable_b)):
            if not flag:
                continue
            # 山墙的盒心在 xa+0.13 / xb−0.13、半厚 0.13，于是**外皮正好落在
            # xa / xb 上**。原先这一整组（窗纸 + 窗棂）写在 `side + inn*0.62`
            # 即墙厚内部 —— 和正立面的门一样被包死了，山墙端面永远是一块白。
            out = 1.0 if side > cx else -1.0            # 朝外的那一侧
            fx = side + out * 0.035
            vbox(bm, (side, ym, z0 + 0.28), (0.17, depth * 0.5, 0.28), mi["foot"])
            # 窗纸是亮的 —— 暮色里一排窗就是"有人住"，一块黑洞只是"塌了"
            vbox(bm, (fx, ym - 0.90, z0 + 1.95), (0.05, 0.36, 0.34), mi["glow"])
            for dz in (1.58, 2.32):
                vbox(bm, (fx + out * 0.055, ym - 0.90, z0 + 0.0 + dz),
                     (0.030, 0.40, 0.032), mi["door"])
            for dx in (-0.34, 0.0, 0.34):
                vbox(bm, (fx + out * 0.055, ym - 0.90 + dx, z0 + 1.95),
                     (0.030, 0.028, 0.40), mi["door"])

        # 屋顶：两坡。瓦垄直接用网格的横向波纹做 —— 一排小盒子在 20 米外
        # 会掉成一串蚂蚁，波纹是连续的，掠角下才有一条条亮线。
        #
        # **段数必须由垄数反算，不能写死。** 上一版 `NR = 34`，而这栋房子的
        # 波形是 `w*12` 个半周期 = 一米 6 垄、6 米房 36 垄，34 个顶点根本
        # 表示不了 36 条垄 —— 波形被采成噪声，而 `i % 2` 的配色又把**每一段**
        # 都翻一次色，于是 50 米高的俯视里那屋顶是一排 24 厘米宽的水泥分格，
        # 不是瓦。现在每垄恰好 3 段，配色按垄给。
        _nr = max(18, int(round(w * 6.0)))     # 每米 6 垄，一垄 16.7 厘米
        NR, NS = _nr * 3, 6
        for s, yedge in ((1.0, yf + ov), (-1.0, yb - ov)):
            grid = []
            for i in range(NR + 1):
                u = i / NR
                gx = xa - ov * 0.55 + (w + ov * 1.1) * u
                row = []
                for j in range(NS + 1):
                    v = j / NS
                    gy = yedge + (ym - yedge) * v
                    gz = eave + (ridge - eave) * v
                    wave = 0.011 * (0.5 + 0.5 * math.cos(u * _nr * 2.0 * math.pi))
                    gz += wave * (0.35 + 0.65 * v)
                    row.append(bm.verts.new((gx, gy, gz)))
                grid.append(row)
            for i in range(NR):
                # 垄的明暗**不能是 i%2 的等周期**。等周期 + 等宽 = 瓦楞铁皮，
                # 一眼就出戏。真实的小瓦是"四垄亮、两垄暗"这样一段一段翻的，
                # 因为瓦是一把一把铺的、新旧不齐。用一条低频正弦去拨相位，
                # 于是这段宽三垄、那段宽两垄 —— 近处看仍然是垄，远处看是瓦面。
                ti = i // 3
                _ph = 2.1 * math.sin(ti * 0.55 + xa * 1.7)
                band = mi["tile"] if (ti + int(_ph)) % 2 else mi["tile2"]
                for j in range(NS):
                    bm.faces.new((grid[i][j], grid[i][j + 1],
                                  grid[i + 1][j + 1], grid[i + 1][j])).material_index = band
        # 檐口板 + 正脊
        vbox(bm, (cx, yf + ov - 0.05, eave + 0.035),
               (w * 0.5 + ov * 0.5, 0.07, 0.045), mi["beam"])
        vbox(bm, (cx, ym, ridge + 0.055), (w * 0.5 + ov * 0.5, 0.10, 0.065),
               mi["tile"])
        # 马头墙：五段台阶，最高一级压在正脊上，两边一级一级退下来。
        # 这是水乡房子从天上、从侧前方看过去**唯一**的识别特征 ——
        # 一条平的封火墙是北方四合院，一段阶梯才是江南。
        # 每一级都必须**真的高出屋面**。上一版是硬写的一个对称阶梯
        # （eave+0.40 / eave+0.56rise / ridge+0.26），可屋面在檐口附近
        # 就已经比 eave+0.40 高了 —— 外面两级整段埋进瓦里，只剩屋脊上
        # 露出一小块白：一排房子顶上长出一排白"鳍"，不是封火墙。
        def roofz(y):
            d = abs(y - ym) / (depth * 0.5 + ov)
            return eave + rise * max(0.0, 1.0 - d)
        steps = []
        for _k in range(5):
            _ya = yf - depth * _k / 5.0
            _yb = yf - depth * (_k + 1) / 5.0
            # 0.26 → 0.40：真封火墙比屋面高 0.5~0.8 米。0.26 从侧前方看
            # 只够在屋脊上露一个小尖，一排房子顶上像插了一排白签子。
            steps.append(max(roofz(_ya), roofz(_yb)) + 0.40)
        for side, flag in ((xa + 0.13, gable_a), (xb - 0.13, gable_b)):
            if not flag:
                continue
            for k, hz in enumerate(steps):
                y0 = yf - depth * k / 5.0
                y1 = yf - depth * (k + 1) / 5.0
                yc, yh = (y0 + y1) * 0.5, (y0 - y1) * 0.5
                vbox(bm, (side, yc, z0 + (hz - z0) * 0.5),
                     (0.17, yh, (hz - z0) * 0.5), mi["wall"])
                # 压顶瓦：比墙厚一点、宽一点，从上往下看才有那条深色檐线
                vbox(bm, (side, yc, hz + 0.030),
                     (0.240, yh + 0.02, 0.030), mi["tile"])

        if open_front:
            # ---- 屋里：一张方桌、两条凳、一本摊开的账、一盏灯 ----
            zf = z0 + 0.167
            ty = ym + 1.05
            for s in (-1, 1):
                vbox(bm, (cx + s * 0.42, ty, zf + 0.39), (0.045, 0.045, 0.39),
                       mi["beam"])
            vbox(bm, (cx, ty, zf + 0.795), (0.46, 0.46, 0.032), mi["door"])
            for s in (-1, 1):
                vbox(bm, (cx + s * 0.78, ty + 0.02, zf + 0.44),
                       (0.20, 0.055, 0.02), mi["beam"])
                for t in (-1, 1):
                    vbox(bm, (cx + s * 0.78, ty + 0.02 + t * 0.16, zf + 0.21),
                           (0.028, 0.028, 0.21), mi["beam"])
            # 账本：摊开的两页，微微翘起
            for s in (-1, 1):
                vbox(bm, (cx + s * 0.115, ty - 0.10, zf + 0.840),
                       (0.112, 0.165, 0.006), mi["glow"], rot=(0, s * 0.055, 0))
            # 灯：竹架 + 纸罩（自发光），罩里再放一盏真灯
            lx, ly, lz = cx - 0.34, ty + 0.12, zf + 1.075
            for k in range(3):
                a = math.tau * k / 3.0
                vbox(bm, (lx + 0.062 * math.cos(a), ly + 0.062 * math.sin(a),
                            zf + 0.53), (0.010, 0.010, 0.53), mi["beam"])
            vbox(bm, (lx, ly, zf + 0.53), (0.075, 0.075, 0.012), mi["beam"])
            lights.append((lx, ly, lz))

    # ---- 排布：一进一进的房子，中间空出一条巷 ----
    order = []
    cur = x0
    while cur < x1 - 3.0:
        w = rnd.uniform(4.6, 6.2)
        if cur + w > x1:
            w = x1 - cur
        order.append((cur, cur + w))
        cur += w
    # 巷子：把跨过 alley 的那一间劈成两半，留出缺口
    a0, a1 = alley
    laid = []
    for (a, b) in order:
        if b <= a0 or a >= a1:
            laid.append((a, b))
            continue
        if a < a0:
            laid.append((a, a0 - 0.42))
        if b > a1:
            laid.append((a1 + 0.42, b))
    for k, (a, b) in enumerate(laid):
        # 紧挨巷口的两间必须是敞厅 —— 巷子两侧各一间，从巷里看进去
        near_alley = (abs(b - a0) < 0.6 or abs(a - a1) < 0.6)
        # 河街上再挑一间敞着（正对埠头那一侧），其余是门加窗
        open_front = near_alley or (k == len(laid) - 2)
        # 马头墙必须**每一户都有**。它不只是江南的记号，它是这排房子的
        # 分节线：没有它，相邻两间的屋面等高相接，整排读成一栋长房。
        house(a, b, open_front, gable_a=True,
              gable_b=(k == len(laid) - 1 or abs(b - a0) < 0.6))

    # ---- 第二排：隔着一条后巷，再一进房子 ----------------------------
    # 「一个村子」的直接证据不是屋顶，是**两排之间那条巷子**。
    # 一排房子从天上看下去永远只是一道墙；两排才有厚度、有背街、有纵深，
    # 才像有人真的住在里面。而这一镜的全部内容就是"从天上看下来"。
    #
    # 加这一排不需要动 house()：它读的 y_front / depth 是**闭包变量**，
    # 在这里重新绑定一次，同一个函数、同一套瓦垄就再长出一排。
    # 只是必须记着在下面把它改回去 —— v_street / v_alley 还在用原值。
    _yf0 = y_front
    # 第二排整体往里收半间：两排的缝对不齐，村子才不是"印"出来的。
    # 但只能收**两端**，不能每一间都往里收 —— 一间一间地缩，房子之间就
    # 凭空多出 1.3 米的缝，从天上下来看到的是一排各自独立的棚子。
    # 所以第二排自己重新排一遍：连续、无缝，和第一排节奏不同。
    y_front = _yf0 - depth - 2.60          # 后巷 2.6 米，比沿河街窄一半
    order2, cur = [], x0 + 0.85
    while cur < x1 - 3.6:
        w = rnd.uniform(4.3, 5.8)
        if cur + w > x1 - 0.55:
            w = x1 - 0.55 - cur
        order2.append((cur, cur + w))
        cur += w
    laid2 = []
    for (a, b) in order2:
        if b <= a0 or a >= a1:
            laid2.append((a, b))
            continue
        if a < a0:
            laid2.append((a, a0 - 0.38))
        if b > a1:
            laid2.append((a1 + 0.38, b))
    for k, (a, b) in enumerate(laid2):
        house(a, b, False, gable_a=True,
              gable_b=(k == len(laid2) - 1 or abs(b - a0) < 0.6))
    y_front = _yf0

    bm_finish(bm, "village", mats, smooth=False)
    # 沿河石板街：从房子的石基一直铺到水线。没有这条街，屋顶和河之间
    # 就只有一条黑泥带 —— 从天上下来时，整排房子看起来像直接浮在水上。
    bm = bmesh.new()
    vbox(bm, ((x0 + x1) * 0.5, (y_front - 0.10 + 4.05) * 0.5, z0 + 0.024),
           ((x1 - x0) * 0.5 + 0.9, (4.05 - y_front + 0.10) * 0.5, 0.024), 0)
    bm_finish(bm, "v_street", [m_foot], smooth=False)
    # 巷子地面：一条石板，从街面一直铺到第二排的门口 —— 巷子要有地，不能是草。
    # 加第二排之前它只铺一进屋的深度，于是从天上下来时巷子尽头是一段黑泥。
    bm = bmesh.new()
    _ay0, _ay1 = y_front - 0.10, y_front - depth - 2.50
    vbox(bm, ((a0 + a1) * 0.5, (_ay0 + _ay1) * 0.5, z0 + 0.008),
         ((a1 - a0) * 0.5, (_ay0 - _ay1) * 0.5, 0.008), 0)
    bm_finish(bm, "v_alley", [m_floor], smooth=False)

    # 街灯：三根木杆挑一盏纸灯，位置在房子这一侧、灯挑到街心。
    #
    # 为什么非加不可：从 49 米高看下去，一条 2.5 米的街只是一条浅色带子，
    # 和空地在画面上是同一个东西。三颗暖点沿街排开，这条带子才读成"街"，
    # 整排房子才读成"有人住的村子" —— 而且它们顺着透视往里收
    # （越远越密越暗），一间一排的纵深自己就出来了。
    # s7 里它们同时在画面左边缘远处，正好给 24 秒的走位一个尺度参照。
    m_glow_p = mat("v_street_paper", "#F4C68A", rough=0.82, emit=1.45)
    m_rod = mat("v_street_rod", "#241C15", rough=0.74)
    out = []
    for i, sx in enumerate((-38.2, -27.6, -19.1)):
        py0, py1 = 1.72, 2.24                      # 杆贴墙，臂挑到街心
        cyl("v_street_post_%d" % i, (sx, py0, z0 + 1.34), 0.042, 2.68, m_rod,
            verts=6)
        cyl("v_street_arm_%d" % i, (sx, (py0 + py1) * 0.5, z0 + 2.66), 0.026,
            py1 - py0 + 0.10, m_rod, verts=6, rot=(math.radians(90), 0, 0))
        _ob, _lp = paper_lantern("v_street_lamp_%d" % i,
                                 (sx, py1, z0 + 2.40), r=0.100, h=0.235,
                                 energy=17.0, m_paper=m_glow_p,
                                 m_ring=mat("v_street_ring", "#201810", rough=0.86))
        out.append(_ob)

    # 真灯：只给敞厅里的两盏。多一盏就是多一份阴影计算，
    # 而这三间屋子的灯在画面上只值一个暖点。
    for i, p in enumerate(lights):
        if p is None:
            continue
        ob, lp = paper_lantern("v_lamp_%d" % i, p, r=0.072, h=0.165,
                               energy=13.0,
                               m_paper=mat("v_lamp_paper", "#F2C68C", rough=0.82,
                                           emit=1.35),
                               m_ring=mat("v_lamp_ring", "#22190F", rough=0.88))
        out.append(ob)
    return out


def shore_trees(z0=0.150, y_back=-20.4, seed=41):
    """村后的树。**只在 s8 用**（s7 的机位在河上，永远看不到屋后）。

    它们决定两件事，都不是"装饰"：
      ① **村子背面得有东西**。两排房子后面直接是一片空泥，从天上看下去
         整个村子就像摆在桌面上的一个围墙模型 —— 加五六个树冠，边界就断了。
      ② **尺度**。树 6~7 米，读到它就知道那排房子是两层楼、街是两米半，
         否则一切都没有参照，只有"大"和"小"。
    水乡岸后是樟树、乌桕、垂柳：树冠**宽而不高**，所以是压扁的球堆，
    不是一棵圣诞树。轮廓靠顶点抖动，不靠细分 —— 50 米外没人看得见叶子。
    """
    rnd = random.Random(seed)
    m_bark = look.wood("v_bark", dark="#241C14", light="#3A2C1E", rough=0.88,
                       wet=0.6)
    m_a = look.plaster("v_leaf_a", base="#222A1E", rough=0.94)
    m_b = look.plaster("v_leaf_b", base="#2D3626", rough=0.92)
    bm = bmesh.new()
    # **成丛，不成行**。八棵等距分立的树读成八朵云；水乡岸后是一片片的
    # 树影，所以按"丛"摆，同一丛里两三棵互相压着，轮廓连成一条。
    #
    # 但"丛"的间距必须小于冠幅才会连成一条。上一版丛距 9~10 米、冠幅才 5 米，
    # 于是在 50 米外的俯视里是**三朵互不相干的大圆盘**（配上压扁的球体，
    # 像三片乌云浮在岸上）。这里改成 4.5 米一丛、丛内 3~4 棵。
    clumps = []
    _cx = -48.0
    while _cx < -12.0:
        clumps.append((_cx, y_back + rnd.uniform(-2.6, 1.2)))
        _cx += rnd.uniform(3.9, 5.4)
    def _tree(bm, tx, ty, rnd):
        h = rnd.uniform(5.4, 7.8)
        bm_box(bm, (tx, ty, z0 + h * 0.20), (0.30, 0.30, h * 0.40), 0)
        nb = 6 if h < 6.6 else 7
        for k in range(nb):
            a = math.tau * k / nb + rnd.uniform(-0.6, 0.6)
            rr = rnd.uniform(1.05, 1.80)
            cx = tx + math.cos(a) * rnd.uniform(0.30, 1.15)
            cy = ty + math.sin(a) * rnd.uniform(0.30, 1.15)
            cz = z0 + h * rnd.uniform(0.46, 0.94)
            n0 = len(bm.faces)
            try:
                ret = bmesh.ops.create_icosphere(bm, subdivisions=2, radius=rr)
            except TypeError:
                ret = bmesh.ops.create_icosphere(bm, subdivisions=2,
                                                diameter=rr * 2.0)
            vs = ret["verts"]
            for v in vs:                            # 顶点抖动：轮廓不能是圆
                v.co *= rnd.uniform(0.72, 1.30)
            M = (Matrix.Translation((cx, cy, cz))
                 @ Matrix.Rotation(rnd.uniform(0, 6.2832), 4, "Z")
                 @ Matrix.Diagonal((1.26, 1.10, 0.70, 1.0)))
            bmesh.ops.transform(bm, matrix=M, verts=vs)
            bm.faces.ensure_lookup_table()
            band = 1 if (k % 2) else 2
            for f in bm.faces[n0:]:
                f.material_index = band

    for (tx, ty) in clumps:
        for k in range(3 if rnd.random() < 0.6 else 4):
            _tree(bm, tx + rnd.uniform(-1.6, 1.6), ty + rnd.uniform(-2.2, 2.2),
                  rnd)
    bm_finish(bm, "v_trees", [m_bark, m_a, m_b], smooth=True)


# =====================================================================
#  世界的"地理"：田、路、远山
# =====================================================================
#  用户的原话：「我们要构建的就是这些环境空间……不要另外起一套类似于地图
#  这样拼接进去的内容。」所以这些必须**长在同一个岸上、同一套坐标里**，
#  而不是另做一块地。
#
#  判据只有一条：**两百米高空那一帧有没有地理**。
#  一排房子 + 一片空泥 = 模型；一排房子 + 田格 + 路 + 树 + 远山 = 一个地方。
def world_fields(x0=-150.0, x1=120.0, y0=-190.0, y1=-28.0, z=0.150, seed=47):
    """水田。真实尺度：一丘 12 × 9 米，埂 0.9 米宽。

    从两百米看，0.9 米的埂是亚像素 —— 所以"格子"靠**每丘的湿 / 半湿 / 干**
    三种反射率读出来，不靠埂的几何。近处（s8 降到三四十米）才轮到埂。
    """
    rnd = random.Random(seed)
    m_wet = mat("fld_wet", "#2E3A34", rough=0.12)      # 积水：镜面
    m_half = mat("fld_half", "#3A4034", rough=0.50)
    m_dry = mat("fld_dry", "#565040", rough=0.82)
    m_stub = mat("fld_stub", "#484331", rough=0.86)     # 收过一茬
    m_bund = mat("fld_bund", "#2B2820", rough=0.88)
    mats = [m_wet, m_half, m_dry, m_stub, m_bund]
    bm = bmesh.new()

    y = y0
    while y < y1:
        h = rnd.uniform(7.0, 11.5)
        x = x0
        while x < x1:
            w = rnd.uniform(8.0, 18.0)
            mi = rnd.choices([0, 1, 2, 3], weights=[0.42, 0.28, 0.16, 0.14])[0]
            # 田面：压平的一片，比岸低 4 cm（水往田里走）
            # 每丘歪 2.5° —— 一格格完全对齐的方块读成"地砖"，不是田
            _rz = rnd.uniform(-0.044, 0.044)
            bm_box(bm, (x + w * 0.5, y + h * 0.5, z + 0.022),
                   (w, h, 0.030), mi, rot=(0, 0, _rz))
            # 埂：沿两条边，宽 0.9、高 0.13
            bm_box(bm, (x + w * 0.5, y + h + 0.25, z + 0.015),
                   (w + 0.5, 0.5, 0.26), 4)
            bm_box(bm, (x + w + 0.25, y + h * 0.5, z + 0.015),
                   (0.5, h, 0.26), 4)
            x += w + rnd.uniform(1.2, 5.0)          # 留出小路与渠
        y += h + rnd.uniform(1.4, 3.6)
    bm_finish(bm, "fields", mats)


def world_lane(pts, w=2.4, z=0.150):
    """驿道。一条 2.4 米宽的硬土路，沿折线铺，比岸高 1.5 cm。
    它在地图上是一条线，在街面上是"人走出来的那条道"。"""
    m = mat("lane_dirt", "#4A4335", rough=0.92)
    bm = bmesh.new()
    n = len(pts)
    for i in range(n - 1):
        (xa, ya), (xb, yb) = pts[i], pts[i + 1]
        dx, dy = xb - xa, yb - ya
        L = math.hypot(dx, dy)
        if L < 1e-3:
            continue
        ang = math.atan2(dy, dx)
        bm_box(bm, ((xa + xb) * 0.5, (ya + yb) * 0.5, z + 0.008),
               (L + w * 0.9, w, 0.05), 0, rot=(0, 0, ang))
    bm_finish(bm, "lane", [m])


def world_hills(z=0.150):
    """远山。有它，两百米高空那一帧才有地平线；没有，田到边缘就断了。"""
    m_h1 = mat("hill_near", "#3B4038", rough=0.95)
    m_h2 = mat("hill_far", "#4A5148", rough=0.96)
    ridge("hill_far", -190.0, 20.0, m_h2, width=900.0, seed=5,
          depth=1.8, base_z=-6.0, n=320)
    ridge("hill_near", -125.0, 12.0, m_h1, width=760.0, seed=9,
          depth=1.4, base_z=-6.0, n=280)


# =====================================================================
#  村口（水口）：桥、土地庙、风水林 —— 以及田寮
# =====================================================================
#  查到的规矩（见 assets/WORLD.md 的引文）：
#   - 江南是**列状水路村落**：房子沿水路排成线，建在圩岸微高地上，
#     不是围着一个广场的团块村。
#   - 宅到田 **0.5–3 里**（南方更短），当日往返；超出这个距离才会另起一村。
#   - 一户的田**分散在村周不同方向**（买卖与分家"肥瘦搭配"），所以田块
#     是一片片的拼布，不是围着某一家的一圈。
#   - 村口的"水口"要有关锁：**桥、土地庙（社庙）、风水林、埠头**。
#     "水口间有大桥、林木、佛寺等"（《堪舆完孝录》一路的说法）。


def shrine(name, at, rz=0.0, s=1.0):
    """土地庙（社庙）。一间门洞，一片瓦顶。

    转台抓的三处硬伤：
      ① 屋顶装反 —— 脊成了谷底（1.58）、檐口翘到 1.92，比墙顶还高 34 厘米；
      ② 没有山墙，V 形两侧各一个三角洞；
      ③ 门洞是一块贴在墙外的黑板，没有门腔。
    """
    m_wall = look.plaster_ext(name + "_wall", base="#D8D2C2", grime=0.60,
                              streaks=0.46, damp=0.48)
    m_tile = look.plain(name + "_tile", "#2C302E", rough=0.54, spec=0.26)
    m_dark = look.plain(name + "_dark", "#100D0A", rough=0.98)
    m_stone = look.stone_ext(name + "_stone", base="#6C685C", damp=0.44)
    m_beam = look.wood(name + "_beam", dark="#241A10", light="#4A3620",
                       rough=0.80, grain=12.0, bump=0.4)
    mats = [m_wall, m_tile, m_dark, m_stone, m_beam]
    bm = bmesh.new()
    w, d, h = 1.35 * s, 1.05 * s, 1.25 * s          # h = 墙高
    z0 = 0.150
    base_top = z0 + 0.18
    # 石基 + 墙
    bm_box(bm, (0, 0, z0 + 0.09), (w + 0.34, d + 0.34, 0.18), 3)
    bm_box(bm, (0, 0, base_top + h * 0.5), (w, d, h), 0)
    # 门：在墙上真开一个洞（用两段墙夹出门洞），再退 12 厘米做黑腔
    dw, dh = 0.52 * s, 0.86 * s
    for sx in (-1, 1):
        seg = (w - dw) * 0.5
        bm_box(bm, (sx * (dw * 0.5 + seg * 0.5), d * 0.5 - 0.03,
                    base_top + h * 0.5), (seg, 0.09, h), 0)
    bm_box(bm, (0, d * 0.5 - 0.03, base_top + h - (h - dh) * 0.5),
           (dw, 0.09, h - dh), 0)
    bm_box(bm, (0, d * 0.5 - 0.13, base_top + dh * 0.5), (dw - 0.02, 0.06, dh),
           2)                                            # 内退的黑腔
    bm_box(bm, (0, d * 0.5 + 0.01, base_top + dh + 0.05), (dw + 0.16, 0.08, 0.10),
           4)                                            # 门楣
    # 屋顶：**坡向取负**，檐口落到墙顶
    rise = 0.34 * s
    ov = 0.26
    eave_z = base_top + h
    for sgn in (1, -1):
        L = math.hypot(d * 0.5 + ov, rise)
        ang = math.atan2(rise, d * 0.5 + ov)
        bm_box(bm, (0, sgn * (d * 0.25 + ov * 0.5), eave_z + rise * 0.5),
               (w + 0.52, L, 0.07), 1, rot=(-ang * sgn, 0, 0))
    bm_box(bm, (0, 0, eave_z + rise + 0.04), (w + 0.60, 0.14, 0.12), 1)
    # 山墙：两个三角，把 V 两侧的洞堵上
    for sx in (-1, 1):
        x0_, x1_ = sx * (w * 0.5 - 0.05), sx * (w * 0.5 + 0.02)
        A0 = bm.verts.new((x0_, -d * 0.5, eave_z - 0.02))
        B0 = bm.verts.new((x0_, d * 0.5, eave_z - 0.02))
        C0 = bm.verts.new((x0_, 0.0, eave_z + rise - 0.03))
        A1 = bm.verts.new((x1_, -d * 0.5, eave_z - 0.02))
        B1 = bm.verts.new((x1_, d * 0.5, eave_z - 0.02))
        C1 = bm.verts.new((x1_, 0.0, eave_z + rise - 0.03))
        for _f in ((A0, B0, C0), (A1, C1, B1),
                   (A0, C0, C1, A1), (C0, B0, B1, C1), (A0, A1, B1, B0)):
            try:
                _fc = bm.faces.new(_f)
                _fc.material_index = 0
            except ValueError:
                pass
    ob = bm_finish(bm, name, mats)
    ob.location = at
    ob.rotation_euler = (0, 0, rz)
    return ob


def grove(name, at, n=5, seed=7, rr=(3.0, 5.6)):
    """风水林。村口那一丛老树 —— 树冠比屋脊高，是"到村了"的第一个信号。"""
    rnd = random.Random(seed)
    m = mat(name + "_wood", "#283024", rough=0.95)
    bm = bmesh.new()
    for _ in range(n):
        tx = at[0] + rnd.uniform(-7.0, 7.0)
        ty = at[1] + rnd.uniform(-6.0, 6.0)
        r = rnd.uniform(*rr)
        bm_box(bm, (tx, ty, 0.150 + r * 0.45), (0.55, 0.55, r * 0.9), 0)
        bm_ball(bm, (tx, ty, 0.150 + r * 1.10),
                (r * 1.15, r * 1.00, r * 0.72), 0, seg=10, ring=7)
    ob = bm_finish(bm, name, [m])
    return ob


def creek(x0=-7.0, x1=-1.0, y_end=-26.0, z=0.152):
    """一条从河上岔进来的小溪（河汊）。水口就是这条汊子出河的地方。

    **它给桥一个理由。** 平白在岸边立一座拱桥，是布景；有汊、有桥、有庙、
    有林，四件凑齐才是"水口"——那是村子的门。
    """
    m_w = mat("creek_water", "#37423E", rough=0.10)
    m_b = mat("creek_bank", "#27241D", rough=0.93)
    bm = bmesh.new()
    y1 = bank_edge((x0 + x1) * 0.5) + 0.6
    L = y1 - y_end
    bm_box(bm, ((x0 + x1) * 0.5, (y1 + y_end) * 0.5, z + 0.004),
           (x1 - x0, L, 0.008), 0)
    bm_box(bm, ((x0 + x1) * 0.5, (y1 + y_end) * 0.5, z - 0.004),
           (x1 - x0 + 0.9, L, 0.008), 1)
    bm_finish(bm, "creek", [m_w, m_b])


def arch_bridge(name, cx, cy, span=6.0, width=2.0, rise=1.1, z0=0.150):
    """单孔石拱桥。**逐块砌**：21 块拱石沿椭圆排一圈，每块按切线转一次。

    转台抓的两处硬伤：
      ① 转角用了圆的公式（π/2 − t），在 3×1 的扁椭圆上肩部真切线是 33.7°、
         代码给 45°，每块偏 11° —— 拱腹出现 5–8 厘米的楔形缝和锯齿；
      ② rise 2.0 / span 6.0：桥面两端近 50°，那面"桥面"其实是一道立墙。
    改法：转角取椭圆真切线 atan2(rz·cos t, rx·sin t)；起拱降到 1.1；
    拱石做径向楔形（内弧窄、外弧宽）；栏板 0.78 并加压顶；两端加引道。
    """
    m_stone = look.plain(name + "_stone", "#7A756A", rough=0.86, spec=0.16)
    m_deck = look.plain(name + "_deck", "#6B675D", rough=0.90, spec=0.14)
    m_rail = look.plain(name + "_rail", "#726E64", rough=0.84, spec=0.18)
    bm = bmesh.new()
    rx, rz, n = span * 0.5, rise, 21
    # 拱石：块长沿切线、厚沿半径，内窄外宽（楔形）
    seg_len = math.pi * (rx + rz) * 0.5 / n * 1.02
    for i in range(n):
        t = math.pi * i / (n - 1)
        px = cx - rx * math.cos(t)
        pz = z0 + rz * math.sin(t)
        th = math.atan2(rz * math.cos(t), rx * math.sin(t))
        bm_box(bm, (px, cy, pz), (seg_len, width, 0.36), 0, rot=(0.0, -th, 0.0))
    # 桥面：跟着拱背走，出挑当檐口
    for i in range(n - 1):
        t0 = math.pi * i / (n - 1)
        t1 = math.pi * (i + 1) / (n - 1)
        x0, z_0 = cx - rx * math.cos(t0), z0 + rz * math.sin(t0) + 0.22
        x1, z_1 = cx - rx * math.cos(t1), z0 + rz * math.sin(t1) + 0.22
        mx, mz = (x0 + x1) * 0.5, (z_0 + z_1) * 0.5
        seg = math.hypot(x1 - x0, z_1 - z_0)
        ang = math.atan2(z_1 - z_0, x1 - x0)
        bm_box(bm, (mx, cy, mz), (seg * 1.10, width + 0.34, 0.16), 1,
               rot=(0.0, -ang, 0.0))
        # 栏板：**竖着的，不跟着桥面斜。** 上一版把栏板也绕 Y 转了 −ang，
        # 于是它跟着坡面躺下去，侧视里只剩一排小齿。栏板是竖直墙，只有
        # 沿桥方向要分段。
        for sgn in (1, -1):
            bm_box(bm, (mx, cy + sgn * (width * 0.5 + 0.11), mz + 0.39),
                   (seg * 1.06, 0.14, 0.78), 2)
            bm_box(bm, (mx, cy + sgn * (width * 0.5 + 0.11), mz + 0.82),
                   (seg * 1.06, 0.20, 0.09), 2)
    # 桥台
    for sgn in (-1, 1):
        bm_box(bm, (cx + sgn * (rx + 0.45), cy, z0 + 0.22),
               (1.10, width + 0.44, 0.44), 0)
        bm_box(bm, (cx + sgn * (rx + 0.45), cy, z0 + 0.47),
               (1.24, width + 0.54, 0.10), 1)
    # 引道：两端各 2.4 米，坡度 ≤ 15°
    for sgn in (-1, 1):
        bm_box(bm, (cx + sgn * (rx + 1.62), cy, z0 + 0.10),
               (2.40, width + 0.20, 0.20), 1)
    bm_finish(bm, name, [m_stone, m_deck, m_rail])


def douli(name, at, rz=0.0, r=0.26, h=0.13, tilt=9.0):
    """斗笠。**这一步是"人"和"器材"的分界。**

    五米外看一个跪着的光头老人，读出来的是一尊像；扣一顶斗笠，立刻变成
    雨里还没收摊的艄公。判据不在细节 —— 那顶圆锥的轮廓本身就是身份。
    竹篾本色（不刷白）、檐口压一圈深色边（不然雨天里是一块发灰的圆板）。
    """
    m_straw = mat(name + "_straw", "#9A8552", rough=0.88)
    m_edge = mat(name + "_edge", "#4A3E28", rough=0.92)
    bm = bmesh.new()
    # 锥面：12 圈，檐口最宽，顶尖收成一点
    seg, rings = 28, 4
    rows = []
    for i in range(rings + 1):
        f = i / rings
        rr = r * (1.0 - f)
        zz = h * f
        rows.append([bm.verts.new((rr * math.cos(2 * math.pi * k / seg),
                                    rr * math.sin(2 * math.pi * k / seg),
                                    zz)) for k in range(seg)])
    for i in range(rings):
        A, B = rows[i], rows[i + 1]
        for k in range(seg):
            bm.faces.new((A[k], A[(k + 1) % seg], B[(k + 1) % seg], B[k]))
    # 檐口那一圈深色边：把锥面外围再撑出 1.5 cm
    for k in range(seg):
        a0 = 2 * math.pi * k / seg
        a1 = 2 * math.pi * (k + 1) / seg
        v0 = bm.verts.new((r * math.cos(a0), r * math.sin(a0), 0.0))
        v1 = bm.verts.new((r * math.cos(a1), r * math.sin(a1), 0.0))
        w0 = bm.verts.new(((r + 0.018) * math.cos(a0),
                           (r + 0.018) * math.sin(a0), -0.012))
        w1 = bm.verts.new(((r + 0.018) * math.cos(a1),
                           (r + 0.018) * math.sin(a1), -0.012))
        f = bm.faces.new((v0, v1, w1, w0))
        f.material_index = 1
    ob = bm_finish(bm, name, [m_straw, m_edge])
    ob.location = at
    ob.rotation_euler = (math.radians(tilt), 0.0, rz)
    return ob


def ancestral_hall(name, cx, cy, z0=0.150, seed=3):
    """祠堂。三间两进，屋脊比民居高出一截。

    **它是村子唯一的"公共建筑"**：民居檐高 2.9–3.3 乱跳，祠堂 4.15 + 更陡的
    坡 —— 一个村子在天上看下去，得有一处"这里是中心"的体量。

    转台四视图抓出的五处硬伤，全部按尺寸改：
      ① 屋面坡向反了 → 檐口翻到 7.72、墙顶 4.66 之上，整片屋顶悬空三米；
      ② 六扇门埋在墙里（墙前脸 4.90，门在 4.53）；
      ③ 檐柱顶 3.61、檐口 4.66 —— 差 1.05 米，柱子够不到屋顶；
      ④ 石阶离台基 1.44 米且悬空 7/17/27 厘米；
      ⑤ 台基与墙不同心（墙 y=+0.4、台基 y=0）。
    """
    rnd = random.Random(seed)
    m_wall = look.plaster_ext(name + "_wall", base="#E0DCCE", grime=0.45,
                              streaks=0.34, damp=0.40)
    m_tile = look.roof_tile(name + "_tile", base="#2C302E", moss=0.30)
    m_beam = look.wood(name + "_beam", dark="#221910", light="#4C3720",
                       rough=0.74, grain=18.0, bump=0.5)
    m_door = look.wood(name + "_door", dark="#2A1D12", light="#523A22",
                       rough=0.70, grain=10.0, bump=0.6)
    m_stone = look.stone_ext(name + "_stone", base="#6C685C", damp=0.42)
    m_glow = look.lantern_paper(name + "_glow", strength=2.0)
    mats = [m_wall, m_tile, m_beam, m_door, m_stone, m_glow]
    MI = {"wall": 0, "tile": 1, "beam": 2, "door": 3, "stone": 4, "glow": 5}
    bm = bmesh.new()
    w, d, h = 11.0, 9.0, 4.15
    yc = 0.40                                     # 墙体中心：+0.4（与台基同心）
    base_top = z0 + 0.36                          # 台基顶 0.51
    # 台基：与墙同心
    bm_box(bm, (0, yc, z0 + 0.18), (w + 0.7, d + 0.7, 0.36), MI["stone"])
    # 墙
    bm_box(bm, (0, yc, base_top + h * 0.5), (w, d, h), MI["wall"])
    # 前檐廊：柱高 4.15（顶到檐口），位置 y=5.10
    for px in (-w * 0.40, -w * 0.13, w * 0.13, w * 0.40):
        bm_box(bm, (px, 5.10, base_top + h * 0.5), (0.26, 0.26, h), MI["beam"])
    bm_box(bm, (0, 5.10, base_top + h + 0.12), (w - 1.6, 0.28, 0.24), MI["beam"])
    # 六扇门：贴在墙前脸（4.90）外面 3.5 厘米
    door_y = yc + d * 0.5 + 0.035
    for k in range(6):
        bm_box(bm, (-2.8 + k * 1.12, door_y, base_top + 1.42),
               (0.98, 0.07, 2.84), MI["door"])
    bm_box(bm, (0, door_y + 0.02, base_top + 2.96), (7.2, 0.10, 0.26), MI["beam"])
    bm_box(bm, (0, door_y + 0.02, base_top + 2.66), (6.6, 0.05, 0.30), MI["glow"])
    # 屋顶：坡向修正（−ang），檐口落在墙顶 4.66、脊到 7.72
    rise = d * 0.34
    ov = 0.85
    eave_z = base_top + h                          # 4.66
    for sgn in (1, -1):
        L = math.hypot(d * 0.5 + ov, rise)
        ang = math.atan2(rise, d * 0.5 + ov)
        cy_ = yc + sgn * (d * 0.25 + ov * 0.5)
        cz_ = eave_z + rise * 0.5
        bm_box(bm, (0, cy_, cz_), (w + ov * 2.0, L, 0.10), MI["tile"],
               rot=(-ang * sgn, 0, 0))
        for i in range(int(w / 0.42)):             # 椽
            px = -w * 0.5 + 0.21 + i * 0.42
            bm_box(bm, (px, yc + sgn * (d * 0.5 + ov * 0.42), eave_z - 0.07),
                   (0.09, ov * 0.9, 0.09), MI["beam"], rot=(-ang * sgn, 0, 0))
    bm_box(bm, (0, yc, eave_z + rise + 0.05), (w + 1.2, 0.30, 0.24), MI["tile"])
    for sgn in (-1, 1):                            # 脊端起翘
        bm_box(bm, (sgn * (w * 0.5 + 0.58), yc, eave_z + rise + 0.20),
               (0.48, 0.26, 0.32), MI["tile"], rot=(0, sgn * 0.5, 0))
    for sx in (-1, 1):                             # 山墙三角
        x0_, x1_ = sx * (w * 0.5 - 0.09), sx * (w * 0.5 + 0.02)
        A0 = bm.verts.new((x0_, yc - d * 0.5, eave_z - 0.03))
        B0 = bm.verts.new((x0_, yc + d * 0.5, eave_z - 0.03))
        C0 = bm.verts.new((x0_, yc, eave_z + rise - 0.05))
        A1 = bm.verts.new((x1_, yc - d * 0.5, eave_z - 0.03))
        B1 = bm.verts.new((x1_, yc + d * 0.5, eave_z - 0.03))
        C1 = bm.verts.new((x1_, yc, eave_z + rise - 0.05))
        for _f in ((A0, B0, C0), (A1, C1, B1),
                   (A0, C0, C1, A1), (C0, B0, B1, C1), (A0, A1, B1, B0)):
            try:
                _fc = bm.faces.new(_f)
                _fc.material_index = MI["wall"]
            except ValueError:
                pass
    # 石阶：从台基前缘 4.85 起，三级，每级落到地面
    step_front = yc + (d + 0.7) * 0.5             # 4.85
    for k in range(3):
        sy = step_front + 0.22 + k * 0.44
        top = base_top - 0.10 * k
        bm_box(bm, (0, sy, (0.13 + top) * 0.5), (w * 0.46, 0.44, top - 0.13),
               MI["stone"])
    ob = bm_finish(bm, name, mats)
    ob.location = (cx, cy, 0.0)
    return ob


def far_bank(y0=8.0, seed=53):
    """河对岸：芦苇滩 + 一排远树。

    有了它，看向对岸才是"水到对岸"而不是"水到天边" —— 空间才有宽度。
    判据：从 s7 的水面高度看过去，对岸压在视平线**下面一点点**；
    高过视平线就成墙，看不见就成海。
    """
    rnd = random.Random(seed)
    m_mud = mat("far_mud", "#2E2E26", rough=0.92)
    m_reed = mat("far_reed", "#454732", rough=0.90)
    bm = bmesh.new()
    bm_box(bm, (0.0, y0 + 22.0, 0.05), (560.0, 44.0, 0.12), 0)
    for _ in range(1100):
        px = rnd.uniform(-270.0, 270.0)
        py = y0 + rnd.uniform(-1.0, 13.0)
        hh = rnd.uniform(0.8, 1.9)
        bm_box(bm, (px, py, 0.05 + hh * 0.5), (0.05, 0.05, hh), 1)
    bm_finish(bm, "far_bank", [m_mud, m_reed])

    m_tree = mat("far_tree", "#2A3028", rough=0.95)
    bm2 = bmesh.new()
    for _ in range(150):
        px = rnd.uniform(-270.0, 270.0)
        py = y0 + rnd.uniform(15.0, 32.0)
        rr = rnd.uniform(2.6, 5.2)
        bm_ball(bm2, (px, py, rr * 0.85 + 0.1),
                (rr * 1.25, rr * 1.05, rr * 0.78), 0, seg=8, ring=6)
    bm_finish(bm2, "far_trees", [m_tree])


# =====================================================================
#  田间散居：农舍
# =====================================================================
#  用户的原话：「古代因为交通不方便，都是住在田间地头，行动范围不会超过
#  一公里，因为距离也是成本，所以形成了房屋。」
#
#  所以房子**不能只沿河排成一条街**。真实的江南村落是"簇"：
#  一间正屋、一个晒场、一个草垛、两棵树，贴着通往自己那几丘田的小路，
#  彼此相隔几十米到两百米。从两百米高空看，它们是田格里的一个个小点 ——
#  这才是"地图"该有的密度。
#
#  判据：**房子必须贴着路**。没有路连接的孤立房子是布景；
#  有路、有场、有垛，才有人在这里过日子。


def hut(name, at, w=5.0, d=6.6, h=3.0, rz=0.0, seed=0, shed=False):
    """一间农舍：石基 + 白墙 + 两坡瓦顶 + 门 + 一扇亮窗。

    比 `shore_village` 小一号、也简一号：临河的街屋是"店面"，进深大、有敞厅；
    田里的农舍只放得下三间，墙更矮、屋顶更陡（排水），门口就是场。
    """
    rnd = random.Random(seed)
    m_wall = mat(name + "_wall", "#8C8779", rough=0.93)
    m_tile = mat(name + "_tile", "#3A3A35", rough=0.56)
    m_tile2 = mat(name + "_tile2", "#47453E", rough=0.52)
    m_wood = mat(name + "_wood", "#2A2118", rough=0.82)
    m_dark = mat(name + "_dark", "#17140F", rough=0.96)
    m_glow = look.lantern_paper(name + "_glow", strength=1.9)
    m_floor = mat(name + "_yard", "#5A5345", rough=0.90)
    mats = [m_wall, m_tile, m_tile2, m_wood, m_dark, m_glow, m_floor]
    bm = bmesh.new()
    z0 = 0.150
    # 石基：往外多出一指，房子才"坐"在地上
    bm_box(bm, (0, 0, z0 + 0.10), (w + 0.34, d + 0.34, 0.20), 0)
    # 墙
    bm_box(bm, (0, 0, z0 + 0.20 + h * 0.5), (w, d, h), 0)
    # 门（朝 +y）：一块深色，比墙凹进 3 cm
    bm_box(bm, (0, d * 0.5 - 0.045, z0 + 0.20 + 0.95),
           (1.05, 0.16, 1.90), 3)
    # 一扇亮窗（夜里的那点人烟）
    wx = w * 0.30 if rnd.random() < 0.5 else -w * 0.30
    bm_box(bm, (wx, d * 0.5 - 0.030, z0 + 0.20 + 1.45),
           (0.72, 0.12, 0.62), 5)
    # 两坡顶：脊线沿 x，两侧各一片斜板，出挑 0.42
    ov, rise = 0.42, d * 0.27
    eave_z = z0 + 0.20 + h
    # **屋面板的倾角是负的。** 转台四视图一眼就看出来：原来给 +ang，
    # 两片板呈 V 形、还悬在墙顶上方；坡度方向反了，屋顶就变成了槽。
    # 每片板的低端（檐口）在 sgn*y，高端（屋脊）在 y=0，所以绕 X 转 −ang。
    for sgn in (1, -1):
        L = math.hypot(d * 0.5 + ov, rise)
        ang = math.atan2(rise, d * 0.5 + ov)
        cy = sgn * (d * 0.25 + ov * 0.5)
        cz = eave_z + rise * 0.5
        bm_box(bm, (0, cy, cz), (w + ov * 2.0, L, 0.10),
               rnd.choice([1, 2]), rot=(-ang * sgn, 0, 0))
    # 山墙：**必须是三角形，不能是方块。** 方块的两个上角会从屋面里戳出来
    # （转台上就是两片白鳍）。按屋面的真实坡度砌两块三角墙。
    for sx in (-1, 1):
        _x0, _x1 = sx * (w * 0.5 - 0.10), sx * (w * 0.5 + 0.02)
        A0 = bm.verts.new((_x0, -d * 0.5, eave_z - 0.02))
        B0 = bm.verts.new((_x0,  d * 0.5, eave_z - 0.02))
        C0 = bm.verts.new((_x0,  0.0,     eave_z + rise))
        A1 = bm.verts.new((_x1, -d * 0.5, eave_z - 0.02))
        B1 = bm.verts.new((_x1,  d * 0.5, eave_z - 0.02))
        C1 = bm.verts.new((_x1,  0.0,     eave_z + rise))
        for _f in ((A0, B0, C0), (A1, C1, B1),
                   (A0, C0, C1, A1), (C0, B0, B1, C1), (A0, A1, B1, B0)):
            try:
                bm.faces.new(_f)
            except ValueError:
                pass
    # 晒场：门前一片夯土，比岸高 1 cm
    bm_box(bm, (0, d * 0.5 + 3.6, z0 + 0.006), (w + 2.2, 7.0, 0.012), 6)
    ob = bm_finish(bm, name, mats)
    ob.location = at
    ob.rotation_euler = (0, 0, rz)

    if shed:                                   # 偏屋：一间矮棚，堆柴与农具
        bm2 = bmesh.new()
        w2, d2, h2 = w * 0.55, d * 0.62, h * 0.62
        bm2_box = bm_box
        bm2_box(bm2, (-(w * 0.5 + w2 * 0.5 + 0.6), d * 0.10, z0 + h2 * 0.5),
                (w2, d2, h2), 0)
        bm2_box(bm2, (-(w * 0.5 + w2 * 0.5 + 0.6), d * 0.10, z0 + h2 + 0.12),
                (w2 + 0.5, d2 + 0.5, 0.16), 1)
        ob2 = bm_finish(bm2, name + "_shed", [m_wall, m_tile])
        ob2.location = at
        ob2.rotation_euler = (0, 0, rz)

    # 草垛：一个圆锥 + 一撮顶
    m_straw = mat(name + "_straw", "#7A6A42", rough=0.95)
    bm3 = bmesh.new()
    r_h = rnd.uniform(1.0, 1.35)
    bm_ball(bm3, (w * 0.5 + 2.2, d * 0.5 + 2.0, z0 + r_h * 0.55),
            (r_h, r_h, r_h * 1.25), 0, seg=12, ring=8)
    ob3 = bm_finish(bm3, name + "_stack", [m_straw])
    ob3.location = at
    ob3.rotation_euler = (0, 0, rz)
    return ob


def world_farmsteads(count=12, seed=61):
    """沿驿道成列的农舍 —— **不是撒在田里，是排在路两边。**

    查到的规矩：江南是"列状水路村落"，房子沿水路排成一条条线，建在圩岸的
    微高地上；宅到田 0.5–3 里（南方更短），当日往返。所以**散的是村，不是院子**：
    一条小路串起一串院子，前场后院，屋后就是自家的几丘田。
    """
    rnd = random.Random(seed)
    spots = []
    x = -150.0
    while x < 118.0 and len(spots) < count:
        x += rnd.uniform(26.0, 46.0)
        if -52.0 < x < -2.0:            # 村子正后方不排房（那里是村子的田）
            continue
        side = 1 if rnd.random() < 0.5 else -1
        spots.append((x, -22.6 + side * rnd.uniform(8.0, 14.0),
                      0.0 if side > 0 else math.pi))
    y = -34.0
    for _ in range(4):                  # 副列：沿南北那条短一段
        y -= rnd.uniform(24.0, 34.0)
        spots.append((6.8 + rnd.choice([-1, 1]) * rnd.uniform(9.0, 15.0),
                      y, math.pi * 0.5 * rnd.choice([-1, 1])))
    for i, (px, py, rz) in enumerate(spots):
        farmhouse("farm_%02d" % i, (px, py, 0.0),
                  w=rnd.uniform(5.0, 6.2), d=rnd.uniform(6.4, 7.6),
                  h=rnd.uniform(2.9, 3.2), rz=rz + rnd.uniform(-0.16, 0.16),
                  seed=100 + i, yard=True)
    # 田寮：只出现在最远那几块田边上 —— 它本身就是"耕作半径"的证据
    for k in range(4):
        field_hut("field_hut_%d" % k,
                  (rnd.uniform(-70.0, 40.0), rnd.uniform(-90.0, -170.0), 0.0),
                  rz=rnd.uniform(0, math.pi), s=rnd.uniform(0.9, 1.1))


def world_canal(seed=71):
    """引水沟渠。**水不是自己流到田里的。**

    河比田低、田比渠高，所以渠必须从河岸引，一路往南铺，再分出支渠；
    每丘田的埂上留一个"田缺"，水才进得去。渠宽 1.4 米、支渠 0.7 米，
    渠底比田低一档 —— 从两百米看，它们是田格之间的**深色细线**，
    没有这几条线，田就是一块拼布，不是灌区。
    """
    m_w = mat("canal_water", "#3E4A46", rough=0.10)
    m_b = mat("canal_bank", "#2A271F", rough=0.92)
    bm = bmesh.new()
    # 干渠：从埠头东侧的河岸下来，往南 170 米
    bm_box(bm, (9.6, -80.0, 0.156), (1.4, 168.0, 0.010), 0)
    bm_box(bm, (9.6, -80.0, 0.150), (1.9, 168.0, 0.008), 1)
    # 东西向的支干：沿 y = −30，从 x −90 到 60
    bm_box(bm, (-15.0, -30.0, 0.156), (150.0, 1.1, 0.010), 0)
    bm_box(bm, (-15.0, -30.0, 0.150), (150.0, 1.6, 0.008), 1)
    # 支渠：每 26 米一道，从支干往南伸到田里
    for i in range(7):
        cx = -88.0 + i * 26.0
        bm_box(bm, (cx, -100.0, 0.156), (0.7, 140.0, 0.008), 0)
        bm_box(bm, (cx, -100.0, 0.150), (1.1, 140.0, 0.006), 1)
    bm_finish(bm, "canals", [m_w, m_b])


def world_town(x0=56.0, x1=118.0, seed=29):
    """沿河的乡镇。**村子是一列，乡镇是两列夹一条街。**

    村子只经营自己周围那几丘田；乡镇靠的是**水运**——上下行的船在这里
    卸货、补给、过夜，于是街两边都是店面（前店后宅），街口有码头、
    有廊棚、有灯。它离我们的渡口六百多米，在两百米高空那一帧里是
    另一团更密的屋顶。
    """
    shore_village(x0=x0, x1=x1, seed=seed)
    # 码头：三级石阶伸进水里，船靠得住
    m_st = mat("town_step", "#6E6A5E", rough=0.86)
    bm = bmesh.new()
    for k in range(3):
        yy = bank_edge(86.0) + 0.55 - k * 0.55
        bm_box(bm, (86.0, yy, 0.150 - k * 0.22), (2.6, 0.55, 0.22), 0)
    bm_finish(bm, "town_steps", [m_st])
    # 廊棚：沿街一段带顶的廊 —— 雨天的公共空间
    m_roof = mat("town_roof", "#33322C", rough=0.56)
    m_post = mat("town_post", "#33291D", rough=0.86)
    bm2 = bmesh.new()
    for x in range(60, 96, 4):
        bm_box(bm2, (float(x), 3.05, 0.150 + 1.28), (0.16, 0.16, 2.56), 1)
    bm_box(bm2, (77.5, 3.05, 0.150 + 2.72), (38.0, 2.30, 0.12), 0)
    bm_finish(bm2, "town_arcade", [m_roof, m_post])


def season_marks():
    """**水位是会涨落的。** 河岸上那一道深色水痕就是证据。

    常年水位 0（我们看到的这条河），汛期能涨到 +0.42，枯水落到 −0.34。
    所以在岸坡上压一条湿痕带（+0.10 … −0.34），再在埠头边立一根水则桩
    —— 有了这两样，这条河才不是一条水渠，是一条有脾气的大河。
    """
    m_mark = mat("season_wet", "#221F1B", rough=0.55)
    bm = bmesh.new()
    x = -60.0
    while x < 60.0:
        yy = bank_edge(x)
        bm_box(bm, (x + 0.5, yy - 0.30, -0.10), (1.05, 0.62, 0.46), 0)
        x += 1.0
    bm_finish(bm, "season_band", [m_mark])
    # 水则：一根刻度的石柱，立在埠头侧面
    m_st = mat("gauge_stone", "#7A756A", rough=0.80)
    bm2 = bmesh.new()
    bm_box(bm2, (2.35, 6.95, 0.62), (0.16, 0.16, 1.30), 0)
    bm_finish(bm2, "water_gauge", [m_st])


def bank_edge(x):
    """河岸线的 y。**和 `bank_near` 里那个私有 `edge()` 是同一个公式** ——
    改一处必须改两处，否则白鹭会站在岸上或者站在水中央。"""
    return 4.32 + 0.60 * math.sin(x * 0.52 + 1.05) + 0.20 * math.sin(x * 1.78 + 0.35)



def set_time(hour=18.4, weather="rain", azim=None, ground="#4C483C"):
    """按小时定天光。**太阳落下去就换月亮** —— 这是时间系统，不是"画一个夜晚"。

    一镜一套天原来靠手挑 `PRESETS`，于是 s3/s5 各写各的、颜色对不上。
    这里只留一条**日轨**：elev = 58° · sin(π(h−6)/12)，落山之后换成月亮
    （方位反过去、色温偏冷、强度掉一个量级）。所有镜头都从这里取时间。

    hour：18.4 黄昏 · 19.6 入夜 · 23.0 深夜 · 05.2 将明
    """
    elev = 58.0 * math.sin(math.pi * (hour - 6.0) / 12.0)
    if azim is None:
        azim = -24.0 + (hour - 18.0) * 15.0
    if elev < -3.0:                                  # 夜里：月亮当光源
        elev_u = min(42.0, abs(elev) * 0.55)
        setup_env("rain_dusk", azim=azim + 180.0, elev=elev_u,
                  strength=0.045, sun=0.85, sun_angle=2.4,
                  sun_color="#C2CFE4", fog=0.0014, fog_h=16.0,
                  exposure=0.46, ground=ground, turbidity=6.0, overcast=0.20)
    else:                                            # 白天：太阳
        k = max(0.0, min(1.0, elev / 58.0))
        setup_env("rain_dusk", azim=azim, elev=max(3.0, elev),
                  strength=0.10 + 0.26 * k,
                  sun=2.2 + 5.4 * k, sun_angle=1.6 + 1.2 * (1.0 - k),
                  sun_color="#FFD9B0" if k < 0.45 else "#FFF2DC",
                  fog=0.0030 - 0.0014 * k, fog_h=22.0 + 10.0 * k,
                  exposure=0.30 - 0.20 * k, ground=ground,
                  turbidity=9.0, overcast=0.55)


def egret(name, at, facing=0.0, s=1.0):
    """小白鹭。**按实测尺寸建：体长 55–65 cm、嘴峰 7–9 cm、跗蹠 9–10.6 cm。**

    查到的（小白鹭，Egretta garzetta）：
      · 全身白、嘴黑而细长、腿黑、**趾黄**、颈甚长
      · 常**一脚站立水中，另一脚曲缩于腹下，头缩至背上呈 S 状**
    所以：腿要占身高的一半、脖子是细长的 S、收起的脚要露在腹侧外面。
    """
    m_body = look.plain(name + "_body", "#F0EFE8", rough=0.90, spec=0.08)
    m_beak = look.plain(name + "_beak", "#1A1815", rough=0.52)
    m_leg = look.plain(name + "_leg", "#14120F", rough=0.78)
    m_foot = look.plain(name + "_foot", "#C8A22E", rough=0.62)   # 黄趾
    bm = bmesh.new()
    H = 0.62 * s                                   # 站高
    # 身体：纺锤形，长 0.34、高 0.20（不是蛋）
    bm_ball(bm, (0.0, 0.0, H * 0.58), (0.115 * s, 0.085 * s, 0.105 * s), 0,
            seg=18, ring=12)
    bm_ball(bm, (-0.10 * s, 0.0, H * 0.62), (0.075 * s, 0.060 * s, 0.070 * s),
            0, seg=14, ring=10)                    # 尾
    # 颈：S 形 6 段，从身体前上起
    neck = [(0.070 * s, 0.0, H * 0.68),
            (0.085 * s, -0.020 * s, H * 0.78),
            (0.078 * s, -0.042 * s, H * 0.86),
            (0.056 * s, -0.052 * s, H * 0.93),
            (0.036 * s, -0.044 * s, H * 0.98)]
    bm_tube(bm, neck, 0.019 * s, 0, sides=10, closed=False, caps=False)
    # 头 + 嘴（8 cm 黑锥）
    bm_ball(bm, (0.030 * s, -0.036 * s, H * 1.00),
            (0.026 * s, 0.032 * s, 0.024 * s), 0, seg=12, ring=8)
    bm_box(bm, (0.030 * s, -0.082 * s, H * 0.995),
           (0.012 * s, 0.080 * s, 0.012 * s), 1)
    # 站立腿（黑）+ 黄趾
    bm_box(bm, (0.020 * s, 0.004 * s, H * 0.26),
           (0.017 * s, 0.017 * s, H * 0.52), 2)
    bm_box(bm, (0.020 * s, 0.020 * s, H * 0.008),
           (0.018 * s, 0.070 * s, 0.014 * s), 3)
    # 收起的腿：曲缩于腹下，**在体外**（y 正向）
    bm_box(bm, (0.010 * s, 0.075 * s, H * 0.50),
           (0.015 * s, 0.075 * s, 0.015 * s), 2, rot=(0.75, 0, 0))
    bm_box(bm, (0.010 * s, 0.108 * s, H * 0.58),
           (0.014 * s, 0.016 * s, 0.060 * s), 2, rot=(0.30, 0, 0))
    ob = bm_finish(bm, name, [m_body, m_beak, m_leg, m_foot])
    ob.location = at
    ob.rotation_euler = (0, 0, facing)
    return ob


def duck(name, at, facing=0.0, s=1.0):
    """家鸭。浮在水面上，只露背 —— 建半个椭圆就够。"""
    m_body = mat(name + "_body", "#6B6250", rough=0.88)
    m_head = mat(name + "_head", "#2E3B33", rough=0.70)
    m_beak = mat(name + "_beak", "#C08A3E", rough=0.62)
    bm = bmesh.new()
    bm_ball(bm, (0.0, 0.0, 0.030 * s), (0.105 * s, 0.062 * s, 0.048 * s), 0,
            seg=12, ring=8)
    bm_ball(bm, (0.0, -0.088 * s, 0.088 * s),
            (0.030 * s, 0.030 * s, 0.030 * s), 1, seg=10, ring=8)
    bm_box(bm, (0.0, -0.120 * s, 0.086 * s),
           (0.018 * s, 0.036 * s, 0.014 * s), 2)
    ob = bm_finish(bm, name, [m_body, m_head, m_beak])
    ob.location = at
    ob.rotation_euler = (0, 0, facing)
    return ob


def buffalo(name, at, rz=0.0, s=1.0, in_water=False):
    """水牛。**按实测尺寸建，不是凭印象。**

    查到的（百度百科/国家家养动物种质资源库）：
      · 体长 240–300 cm、肩高 150–180 cm、尾 60–100 cm
      · 角粗大而扁，**根部略呈三角形，向后方弯曲呈弧形**，角端尖锐
      · 背中线向后下方倾斜、四肢粗壮而短、蹄大质坚、半截腿至膝常污白
    取中值：体长 2.6 m、肩高 1.6 m、尾 0.75 m。
    """
    m_hide = look.plain(name + "_hide", "#3C3B37", rough=0.93, spec=0.12)
    m_horn = look.plain(name + "_horn", "#7E7768", rough=0.66, spec=0.24)
    m_hoof = look.plain(name + "_hoof", "#17140F", rough=0.88)
    m_leg = look.plain(name + "_leg", "#8C8878", rough=0.92)   # 膝以下污白
    s = s * 1.0
    L, WH = 2.60 * s, 1.60 * s
    z = 0.150 if not in_water else 0.02
    bm = bmesh.new()
    # 躯干：深腹、背线后倾（臀比肩低 18 cm）
    bm_ball(bm, (0.0, 0, z + WH * 0.60), (L * 0.44, 0.40 * s, 0.42 * s), 0,
            seg=22, ring=14)
    bm_ball(bm, (-L * 0.30, 0, z + WH * 0.53), (L * 0.16, 0.38 * s, 0.36 * s),
            0, seg=18, ring=12)
    # 肩峰：水牛背上的那一道隆
    bm_ball(bm, (L * 0.16, 0, z + WH * 0.80), (L * 0.17, 0.30 * s, 0.20 * s),
            0, seg=18, ring=12)
    # 颈：粗短、向下前方
    bm_tube(bm, [(L * 0.30, 0, z + WH * 0.74), (L * 0.40, 0, z + WH * 0.64),
                 (L * 0.47, 0, z + WH * 0.54)], 0.21 * s, 0, sides=12,
            closed=False, caps=True)
    # 头：额窄长、吻方
    bm_ball(bm, (L * 0.50, 0, z + WH * 0.50), (0.26 * s, 0.155 * s, 0.17 * s),
            0, seg=16, ring=10)
    bm_box(bm, (L * 0.585, 0, z + WH * 0.44), (0.20 * s, 0.17 * s, 0.14 * s), 0)
    # 角：三段，从头顶两侧向后上方弯成弧（根部粗 0.09 → 尖 0.02）
    for sy in (-1, 1):
        bm_box(bm, (L * 0.495, sy * 0.115 * s, z + WH * 0.60),
               (0.10 * s, 0.10 * s, 0.09 * s), 1, rot=(0, 0, sy * 0.35))
        bm_box(bm, (L * 0.455, sy * 0.185 * s, z + WH * 0.68),
               (0.085 * s, 0.10 * s, 0.07 * s), 1,
               rot=(sy * 0.55, 0, sy * 0.75))
        bm_box(bm, (L * 0.405, sy * 0.235 * s, z + WH * 0.76),
               (0.055 * s, 0.09 * s, 0.045 * s), 1,
               rot=(sy * 1.05, 0, sy * 1.05))
    # 四腿：短粗（0.20 见方），肩下 / 胯下
    for sx in (L * 0.28, -L * 0.26):
        for sy in (-1, 1):
            bm_box(bm, (sx, sy * 0.26 * s, z + 0.46 * s),
                   (0.21 * s, 0.21 * s, 0.60 * s), 0)
            bm_box(bm, (sx, sy * 0.26 * s, z + 0.20 * s),
                   (0.19 * s, 0.19 * s, 0.30 * s), 2)      # 膝以下污白
            bm_box(bm, (sx, sy * 0.26 * s, z + 0.05 * s),
                   (0.23 * s, 0.23 * s, 0.10 * s), 3)      # 大蹄
    # 尾：垂到飞节
    bm_box(bm, (-L * 0.44, 0, z + WH * 0.42), (0.055 * s, 0.055 * s, 0.78 * s),
           0)
    ob = bm_finish(bm, name, [m_hide, m_horn, m_leg, m_hoof])
    ob.location = at
    ob.rotation_euler = (0, 0, rz)
    return ob


def sparrows(name, at, n=9, seed=5, r=(2.5, 6.0)):
    """麻雀。**一堆小黑点，不是九只鸟。**

    三十米外没人看得见鸟的形状，看见的是"这里有东西在动/在聚"。所以只建
    一个压扁的小球 + 一根尾羽，聚成一群，撒在门前的空地上。
    """
    rnd = random.Random(seed)
    m = mat(name + "_b", "#2A2620", rough=0.92)
    bm = bmesh.new()
    for _ in range(n):
        px = at[0] + rnd.uniform(-r[0], r[0])
        py = at[1] + rnd.uniform(-r[1] * 0.6, r[1] * 0.6)
        pz = at[2] + rnd.uniform(0.0, 0.06)
        bm_ball(bm, (px, py, pz + 0.045), (0.045, 0.030, 0.038), 0,
                seg=8, ring=6)
        bm_box(bm, (px - 0.045, py, pz + 0.048), (0.07, 0.02, 0.012), 0,
               rot=(0, 0, rnd.uniform(-0.4, 0.4)))
    bm_finish(bm, name, [m])


def smoke(name, at, h=5.0, s=1.0):
    """炊烟。一柱，从屋脊后面升起来，越往上越淡。

    **只在做饭的时候有烟。** 黄昏点炊、深夜不点 —— 它是"有人住"的时钟，
    也是这一带唯一会动的东西（除了雨）。用几个半透明锥叠起来，别用粒子。
    """
    m = mat(name + "_s", "#8E928C", rough=1.0, emit=0.0)
    bm = bmesh.new()
    for k in range(5):
        f = k / 4.0
        rr = (0.18 + 0.42 * f) * s
        zz = at[2] + h * f * 1.0
        bm_ball(bm, (at[0] + f * 0.55 * s, at[1], zz),
                (rr, rr, 0.55 * s), 0, seg=10, ring=6)
    ob = bm_finish(bm, name, [m])
    ob.location = (0, 0, 0)
    return ob


def far_village(y0=44.0, x0=-60.0, x1=90.0, seed=83):
    """对岸的民居。**对岸不能只有芦苇。**

    一条河的两岸，一边是村子，另一边也得有人 —— 只是更少、更矮、更远，
    这样"河"才有两岸，而不是我们脚下这一侧 + 一片空白。
    """
    rnd = random.Random(seed)
    m_wall = mat("fv_wall", "#7E7A6E", rough=0.94)
    m_roof = mat("fv_roof", "#33332E", rough=0.86)
    for i in range(7):
        cx = rnd.uniform(x0, x1)
        cy = y0 + rnd.uniform(2.0, 16.0)
        w = rnd.uniform(5.0, 7.5)
        d = rnd.uniform(6.0, 8.5)
        h = rnd.uniform(2.6, 3.2)
        bm = bmesh.new()
        bm_box(bm, (0, 0, 0.15 + h * 0.5), (w, d, h), 0)
        rise = d * 0.28
        for sgn in (1, -1):
            L = math.hypot(d * 0.5 + 0.4, rise)
            ang = math.atan2(rise, d * 0.5 + 0.4) * sgn
            bm_box(bm, (0, sgn * (d * 0.25 + 0.2), 0.15 + h + rise * 0.5),
                   (w + 0.8, L, 0.09), 1, rot=(ang, 0, 0))
        ob = bm_finish(bm, "far_house_%d" % i, [m_wall, m_roof])
        ob.location = (cx, cy, 0.0)
        ob.rotation_euler = (0, 0, rnd.uniform(-0.2, 0.2))


def dog(name, at, facing=0.0, s=1.0):
    """土狗，趴在门槛上。

    转台上的它原来只有四个图元 —— 体、头球、吻、尾 —— 任何角度都是一颗蛋。
    补齐：折叠前腿、后胯、三角耳、锥形吻带鼻头、三段尾巴。
    """
    m_fur = look.plain(name + "_fur", "#6E5A3E", rough=0.92, spec=0.12)
    m_dark = look.plain(name + "_dark", "#241C14", rough=0.94)
    s = s * 1.0
    bm = bmesh.new()
    z0 = 0.0
    # 躯干：长/宽 ≈ 0.42，别做成球
    bm_ball(bm, (0, 0, z0 + 0.105), (0.150, 0.060, 0.062), 0, seg=16, ring=10)
    # 颈 + 头（头必须探出肩，不能埋在体里）
    bm_box(bm, (0.145, 0, z0 + 0.118), (0.075, 0.075, 0.070), 0,
           rot=(0, 0.25, 0))
    bm_ball(bm, (0.192, 0, z0 + 0.142), (0.052, 0.046, 0.048), 0,
            seg=12, ring=8)
    # 吻：锥台 + 鼻头
    bm_box(bm, (0.238, 0, z0 + 0.122), (0.075, 0.034, 0.028), 0,
           rot=(0, 0.06, 0))
    bm_ball(bm, (0.278, 0, z0 + 0.118), 0.014, 1, seg=8, ring=6)
    # 耳：两片三角
    for sy in (-1, 1):
        bm_box(bm, (0.176, sy * 0.034, z0 + 0.186), (0.030, 0.016, 0.045), 0,
               rot=(0, 0.2, 0))
    # 前腿折叠在胸前、后胯收在腹侧
    for sy in (-1, 1):
        bm_box(bm, (0.098, sy * 0.042, z0 + 0.020),
               (0.075, 0.045, 0.040), 0)
        bm_box(bm, (-0.100, sy * 0.048, z0 + 0.026),
               (0.090, 0.055, 0.052), 0)
    # 尾：三段折线，贴地
    bm_box(bm, (-0.168, 0.028, z0 + 0.070), (0.075, 0.032, 0.030), 0,
           rot=(0, 0.25, 0.5))
    bm_box(bm, (-0.225, 0.045, z0 + 0.048), (0.070, 0.026, 0.024), 0,
           rot=(0, 0.35, 0.8))
    bm_box(bm, (-0.272, 0.056, z0 + 0.032), (0.055, 0.020, 0.018), 0,
           rot=(0, 0.45, 1.1))
    ob = bm_finish(bm, name, [m_fur, m_dark])
    ob.location = at
    ob.rotation_euler = (0, 0, facing)
    return ob


def fish_gear(name, at, rz=0.0):
    """渔具三件：晾网竹架、鱼篓、挂在桩上的蓑衣。

    转台诊断：三根杆悬空 10 厘米、网只挂在架子上半段下沿空出一米、
    七片网在同一平面（0°/180° 叠成一条线）、鱼篓是封死的方盒、
    蓑衣是五块齐平方块拼的阶梯板。全部按尺寸重做。
    """
    m_pole = look.wood(name + "_pole", dark="#33261744"[:7], light="#59431F",
                       rough=0.88, grain=13.0, bump=0.4)
    m_net = look.plain(name + "_net", "#5A5A4C", rough=0.96, spec=0.05)
    m_basket = look.plain(name + "_basket", "#6B5730", rough=0.92, spec=0.10)
    m_cape = look.plain(name + "_cape", "#6A5C38", rough=0.98, spec=0.04)
    z0 = 0.0
    bm = bmesh.new()
    # 两根立杆：从地面立起 1.90
    for px in (0.0, 0.86):
        bm_box(bm, (px, 0.0, z0 + 0.95), (0.055, 0.055, 1.90), 0)
    bm_box(bm, (0.43, 0.0, z0 + 1.86), (0.92, 0.05, 0.05), 0)   # 上横杆
    bm_box(bm, (0.43, 0.0, z0 + 0.55), (0.92, 0.045, 0.045), 0)  # 下横杆
    # 网：七片从上横杆垂到近地，交错、微倾、错落
    for k in range(7):
        px = 0.075 + k * 0.125
        dy = 0.030 if k % 2 else -0.030
        hh = 1.45 - (0.025 if k % 2 else 0.0)
        bm_box(bm, (px, dy, z0 + 1.86 - hh * 0.5), (0.115, 0.012, hh), 1,
               rot=(0.05 if k % 2 else -0.05, 0, 0.06 * (1 if k % 2 else -1)))
    # 鱼篓：八边锥筒，敞口（有腔）
    _r = bmesh.ops.create_cone(bm, cap_ends=False, segments=8,
                               radius1=0.115, radius2=0.165, depth=0.46)
    bmesh.ops.transform(bm, matrix=Matrix.Translation((1.32, 0.15, z0 + 0.24)),
                        verts=[v for v in _r["verts"]])
    for _f in {f for v in _r["verts"] for f in v.link_faces}:
        _f.material_index = 2
    bm_box(bm, (1.32, 0.15, z0 + 0.47), (0.36, 0.36, 0.035), 2)
    # 蓑衣：五层搭接、逐层外扩，挂在桩上
    bm_box(bm, (-0.75, 0.10, z0 + 0.95), (0.055, 0.055, 1.90), 0)
    for k in range(5):
        ww = 0.40 + k * 0.06
        zc = z0 + 1.80 - k * 0.26
        bm_box(bm, (-0.75, 0.10 + 0.006 * k, zc), (ww, 0.032, 0.30), 3)
    ob = bm_finish(bm, name, [m_pole, m_net, m_basket, m_cape])
    ob.location = at
    ob.rotation_euler = (0, 0, rz)
    return ob


def field_hut(name, at, rz=0.0, s=1.0):
    """田寮：远田里的看田棚。四根柱 + 两坡草顶，没有墙。

    **转台抓出的病：屋顶装反了。** `rot=(ang,0,0)` 少一个负号，两坡外翘、
    中间成 0.42 米深的天沟，脊成了全场最低点 —— 雨水往屋里灌。
    同时屋面比柱顶高 19 厘米、悬空；两片在脊上交叉 3.7 厘米、脊是开口的。
    """
    m_post = mat(name + "_post", "#4A3826", rough=0.88)
    m_thatch = look.plain(name + "_thatch", "#5A4C30", rough=0.96,
                          spec=0.06, rough_var=0.22)
    s = s * 1.0
    # **柱高必须过得了人。** 1.55 米是"狗窝"，看田的人得站得起来：
    # 柱 2.05、脊 2.75。出挑也从 0.36 收到 0.22 —— 草顶挑太远会塌。
    w, d, h = 2.2 * s, 1.9 * s, 2.05 * s
    rise = 0.62 * s                       # 坡度 ≥ 30°，草顶才挂得住水
    z0 = 0.150
    bm = bmesh.new()
    for sx in (-1, 1):
        for sy in (-1, 1):
            bm_box(bm, (sx * w * 0.42, sy * d * 0.42, z0 + h * 0.5),
                   (0.11, 0.11, h), 0)
    # 檩条：把柱头连起来，屋面才有东西可搭
    for sy in (-0.42, 0.42):
        bm_box(bm, (0, sy * d, z0 + h + 0.05), (w * 1.02, 0.10, 0.10), 0)
    for sgn in (1, -1):
        L = math.hypot(d * 0.5 + 0.22, rise) * 0.94
        ang = math.atan2(rise, d * 0.5 + 0.22)
        bm_box(bm, (0, sgn * (d * 0.25 + 0.11), z0 + h + 0.08 + rise * 0.5),
               (w + 0.40, L, 0.09), 1, rot=(-ang * sgn, 0, 0))
    bm_box(bm, (0, 0, z0 + h + 0.10 + rise + 0.02), (w + 0.7, 0.16, 0.14), 1)
    ob = bm_finish(bm, name, [m_post, m_thatch])
    ob.location = at
    ob.rotation_euler = (0, 0, rz)
    return ob


def furniture_set(name, at, rz=0.0, seed=0, kind="tea"):
    """屋里的一套家具：椅子、茶桌茶具、梳妆台、衣柜。

    《鲁班经》家具尺寸（鲁班尺 1 尺 = 27.5 cm）：
      · 八仙桌：高 2 尺 5 ≈ 0.69 m，长 3 尺 3 ≈ 0.91 m，宽 2 尺 4 ≈ 0.66 m；
        传世方桌多做 1 m 见方、0.85 m 高。这里取 0.92 / 0.78 m。
      · 桌下踏脚：高 5 寸 ≈ 0.14 m。
    """
    rnd = random.Random(seed)
    m_wood = look.wood(name + "_wood", dark="#3A1E12", light="#744020",
                       rough=0.54, grain=26.0, bump=0.14, wet=0.08)
    m_wood2 = look.wood(name + "_wood2", dark="#2C1B10", light="#5A331C",
                        rough=0.62, grain=22.0, bump=0.16)
    m_porc = look.plain(name + "_porc", "#CDC8BB", rough=0.30, spec=0.54)
    m_tea = look.plain(name + "_tea", "#5C6B3E", rough=0.24, spec=0.42)
    m_mirror = look.plain(name + "_mirror", "#8A9290", rough=0.08,
                          spec=0.88, metal=0.30)
    mats = [m_wood, m_wood2, m_porc, m_tea, m_mirror]
    bm = bmesh.new()

    def box(c, sz, mi, rot=None):
        bm_box(bm, c, sz, mi, rot=rot)

    if kind == "tea":
        # ---- 八仙桌（0.92 × 0.92 × 0.78）+ 束腰 + 牙条 + 四腿 ---------------
        tx, ty, tz = 0.0, 0.0, 0.78
        box((tx, ty, tz), (0.92, 0.92, 0.055), 0)                 # 桌面
        box((tx, ty, tz - 0.05), (0.86, 0.86, 0.05), 1)           # 束腰
        box((tx, ty, tz - 0.11), (0.88, 0.88, 0.035), 0)          # 牙条
        for sx in (-1, 1):
            for sy in (-1, 1):
                box((tx + sx * 0.39, ty + sy * 0.39, tz * 0.46),
                    (0.07, 0.07, tz - 0.10), 0)
        box((tx, ty, 0.07), (0.66, 0.66, 0.14), 1)                # 桌下踏脚（5 寸）

        # ---- 两把椅子（高 0.95、座高 0.45，有靠背与扶手）-------------------
        for sx in (-1, 1):
            cx, cy = sx * 0.88, 0.0
            box((cx, cy, 0.44), (0.46, 0.44, 0.05), 0)            # 座面
            for _dx in (-0.18, 0.18):
                for _dy in (-0.17, 0.17):
                    box((cx + _dx, cy + _dy, 0.22), (0.06, 0.06, 0.44), 0)
            # 靠背：两根后柱 + 三道横枨 + 一块靠背板
            for _dx in (-0.18, 0.18):
                box((cx + _dx, cy - 0.18, 0.68), (0.06, 0.06, 0.48), 0)
            for _zz in (0.62, 0.78, 0.92):
                box((cx, cy - 0.18, _zz), (0.40, 0.05, 0.05), 1)
            box((cx, cy - 0.20, 0.78), (0.32, 0.03, 0.28), 1)

        # ---- 茶具：茶壶 + 四只茶杯（喝茶引水）------------------------------
        bm_ball(bm, (tx - 0.18, ty + 0.10, tz + 0.08), (0.085, 0.085, 0.075), 2)
        box((tx - 0.26, ty + 0.10, tz + 0.16), (0.07, 0.025, 0.018), 2)  # 壶嘴
        for _k in range(4):
            _a = _k * math.pi * 0.5 + 0.4
            bm_ball(bm, (tx + 0.20 * math.cos(_a), ty + 0.20 * math.sin(_a),
                         tz + 0.035), (0.038, 0.038, 0.032), 2)
        # 茶水（壶里的一点深色）
        bm_ball(bm, (tx - 0.18, ty + 0.10, tz + 0.15), (0.06, 0.06, 0.008), 3)

    if kind == "study":
        # ---- 书房：书桌 + 书架 + 一把椅子（穷人家也有读书处）-----------
        #  书桌比八仙桌小：长 1.1 宽 0.55 高 0.75
        box((0.0, 0.0, 0.75), (1.10, 0.55, 0.05), 0)
        for sx in (-1, 1):
            box((sx * 0.48, 0.0, 0.36), (0.06, 0.48, 0.72), 0)
        box((0.0, -0.22, 0.58), (1.00, 0.04, 0.28), 1)       # 抽屉
        # 书架：两层，靠墙，放书（书是竖着的小板）
        box((0.0, -0.70, 0.90), (1.30, 0.32, 1.80), 1)
        for zz in (0.45, 0.95, 1.45):
            box((0.0, -0.52, zz), (1.24, 0.04, 0.05), 0)
        for k in range(9):
            bx2 = -0.52 + k * 0.13
            box((bx2, -0.52, 1.13), (0.075, 0.20, 0.30),
                2 if k % 3 else 3)
            box((bx2, -0.52, 0.63), (0.065, 0.18, 0.26), 3)
        # 笔砚 + 一盏小灯
        box((0.28, 0.06, 0.80), (0.14, 0.10, 0.03), 1)
        bm_ball(bm, (-0.30, 0.05, 0.80), (0.06, 0.06, 0.025), 1)
        ob = bm_finish(bm, name, mats)
        ob.location = at
        ob.rotation_euler = (0, 0, rz)
        return ob

    if kind == "bedroom":
        # ---- 卧室：只有梳妆台 + 衣柜，没有八仙桌 -----------------------
        pass

    # ---- 梳妆台（长 1.0、高 0.76，台上镜架 + 两个抽屉）-----------------
    vx, vy = 1.35, -0.55
    box((vx, vy, 0.74), (1.00, 0.48, 0.06), 0)
    for sx in (-1, 1):
        box((vx + sx * 0.45, vy, 0.35), (0.06, 0.42, 0.70), 0)
    box((vx, vy, 0.45), (0.94, 0.42, 0.06), 1)                # 抽屉层
    for sx in (-1, 1):
        box((vx + sx * 0.24, vy - 0.24, 0.45), (0.40, 0.02, 0.22), 1)
        bm_ball(bm, (vx + sx * 0.24, vy - 0.26, 0.45), 0.022, 2)
    # 镜架：两根立柱 + 镜面（斜 8°）
    for sx in (-1, 1):
        box((vx + sx * 0.32, vy + 0.14, 1.03), (0.045, 0.045, 0.56), 0)
    box((vx, vy + 0.12, 1.06), (0.66, 0.025, 0.46), 4,
        rot=(math.radians(8), 0, 0))

    # ---- 衣柜（高 1.8，两扇门 + 衣架横杆 + 抽屉）-----------------------
    wx, wy = -1.45, -0.35
    box((wx, wy, 0.90), (1.05, 0.58, 1.80), 1)
    for sx in (-1, 1):
        box((wx + sx * 0.26, wy - 0.31, 0.98), (0.48, 0.04, 1.34), 0)
        bm_ball(bm, (wx + sx * 0.06, wy - 0.34, 0.98), 0.025, 2)
    box((wx, wy, 1.80), (1.14, 0.66, 0.08), 0)                # 柜顶
    box((wx, wy - 0.30, 0.28), (0.94, 0.03, 0.24), 1)         # 下抽屉

    ob = bm_finish(bm, name, mats)
    ob.location = at
    ob.rotation_euler = (0, 0, rz)
    return ob




def person(name, at, facing=0.0, height=1.75, m=None):
    """1:1 低模古装人形：**有五官、有衣服褶皱**，能当比例尺也能近看。

    做法借用游戏角色的“分件 + 体块 + 细节层”：
      · 头：椭球 + 发髻 + 簪 + **五官**（眉、眼、鼻、嘴、耳）；
      · 躯干：锥台 + 肩 + **交领右衽 + 袖口/下摆的竖向衣褶**（起伏网格）；
      · 四肢：锥台分关节（肩-肘-腕、髋-膝-踝），手有拇指与四指。
    七头身，身高 1.75 米。
    """
    import math as _m
    h = height
    m_skin = look.plain(name + "_skin", "#C49A72", rough=0.86)
    m_hair = look.plain(name + "_hair", "#171310", rough=0.90)
    m_eye = look.plain(name + "_eye", "#171310", rough=0.4, spec=0.22)
    m_coat = look.fabric(name + "_coat", base="#35443F", weave=200.0,
                         sheen=0.16, fade=0.10)
    m_coat2 = look.fabric(name + "_coat2", base="#2A3631", weave=210.0,
                          sheen=0.14, fade=0.10)
    m_pants = look.fabric(name + "_pants", base="#292722", weave=210.0,
                          sheen=0.10, fade=0.08)
    m_belt = look.plain(name + "_belt", "#6B4A2A", rough=0.82)
    mats = [m_skin, m_hair, m_eye, m_coat, m_coat2, m_pants, m_belt]
    MI = {"skin": 0, "hair": 1, "eye": 2, "coat": 3, "coat2": 4,
          "pants": 5, "belt": 6}
    bm = bmesh.new()

    def limb(p0, p1, r0, r1, mi, seg=10):
        a, b = _V(p0), _V(p1)
        d = b - a
        res = bmesh.ops.create_cone(bm, cap_ends=True, segments=seg,
                                    radius1=r0, radius2=r1, depth=d.length)
        M = Matrix.Translation((a + b) * 0.5) @ d.to_track_quat("Z", "Y").to_matrix().to_4x4()
        bmesh.ops.transform(bm, matrix=M, verts=[v for v in res["verts"]])
        for f in {f for v in res["verts"] for f in v.link_faces}:
            f.material_index = mi

    def ball(c, r, mi, seg=12, ring=8):
        bm_ball(bm, c, r, mi, seg=seg, ring=ring)

    # ---- 头 + 发髻 + 簪 -------------------------------------------------
    hz = h * 0.925
    ball((0, 0, hz), (0.090, 0.100, 0.115), MI["skin"], 16, 12)
    # 发：后脑一层 + 顶髻 + 横簪
    ball((0, 0.040, hz + 0.030), (0.092, 0.070, 0.075), MI["hair"], 12, 9)
    ball((0, 0.055, hz + 0.125), (0.048, 0.048, 0.050), MI["hair"], 10, 8)
    limb((-0.075, 0.055, hz + 0.125), (0.075, 0.055, hz + 0.125),
         0.008, 0.008, MI["belt"], 6)
    # 耳（两侧）
    for sx in (-1, 1):
        ball((sx * 0.091, 0, hz - 0.010), (0.018, 0.024, 0.038), MI["skin"], 8, 6)
    # ---- 五官（正面 -Y）-------------------------------------------------
    for sx in (-1, 1):
        # 眉
        limb((sx * 0.018, -0.097, hz + 0.033),
             (sx * 0.058, -0.090, hz + 0.030),
             0.006, 0.005, MI["hair"], 5)
        # 眼：眼白 + 瞳
        ball((sx * 0.038, -0.096, hz + 0.012),
             (0.020, 0.007, 0.010), MI["skin"], 8, 6)
        ball((sx * 0.038, -0.102, hz + 0.012),
             (0.009, 0.004, 0.008), MI["eye"], 8, 6)
    # 鼻梁 + 鼻头
    limb((0, -0.098, hz + 0.016), (0, -0.118, hz - 0.028),
         0.009, 0.016, MI["skin"], 6)
    ball((0, -0.119, hz - 0.028), (0.015, 0.013, 0.010), MI["skin"], 8, 6)
    # 嘴（一条浅色唇线 + 下唇）
    limb((-0.028, -0.099, hz - 0.062),
         (0.028, -0.099, hz - 0.062), 0.004, 0.004, MI["hair"], 5)
    ball((0, -0.098, hz - 0.072), (0.024, 0.006, 0.008), MI["skin"], 8, 6)
    # 颈
    limb((0, 0, h * 0.815), (0, 0, h * 0.870), 0.040, 0.038, MI["skin"], 8)

    # ---- 躯干：上宽下窄 + 肩 -------------------------------------------
    limb((0, 0, h * 0.535), (0, 0, h * 0.765),
         0.148, 0.195, MI["coat"], 12)
    limb((-0.19, 0, h * 0.745), (0.19, 0, h * 0.745),
         0.070, 0.070, MI["coat"], 8)
    # 交领右衽：两片斜襟，压出层次
    limb((-0.085, -0.142, h * 0.63), (0.085, -0.152, h * 0.78),
         0.045, 0.035, MI["coat2"], 6)
    limb((0.085, -0.150, h * 0.63), (-0.060, -0.156, h * 0.79),
         0.040, 0.030, MI["coat"], 6)
    # ---- 衣褶：在衣身正面铺一层起伏的布（竖褶，随高度加深）----------
    for _k in range(6):
        _fx = -0.155 + _k * 0.062
        # 褶：一根极细的起伏管，从上到下，中间往外鼓
        limb((_fx, -0.150, h * 0.55), (_fx + 0.01, -0.147, h * 0.74),
             0.006, 0.005, MI["coat2"], 4)
    # 下摆：四片垂布，边缘起伏
    for _k in range(7):
        _fx = -0.18 + _k * 0.060
        _wob = 0.012 * _m.sin(_k * 2.1)
        limb((_fx, -0.10, h * 0.50), (_fx + _wob, -0.11, h * 0.40),
             0.028, 0.022, MI["coat"], 5)
    # 腰带 + 垂下来的带尾
    limb((0, 0, h * 0.515), (0, 0, h * 0.555), 0.157, 0.157, MI["belt"], 12)
    limb((0.11, -0.15, h * 0.51), (0.13, -0.16, h * 0.38),
         0.018, 0.014, MI["belt"], 5)

    # ---- 手臂：肩-肘-腕，袖口有褶 ---------------------------------------
    for sx in (-1, 1):
        sh = (sx * 0.205, 0, h * 0.735)
        el = (sx * 0.255, 0, h * 0.565)
        wr = (sx * 0.280, -0.01, h * 0.395)
        limb(sh, el, 0.064, 0.050, MI["coat"], 10)
        limb(el, wr, 0.050, 0.042, MI["coat2"], 10)      # 袖口深一色
        for _k in range(3):                             # 袖口三道褶
            _zz = h * (0.415 + _k * 0.014)
            limb((sx * 0.265, -0.045, _zz), (sx * 0.295, -0.045, _zz),
                 0.005, 0.005, MI["coat"], 5)
        # 手：掌 + 拇指 + 四指
        ball((sx * 0.282, -0.012, h * 0.365), (0.036, 0.032, 0.045),
             MI["skin"], 10, 7)
        limb((sx * 0.310, -0.020, h * 0.360), (sx * 0.330, -0.025, h * 0.335),
             0.010, 0.008, MI["skin"], 5)
        for _f in range(3):
            limb((sx * 0.268 + _f * 0.012, -0.020, h * 0.335),
                 (sx * 0.268 + _f * 0.012, -0.024, h * 0.312),
                 0.006, 0.005, MI["skin"], 4)

    # ---- 腿：髋-膝-踝 + 裤脚褶 + 鞋 -------------------------------------
    for sx in (-1, 1):
        hp = (sx * 0.095, 0, h * 0.500)
        kn = (sx * 0.105, 0, h * 0.275)
        an = (sx * 0.110, 0, h * 0.055)
        limb(hp, kn, 0.082, 0.060, MI["pants"], 10)
        limb(kn, an, 0.060, 0.042, MI["pants"], 10)
        for _k in range(3):                             # 裤脚褶
            _zz = h * (0.075 + _k * 0.018)
            limb((sx * 0.070, -0.045, _zz), (sx * 0.150, -0.045, _zz),
                 0.005, 0.005, MI["coat2"], 5)
        bm_box(bm, (sx * 0.110, -0.055, 0.028), (0.115, 0.235, 0.055),
               MI["pants"])                            # 鞋

    ob = bm_finish(bm, name, mats)
    ob.location = at
    ob.rotation_euler = (0, 0, facing)
    return ob


def _drape(bm, cx, cy, w, d, z_top, thick, mi, nx=14, ny=12,
           folds=0.010, freq=(9.0, 6.0), sag=0.0, drop=0.0, lift=0.0,
           seed=0, skirt=True):
    """一块布。**布和板的区别只有三样：起伏、垂边、厚度。**

      · 起伏：顶面加正弦褶 + 一点随机（同一块布上的褶不该是均匀的）；
      · 垂边：四边往下垂 `drop`（床单包过床沿、被角搭在床沿外）；
      · 厚度：`thick` 是布的厚（薄被 0.015、厚被 0.16），底面单独一层，
        侧边一圈竖面把上下封起来 —— 没有这一圈，侧看就是一张纸。
    中间往下 `sag`（枕头压出的凹、被面中间塌下去）。
    """
    rnd = random.Random(seed)
    ph = rnd.uniform(0, 6.28)
    top, bot = [], []
    for j in range(ny + 1):
        tr, br = [], []
        for i in range(nx + 1):
            u, v = i / nx, j / ny
            ed = min(u, 1 - u, v, 1 - v)          # 0 = 边上，0.5 = 中心
            z = (z_top
                 + folds * math.sin(u * freq[0] + ph) * math.sin(v * freq[1])
                 + folds * 0.45 * math.sin(u * freq[0] * 2.3 + v * 1.7)
                 - sag * max(0.0, 0.28 - ed) * 3.2
                 + lift * max(0.0, 0.08 - ed) * 8.0)
            if drop > 0.0:                        # 四边垂下来
                z -= drop * max(0.0, 0.06 - ed) / 0.06
            x = cx - w * 0.5 + w * u
            y = cy - d * 0.5 + d * v
            tr.append(bm.verts.new((x, y, z)))
            br.append(bm.verts.new((x, y, z - thick)))
        top.append(tr)
        bot.append(br)
    for j in range(ny):
        for i in range(nx):
            for grid, rev in ((top, False), (bot, True)):
                q = (grid[j][i], grid[j][i + 1], grid[j + 1][i + 1],
                     grid[j + 1][i])
                if rev:
                    q = tuple(reversed(q))
                try:
                    f = bm.faces.new(q)
                    f.material_index = mi
                except ValueError:
                    pass
    if skirt:
        for edge in (0, ny):
            for i in range(nx):
                a, b = top[edge][i], top[edge][i + 1]
                c, e = bot[edge][i + 1], bot[edge][i]
                q = (a, b, c, e) if edge == 0 else (b, a, e, c)
                try:
                    f = bm.faces.new(q)
                    f.material_index = mi
                except ValueError:
                    pass
        for edge in (0, nx):
            for j in range(ny):
                a, b = top[j][edge], top[j + 1][edge]
                c, e = bot[j + 1][edge], bot[j][edge]
                q = (a, b, c, e) if edge == 0 else (b, a, e, c)
                try:
                    f = bm.faces.new(q)
                    f.material_index = mi
                except ValueError:
                    pass


def furnish(name, w=11.4, d=8.0, h=3.2, z0=0.150, seed=0):
    """屋里。**没有家具的房子，从任何角度看都是一个空盒子。**

    三开间各有各的用处（江南农家）：
      · 明间（中堂）：条案靠后墙、八仙桌居中、两条长凳、墙上中堂画、桌上油灯；
      · 东次间：架子床 + 衣柜（睡觉的屋）；
      · 西次间：灶台 + 水缸 + 柴堆（烧饭的屋）。
    地面是夯土（比台基低 2 厘米），梁架（穿枋）在头顶 2.3 米处横过。
    """
    rnd = random.Random(seed)
    # **屋内是人的住处，不是外墙。** 上一版把带雨痕的外墙材质用到了屋里，
    # 加上一整块深灰地面 —— 读出来是废弃地窖。内墙单独一层干净的抹灰，
    # 地面是青砖（一块一块，有缝），不是水泥。
    #  夯土：带吸潮的深浅、抹压的痕、极低的反射（土不反光）
    m_floor = look.limewash(name + "_floor", base="#6E5F46", rough=0.98,
                            tooth=40.0)
    m_inwall = look.limewash(name + "_inwall", base="#EFEBDD", rough=0.96,
                             tooth=130.0)
    m_red = look.plain(name + "_fred", "#8E2B22", rough=0.90)
    #  碗是瓷，不是灯纸 —— 上一版借了 paper 的材质槽，三只碗在桌上发光。
    m_porc = look.plain(name + "_fporc", "#CFC9BC", rough=0.28, spec=0.55)
    #  **床不是石头做的。** 褥子是本色麻布、被子是靛蓝土布、枕头是粗布，
    #  床板之上还要有一领草席 —— 四层，缺一层就读成一块水泥板。
    m_sheet = look.fabric(name + "_fsheet", base="#D6CFBE", weave=300.0,
                          sheen=0.45)
    m_quilt = look.fabric(name + "_fquilt", base="#2F3D57", weave=260.0,
                          sheen=0.30)
    m_matt = look.straw_mat(name + "_fmat", base="#BCA76E", stripe=0.055)
    m_gauze = look.fabric(name + "_fgauze", base="#E8E4D8", weave=380.0,
                          sheen=0.55, fade=0.10)
    #  帐是纱：**必须半透明**，否则它就是一堵墙，把床挡死。
    _gb = m_gauze.node_tree.nodes.get("Principled BSDF")
    if _gb is not None:
        for _k in ("Alpha",):
            if _k in _gb.inputs:
                _gb.inputs[_k].default_value = 0.34
        try:
            m_gauze.blend_method = "BLEND"
            m_gauze.show_transparent_back = False
        except Exception:
            pass
    # **床是木头的，而且是好木头。** 红木/铁木：色偏红褐、木纹细而不乱、
    #  表面有用出来的包浆（粗糙度低、有一点反射）。原来太暗、Bump 太重，
    #  读出来是石头 —— 石床是给死人的，这是给活人的。
    m_wood = look.wood(name + "_fwood", dark="#3E1E12", light="#7C4322",
                       rough=0.52, grain=32.0, bump=0.12, wet=0.10)
    m_dark = look.plain(name + "_fdark", "#1C1710", rough=0.90)
    m_cloth = look.plain(name + "_fcloth", "#5A5C50", rough=0.96)
    m_clay = look.plain(name + "_fclay", "#6A5A48", rough=0.92)
    m_brick = look.plain(name + "_fbrick", "#5E4E42", rough=0.94)
    m_water = look.plain(name + "_fwater", "#161A18", rough=0.22, spec=0.35)
    m_paper = look.lantern_paper(name + "_fpaper", strength=0.9)
    mats = [m_floor, m_wood, m_dark, m_cloth, m_clay, m_brick, m_water, m_paper,
            m_inwall, m_red, m_porc, m_sheet, m_quilt, m_matt, m_gauze]
    MI = {k: i for i, k in enumerate(
        ["floor", "wood", "dark", "cloth", "clay", "brick", "water", "paper",
         "inwall", "red", "porc", "sheet", "quilt", "matt", "gauze"])}
    bm = bmesh.new()
    zf = z0 + 0.40                                     # 地面
    bay = w / 3.0
    # **夯土地面，不是砖。** 农村屋里是黏土夯实：整片、微潮、颜色偏黄褐，
    #  边角被扫帚扫出一道浅弧。砖石只在门口踏步和院子里。
    bm_box(bm, (0, 0, zf - 0.015), (w - 0.26, d - 0.26, 0.03), MI["floor"])
    # 门口两块踏步石（进出踩出来的那两块）
    for _k in (-1, 1):
        bm_box(bm, (_k * 0.45, d * 0.5 - 0.45, zf + 0.012),
               (0.86, 0.55, 0.05), MI["clay"])
    # 内墙抹灰：贴着外墙内表面的一层（比外墙亮、没有雨痕、没有勒脚）
    for (cx, cy, sx_, sy_) in ((0, d * 0.5 - 0.095, w - 0.24, 0.03),
                               (0, -d * 0.5 + 0.095, w - 0.24, 0.03),
                               (w * 0.5 - 0.095, 0, 0.03, d - 0.24),
                               (-w * 0.5 + 0.095, 0, 0.03, d - 0.24)):
        bm_box(bm, (cx, cy, zf + (h - 0.42) * 0.5),
               (sx_, sy_, h - 0.42), MI["inwall"])
    # ---- 明间：条案 + 八仙桌 + 两条长凳 + 中堂画 + 油灯 ----------------
    bm_box(bm, (0, -d * 0.5 + 0.45, zf + 0.46), (2.4, 0.42, 0.92), MI["wood"])
    bm_box(bm, (0, -d * 0.5 + 0.45, zf + 0.94), (2.5, 0.50, 0.06), MI["wood"])
    bm_box(bm, (0, -d * 0.5 + 0.12, zf + 1.62), (0.86, 0.04, 1.14), MI["wood"])
    #  中堂画是绢本，不是灯 —— 上一版借了 paper 的材质槽，整幅画在发光。
    bm_box(bm, (0, -d * 0.5 + 0.16, zf + 1.62), (0.72, 0.03, 1.00), MI["porc"])
    bm_box(bm, (0, 0.10, zf + 0.42), (0.96, 0.96, 0.06), MI["wood"])   # 桌面
    for sx in (-1, 1):
        for sy in (-1, 1):
            bm_box(bm, (sx * 0.42, 0.10 + sy * 0.42, zf + 0.21),
                   (0.07, 0.07, 0.42), MI["wood"])
    for sy in (-1, 1):                                 # 两条长凳
        bm_box(bm, (0, 0.10 + sy * 0.78, zf + 0.24), (1.70, 0.28, 0.05),
               MI["wood"])
        for sx in (-1, 1):
            bm_box(bm, (sx * 0.70, 0.10 + sy * 0.78, zf + 0.11),
                   (0.07, 0.24, 0.22), MI["wood"])
    # 油灯：灯座 + 灯盏 + 一点火（自发光）
    bm_box(bm, (0.26, 0.10, zf + 0.53), (0.10, 0.10, 0.16), MI["wood"])
    bm_ball(bm, (0.26, 0.10, zf + 0.64), (0.075, 0.075, 0.045), MI["paper"])
    # **屋里得有一盏灯，否则内景是一间黑屋子。** 灯芯用点光（不投影，
    # 免得灯座自己挡住自己），强度按 1/r² 给 —— 3 米外还有余量。
    bpy.ops.object.light_add(type="POINT")
    _ol = bpy.context.object
    _ol.name = name + "_oil_light"
    _ol.location = (0.26, 0.10, zf + 0.70)
    _ol.data.energy = 55.0
    _ol.data.color = srgb("#FFB268")[:3]
    _ol.data.shadow_soft_size = 0.05
    _ol.data.use_shadow = False
    # 阁楼板下的一层极弱补光：模拟从门与窗进来的天光
    bpy.ops.object.light_add(type="AREA")
    _al = bpy.context.object
    _al.name = name + "_door_fill"
    _al.location = (0.0, d * 0.5 - 0.4, zf + 2.2)
    _al.data.shape = "RECTANGLE"
    _al.data.size, _al.data.size_y = 3.2, 1.6
    _al.data.energy = 220.0
    _al.data.color = srgb("#DCE8F2")[:3]
    look_at(_al, (0.0, 0.0, zf + 0.6))
    # ---- 生活痕迹：碗筷、茶壶、被子、枕头、锅、水桶、对联 ----------------
    #  **"有人住"不靠家具数量，靠这些用过的东西。** 一间摆满家具但没有
    #  一只碗的屋子，读出来是样板间或者废弃屋。
    for _i, _bx in enumerate((-0.26, 0.0, 0.26)):
        bm_ball(bm, (_bx, 0.10, zf + 0.475), (0.062, 0.062, 0.028),
                MI["porc"])
    bm_box(bm, (0.62, 0.10, zf + 0.50), (0.10, 0.10, 0.13), MI["clay"])   # 茶壶
    bm_box(bm, (0.62, 0.055, zf + 0.56), (0.03, 0.06, 0.02), MI["clay"])
    # 门两侧的对联（红的，一眼就是"住着人家"）
    for _sx in (-1, 1):
        bm_box(bm, (_sx * 1.02, d * 0.5 - 0.02, zf + 1.72),
               (0.20, 0.02, 1.30), 9)
    kx = -bay          # 灶间在次间（后面还要用）
    # ---- 家具：茶桌椅子（喝茶引水）+ 梳妆台 + 衣柜 ---------------------
    #  《鲁班经》八仙桌高 2 尺 5 ≈ 0.69 m，传世方桌多做 1 m 见方 / 0.85 m 高。
    furniture_set(name + "_hall", (0.0, d * 0.5 - 2.20, zf), seed=seed,
                  kind="tea")
    #  **主卧（后堂东）**：长辈住，床 + 梳妆台 + 衣柜；净宽按轴线扣墙厚。
    #  **次卧（东次间后）**：晚辈住，小床 + 衣柜。
    furniture_set(name + "_master", (bay - 0.55, -2.10, zf),
                  seed=seed + 7, kind="bedroom")
    furniture_set(name + "_study", (-bay, -1.35, zf), seed=seed + 11,
                  kind="study")

    # ---- 用过的东西：扫帚、扁担、竹篮、坛子、辣椒串、灶膛火 ------------
    #  「一点活人的气味都没有」—— 缺的不是家具，是**用过**的痕迹：
    #  靠在门后的扁担、墙角的腌菜坛、门口挂的干辣椒、灶膛里还没灭的火。
    _lean = d * 0.5 - 0.30
    bm_box(bm, (1.55, _lean, zf + 0.86), (0.045, 0.045, 1.70), MI["wood"],
           rot=(0.12, 0, 0.05))                     # 扁担（靠着墙）
    bm_box(bm, (-1.62, _lean - 0.05, zf + 0.55), (0.05, 0.05, 1.10), MI["wood"],
           rot=(0.10, 0, -0.08))                    # 扫帚杆
    for _k in range(4):                            # 扫帚头（散开的竹梢）
        bm_box(bm, (-1.62 + (_k - 1.5) * 0.05, _lean - 0.05, zf + 0.10),
               (0.045, 0.05, 0.24), 4, rot=(0.25, 0, (_k - 1.5) * 0.16))
    bm_ball(bm, (-1.10, -1.05, zf + 0.30), (0.20, 0.20, 0.30), MI["clay"])
    bm_ball(bm, (-1.10, -1.05, zf + 0.58), (0.09, 0.09, 0.05), MI["clay"])
    for _k in range(3):                            # 门口挂的干辣椒（三串）
        _cx = 1.95 + _k * 0.22
        for _j in range(5):
            bm_box(bm, (_cx, d * 0.5 - 0.16, zf + 1.55 - _j * 0.12),
                   (0.05, 0.05, 0.09), 9)
    bm_ball(bm, (kx + 1.05, -1.2, zf + 0.74), (0.13, 0.13, 0.04), MI["clay"])
    # 灶膛里的火：一小块自发光 + 一盏暖点光（照到灶台前沿）
    bm_box(bm, (kx, -2.32, zf + 0.30), (0.34, 0.16, 0.20), MI["paper"])
    bpy.ops.object.light_add(type="POINT")
    _fl = bpy.context.object
    _fl.name = name + "_stove_fire"
    _fl.location = (kx, -2.30, zf + 0.34)
    _fl.data.energy = 18.0
    _fl.data.color = srgb("#FF7A33")[:3]
    _fl.data.shadow_soft_size = 0.08
    _fl.data.use_shadow = False

    # ---- 东次间：架子床 + 衣柜 -----------------------------------------
    #  **架子床（四柱床）**，查到的构造：
    #    · 四角立柱、上承床顶（俗称"承尘"），顶下周匝装楣板与倒挂牙子；
    #    · 床面**两侧和后面**装围栏，用小块木料榫接成几何纹样；
    #    · 床屉在南方是**棕绳 + 藤席**（不是硬板），所以能"陷"下去一点。
    #  尺寸：床面 1.42 × 2.05，床面高 0.48，柱高 2.15。
    #  **床面离地 70 厘米 —— 这是农村的实用尺寸：床下要空着，防蛇鼠、
    #  也防地气（江南潮湿，贴地睡要落病）。上床靠前面一级踏步。**
    #  **农村架子床：长 2.2 米、宽 1.5 米**（1.8 也有，这里取 1.5）
    #  **床靠东墙**：床中心往墙挪，入口长边朝房间中央(-x) —— 原来入口朝墙，
    #  脚凳外侧只剩 0.45 米，人连站的地方都没有。
    #  **床靠墙、床头靠实墙**：次间面阔只有 3.30 米，床宽 1.50 贴山墙，
    #  床头(y=-2.9) 贴后墙；后间进深 4.4 米，床放进去刚好"藏风聚气"。
    bx = bay + 0.62
    bw, bd = 1.50, 2.20
    bz = zf + 0.70
    _leg_h = 0.70 - 0.16 - 0.13          # 大边 0.16 + 牙板 0.13 之上才是床面
    _by = -2.95
    # **床要离地。** 四条床腿 + 牙板把大边架到 0.48 米高；
    #  床前再加一级踏步 —— 架子床本来就是"上床"的，不是往地上一躺。
    for _sx in (-1, 1):
        for _sy in (-1, 1):
            bm_box(bm, (bx + _sx * (bw * 0.5 - 0.13),
                        _by + _sy * (bd * 0.5 - 0.13), zf + _leg_h * 0.5),
                   (0.12, 0.12, _leg_h), MI["wood"])
    # 牙板：三面，紧贴大边之下
    for _sy in (-1, 1):
        bm_box(bm, (bx, _by + _sy * (bd * 0.5 - 0.06), bz - 0.26),
               (bw - 0.10, 0.05, 0.13), MI["wood"])
    for _sx in (-1, 1):
        bm_box(bm, (bx + _sx * (bw * 0.5 - 0.06), _by, bz - 0.26),
               (0.05, bd - 0.10, 0.13), MI["wood"])
    # 踏步：**两级**。70 厘米的床，一级上不去；农村的踏步多是两块厚板叠起来。
    #  **床前脚踏是一条脚凳（踏凳），不是楼梯台阶。** 一级：凳面 +
    #  束腰 + 牙条 + 四条腿，沿床长边 2.2 米，高 0.38（床面 0.70 一步上去）。
    _tx = bx - bw * 0.5 - 0.40
    _tz = zf + 0.38
    bm_box(bm, (_tx, _by, _tz), (0.46, bd, 0.06), MI["wood"])
    bm_box(bm, (_tx, _by, _tz - 0.055), (0.42, bd - 0.06, 0.05), MI["wood"])
    bm_box(bm, (_tx, _by, _tz - 0.10), (0.44, bd - 0.10, 0.04), MI["wood"])
    for _yy in (-bd * 0.42, bd * 0.42):
        for _xx in (-0.15, 0.15):
            bm_box(bm, (_tx + _xx, _by + _yy, zf + 0.19),
                   (0.09, 0.09, 0.38 - 0.09), MI["wood"])
    # 大边 + 棕屉 + 席
    bm_box(bm, (bx, _by, bz - 0.11), (bw, bd, 0.16), MI["wood"])
    bm_box(bm, (bx, _by, bz - 0.015), (bw - 0.14, bd - 0.14, 0.035), MI["matt"])
    # 四角立柱
    for _sx in (-1, 1):
        for _sy in (-1, 1):
            bm_box(bm, (bx + _sx * (bw * 0.5 - 0.06),
                        _by + _sy * (bd * 0.5 - 0.06), bz + 0.84),
                   (0.09, 0.09, 1.62), MI["wood"])
    # 床顶（承尘）+ 四面楣板
    bm_box(bm, (bx, _by, bz + 1.65), (bw + 0.16, bd + 0.16, 0.07), MI["wood"])
    for _sy in (-1, 1):
        bm_box(bm, (bx, _by + _sy * (bd * 0.5 + 0.04), bz + 1.44),
               (bw + 0.16, 0.05, 0.32), MI["wood"])
    for _sx in (-1, 1):
        bm_box(bm, (bx + _sx * (bw * 0.5 + 0.04), _by, bz + 1.44),
               (0.05, bd + 0.16, 0.32), MI["wood"])
    #  **三面围栏 = 两条短边（床头/床尾）+ 靠墙的长边(-x)**；
    #  另一条长边(+x)敞开 —— 人从那里上床，脚踏贴着它。
    _rx = bx + bw * 0.5 - 0.10
    for _k in range(9):
        bm_box(bm, (_rx, _by - bd * 0.42 + _k * (bd * 0.84 / 8), bz + 0.42),
               (0.035, 0.04, 0.66), MI["wood"])
    for _zz in (0.12, 0.74):
        bm_box(bm, (_rx, _by, bz + _zz), (0.05, bd - 0.14, 0.06), MI["wood"])
    for _sy in (-1, 1):
        _ry = _by + _sy * (bd * 0.5 - 0.10)
        for _k in range(7):
            bm_box(bm, (bx - bw * 0.42 + _k * (bw * 0.84 / 6), _ry,
                        bz + 0.42), (0.04, 0.035, 0.66), MI["wood"])
        for _zz in (0.12, 0.74):
            bm_box(bm, (bx, _ry, bz + _zz), (bw - 0.14, 0.05, 0.06), MI["wood"])
    # ---- 被褥三件，各有各的结构 ----------------------------------------
    #  ① **褥单**：薄（1.5 厘米）、铺满床屉、四边**包过床沿垂下来** 8 厘米；
    #  ② **被子**：厚 16 厘米、中间塌、四角往下搭、被头翻出一道布里；
    #  ③ **枕头**：布囊，中间压出凹（sag），不是一块砖。
    _drape(bm, bx, _by + 0.04, bw - 0.06, bd - 0.20, bz + 0.055, 0.016,
           MI["sheet"], nx=16, ny=14, folds=0.006, freq=(7.0, 5.0),
           sag=0.004, drop=0.075, lift=0.0, seed=3)
    _drape(bm, bx, _by - 0.40, 1.14, 0.96, bz + 0.13, 0.155,
           MI["quilt"], nx=14, ny=11, folds=0.026, freq=(9.5, 6.0),
           sag=0.030, drop=0.085, lift=0.012, seed=7)
    # 被头：翻出来的本色布里（一道卷边，不是一块平板）
    _drape(bm, bx, _by - 0.10, 1.12, 0.24, bz + 0.145, 0.075,
           MI["sheet"], nx=12, ny=4, folds=0.012, freq=(11.0, 3.0),
           sag=0.008, drop=0.02, lift=0.018, seed=11)
    # 枕头：**布囊，不是砖。** 压扁的椭球 + 底面压平 + 中间一道压痕；
    # 方盒子怎么调材质都不像枕头，问题在轮廓。
    _pz = bz + 0.105
    bm_ball(bm, (bx, _by - 0.55, _pz + 0.045), (0.35, 0.175, 0.085),
            MI["sheet"], seg=18, ring=12)
    # 底面压平：把低于床面的点抬回去（枕在床上的那一面是平的）
    for _v in bm.verts:
        if (_v.co.z < _pz and abs(_v.co.x - bx) < 0.37
                and abs(_v.co.y - (_by - 0.55)) < 0.20):
            _v.co.z = _pz
    # 中间压痕：一道浅凹
    bm_box(bm, (bx, _by - 0.55, _pz + 0.132), (0.34, 0.09, 0.012),
           MI["sheet"])
    # ---- 帐子：三面垂幔（网格 + 竖褶），前面敞开 -------------------------
    #  帐是**纱**，不做成板：13 列 × 4 行的网格，横向按 sin 起竖褶，
    #  下沿比床面高 12 厘米。半透明材质由上面的 m_gauze 负责。
    _nz_top = bz + 1.54
    _nz_bot = bz + 0.14
    _ncol, _nrow = 13, 4

    def _hung(px, py, ux, uy, length, wob):
        prev = None
        for _c in range(_ncol + 1):
            _t = _c / _ncol
            col = []
            for _r in range(_nrow + 1):
                _v = _r / _nrow
                _off = wob * math.sin(_c * 1.55) * (0.25 + 0.75 * _v)
                col.append(bm.verts.new((px + ux * length * _t + _off * -uy,
                                         py + uy * length * _t + _off * ux,
                                         _nz_top - (_nz_top - _nz_bot) * _v)))
            if prev is not None:
                for _r in range(_nrow):
                    try:
                        _f = bm.faces.new((prev[_r], col[_r], col[_r + 1],
                                           prev[_r + 1]))
                        _f.material_index = MI["gauze"]
                    except ValueError:
                        pass
            prev = col

    _hung(bx + bw * 0.5 + 0.01, _by - bd * 0.5, 0.0, 1.0, bd, 0.030)   # 靠墙长边
    for _sy in (-1, 1):                                                # 两条短边
        _hung(bx - bw * 0.5, _by + _sy * (bd * 0.5 + 0.01), 1.0, 0.0,
              bw, 0.026)

    bm_box(bm, (bx + 0.2, _by - bd * 0.5 - 0.45, zf + 0.90),
           (0.90, 0.52, 1.80), MI["wood"])           # 衣柜（床尾，不挡入口）

    # 西次间是书房：书桌、书架由 furniture_set(kind="study") 建。
    bm_finish(bm, name + "_furn", mats)


def farmhouse(name, at, w=10.45, d=8.8, h=3.08, rz=0.0, seed=0, yard=True,
              interior=True):
    """江南农家院：**三开间正屋 + 穿斗梁架 + 天井 + 厢房 + 院墙**。

    上一版 5.4 × 7.0 米（38 平米），而一个 1.8 米的人站在门前，门只有他
    一个半宽 —— 房子是"棚"不是"院"。真实尺度：
      · 正屋 面阔三间 11.4 米（每间 3.6–3.8）、进深 8.0 米 → **91 平米**
      · 檐高 3.2、脊高 5.2 —— 三个人叠起来才够脊
      · 院子（天井）8 × 5 米，两厢各 3.0 × 4.2 米 → 全院约 200 平米
    内部不是空的：**穿斗式梁架**（七柱三穿）、中堂开敞、两侧厢房有隔墙。
    """
    rnd = random.Random(seed)
    m_stone = look.stone_ext(name + "_stone", base="#6E6A5E", damp=0.42)
    m_wall = look.plaster_ext(name + "_wall", base="#DCD8CA", grime=0.55,
                              streaks=0.40, damp=0.45)
    m_wood = look.wood(name + "_wood", dark="#2A1E14", light="#5A4326",
                       rough=0.72, grain=16.0, bump=0.5, wet=0.05)
    m_door = look.wood(name + "_door", dark="#2E2117", light="#5E452B",
                       rough=0.70, grain=11.0, bump=0.6)
    m_tile = look.roof_tile(name + "_tile", base="#2E3230", moss=0.32)
    m_tile2 = look.roof_tile(name + "_tile2", base="#3A3E3A", moss=0.24)
    m_glow = look.lantern_paper(name + "_glow", strength=1.6)
    m_ground = mat(name + "_yard", "#57503F", rough=0.94)
    #  **内墙是白灰，外墙才带雨痕。** 隔墙、屏门边的墙面用这一套。
    m_inwall = look.limewash(name + "_inwall", base="#EFEBDD", rough=0.96,
                             tooth=120.0)
    if os.environ.get("WOOD_DEBUG") == "1":      # 诊断：把木作染绿，看它到底在哪
        m_wood = look.plain(name + "_wood_dbg", "#00FF00", rough=0.9)
    m_porc = look.plain(name + "_porc", "#CFC9BC", rough=0.30, spec=0.52)
    mats = [m_stone, m_wall, m_wood, m_door, m_tile, m_tile2, m_glow, m_ground,
            m_inwall, m_porc]
    MI = {"stone": 0, "wall": 1, "wood": 2, "door": 3, "tile": 4, "tile2": 5,
          "glow": 6, "ground": 7, "inwall": 8, "porc": 9}
    bm = bmesh.new()
    z0 = 0.150
    # ---- 轴线尺寸 vs 净尺寸（1:1 的关键）-------------------------------
    #  《营造法原》的面阔/进深是**柱中线到柱中线**的轴线尺寸：
    #    “凡四柱所围之面积称为间；间之横向称面阔、纵向称进深。”
    #  房间能用的**净宽**要扣掉墙厚/柱径：净 = 轴线 − 墙厚(0.14) − 柱半径。
    #  之前我拿轴线 3.30 当净宽用，床 1.50 + 脚凳 0.46 一放就顶墙。
    _WALL_T = 0.14
    _bay_axis = w / 3.0                      # 轴线面阔（明间 3.85 / 次间 3.30）
    _bay_clear = _bay_axis - _WALL_T         # 房间净宽

    # ---- 台基 ------------------------------------------------------------
    bm_box(bm, (0, 0, z0 + 0.20), (w + 1.0, d + 1.0, 0.40), MI["stone"])

    # ---- 穿斗式梁架：七柱（沿面阔）× 三柱（沿进深）----------------------
    #  柱网就是这间屋子的骨头：3.6 米一间，柱径 18 厘米，柱下有石础。
    # **柱立在"间"的分界上，不立在门当中。** 三开间 = 四根檐柱
    #  （x = −5.7 / −1.9 / +1.9 / +5.7）；七根均分会在明间正中立一根，
    #  正好把大门劈成两半 —— 那是牌坊，不是住屋。
    nx, ny = 4, 3
    px_list = [-w * 0.5 + i * (w / (nx - 1)) for i in range(nx)]
    py_list = [-d * 0.5 + j * (d / (ny - 1)) for j in range(ny)]
    ph = h
    for px in px_list:
        for py in py_list:
            bm_box(bm, (px, py, z0 + 0.40 + 0.09), (0.32, 0.32, 0.18),
                   MI["stone"])
            bm_box(bm, (px, py, z0 + 0.40 + 0.18 + ph * 0.5),
                   (0.18, 0.18, ph), MI["wood"])
    # 穿枋：沿面阔 **两道**、沿进深两道 —— 把柱串起来。
    #  **1.05 米那道是错的**：那是长凳的高度，等于在屋里横一根梁，人得低头。
    #  真穿枋在 2.30 与柱头（ph+0.30）两档。
    for py in py_list:
        for zz in (2.30, ph + 0.30):
            bm_box(bm, (0, py, z0 + 0.40 + zz), (w + 0.2, 0.14, 0.16), MI["wood"])
    for px in px_list:
        for zz in (2.30, ph + 0.30):
            bm_box(bm, (px, 0, z0 + 0.40 + zz), (0.14, d + 0.2, 0.16), MI["wood"])

    # ---- 围护：前檐墙（门窗）+ 后墙 + 两山墙 ------------------------------
    tw = 0.14
    hh = ph - 0.06
    for sx in (-1, 1):                               # 山墙
        bm_box(bm, (sx * (w * 0.5 - tw * 0.5), 0, z0 + 0.40 + hh * 0.5),
               (tw, d, hh), MI["wall"])
    bm_box(bm, (0, -d * 0.5 + tw * 0.5, z0 + 0.40 + hh * 0.5),
           (w, tw, hh), MI["wall"])                  # 后墙
    # 前檐墙：中间明间开大门，两边次间开窗
    bay = w / 3.0
    for i, cx in enumerate((-bay, bay)):             # 两个次间：窗
        bm_box(bm, (cx, d * 0.5 - tw * 0.5, z0 + 0.40 + hh * 0.5),
               (bay - 0.30, tw, hh), MI["wall"])
        for gy in (-0.26, 0.0, 0.26):
            bm_box(bm, (cx, d * 0.5 - 0.03, z0 + 0.40 + 1.55 + gy),
                   (bay * 0.62, 0.05, 0.04), MI["wood"])
        for gx in (-0.55, -0.28, 0.0, 0.28, 0.55):
            bm_box(bm, (cx + gx, d * 0.5 - 0.03, z0 + 0.40 + 1.55),
                   (0.04, 0.05, 0.86), MI["wood"])
        bm_box(bm, (cx, d * 0.5 - 0.10, z0 + 0.40 + 1.55),
               (bay * 0.66, 0.06, 0.90), MI["glow"])
    # 明间：门洞 + 两扇板门 + 门楣
    #  **门洞两侧必须有墙**，否则门板就是飘在空处，正屋正面缺一大块。
    #  墙段从门边 dw/2 一直铺到次间墙边（bay - 0.15）。
    dw = 1.55
    _seg = (bay - 0.15) - dw * 0.5
    for _sx in (-1, 1):
        bm_box(bm, (_sx * (dw * 0.5 + _seg * 0.5),
                    d * 0.5 - tw * 0.5, z0 + 0.40 + hh * 0.5),
               (_seg, tw, hh), MI["wall"])
    bm_box(bm, (0, d * 0.5 - tw * 0.5, z0 + 0.40 + hh - 0.26),
           (dw, tw, 0.52), MI["wall"])
    for sx in (-1, 1):
        bm_box(bm, (sx * dw * 0.25, d * 0.5 - 0.12, z0 + 0.40 + 1.15),
               (dw * 0.47, 0.08, 2.26), MI["door"])
    bm_box(bm, (0, d * 0.5 - 0.10, z0 + 0.40 + 2.36), (dw + 0.55, 0.14, 0.20),
           MI["wood"])
    bm_box(bm, (0, d * 0.5 - 0.10, z0 + 0.40 + 0.06), (dw, 0.12, 0.12),
           MI["stone"])

    # ---- 屏门：门内一道四扇屏门，把前堂与后室分开 ----------------------
    #  「厅堂内部随着使用目的不同，用传统的罩、木鬲扇、屏门等自由分隔」
    #  没有这道屏门，十一米进深就是一个大通间 —— 那是仓库，不是住家。
    #  **屏门在屋子中段，不在门口。** 放 d/2−1.35 只留 1.35 米前堂，
    #  人一进门就贴脸。真布局：前堂进深 3.5–4 米（待客），后室 3.5 米（起居）。
    _sym = 0.10
    #  四扇屏门：中间两扇是**开着**的 —— 屏门本来就用来开合的，
    #  封死就成了一道隔墙，人进不去后室。
    for _k in ((-1, 1) if os.environ.get("SCREEN", "1") == "1" else ()):
        bm_box(bm, (_k * 1.35, _sym, z0 + 0.40 + 1.30),
               (0.88, 0.07, 2.60), MI["wood"])
    bm_box(bm, (0, _sym, z0 + 0.40 + 2.66), (3.70, 0.14, 0.16), MI["wood"])
    for _k in (-1, 1):                      # 门轴立柱
        bm_box(bm, (_k * 0.90, _sym, z0 + 0.40 + 1.30),
               (0.07, 0.10, 2.58), MI["wood"])

    # ---- 内部：隔墙把三间分开，**墙上必须开门洞** ------------------------
    #  上一版是两片整墙把厢房封死 —— 从明间根本走不进去，家具再全也看不见。
    #  每道墙分三段：前段、后段、门楣上方，中间留 0.95 × 2.05 的门洞。
    #  **次间横向隔断**：8.8 米进深是一整间太浪费，在 y=0 处再隔一道，
    #  前间起居、后间卧室 —— 卧室 3.3 × 4.4 米 ≈ 14.5 平米，合"寸有所长"。
    for _sx0 in (-1, 1):
        bm_box(bm, (_sx0 * bay, 0.0, z0 + 0.40 + hh * 0.5),
               (bay - 0.20, 0.10, hh * 0.86), MI["inwall"])
        bm_box(bm, (_sx0 * bay, 0.0, z0 + 0.40 + 1.05),
               (0.85, 0.12, 2.10), MI["door"])

    for sx in (-1, 1):
        _dx = sx * bay * 0.5
        _dw, _dh2 = 0.95, 2.05
        _yd = 0.6                                   # 门洞开在墙中偏前
        for _seg in ((-(d - 0.3) * 0.5, (_yd - _dw * 0.5) - (-(d - 0.3) * 0.5)),
                     (_yd + _dw * 0.5, (d - 0.3) * 0.5 - (_yd + _dw * 0.5))):
            _y0s, _len = _seg
            if _len <= 0.01:
                continue
            bm_box(bm, (_dx, _y0s + _len * 0.5, z0 + 0.40 + hh * 0.5),
                   (0.10, _len, hh * 0.86), MI["inwall"])
        bm_box(bm, (_dx, _yd, z0 + 0.40 + _dh2 + (hh * 0.86 - _dh2) * 0.5),
               (0.10, _dw, hh * 0.86 - _dh2), MI["inwall"])
    # 阁楼板：柱高 4.3 处一层楼板（江南民居多带阁楼，兼作储物与隔热）
    # **阁楼板要能站人。** 0.72×ph = 2.30 米净高，抬不起头；江南民居的
    # 阁楼净高在 2.5–2.7 之间，上面才放得下粮、放得下床。
    bm_box(bm, (0, 0, z0 + 0.40 + 2.95), (w - 0.4, d - 0.4, 0.09),
           MI["wood"])

    # ---- 屋顶：望板 + 半圆瓦垄 + 脊 ---------------------------------------
    ov, rise = 0.60, d * 0.36
    eave_z = z0 + 0.40 + ph + 0.14
    for sgn in (1, -1):
        L = math.hypot(d * 0.5 + ov, rise)
        ang = math.atan2(rise, d * 0.5 + ov)
        cy = sgn * (d * 0.25 + ov * 0.5)
        cz = eave_z + rise * 0.5
        bm_box(bm, (0, cy, cz), (w + ov * 2.0, L, 0.07), MI["tile"],
               rot=(-ang * sgn, 0, 0))
        nx_t = int((w + ov * 2.0) / 0.20)
        for i in range(nx_t):
            px = -w * 0.5 - ov + 0.10 + i * 0.20
            _r = bmesh.ops.create_cone(bm, cap_ends=True, segments=6,
                                       radius1=0.054, radius2=0.054,
                                       depth=L * 0.98)
            _M = (Matrix.Translation((px, cy, cz + 0.032))
                  @ Matrix.Rotation(math.pi * 0.5 - ang * sgn, 4, "X"))
            bmesh.ops.transform(bm, matrix=_M, verts=[v for v in _r["verts"]])
            for _f in {f for v in _r["verts"] for f in v.link_faces}:
                _f.material_index = MI["tile2"] if i % 2 else MI["tile"]
        # 椽：**按 0.38 米一道排满**（江南椽子断面半圆、间距一尺二）
        for i in range(int(w / 0.38)):
            px = -w * 0.5 + 0.19 + i * 0.38
            bm_box(bm, (px, sgn * (d * 0.5 + ov * 0.42), eave_z - 0.07),
                   (0.08, ov * 0.9, 0.08), MI["wood"], rot=(-ang * sgn, 0, 0))
        # 檩条：**柱顶承檩，檩上铺椽。** 每坡三道，间距 1.2 米（江南檩距一丈
        # 三尺约 1.2 m），圆檩 Ø0.16 —— 这是"穿斗式"的定义，不能省。
        for _f in (0.30, 0.62, 0.92):
            _py = sgn * (d * 0.5 + ov) * _f
            _pz = eave_z + rise * (1.0 - _f) - 0.09
            _r = bmesh.ops.create_cone(bm, cap_ends=True, segments=8,
                                       radius1=0.08, radius2=0.08, depth=w + 1.2)
            _M = Matrix.Translation((0, _py, _pz)) @ Matrix.Rotation(math.pi * 0.5, 4, "Y")
            bmesh.ops.transform(bm, matrix=_M, verts=[v for v in _r["verts"]])
            for _fc in {f for v in _r["verts"] for f in v.link_faces}:
                _fc.material_index = MI["wood"]
        # 瓦当与滴水：檐口那一排小圆头 + 下垂的尖舌（江南屋檐的边）
        for i in range(int((w + ov * 2) / 0.19)):
            px = -w * 0.5 - ov + 0.095 + i * 0.19
            bm_box(bm, (px, sgn * (d * 0.5 + ov) + sgn * 0.02, eave_z - 0.03),
                   (0.13, 0.07, 0.10), MI["tile2"], rot=(-ang * sgn, 0, 0))
            bm_box(bm, (px, sgn * (d * 0.5 + ov) + sgn * 0.05, eave_z - 0.11),
                   (0.11, 0.02, 0.12), MI["tile"], rot=(-ang * sgn, 0, 0))
    bm_box(bm, (0, 0, eave_z + rise + 0.06), (w + 1.2, 0.28, 0.22), MI["tile2"])
    for sgn in (-1, 1):
        bm_box(bm, (sgn * (w * 0.5 + 0.58), 0, eave_z + rise + 0.22),
               (0.48, 0.24, 0.30), MI["tile2"], rot=(0, sgn * 0.5, 0))
    for sx in (-1, 1):                               # 山墙三角
        x0_, x1_ = sx * (w * 0.5 - 0.09), sx * (w * 0.5 + 0.02)
        A0 = bm.verts.new((x0_, -d * 0.5, eave_z - 0.03))
        B0 = bm.verts.new((x0_, d * 0.5, eave_z - 0.03))
        C0 = bm.verts.new((x0_, 0.0, eave_z + rise - 0.05))
        A1 = bm.verts.new((x1_, -d * 0.5, eave_z - 0.03))
        B1 = bm.verts.new((x1_, d * 0.5, eave_z - 0.03))
        C1 = bm.verts.new((x1_, 0.0, eave_z + rise - 0.05))
        for _f in ((A0, B0, C0), (A1, C1, B1),
                   (A0, C0, C1, A1), (C0, B0, B1, C1), (A0, A1, B1, B0)):
            try:
                _fc = bm.faces.new(_f)
                _fc.material_index = MI["wall"]
            except ValueError:
                pass

    # ---- 院子：天井 8×5、两厢 3.0×4.2、院墙 1.8、门楼 ---------------------
    if yard:
        yw, yh, yd = 0.32, 1.80, 6.4
        y0 = d * 0.5                                   # 正屋前檐
        for sx in (-1, 1):                             # 院墙
            bm_box(bm, (sx * (w * 0.5 - 0.2), y0 + yd * 0.5, z0 + yh * 0.5),
                   (yw, yd, yh), MI["wall"])
            bm_box(bm, (sx * (w * 0.5 - 0.2), y0 + yd * 0.5, z0 + yh + 0.07),
                   (yw + 0.24, yd + 0.1, 0.14), MI["tile"])
        bm_box(bm, (0, y0 + yd, z0 + yh * 0.5), (w - 0.3, yw, yh), MI["wall"])
        bm_box(bm, (0, y0 + yd, z0 + yh + 0.07), (w - 0.1, yw + 0.24, 0.14),
               MI["tile"])
        # 两厢：各 3.0 × 4.2，贴着东西院墙 —— **西厢是厨房，东厢是柴房**。
        #  一间空屋子不算"建出来"；厢房要有灶、案板、水缸、柴垛、农具。
        for sx in (-1, 1):
            cw, cd = 3.0, 4.2
            cx = sx * (w * 0.5 - 0.2 - cw * 0.5 - 0.16)
            cy = y0 + yd * 0.5
            bm_box(bm, (cx, cy, z0 + 0.12), (cw + 0.4, cd + 0.4, 0.24),
                   MI["stone"])
            bm_box(bm, (cx, cy, z0 + 0.24 + 1.5), (cw, cd, 3.0), MI["wall"])
            for py in (-cd * 0.5, cd * 0.5):
                bm_box(bm, (cx + sx * cw * 0.5, cy + py, z0 + 0.24 + 1.5),
                       (0.18, 0.18, 3.0), MI["wood"])
            _rv = 1.1
            for sgn in (1, -1):
                L = math.hypot(cd * 0.5 + 0.4, _rv)
                ang = math.atan2(_rv, cd * 0.5 + 0.4)
                bm_box(bm, (cx, cy + sgn * (cd * 0.25 + 0.2),
                            z0 + 0.24 + 3.0 + _rv * 0.5),
                       (cw + 0.8, L, 0.08), MI["tile"],
                       rot=(-ang * sgn, 0, 0))
        # ---- 西厢（厨房）：灶台 + 案板 + 碗架 + 水缸 --------------------
        _kx2 = -(w * 0.5 - 0.2 - 1.5 - 0.16)
        _ky2 = y0 + yd * 0.5
        bm_box(bm, (_kx2, _ky2 - 0.9, z0 + 0.24 + 0.36),
               (1.55, 0.80, 0.72), MI["stone"])                 # 灶台
        bm_box(bm, (_kx2, _ky2 - 0.9, z0 + 0.24 + 0.76),
               (1.62, 0.88, 0.08), MI["stone"])
        for _dx in (-0.38, 0.38):
            bm_ball(bm, (_kx2 + _dx, _ky2 - 0.9, z0 + 0.24 + 0.81),
                    (0.19, 0.19, 0.02), MI["ground"])
        bm_box(bm, (_kx2, _ky2 + 0.55, z0 + 0.24 + 0.42),
               (1.30, 0.62, 0.06), MI["wood"])                  # 案板
        for _sx2 in (-1, 1):
            bm_box(bm, (_kx2 + _sx2 * 0.56, _ky2 + 0.55, z0 + 0.24 + 0.21),
                   (0.07, 0.07, 0.42), MI["wood"])
        bm_box(bm, (_kx2 + 0.95, _ky2 + 1.35, z0 + 0.24 + 0.85),
               (1.10, 0.30, 0.06), MI["wood"])                  # 碗架两层
        bm_box(bm, (_kx2 + 0.95, _ky2 + 1.35, z0 + 0.24 + 1.25),
               (1.10, 0.30, 0.06), MI["wood"])
        for _j in range(3):
            bm_ball(bm, (_kx2 + 0.62 + _j * 0.30, _ky2 + 1.35,
                         z0 + 0.24 + 0.92), (0.08, 0.08, 0.03), MI["porc"])
        # ---- 东厢（柴房）：柴垛 + 农具 + 坛子 ---------------------------
        _cx2 = (w * 0.5 - 0.2 - 1.5 - 0.16)
        for _lv in range(4):
            for _j in range(4):
                bm_box(bm, (_cx2 - 0.55 + _j * 0.30 + (0.15 if _lv % 2 else 0),
                            _ky2 - 0.6, z0 + 0.34 + 0.22 * _lv),
                       (0.26, 0.85, 0.20), MI["wood"],
                       rot=(0, 0, 0.03 * (_j % 2)))
        bm_box(bm, (_cx2 + 1.15, _ky2 + 1.10, z0 + 0.24 + 0.85),
               (0.05, 0.05, 1.70), MI["wood"], rot=(0.10, 0, 0.10))   # 锄头柄
        bm_box(bm, (_cx2 + 1.15, _ky2 + 1.02, z0 + 0.30),
               (0.30, 0.08, 0.22), MI["stone"])                      # 锄头
        bm_ball(bm, (_cx2 - 1.0, _ky2 + 1.30, z0 + 0.42),
                (0.26, 0.26, 0.28), MI["stone"])                     # 坛子

        # 门楼：南墙正中
        # **台门（门屋）：院墙正中鼓起一间小屋，比院墙高一截。**
        #  石库门框 + 两扇黑漆板门（半开）+ 门槛 + 门枕石 + 门楣匾额，
        #  上头一片自己的瓦顶 —— 它不是墙上的一个洞，是一间屋子。
        gw, gh = 1.70, 2.55
        for sx in (-1, 1):                       # 石门框
            bm_box(bm, (sx * (gw * 0.5 + 0.22), y0 + yd, z0 + gh * 0.5),
                   (0.44, 0.62, gh), MI["stone"])
        bm_box(bm, (0, y0 + yd, z0 + gh + 0.12), (gw + 0.92, 0.62, 0.24),
               MI["stone"])                       # 门楣
        # 两扇板门，各开 42°
        for sx in (-1, 1):
            _ang2 = sx * 0.73
            bm_box(bm, (sx * (gw * 0.5 - 0.06), y0 + yd - 0.22, z0 + gh * 0.5),
                   (gw * 0.5, 0.08, gh - 0.16), MI["door"], rot=(0, 0, _ang2))
        bm_box(bm, (0, y0 + yd, z0 + 0.09), (gw + 0.6, 0.70, 0.18), MI["stone"])
        for sx in (-1, 1):                       # 门枕石
            bm_box(bm, (sx * (gw * 0.5 + 0.10), y0 + yd - 0.10, z0 + 0.30),
                   (0.34, 0.30, 0.40), MI["stone"])
        bm_box(bm, (0, y0 + yd - 0.02, z0 + gh + 0.02), (1.20, 0.06, 0.34),
               MI["wood"])                       # 匾额
        # 门屋的瓦顶：两坡，比院墙高一截，出挑 0.5
        #  瓦顶必须**压在门楣上**，中间不能留缝（上一版悬空了 18 厘米）
        _grise = 0.50
        for sgn in (1, -1):
            L = math.hypot(0.55 + 0.5, _grise)
            _ang3 = math.atan2(_grise, 1.05)
            bm_box(bm, (0, y0 + yd + sgn * 0.28, z0 + gh + 0.14 + _grise * 0.5),
                   (gw + 2.1, L, 0.10), MI["tile"], rot=(-_ang3 * sgn, 0, 0))
        bm_box(bm, (0, y0 + yd, z0 + gh + 0.14 + _grise + 0.03),
               (gw + 2.2, 0.16, 0.12), MI["tile2"])
        # 天井铺石板（一尺见方，缝 1 厘米）——"室内外都铺石板，防潮"
        _sx0, _sy0, _st = -w * 0.5 + 0.45, y0 + 0.30, 0.58
        _n_x = int((w - 0.9) / _st)
        _n_y = int((yd - 0.6) / _st)
        for _mi in range(_n_x):
            for _mj in range(_n_y):
                bm_box(bm, (_sx0 + _st * (_mi + 0.5), _sy0 + _st * (_mj + 0.5),
                            z0 + 0.018),
                       (_st - 0.012, _st - 0.012, 0.036), MI["stone"])
        # 院墙漏窗：两个方洞（"为了通风，多在院墙上开漏窗"）
        for _sx in (-1, 1):
            bm_box(bm, (_sx * (w * 0.5 - 0.2), y0 + yd * 0.55, z0 + 1.15),
                   (0.34, 0.36, 0.52), MI["ground"])
    # ---- 后堂 + 后天井 + 两侧连廊 ---------------------------------------
    #  完整的宅子是**一进一进往里走**：台门 → 天井 → 厢房 → 正厅 →
    #  后天井 → 后堂。少一进，它就是"一栋房加一个院"，不是宅子。
    _yb = -d * 0.5                      # 正厅后墙
    _yj = 3.2                           # 后天井进深
    _dh = 6.0                           # 后堂进深
    _y0b = _yb - _yj                    # 后堂前沿
    _y1b = _y0b - _dh                   # 后堂后墙
    _bh = h - 0.25                      # 后堂比正厅低 25 厘米（等级）
    # 后堂台基 + 墙
    bm_box(bm, (0, (_y0b + _y1b) * 0.5, z0 + 0.17),
           (w + 0.8, _dh + 0.8, 0.34), MI["stone"])
    bm_box(bm, (0, (_y0b + _y1b) * 0.5, z0 + 0.34 + _bh * 0.5),
           (w - 1.6, _dh - 0.4, _bh), MI["wall"])
    # 后堂前墙：中间一扇门、两侧各一窗（朝后天井）
    _dw2 = 1.20
    bm_box(bm, (0, _y0b - 0.05, z0 + 0.34 + 1.05), (_dw2, 0.10, 2.10),
           MI["door"])
    for _sx in (-1, 1):
        bm_box(bm, (_sx * (w * 0.28), _y0b - 0.05, z0 + 0.34 + 1.55),
               (1.10, 0.08, 0.80), MI["glow"])
        for _gx in (-0.4, 0.0, 0.4):
            bm_box(bm, (_sx * (w * 0.28) + _gx, _y0b - 0.02,
                        z0 + 0.34 + 1.55), (0.05, 0.06, 0.84), MI["wood"])
    # 后堂屋顶（两坡，出挑 0.5）
    _rise2 = (_dh - 0.4) * 0.34
    _ez2 = z0 + 0.34 + _bh + 0.10
    for _sgn in (1, -1):
        _L2 = math.hypot((_dh - 0.4) * 0.5 + 0.5, _rise2)
        _ang4 = math.atan2(_rise2, (_dh - 0.4) * 0.5 + 0.5)
        bm_box(bm, (0, (_y0b + _y1b) * 0.5 + _sgn * ((_dh - 0.4) * 0.25 + 0.25),
                    _ez2 + _rise2 * 0.5),
               (w - 1.0, _L2, 0.09), MI["tile"], rot=(-_ang4 * _sgn, 0, 0))
    bm_box(bm, (0, (_y0b + _y1b) * 0.5, _ez2 + _rise2 + 0.04),
           (w - 0.8, 0.20, 0.14), MI["tile2"])
    # 后天井：石板铺地
    _st2 = 0.56
    _n2x = int((w - 2.4) / _st2)
    _n2y = int(_yj / _st2)
    for _mi in range(_n2x):
        for _mj in range(_n2y):
            bm_box(bm, (-w * 0.5 + 1.2 + _st2 * (_mi + 0.5),
                        _yb - _st2 * (_mj + 0.5), z0 + 0.018),
                   (_st2 - 0.012, _st2 - 0.012, 0.036), MI["stone"])
    # 连廊：两侧各一条 1.5 米宽，单坡顶，把正厅与后堂接起来
    for _sx in (-1, 1):
        _lx = _sx * (w * 0.5 - 1.05)
        bm_box(bm, (_lx, _yb - _yj * 0.5, z0 + 0.032),
               (1.5, _yj, 0.045), MI["stone"])          # 廊道石板
        #  廊顶要过得了人：檐口 2.30、脊侧 2.55，单坡朝天井（"四水归堂"）
        _cr = 0.25
        _cang = math.atan2(_cr, _yj)
        bm_box(bm, (_lx, _yb - _yj * 0.5, z0 + 2.42),
               (1.5, math.hypot(_yj, _cr) * 1.02, 0.06), MI["tile"],
               rot=(0, 0, 0))
        for _k in range(2):                            # 两根廊柱，落到石板
            bm_box(bm, (_lx - _sx * 0.60, _yb - 0.8 - _k * 1.6, z0 + 1.20),
                   (0.14, 0.14, 2.40), MI["wood"])
        bm_box(bm, (_lx - _sx * 0.60, _yb - _yj * 0.5, z0 + 2.38),
               (0.14, _yj, 0.12), MI["wood"])          # 廊枋

    ob = bm_finish(bm, name, mats)
    ob.location = at
    ob.rotation_euler = (0, 0, rz)
    if interior:
        # 家具单独一个网格，跟着房子一起转、一起挪
        _before = set(bpy.data.objects)
        furnish(name, w=w, d=d, h=h, z0=z0, seed=seed)
        for _o in set(bpy.data.objects) - _before:
            _o.parent = ob
    return ob


if SHOT == "0" and os.environ.get("MAPBOARD") == "1":
    # **这块沙盘默认不再使用。** 用户的原话：
    # "你前面的 3D 地图是为了地图而地图，而不是用 7 秒后的模型空间的地图
    #  作为你的地图，你只需要运镜就可以得到真实的地貌空间。"
    # 一句话戳中要害：这块地和后面的村子**不是同一个空间**，房子根本不是
    # 同一批 —— 观众看到的是"一张示意图配一个故事"。
    # 现在 SHOT=0 走的是 s8 那个真实村子（见下面 SHOT in ("0","8") 分支），
    # 镜头升到一百米就是地图，降下来就是渡口，全程一镜。
    # 这段代码留着，`MAPBOARD=1` 可以把它调回来对照。
    # 立体沙盘（SHOT=0）：一块被切开的土地。
    #
    # 上一版是"一张摊在案上的手绘舆图"——纸、墨、折痕、朱砂路。它交代得清地点，
    # 但**它是一个平面**：观众看见的是一张画，画里的世界和下一个镜头只能靠"切"
    # 建立关系。用户对这一版的判词只有一句："显示的应该是空间感的地图，而不是
    # 这样画纸上的地图，是 3D 的地图。"
    #
    # 所以现在是**一块真的地块**：四边立着切面，河是凹下去的槽，山是立起来的脊，
    # 岸上的房、船、栈桥、灯是真的物件，坡上的林是一堆小锥体。整块搁在一方
    # 深色台座上，四周是空的。
    #
    # 机位从渡口前 0.56 米起手（那个距离上它像实景：瓦垄、门、灯的箍都在），
    # 一路退到三米半、抬到 2.4 米（那个距离上它是一块模型：切面、台座、
    # 山脉的轮廓全部进画）。六秒里说完"这是哪儿"和"这是一块模型"两件事，
    # 然后 s8 一头扎进去 —— 那一刀不再是"从画到实景"，是"从模型到实地"。
    #
    # 三条硬规矩（第二版才立住）：
    #   ① 山是**脊**不是包。只用高斯定峰，出来的是三团绿面团；必须有
    #      三层脊噪声（1−|2n−1|）出支脉、出沟，山才有骨。
    #   ② 地表按**坡度**分材质，不能只按高度。只按高度分，山脚是一条
    #      等高的色线，像有人拿尺子画的；按坡度分，岩是陡的、草是缓的，
    #      那条线自己会跟着地形走。
    #   ③ 光只有一盏。两盏以上就变成"产品展示"，模型的立体感全靠一道
    #      长长的斜影 —— 顺光拍沙盘，山是一块色斑；侧光拍，山是一条脊。
    #
    # 硬约束不变：纯程序化。地形是高程场，没有一个贴图、没有一件外部模型。
    F = DUR["0"]
    scene.view_settings.exposure = float(os.environ.get("MAP_EXPO", "-0.50"))

    BW, BH = 2.34, 1.62         # 地块边长（米）
    SLAB = -0.062               # 地块底面（切面从这里往上）
                              # 六厘米 —— 切面得占画面一条边，
                              # 三厘米在四米外只有十个像素，读成一张硬纸。
    PLAT = 0.0122               # 村台高度（这一带是平的，房子才站得住）

    # 世界：一间没有窗的屋子。台座之外什么都不该有 —— 一圈微亮的灰会把
    # "空"变成"墙"，模型就成了摆在桌上的东西；纯黑才是"悬着的一块"。
    w = bpy.data.worlds.new("W_board")
    scene.world = w
    w.use_nodes = True
    _bg = w.node_tree.nodes["Background"]
    _bg.inputs[0].default_value = (0.0060, 0.0070, 0.0092, 1.0)
    _bg.inputs[1].default_value = 1.0

    # ------------------------------------------------------------------
    #  噪声：自己的值噪声，不依赖 mathutils.noise 的取值域
    # ------------------------------------------------------------------
    def _hh(i, j, s):
        n = ((i * 73856093) ^ (j * 19349663) ^ (s * 83492791)) & 0xFFFFFFFF
        n = ((n ^ (n >> 13)) * 1274126177) & 0xFFFFFFFF
        n = (n ^ (n >> 16)) & 0xFFFF
        return n / 65535.0

    def _vn(x, y, s=0):
        i, j = math.floor(x), math.floor(y)
        fx, fy = x - i, y - j
        ux = fx * fx * (3.0 - 2.0 * fx)
        uy = fy * fy * (3.0 - 2.0 * fy)
        a, b = _hh(i, j, s), _hh(i + 1, j, s)
        c, d = _hh(i, j + 1, s), _hh(i + 1, j + 1, s)
        return (a + (b - a) * ux) * (1.0 - uy) + (c + (d - c) * ux) * uy

    def _fb(x, y, oct=3, s=0):
        v, amp, f, tot = 0.0, 0.55, 1.0, 0.0
        for k in range(oct):
            v += amp * _vn(x * f, y * f, s + k * 37)
            tot += amp
            amp *= 0.5
            f *= 2.07
        return v / tot

    def _rg(x, y, s=0):
        """脊噪声：1 − |2n−1|。山脊是**折线**，不是一团馒头。"""
        return 1.0 - abs(_vn(x, y, s) * 2.0 - 1.0)

    def _sm(a, b, x):
        if abs(b - a) < 1e-12:
            return 0.0 if x < a else 1.0
        t = (x - a) / (b - a)
        t = 0.0 if t < 0.0 else (1.0 if t > 1.0 else t)
        return t * t * (3.0 - 2.0 * t)

    # ------------------------------------------------------------------
    #  高程场
    # ------------------------------------------------------------------
    def _rv(x):
        """河道在 x 处的 (中心 y, 半宽, 斜率)。"""
        R = MAP_RIVER
        if x <= R[0][0]:
            return R[0][1], R[0][2] * 0.5, 0.0
        if x >= R[-1][0]:
            return R[-1][1], R[-1][2] * 0.5, 0.0
        k = 0
        while k < len(R) - 2 and x > R[k + 1][0]:
            k += 1
        xa, ya, wa = R[k]
        xb, yb, wb = R[k + 1]
        f = (x - xa) / (xb - xa)
        return ya + (yb - ya) * f, (wa + (wb - wa) * f) * 0.5, (yb - ya) / (xb - xa)

    def _sw(x):
        """水面**南缘**的 y（村子的基准线）。"""
        yc, hw, _sl = _rv(x)
        return yc - hw

    def _bank_s(x, y, dn):
        """南岸：渡口这一边。一片缓坡的平地，往南慢慢抬起一点 ——
        地块的南缘若是水平直线，那块地就成了一个托盘。"""
        z = 0.0094 + 0.0028 * _fb(x * 5.5, y * 5.5, 3, 11)
        z += 0.0072 * _sm(-0.48, -0.80, y)
        return z

    def _bank_n(x, y, dn):
        """北岸：先一条低平的河滩（芦苇长在那儿），再往北立起山。
        山脚不能紧贴水，否则河就是山脚下的一道沟。"""
        z = 0.0070 + 0.0022 * _fb(x * 6.0, y * 6.0, 3, 23)
        m = _sm(0.045, 0.180, dn)
        if m <= 0.0:
            return z
        # 山体：一条往北抬的坡（`base`）× 三层脊噪声（`r`）+ 十座定峰。
        # **三条里最要紧的是脊噪声** —— 只留 `base × pk`，出来就是三个包。
        base = 0.145 * _sm(0.040, 0.780, dn) ** 1.00
        r = (_rg(x * 2.0, y * 2.0, 61) * 0.62
             + _rg(x * 4.6, y * 4.6, 71) * 0.25
             + _rg(x * 10.0, y * 10.0, 83) * 0.13)
        pk = 0.0
        for (cx, cy, wid, hgt, sd) in MAP_MTN:
            dx = (x - cx) / (wid * 0.52)
            dy = (y - cy) / (wid * 0.38)
            g = hgt * math.exp(-(dx * dx + dy * dy))
            if g > pk:
                pk = g
        z += m * min(0.215, base * (0.60 + 0.78 * r) + pk * 0.30
                     + 0.006 * _fb(x * 30.0, y * 30.0, 2, 47))
        return z

    def _terr(x, y):
        """村台。房子必须站在平面上 —— 一间房跨在 3 毫米的坡上，压到特写里
        那条地平线就是斜的。顺带把临水那一侧压成一道 12 毫米的石驳岸：
        水乡的岸从来不是土坡，是砌起来的。"""
        dn = _sw(x) - y
        wx = _sm(-0.060, -0.012, x) * (1.0 - _sm(0.300, 0.362, x))
        wy = _sm(-0.004, 0.020, dn) * (1.0 - _sm(0.134, 0.176, dn))
        return wx * wy

    def _h(x, y):
        yc, hw, sl = _rv(x)
        d = (y - yc) / math.sqrt(1.0 + sl * sl)      # 垂直河心线的有符号距离，+ 为北
        e = abs(d) - hw                              # 离水边有多远（<0 在水里）
        if e < 0.0:
            t = min(1.0, -e / (hw * 0.86))
            return -0.0024 - 0.0134 * _sm(0.0, 1.0, t)
        s = _sm(0.0, 0.046, e)
        z = (_bank_n(x, y, e) if d > 0.0 else _bank_s(x, y, e)) * s - 0.0024 * (1.0 - s)
        t = _terr(x, y)
        if t > 0.0:
            z = z * (1.0 - t) + PLAT * t
        return z

    # ------------------------------------------------------------------
    #  田格
    # ------------------------------------------------------------------
    # **这是比例问题，不是审美问题。** 地块 2.34 米宽，相当于实地五百多米
    # （房子 2.5 厘米 = 六米，大约一比二百四）。一丘水田实地三十米，在模型上
    # 就是十二厘米 —— 早先做成四厘米，那是菜畦。一百多块四厘米的方块铺在板上，
    # 俯视里只能读成一块马赛克地砖。
    #
    # 更要紧的是：田**不能做成抬起来的一块块平板**。平顶各有一条自己的轮廓线，
    # 斜光一打，俯视里就是"散了一地的纸牌"。田本来就是地表本身 —— 按田格
    # 给地表换色，它才跟坡、跟埂、跟渠是一个东西。
    # **田格必须落在网格线上**：地表一格 5 毫米，田格就得是 5 毫米的整数倍
    # （0.120 = 24 格，0.105 = 21 格），否则每丘的边都沿对角线爬一级台阶 ——
    # 远看没事，凑近到半米，那条边就是一排锯齿。
    _FPX, _FPY = 0.1200, 0.1050

    def _field(cx, cy):
        """这一小片地是第几号田。−1 = 不是田（埂、路、荒坡）。"""
        if cy > -0.150 or cy < -0.812:
            return -1
        if cx < -0.760 and cy > -0.640:
            return -1
        fx = (cx + 1.155) / _FPX
        fy = (cy + 0.170) / _FPY
        j = int(math.floor(fy))
        fx -= 0.5 * (0.4 + 1.2 * _hh(j, 7, 5))
        i = int(math.floor(fx))
        fu, fv = fx - math.floor(fx), fy - j
        # 埂：每丘之间留一条一米宽的田埂（模型上八毫米）
        # 横埂宽、竖埂窄：江南的水田是**一条一条**的，横向被田埂断开，
        # 纵向连成一片。两个方向都留八毫米，出来是一块铺满全图的地砖。
        if fu < 0.022 or fu > 0.978 or fv < 0.075 or fv > 0.925:
            return -1
        gx = -1.155 + (i + 0.5 + (0.5 if j % 2 else 0.0)) * _FPX
        gy = -0.170 + (j + 0.5) * _FPY
        pn = _fb(gx * 3.2 + 3.10, gy * 3.2 - 1.70, 2, 131)
        if pn < 0.29:
            return -1          # 这一畈今年荒着
        ci = 0 if pn < 0.55 else (1 if pn < 0.80 else 2)
        # 逐丘再抖一档。一畈一色是对的，但**同一畈里每一丘都同一个色号**
        # 就成了条纹地毯 —— 真实的地是东家插秧西家晒谷。
        if _hh(i + 311, j + 97, 173) < 0.20:
            ci = (ci + 1) % 3
        return ci

    # ------------------------------------------------------------------
    #  材质
    # ------------------------------------------------------------------
    # 沙盘的颜色只有四档，而且**按坡度 + 高度分**：缓的是草，陡的是岩，
    # 低处是土黄，河床一层暗泥。这在物理沙盘上就是"按地形上色"，
    # 看一眼就知道是地图。
    m_low = look.plain("bd_low", "#544E3A", rough=0.97, spec=0.12)
    m_grass = look.plain("bd_grass", "#3F4A32", rough=0.96, spec=0.14)
    m_rock = look.plain("bd_rock", "#575448", rough=0.93, spec=0.16)
    m_bed = look.plain("bd_bed", "#2F3630", rough=0.90, spec=0.22)
    # 湿岸：水线往上三厘米的一条泥边。**这条带必须暗** —— 沙盘上的河岸
    # 不是沙滩。给它土黄，整条河就镶了一圈米色踢脚线，远看像沙漠里的水沟。
    m_wet = look.plain("bd_wet", "#3E3A2C", rough=0.86, spec=0.24)
    m_flat = look.plain("bd_flat", "#4C4B36", rough=0.93, spec=0.14)

    def _bumpy(m, scale, strength, dist, aspect=(1.0, 1.0, 1.0)):
        """给地表加一层极细的起伏。

        **这是"沙盘"和"石膏板"的分界。** 一块平的、只有漫反射的面，
        不管颜色调得多准，光扫过去什么都没有 —— 眼睛立刻读出"塑料"。
        真沙盘的表面是压出来的：土是土、草是草。一粒 0.3 毫米的凹凸
        在 1080p 的近景里就是一个像素的明暗，整片地立刻"有东西"。
        （贴图仍然不用 —— 这是 ShaderNodeTexNoise，程序化的。）
        """
        nt = m.node_tree
        b = nt.nodes.get("Principled BSDF")
        if b is None:
            return m
        tc = nt.nodes.new("ShaderNodeTexCoord")
        mapn = nt.nodes.new("ShaderNodeMapping")
        mapn.inputs["Scale"].default_value = aspect
        tex = nt.nodes.new("ShaderNodeTexNoise")
        tex.inputs["Scale"].default_value = scale
        tex.inputs["Detail"].default_value = 6.0
        tex.inputs["Roughness"].default_value = 0.62
        bump = nt.nodes.new("ShaderNodeBump")
        bump.inputs["Strength"].default_value = strength
        bump.inputs["Distance"].default_value = dist
        nt.links.new(tc.outputs["Object"], mapn.inputs["Vector"])
        nt.links.new(mapn.outputs["Vector"], tex.inputs["Vector"])
        nt.links.new(tex.outputs["Fac"], bump.inputs["Height"])
        nt.links.new(bump.outputs["Normal"], b.inputs["Normal"])
        return m

    _bumpy(m_low, 150.0, 0.30, 0.0011)
    _bumpy(m_wet, 240.0, 0.50, 0.0012)
    _bumpy(m_flat, 300.0, 0.55, 0.0010)
    _bumpy(m_grass, 220.0, 0.42, 0.0009)
    # 岩壁：噪声沿 y 拉长 5 倍 —— 山坡上的沟是竖的，不是圆斑。
    _bumpy(m_rock, 210.0, 0.62, 0.0021, aspect=(1.0, 5.0, 1.0))
    m_side = look.plain("bd_side", "#3A3226", rough=0.94, spec=0.16)
    m_side2 = look.plain("bd_side2", "#2A231B", rough=0.94, spec=0.14)
    _bumpy(m_side, 120.0, 0.35, 0.0016)
    _bumpy(m_side2, 120.0, 0.35, 0.0016)
    m_plinth = look.wood("bd_plinth", dark="#0A0705", light="#241810", rough=0.40, wet=0.18)
    # 水：**近乎黑的玻璃**。模型上的水没有漫反射，它的亮全来自反射 ——
    # 给一个浅色底，它就是一块磨砂塑料板。
    m_water = look.plain("bd_water", "#17211F", rough=0.17, spec=0.72, rough_var=0.12)

    # 村：白墙、灰瓦。和 s7/s8 那个村子同一套配色 —— 沙盘上的村子必须
    # 一眼认出就是后面八秒要进去的那一个。
    m_wall = look.limewash("bd_wall", base="#C3B79C", rough=0.93, tooth=140.0)
    m_roof = look.plain("bd_roof", "#46423A", rough=0.88, spec=0.12)
    m_roof2 = look.plain("bd_roof2", "#37342D", rough=0.90, spec=0.10)
    m_wood = look.plain("bd_wood", "#38281B", rough=0.92, spec=0.06)
    m_stone = look.plain("bd_stone", "#635C4F", rough=0.90, spec=0.10)
    m_deck = look.plain("bd_deck", "#5F4A2F", rough=0.90, spec=0.08)
    m_mat = look.plain("bd_mat", "#A8996F", rough=0.94, spec=0.06)
    m_leaf = look.plain("bd_leaf", "#333D2E", rough=0.95, spec=0.08)
    # 田的三档色。**它不能比地亮**：田是地的颜色，不是贴上去的色卡。
    m_paddy = look.plain("bd_paddy", "#52583A", rough=0.86, spec=0.20)
    m_paddy2 = look.plain("bd_paddy2", "#5E5836", rough=0.87, spec=0.18)
    m_paddy3 = look.plain("bd_paddy3", "#454F33", rough=0.88, spec=0.20)
    for _mp in (m_paddy, m_paddy2, m_paddy3):
        _bumpy(_mp, 320.0, 0.55, 0.0009)

    m_route = mat("bd_route", "#7E2418", rough=0.62, emit=0.35)

    m_glow = bpy.data.materials.new("bd_glow")
    m_glow.use_nodes = True
    _gb = m_glow.node_tree.nodes.get("Principled BSDF")
    _gb.inputs["Base Color"].default_value = srgb("#FFE7BE")
    _gb.inputs["Roughness"].default_value = 0.42
    for _k in ("Emission Color", "Emission"):
        if _k in _gb.inputs:
            _gb.inputs[_k].default_value = srgb("#FFC678")
    if "Emission Strength" in _gb.inputs:
        _gb.inputs["Emission Strength"].default_value = 1.5

    # ------------------------------------------------------------------
    #  地块：高程场网格
    # ------------------------------------------------------------------
    # 5 毫米一格 —— 河槽宽 100 毫米，横着有 20 格；岸坡 46 毫米，有 9 格。
    # 再密下去只是把哈希函数调 15 万次，看着不变（平滑着色已经抹平了面）。
    NX, NY = 468, 324
    xs = [-BW * 0.5 + BW * i / NX for i in range(NX + 1)]
    ys = [-BH * 0.5 + BH * j / NY for j in range(NY + 1)]
    HZ = [[_h(x, y) for x in xs] for y in ys]
    print("BOARD z  min %.4f  max %.4f" % (min(min(r) for r in HZ), max(max(r) for r in HZ)))

    _DX, _DY = BW / NX, BH / NY
    bm = bmesh.new()
    grid = []
    for j in range(NY + 1):
        row = []
        for i in range(NX + 1):
            row.append(bm.verts.new((xs[i], ys[j], HZ[j][i])))
        grid.append(row)
    for j in range(NY):
        for i in range(NX):
            z = (HZ[j][i] + HZ[j][i + 1] + HZ[j + 1][i] + HZ[j + 1][i + 1]) * 0.25
            # 坡度取**六格基线**（30 毫米），不是一格。一格坡度会把每一块
            # 5 毫米的面单独判一次，岩石/草地的分界碎成一条条竖纹 ——
            # 远看就是一匹灯芯绒布。坡度是地形的事，不是格子的事。
            i0, i1 = max(0, i - 3), min(NX, i + 4)
            j0, j1 = max(0, j - 3), min(NY, j + 4)
            dzdx = (sum(HZ[jj][i1] for jj in (j, j + 1))
                    - sum(HZ[jj][i0] for jj in (j, j + 1))) * 0.5 / ((i1 - i0) * _DX)
            dzdy = (sum(HZ[j1][ii] for ii in (i, i + 1))
                    - sum(HZ[j0][ii] for ii in (i, i + 1))) * 0.5 / ((j1 - j0) * _DY)
            sl = math.hypot(dzdx, dzdy)
            th = 0.024 + 0.026 * _vn(xs[i] * 2.2, ys[j] * 2.2, 77)
            yc_, hw_, rsl = _rv(xs[i])
            e = abs((ys[j] - yc_) / math.sqrt(1.0 + rsl * rsl)) - hw_
            if z < -0.0034:
                mi = 3
            elif e < 0.030:
                mi = 4              # 湿岸：水线往上三厘米
            elif e < 0.078 and ys[j] > yc_:
                mi = 5              # 北岸淤滩：芦苇滩不是沙滩
            elif sl > 0.58:
                mi = 2
            elif z > th or (ys[j] > yc_ and _vn(xs[i] * 7.0, ys[j] * 7.0, 55) > 0.44):
                mi = 1
            else:
                mi = 0
            if mi < 2 and z > 0.0045:
                fi = _field(xs[i] + _DX * 0.5, ys[j] + _DY * 0.5)
                if fi >= 0:
                    mi = 6 + fi
            fc = bm.faces.new((grid[j][i], grid[j][i + 1],
                               grid[j + 1][i + 1], grid[j + 1][i]))
            fc.material_index = mi
    bm_finish(bm, "board_land",
              [m_low, m_grass, m_rock, m_bed, m_wet, m_flat,
               m_paddy, m_paddy2, m_paddy3], smooth=True)

    # ---- 四个切面 ----
    # **这是"一块地"而不是"一块板"的全部理由。** 没有立面，从斜上方看下去，
    # 它就是一张起伏的纸；有了这四刀，它是从一块土里切出来的。
    # 立面分四层：土、更暗的一层、土、底 —— 剖面有层理，才像土层。
    bm = bmesh.new()
    _BANDS = [(SLAB, SLAB + 0.012), (SLAB + 0.012, SLAB + 0.018),
              (SLAB + 0.018, SLAB + 0.031), (SLAB + 0.031, 0.42)]
    _BMI = [0, 1, 0, 1]

    def _wall(seq):
        for k, (z0, z1) in enumerate(_BANDS):
            prev = None
            for (x, y, ztop) in seq:
                za = min(ztop, z0)
                zb = min(ztop, z1)
                if zb <= za + 1e-6:
                    prev = None if za >= ztop - 1e-6 else prev
                    continue
                v1 = bm.verts.new((x, y, za))
                v2 = bm.verts.new((x, y, zb))
                if prev is not None:
                    fc = bm.faces.new((prev[0], prev[1], v2, v1))
                    fc.material_index = _BMI[k]
                prev = (v1, v2)

    _wall([(x, -BH * 0.5, HZ[0][i]) for i, x in enumerate(xs)])     # 南
    _wall([(x, BH * 0.5, HZ[NY][i]) for i, x in enumerate(xs)])     # 北
    _wall([(-BW * 0.5, ys[j], HZ[j][0]) for j in range(NY + 1)])    # 西
    _wall([(BW * 0.5, ys[j], HZ[j][NX]) for j in range(NY + 1)])    # 东
    bm_finish(bm, "board_walls", [m_side, m_side2], smooth=False)

    # ---- 台座 ----
    bm = bmesh.new()
    bm_box(bm, (0.0, 0.0, SLAB - 0.017), (BW + 0.085, BH + 0.085, 0.034), 0)
    bm_box(bm, (0.0, 0.0, SLAB - 0.0045), (BW + 0.012, BH + 0.012, 0.009), 0)
    bm_finish(bm, "board_plinth", [m_plinth], smooth=False)

    # ---- 水 ----
    # 水面是一整条带，不是一张铺满地块的平面 —— 铺满的话，岸脚那圈会从
    # 坡下面透出来，河岸成了"悬空的边"。
    # 顶点顺序必须**一律**是"左岸 → 右岸"：反过来的那些面法线朝下，
    # 而朝下的水面在 EEVEE 里是一片死黑加几道穿出来的高光。
    bm = bmesh.new()
    _wl, _wr = [], []
    _NS = 620
    for i in range(_NS + 1):
        x = -BW * 0.5 - 0.02 + (BW + 0.04) * i / _NS
        yc, hw, sl = _rv(x)
        nrm = 1.0 / math.sqrt(1.0 + sl * sl)
        o = hw * 1.10
        _wl.append(bm.verts.new((x - sl * o * nrm, yc + o * nrm, 0.0)))
        _wr.append(bm.verts.new((x + sl * o * nrm, yc - o * nrm, 0.0)))
    for i in range(_NS):
        bm.faces.new((_wl[i], _wl[i + 1], _wr[i + 1], _wr[i]))
    bm_finish(bm, "board_water", [m_water], smooth=True, recalc=False)

    # ------------------------------------------------------------------
    #  渡口：一条街，两排房
    # ------------------------------------------------------------------
    bm = bmesh.new()
    mi_wall, mi_roof, mi_wood, mi_leaf, mi_stone, mi_mat = 0, 1, 2, 3, 4, 5
    mi_ridge, mi_deck = 6, 7
    rnd = random.Random(4177)
    HOUSES = []

    def _tfh(cx, cy, rz, z0=None):
        c, s = math.cos(rz), math.sin(rz)
        zz = PLAT if z0 is None else z0
        return lambda lx, ly, lz: (cx + lx * c - ly * s, cy + lx * s + ly * c, zz + lz)

    def _row(x0, spec, back, gap=None, flip=False):
        x = x0
        for i, (wd, hk, dk) in enumerate(spec):
            if gap and i == gap[0]:
                x += gap[1]
            x += wd * 0.5
            rz = (0.0 if flip else math.pi) + rnd.uniform(-0.030, 0.030)
            HOUSES.append((x, _sw(x) - back, rz, wd, wd * dk, wd * hk))
            _map_house(bm, _tfh(x, _sw(x) - back, rz),
                       wd, wd * dk, wd * hk, mi_wall, mi_roof,
                       rh=wd * rnd.uniform(0.46, 0.58), mi_stone=mi_stone,
                       mi_ridge=mi_ridge, mi_door=mi_wood)
            x += wd * 0.5

    # 前排：临水。后排：错开半间（对齐的两排是兵营，错开才是街）。
    # 后排的第二道巷口要和前排那道对上 —— 不然埠头正对的那条巷只是前排的一个缺口。
    _row(-0.008,
         ((0.034, 0.60, 1.28), (0.040, 0.54, 1.40), (0.032, 0.66, 1.22),
          (0.038, 0.52, 1.46), (0.030, 0.68, 1.18), (0.036, 0.58, 1.34)),
         back=0.030, gap=(3, 0.050))
    _row(0.004,
         ((0.036, 0.52, 1.46), (0.032, 0.62, 1.26), (0.040, 0.50, 1.50),
          (0.034, 0.58, 1.34), (0.030, 0.56, 1.38)),
         back=0.112, gap=(3, 0.036), flip=True)
    # 巷尾三间独立的小屋：一条街走到头总得散成几户，全挤在两条直线上
    # 就是"一个小区"。它们也是南边那片田和村子之间的过渡。
    for (hx, hy, hrz, hw_, hd_, hh_) in ((0.196, -0.404, 0.42, 0.030, 0.040, 0.017),
                                        (0.268, -0.352, -0.35, 0.026, 0.036, 0.015),
                                        (-0.084, -0.386, 0.24, 0.028, 0.038, 0.016)):
        HOUSES.append((hx, hy, hrz, hw_, hd_, hh_))
        _map_house(bm, _tfh(hx, hy, hrz, _h(hx, hy)),
                   hw_, hd_, hh_, mi_wall, mi_roof, rh=hw_ * 0.52,
                   mi_stone=mi_stone, mi_ridge=mi_ridge, mi_door=mi_wood)

    # 石板街：两排之间那一条。**这是"一个村子"唯一直接的证据** ——
    # 房子再准，两排之间空着一片地，读到的还是"两堆房子"。
    for k in range(15):
        sx = -0.004 + 0.0152 * k
        jy = _sw(sx) - 0.0685 + rnd.uniform(-0.0018, 0.0018)
        bm_box(bm, (sx, jy, PLAT + 0.0007),
               (0.0138, rnd.uniform(0.020, 0.024), 0.0013), mi_stone)

    # 栈桥：从岸上伸进水里。**桥面与驳岸齐平** —— 抬高一点点，它就从
    # "一条伸进水里的栈道"变成"斜插在岸上的一块跳板"。
    _PX, _PL = 0.123, 0.100
    _map_pier(bm, _tfh(_PX, _sw(_PX) - 0.004, 0.0, PLAT - 0.0012), _PL, 0.0066,
              mi_deck, planks=6)
    # 三条船：两条靠桥、一条在湾里打转。船要浮在水面（z=0）上。
    for (bx, by, brz, bl, bw, bd) in ((0.100, -0.030, 0.06, 0.041, 0.0138, 0.0062),
                                      (0.162, -0.024, -0.14, 0.038, 0.0128, 0.0058),
                                      (0.042, 0.004, 0.62, 0.030, 0.0104, 0.0046)):
        yy = _sw(bx) + by
        _map_boat(bm, _tfh(bx, yy, brz, 0.0012), bl, bw, bd, mi_wood, mi_mat)
    # 柳湾：五间屋，比渡口更小 —— 远处一个村，不是另一个主角。
    for (cx, cy, rz, wd) in ((-0.900, -0.560, 0.12, 0.024), (-0.862, -0.545, -0.05, 0.021),
                             (-0.836, -0.575, 0.20, 0.023), (-0.874, -0.512, 0.02, 0.020),
                             (-0.912, -0.520, -0.10, 0.018)):
        _map_house(bm, _tfh(cx, cy, rz, _h(cx, cy)), wd, wd * 1.40, wd * 0.58,
                   mi_wall, mi_roof, mi_stone=mi_stone, mi_ridge=mi_ridge, mi_door=mi_wood)
    bm_finish(bm, "board_town",
              [m_wall, m_roof, m_wood, m_leaf, m_stone, m_mat, m_roof2, m_deck],
              smooth=False)

    # ---- 亮着的窗 ----
    # 沙盘上必须有几扇亮窗。**它是"这块模型里住着人"唯一的光** ——
    # 全黑的村子只是一堆白墙，而一扇暖窗会让整条街变成"夜里的街"。
    bm = bmesh.new()
    _WIN = []
    for idx in (1, 4, 7, 9, 12):
        if idx >= len(HOUSES):
            continue
        hx, hy, hrz, hw_, hd_, hh_ = HOUSES[idx]
        c, s = math.cos(hrz), math.sin(hrz)
        for (lx, lz, sx, sz) in ((hw_ * 0.27, hh_ * 0.62, hw_ * 0.15, hh_ * 0.20),
                                 (-hw_ * 0.08, hh_ * 0.34, hw_ * 0.24, hh_ * 0.56)):
            px = hx + lx * c - (-hd_ * 0.5 - 0.0005) * s
            py = hy + lx * s + (-hd_ * 0.5 - 0.0005) * c
            if len(_WIN) < 1:
                _WIN.append((px, py, PLAT + lz))
            bm_box(bm, (px, py, PLAT + lz), (sx, 0.0006, sz), 0, rot=(0, 0, hrz))
    bm_finish(bm, "board_windows", [m_glow], smooth=False)

    # ------------------------------------------------------------------
    #  田：南岸由它填
    # ------------------------------------------------------------------
    # （田已经是地表的一层颜色了，见上面的 _field()。这里只留篱。）
    rnd = random.Random(881)


    # ---- 塘与渠 ----
    # **这块地之所以是"圩田"，全靠这几条水。** 没有渠，田就是一床打了补丁
    # 的被子；有了渠，它才是"被水切开的田" —— 水乡的田从来是水做的格子。
    bm = bmesh.new()
    rnd = random.Random(9073)
    for (bx, ph) in ((-0.618, 1.10), (0.470, 2.35), (-1.035, 4.10)):
        yy = -0.058
        while yy > -0.848:
            xx = bx + 0.0072 * math.sin(yy * 17.0 + ph) + 0.0030 * math.sin(yy * 41.0 + ph * 2.0)
            zz = _h(xx, yy)
            if zz > 0.0045:
                bm_box(bm, (xx, yy, zz - 0.0007), (0.0080, 0.0072, 0.0018), 0)
            yy -= 0.0055
    bm_finish(bm, "board_ditch", [m_water], smooth=False)

    # 田埂上的篱：几道长长的暗线，把这片田切成几块。
    # 没有它，四十丘田是一床被子；有了它，这是一片"有主的"地。
    bm = bmesh.new()
    for (x0, y0, x1, y1) in ((-1.10, -0.512, -0.30, -0.560),
                             (-0.10, -0.612, 0.62, -0.640),
                             (0.30, -0.700, 1.06, -0.688),
                             (-0.86, -0.700, -0.10, -0.742)):
        n = max(2, int(math.hypot(x1 - x0, y1 - y0) / 0.006))
        for k in range(n):
            u = k / float(n)
            px = x0 + (x1 - x0) * u
            py = y0 + (y1 - y0) * u
            if rnd.random() < 0.18:
                continue
            bm_box(bm, (px, py, _h(px, py) + 0.0012 + rnd.uniform(0, 0.0008)),
                   (0.0011, 0.0011, rnd.uniform(0.0022, 0.0038)), 0)
    bm_finish(bm, "board_hedge", [m_leaf], smooth=False)

    # ---- 林 ----
    # 两样：坡上的杉（细锥）和村边的杂树（团）。**按高度分** ——
    # 山脚以下是杂树，坡上一律杉。这一条比"随机撒两种"干净得多，
    # 因为现实里树线就是这么分的。
    def _cone(bm, x, y, z, h, r, mi):
        bm_tube(bm, [(x, y, z + h * 0.10), (x, y, z + h * 0.46),
                     (x, y, z + h * 0.76), (x, y, z + h)],
                [r * 0.92, r * 0.66, r * 0.38, r * 0.02], mi, sides=5)

    def _blob(bm, x, y, z, h, r, mi):
        bm_tube(bm, [(x, y, z + h * 0.18), (x, y, z + h * 0.42),
                     (x, y, z + h * 0.74), (x, y, z + h * 0.96)],
                [r * 0.30, r * 0.95, r * 0.86, r * 0.10], mi, sides=6)

    bm_c = bmesh.new()
    bm_t = bmesh.new()
    rnd = random.Random(6131)
    _n = 0
    for k in range(9000):
        x = rnd.uniform(-BW * 0.5 + 0.010, BW * 0.5 - 0.010)
        y = rnd.uniform(-0.30, BH * 0.5 - 0.008)
        z = _h(x, y)
        # 林线：高处才长；但**成片**，不是均匀撒盐 —— 用一层低频噪声
        # 当"林斑"，斑外一棵不长。均匀撒的树在俯视里是一层胡椒。
        if z < 0.026:
            continue
        if _fb(x * 4.2, y * 4.2, 2, 97) < 0.33 + 0.26 * (1.0 - _sm(0.03, 0.14, z)):
            continue
        hh = rnd.uniform(0.016, 0.033) * (0.85 + 0.5 * _sm(0.03, 0.14, z))
        _cone(bm_c, x, y, z - 0.0015, hh, hh * rnd.uniform(0.20, 0.30), 0)
        _n += 1
        if _n > 2100:
            break
    # 村后与田头的杂树
    for (tx, ty) in ((-0.640, -0.500), (-0.300, -0.545), (0.520, -0.520),
                     (0.760, -0.560), (-1.010, -0.470), (-1.080, -0.610),
                     (0.940, -0.700)):
        for k in range(rnd.randint(2, 4)):
            bx = tx + rnd.uniform(-0.045, 0.045)
            by = ty + rnd.uniform(-0.030, 0.030)
            bz = _h(bx, by)
            hh = rnd.uniform(0.024, 0.040)
            _blob(bm_t, bx, by, bz - 0.0015, hh, hh * rnd.uniform(0.28, 0.38), 1)
    bm_finish(bm_c, "board_forest", [m_leaf], smooth=True)
    bm_finish(bm_t, "board_grove", [m_wood, m_leaf], smooth=False)
    print("BOARD 林 %d 棵" % _n)

    # 北岸的芦：一排细碎的暗点。**远岸在这个尺度上放不下任何"画"** ——
    # 只有密度。它把水和山之间那条空带填掉，河岸才有"滩"。
    bm = bmesh.new()
    rnd = random.Random(3371)
    for k in range(2600):
        x = rnd.uniform(-BW * 0.5 + 0.01, BW * 0.5 - 0.01)
        yc, hw, _sl = _rv(x)
        y = yc + hw + rnd.uniform(0.002, 0.052)
        if rnd.random() < 0.55:
            continue
        z = _h(x, y)
        if z < 0.0015 or z > 0.030:
            continue
        hh = rnd.uniform(0.0018, 0.0044)
        _cone(bm, x, y, z - 0.0004, hh, hh * rnd.uniform(0.24, 0.36), 0)
    bm_finish(bm, "board_reeds", [m_leaf], smooth=False)

    # ------------------------------------------------------------------
    #  朱砂路：一条红绳
    # ------------------------------------------------------------------
    # 纸上是一条虚线，立体上一根绳。**去的那条翻过山，出画；回来的那条
    # 走到江心就断了** —— 这是整部片子的由头，不解释，只让它在那儿。
    def _thread(bm, pts, r, mi):
        p3 = []
        for p in _resample(pts, 0.0040)[0]:
            p3.append((p.x, p.y, _h(p.x, p.y) + 0.0024))
        bm_tube(bm, p3, r, mi, sides=4)

    _JU = (0.123, _sw(0.123) - 0.055)
    bm = bmesh.new()
    _thread(bm, [_JU, (0.096, -0.086), (0.052, 0.028), (0.006, 0.140),
                 (-0.036, 0.268), (-0.086, 0.430), (-0.148, 0.742)], 0.00085, 0)
    # 回来那条：从山外下来，走到江心就停。**最后半米沉进水里** ——
    # 一根断在水面上的线，比一根"画到一半的线"更狠。
    _bk = []
    for p in _resample([(0.470, 0.742), (0.436, 0.560), (0.382, 0.392),
                        (0.322, 0.222), (0.276, 0.070), (0.252, -0.052),
                        (0.240, -0.150)], 0.0040)[0]:
        zz = _h(p.x, p.y) + 0.0024
        _bk.append((p.x, p.y, min(zz, 0.0028) if p.y < -0.05 else zz))
    bm_tube(bm, _bk, 0.00085, 0, sides=4)
    bm_finish(bm, "board_route", [m_route], smooth=True)

    # ------------------------------------------------------------------
    #  青灯：整块沙盘上唯一自己会亮的东西
    # ------------------------------------------------------------------
    LX, LY = 0.123, _sw(0.123) - 0.058
    bm = bmesh.new()
    zl = 0.0
    PX = LX + 0.0056                    # 杆立在灯的一侧，横杆把灯挑出去
    bm_tube(bm, [(PX, LY, zl + 0.0022), (PX, LY, zl + 0.0218)], 0.00052, 0, sides=6)
    bm_tube(bm, [(PX, LY, zl + 0.0218), (LX, LY, zl + 0.0218)], 0.00040, 0, sides=5)
    bm_tube(bm, [(LX, LY, zl + 0.0218), (LX, LY, zl + 0.0204)], 0.00026, 0, sides=4)
    _lb = zl + 0.0203
    bm_tube(bm, [(LX, LY, _lb + dz) for dz in (0.0, 0.0013, 0.0027, 0.0040, 0.0049)],
            [0.0009, 0.0019, 0.0022, 0.0019, 0.0009], 1, sides=8)
    bm_box(bm, (LX, LY, _lb - 0.0004), (0.0017, 0.0017, 0.0008), 0)
    bm_box(bm, (LX, LY, _lb + 0.0052), (0.0017, 0.0017, 0.0008), 0)
    bm_finish(bm, "board_lamp", [m_wood, m_glow], smooth=True)
    bpy.ops.object.light_add(type="POINT", location=(LX, LY, _lb + 0.0022))
    plight = bpy.context.object
    plight.data.color = (0.62, 0.88, 0.80)
    plight.data.shadow_soft_size = 0.004
    plight.data.use_shadow = False
    for fr, en in ((1, 0.0), (100, 0.0), (144, 0.55)):
        plight.data.energy = en
        plight.data.keyframe_insert("energy", frame=fr)

    # 窗里那点光：只给一盏，挂在最靠街的那扇窗后面 —— 它的作用是把石板街
    # 照出一条暖的横带，其余全靠材质自发光。
    if _WIN:
        bpy.ops.object.light_add(type="POINT", location=_WIN[0])
        wl = bpy.context.object
        wl.data.color = (1.0, 0.70, 0.40)
        wl.data.energy = float(os.environ.get("WIN_E", "0.30"))
        wl.data.shadow_soft_size = 0.010
        wl.data.use_shadow = False

    # ------------------------------------------------------------------
    #  光：一盏侧灯 + 一点天光 + 一盏背后的轮廓光
    # ------------------------------------------------------------------
    # 侧灯：从西南低角度压过来，投影朝东北拉长。**模型的高度全靠这道影
    # 读出来** —— 顺光拍沙盘，山是一块色斑；侧光拍，山是一条脊。
    bpy.ops.object.light_add(type="AREA", location=(-2.35, -2.90, 1.35))
    key = bpy.context.object
    key.data.shape = "SQUARE"
    key.data.size = float(os.environ.get("MAP_KEYSZ", "1.45"))
    key.data.energy = float(os.environ.get("MAP_E", "620.0"))
    key.data.color = (1.0, 0.885, 0.760)
    look_at(key, (0.02, -0.06, 0.02))

    # 天光：从水面那一侧低低地补。冷、弱、大 —— 它只做一件事：让朝北的
    # 坡面和人的正面不落到纯黑。强了就变成阴天的平光，山立刻塌。
    bpy.ops.object.light_add(type="AREA", location=(1.70, -1.35, 0.72))
    fill = bpy.context.object
    fill.data.size = 1.40
    fill.data.energy = float(os.environ.get("MAP_FILL", "11.0"))
    fill.data.color = (0.62, 0.74, 0.96)
    look_at(fill, (0.10, -0.10, 0.04))

    # 背后：从山后低角度打上来。**没有它，北边的山脊和黑背景糊成一体**，
    # 那块地的北缘就是一条看不见的边。
    bpy.ops.object.light_add(type="AREA", location=(0.18, 1.66, 0.40))
    rim = bpy.context.object
    rim.data.size = 1.30
    rim.data.energy = float(os.environ.get("MAP_RIM", "52.0"))
    rim.data.color = (0.54, 0.66, 0.90)
    look_at(rim, (-0.02, 0.24, 0.10))

    # 屋顶那一大片回弹光。**它是水的唯一光源。** 水面是一面镜子，镜子里
    # 如果只有一块黑天，它就是一条黑沟 —— 而真实的模型摄影里，屋里总有
    # 一面墙把光弹下来。给一盏大而弱的顶光，水才有一道横着的高光。
    bpy.ops.object.light_add(type="AREA", location=(0.10, 0.30, 3.10))
    sky = bpy.context.object
    sky.data.shape = "SQUARE"
    sky.data.size = 3.20
    sky.data.energy = float(os.environ.get("MAP_TOP", "48.0"))
    sky.data.color = (0.72, 0.78, 0.94)
    look_at(sky, (0.02, 0.02, 0.0))

    # ------------------------------------------------------------------
    #  机位：从渡口前退到四米外 —— 一次"这是实景 / 这是一块模型"的揭底
    # ------------------------------------------------------------------
    # 起点是上一版那个终帧的机位（它已经被验过：瓦垄、门、灯的箍都读得出）。
    # 终点比上一版的开场再退半米、抬高 15 厘米 —— 让地块的南缘和台座进画：
    # 那块地的**厚度**是这一镜唯一的"谎"，必须看见。
    # **方向是往下走的。** 上一版反过来：贴着房子起手、六秒里一路升高后退，
    # 最后露出整块沙盘 —— 观众看到的是"一块摆在桌上的模型"，而这一镜要的是
    # "从图上落进这个村子"。现在从 2.83 米高的整块地开始，一路降到街面高度，
    # 房子越来越大，最后停在离房子 0.3 米、几乎平视的位置。
    _P = [(-0.075, -3.560, 2.830),   # 0.0 s  高位：整块地连台座进画
          (-0.060, -2.760, 1.980),   # 1.2 s  开始下落
          (-0.020, -1.900, 1.120),   # 2.6 s
          (0.030, -1.150, 0.380),    # 4.2 s  加速
          (0.075, -0.610, 0.062)]    # 6.0 s  街面高度，离房子 0.3 m
    _Q = [(0.020, -0.010, 0.000),    # 整块地的中心
          (0.040, -0.120, 0.004),
          (0.080, -0.230, 0.010),
          (0.130, -0.280, 0.020),
          (0.170, -0.300, 0.030)]    # 最后落在渡口那几间房子上，接近水平
    _T = [0.0, 0.19, 0.43, 0.71, 1.0]
    cp = CamPath(_P, _Q, _T)
    # **收在街面时景深只剩几毫米。** f/8 + 50 mm 在 0.3 米处只有 ±2 mm 的
    # 景深，整幅画是一团柔光 —— 那是"模型"的质感，不是"一个地方"。
    # 收到 f/22，房子和路都咬得住，代价是一点衍射。
    cam_path(cp, F, lens=50, fstop=float(os.environ.get("MAP_FSTOP", "22.0")),
             shake=0.0010, report=True)
    setup_render("0", F)

# =====================================================================
if SHOT == "1":
    # 渡口：雨落。一个人在埠头提着灯，另一个人从岸上赶来，举手招呼。
    #
    # 上一版这一镜是"整幅水面 + 三条空船"：好看，但没有人，也没有渡口。
    # 现在改成"两个人在同一件事上" —— 渡口这件事要有两个人才能发生。
    #
    # 构图上两人故意不在一条线上：A 在埠头（高、远、偏右），B 沿岸边走（低、近、
    # 从画左进来）。一高一低一远一近，眼睛才会读成"他们在两个地方"，
    # 而不是"两个人站在一块儿"。
    F = DUR["1"]
    setup_world(PAPER, 1.05, ambient=0.44)
    setup_light(1.5, (58, 0, -22))
    setup_env("rain_dusk", azim=-38.0)
    # **水位是季节的函数。** 常水 0；汛期 +0.42（`SEASON=flood`），
    # 那时岸边那圈湿痕被淹掉一大半，白鹭站的地方也没了 —— 水自己会说话。
    _WL = 0.42 if os.environ.get("SEASON", "none").lower() == "flood" else 0.0
    river_bed(water="#B4BEB2")

    # —— 岸。没有岸就没有渡口，人也无处落脚。
    edge_of = bank_near(m=mat("bank_mud", "#4A453A", rough=0.97))

    # —— 木埠头。板缝留 0.014，眼睛才知道它是一排板拼的。
    JX, JY0, JY1, JZ, JW = 1.55, 3.62, 7.42, 0.665, 1.06
    jetty(JX, JY0, JY1, z=JZ, w=JW)
    DECK = JZ                              # 板面（板厚 0.026，中心在 z-0.013）

    # —— A：站在埠头头上，提灯。面朝 B 来的方向。
    A_AT, A_RZ = (JX, 6.50), math.radians(-40.0)
    rootA, armA = _person("ferry", (A_AT[0], A_AT[1], DECK), A_RZ, H=1.735,
                          col_coat="#544B3C", col_trouser="#453E31",
                          col_sash="#2F2922")
    humanoid.apply_pose(armA, _spec({
        ("clavicle.L", X_AX): -12.0,
        ("upper_arm.L", X_AX): -58.0, ("upper_arm.L", Y_AX): 10.0,
        ("forearm.L", X_AX): -56.0, ("hand.L", X_AX): -8.0,
        ("upper_arm.R", X_AX): 10.0, ("forearm.R", X_AX): -24.0,
        ("hand.R", X_AX): -6.0,
        ("head", X_AX): -7.0, ("head", Z_AX): 9.0, ("neck", X_AX): -4.0,
        ("chest", X_AX): -4.0, ("spine", X_AX): -2.0,
    }))
    # 灯挂在左手上。位置从**停好之后的手骨**反算 —— 手抬多高、转多少度，
    # 灯就跟到哪儿，不需要再手填一个坐标然后每次调姿势都跟着改。
    bpy.context.view_layer.update()
    _h = armA.matrix_world @ armA.pose.bones["hand.L"].head
    paper_lantern("lamp_ferry", (_h.x, _h.y, _h.z - 0.205), r=0.100, h=0.240,
                  energy=34.0)

    # —— B：沿岸边走来。入场时在画外，走到埠头根上，站定，手还举着。
    B_X0, B_X1 = -4.95, 0.62
    B_Y0, B_Y1 = 2.42, 3.10
    B_Z = 0.150                            # 岸顶标高
    WALK_F = 200                           # 8.3 s 走完，剩下的时间站定
    CYC = 40                               # 一个步态周期；0.70 m/s × 40/24 s ≈ 1.17 m
    B_RZ = math.radians(76.0)              # 朝向：沿 +X，胸略偏镜头
    rootB, armB = _person("walk", (B_X0, B_Y0, B_Z), B_RZ, H=1.700,
                          col_coat="#5B5242", col_trouser="#4C4536",
                          col_sash="#332C23")

    for f in range(1, F + 2, 2):
        t = min(1.0, (f - 1) / float(WALK_F - 1))
        u = ((f - 1) % CYC) / float(CYC)
        a = max(0.0, min(1.0, (f - WALK_F) / 14.0))     # 走完 → 站定，14 帧过渡
        pose = _mix(_gait(u), _stand_hail(), a) if f <= WALK_F else _stand_hail()
        rootB.location = (B_X0 + (B_X1 - B_X0) * t,
                          B_Y0 + (B_Y1 - B_Y0) * t,
                          B_Z - 0.017 * math.cos(4.0 * math.pi * u) * (1.0 - a))
        rootB.keyframe_insert("location", frame=f)
        humanoid.apply_pose(armB, _spec(pose))
        for pb in armB.pose.bones:
            pb.keyframe_insert("rotation_quaternion", frame=f)

    # —— 三条船：待渡的靠在埠头边上，另外两条在江心（在渡 / 已渡）
    m_rain = mat("rain", "#8FA0A2", emit=0.35)
    boats_def = [(2.95, 8.05, 0.0, 4.3, 1.18, 0.46, 1.50, True),
                 (4.35, 14.20, 0.0, 3.5, 0.98, 0.40, 0.16, False),
                 (8.60, 21.00, 0.0, 3.0, 0.86, 0.34, -0.28, False)]
    boats = []
    for i, (x, y, z, L, W, D, rz, cp) in enumerate(boats_def):
        ob = boat("boat_%d" % i, (x, y, z), L, W, D, M_INK, rot=(0, 0, rz),
                  canopy=cp)
        boats.append((ob, x, y, z, rz, i))
        if i == 0:                                  # 只有待渡那条有缆
            px, py = JX + JW * 0.5 - 0.06, JY1 - 0.26
            cyl("moor_post", (px, py, DECK + 0.31), 0.042, 0.62, M_INK, verts=10)
            aa = Vector((2.42, y - 0.26, D * 0.7))
            bb = Vector((px, py, DECK + 0.56))
            rope = cyl("moor_rope", ((aa + bb) * 0.5), 0.010, (bb - aa).length,
                       M_INK, verts=6)
            rope.rotation_mode = "QUATERNION"
            rope.rotation_quaternion = (bb - aa).to_track_quat("Z", "Y")

    RAIN_H = 8.0
    r1 = rain_mesh("rain_a", 3000, (-9, 9), (-7, 22), (0.2, RAIN_H + 0.2), 0.0015, m_rain, 0.12, 0.30,
                   slant=WIND)
    r2 = rain_mesh("rain_b", 3000, (-9, 9), (-7, 22), (RAIN_H + 0.2, RAIN_H * 2 + 0.2), 0.0015, m_rain, 0.12, 0.30,
                   slant=WIND)
    rain_anim([r1, r2], F, RAIN_H, slant=WIND, speed=WIND_SPEED)
    for ob, x, y, z, rz, i in boats:
        phase, amp = i * 2.1, 0.028 - i * 0.004
        for f in range(1, F + 2, 3):
            t = (f - 1) / FPS
            ob.location = (x, y, z + amp * math.sin(t * 2.2 + phase))
            ob.rotation_euler = (amp * 0.9 * math.sin(t * 2.0 + phase + 0.6), 0,
                                 rz + amp * 1.6 * math.sin(t * 1.7 + phase))
            ob.keyframe_insert("location", frame=f)
            ob.keyframe_insert("rotation_euler", frame=f)
    cam_rig((0.25, -6.75, 1.28), (-0.10, -4.55, 1.46),
            (-0.4, 14, 1.30), (-0.55, 14, 1.24), F, lens=46, fstop=11.0)
    setup_render("1", F)

# =====================================================================
elif SHOT == "2":
    # 伞摊：五柄靛青油纸伞一字排开，老人坐成一柄收拢的伞
    F = DUR["2"]
    setup_world(PAPER, 0.95)
    setup_light(1.9, (52, 0, -32))
    setup_env("rain_day", azim=-42.0)
    m_wall = mat("wall", "#DBD2BC")
    m_ground = mat("ground", "#6E6350")
    m_um = mat("umbrella", INDIGO)
    m_um2 = mat("umbrella2", "#2C3E46")
    m_wood = mat("wood", "#6E5138")
    m_rib = mat("um_rib", "#2A4351", rough=0.78)
    m_rope = mat("um_rope", "#7A6440", rough=0.9)
    m_rain = mat("rain", "#8FA0A2", emit=0.30)

    # 墙只做 3 米高 —— 上一版 6.4 米，整幅画没有一条天，
    # 观众看不到光源在哪，画面自然就"平"。
    WALL_H = 2.42
    cube("wall", (0, 5.4, WALL_H * 0.5), (40, 0.4, WALL_H), m_wall)
    # 石基：墙脚一圈条石，把墙"坐"在地上
    m_plinth = mat("plinth_stone", "#6A6252")
    cube("plinth", (0, 5.15, 0.28), (40, 0.12, 0.56), m_plinth)
    # 木梁：灰泥与瓦口之间的一道横木
    m_beam = mat("beam_wood", "#5A4632")
    cube("beam", (0, 5.16, WALL_H - 0.11), (40, 0.10, 0.22), m_beam)
    eave("eave", -14.0, 14.0, 5.16, WALL_H + 0.02,
         mat("roof_tile", "#565049", rough=0.78), m_beam)
    cube("ground", (0, 0, -0.05), (40, 14, 0.1), m_ground)

    # 五柄撑开的油纸伞一字排开，各带一只木伞架。
    # 中间留出近两米的空档 —— 摊主坐在那儿，两边都是伞，这比把人塞进伞底下好看。
    umbrellas = [(-1.78, 2.20, 1.03, -0.34, 0.540), (-1.02, 2.16, 0.99, -0.30, 0.520),
                 (-0.26, 2.22, 1.05, -0.36, 0.550), (1.72, 2.18, 1.01, -0.31, 0.530),
                 (2.44, 2.24, 1.06, -0.35, 0.545)]
    for i, (x, yc, h, rx, r) in enumerate(umbrellas):
        mm = m_um if i % 2 == 0 else m_um2
        by = yc - h * math.sin(-rx)          # 伞面中心在 yc，反推伞柄的落地点
        umbrella("um%d" % i, (x, by, 0.0), h, r, 0.40, mm, m_rib, m_wood, m_rope,
                 rot=(rx, 0, 0.0), ribs=16, stand=True)

    # 摊主：一个穿汉服的老人，跪坐在两排伞中间
    hanfu("oldman", (0.72, 2.72, 0.0), facing=0.08, s=1.0)

    # 他手边靠着一柄收拢的伞 —— 收伞的褶与捆绳是另一套几何
    umbrella("um_closed", (1.16, 2.62, 0.0), 0.99, 0.52, 0.34, m_um2, m_rib, m_wood,
             m_rope, rot=(0.10, 0.28, 0.0), closed=True)

    RAIN_H = 6.0
    r1 = rain_mesh("rain_a", 2400, (-6, 6), (-4, 4), (0.3, RAIN_H), 0.0010, m_rain, 0.10, 0.24,
                   slant=WIND)
    r2 = rain_mesh("rain_b", 2400, (-6, 6), (-4, 4), (RAIN_H, RAIN_H * 2), 0.0010, m_rain, 0.10, 0.24,
                   slant=WIND)
    rain_anim([r1, r2], F, RAIN_H, slant=WIND, speed=WIND_SPEED)
    # 由右向左横移：先扫过伞排，最后停在摊主身上
    cam_rig((1.95, -3.80, 1.32), (-0.75, -3.45, 1.18),
            (1.55, 2.45, 1.02), (0.55, 2.60, 0.98), F, lens=46, fstop=4.0, focus=4.6)
    setup_render("2", F)

# =====================================================================
elif SHOT == "3":
    # 伞的特写：一柄伞撑在雨里，镜头绕弧下降
    F = DUR["3"]
    setup_world(PAPER, 0.92, ambient=0.40)
    setup_light(2.1, (54, 0, -34))
    # sun_angle 是阴影的软硬：1.6° 是晴天的针尖影，落在湿泥上就是一块黑窟窿。
    # 阴雨天太阳被云磨散，15° 才给出该有的半影。
    # **不再是摄影棚里的一块湿地 + 一堵假墙。** 这一镜现在站在村子那条
    # 沿河街上：左手机是房子的墙与檐，右手边是河 —— 同一批房子、同一条水。
    set_time(19.05, azim=-40.0)
    river_bed()
    bank_near(x0=-260.0, x1=160.0, y_back=-240.0, nx=340, nt=52, wet=True,
              m=mat("bank_mud", "#332F27", rough=0.74))
    shore_village()
    m_um = mat("umbrella", INDIGO)
    m_wood = mat("wood", "#6E5138")
    m_rain = mat("rain", "#93A0A2", emit=0.06)
    m_wall3 = mat("wall3", "#8E8676")

    m_ground = mat("stone_wet", "#6C6557", rough=0.72)

    # 伞：十二道伞骨、分片伞面、沿口包边、竹节伞杆。
    # 没有伞骨，伞就只是个三角锥 —— 雨打在上面没有一根线是硬的。
    m_rib = mat("rib", "#2A4351", rough=0.78)
    m_rope = mat("um_rope", "#7A6440", rough=0.9)
    # 二十四根伞骨：十二根的分片太宽，近景会读成"沙滩伞"。
    # 油纸伞的密骨是它最容易认的特征之一。
    # 伞插在街上（x −18.6、y 3.0）—— 离岸沿一米，正是摊子该摆的地方
    umbrella("um", (-18.60, 3.00, 0.150), 1.06, 0.64, 0.26, m_um, m_rib, m_wood,
             m_rope, rot=(-0.12, 0.0, 0.05), ribs=24)
    # 三个扁圆片假装雨打出的水圈 —— 这是二维的手绘办法。
    # 写实模式下地面自己就会积水反光，再叠三枚硬币反而假。
    if not REAL:
        for i, (rx, ry, rr, dz) in enumerate([(0.30, 0.05, 0.10, 0.0), (-0.28, 0.12, 0.09, 0.0),
                                              (0.05, -0.20, 0.07, 0.02)]):
            cyl("ripple_%d" % i, (rx, 0.5 + ry, 0.006 + dz), rr, 0.004, m_ground, verts=32)

    RAIN_H = 5.0
    # 雨丝不要在镜头两米内下 —— 那一段的每一根都会变成一个模糊的大白条
    r1 = rain_mesh("rain_a", 1500, (-4.2, 4.2), (1.0, 5.0), (0.2, RAIN_H), 0.0019,
                   m_rain, 0.10, 0.24, slant=(0.07, 0.02))
    r2 = rain_mesh("rain_b", 1500, (-4.2, 4.2), (1.0, 5.0), (RAIN_H, RAIN_H * 2), 0.0019,
                   m_rain, 0.10, 0.24, slant=(0.07, 0.02))
    rain_anim([r1, r2], F, RAIN_H, slant=(0.07, 0.02), speed=6.8)
    # 弧线：从右前高位绕到正前低位
    # 退到 3.5 m 外：伞只占半幅，才看得见湿地与雨
    # 机位必须**低于伞沿**：高过伞头就只能看见一只斗笠。
    # 伞沿在 0.93，镜头压到 1.16 才同时看得见伞下的骨架和伞面的剪影。
    # **沿街拍，不横切。** 这条街只有三米宽，横着退不到 3.5 米去；
    # 顺着街道看过去，左边是墙与檐、右边是河，街才有纵深。
    cam_rig((-14.55, 2.35, 1.20), (-15.40, 2.55, 1.10),
            (-18.60, 3.00, 0.98), (-18.60, 3.00, 0.94), F, lens=50, fstop=2.8,
            focus=4.2)
    setup_render("3", F)

# =====================================================================
elif SHOT == "4":
    # 夜灯：青瓷罩里一盏灯，摊开的账册与笔；灯由暗转明
    #
    # 上一版三处硬伤，全部按"实体"重做：
    #   1) 页芯读成两块实心板 —— 20 张 1.1 mm 的薄片在这个机位上糊成了一块。
    #      真实书口不是"每页一条线"，是"一摞纸：边缘参差 + 每几页一道暗缝 +
    #      扇形张开"。所以改 30 张 0.24 mm，书口宽度逐张随机 0~1.6 mm，
    #      越靠上翘得越多，每 6 张夹一张深色护页。
    #   2) 账册上一个字都没有 —— 那它就是一块裁好的纸。账格 + 墨字 + 朱印，
    #      字 10 mm、笔画 1.2 mm，这个机位约 3 px，够读成"写满了"。
    #   3) 上半幅是纯黑虚空，灯照不到任何东西 —— 那不是"夜"，是"棚拍"。
    #      补一面墙、一扇开着的窗，灯必须在墙上打出一圈光。
    F = DUR["4"]
    setup_world("#131A1C", 1.0, ambient=0.5)
    setup_env("night", azim=95.0)

    # ---- 台面。0.4375 m 是桌面高度，上一版 TOP=0.49 让整本册子浮空了 5 cm ----
    TABLE_TOP = 0.4375
    TOP = TABLE_TOP

    # 木纹基准频率 7.0：默认 2.2 在这个尺度上是三道 25 cm 宽的色带，一眼假
    m_table = look.wood("table_oak", dark="#37281B", light="#7B6142",
                        rough=0.58, grain=26.0, scale=7.0, bump=0.26,
                        wet=0.0, weather=True, dirt_top=0.45)
    m_leaf = look.paper_page("page_leaf", base="#D9CFB4")
    m_leaf2 = look.paper_page("page_shield", base="#B3A88C")
    m_cover = look.cloth("book_cover", base="#2E3A38", weave="#39463F",
                         rough=0.82, sheen=0.22)
    m_spine = look.cloth("book_spine", base="#222C2A", weave="#2E3834",
                         rough=0.88, sheen=0.16)
    m_celadon = look.ceramic("celadon_glaze", base="#8FB3A6", rough=0.15, crackle=0.85)
    m_inkpot = look.ceramic("ink_dish", base="#7FA79A", rough=0.13, crackle=0.6)
    m_ink = look.plain("ink_liquid", "#0C0E0C", rough=0.06)
    # 笔杆是竹子，不是一根上过漆的圆棒 —— 名字里带 bamboo，
    # 材质层才会给它竹节和竖向纤维；写 plain 就只能得到一根塑料棍。
    m_brush = mat("brush_bamboo", "#7A5E3A", rough=0.58)
    m_hair = look.plain("brush_tip", "#1C1712", rough=0.42)
    m_rail = look.plain("ledger_rail", "#8E3A2C", rough=0.74)
    m_char = look.plain("ledger_ink", "#221C16", rough=0.52)
    m_seal = look.plain("ledger_seal", "#9C3728", rough=0.66)
    m_rain = mat("rain", "#8FA3A8", emit=0.35)
    # 室内石灰浆：contrast 0.15。默认 0.55 是外墙的岁月，
    # 用在 1 米见方的内墙上，灯一照就是一整块锈斑。
    m_wall = look.limewash("room_wall", base="#6A6355", rough=0.96, tooth=60.0)
    m_lat = look.wood("lattice", dark="#241C14", light="#453626", rough=0.72,
                      grain=20.0, scale=9.0, bump=0.22, wet=0.0, dirt_top=0.2)

    # 窗外：雨夜的灰蓝天光。它是画面里唯一的冷光源，
    # 也是"室内"这两个字唯一的证据 —— 没有它，灯只是打在一块板上。
    # 颜色必须随高度变：一片平色的天，隔着窗棂看就是一块塑料板。
    m_skyout = bpy.data.materials.new("sky_out")
    m_skyout.use_nodes = True
    _snt = m_skyout.node_tree
    _sb = _snt.nodes.get("Principled BSDF")
    _sb.inputs["Base Color"].default_value = srgb("#222C31")
    _sb.inputs["Roughness"].default_value = 0.95
    _stc = _snt.nodes.new("ShaderNodeTexCoord")
    _ssp = _snt.nodes.new("ShaderNodeSeparateXYZ")
    _sgr = _snt.nodes.new("ShaderNodeValToRGB")
    _sgr.color_ramp.elements[0].position = 0.40
    _sgr.color_ramp.elements[0].color = srgb("#61798A")     # 地平线附近：稍亮
    _sgr.color_ramp.elements[1].position = 0.95
    _sgr.color_ramp.elements[1].color = srgb("#141D25")     # 天顶：沉
    _snt.links.new(_stc.outputs["Generated"], _ssp.inputs["Vector"])
    _snt.links.new(_ssp.outputs["Z"], _sgr.inputs["Fac"])
    for _k in ("Emission Color", "Emission"):
        if _k in _sb.inputs:
            _snt.links.new(_sgr.outputs["Color"], _sb.inputs[_k])
    if "Emission Strength" in _sb.inputs:
        _sb.inputs["Emission Strength"].default_value = 0.55

    cube("table", (0, 0.09, TABLE_TOP - 0.0225), (1.10, 0.64, 0.045), m_table)

    # =================================================================
    #  账册：封皮 + 30 张薄页 × 两侧 + 书脊 + 账格墨字 + 朱印
    # =================================================================
    BW, BD = 0.148, 0.208          # 单页宽 / 深（全长，米）
    GAP = 0.008                    # 书脊缝
    BY = 0.012                     # 册子在桌面上的 y 位置
    COV_T = 0.0028
    Z0 = TABLE_TOP + COV_T         # 页芯起始高度
    NLEAF, LEAF_T = 30, 0.00024
    rnd = random.Random(11)

    cube("cover", (0, BY, TABLE_TOP + COV_T / 2),
         (2 * BW + 0.012, BD + 0.012, COV_T), m_cover)

    bm = bmesh.new()
    for sgn in (-1, 1):
        for i in range(NLEAF):
            t = i / (NLEAF - 1.0)
            theta = (0.006 + 0.030 * t ** 1.25) * sgn      # 扇形张开，上面翘得多
            w = BW - 0.0016 * (0.30 + 0.70 * rnd.random())  # 书口逐张参差
            bm_box(bm, (sgn * (GAP / 2 + w / 2),
                        BY + rnd.uniform(-0.0006, 0.0006),
                        Z0 + LEAF_T * (i + 0.5)),
                   (w, BD - 0.0022 * rnd.random(), LEAF_T),
                   mi=1 if (i % 6 == 5) else 0,
                   rot=(0, -theta, rnd.uniform(-0.0008, 0.0008)))
    bm_finish(bm, "leaves", [m_leaf, m_leaf2])

    cube("spine", (0, BY, TABLE_TOP + COV_T + 0.0075),
         (GAP + 0.006, BD + 0.008, 0.015), m_spine)

    # 页面上刻账格与墨字。局部坐标：纸面 z=0，x 从书脊向书口，y 沿书口方向。
    # 建完整体做一次 T(页心) · R(同页的倾角) 变换，才会严丝合缝躺在纸面上。
    def page_ink(sgn, cx, cy, cz, theta):
        bm2 = bmesh.new()
        hx = BW / 2 - 0.012
        hy = BD / 2 - 0.016
        ncol = 6
        PITCH = 0.0108                  # 字距 10.8 mm，字高 8.4 mm —— 竖排的密度
        nrow = int(2 * hy / PITCH)
        T = 0.00013                    # 墨迹抬离纸面 0.13 mm，压住 z-fighting
        # 只有竖格线。加了横格立刻变成五线谱 —— 竖排书的"行"是靠字排出来的，
        # 不是靠线画出来的。
        for i in range(ncol + 1):
            bm_box(bm2, (-hx + 2 * hx * i / ncol, 0, 0),
                   (0.0009, 2 * hy, 0.00007), mi=0)
        for i in range(ncol):
            px0 = -hx + 2 * hx * (i + 0.5) / ncol
            for j in range(nrow):
                if rnd.random() < 0.12:
                    continue           # 空字：满版反而假
                py0 = -hy + PITCH * (j + 0.5)
                # 一个字 = 三笔（竖 + 横 + 斜），每笔各带一点抖动。
                # 两三道横杠并排会读成"三"，所以必须有一笔是斜的。
                bm_box(bm2, (px0 + rnd.uniform(-0.0008, 0.0008),
                             py0 + rnd.uniform(-0.0007, 0.0007), 0),
                       (0.0015, 0.0082, 0.00006), mi=1,
                       rot=(0, 0, rnd.uniform(-0.06, 0.06)))
                bm_box(bm2, (px0 + rnd.uniform(-0.0009, 0.0009), py0, 0),
                       (rnd.uniform(0.0046, 0.0070), 0.0013, 0.00006), mi=1,
                       rot=(0, 0, rnd.uniform(-0.10, 0.10)))
                bm_box(bm2, (px0 + rnd.uniform(-0.0012, 0.0012),
                             py0 + rnd.uniform(-0.0012, 0.0012), 0),
                       (0.0014, rnd.uniform(0.0040, 0.0066), 0.00006), mi=1,
                       rot=(0, 0, rnd.uniform(0.35, 0.85)))
        # 朱印：外框 + 内留白。这个尺寸下红框圈白就是印
        sx, sy = hx - 0.026, -hy + 0.024
        bm_box(bm2, (sx, sy, 0), (0.0165, 0.0165, 0.00009), mi=2)
        bm_box(bm2, (sx, sy, 0), (0.0122, 0.0122, 0.00013), mi=1)
        R = Euler((0, -theta, 0), "XYZ").to_matrix().to_4x4()
        M = (Matrix.Translation(Vector((cx, cy, cz))) @ R
             @ Matrix.Translation(Vector((0, 0, LEAF_T / 2 + T))))
        bmesh.ops.transform(bm2, matrix=M, verts=list(bm2.verts))
        bm_finish(bm2, "ink_%d" % (sgn + 2), [m_rail, m_char, m_seal])

    for sgn in (-1, 1):
        w = BW - 0.0016 * 0.55
        page_ink(sgn, sgn * (GAP / 2 + w / 2), BY,
                 Z0 + LEAF_T * (NLEAF - 0.5), 0.036 * sgn)

    # 墨碟与笔：上一版 x=-0.238 正好被切在画左外。挪进来，笔尖落在碟里、
    # 笔杆压在左页上 —— 写完搁笔，这是"有人在这儿"最便宜的证据。
    cyl("inkpot", (-0.168, -0.132, TOP + 0.007), 0.045, 0.014, m_inkpot, verts=40)
    cyl("ink", (-0.168, -0.132, TOP + 0.0142), 0.037, 0.0014, m_ink, verts=36)

    # 毛笔：局部 +Z 是从笔尖到笔尾，建完再用一个旋转差把 +Z 转到实际朝向。
    TIP = Vector((-0.183, -0.157, TOP + 0.016))
    DIRN = Vector((0.55, 0.835, 0.0)).normalized()
    bmh = bmesh.new()
    bh = [ellipse_ring(0, 0, z, r, r, 14) for z, r in
          ((0.0000, 0.0006), (0.0075, 0.0030), (0.0165, 0.0053),
           (0.0248, 0.0064), (0.0310, 0.0067))]
    bm_loft(bmh, bh)
    ROT = Vector((0, 0, 1)).rotation_difference(DIRN).to_matrix().to_4x4()
    bmesh.ops.transform(bmh, matrix=Matrix.Translation(TIP) @ ROT,
                        verts=list(bmh.verts))
    bm_finish(bmh, "brush_hair", [m_hair], smooth=True)
    bms = bmesh.new()
    bs = [ellipse_ring(0, 0, z, r, r, 14) for z, r in
          ((0.0280, 0.0069), (0.0330, 0.0071), (0.0400, 0.0060),
           (0.1100, 0.0052), (0.1950, 0.0048), (0.2050, 0.0038))]
    bm_loft(bms, bs)
    bmesh.ops.transform(bms, matrix=Matrix.Translation(TIP) @ ROT,
                        verts=list(bms.verts))
    bm_finish(bms, "brush_shaft", [m_brush], smooth=True)

    # =================================================================
    #  青瓷罩灯：立柱 + 罩子。罩口必须真正悬空 ——
    #  上一版是做在一个实心托盘上的，光从口里出来立刻被盘面挡死，
    #  桌面只剩一圈边光。灯要照到桌子，口沿下面就得是空的。
    # =================================================================
    LX, LY = 0.310, 0.232
    cyl("lamp_foot", (LX, LY, TOP + 0.007), 0.052, 0.014, m_celadon, verts=44)
    cyl("lamp_stem", (LX, LY, TOP + 0.044), 0.0140, 0.062, m_celadon, verts=28)

    # 灯罩：瓷是薄的，光要透得出来，但瓷胎有厚薄 —— 光斑必须不均匀。
    #
    # 关键一步：Base Color 压到近乎黑，外观全部交给自发光。
    # 因为灯罩必须关掉"对自己投影"，否则它会把里面的点光源挡死；
    # 一关，罩子外表面就被 6 cm 外那个点光源以零距离直射 ——
    # 无论能量给多小，都会烧成一颗均匀的白蛋。让它不反光，问题就没了：
    # 一个正在发光的罩子本来就没有多少明暗，它的形状由自发光自己长出来。
    m_warm = bpy.data.materials.new("lamp_porcelain")
    m_warm.use_nodes = True
    _nt = m_warm.node_tree
    wb = _nt.nodes.get("Principled BSDF")
    wb.inputs["Base Color"].default_value = srgb("#171009")
    wb.inputs["Roughness"].default_value = 0.62
    for _k in ("Specular IOR Level", "Specular"):
        if _k in wb.inputs:
            wb.inputs[_k].default_value = 0.06
            break
    _tn = _nt.nodes.new("ShaderNodeTexNoise")
    # 26 的尺度在这只 14 cm 的罩子上是 5 cm 的大斑，读成"玻璃里熏了烟"。
    # 瓷胎的厚薄差在毫米级，所以频率要高、幅度要小。
    # 120 的尺度在这个机位是 8 mm 一块，400 px 的罩子上就是一个个可见的灰斑 ——
    # 读出来像花岗岩，不像瓷。瓷的厚薄差在 1–2 mm，尺度必须给到 600 以上，
    # 幅度再压到 0.9 以上：只做"不那么匀"的一点点暗示。
    _tn.inputs["Scale"].default_value = 620.0
    _tn.inputs["Detail"].default_value = 3.0
    _tco = _nt.nodes.new("ShaderNodeTexCoord")
    _nt.links.new(_tco.outputs["Object"], _tn.inputs["Vector"])
    _thick = _nt.nodes.new("ShaderNodeValToRGB")     # 厚薄 → 0.80..1.0
    _thick.color_ramp.elements[0].position = 0.32
    _thick.color_ramp.elements[0].color = srgb("#E4E4E4")
    _thick.color_ramp.elements[1].position = 0.76
    _thick.color_ramp.elements[1].color = srgb("#FFFFFF")
    _nt.links.new(_tn.outputs["Fac"], _thick.inputs["Fac"])
    # 火在下面：下段最亮，越往上越沉。用 Generated Z，不能用世界 Z（灯一动就错）
    _sp = _nt.nodes.new("ShaderNodeSeparateXYZ")
    _gr = _nt.nodes.new("ShaderNodeValToRGB")
    _gr.color_ramp.elements[0].position = 0.06
    _gr.color_ramp.elements[0].color = srgb("#FFEBC8")
    _gr.color_ramp.elements[1].position = 0.78
    _gr.color_ramp.elements[1].color = srgb("#6E4622")
    _nt.links.new(_tco.outputs["Generated"], _sp.inputs["Vector"])
    _nt.links.new(_sp.outputs["Z"], _gr.inputs["Fac"])
    _grad = _nt.nodes.new("ShaderNodeMixRGB")
    _grad.blend_type = "MULTIPLY"
    _grad.inputs["Fac"].default_value = 0.75
    _nt.links.new(_gr.outputs["Color"], _grad.inputs[1])
    _nt.links.new(_thick.outputs["Color"], _grad.inputs[2])
    _nt.links.new(_grad.outputs["Color"], wb.inputs["Emission Color"])
    es = wb.inputs["Emission Strength"]
    for f, v in ((1, 0.62), (70, 0.78), (F, 0.92)):
        es.default_value = v
        es.keyframe_insert("default_value", frame=f)

    # 灯罩。上一版是把一颗球捏成葫芦，顶上还留了个乳头 —— 那不是灯罩。
    # 真东西是旋出来的：口沿外撇、腹部微鼓、上部收细、顶端开一个出火的圆口。
    # 有那个口，轮廓上就有一个"洞"而不是一个"尖"，一眼就知道里面在烧东西。
    _zc = TOP + 0.078
    _prof = ((0.000, 0.0720), (0.005, 0.0758), (0.013, 0.0690),
             (0.026, 0.0640), (0.048, 0.0652), (0.072, 0.0662),
             (0.094, 0.0632), (0.112, 0.0555), (0.128, 0.0432),
             (0.140, 0.0312), (0.145, 0.0292))
    bmsh = bmesh.new()
    bm_loft(bmsh, [ellipse_ring(LX, LY, _zc + z, r, r, 44) for z, r in _prof])
    shade = bm_finish(bmsh, "shade", [m_warm], smooth=True)
    # 罩子不挡自己里面的火 —— 它本来就是个透光的挡风罩。
    try:
        shade.visible_shadow = False
    except Exception:
        pass

    # 顶口那圈瓷沿：它让"洞"有个边，不然就是个缺口
    # 顶口那圈瓷沿：厚一点（9 mm）才是一个"口"，薄片会读成一圈胶带
    cyl("shade_throat", (LX, LY, _zc + 0.1445), 0.0316, 0.0090, m_celadon, verts=48)

    bpy.ops.object.light_add(type="POINT", location=(LX, LY, TOP + 0.140))
    lp = bpy.context.object
    lp.name = "lamp_core"
    lp.data.color = srgb("#FFC182")[:3]
    # 0.075 ≈ 口径的一半。真实灯罩把火摊成一整片口沿的面，
    # 光源尺寸给足，投影边缘才有过渡，桌面才不是一圈生硬的聚光。
    lp.data.shadow_soft_size = 0.090
    for f, v in ((1, 4.0), (70, 8.0), (F, 12.5)):
        lp.data.energy = v
        lp.data.keyframe_insert("energy", frame=f)

    # =================================================================
    #  墙与窗：灯必须照在什么东西上，画面才有"室内"
    # =================================================================
    WY, WT = 1.14, 0.07
    cube("wall_l", (-1.36, WY, 1.15), (1.38, WT, 2.30), m_wall)
    cube("wall_r", (1.09, WY, 1.15), (1.90, WT, 2.30), m_wall)
    cube("wall_b", (-0.27, WY, 0.00), (0.82, WT, 0.80), m_wall)
    cube("wall_t", (-0.27, WY, 1.72), (0.82, WT, 1.16), m_wall)
    # 窗外：一块自发光的灰蓝天，雨在后面下
    cube("sky_out", (0, 2.62, 0.50), (8.00, 0.05, 2.20), m_skyout)
    # 窗洞 x -0.68..0.14，z 0.40..1.14
    cube("win_sill", (-0.27, 1.055, 0.393), (1.00, 0.155, 0.026), m_lat)
    cube("win_top", (-0.27, 1.075, 1.162), (0.90, 0.06, 0.045), m_lat)
    cube("win_l", (-0.702, 1.075, 0.77), (0.048, 0.06, 0.74), m_lat)
    cube("win_r", (0.162, 1.075, 0.77), (0.048, 0.06, 0.74), m_lat)
    bm = bmesh.new()
    for i in range(1, 10):                     # 竖棂
        bm_box(bm, (-0.68 + 0.82 * i / 10.0, 1.060, 0.77), (0.010, 0.018, 0.74))
    for j in range(1, 7):                      # 横棂
        bm_box(bm, (-0.27, 1.060, 0.40 + 0.74 * j / 7.0), (0.82, 0.018, 0.0095))
    bm_finish(bm, "lattice_bars", [m_lat])

    # 檐下冷光：从窗那边进来的天光。只做压边，别当主光 ——
    # 上一版给了 16 W，比灯还亮，于是桌面上什么形状都没有了。
    bpy.ops.object.light_add(type="AREA", location=(-0.42, 0.98, 0.95))
    fill = bpy.context.object
    fill.data.energy = 4.2
    fill.data.size = 0.80
    fill.data.color = srgb("#7E97A8")[:3]
    look_at(fill, (0.0, 0.10, 0.50))

    # 灯罩下沿的反弹：真实环境里桌面会把这个光弹回页面上
    bpy.ops.object.light_add(type="AREA", location=(0.10, -0.06, 0.70))
    bounce = bpy.context.object
    bounce.data.energy = 1.6
    bounce.data.use_shadow = False
    bounce.data.size = 0.70
    bounce.data.color = srgb("#FFC98A")[:3]
    look_at(bounce, (-0.02, 0.10, 0.50))

    # 雨在窗外。上一版下在 y=1.15..2.85 —— 那是墙后面，
    # 没有墙时看着像室内下雨，有了墙就全被挡住。
    # 110 条/段的密度在窗洞里读成"几根竖棍"，雨是靠数量成形的。
    RAIN_H = 1.0
    bands = []
    for i in range(8):
        b = rain_mesh("rain_%d" % i, 2600, (-1.05, 0.55), (1.20, 2.52),
                      (0.30 + i * RAIN_H, 0.30 + (i + 1) * RAIN_H),
                      0.0024, m_rain, 0.14, 0.34, slant=WIND)
        bands.append(b)
    rain_anim(bands, F, RAIN_H * len(bands), slant=WIND, speed=WIND_SPEED)
    cam_rig((0.03, -0.95, 0.79), (0.10, -0.86, 0.775),
            (0.02, 0.05, 0.528), (0.08, 0.07, 0.528), F, lens=46, shake=0.0016, fstop=2.8)
    setup_render("4", F)

# =====================================================================
elif SHOT == "5":
    # 离岸：一条船带着青灯走远
    F = DUR["5"]
    setup_world("#889492", 0.78, ambient=0.44)
    setup_light(0.55, (64, 0, -18), color="#E8D9BE")
    # **同一片河、同一个埠头。** 这一镜原来自己铺了一条河，水色都和 s7 不同；
    # 现在船从真的埠头解缆，镜头站在甲板上看它走。
    set_time(19.45, azim=-104.0)
    river_bed()
    bank_near(x0=-260.0, x1=160.0, y_back=-240.0, nx=340, nt=52, wet=True,
              m=mat("bank_mud", "#332F27", rough=0.74))
    shore_village()
    JX5, JY0_5, JY1_5, JZ5, JW5 = 1.55, 2.90, 7.42, 0.665, 1.06
    jetty(JX5, JY0_5, JY1_5, z=JZ5, w=JW5)
    m_rain = mat("rain", "#8FA0A2", emit=0.35)
    m_mist = mat("mist", "#C9C6B4", rough=1.0)
    haze = bpy.data.materials.new("haze")
    haze.use_nodes = True
    hb = haze.node_tree.nodes.get("Principled BSDF")
    hb.inputs["Base Color"].default_value = srgb("#C9C6B4")
    hb.inputs["Alpha"].default_value = 0.45

    b = boat("boat_hero", (2.20, 12.00, 0.0), 4.3, 1.18, 0.46, M_INK,
             rot=(0, 0, 0.06), canopy=True, lantern=True)
    # 灯球的局部挂点必须和船体里的灯杆严格对齐，否则一动就脱开。
    # 灯球本身已经是船体网格的一部分，只有光源需要单独挂 —— 直接做船的
    # 子节点，船怎么晃灯就怎么晃，省掉一整套逐帧关键帧。
    LAMP = Vector((-0.36 * 4.3 + 0.268, 0.0, 0.857))
    bpy.ops.object.light_add(type="POINT")
    glow = bpy.context.object
    glow.data.energy = 42
    glow.data.color = srgb("#FFBB7A")[:3]
    glow.data.shadow_soft_size = 0.22
    # 灯罩是一整个闭合网格，光源关在里面就照不到任何东西 ——
    # 画面上只剩一颗白点。灯纸本身是自发光的，关掉投影不会露馅。
    glow.data.use_shadow = False
    glow.parent = b
    glow.location = LAMP

    for f in range(1, F + 2, 2):
        t = (f - 1) / max(1, F - 1)
        u = ease(t)
        y = 12.00 + 20.0 * u
        bz = 0.02 * math.sin(t * 2.4)
        rx = 0.006 * math.sin(t * 2.0)
        rz = 0.06 + 0.05 * u
        b.location = (2.20 - 0.60 * u, y, bz)
        b.rotation_euler = (rx, 0, rz)
        b.keyframe_insert("location", frame=f)
        b.keyframe_insert("rotation_euler", frame=f)
    for f, v in ((1, 42.0), (F, 22.0)):
        glow.data.energy = v
        glow.data.keyframe_insert("energy", frame=f)

    RAIN_H = 8.0
    r1 = rain_mesh("rain_a", 2600, (-10, 10), (3.0, 26), (0.2, RAIN_H), 0.0013, m_rain, 0.20, 0.52)
    r2 = rain_mesh("rain_b", 2600, (-10, 10), (3.0, 26), (RAIN_H, RAIN_H * 2), 0.0013, m_rain, 0.20, 0.52)
    rain_anim([r1, r2], F, RAIN_H)
    #  站在埠头甲板上（甲板 0.665，眼高 1.75）看船解缆离岸。
    #  站在岸沿上看船离岸（不是站在甲板上 —— 那会一头钻进船篷里）。
    cam_rig((3.10, 4.30, 1.78), (2.70, 5.10, 1.74),
            (2.00, 11.0, 1.05), (1.60, 15.0, 1.05), F, lens=50, shake=0.0028,
            fstop=2.8, focus=5.2)
    setup_render("5", F)

# =====================================================================
elif SHOT == "6":
    # 片尾字卡：一张真实的暗纸，不是一块填满画面的深色。
    #
    # 上一版这里是 setup_world("#17140F") —— 纯色世界色。写实层一开就露馅：
    # 世界着色器里的物理天空透过相机直接给出亮褐色（示意天空的"地平线爆白"），
    # 于是"暗纸底"变成了沙色背景板。
    # 现在把它做成一个**实体**：一块 27×16 m 的纸板立在相机前，
    # 由一盏很远的弱柔光板斜掠照亮 —— 明暗是光走 1/r² 走出来的，
    # 不是后期加渐变压出来的。字仍由 assemble.py 叠在上面。
    F = DUR["6"]
    setup_env("card", azim=0.0)

    # 纸不是一块板：手工纸抄出来就有"起拱"（cockling），环境一潮更明显。
    # 正交相机 + 大面积柔光下，这点起伏不改变轮廓，但会让光在纸面上
    # 缓慢地流动 —— 这正是"一张纸"和"一个渐变"的区别。
    NX, NZ = 56, 34
    W, H = 27.0, 16.0
    bm = bmesh.new()
    rows = []
    for j in range(NZ + 1):
        row = []
        for i in range(NX + 1):
            x = -W * 0.5 + W * i / NX
            z = -H * 0.5 + H * j / NZ
            y = (0.026 * math.sin(x * 0.62 + 0.40) * math.cos(z * 0.47 - 0.20)
                 + 0.011 * math.sin(x * 1.85 - 1.10) * math.cos(z * 1.30 + 0.70)
                 + 0.006 * math.sin(x * 4.10 + z * 3.30))
            row.append(bm.verts.new((x, y, z)))
        rows.append(row)
    for j in range(NZ):
        for i in range(NX):
            bm.faces.new((rows[j][i], rows[j][i + 1],
                          rows[j + 1][i + 1], rows[j + 1][i]))
    bm_finish(bm, "card", [look.raw_paper("card_paper", base="#201A14")],
              smooth=True)

    # 擦光：一块 8 m 的柔光板，退到 9 m 外。
    # 关键是"远" —— 光源离纸两米时 1/r² 在画幅两端差出一个数量级，
    # 出来的是一团聚光斑，还带一条硬边（光只照到的那半边亮、另半边黑）。
    # 退到 9 m、放大到 8 m，两端差只剩 ±20%，才是"一张被拍的纸"。
    bpy.ops.object.light_add(type="AREA", location=(5.0, -7.0, 3.2))
    key = bpy.context.object
    key.data.shape = "SQUARE"
    key.data.size = 8.0
    key.data.energy = float(os.environ.get("CARD_E", 5600.0))
    key.data.color = (1.0, 0.94, 0.855)
    look_at(key, (0.0, 0.12, 0.0))

    # 另一侧补一点点冷光，免得左半幅掉进纯黑（纯黑一压字幕就发灰）
    bpy.ops.object.light_add(type="AREA", location=(-5.5, -6.5, 0.55))
    fill = bpy.context.object
    fill.data.size = 7.0
    fill.data.energy = 980.0
    fill.data.color = (0.74, 0.80, 0.88)
    look_at(fill, (0.0, 0.12, 0.0))

    bpy.ops.object.camera_add(location=(0, -8, 0), rotation=(math.radians(90), 0, 0))
    cam = bpy.context.object
    cam.data.type = "ORTHO"
    cam.data.ortho_scale = 19.2
    scene.camera = cam
    setup_render("6", F)

# =====================================================================
elif SHOT == "7":
    # 一镜到底（20 s / 480 帧）：从一个灯笼开始，把这处渡口一层层剥出来。
    #
    # 全片**一次硬切都没有** —— 只有一个机位，沿一条 Catmull-Rom 走 20 秒。
    # 推进靠三件事同时变：位置在变、视线在变、景别在变。
    #
    #   ① 0–1.8 s  贴水面。只有雨、倒影，和远处一根竖直的光。不知道那是什么。
    #   ② 1.8–4.8 s 抬起来。光成了埠头的灯笼，栈桥从水里"长"出来。
    #   ③ 4.8–8.2 s 横移过埠头正面。桩一根根从灯笼前掠过 —— 这一镜唯一的节拍器。
    #   ④ 8.2–11 s 转向岸。伞摊进画。
    #   ⑤ 11–12.6 s **停** 1.6 秒。老人跪在伞下。这是全镜唯一"让你看清楚"的地方。
    #   ⑥ 12.6–16.6 s 升起、后拉。整个渡口一次展开：岸、埠头、船、江、远山。
    #   ⑦ 16.6–20 s 收在远山上。
    #
    # 为什么是"从灯开始往后拉"而不是"从前推过去"：推镜是把已知的东西放大，
    # 拉镜是把一个**还不知道是什么**的东西交出去。好奇心是后一种。
    #
    # 场景里没有一件是新做的：
    #   · 岸 / 埠头 / 灯笼   —— SHOT=1 里已有的 builder（bank_near / jetty / paper_lantern）
    #   · 船 / 伞 / 老人 / 散石 / 远山 / 雨 —— 全部 pull.add 自 assets/blend
    # 这一镜新增的只有一件事：**机位怎么走**。
    F = DUR["7"]
    setup_world(PAPER, 1.02, ambient=0.46)
    setup_light(1.45, (58, 0, -26))
    # 天光必须压下来。rain_dusk 原样的 strength 0.24 / sun 5.0 渲出来是
    # **阴天的正午** —— 水面成一片银镜、雨看不见、灯笼一点光都不剩。
    # 这一镜的全部戏剧性靠"只有一盏灯"，白天是没有灯的。
    setup_env("rain_dusk", azim=-24.0, strength=0.16, sun=4.20, overcast=0.72,
              fog=0.0034, fog_h=24.0, exposure=0.10)
    # **水位是季节的函数。** 常水 0；汛期 +0.42（`SEASON=flood`），
    # 那时岸边那圈湿痕被淹掉一大半，白鹭站的地方也没了 —— 水自己会说话。
    _WL = 0.42 if os.environ.get("SEASON", "none").lower() == "flood" else 0.0
    river_bed(water="#B4BEB2")

    # —— 岸与埠头
    # 岸要铺到 x=-52：村子现在从 -44 起，岸短了房子就站在水里
    # **岸必须铺到雾里去。** 原来只铺 x −52…+34、y −54…，二百米高空一眼就
    # 看见地块的四条直边 —— 又变回"桌上的一块板"。铺到 −260…+160、
    # 退到 y=−240，边缘落在雾外，画面里只剩地。
    bank_near(x0=-260.0, x1=160.0, y_back=-240.0, nx=340, nt=52, wet=True,
              m=mat("bank_mud", "#332F27", rough=0.74))
    # **同一个岸上的地理**：田、驿道、远山。不是另做一张图 —— 它们就长在
    # 这块岸上，s7 的机位、s8 的俯冲、以后任何一次运镜看到的都是这一套。
    world_fields()
    world_lane([(-260.0, -20.0), (-120.0, -21.4), (-52.0, -22.0),
                (-9.0, -22.6), (6.0, -23.4), (32.0, -24.0), (160.0, -26.0)])
    world_lane([(6.0, -23.4), (7.2, -60.0), (6.4, -110.0), (10.0, -190.0)])
    world_lane([(-70.0, -21.6), (-74.0, -70.0), (-80.0, -150.0)])
    world_hills()
    # ---- 对岸：芦苇滩 + 远树。没有它，看向对岸是"水到天边" -------------
    #  河宽约 30 米（岸线在 4.0–4.9，对岸从 34 起）—— 这个宽度刚好：
    #  再窄读成沟，再宽就读成湖。
    far_bank(y0=34.0)
    # ---- 田间的农舍 ---------------------------------------------------
    #  古代步行一公里就是一天的成本，所以人是散在田里的，不是排成一条街。
    #  这些农舍贴着自己那几丘田的小路，彼此隔三十米以上。
    world_farmsteads(count=12)
    # ---- 村口（水口）：土地庙 + 风水林 ---------------------------------
    #  "水口间有大桥、林木、佛寺等"。埠头这一侧就是我们的水口：
    #  上岸第一眼看见的应当是庙和树，而不是一排店面。
    #  水口四件：溪汊、桥、土地庙、风水林。缺一件就只是"岸边有几间房"。
    #  **桥不能横在人的视线上。** 第一版放在 x −7…−1：s7 最后一镜的两个人
    #  正对着它，镜头等于从桥洞底下往上看，整幅画被一道拱切成两半。
    #  挪到村子中段（x −26…−20）——那是背景里的一座桥，不是前景里的一件道具。
    creek(x0=-26.0, x1=-20.0, y_end=-30.0)
    arch_bridge("mouth_bridge", -23.0, 2.60, span=6.0, width=2.0, rise=2.0)
    shrine("shrine_mouth", (-27.60, bank_edge(-27.60) - 1.10, 0.0),
           rz=math.pi * 0.5, s=1.0)
    #  风水林要**退到屋后**，不能挡在屋顶前面：一丛 6 棵大树的团块
    #  在俯视里比整排房子还占地，村子就被挡住了。
    grove("grove_mouth", (-34.20, -9.60), n=4, seed=13, rr=(2.0, 3.2))
    # ---- 水利与水位 -----------------------------------------------------
    #  渠是"人把水引到田里"，水位痕迹是"河自己会涨落"。两样都不是装饰：
    #  没有渠，田是一片拼布不是灌区；没有水痕，这条河是一条水渠。
    world_canal()
    season_marks()
    # ---- 乡镇：沿河的第二团屋顶 ------------------------------------------
    #  村子靠田，乡镇靠水运。它在上游六百米外，是这一带唯一的集散点。
    world_town()
    # ---- 祠堂：村子的中心 ------------------------------------------------
    #  民居檐高 2.8–4.0 之间乱跳，祠堂 4.15 + 更陡的坡 —— 天上看下去，
    #  一村之内必须有一处体量比所有屋顶都高的公共建筑。
    ancestral_hall("hall", -30.0, -3.4)
    # ---- 生物：白鹭站在浅水，家鸭浮在河心，土狗趴在门槛 ----------------
    #  `z` 用 0.02：站在两厘米的水里，不是浮在水面。
    #  **白鹭要站远。** 0.5 米的鸟离镜头三米，读出来的是一只白瓶子；
    #  退到对岸的浅滩（y = 岸线 + 14…20），它才是一只鹭。
    #  **动物先撤出画面。** 转台四视图逐个验过：水牛像河马、白鹭像棒棒糖、
    #  土狗像机器人、家鸭同病 —— "盒子 + 椭球"做建筑可以，做动物不行，
    #  需要细分曲面 + 参考轮廓描摹的建模流程，不是再调参数能救的。
    #  半成品的动物出现在画面里，比没有动物更伤。ANIMALS=1 可以放回来对照。
    if os.environ.get("ANIMALS", "0") == "1":
      for _i, _ex in enumerate((-14.0, -8.0, 3.0, 11.0)):
        egret("egret_%d" % _i, (_ex, bank_edge(_ex) + 13.0 + _i * 2.2, _WL + 0.02),
              facing=-1.1 + 0.7 * _i, s=0.55 + 0.06 * (_i % 2))
    for _i in range(6 if os.environ.get("ANIMALS","0")=="1" else 0):
        _dx = -9.0 + _i * 4.2
        duck("duck_%d" % _i, (_dx, bank_edge(_dx) + 5.0 + (_i % 3) * 2.2, _WL),
             facing=0.4 * _i, s=0.9 + 0.12 * (_i % 3))
    if os.environ.get("ANIMALS","0")=="1":
        dog("dog_door", (-20.4, 1.55, 0.122), facing=1.6)
    # ---- 活物与生活痕迹 ---------------------------------------------------
    #  一条河的两岸，一边是村子，另一边也得有人。对岸的房子更矮更远，
    #  但"河"因此才有两岸。
    far_village(y0=44.0)
    #  水牛在田埂上（半截没进水里也认得出：背上的驼峰 + 两只角）
    if os.environ.get("ANIMALS","0")=="1":
        buffalo("buffalo_0", (-38.0, -34.0, 0.0), rz=0.9, s=1.0)
        buffalo("buffalo_1", (26.0, -58.0, 0.0), rz=-0.4, s=0.92, in_water=True)
    #  麻雀一群，撒在门前的空地上（三十米外只看得出"这里有东西在聚"）
    sparrows("sparrows_0", (-24.0, 2.20, 0.150), n=11, seed=5)
    sparrows("sparrows_1", (14.0, 1.90, 0.150), n=8, seed=9, r=(2.0, 4.0))
    #  炊烟：黄昏才有 —— 它是"有人住"的时钟
    smoke("smoke_0", (-31.5, -5.0, 6.2), h=4.6, s=1.0)
    smoke("smoke_1", (-38.0, -4.0, 5.6), h=3.8, s=0.8)
    #  渔具：晾网、鱼篓、蓑衣 —— 这家人靠水吃饭的证据
    fish_gear("gear_0", (-16.6, 3.35, 0.150), rz=-0.35)
    fish_gear("gear_1", (3.30, 2.55, 0.150), rz=1.9)
    JX, JY0, JY1, JZ, JW = 1.55, 2.90, 7.42, 0.665, 1.06
    jetty(JX, JY0, JY1, z=JZ, w=JW)
    # —— 岸上的街。这一排房子在 s8 里是**主角**（镜头从它正上方降下来），
    #    在 s7 里是**背景**（只在起手和收尾的广角里出现）。
    #    两个镜头必须调同一个函数 —— 参数不一样，接片点就会闪一下。
    shore_village()

    # —— 埠头那盏灯：立在埠头头的杆子，伸出一条臂，把灯挂到**水面之外**。
    #    `jetty()` 的桩顶在 z-0.155 = 0.51，比板面 0.665 还低 —— 板上面一根竖线
    #    都没有。所以这杆子不是装饰：它是推轨时唯一的近景参照物，也是灯的来处。
    #    灯必须挂在水上，倒影才落在水里；挂在板面上，倒影被板挡掉，起手就空了。
    m_iron = mat("lamp_iron", "#2B241C", rough=0.72, metal=0.35)
    PX, PY = 2.02, JY1 - 0.12
    LX, LY, LZ = PX + 0.46, PY, 1.545
    cyl("lamp_post", (PX, PY, 1.355), 0.032, 1.38, m_iron, verts=8)
    cyl("lamp_arm", ((PX + LX) * 0.5, LY, 1.985), 0.024, 0.50, m_iron, verts=8,
        rot=(0, math.radians(90), 0))
    cyl("lamp_hook", (LX, LY, 1.745), 0.012, 0.26, m_iron, verts=6)
    # 纸罩的 emit 从 2.6 收到 1.30：2.6 在 2 米内是一颗过曝的白果，不是灯。
    # 灯要像灯，靠的是**外沿一圈暖色、中间一点更亮**——先有轮廓，再有光。
    lamp_ob, lamp_lp = paper_lantern(
        "lamp_buoy", (LX, LY, LZ), r=0.105, h=0.255, energy=30.0,
        m_paper=mat("lamp_paper7", "#F3C88E", rough=0.80, emit=1.30),
        m_ring=mat("lamp_ring7", "#241C14", rough=0.86))

    # —— 泊在埠头头的船 / 江心的两条 / 一条漂着的小划子
    #    第一条必须**离开走廊**。走廊是 x 2.9~4.6、y 5~15：上一版它停在
    #    (3.62, 9.55) 正压在"机位 → 灯"的视线上，起手三拍全是船篷背面；
    #    改到埠头外侧 (0.05,10.60) 之后又正好落在"面向 -y"时的右边缘，
    #    糊住半边。平行泊在埠头外侧、且**退到 12.8 米外**，才既不在走廊里、
    #    也不在起手那一框里，只在最后一拍的大全景里出现。
    pull.add("boat_wooden", at=(-3.60, 12.80, 0.0), rot=(0, 0, 0.04))
    pull.add("boat_wooden", at=(8.10, 16.40, 0.0), rot=(0, 0, 0.22))
    pull.add("boat_small", at=(-6.30, 9.10, 0.0), rot=(0, 0, -0.62))

    # —— 岸上的伞摊：三柄撑开的伞，老人跪在伞下。
    #    伞是"间"不是"面"。这里有两个坑：
    #    一、倾角太大（17~22°）两片伞面会在画面上交叉成一团坏伞，收到 8~13°；
    #    二、**排布轴线必须和视线成角度**。沿 x 排成一线时，机位在 +x 侧看过来
    #        是顺着那条线看的，三柄伞前后叠成一朵。轴转 30°（一行斜着退向岸边），
    #        三片伞面才在画面上摊开成三间。
    # **三把立伞：一把遮人、两把成摊。** 伞面直径 1.24 米。
    # 原来三把沿一条斜线相距 0.86 米、中间那把 (-2.90, 2.95) 离老人
    # (-2.95, 2.90) 只有 7 厘米 —— 立伞插在人身上，投影上和他手撑那把
    # 叠成"三层同心"的一把怪伞；而如果三把一起挪开，老人就光头淋雨。
    # 所以中间那把**留在老人正上方、柄落在他身后 0.30 米**，另外两把退到
    # 1.5 米外（伞沿不相交）。三把都还在，读作"墙根下摆着的一排伞"。
    # **伞是这个环境的，不是这一镜的主角。** 上一版三把立伞加老人手里那把，
    # 四片 1.24 米的伞面在 4.3 米处正好铺满画面上三分之一 —— 观众看到的是
    # "四把伞"，不是"一个在伞下等人的老人"。现在只剩一把，退到左后墙根、
    # 缩到 0.92，让它在画面边缘当一个"这里有伞摊"的证据，而不是主体。
    # 老人要**正面朝机位**。这个素材的朝向是 `facing ≈ rz - 100°`，
    # 机位在 338°（他看过去的方向），于是 rz = 78°。
    # 别"修"成 258° —— 那是 180° 反过去的背面，一个后脑勺加发髻。
    pull.add("old_man_kneel", at=(-2.95, 2.90, 0.148), rot=(0, 0, math.radians(56.0)))
    # 斗笠扣在他头上：根位 (-2.95, 2.90, 0.148)、rz 56°，头在局部 (0,−0.05,1.046)
    #   → 世界 (−2.909, 2.872, 1.194)，帽底压在 1.235 一档。
    douli("old_man_douli", (-2.909, 2.872, 1.235), rz=math.radians(56.0),
          r=0.255, h=0.125, tilt=11.0)
    # 摊上那盏小灯。**它不是照明，是"这个摊子还在营业"的唯一证据。**
    # 一个跪在雨里的老人没有灯，读起来就只是一个跪在雨里的老人；
    # 有一盏灯，他是一个还没收摊的摊主 —— 26 秒那一帧的差别全在这。
    #
    # ---- 灯杆的高度是算出来的 ----------------------------------------
    # 判据只有一条：**站着的人能从下面走过去。**
    #   净高 = 人 1.75 + 斗笠 0.10 + 一盏灯的余量 0.35 = 2.20 m
    #   地面 z=0.150，灯罩高 0.160  →  灯心 = 0.150 + 2.07 + 0.080 = 2.30
    #   （净高取 2.07 而不是 2.20：这根杆立在岸沿上，人不从灯下过，
    #    过的是灯**旁边**；再高 13 厘米，灯罩就顶出画外 —— 那是取景，不是物理。）
    #   杆顶要比灯心再高一条吊绳 0.12 + 横臂余量 0.04  →  2.46
    # 上一版给的是 1.43：只比他的头（1.19）高 24 厘米、离脸 0.70 米 ——
    # 那不是路灯，那是台灯。**离得近看起来就亮，和它该有多高，是两件事。**
    # 位置也不是挑的，是解出来的：机位在 289 帧为 (2.404, 3.763, 1.153)、
    # 视线方位 187.2°，人在 190.1°。灯杆必须离这条视线 ≥10° 才不压他的人影，
    # 所以沿垂直方向退到 (-3.14, 1.31) —— 相对机位 204°，与人差 14°。
    cyl("stall_post", (-3.14, 1.31, 1.305), 0.032, 2.31, m_iron, verts=8)
    cyl("stall_arm", (-3.14, 1.49, 2.400), 0.016, 0.40, m_iron, verts=6,
        rot=(math.radians(90), 0, 0))
    _, _stall_lp = paper_lantern(
        "lamp_stall", (-3.14, 1.67, 2.300), r=0.075, h=0.160,
        # 瓦数不是"看着够不够"，是算出来的：
        #   灯心 → 头顶 (-2.90, 2.83, 1.19)：Δ=(0.24,-1.16,1.11) → d = 1.63 m
        #   旧的 34 W @ 0.70 m 等于 34/0.49 = 69（照度单位）
        #   同照度到 1.63 m 要 69 × 2.66 = 184 W —— 但那是"把脸打亮"的量。
        #   路灯是**侧逆光**（他的脸朝东，灯在他西南），折算一半：
        energy=92.0,
        m_paper=mat("lamp_paper_stall", "#F2C88E", rough=0.82, emit=1.80),
        m_ring=mat("lamp_ring_stall", "#241C14", rough=0.86))
    # ---- 湿街面的反光：**这不是第二盏灯，是那盏灯自己在地上的倒影。**
    # 路面是湿的（`bank_near(wet=True)`），灯就在他西南 2.4 米处 ——
    # 他脸朝东南，正面本该接到这一片漫反射。开一盏**大口径、低位置**的
    # 面光（1.6 m 盘、离地 0.60 m、暖色），照度比 1:2.8，正好当补光：
    #   灯心直射他头顶 34.6（92 W / 1.63²）
    #   地面反光 12.5（12 W / 0.98²） —— 和湿石头的反射率是同一量级
    # **补光要站在袖口之上。** 第一版摆在胸口前方 0.98 米高 —— 他的广袖
    # 在胸前是一块 0.64 × 0.33 米的挡板（y 2.48~3.19、z 0.47~1.02），
    # 光全打在袖子上，脸一点没接到。抬到 1.22 米（脸高）、越过袖口，
    # 才照得到。位置在他正前方 1.1 米、水面那一侧 —— 那是河的反射处。
    bpy.ops.object.light_add(type="POINT", location=(-2.78, 3.62, 1.22))
    _bn = bpy.context.object
    _bn.name = "street_bounce"
    _bn.data.shadow_soft_size = 0.55
    _bn.data.energy = float(os.environ.get("BOUNCE_E", "22.0"))
    _bn.data.color = (1.0, 0.84, 0.66)
    # —— **他手上得有活。**
    # 26 秒那一帧只看得见一个跪着的人：一件蓝布袍子跪在雨里，什么也不做 ——
    # 那不是老人，那是一件装置。光有"地上摊着的伞骨"不够，东西必须
    # **和他的身体发生关系**：一具撑到一半的伞架立在他膝前，十根骨子
    # 从伞头散开，纸还没糊上去。人一低头，剪影里就多了一把扇子。
    # **他手上得有活。** 26 秒那一帧只看得见一个跪着的人：一件蓝布袍子
    # 跪在雨里，什么也不做 —— 那不是老人，是一件装置。
    # 试过"地上摊一捆伞骨"：四米外是几根稻草。试过"张开的骨子"：十根细线，
    # 还是一把草。**必须有面**：糊到三分之二的纸伞面，摊在他膝上，
    # 纸面朝着灯，缺的那一角露出下面的骨子。这才读成"他在糊伞"。
    _c = Vector((-2.72, 2.72, 0.500))                  # 伞面中心：正在他袖口上
    _n = Vector((0.30, -0.30, 0.90)).normalized()      # 法线：朝上、略朝机位
    _u = _n.cross(Vector((0.0, 0.0, 1.0))).normalized()
    _v = _n.cross(_u).normalized()
    _R0, _R1, _NA, _NR = 0.028, 0.235, 30, 3
    _ub = bmesh.new()
    _rows = []
    for _i in range(_NR):
        _f = _i / float(_NR - 1)
        _rad = _R0 + (_R1 - _R0) * _f
        _row = []
        for _k in range(_NA + 1):
            _a = math.radians(-150.0 + 268.0 * _k / _NA)   # 缺 92°：还没糊完
            _p = _c + (_u * math.cos(_a) + _v * math.sin(_a)) * _rad
            _row.append(_ub.verts.new(_p - _n * (0.078 * _f * _f)))
        _rows.append(_row)
    for _i in range(_NR - 1):
        for _k in range(_NA):
            _ub.faces.new((_rows[_i][_k], _rows[_i][_k + 1],
                           _rows[_i + 1][_k + 1], _rows[_i + 1][_k]))
    bm_finish(_ub, "repair_skin",
              [mat("repair_paper2", "#6E6550", rough=0.92)])
    # 骨子：长出纸边五厘米 —— 那五厘米才是"还没糊完"的证据。
    _ub2 = bmesh.new()
    bm_tube(_ub2, [_c - _n * 0.190, _c + _n * 0.018], [0.0050, 0.0038], 0, sides=8)
    for _k in range(14):
        _a = math.radians(-160.0 + 24.0 * _k)
        _rd = (_u * math.cos(_a) + _v * math.sin(_a)).normalized()
        bm_tube(_ub2, [_c + _rd * 0.012, _c + _rd * 0.148 - _n * 0.020,
                       _c + _rd * 0.288 - _n * 0.058],
                [0.0026, 0.0020, 0.0012], 0, sides=6)
    bm_finish(_ub2, "repair_ribs",
              [mat("repair_bamboo2", "#8A7048", rough=0.80)])
    # **背影里必须有"他正在做什么"。** 26 秒那一帧只看得见他的背：一件蓝布
    # 袍子跪在雨里，什么也不做 —— 那不是老人，那是一件装置。给他一捆伞骨、
    # 一叠伞面纸摊在身前，背影立刻变成一个正在干活的背影。
    _rb = bmesh.new()
    for k in range(9):          # 一捆竹伞骨
        bm_box(_rb, (-3.26 + 0.0070 * k + 0.0016 * (k % 3),
                     2.52 + 0.0032 * (k % 2), 0.152),
               (0.0016, 0.0086, 0.0014), 0, rot=(0, 0, 0.22 + 0.03 * k))
    bm_box(_rb, (-3.20, 2.61, 0.1536), (0.030, 0.024, 0.0022), 1)   # 一叠伞面纸
    bm_finish(_rb, "repair_bits",
              [mat("repair_bamboo", "#6B5636", rough=0.86),
               mat("repair_paper", "#B8A887", rough=0.92)])
    pull.add("stone_scatter", at=(0.10, 1.10, 0.150))
    pull.add("stone_scatter", at=(-4.90, 0.20, 0.150), rot=(0, 0, 0.9))

    # —— 走过埠头的人
    #    埠头上没有人，这一镜就只是"一个地方"；有人从岸上走过去，它才成为
    #    "一个渡口"。他和跪着的老人**在同一个平面上、做同一件事的两半**：
    #    一个跪着等，一个走到水边停下 —— 两件事互相解释，不需要台词。
    #
    #    走位是三处约束一起解出来的，不是摆好看就行：
    #      ① **岸线不是直线**。`bank_near` 的岸从 x=-4.5 那个位置往里凹进去
    #         0.6 米 —— 沿一条直线走过去，人会在 x≈-4.7 处踩进水里 22 厘米。
    #         所以 y 不写死，跟着 `_shore(x)` 走：全程离水线 0.70 米，
    #         正好落在岸顶平台（z=0.150）上，脚不会浮。
    #      ② **不能和老人叠**。机位在 ⑤⑥ 两拍正对着老人（方位 200°/158°），
    #         谁沿那条视线走，就会在他身上糊成一团。他停的方位必须离老人
    #         ≥8°：定在 105° 那一侧，中间空出一个人宽。
    #      ③ **不能离机位太近**。机位一路退到 (0.10,-4.40)，退的路上会穿过岸。
    #         停点离最近的那几个机位点还有 3.6 m —— 他是**前景路人**，不是撞镜头。
    W_Z = 0.150

    def _shore(x):
        """南岸的 y。和 `bank_near` 里的 edge() 必须是同一个函数，
        否则"沿着岸走"就只是"沿着我以为的岸走"。"""
        return (4.32 + 0.60 * math.sin(x * 0.52 + 1.05)
                + 0.20 * math.sin(x * 1.78 + 0.35))

    W_A = (-14.50, _shore(-14.50) - 0.70)
    # 终点必须落在老人**西侧**，不能落在他和机位之间。原来停在 (-2.01,3.64)：
    # 离机位只有 3.7 米，一个 1.705 米的人在 46 mm 上正好占满画幅高度 ——
    # ⑤⑥ 这四秒里他的后脑勺把老人挡掉一半，而且头顶被上边框切平。
    # 往西挪 2.8 米之后他仍在老人身边（交互还在），但在画面上退成第二个人。
    # 停点：老人西侧 2.9 米。**必须够远** —— 一臂之内抬手，读成"要扶他"；
    # 三米外抬手，读成"招呼"。同一个动作，距离决定意思。
    W_B = (-5.15, _shore(-5.15) - 0.70)
    # **步速必须和步频对上。** 一个 30 帧的周期在 24 fps 下是 1.25 s，摆腿
    # -27°~+19° 对应步长约 0.66 m，也就是每周期走 1.32 m —— 合 1.06 m/s。
    # 上一版路长 6.0 m 走 8.2 s（0.73 m/s），脚在地上往后滑，看着像月亮漫步。
    # **走到 13.6 秒**：⑥ 那 1.8 秒的停顿（16.6–18.4）落在他刚站定抬手
    # 的那一下。上一版 11.6 秒就站住了 —— 成片 26 秒看见的是一个人站着
    # 不动、另一个人跪着不动，两个都不做事。
    W_T0, W_T1 = 2.0, 13.6          # 11.6 s 走 9.3 m ≈ 0.80 m/s（雨天，走慢）
    W_CYC = 40                      # 1.67 s 一周期 —— 和 0.80 m/s 对上
    W_RZ0 = math.radians(92.0)      # 走路朝向：沿 +x（facing = rz - 100）
    # 站定朝向：**转过去朝着老人**（他在 (-2.95,2.90)，方位 +2°）。
    # 上一版是 196°（朝着水面）—— 那只手于是举向一片空江，这才是
    # "对着空气抬手"的真正原因：手势本身没错，是它没有对象。
    W_RZ1 = math.radians(102.0)
    # 0.40 的 LOD：衣服是照身体复制的一层壳，身体面数直接变成衣服的面数。
    # 这一镜里他只有 200~350 像素高，全密度的 145 万面纯属浪费 —— 而且
    # 衣服已经把他整个包住，减面只影响头/脖子/手，看不出来。
    rootW, armW = _person("walker", (W_A[0], W_A[1], W_Z), W_RZ0, H=1.705,
                          decimate=0.40,
                          # 裤子必须比上衣**暗**。先前给 #5E5648（比上衣亮一档），
                          # 逆光下那条腿的剪影是"腿"的形状 + 一个偏亮的色，
                          # 读出来就是"没穿裤子"。暗过上衣，整个人是一身深色短褐。
                          col_coat="#4A4335", col_trouser="#332D25",
                          col_sash="#241E17")
    rootW.rotation_mode = "XYZ"
    for f in range(1, F + 2, 2):
        t = (f - 1) / float(FPS)
        a = max(0.0, min(1.0, (t - W_T0) / (W_T1 - W_T0)))
        s = a * a * (3.0 - 2.0 * a)                     # 起步慢、收步慢
        u = ((f - 1) % W_CYC) / float(W_CYC)
        # b1 走完站直，b2 转身抬手。两段分开：先站住，再转过身来，
        # 合成一段会变成"边走边举手"，那是在打招呼，不是在等船。
        b1 = max(0.0, min(1.0, (t - W_T1) / 1.20))
        b1 = b1 * b1 * (3.0 - 2.0 * b1)
        b2 = max(0.0, min(1.0, (t - W_T1 - 0.35) / 1.70))
        b2 = b2 * b2 * (3.0 - 2.0 * b2)
        wx = W_A[0] + (W_B[0] - W_A[0]) * s
        rootW.location = (wx, _shore(wx) - 0.70,
                          # 走路时胯有 34 mm 的上下：脚落地那一下人是低的
                          W_Z - 0.017 * math.cos(4.0 * math.pi * u) * (1.0 - b1))
        rootW.rotation_euler = (0.0, 0.0, W_RZ0 + (W_RZ1 - W_RZ0) * b2)
        rootW.keyframe_insert("location", frame=f)
        rootW.keyframe_insert("rotation_euler", frame=f)
        pose = _mix(_mix(_gait(u, hail=False), {}, b1), _HAIL_L, b2)
        humanoid.apply_pose(armW, _spec(pose))
        for pb in armW.pose.bones:
            pb.keyframe_insert("rotation_quaternion", frame=f)

    RAIN_H = 8.0
    # **雨丝在亮天空前必须是暗的。** 原来 `#8FA0A2 + emit 0.35` 的绝对亮度
    # 约等于这片黄昏天的米色（linear 0.38 vs 0.39）—— 雨丝和天空同色，
    # 于是 s7 全片"没有雨"：水面上的雨看得见（背景暗），天空里的雨完全消失。
    # 真实雨丝是折射体：亮背景前是一条暗线，暗背景前反光成亮线。
    # 这里取中间调（linear ≈ 0.19），两头都成立：比天暗一半、比水亮三倍。
    m_rain = mat("rain", "#7A8588", emit=0.08)
    # 风：雨丝斜 5°，位移走同一个方向。s7 要转 160°，雨丝本来会"开关"，
    # 十字双面之后恒定了；再给一点风，才不是一屏直尺。
    _WIND = (0.09, 0.03)
    # 雨丝的宽度要按机位路径算，所以场子挪到 `cp` 之后建（见下方）。

    # ------------------------------------------------------------------
    #  机位：一条路径，一张时间表
    # ------------------------------------------------------------------
    # 一镜到底最常做错的两件事：
    #   一、**位置与时间混成一个数组**。混在一起就只能在"路径平滑"和"到点准时"
    #       之间二选一。所以这里是两张表：_POS 是落点，_TIM 是它第几秒到。
    #   二、**停顿用"停住关键帧"做**。那样一秒内画面完全不动，观众立刻认出这是一张图。
    #       停顿要用两个几乎重合的落点 + 一段长时间，画面里还留 0.1 m/s 的漂移。
    #
    # 坐标的硬约束（第一版就错在这里）：岸从 y=-54 一路铺到水线 y≈4.5，
    # 所以 **y < 4.5 一律是岸上**。这一镜从水上起手、朝 -y 走、最后落在岸上，
    # 于是"水 → 埠头 → 岸"是同一趟路程，不是三个布景。
    #
    # 七拍 / 24 秒：
    #   ① 0.0–2.8   黑水，雨。画面上方一颗很小的光，水里一道长倒影。不知道是什么。
    #   ② 2.8–5.2   贴水推近。光在长高，倒影散了；它吊在一根横臂上。
    #   ③ 5.2–8.8   到跟前：一盏纸灯，立在埠头头的杆子上。板缘、踏步一段段露出来。
    #               （桩在板**下面**，桩顶 0.51 比板面 0.665 还低，画面上看不到桩）
    #   ④ 8.8–12.8  过灯，灯从右边缘滑出去。岸出现了 —— 泥、石、三团黑影。
    #   ⑤ 12.8–16.6 上岸，压低，落到一个跪着的老人身上；背后三根伞杆竖在雨里。
    #   ⑥ 16.6–18.4 停住。1.8 秒里只漂 0.2 米，画面还在呼吸。
    #   ⑦ 18.4–24.0 起、退、一路右转到底：伞、埠头、灯、船、江、远山，一次展开。
    #
    # 朝向从 -100° 单调右转到 -263°（193°），中途绝不反打 —— 反打一次，
    # 观众就知道这是"剪出来的"了。实测 MAX 20.4 deg/s / 1.45 m/s，报告里会核。
    _POS = [(4.60, 15.20, 1.02),    # ① 水面上 8 米外，一臂高
            (4.55, 12.55, 1.02),    # ②
            (4.40, 10.15, 1.04),    # ③
            (4.05,  8.60, 1.12),    # ④
            (3.60,  6.90, 1.20),    # ④b 与灯齐，灯在右边缘
            (2.95,  4.90, 1.30),    # ⑤ 越过水线，踏板与踏步从镜下掠过
            (2.10,  3.20, 1.42),    # ⑤b
            (1.42,  2.06, 1.45),    # ⑤c 起身：从水面高度抬到街上站着的人的眼高
            (1.05,  1.25, 1.65),    # ⑥ 到位：眼高 1.52 —— 灯在 2.44，才落在画面上沿之内
            (0.92,  1.12, 1.66),    # ⑥b 停顿结束（只走了 0.19 m）
            (0.75, 0.20, 1.72),     # ⑦ 起
            (0.40, -1.70, 1.90),    # ⑦b
            (0.10, -4.72, 2.60)]    # ⑦c 退到 5 米外：再退半步，老人才整身进画
    # (偏航°, 俯角°, 对焦距离 m)。对焦距离前三拍跟着灯、后几拍跟着人。
    _AIM = [(-100.0, -6.0, 8.18),   # ① 灯在画面上沿之内，只有指甲盖大
            (-106.0, -4.0, 5.64),   # ②
            (-114.0,  1.0, 3.44),   # ③ 灯升到画面中上，横臂和后杆都读得出
            (-126.0,  4.0, 2.04),   # ④ 两米，灯占四分之一高
            (-142.0,  2.0, 2.60),   # ④b
            (-160.0,  0.0, 4.20),   # ⑤ 焦点开始从灯换到岸
            (-180.0, -3.0, 4.40),   # ⑤b
            (-194.0, -1.2, 4.30),   # ⑤c 焦点落到老人身上
            (-202.0, -3.2, 4.33),   # ⑥ 机位抬到眼高之后，俯角要跟着加，膝盖才还在画框内
            (-204.0, -3.3, 4.30),   # ⑥b
            (-214.0,  2.8, 3.60),   # ⑦
            (-238.0,  1.0, 5.00),   # ⑦b
            (-254.0, -7.5, 8.10)]   # ⑦c：再往左收 5°、压低 —— 人整身进画
    _TIM = [0.0, 2.8, 5.2, 7.0, 8.8, 10.8, 12.8, 14.8, 16.6, 18.4,
            19.6, 21.4, 24.0]
    _TGT = [aim(_POS[i], _AIM[i][0], _AIM[i][1], _AIM[i][2])
            for i in range(len(_POS))]

    # ------------------------------------------------------------------
    #  时间在走
    # ------------------------------------------------------------------
    # 一条 24 秒的镜头如果天光是恒定的，它就是一张"很好看但仍然静止"的画。
    # 这里三个量同时推，且互相当对方的理由：
    #   · 太阳 4.20 → 2.40，色温从暮色的暖黄 → 夜前的冷青。天在沉。
    #   · 灯笼 30 W → 82 W。天沉下去，灯才**显得**亮起来 —— 灯本身也在升，
    #     但真正读出来的是"周围暗了"。这是唯一让人相信时间过去了的办法。
    #   · 曝光只补 +0.16。补多了等于把整场拉回白天，前面两件事全白做。
    # 用 smoothstep 而不是线性：线性在两头会各留一个"起步/停住"的折点。
    _sun = bpy.data.objects.get("sun")

    def _flow(f):
        t = (f - 1) / float(max(1, F - 1))
        e = t * t * (3.0 - 2.0 * t)
        scene.view_settings.exposure = 0.10 + 0.16 * e
        if _sun:
            _sun.data.energy = 4.20 - 1.80 * e
            c0, c1 = srgb("#FFD9B0"), srgb("#9FB0CC")
            _sun.data.color = tuple(c0[i] + (c1[i] - c0[i]) * e for i in range(3))
            _sun.data.keyframe_insert("energy", frame=f)
            _sun.data.keyframe_insert("color", frame=f)
        lamp_lp.data.energy = 30.0 + 52.0 * e
        lamp_lp.data.keyframe_insert("energy", frame=f)
        scene.keyframe_insert("view_settings.exposure", frame=f)

    for _f in range(1, F + 1, 8):
        _flow(_f)

    cp = CamPath(_POS, _TGT, [x / 24.0 for x in _TIM])

    # ------------------------------------------------------------------
    #  雨
    # ------------------------------------------------------------------
    # **场子必须和 s8 逐字一致** —— s8 从 51 米高处俯冲下来，最后一帧
    # 就是这一帧。范围 / 数量 / 种子差一点，接片上就是一场雨"换了一批"。
    # 宽度按到路径的距离定（见 `_rain_width_fn`）：这一镜要转 160°，
    # 近处 3 米、远处 20 米，同一个 2 毫米在两头分别是 1.5 像素和 0.4 像素 ——
    # 不定宽的话，只要镜头一转向远处，那一片雨就集体消失。
    _pts7 = _path_pts(_POS, sub=4)
    _w7 = _rain_width_fn(_pts7, px=1.8)
    r1 = rain_mesh("rain_a", VRAIN_N, VRAIN_X, VRAIN_Y, (0.2, RAIN_H + 0.2),
                   VRAIN_W, m_rain, 0.11, 0.28, slant=_WIND, width_fn=_w7)
    r2 = rain_mesh("rain_b", VRAIN_N, VRAIN_X, VRAIN_Y, (RAIN_H + 0.2, RAIN_H * 2 + 0.2),
                   VRAIN_W, m_rain, 0.11, 0.28, slant=_WIND, width_fn=_w7)
    rain_anim([r1, r2], F, RAIN_H, slant=_WIND)

    # 镜头 46 mm 全程不动 —— 一镜到底换焦段就是换镜头，等于切。
    # f/4.0：3 米处景深 2.56~3.62 m。起手那盏灯是实的，八米外的远山是糊的，
    # 眼睛没有第二个去处。近处那几拍全在 2~3.5 米上，不用改光圈。
    cam_path(cp, F, lens=46, fstop=4.0, shake=0.0013, report=True)
    setup_render("7", F)


# =====================================================================
elif SHOT in ("0", "8", "9"):
    # **同一个空间，两段运镜。** SHOT=0 是前 6 秒（144 帧）：从 88 米高
    # 俯视下去 —— 那时它读起来就是一张地图，因为它是真的；一路降到
    # s8 的起手位姿，然后 s8 接着降到水面上。0–14 秒没有任何一刀。
    # 俯冲（8 s / 192 帧）：从河上 62 米外、36 米高降到水面上，一镜不切，
    # **最后一帧的机位逐位等于 s7 的第一帧** —— 于是 s8 + s7 是一次
    # 32 秒的连续下降，5~6 秒处那一次硬切从此不存在。
    #
    # 为什么要换掉原来那个 6 秒的舆图引子：
    #   舆图是"一张画告诉你这是哪儿"，看完抬头，镜头在水面上 —— 中间那一步
    #   只能靠切。而"俯视下去就看得见"这件事，村子自己就能给：34 米高空
    #   正对下去，屋脊、石板街、河、埠头本来就是一整张图，而且它是真的。
    #
    # 六秒里同时做的三件事：
    #   ① 高度 34 → 1.02 米。坡度不匀：前段慢（还在看全貌），末段快（一头扎下来）。
    #   ② 朝向从"俯视村子"转到"平视河面"，偏航 +4° → −100°，一路右转，从不反打。
    #   ③ 机位从村子内侧（y=−10）横穿到河心（y=+15.2）。这一条横穿就是
    #      "屋里"变"水上"的全部过程 —— 不需要任何一次切换来换景别。
    #
    # 看得进屋里，靠的是**比例**不是透视：一条 2.5 米宽的沿河街，
    # 街北是敞厅（门板白天整扇卸掉），镜头降到十米左右时，
    # 视线正好从檐口底下穿进去，看见桌、凳、摊开的账、一盏灯。
    # 再低就只剩墙面 —— 所以下降必须在这几秒里完成，不能停。
    F = DUR["8"]
    setup_world(PAPER, 1.02, ambient=0.46)
    setup_light(1.45, (58, 0, -26))
    # 与 s7 **逐字相同**的天光。差 0.01 的 strength，接片点就会亮一下。
    setup_env("rain_dusk", azim=-24.0, strength=0.16, sun=4.20, overcast=0.72,
              fog=0.0034, fog_h=24.0, exposure=0.10)
    # **水位是季节的函数。** 常水 0；汛期 +0.42（`SEASON=flood`），
    # 那时岸边那圈湿痕被淹掉一大半，白鹭站的地方也没了 —— 水自己会说话。
    _WL = 0.42 if os.environ.get("SEASON", "none").lower() == "flood" else 0.0
    river_bed(water="#B4BEB2")

    # 岸要铺到 x=-52：村子现在从 -44 起，岸短了房子就站在水里
    # **岸必须铺到雾里去。** 原来只铺 x −52…+34、y −54…，二百米高空一眼就
    # 看见地块的四条直边 —— 又变回"桌上的一块板"。铺到 −260…+160、
    # 退到 y=−240，边缘落在雾外，画面里只剩地。
    bank_near(x0=-260.0, x1=160.0, y_back=-240.0, nx=340, nt=52, wet=True,
              m=mat("bank_mud", "#332F27", rough=0.74))
    # **同一个岸上的地理**：田、驿道、远山。不是另做一张图 —— 它们就长在
    # 这块岸上，s7 的机位、s8 的俯冲、以后任何一次运镜看到的都是这一套。
    world_fields()
    world_lane([(-260.0, -20.0), (-120.0, -21.4), (-52.0, -22.0),
                (-9.0, -22.6), (6.0, -23.4), (32.0, -24.0), (160.0, -26.0)])
    world_lane([(6.0, -23.4), (7.2, -60.0), (6.4, -110.0), (10.0, -190.0)])
    world_lane([(-70.0, -21.6), (-74.0, -70.0), (-80.0, -150.0)])
    world_hills()
    # ---- 对岸：芦苇滩 + 远树。没有它，看向对岸是"水到天边" -------------
    #  河宽约 30 米（岸线在 4.0–4.9，对岸从 34 起）—— 这个宽度刚好：
    #  再窄读成沟，再宽就读成湖。
    far_bank(y0=34.0)
    # ---- 田间的农舍 ---------------------------------------------------
    #  古代步行一公里就是一天的成本，所以人是散在田里的，不是排成一条街。
    #  这些农舍贴着自己那几丘田的小路，彼此隔三十米以上。
    world_farmsteads(count=12)
    # ---- 村口（水口）：土地庙 + 风水林 ---------------------------------
    #  "水口间有大桥、林木、佛寺等"。埠头这一侧就是我们的水口：
    #  上岸第一眼看见的应当是庙和树，而不是一排店面。
    #  水口四件：溪汊、桥、土地庙、风水林。缺一件就只是"岸边有几间房"。
    #  **桥不能横在人的视线上。** 第一版放在 x −7…−1：s7 最后一镜的两个人
    #  正对着它，镜头等于从桥洞底下往上看，整幅画被一道拱切成两半。
    #  挪到村子中段（x −26…−20）——那是背景里的一座桥，不是前景里的一件道具。
    creek(x0=-26.0, x1=-20.0, y_end=-30.0)
    arch_bridge("mouth_bridge", -23.0, 2.60, span=6.0, width=2.0, rise=2.0)
    shrine("shrine_mouth", (-27.60, bank_edge(-27.60) - 1.10, 0.0),
           rz=math.pi * 0.5, s=1.0)
    #  风水林要**退到屋后**，不能挡在屋顶前面：一丛 6 棵大树的团块
    #  在俯视里比整排房子还占地，村子就被挡住了。
    grove("grove_mouth", (-34.20, -9.60), n=4, seed=13, rr=(2.0, 3.2))
    # ---- 水利与水位 -----------------------------------------------------
    #  渠是"人把水引到田里"，水位痕迹是"河自己会涨落"。两样都不是装饰：
    #  没有渠，田是一片拼布不是灌区；没有水痕，这条河是一条水渠。
    world_canal()
    season_marks()
    # ---- 乡镇：沿河的第二团屋顶 ------------------------------------------
    #  村子靠田，乡镇靠水运。它在上游六百米外，是这一带唯一的集散点。
    world_town()
    # ---- 祠堂：村子的中心 ------------------------------------------------
    #  民居檐高 2.8–4.0 之间乱跳，祠堂 4.15 + 更陡的坡 —— 天上看下去，
    #  一村之内必须有一处体量比所有屋顶都高的公共建筑。
    ancestral_hall("hall", -30.0, -3.4)
    # ---- 生物：白鹭站在浅水，家鸭浮在河心，土狗趴在门槛 ----------------
    #  `z` 用 0.02：站在两厘米的水里，不是浮在水面。
    #  **白鹭要站远。** 0.5 米的鸟离镜头三米，读出来的是一只白瓶子；
    #  退到对岸的浅滩（y = 岸线 + 14…20），它才是一只鹭。
    for _i, _ex in enumerate((-14.0, -8.0, 3.0, 11.0)):
        egret("egret_%d" % _i, (_ex, bank_edge(_ex) + 13.0 + _i * 2.2, _WL + 0.02),
              facing=-1.1 + 0.7 * _i, s=0.55 + 0.06 * (_i % 2))
    for _i in range(6 if os.environ.get("ANIMALS","0")=="1" else 0):
        _dx = -9.0 + _i * 4.2
        duck("duck_%d" % _i, (_dx, bank_edge(_dx) + 5.0 + (_i % 3) * 2.2, _WL),
             facing=0.4 * _i, s=0.9 + 0.12 * (_i % 3))
    if os.environ.get("ANIMALS","0")=="1":
        dog("dog_door", (-20.4, 1.55, 0.122), facing=1.6)
    # ---- 活物与生活痕迹 ---------------------------------------------------
    #  一条河的两岸，一边是村子，另一边也得有人。对岸的房子更矮更远，
    #  但"河"因此才有两岸。
    far_village(y0=44.0)
    #  水牛在田埂上（半截没进水里也认得出：背上的驼峰 + 两只角）
    if os.environ.get("ANIMALS","0")=="1":
        buffalo("buffalo_0", (-38.0, -34.0, 0.0), rz=0.9, s=1.0)
        buffalo("buffalo_1", (26.0, -58.0, 0.0), rz=-0.4, s=0.92, in_water=True)
    #  麻雀一群，撒在门前的空地上（三十米外只看得出"这里有东西在聚"）
    sparrows("sparrows_0", (-24.0, 2.20, 0.150), n=11, seed=5)
    sparrows("sparrows_1", (14.0, 1.90, 0.150), n=8, seed=9, r=(2.0, 4.0))
    #  炊烟：黄昏才有 —— 它是"有人住"的时钟
    smoke("smoke_0", (-31.5, -5.0, 6.2), h=4.6, s=1.0)
    smoke("smoke_1", (-38.0, -4.0, 5.6), h=3.8, s=0.8)
    #  渔具：晾网、鱼篓、蓑衣 —— 这家人靠水吃饭的证据
    fish_gear("gear_0", (-16.6, 3.35, 0.150), rz=-0.35)
    fish_gear("gear_1", (3.30, 2.55, 0.150), rz=1.9)
    JX, JY0, JY1, JZ, JW = 1.55, 2.90, 7.42, 0.665, 1.06
    jetty(JX, JY0, JY1, z=JZ, w=JW)
    shore_village()
    shore_trees()          # 只有 s8 用得上：s7 在河上，永远看不到屋后

    m_iron = mat("lamp_iron", "#2B241C", rough=0.72, metal=0.35)
    PX, PY = 2.02, JY1 - 0.12
    LX, LY, LZ = PX + 0.46, PY, 1.545
    cyl("lamp_post", (PX, PY, 1.355), 0.032, 1.38, m_iron, verts=8)
    cyl("lamp_arm", ((PX + LX) * 0.5, LY, 1.985), 0.024, 0.50, m_iron, verts=8,
        rot=(0, math.radians(90), 0))
    cyl("lamp_hook", (LX, LY, 1.745), 0.012, 0.26, m_iron, verts=6)
    lamp_ob, lamp_lp = paper_lantern(
        "lamp_buoy", (LX, LY, LZ), r=0.105, h=0.255, energy=30.0,
        m_paper=mat("lamp_paper7", "#F3C88E", rough=0.80, emit=1.30),
        m_ring=mat("lamp_ring7", "#241C14", rough=0.86))

    pull.add("boat_wooden", at=(-3.60, 12.80, 0.0), rot=(0, 0, 0.04))
    pull.add("boat_wooden", at=(8.10, 16.40, 0.0), rot=(0, 0, 0.22))
    pull.add("boat_small", at=(-6.30, 9.10, 0.0), rot=(0, 0, -0.62))

    # **三把立伞：一把遮人、两把成摊。** 伞面直径 1.24 米。
    # 原来三把沿一条斜线相距 0.86 米、中间那把 (-2.90, 2.95) 离老人
    # (-2.95, 2.90) 只有 7 厘米 —— 立伞插在人身上，投影上和他手撑那把
    # 叠成"三层同心"的一把怪伞；而如果三把一起挪开，老人就光头淋雨。
    # 所以中间那把**留在老人正上方、柄落在他身后 0.30 米**，另外两把退到
    # 1.5 米外（伞沿不相交）。三把都还在，读作"墙根下摆着的一排伞"。
    # **伞是这个环境的，不是这一镜的主角。** 上一版三把立伞加老人手里那把，
    # 四片 1.24 米的伞面在 4.3 米处正好铺满画面上三分之一 —— 观众看到的是
    # "四把伞"，不是"一个在伞下等人的老人"。现在只剩一把，退到左后墙根、
    # 缩到 0.92，让它在画面边缘当一个"这里有伞摊"的证据，而不是主体。
    pull.add("old_man_kneel", at=(-2.95, 2.90, 0.148), rot=(0, 0, math.radians(56.0)))
    # 斗笠扣在他头上：根位 (-2.95, 2.90, 0.148)、rz 56°，头在局部 (0,−0.05,1.046)
    #   → 世界 (−2.909, 2.872, 1.194)，帽底压在 1.235 一档。
    douli("old_man_douli", (-2.909, 2.872, 1.235), rz=math.radians(56.0),
          r=0.255, h=0.125, tilt=11.0)
    # 摊上那盏小灯。**它不是照明，是"这个摊子还在营业"的唯一证据。**
    # 一个跪在雨里的老人没有灯，读起来就只是一个跪在雨里的老人；
    # 有一盏灯，他是一个还没收摊的摊主 —— 26 秒那一帧的全部差别在这。
    # 灯杆的几何与 s7 逐字相同（高度算出来见 s7）。
    # ---- 灯杆的高度是算出来的 ----------------------------------------
    # 判据只有一条：**站着的人能从下面走过去。**
    #   净高 = 人 1.75 + 斗笠 0.10 + 一盏灯的余量 0.35 = 2.20 m
    #   地面 z=0.150，灯罩高 0.160  →  灯心 = 0.150 + 2.07 + 0.080 = 2.30
    #   （净高取 2.07 而不是 2.20：这根杆立在岸沿上，人不从灯下过，
    #    过的是灯**旁边**；再高 13 厘米，灯罩就顶出画外 —— 那是取景，不是物理。）
    #   杆顶要比灯心再高一条吊绳 0.12 + 横臂余量 0.04  →  2.46
    # 上一版给的是 1.43：只比他的头（1.19）高 24 厘米、离脸 0.70 米 ——
    # 那不是路灯，那是台灯。**离得近看起来就亮，和它该有多高，是两件事。**
    # 位置也不是挑的，是解出来的：机位在 289 帧为 (2.404, 3.763, 1.153)、
    # 视线方位 187.2°，人在 190.1°。灯杆必须离这条视线 ≥10° 才不压他的人影，
    # 所以沿垂直方向退到 (-3.14, 1.31) —— 相对机位 204°，与人差 14°。
    cyl("stall_post", (-3.14, 1.31, 1.305), 0.032, 2.31, m_iron, verts=8)
    cyl("stall_arm", (-3.14, 1.49, 2.400), 0.016, 0.40, m_iron, verts=6,
        rot=(math.radians(90), 0, 0))
    _, _stall_lp = paper_lantern(
        "lamp_stall", (-3.14, 1.67, 2.300), r=0.075, h=0.160,
        # 瓦数不是"看着够不够"，是算出来的：
        #   灯心 → 头顶 (-2.90, 2.83, 1.19)：Δ=(0.24,-1.16,1.11) → d = 1.63 m
        #   旧的 34 W @ 0.70 m 等于 34/0.49 = 69（照度单位）
        #   同照度到 1.63 m 要 69 × 2.66 = 184 W —— 但那是"把脸打亮"的量。
        #   路灯是**侧逆光**（他的脸朝东，灯在他西南），折算一半：
        energy=92.0,
        m_paper=mat("lamp_paper_stall", "#F2C88E", rough=0.82, emit=1.80),
        m_ring=mat("lamp_ring_stall", "#241C14", rough=0.86))
    # ---- 湿街面的反光：**这不是第二盏灯，是那盏灯自己在地上的倒影。**
    # 路面是湿的（`bank_near(wet=True)`），灯就在他西南 2.4 米处 ——
    # 他脸朝东南，正面本该接到这一片漫反射。开一盏**大口径、低位置**的
    # 面光（1.6 m 盘、离地 0.60 m、暖色），照度比 1:2.8，正好当补光：
    #   灯心直射他头顶 34.6（92 W / 1.63²）
    #   地面反光 12.5（12 W / 0.98²） —— 和湿石头的反射率是同一量级
    # **补光要站在袖口之上。** 第一版摆在胸口前方 0.98 米高 —— 他的广袖
    # 在胸前是一块 0.64 × 0.33 米的挡板（y 2.48~3.19、z 0.47~1.02），
    # 光全打在袖子上，脸一点没接到。抬到 1.22 米（脸高）、越过袖口，
    # 才照得到。位置在他正前方 1.1 米、水面那一侧 —— 那是河的反射处。
    bpy.ops.object.light_add(type="POINT", location=(-2.78, 3.62, 1.22))
    _bn = bpy.context.object
    _bn.name = "street_bounce"
    _bn.data.shadow_soft_size = 0.55
    _bn.data.energy = float(os.environ.get("BOUNCE_E", "22.0"))
    _bn.data.color = (1.0, 0.84, 0.66)
    # 膝上那顶糊了一半的纸伞面（与 s7 同位置、同尺寸）。
    _c = Vector((-2.72, 2.72, 0.500))
    _n = Vector((0.30, -0.30, 0.90)).normalized()
    _u = _n.cross(Vector((0.0, 0.0, 1.0))).normalized()
    _v = _n.cross(_u).normalized()
    _R0, _R1, _NA, _NR = 0.028, 0.235, 30, 3
    _ub = bmesh.new()
    _rows = []
    for _i in range(_NR):
        _f = _i / float(_NR - 1)
        _rad = _R0 + (_R1 - _R0) * _f
        _row = []
        for _k in range(_NA + 1):
            _a = math.radians(-150.0 + 268.0 * _k / _NA)
            _p = _c + (_u * math.cos(_a) + _v * math.sin(_a)) * _rad
            _row.append(_ub.verts.new(_p - _n * (0.078 * _f * _f)))
        _rows.append(_row)
    for _i in range(_NR - 1):
        for _k in range(_NA):
            _ub.faces.new((_rows[_i][_k], _rows[_i][_k + 1],
                           _rows[_i + 1][_k + 1], _rows[_i + 1][_k]))
    bm_finish(_ub, "repair_skin",
              [mat("repair_paper2", "#6E6550", rough=0.92)])
    _ub2 = bmesh.new()
    bm_tube(_ub2, [_c - _n * 0.190, _c + _n * 0.018], [0.0050, 0.0038], 0, sides=8)
    for _k in range(14):
        _a = math.radians(-160.0 + 24.0 * _k)
        _rd = (_u * math.cos(_a) + _v * math.sin(_a)).normalized()
        bm_tube(_ub2, [_c + _rd * 0.012, _c + _rd * 0.148 - _n * 0.020,
                       _c + _rd * 0.288 - _n * 0.058],
                [0.0026, 0.0020, 0.0012], 0, sides=6)
    bm_finish(_ub2, "repair_ribs",
              [mat("repair_bamboo2", "#8A7048", rough=0.80)])
    # 同一捆伞骨、同一叠纸 —— s7 里它有戏（镜头从背后过），s8 里它只是
    # 让"最后一帧 = s7 第一帧"这件事成立。**两处写两遍是刻意的**：
    # 这两个分支不共享场景，少写一次，接片点上就会少一件东西。
    _rb = bmesh.new()
    for k in range(9):
        bm_box(_rb, (-3.26 + 0.0070 * k + 0.0016 * (k % 3),
                     2.52 + 0.0032 * (k % 2), 0.152),
               (0.0016, 0.0086, 0.0014), 0, rot=(0, 0, 0.22 + 0.03 * k))
    bm_box(_rb, (-3.20, 2.61, 0.1536), (0.030, 0.024, 0.0022), 1)
    bm_finish(_rb, "repair_bits",
              [mat("repair_bamboo", "#6B5636", rough=0.86),
               mat("repair_paper", "#B8A887", rough=0.92)])
    pull.add("stone_scatter", at=(0.10, 1.10, 0.150))
    pull.add("stone_scatter", at=(-5.40, 2.05, 0.150), rot=(0, 0, 0.9))

    # 走过埠头的人：s8 里他**站着不动**（t<0 的那一段被 clamp 住了），
    # 到 s7 第一帧才开始走。姿势必须和 s7 的 t=0 完全一致，
    # 否则接片上他会先跳一下再走。
    W_Z = 0.150

    def _shore(x):
        return (4.32 + 0.60 * math.sin(x * 0.52 + 1.05)
                + 0.20 * math.sin(x * 1.78 + 0.35))

    W_A = (-14.50, _shore(-14.50) - 0.70)
    rootW, armW = _person("walker", (W_A[0], W_A[1], W_Z - 0.017), math.radians(92.0),
                          H=1.705, decimate=0.40,
                          col_coat="#4A4335", col_trouser="#332D25",
                          col_sash="#241E17")
    humanoid.apply_pose(armW, _spec(_gait(0.0, hail=False)))

    # ------------------------------------------------------------------
    #  时间：从"天亮着"走到 s7 的第一帧
    # ------------------------------------------------------------------
    # 这一段唯一的作用是让 s8 的最后一帧和 s7 的第一帧**同光**。
    # s7 的 _flow 在 f=1 时给出 sun 4.20 / exposure 0.10 / 灯 30 W，
    # 所以这里必须**收在**这三个数上，往回调多少无所谓（天在暗）。
    _sun = bpy.data.objects.get("sun")

    # 雾也要走。**从高处下来必须穿过一层雾**：49 米上看下去，
    # 没有雾的话村外那片岸是一片纯黑，整条街读成摆在一张黑桌面上的模型。
    # 雾一浓，远处自己化掉，才像"雨里的地方"。收尾必须回到 s7 的 0.0034。
    _fogd = None
    _fog = bpy.data.objects.get("fog_volume")
    if _fog and _fog.data.materials:
        for _n in _fog.data.materials[0].node_tree.nodes:
            if _n.type == "MATH" and _n.operation == "MULTIPLY":
                _fogd = _n.inputs[1]

    def _flow8(f):
        t = (f - 1) / float(max(1, F - 1))
        e = t * t * (3.0 - 2.0 * t)
        # 0.44 → 0.60 → 0.10：八秒里天先亮一点、再暗下去。
        #
        # **开场不能是最亮的那一帧。** `0.62 - 0.52*e` 在 e=0 给 0.62，
        # 配上最浓的雾（0.0072），51 米外的村子和河面糊成一片灰褐 ——
        # 那不是雨夜，那是阴天下午，而且雨丝在亮底上几乎看不见。
        # 而"看清屋里"只发生在最后两秒（镜头已经贴到檐口、灯是 58 W），
        # 那时才需要把中间调抬起来。所以曲线是**两段**：
        #   0 ~ 62%（0~5 秒，51→11 米）：0.44 → 0.60，缓抬
        #   62% ~ 100%（5~8 秒，11→1 米）：0.60 → 0.10，收到 s7 的首帧值
        # 末帧仍是 0.10，接片不受影响。
        if e <= 0.62:
            scene.view_settings.exposure = 0.44 + 0.16 * (e / 0.62)
        else:
            scene.view_settings.exposure = 0.60 - 0.50 * ((e - 0.62) / 0.38)
        if _fogd is not None:
            _fogd.default_value = 0.0072 - 0.0038 * e
            _fogd.keyframe_insert("default_value", frame=f)
        if _sun:
            _sun.data.energy = 7.60 - 3.40 * e
            c0, c1 = srgb("#FFF3DC"), srgb("#FFD9B0")
            _sun.data.color = tuple(c0[i] + (c1[i] - c0[i]) * e for i in range(3))
            _sun.data.keyframe_insert("energy", frame=f)
            _sun.data.keyframe_insert("color", frame=f)
        lamp_lp.data.energy = 58.0 - 28.0 * e
        lamp_lp.data.keyframe_insert("energy", frame=f)
        scene.keyframe_insert("view_settings.exposure", frame=f)

    for _f in range(1, F + 1, 6):
        _flow8(_f)

    # ------------------------------------------------------------------
    #  机位
    # ------------------------------------------------------------------
    # 落点不是手填的九个坐标，是一条二次贝塞尔的**等时采样**：
    # 先让参数 u 走 smoothstep（u = 3s²−2s³），再取曲线 —— 于是速度是
    # 3.7 → 13.6 → 2.9 m/s，两头自然停，中间那三秒才是"俯冲"。
    # 手填九个点做不到这件事：点一多，匀不匀全看眼力，接片上就会"顿"一下。
    #
    # **第一版错在"太近"**：起手 62 米外 36 米高，46 mm 在 58 米上只有
    # 33 米画幅 —— 35 米长的村子正好把画幅塞满，看起来像"一栋房子"，
    # 近景里连一滴水都没有，四周是黑泥。那不是俯视，那是趴在屋顶上。
    # 现在退到 61 米、抬到 49 米、俯角收到 −46°：画幅 53 米宽 × 42 米深，
    # 村子居中，近处 13 米是河面，远处才慢慢化进雨里。
    # **起点从 51 米降到 13 米。** 第 0 镜现在是"从整块地降到街面"，
    # 这一镜再从天顶扎下来，两段运动就互相打架了（先降到底、又被拎回天上）。
    # 现在它接住那次下降：从村子东头屋顶之上 13 米出发，一路滑到渡口水面。
    # 全程只降不升，平均 3.1 m/s —— 没有"最快的一秒"，因为这一镜不再是俯冲，
    # 而是"从街上走到水边"。
    #   **必须在河的这一侧起步。** 上一次把它放在村东（x=-9.5）、朝向却按
    #   s7 的 −100° 给，等于对着村子背后的空地看 —— 一帧里只有湿泥和一块屋角。
    #   这一镜的视线终点在 −100°（朝南、朝着岸），所以起点只能退到**河面上**：
    #   从 26 米外、13 米高向南压下来，岸、埠头、村子一路进画。
    #   起点不能再往外退：13 米高、26 米外时，18° 的俯角里全是水面，
    #   岸被挤到画框右沿。这里收到 20 米外、俯角 30°，埠头落在画心偏下，
    #   村子在岸线后面 —— 观众一眼知道"这是个有房子的岸"。
    #   **起点必须退到村子背后。** 试过贴着岸（12 米高、20 米外）：
    #   那个位置的下方只有滩涂和一块跳板，一帧里全是烂泥。
    #   这一带唯一有内容的，从始至终是村子本身 —— 所以从屋脊后面 14 米高
    #   越过屋顶看向河，再一路降到渡口。视线只抬头，不换向。
    _POS8 = [(-42.33, 42.36, 51.35),   # 0 s  河上 70 米外、51 米高（3.8 m/s）
             (-40.90, 41.05, 48.10),   # 1 s
             (-36.88, 37.65, 40.01),   # 2 s
             (-30.57, 33.00, 29.72),   # 3 s
             (-22.43, 27.89, 19.59),   # 4 s  最快的一秒（14.0 m/s）
             (-13.34, 23.02, 11.24),   # 5 s  越过檐口高度，看得到敞厅里
             ( -4.61, 18.97,  5.41),   # 6 s
             (  2.00, 16.22,  2.10),   # 7 s  收速（7.9 m/s）
             (  4.60, 15.20,  1.02)]   # 8 s  逐位等于 s7 的 _POS[0]
    # (偏航°, 俯角°, 对焦距离 m)。
    # 上一版 −74° 几乎是正上方直视，一帧里只有两块屋顶 —— 那不是"俯视看到"，
    # 那是"贴在天花板上"。−47° 时视轴落在村子正中，屋顶、街、岸、河同时在场。
    # 偏航 −70° → −100°：一路右转 30°，和 s7 的右转同向 ——
    # 两镜拼起来读到的是一次**没有换过向**的下降。
    _AIM8 = [( -70.0, -47.0, 70.00),
             ( -72.5, -45.5, 65.00),
             ( -76.0, -43.0, 58.00),
             ( -80.5, -39.0, 49.00),
             ( -85.5, -33.0, 39.00),
             ( -90.0, -26.0, 29.00),
             ( -94.5, -18.0, 20.00),
             ( -97.6, -10.5, 12.50),
             (-100.0,  -6.0,  8.18)]     # ← 与 s7 的 _AIM[0] 逐位一致
    _TIM8 = [0.0, 1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0]
    _TGT8 = [aim(_POS8[i], _AIM8[i][0], _AIM8[i][1], _AIM8[i][2])
             for i in range(len(_POS8))]

    # ------------------------------------------------------------------
    #  雨
    # ------------------------------------------------------------------
    # 三层：地面两层与 s7 逐位同参（接片点因此天然对齐），
    # 再加一层从 16.2 米铺到 79 米的雨幕 —— 这一镜第一帧在 51 米高，
    # 镜头本身就在雨里，不铺这一层，画面里就只剩地面那层"楼下的雾"。
    RAIN_H = 8.0
    # 和 s7 同一个中间调（见 s7 那一段的说明）：亮天空前是暗线、
    # 暗水面前是亮线。原来 `emit 0.35` 在开场那片灰褐天上完全隐形 ——
    # 全片第一个镜头"没有雨"，而雨正是这一镜要交代的第一件事。
    m_rain = mat("rain", "#7A8588", emit=0.08)
    _WIND = (0.09, 0.03)

    # 低层两层的宽度按 **s8 自己的路径**算。它的终点就是接片点，
    # 而 s7 的宽度函数在 t=0 时最近的点也是接片点，所以接片那一帧逐根等宽。
    # 早先图省事写成"接片点单点"，结果 s8 前半段镜头离这些雨丝只有 6 米，
    # 宽度却按 20 米算 —— 投影被放大三倍，画面上是一颗颗白色米粒。
    _w_low = _rain_width_fn(_path_pts(_POS8, sub=4), px=1.8)

    r1 = rain_mesh("rain_a", VRAIN_N, VRAIN_X, VRAIN_Y, (0.2, RAIN_H + 0.2),
                   VRAIN_W, m_rain, 0.11, 0.28, slant=_WIND, width_fn=_w_low)
    r2 = rain_mesh("rain_b", VRAIN_N, VRAIN_X, VRAIN_Y, (RAIN_H + 0.2, RAIN_H * 2 + 0.2),
                   VRAIN_W, m_rain, 0.11, 0.28, slant=_WIND, width_fn=_w_low)
    rain_anim([r1, r2], F, RAIN_H, slant=_WIND)

    _HI0 = RAIN_H * 2 + 0.2
    _HI1 = 79.0
    m_rain_hi = look.rain_material("rain_high", tint="#D6E2E4", rough=0.22,
                                   alpha=0.82, near_fade=(2.00, 9.00),
                                   far_fade=(96.0, 150.0))
    r3 = rain_mesh("rain_high", 32000, (-50.0, 10.0), (-18.0, 46.0),
                   (_HI0, _HI1), VRAIN_W, m_rain_hi, 0.26, 0.60,
                   slant=_WIND, width_fn=_rain_width_fn(_path_pts(_POS8, sub=4), px=2.20))
    rain_anim([r3], F, (_HI1 - _HI0), slant=_WIND, speed=WIND_SPEED)

    # 落地前收干净：末帧必须逐位等于 s7 第一帧（低层雨、无高空雨）。
    # 6.0 秒起淡、7.2 秒归零 —— 那时镜头已降到 3 米以下，
    # 画面里是水面和近处雨丝，收掉头顶这一层看不出来。
    _rfade = m_rain_hi.node_tree.nodes.get("rain_fade")
    if _rfade is not None:
        _s = _rfade.outputs[0]
        for _f, _v in ((144, 1.0), (162, 0.5), (174, 0.0)):
            _s.default_value = _v
            _s.keyframe_insert("default_value", frame=_f)

    if SHOT == "9":
        # ---- 把这套资产导出成 GLB：游戏 / UE / Unity / 二次创作直接用 ---
        #  导出前把"一次性"的东西去掉：体积雾、雨（它们是这一镜的气氛，
        #  不是资产）。留下的全是可复用的：地形、房、船、桥、庙、渠、人。
        for _n in ("fog_volume", "rain_a", "rain_b", "rain_high"):
            _ob = bpy.data.objects.get(_n)
            if _ob is not None:
                bpy.data.objects.remove(_ob, do_unlink=True)
        _out = os.path.join(OUTDIR, "world.glb")
        bpy.ops.export_scene.gltf(filepath=_out, export_format="GLB",
                                  use_selection=False, export_apply=True,
                                  export_yup=True)
        print("GLB OK ->", _out, len(bpy.data.objects), "objects")
        sys.exit(0)

    if SHOT == "0":
        # ---- 前 6 秒：**同一个村子的高位俯视** ------------------------
        # 不是另做一张地图。镜头退到 88 米高空往下看，村子自己就是一整张图：
        # 河道、田、路、屋脊的走向全在。降到 s8 起手那个位姿（逐位相等），
        # 然后 s8 接着降 —— 0–14 秒是一个镜头，没有一刀。
        #
        # 高度是算的：46 mm / 36 mm 画幅，垂直半视角 12.5°。
        # 要在一帧里装下"河 + 岸 + 村子 + 田"约 90 米深的地面，
        # 相机高度 h 满足 2·h·tan(12.5°)/cos(俯角) ≈ 90 → h ≈ 88 m（俯角 55°）。
        # 再高就照进雾里（fog_h=24），村子会被雾吃成一片灰。
        _POS0 = [(-78.0, 96.0, 205.0),   # 0.0 s  205 米高：河湾、田格、远山全在
                 (-71.0, 84.0, 178.0),    # 1.5 s
                 (-62.0, 72.0, 146.0),    # 3.0 s
                 (-52.0, 58.0, 102.0),    # 4.5 s
                 (-42.33, 42.36, 51.35)]  # 6.0 s  ← 逐位等于 s8 的 _POS8[0]
        _AIM0 = [(-74.0, -62.0, 300.0),
                 (-73.0, -59.0, 270.0),
                 (-72.0, -56.0, 215.0),
                 (-71.0, -52.0, 150.0),
                 (-70.0, -47.0, 70.00)]  # ← 逐位等于 s8 的 _AIM8[0]
        _TGT0 = [aim(_POS0[i], _AIM0[i][0], _AIM0[i][1], _AIM0[i][2])
                 for i in range(len(_POS0))]
        _F0 = 144
        # **开头比落点亮 0.5 档。** 88 米高时整幅画面都是雾里的暗土，
        # 地貌读不出来；而 s8 起手的曝光（0.10）是给水面那一片定的。
        # 这半个档位到第 6 秒必须归零，否则接 s8 会"亮一下"。
        # 读起来是"眼睛适应了" —— 也正好压住开场那一片空旷。
        # **雾要从薄到厚。** 205 米高空看下去，0.0034 的密度积了二百米，
        # 整幅画是一层灰纱；而 s8 起手那个高度需要这个浓度（水面要靠它吃远景）。
        # 所以开场把密度压到三分之一，第 6 秒回到 s8 的值 —— 与曝光同步。
        _fv = bpy.data.objects.get("fog_volume")
        if _fv is not None and _fv.data.materials:
            _mt = _fv.data.materials[0]
            _nd = next((n for n in _mt.node_tree.nodes
                        if n.type == "PRINCIPLED_VOLUME"), None)
            if _nd is not None:
                for _f, _v in ((1, 0.0012), (72, 0.0022), (144, 0.0034)):
                    _nd.inputs["Density"].default_value = _v
                    _nd.inputs["Density"].keyframe_insert("default_value",
                                                          frame=_f)
        _ex = scene.view_settings
        for _f, _v in ((1, 0.42), (72, 0.26), (144, 0.10)):
            _ex.exposure = _v
            _ex.keyframe_insert("exposure", frame=_f)
        cp = CamPath(_POS0, _TGT0, [0.0, 0.25, 0.5, 0.75, 1.0])
        cam_path(cp, _F0, lens=46, fstop=4.0, shake=0.0011, report=True)
        setup_render("0", _F0)
    else:
        cp = CamPath(_POS8, _TGT8, [x / 8.0 for x in _TIM8])
        # 46 mm、f/4.0 —— 和 s7 同一个镜头。换焦段就是换镜头，等于切。
        cam_path(cp, F, lens=46, fstop=4.0, shake=0.0011, report=True)
        setup_render("8", F)

elif SHOT == "A":
    # =====================================================================
    #  资产转台（ASSET=umbrella / boat / hut / bridge / buffalo …）
    # =====================================================================
    #  用户的要求：「每个物品都是可以 360 度旋转的，而不会出现 bug」。
    #  所以每一件资产都要能被四面看：正面、侧面、背面、俯角。
    #  单面的片、没有厚度的板、悬空的部件，在四个角度里一定露馅 ——
    #  这就是这台转台存在的唯一理由。
    #
    #  用法： ASSET=boat SHOT=A blender -b --python film.py
    ASSET = os.environ.get("ASSET", "umbrella")
    scene.render.engine = "BLENDER_EEVEE"
    ee = scene.eevee
    try:
        ee.taa_render_samples = 24
        ee.use_raytracing = True
        ee.use_fast_gi = True
    except Exception:
        pass
    scene.render.resolution_x, scene.render.resolution_y = 640, 360
    scene.render.resolution_percentage = 100
    scene.render.film_transparent = False
    scene.view_settings.exposure = 0.35
    setup_env("rain_dusk", azim=-30.0, strength=0.35, sun=6.0,
              fog=0.0, fog_h=10.0, ground="#3A3A34")

    m_um = mat("a_um", INDIGO)
    m_wood = mat("a_wood", "#6E5138")
    m_rib = mat("a_rib", "#2A4351", rough=0.78)
    m_rope = mat("a_rope", "#7A6440", rough=0.9)
    m_iron = mat("a_iron", "#2B241C", rough=0.72, metal=0.35)
    m_paper = mat("a_paper", "#F2C88E", rough=0.82, emit=1.6)
    m_ring = mat("a_ring", "#241C14", rough=0.86)

    _A = {
        "umbrella": lambda: umbrella("aud", (0, 0, 0), 1.06, 0.64, 0.26,
                                     m_um, m_rib, m_wood, m_rope, ribs=24),
        "boat": lambda: boat("aud", (0, 0, 0), 4.3, 1.18, 0.46, M_INK,
                             canopy=True, lantern=True),
        "lantern": lambda: paper_lantern("aud", (0, 0, 0.0), r=0.098,
                                         h=0.235, energy=8.0, m_paper=m_paper,
                                         m_ring=m_ring),
        "hut": lambda: farmhouse("aud", (0, 0, 0), yard=True),
        "farmhouse": lambda: farmhouse("aud2", (0, 0, 0), yard=True),
        "bridge": lambda: arch_bridge("aud", 0.0, 0.0, span=6.0, width=2.0,
                                      rise=2.0),
        "buffalo": lambda: buffalo("aud", (0, 0, 0)),
        "egret": lambda: egret("aud", (0, 0, 0)),
        "dog": lambda: dog("aud", (0, 0, 0)),
        "shrine": lambda: shrine("aud", (0, 0, 0), rz=0.0),
        "hall": lambda: ancestral_hall("aud", 0.0, 0.0),
        "gear": lambda: fish_gear("aud", (0, 0, 0)),
        "fieldhut": lambda: field_hut("aud", (0, 0, 0)),
        "crate": lambda: cube("aud", (0, 0, 0.3), (0.6, 0.4, 0.6),
                              mat("a_crate", "#5A4A32")),
    }
    #  内景：站在中堂里看屋子（CAM_IN=1）
    if ASSET == "interior":
        farmhouse("aud_house", (0, 0, 0), interior=True)
        # 1.75 米的人站在脚凳外侧：看得出他能不能踩上去、一步跨上床
        if os.environ.get("HUMAN", "0") == "1":
            _hm = look.plain("aud_human", "#8A6A52", rough=0.85)
            _hbm = bmesh.new()
            bm_ball(_hbm, (0, 0, 1.60), 0.115, 0, seg=12, ring=8)
            bm_box(_hbm, (0, 0, 0.92), (0.30, 0.20, 1.05), 0)
            bm_box(_hbm, (0, 0, 0.34), (0.20, 0.16, 0.68), 0)
            _hob = bm_finish(_hbm, "aud_human", [_hm])
            _hob.location = (2.75, -2.95, 0.0)
    elif ASSET not in _A:
        sys.exit("unknown ASSET: " + ASSET)
    else:
        _A[ASSET]()

    # 包围盒（只算刚建的这些）
    from mathutils import Vector as _V
    _pts = []
    for _ob in bpy.data.objects:
        if _ob.type != "MESH" or _ob.name.startswith(("Plane", "fog")):
            continue
        for _c in _ob.bound_box:
            _pts.append(_ob.matrix_world @ _V(_c))
    _mn = _V((min(p.x for p in _pts), min(p.y for p in _pts),
              min(p.z for p in _pts)))
    _mx = _V((max(p.x for p in _pts), max(p.y for p in _pts),
              max(p.z for p in _pts)))
    _ctr = (_mn + _mx) * 0.5
    _rad = max((_mx - _mn).x, (_mx - _mn).y, (_mx - _mn).z) * 0.5
    _rad = max(_rad, 0.35)
    if ASSET == "interior":
        #  **站在屋里看，不是绕着房子看。** 机位在明间中心、眼高 1.55，
        #  半径 2.2 米绕一圈 —— 这才是"房屋里面的视角"。
        _ctr = _V((0.0, 0.4, 1.55))
        _rad = 2.2

    # **每件建筑旁边站一个 1.75 米的人。** 比例不是"看着差不多"，是可以量的：
    # 门洞过不过他、檐口到他哪儿、屋脊是他几个高。
    _HUMAN = {"hut", "farmhouse", "hall", "shrine", "fieldhut", "bridge"}
    if ASSET in _HUMAN:
        _hm = look.plain("aud_human", "#8A6A52", rough=0.85)
        _hbm = bmesh.new()
        _hh, _hr = 1.75, 0.19
        bm_ball(_hbm, (0, 0, _hh * 0.905), _hr * 0.62, 0, seg=12, ring=8)
        bm_box(_hbm, (0, 0, _hh * 0.52), (_hr * 1.5, _hr * 0.9, _hh * 0.62), 0)
        bm_box(_hbm, (0, 0, _hh * 0.16), (_hr * 1.0, _hr * 0.8, _hh * 0.34), 0)
        _hob = bm_finish(_hbm, "aud_human", [_hm])
        # 站在台基左前方（包围盒已经算完，按它定位）
        _hob.location = (_mn.x - 1.35, _ctr.y, _mn.z)
        _hp = [_hob.matrix_world @ _V(c) for c in _hob.bound_box]
        _mn = _V((min(_mn.x, min(p.x for p in _hp)),
                  min(_mn.y, min(p.y for p in _hp)), _mn.z))
        _mx = _V((_mx.x, max(_mx.y, max(p.y for p in _hp)),
                  max(_mx.z, max(p.z for p in _hp))))
        _ctr = (_mn + _mx) * 0.5
        _rad = max((_mx - _mn).x, (_mx - _mn).y, (_mx - _mn).z) * 0.5


    # 地面：一块哑光灰板，用来接影子和找悬空
    cube("aud_floor", (_ctr.x, _ctr.y, _mn.z - 0.02),
         (_rad * 8, _rad * 8, 0.02), mat("a_floor", "#4A4A44", rough=0.92))

    bpy.ops.object.light_add(type="AREA", location=(_ctr.x + _rad * 2.2,
                                                    _ctr.y - _rad * 2.0,
                                                    _ctr.z + _rad * 2.4))
    _k = bpy.context.object
    _k.data.shape = "SQUARE"
    _k.data.size = _rad * 2.2
    _k.data.energy = 220.0 * _rad * _rad
    _k.data.color = (1.0, 0.90, 0.78)
    look_at(_k, _ctr)

    _out = os.path.join(OUTDIR, "audit")
    os.makedirs(_out, exist_ok=True)

    # ---- 人偶自检（PERSON=1）：单独渲一个人，四面看比例 -----------------
    if os.environ.get("PERSON", "0") == "1":
        # 只留人：清掉审计分支刚建的房子、人体、地面
        for _ob in list(bpy.data.objects):
            bpy.data.objects.remove(_ob, do_unlink=True)
        # **用 assets/lib/humanoid.py 那套成熟资产**（体素融合 + 绑骨），
        # 不用的低模 person 只是验房间时的快替身。
        import sys as _sys2
        _assetdir = os.path.join(HERE, "assets")
        if _assetdir not in _sys2.path:
            _sys2.path.insert(0, _assetdir)
        from lib import humanoid as _hu
        _hu.build(H=1.75, name="check", voxel=0.0026)
        bpy.ops.mesh.primitive_plane_add(size=8, location=(0, 0, 0))
        bpy.ops.object.light_add(type="AREA", location=(2.5, -2.5, 3.2))
        bpy.context.object.data.energy = 300
        bpy.context.object.data.size = 3.0
        bpy.ops.object.camera_add()
        _pc = bpy.context.object
        scene.camera = _pc
        scene.render.resolution_x, scene.render.resolution_y = 560, 760
        for _i, _a in enumerate((0.0, 90.0, 180.0, 270.0)):
            _r = math.radians(_a)
            _pc.location = (3.0 * math.cos(_r), 3.0 * math.sin(_r), 1.35)
            look_at(_pc, _V((0, 0, 0.90)))
            _pc.data.lens = 42
            scene.render.filepath = os.path.join(_out, "person_%d" % (_i + 1))
            bpy.ops.render.render(write_still=True)
        print("PERSON OK")
        sys.exit(0)

    # ---- 从外到内：透视序列（TOUR=1）-----------------------------------
    #  一层层走进去：村道 → 台门 → 天井 → 明间 → 屏门 → 内室。
    #  这既是"透视法看建筑"，也用来检查每一层的遮挡与结构是否成立。
    if os.environ.get("TOUR", "0") == "1":
        # 每个房间站一个 1:1 的人，相机就在他的眼高（1.60 m）
        _PEOPLE = [
            ("hall", (-1.20, 1.30, 0.55), 0.0),
            ("study", (-4.80, -3.90, 0.55), 0.0),
            ("bed", (4.85, -4.00, 0.55), 0.0),
            ("rear", (-3.2, -6.4, 0.55), 0.0),
            ("court", (0.0, 7.0, 0.0), 0.0),
        ]
        # 人按相机视线摆：站在机位前方 2.0 米、略偏一侧（不挡家具）
        _PEOPLE = [
            ("hall", (0.0, 1.90, 0.55), 0.0),
            ("study", (-3.55, -1.55, 0.55), 0.0),
            ("bed", (3.55, -1.65, 0.55), 0.0),
            ("rear", (-3.2, -6.4, 0.55), 0.0),
            ("court", (0.0, 7.0, 0.0), 0.0),
        ]
        _people = {}
        for _pn, _pp, _pf in _PEOPLE:
            _people[_pn] = person("tour_" + _pn, _pp, facing=_pf)

        bpy.ops.object.camera_add()
        _tc = bpy.context.object
        scene.camera = _tc
        #  机位每层退够距离、对准该层的主体，避免贴脸或被门框切半
        #  室内机位 = 人的眼高，站在人身后一点，朝房间中心看。
        _STOPS = [
            ("00_road",  (0.0, 27.0, 3.0),  (0.0, 5.0, 2.0), 42),
            ("01_gate",  (0.0, 15.2, 1.85), (0.0, 10.8, 1.55), 38),
            ("02_court", (0.0, 10.0, 1.70), (0.0, 4.4, 2.30), 35),
            ("03_hall",  (0.0, 1.25, 1.62), (0.0, -3.5, 1.35), 34),
            ("04_inner", (0.30, 2.60, 1.62), (-1.8, -1.2, 1.20), 30),
            ("05_study", (-3.55, -2.35, 1.62), (-3.45, 0.40, 1.15), 34),
            ("06_bed",   (2.95, -0.55, 1.62), (4.35, -3.40, 1.05), 34),
        ]
        scene.render.resolution_x, scene.render.resolution_y = 760, 520
        # 室外站点用固定机位；室内站点直接**从人眼往外看**：
        # 相机放在人头前方 0.05 米（眼睛），朝向与人体 facing 一致。
        _EYES = {
            "03_hall": ("hall", 34),
            "05_study": ("study", 34),
            "06_bed": ("bed", 34),
        }
        #  室内机位按平面图算出的房间边界摆：后间 y ∈ [−4.4, 0]，
        #  相机放在靠门一侧 (y≈−0.5)，朝对角看，人在对角当比例尺。
        _ROOM_CAMS = {
            "03_hall":  ((0.0, 3.90, 1.62), (-0.8, -1.20, 1.20), 32),
            "05_study": ((-1.95, -0.55, 1.62), (-4.40, -3.20, 1.05), 32),
            "06_bed":   ((1.95, -0.55, 1.62), (4.30, -3.30, 0.90), 32),
        }
        for _tag, _pos, _aim, _lens in _STOPS:
            if _tag in _ROOM_CAMS:
                _pos, _aim, _lens = _ROOM_CAMS[_tag]
            _tc.location = _pos
            _tc.data.lens = _lens
            look_at(_tc, _V(_aim))
            scene.render.filepath = os.path.join(_out, "tour_" + _tag)
            bpy.ops.render.render(write_still=True)
        print("TOUR OK", len(_STOPS))
        sys.exit(0)

    # ---- 平面图 / 鸟瞰：把"进"与"院"的轴线画清楚 ------------------------
    #  外观四视图看不出纵深（院子被墙挡着），一张正俯视的平面图和一张 45°
    #  鸟瞰，才能证明台门→天井→厢房→正厅→后天井→后堂是连着的。
    if os.environ.get("PLAN", "0") == "1":
        #  **剖切**：平面图里全是屋顶，看不出房间。把 3.3 米以上切掉，
        #  留下来的才是"进"与"院"的平面 —— 这是建筑图里最基本的表达。
        _cutz = float(os.environ.get("CUT_Z", "3.30"))
        for _ob in [o for o in bpy.data.objects if o.type == "MESH"]:
            _bm = bmesh.new()
            _bm.from_mesh(_ob.data)
            _kill = [_v for _v in _bm.verts if _v.co.z > _cutz]
            if _kill:
                bmesh.ops.delete(_bm, geom=_kill, context="VERTS")
                _bm.to_mesh(_ob.data)
                _ob.data.update()
            _bm.free()
        _span = max((_mx - _mn).x, (_mx - _mn).y)
        for _mode, _tag in (("plan", "plan"), ("aerial", "aerial")):
            if _mode == "plan":
                #  宅子是深进制的（17 × 11.4），平面必须用**竖构图**，
                #  否则为了装下纵深，左右会浪费掉一大半画幅。
                scene.render.resolution_x, scene.render.resolution_y = 560, 840
                bpy.ops.object.camera_add(location=(_ctr.x, _ctr.y, _mn.z + _span * 1.6))
                _c = bpy.context.object
                _c.data.type = "ORTHO"
                #  **ortho_scale 是"横向"尺度**：宅子纵深 17 米 > 面宽 11 米，
                #  只按长边给会纵向裁掉一半。要按画面比例换算。
                _ar = scene.render.resolution_x / scene.render.resolution_y
                _sx_, _sy_ = (_mx - _mn).x, (_mx - _mn).y
                _c.data.ortho_scale = max(_sx_, _sy_ * _ar) * 1.34
                print("PLANDBG bbox=(%.2f, %.2f) ar=%.3f ortho=%.2f"
                      % (_sx_, _sy_, _ar, _c.data.ortho_scale))
                _c.rotation_euler = (0.0, 0.0, 0.0)
            else:
                scene.render.resolution_x, scene.render.resolution_y = 900, 620
                _d = _span * 1.15
                bpy.ops.object.camera_add(
                    location=(_ctr.x + _d * 0.62, _ctr.y - _d * 0.72, _mn.z + _d * 0.72))
                _c = bpy.context.object
                _c.data.lens = 45
                look_at(_c, _ctr)
            scene.camera = _c
            scene.render.filepath = os.path.join(_out, "%s_%s" % (ASSET, _tag))
            bpy.ops.render.render(write_still=True)
            bpy.data.objects.remove(_c, do_unlink=True)
        print("PLAN OK", ASSET)
        sys.exit(0)
    # **转台式巡检：一圈 72 帧（每帧 5°）。** 四张静帧能抓大错，抓不到
    # "转过某一段才露馅"的东西（单面片、开口、内部结构）。
    # TT=1 出一段 mp4，TT_N 改帧数。
    _TT = os.environ.get("TT", "0") == "1"
    _N = int(os.environ.get("TT_N", "72"))
    if ASSET == "interior":
        _N = 4                     # 四个机位，一帧一个，不做环绕
    _ANGS = ([360.0 * i / _N for i in range(_N)] if _TT
             else [0.0, 90.0, 180.0, 270.0])
    _ttdir = os.path.join(_out, ASSET + "_tt")
    if _TT:
        os.makedirs(_ttdir, exist_ok=True)
    for _i, _ang in enumerate(_ANGS):
        _a = math.radians(_ang)
        # **取景要装得下整件东西。** 第一版距离 ×3.1、62 mm：伞只拍到一角。
        # 距离按包围球半径 ×4.2、镜头 50 mm、机位抬到 0.55 半径高 —— 3/4 视角。
        if ASSET == "interior":
            #  **屋里不能绕大圈。** 明间只有 3.8 米宽，半径一过 1.9 就穿进隔墙；
            #  这里 1.45 米、眼高 1.55、略微俯视 —— 站在屋子中间转头看。
            #  四个固定机位（不是绕圈）：门内往外、桌前、床边、灶边。
            #  四个机位：进门 / 前堂 / **床（低机位看床腿与踏步）** / 灶间
            _SEATS = [((0.0, 3.30, 1.56), (0.0, -1.2, 1.05)),
                      ((0.0, 2.55, 1.56), (0.0, -1.2, 1.05)),
                      # 入口在长边(+x)：从斜前方退开看整张床（贴太近会被床柱挡）
                      ((2.35, -0.20, 1.62), (4.30, -2.90, 0.85)),
                      ((-2.05, -0.60, 1.56), (-3.4, -2.4, 1.05))]
            _sp, _tp = _SEATS[_i % 4]
            _tgt = _V(_tp)
            bpy.ops.object.camera_add(location=_sp)
        else:
            _d = _rad * 5.0
            _tgt = _ctr
            bpy.ops.object.camera_add(location=(_ctr.x + _d * math.cos(_a),
                                                _ctr.y + _d * math.sin(_a),
                                                _ctr.z + _rad * 0.55))
        _c = bpy.context.object
        _c.data.lens = 20 if ASSET == "interior" else 50
        look_at(_c, _tgt)
        scene.camera = _c
        if _TT:
            scene.render.filepath = os.path.join(_ttdir, "f_%04d" % (_i + 1))
        else:
            scene.render.filepath = os.path.join(_out, "%s_%d" % (ASSET, _i))
        bpy.ops.render.render(write_still=True)
        bpy.data.objects.remove(_c, do_unlink=True)
    print("AUDIT OK", ASSET, "frames=%d" % len(_ANGS))
    sys.exit(0)

frames = DUR.get(SHOT, 288)
# 调试用特写：DBGCAM="x,y,z,tx,ty,tz,lens"，只在设了环境变量时生效
_dbg = os.environ.get("DBGCAM")
if _dbg:
    _v = [float(t) for t in _dbg.split(",")]
    bpy.ops.object.camera_add(location=_v[0:3])
    _c = bpy.context.object
    _c.data.lens = _v[6]
    look_at(_c, _v[3:6])
    scene.camera = _c

_skip = os.environ.get("SKIP")
if _skip:
    for _nm in _skip.split(","):
        for _ob in list(bpy.data.objects):
            if _ob.name.startswith(_nm):
                bpy.data.objects.remove(_ob, do_unlink=True)
                print("SKIPPED", _nm)

if os.environ.get("DUMP_OBJ") == "1":
    import mathutils
    for _ob in sorted(bpy.data.objects, key=lambda o: o.name):
        if _ob.type != "MESH":
            continue
        _bb = [_ob.matrix_world @ mathutils.Vector(c) for c in _ob.bound_box]
        _xs = [p.x for p in _bb]; _ys = [p.y for p in _bb]; _zs = [p.z for p in _bb]
        print("OBJ %-18s x[%+.3f,%+.3f] y[%+.3f,%+.3f] z[%+.4f,%+.4f] %s"
              % (_ob.name, min(_xs), max(_xs), min(_ys), max(_ys), min(_zs), max(_zs),
                 ",".join(m.name if m else "-" for m in _ob.data.materials)))
    sys.exit(0)

if os.environ.get("ASSET_ONLY") == "1":
    # 素材库模式：只要 builders，不要出片。
    # 这一行是 assets/make_asset.py 能 import 本文件的前提 ——
    # 否则一 import 就会 save_as_mainfile + render(animation=True)。
    print("ASSET_ONLY: builders loaded, no shot")
elif QUICK:
    # PREVIEW_FRAMES="1,90,200,380" 可以挑特定的帧看 —— QUICK 默认只给头/中/尾，
    # 而一镜到底每一拍都得单独看，只看头中尾等于没看。
    _pf = os.environ.get("PREVIEW_FRAMES")
    for fr in ([int(x) for x in _pf.split(",")] if _pf else [1, frames // 2, frames]):
        scene.frame_set(fr)
        if CAMDBG:
            _cm = scene.camera.matrix_world
            _cp = _cm.translation
            print("CAMDBG f=%d pos=(%.3f, %.3f, %.3f)" % (fr, _cp.x, _cp.y, _cp.z))
        scene.render.filepath = os.path.join(OUTDIR, "s%s" % SHOT, "preview_%03d" % fr)
        bpy.ops.render.render(write_still=True)
    print("PREVIEW OK", SHOT)
else:
    # FS 可以在中断后从第 N 帧续渲（Blender 按帧号命名，缺的帧会补上）。
    # 全片 1440 帧要跑一个多小时，中途改材质或断电是常态，没有这个开关只能整镜重来。
    _fs = os.environ.get("FS")
    if _fs:
        scene.frame_start = int(_fs)
        print("RESUME from frame", scene.frame_start)
    bpy.ops.wm.save_as_mainfile(filepath=os.path.join(OUTDIR, "s%s.blend" % SHOT))
    bpy.ops.render.render(animation=True)
    print("SHOT DONE", SHOT)
