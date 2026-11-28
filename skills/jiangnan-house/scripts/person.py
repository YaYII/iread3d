"""
1:1 低模古装人形（古装主角 blockout）。纯 bmesh，无外部资产。

游戏角色的做法：分件 + 体块 + 细节层。
  · 四肢是锥台（上臂根粗腕细、大腿粗踝细），不是方盒；
  · 头有五官（眉/眼/鼻/嘴/耳）、发髻与簪；
  · 衣服另做：交领右衽、腰带带尾、衣身竖褶、袖口褶、下摆、裤脚褶。

七头身，默认身高 1.75 m。用于验房间的尺度和上床路径。

用法：
    import person
    mats = person.build(bm, origin=(0, 0, 0), height=1.75)
"""
import math

import bmesh
from mathutils import Matrix, Vector


def build(bm, origin=(0, 0, 0), height=1.75, facing=0.0, names=None):
    """在当前 bmesh 里建一个人，返回 {材质名: 槽位索引}。

    调用方负责把 mats 按顺序挂到 mesh 上（本函数不碰 bpy.data.materials）。
    """
    h = height
    names = names or {}
    N = {
        "skin": names.get("skin", "skin"), "hair": names.get("hair", "hair"),
        "eye": names.get("eye", "eye"), "coat": names.get("coat", "coat"),
        "coat2": names.get("coat2", "coat2"),
        "pants": names.get("pants", "pants"),
        "belt": names.get("belt", "belt"),
    }
    # 材质槽 0..6，由调用方按 N 的顺序建材质
    MI = {"skin": 0, "hair": 1, "eye": 2, "coat": 3, "coat2": 4,
          "pants": 5, "belt": 6}

    def limb(p0, p1, r0, r1, mi, seg=10):
        a, b = Vector(p0), Vector(p1)
        d = b - a
        res = bmesh.ops.create_cone(bm, cap_ends=True, segments=seg,
                                    radius1=r0, radius2=r1, depth=d.length)
        M = Matrix.Translation((a + b) * 0.5) @ d.to_track_quat("Z", "Y").to_matrix().to_4x4()
        bmesh.ops.transform(bm, matrix=M, verts=[v for v in res["verts"]])
        for f in {f for v in res["verts"] for f in v.link_faces}:
            f.material_index = mi

    def ball(c, r, mi, seg=12, ring=8):
        rx, ry, rz = (r, r, r) if isinstance(r, (int, float)) else r
        rows = []
        for i in range(1, ring):
            ph = math.pi * i / ring
            s, z = math.sin(ph), rz * math.cos(ph)
            rows.append([bm.verts.new((c[0] + rx * s * math.cos(2 * math.pi * k / seg),
                                       c[1] + ry * s * math.sin(2 * math.pi * k / seg),
                                       c[2] + z)) for k in range(seg)])
        top = bm.verts.new((c[0], c[1], c[2] + rz))
        bot = bm.verts.new((c[0], c[1], c[2] - rz))
        for k in range(seg):
            for q in ((top, rows[0][(k + 1) % seg], rows[0][k]),
                      (bot, rows[-1][k], rows[-1][(k + 1) % seg])):
                try:
                    f = bm.faces.new(q)
                    f.material_index = mi
                except ValueError:
                    pass
        for i in range(len(rows) - 1):
            for k in range(seg):
                try:
                    f = bm.faces.new((rows[i][k], rows[i][(k + 1) % seg],
                                      rows[i + 1][(k + 1) % seg], rows[i + 1][k]))
                    f.material_index = mi
                except ValueError:
                    pass

    # 头 + 发髻 + 簪
    hz = h * 0.925
    ball((0, 0, hz), (0.090, 0.100, 0.115), MI["skin"], 16, 12)
    ball((0, 0.040, hz + 0.030), (0.092, 0.070, 0.075), MI["hair"], 12, 9)
    ball((0, 0.055, hz + 0.125), (0.048, 0.048, 0.050), MI["hair"], 10, 8)
    limb((-0.075, 0.055, hz + 0.125), (0.075, 0.055, hz + 0.125),
         0.008, 0.008, MI["belt"], 6)
    for sx in (-1, 1):
        ball((sx * 0.091, 0, hz - 0.010), (0.018, 0.024, 0.038), MI["skin"], 8, 6)
    # 五官（正面 -Y）
    for sx in (-1, 1):
        limb((sx * 0.018, -0.097, hz + 0.033), (sx * 0.058, -0.090, hz + 0.030),
             0.006, 0.005, MI["hair"], 5)
        ball((sx * 0.038, -0.096, hz + 0.012), (0.020, 0.007, 0.010), MI["skin"], 8, 6)
        ball((sx * 0.038, -0.102, hz + 0.012), (0.009, 0.004, 0.008), MI["eye"], 8, 6)
    limb((0, -0.098, hz + 0.016), (0, -0.118, hz - 0.028), 0.009, 0.016, MI["skin"], 6)
    ball((0, -0.119, hz - 0.028), (0.015, 0.013, 0.010), MI["skin"], 8, 6)
    limb((-0.028, -0.099, hz - 0.062), (0.028, -0.099, hz - 0.062),
         0.004, 0.004, MI["hair"], 5)
    ball((0, -0.098, hz - 0.072), (0.024, 0.006, 0.008), MI["skin"], 8, 6)
    limb((0, 0, h * 0.815), (0, 0, h * 0.870), 0.040, 0.038, MI["skin"], 8)
    # 躯干 + 交领
    limb((0, 0, h * 0.535), (0, 0, h * 0.765), 0.148, 0.195, MI["coat"], 12)
    limb((-0.19, 0, h * 0.745), (0.19, 0, h * 0.745), 0.070, 0.070, MI["coat"], 8)
    limb((-0.085, -0.142, h * 0.63), (0.085, -0.152, h * 0.78),
         0.045, 0.035, MI["coat2"], 6)
    limb((0.085, -0.150, h * 0.63), (-0.060, -0.156, h * 0.79),
         0.040, 0.030, MI["coat"], 6)
    # 衣褶 + 下摆
    for k in range(6):
        fx = -0.155 + k * 0.062
        limb((fx, -0.150, h * 0.55), (fx + 0.01, -0.147, h * 0.74),
             0.006, 0.005, MI["coat2"], 4)
    for k in range(7):
        fx = -0.18 + k * 0.060
        wob = 0.012 * math.sin(k * 2.1)
        limb((fx, -0.10, h * 0.50), (fx + wob, -0.11, h * 0.40),
             0.028, 0.022, MI["coat"], 5)
    limb((0, 0, h * 0.515), (0, 0, h * 0.555), 0.157, 0.157, MI["belt"], 12)
    limb((0.11, -0.15, h * 0.51), (0.13, -0.16, h * 0.38),
         0.018, 0.014, MI["belt"], 5)
    # 手臂 + 袖褶 + 手
    for sx in (-1, 1):
        sh, el, wr = ((sx * 0.205, 0, h * 0.735), (sx * 0.255, 0, h * 0.565),
                      (sx * 0.280, -0.01, h * 0.395))
        limb(sh, el, 0.064, 0.050, MI["coat"], 10)
        limb(el, wr, 0.050, 0.042, MI["coat2"], 10)
        for k in range(3):
            zz = h * (0.415 + k * 0.014)
            limb((sx * 0.265, -0.045, zz), (sx * 0.295, -0.045, zz),
                 0.005, 0.005, MI["coat"], 5)
        ball((sx * 0.282, -0.012, h * 0.365), (0.036, 0.032, 0.045), MI["skin"], 10, 7)
        limb((sx * 0.310, -0.020, h * 0.360), (sx * 0.330, -0.025, h * 0.335),
             0.010, 0.008, MI["skin"], 5)
        for f in range(3):
            limb((sx * 0.268 + f * 0.012, -0.020, h * 0.335),
                 (sx * 0.268 + f * 0.012, -0.024, h * 0.312),
                 0.006, 0.005, MI["skin"], 4)
    # 腿 + 裤脚褶 + 鞋
    for sx in (-1, 1):
        hp, kn, an = ((sx * 0.095, 0, h * 0.500), (sx * 0.105, 0, h * 0.275),
                      (sx * 0.110, 0, h * 0.055))
        limb(hp, kn, 0.082, 0.060, MI["pants"], 10)
        limb(kn, an, 0.060, 0.042, MI["pants"], 10)
        for k in range(3):
            zz = h * (0.075 + k * 0.018)
            limb((sx * 0.070, -0.045, zz), (sx * 0.150, -0.045, zz),
                 0.005, 0.005, MI["coat2"], 5)
        res = bmesh.ops.create_cube(bm, size=1.0)
        M = Matrix.Translation((origin[0] + sx * 0.110, origin[1] - 0.055, origin[2] + 0.028))
        bmesh.ops.transform(bm, matrix=M @ Matrix.Diagonal((0.115, 0.235, 0.055, 1.0)),
                            verts=[v for v in res["verts"]])
        for f in {f for v in res["verts"] for f in v.link_faces}:
            f.material_index = MI["pants"]
    return N
