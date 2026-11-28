"""
床上用品与架子床（Chinese canopy bed & bedding, bmesh only）。

**布与板的区别只有三条：起伏、垂边、厚度。** 少一条，它就读成一块水泥。
这个模块把这套办法固定下来，任何房子、任何场景都能直接调用。

依赖：只依赖 bmesh / math / mathutils。材质由调用方传入（按索引 mi 指定），
所以可以挂在任何 Blender 工程、任何导出管线上。

    import bedding
    bmesh 里先规划好材质槽，然后把索引传进来：
        bm = bmesh.new()
        bedding.build_bed(bm, origin=(-3.8, -1.5, 0.55), mats=BED_MATS)

BED_MATS 是 dict，键见 build_bed 的注释；每个值是该材质在物体上的槽位索引。
"""
import math
import random

import bmesh


# ------------------------------------------------------------------ 基础 --
def _face(bm, quad, mi):
    try:
        f = bm.faces.new(quad)
        f.material_index = mi
    except ValueError:
        pass          # 重复面/退化面：跳过，不打断构建


def _ellipsoid(bm, c, r, mi, seg=16, ring=10, smooth=True):
    """椭球（枕头、坛子、水缸的底）。r 可以是 (rx, ry, rz)。"""
    cx, cy, cz = c
    rx, ry, rz = (r, r, r) if isinstance(r, (int, float)) else r
    rows = []
    for i in range(1, ring):
        ph = math.pi * i / ring
        s, zz = math.sin(ph), rz * math.cos(ph)
        rows.append([bm.verts.new((cx + rx * s * math.cos(2 * math.pi * k / seg),
                                   cy + ry * s * math.sin(2 * math.pi * k / seg),
                                   cz + zz)) for k in range(seg)])
    for i in range(len(rows) - 1):
        A, B = rows[i], rows[i + 1]
        for k in range(seg):
            _face(bm, (A[k], A[(k + 1) % seg], B[(k + 1) % seg], B[k]), mi)
    top = bm.verts.new((cx, cy, cz + rz))
    bot = bm.verts.new((cx, cy, cz - rz))
    for k in range(seg):
        _face(bm, (top, rows[0][(k + 1) % seg], rows[0][k]), mi)
        _face(bm, (bot, rows[-1][k], rows[-1][(k + 1) % seg]), mi)


def _box(bm, c, size, mi, rot=None):
    """长方体；rot=(rx,ry,rz) 弧度。"""
    from mathutils import Matrix
    cx, cy, cz = c
    sx, sy, sz = (s * 0.5 for s in size)
    pts = [(-sx, -sy, -sz), (sx, -sy, -sz), (sx, sy, -sz), (-sx, sy, -sz),
           (-sx, -sy, sz), (sx, -sy, sz), (sx, sy, sz), (-sx, sy, sz)]
    M = Matrix.Translation((cx, cy, cz))
    if rot:
        M = M @ (Matrix.Rotation(rot[2], 4, "Z")
                 @ Matrix.Rotation(rot[1], 4, "Y")
                 @ Matrix.Rotation(rot[0], 4, "X"))
    vs = [bm.verts.new(M @ __import__("mathutils").Vector(p)) for p in pts]
    for q in ((0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4),
              (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)):
        _face(bm, tuple(vs[i] for i in q), mi)


# ------------------------------------------------------------------ 布料 --
def drape(bm, cx, cy, w, d, z_top, thick, mi, nx=14, ny=12,
          folds=0.010, freq=(9.0, 6.0), sag=0.0, drop=0.0, lift=0.0,
          seed=0, skirt=True):
    """平铺的布：褥单 / 被子 / 被头 / 枕面。

    folds 顶面褶皱幅度(m) | freq 两组正弦频率 | sag 中心塌陷 |
    drop 四边下垂 | lift 中心微鼓 | thick 布厚
    """
    rnd = random.Random(seed)
    ph = rnd.uniform(0.0, 6.28)
    top, bot = [], []
    for j in range(ny + 1):
        tr, br = [], []
        for i in range(nx + 1):
            u, v = i / nx, j / ny
            ed = min(u, 1 - u, v, 1 - v)
            z = (z_top
                 + folds * math.sin(u * freq[0] + ph) * math.sin(v * freq[1])
                 + folds * 0.45 * math.sin(u * freq[0] * 2.3 + v * 1.7)
                 - sag * max(0.0, 0.28 - ed) * 3.2
                 + lift * max(0.0, 0.08 - ed) * 8.0)
            if drop > 0.0:
                z -= drop * max(0.0, 0.06 - ed) / 0.06
            x = cx - w * 0.5 + w * u
            y = cy - d * 0.5 + d * v
            tr.append(bm.verts.new((x, y, z)))
            br.append(bm.verts.new((x, y, z - thick)))
        top.append(tr)
        bot.append(br)
    for j in range(ny):
        for i in range(nx):
            _face(bm, (top[j][i], top[j][i + 1], top[j + 1][i + 1],
                       top[j + 1][i]), mi)
            _face(bm, (bot[j + 1][i], bot[j + 1][i + 1], bot[j][i + 1],
                       bot[j][i]), mi)
    if skirt:
        for edge in (0, ny):
            for i in range(nx):
                q = ((top[edge][i], top[edge][i + 1],
                      bot[edge][i + 1], bot[edge][i]) if edge == 0 else
                     (top[edge][i + 1], top[edge][i],
                      bot[edge][i], bot[edge][i + 1]))
                _face(bm, q, mi)
        for edge in (0, nx):
            for j in range(ny):
                q = ((top[j][edge], top[j + 1][edge],
                      bot[j + 1][edge], bot[j][edge]) if edge == 0 else
                     (top[j + 1][edge], top[j][edge],
                      bot[j][edge], bot[j + 1][edge]))
                _face(bm, q, mi)


def curtain(bm, x, y, ux, uy, length, z_top, z_bot, mi,
            ncol=13, nrow=4, wob=0.030):
    """垂幔（帐子）。沿 (ux,uy) 铺 ncol 列、纵向 nrow 行，横向起竖褶。"""
    prev = None
    for c in range(ncol + 1):
        t = c / ncol
        col = []
        for r in range(nrow + 1):
            v = r / nrow
            off = wob * math.sin(c * 1.55) * (0.25 + 0.75 * v)
            col.append(bm.verts.new((x + ux * length * t - off * uy,
                                     y + uy * length * t + off * ux,
                                     z_top - (z_top - z_bot) * v)))
        if prev is not None:
            for r in range(nrow):
                _face(bm, (prev[r], col[r], col[r + 1], prev[r + 1]), mi)
        prev = col


def pillow(bm, cx, cy, z_face, w=0.70, d=0.35, h=0.17, mi=0, dent=True):
    """枕头：**压扁的椭球 + 底面压平 + 一道压痕**。方盒子怎么调都不像枕头。"""
    import bmesh as _bm
    n0 = len(bm.verts)
    _ellipsoid(bm, (cx, cy, z_face + h * 0.46), (w * 0.5, d * 0.5, h * 0.5),
               mi, seg=18, ring=12)
    for v in bm.verts[n0:]:
        if v.co.z < z_face:          # 挨着床的那一面必须是平的
            v.co.z = z_face
    if dent:
        _box(bm, (cx, cy, z_face + h * 0.92), (w * 0.52, d * 0.30, 0.012), mi)


# -------------------------------------------------------------- 架子床 --
def build_bed(bm, origin, mats, w=1.50, d=2.20, h=2.35,
              seat=0.70, railing=True, net=False, bedding=True):
    """四柱架子床 + 床屉 + 三面围栏 + 楣板 + 被褥 +（可选）帐子。

    mats 需要的键（值是该材质在本物体上的槽位）：
        wood   床架、柱、楣板、围栏
        mat    床屉的席（棕屉/藤席）
        sheet  褥单、枕头、被头布里
        quilt  被子
        gauze  帐子（半透明纱）
    origin = (床中心 x, 床中心 y, 床屉顶面 z)

    依据：明清架子床"四角立柱、床顶承尘、顶周装楣板与倒挂牙子、
    两侧和后面装围栏、南方床屉用棕绳加藤席"。
    """
    cx, cy, z = origin
    M = lambda k: mats.get(k, 0)
    bw, bd = w, d
    bz = z
    # **床面离地 70 厘米。** 农村的实用尺寸：床下空着，防蛇鼠、防地气；
    #  上床靠前面**两级**踏步（70 厘米一级上不去）。
    leg_h = seat - 0.16 - 0.13
    for sx in (-1, 1):
        for sy in (-1, 1):
            _box(bm, (cx + sx * (bw * 0.5 - 0.13), cy + sy * (bd * 0.5 - 0.13),
                      bz - seat + leg_h * 0.5), (0.12, 0.12, leg_h), M("wood"))
    for sy in (-1, 1):
        _box(bm, (cx, cy + sy * (bd * 0.5 - 0.06), bz - 0.26),
             (bw - 0.10, 0.05, 0.13), M("wood"))
    for sx in (-1, 1):
        _box(bm, (cx + sx * (bw * 0.5 - 0.06), cy, bz - 0.26),
             (0.05, bd - 0.10, 0.13), M("wood"))
    # **床前脚踏是一条脚凳（踏凳），不是楼梯台阶。**
    #  一条沿床长边（2.2 米）的独木长凳：凳面 + 束腰 + 牙条 + 四条腿，
    #  高约 0.38（床面 0.70，一步跨上去）。只有一级。
    tx = cx + bw * 0.5 + 0.40
    tz = bz - seat + 0.38                      # 凳面高 0.38
    _box(bm, (tx, cy, tz), (0.46, bd, 0.06), M("wood"))        # 凳面
    _box(bm, (tx, cy, tz - 0.055), (0.42, bd - 0.06, 0.05), M("wood"))  # 束腰
    _box(bm, (tx, cy, tz - 0.10), (0.44, bd - 0.10, 0.04), M("wood"))   # 牙条
    for yy in (-bd * 0.42, bd * 0.42):         # 四条腿
        for xx in (-0.15, 0.15):
            _box(bm, (tx + xx, cy + yy, tz * 0.5),
                 (0.09, 0.09, tz - 0.09), M("wood"))
    # 大边 + 棕屉 + 席
    _box(bm, (cx, cy, bz - 0.11), (bw, bd, 0.16), M("wood"))
    _box(bm, (cx, cy, bz - 0.015), (bw - 0.14, bd - 0.14, 0.035), M("mat"))
    # 四角立柱
    for sx in (-1, 1):
        for sy in (-1, 1):
            _box(bm, (cx + sx * (bw * 0.5 - 0.06), cy + sy * (bd * 0.5 - 0.06),
                      bz + (h - seat) * 0.5), (0.09, 0.09, h - seat), M("wood"))
    # 床顶（承尘）+ 四面楣板
    _box(bm, (cx, cy, bz + (h - seat) + 0.03), (bw + 0.16, bd + 0.16, 0.07),
         M("wood"))
    for sy in (-1, 1):
        _box(bm, (cx, cy + sy * (bd * 0.5 + 0.04), bz + (h - seat) - 0.20),
             (bw + 0.16, 0.05, 0.32), M("wood"))
    for sx in (-1, 1):
        _box(bm, (cx + sx * (bw * 0.5 + 0.04), cy, bz + (h - seat) - 0.20),
             (0.05, bd + 0.16, 0.32), M("wood"))
    # 三面围栏 = **两条短边（床头 + 床尾）+ 靠墙的长边(-x)**；
    #  另一条长边(+x)敞开 —— 人从那里上床，脚踏就贴着那条边。
    if railing:
        rx = cx - bw * 0.5 + 0.10                  # 靠墙长边
        for k in range(9):
            _box(bm, (rx, cy - bd * 0.42 + k * (bd * 0.84 / 8), bz + 0.42),
                 (0.035, 0.04, 0.66), M("wood"))
        for zz in (0.12, 0.74):
            _box(bm, (rx, cy, bz + zz), (0.05, bd - 0.14, 0.06), M("wood"))
        for sy in (-1, 1):                         # 床头、床尾两条短边
            ry = cy + sy * (bd * 0.5 - 0.10)
            for k in range(7):
                _box(bm, (cx - bw * 0.42 + k * (bw * 0.84 / 6), ry, bz + 0.42),
                     (0.04, 0.035, 0.66), M("wood"))
            for zz in (0.12, 0.74):
                _box(bm, (cx, ry, bz + zz), (bw - 0.14, 0.05, 0.06), M("wood"))
    # 被褥
    if bedding:
        drape(bm, cx, cy + 0.04, bw - 0.06, bd - 0.20, bz + 0.055, 0.016,
              M("sheet"), nx=16, ny=14, folds=0.006, freq=(7.0, 5.0),
              sag=0.004, drop=0.075, seed=3)
        drape(bm, cx, cy - 0.40, w * 0.80, 0.96, bz + 0.13, 0.155,
              M("quilt"), nx=14, ny=11, folds=0.026, freq=(9.5, 6.0),
              sag=0.030, drop=0.085, lift=0.012, seed=7)
        drape(bm, cx, cy + 0.10, w * 0.79, 0.24, bz + 0.145, 0.075,
              M("sheet"), nx=12, ny=4, folds=0.012, freq=(11.0, 3.0),
              sag=0.008, drop=0.02, lift=0.018, seed=11)
        pillow(bm, cx, cy + 0.55, bz + 0.10, mi=M("sheet"))
    # 帐子
    if net:
        #  **帐在白天是拢起来的**：只挂后幅与两边的后半段，前头留空——
        #  整面垂下来就是一堵纱墙，从任何角度看都只剩纱。
        zt, zb = bz + (h - seat) - 0.11, bz + 0.14
        for sx in (-1, 1):
            curtain(bm, cx + sx * (bw * 0.5 + 0.01), cy - bd * 0.5, 0.0, 1.0,
                    bd * 0.55, zt, zb, M("gauze"), wob=0.028)
        curtain(bm, cx - bw * 0.5, cy + bd * 0.5 + 0.01, 1.0, 0.0, bw,
                zt, zb, M("gauze"), wob=0.026)
        # 拢帐的带子（两根，系在床柱上）
        for sx in (-1, 1):
            _box(bm, (cx + sx * (bw * 0.5 + 0.02), cy - bd * 0.02,
                      bz + 0.95), (0.05, 0.10, 0.16), M("sheet"))
