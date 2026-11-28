# -*- coding: utf-8 -*-
"""写实外观层。

上一版是"水墨剪影"：所有物件一个近黑色反照率，光是平的，靠形状说话。
这一版要的是实体：木有木纹、竹有竹节、纸有纸纤维、泥有碎石和积水，
光从一个具体方向来，投影落在具体的地面上。

全部程序化 —— 木纹、竹节、纸纤维、泥地颗粒都由节点噪声算，不引入任何贴图文件。
几何是源码，材质也是源码，两者一样可复现。
"""
import bpy
import math
from mathutils import Vector

scene = bpy.context.scene


def srgb(hexstr, alpha=None):
    h = hexstr.lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4))
    lin = [(c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4) for c in (r, g, b)]
    return (lin[0], lin[1], lin[2], 1.0 if alpha is None else alpha)


# =====================================================================
#  节点小工具
# =====================================================================

def _new(name):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    nt = m.node_tree
    bsdf = None
    for n in nt.nodes:
        if n.type == "BSDF_PRINCIPLED":
            bsdf = n
    return m, nt, bsdf


def _coord(nt, scale=(1.0, 1.0, 1.0), rot=(0.0, 0.0, 0.0)):
    """物体坐标 → 映射。木纹沿一根轴拉长，全靠这里的非等比缩放。"""
    tc = nt.nodes.new("ShaderNodeTexCoord")
    mp = nt.nodes.new("ShaderNodeMapping")
    mp.inputs["Scale"].default_value = scale
    mp.inputs["Rotation"].default_value = rot
    nt.links.new(tc.outputs["Object"], mp.inputs["Vector"])
    return mp.outputs["Vector"], tc.outputs["Object"]


def _noise(nt, vec, scale=6.0, detail=8.0, rough=0.55, distortion=0.0):
    n = nt.nodes.new("ShaderNodeTexNoise")
    n.inputs["Scale"].default_value = scale
    n.inputs["Detail"].default_value = detail
    n.inputs["Roughness"].default_value = rough
    if "Distortion" in n.inputs:
        n.inputs["Distortion"].default_value = distortion
    nt.links.new(vec, n.inputs["Vector"])
    return n


def _wave(nt, vec, scale=8.0, distortion=2.0, detail=2.0, kind="BANDS", direction="X"):
    w = nt.nodes.new("ShaderNodeTexWave")
    w.wave_type = kind
    try:
        w.bands_direction = direction
    except Exception:
        pass
    w.inputs["Scale"].default_value = scale
    w.inputs["Distortion"].default_value = distortion
    w.inputs["Detail"].default_value = detail
    nt.links.new(vec, w.inputs["Vector"])
    return w


def _lin(col):
    """接受 "#RRGGBB"，也接受已经算好的线性 4 元组。"""
    return srgb(col) if isinstance(col, str) else tuple(col)


def _tone(base, k, sat=1.0):
    """把 base 调成同族色：亮度乘 k，饱和度绕亮度轴乘 sat。

    皮肤材质之前最大的坑就在这：`skin(base=...)` 收了 base，却只用它设
    viewport 的 diffuse_color，ColorRamp 里是**写死**的三个十六进制 ——
    于是 skin_lip(#8C4A3A) 和 skin_body(#9A7059) 渲染出来一模一样，
    嘴唇永远上不了色。参数被静默忽略，和 emit 那次是同一类错。
    """
    r, g, b, _a = srgb(base)
    l = 0.2126 * r + 0.7152 * g + 0.0722 * b
    return (max(0.0, (l + (r - l) * sat) * k),
            max(0.0, (l + (g - l) * sat) * k),
            max(0.0, (l + (b - l) * sat) * k), 1.0)


def _ramp(nt, fac, stops):
    """stops: [(pos, hexcolor 或线性色), ...] —— 颜色变化一律走 ColorRamp"""
    r = nt.nodes.new("ShaderNodeValToRGB")
    ramp = r.color_ramp
    while len(ramp.elements) > 1:
        ramp.elements.remove(ramp.elements[-1])
    ramp.elements[0].position = stops[0][0]
    ramp.elements[0].color = _lin(stops[0][1])
    for pos, col in stops[1:]:
        e = ramp.elements.new(pos)
        e.color = _lin(col)
    nt.links.new(fac, r.inputs["Fac"])
    return r.outputs["Color"]


def _bump(nt, height, strength=0.3, dist=0.02):
    b = nt.nodes.new("ShaderNodeBump")
    b.inputs["Strength"].default_value = strength
    b.inputs["Distance"].default_value = dist
    nt.links.new(height, b.inputs["Height"])
    return b.outputs["Normal"]


def _set(bsdf, **kw):
    """按名字尽力赋值 —— 不同版本 socket 名会变，写死会炸"""
    alias = {"base": ("Base Color",), "rough": ("Roughness",), "metal": ("Metallic",),
             "ior": ("IOR",), "spec": ("Specular IOR Level", "Specular"),
             "sheen": ("Sheen Weight", "Sheen"), "sheen_rough": ("Sheen Roughness",),
             "sss": ("Subsurface Weight", "Subsurface"),
             "sss_radius": ("Subsurface Radius",), "sss_scale": ("Subsurface Scale",),
             "trans": ("Transmission Weight", "Transmission"),
             "emit": ("Emission Color", "Emission"), "emit_s": ("Emission Strength",),
             "aniso": ("Anisotropic",), "coat": ("Coat Weight", "Clearcoat")}
    for k, v in kw.items():
        for name in alias.get(k, (k,)):
            if name in bsdf.inputs:
                try:
                    bsdf.inputs[name].default_value = v
                    break
                except Exception:
                    pass


# =====================================================================
#  风化层
# =====================================================================
#
# 纯程序化材质最容易犯的错：做出来"干净"。
# 干净的东西看着像塑料，因为现实里没有一样东西是干净的 ——
# 木头吸了潮、竹子在节上积灰、布料下摆溅了泥、石头缝里发黑。
#
# 这一层只做两件事，但这两件事决定了"实体感"：
#   1) AO 缝隙压暗：Cycles 的 AO 节点是真的打射线，算的就是"这一小块
#      接收到的天光被挡掉多少"。棱、缝、贴地处自然变暗，物体才"坐"在地上，
#      而不是浮在地上。
#   2) 贴地泥污：按世界坐标的高度从地面往上衰减。泥点是从下往上溅的，
#      这一条几乎不用调参就一定对。

def _weather(nt, col, ao_amt=0.55, ao_dist=0.35, dirt=0.55,
             dirt_col="#2E2A25", top=1.0, bottom=0.0):
    """把一个颜色输出接上风化和污渍，返回新的颜色输出。"""
    prev = col

    if ao_amt > 0:
        aon = nt.nodes.new("ShaderNodeAmbientOcclusion")
        aon.inputs["Distance"].default_value = ao_dist
        aon.only_local = True
        aon.samples = 8
        inv = nt.nodes.new("ShaderNodeMath")
        inv.operation = "MULTIPLY"
        inv.inputs[1].default_value = ao_amt
        # AO 输出 1 = 完全敞开，0 = 完全遮挡。要的是"遮挡处变暗"，所以取 1-AO
        sub = nt.nodes.new("ShaderNodeMath")
        sub.operation = "SUBTRACT"
        sub.inputs[0].default_value = 1.0
        nt.links.new(aon.outputs["AO"], sub.inputs[1])
        nt.links.new(sub.outputs[0], inv.inputs[0])
        mx = nt.nodes.new("ShaderNodeMixRGB")
        mx.blend_type = "MIX"
        mx.inputs[2].default_value = srgb(dirt_col)
        nt.links.new(inv.outputs[0], mx.inputs["Fac"])
        nt.links.new(prev, mx.inputs[1])
        prev = mx.outputs[0]

    if dirt > 0:
        geo = nt.nodes.new("ShaderNodeNewGeometry")
        sep = nt.nodes.new("ShaderNodeSeparateXYZ")
        nt.links.new(geo.outputs["Position"], sep.inputs["Vector"])
        mr = nt.nodes.new("ShaderNodeMapRange")
        mr.inputs["From Min"].default_value = bottom
        mr.inputs["From Max"].default_value = top
        mr.inputs["To Min"].default_value = dirt
        mr.inputs["To Max"].default_value = 0.0
        mr.clamp = True
        nt.links.new(sep.outputs["Z"], mr.inputs["Value"])
        # 只有贴地那一段脏，且要有点噪声打断，否则是一条水平渐变带
        nz = _noise(nt, geo.outputs["Position"], scale=2.6, detail=5.0, rough=0.6)
        brk = nt.nodes.new("ShaderNodeMath")
        brk.operation = "MULTIPLY"
        nt.links.new(mr.outputs["Result"], brk.inputs[0])
        nt.links.new(nz.outputs["Fac"], brk.inputs[1])
        gain = nt.nodes.new("ShaderNodeMath")
        gain.operation = "MULTIPLY"
        gain.inputs[1].default_value = 1.6
        nt.links.new(brk.outputs[0], gain.inputs[0])
        mx = nt.nodes.new("ShaderNodeMixRGB")
        mx.blend_type = "MIX"
        mx.inputs[2].default_value = srgb(dirt_col)
        nt.links.new(gain.outputs[0], mx.inputs["Fac"])
        nt.links.new(prev, mx.inputs[1])
        prev = mx.outputs[0]

    return prev


# =====================================================================
#  材质库
# =====================================================================

def wood(name="wood_old", dark="#3A2E23", light="#6A543C",
         rough=0.62, grain=12.0, bump=0.35, wet=0.0,
         weather=True, dirt_top=0.9, scale=2.2):
    """老木：木纹沿一根轴拉长，纹里夹着深浅，粗糙度跟着纹走。

    三层：
      · 低频色块  —— 板材之间的干湿差、向阳/背阴差。远看就靠这一层，
                      否则一根梁是"一块色"。
      · 中频纹理  —— 木纹本体，被 Mapping 的非等比缩放拉成顺纹长条。
      · 高频细纹  —— 木纤维，接光才看得见，负责它是不是"木头"而不是"涂装"。
    wet>0 时压暗并降低粗糙度 —— 淋了雨的木头发暗发亮，这是雨戏最关键的一笔。
    scale 是木纹本体的基准频率（每米几组纹理）。桌面这种近距离平面要把它调高，
    不然 2.2 的默认值在 1.8 m 的桌面上就是三道 25 cm 宽的"色带"，像贴图被放大。
    """
    m, nt, b = _new(name)
    vec, _ = _coord(nt, scale=(1.0, grain, grain))
    # distortion 1.6 会让木纹卷成一团团"树瘤"，一条船壳就成了贴了影木皮。
    # 直纹才是板材：0.85 只让纹理轻微起伏。
    n1 = _noise(nt, vec, scale=scale, detail=10.0, rough=0.62, distortion=0.85)
    col = _ramp(nt, n1.outputs["Fac"], [(0.34, light), (0.62, dark), (0.80, light)])

    # 低频色块：改成用世界坐标，避免同一块木头换个位置就换了颜色
    geo = nt.nodes.new("ShaderNodeNewGeometry")
    lump = _noise(nt, geo.outputs["Position"], scale=0.55, detail=4.0, rough=0.5)
    lump_col = _ramp(nt, lump.outputs["Fac"], [(0.35, "#FFFFFF"), (0.70, "#9A9186")])
    tone = nt.nodes.new("ShaderNodeMixRGB")
    tone.blend_type = "MULTIPLY"
    tone.inputs["Fac"].default_value = 0.55
    nt.links.new(col, tone.inputs[1])
    nt.links.new(lump_col, tone.inputs[2])

    fine = _noise(nt, vec, scale=scale * 11.0, detail=6.0, rough=0.7)
    rough_col = _ramp(nt, fine.outputs["Fac"],
                      [(0.30, "#5A5A5A"), (0.75, "#8E8E8E")])
    # 湿木头要把细纹抹平一半：水填进木纹的沟里，表面反而更平。
    # 不这么做，逐像素法线 + 低粗糙度会在十几米外变成一片闪光砂纸。
    bn = bump * (0.45 if wet > 0 else 1.0)
    nrm = _bump(nt, fine.outputs["Fac"], bn, 0.01)
    nrm2 = _bump(nt, n1.outputs["Fac"], bump * 0.8, 0.03)
    # 两级法线串联：Bump.001 算中频起伏，Bump 在它的结果上再叠高频纤维
    nt.links.new(nrm2, nt.nodes["Bump"].inputs["Normal"])

    base = tone.outputs[0]
    if weather:
        base = _weather(nt, base, ao_amt=0.5, ao_dist=0.4, dirt=0.55,
                        dirt_col="#242019", top=max(0.35, dirt_top))

    nt.links.new(base, b.inputs["Base Color"])
    nt.links.new(rough_col, b.inputs["Roughness"])
    nt.links.new(nrm, b.inputs["Normal"])
    _set(b, metal=0.0, spec=0.34)
    m.diffuse_color = srgb(dark)
    if wet > 0:
        # 湿层不能把粗糙度整根换成常数。原来这里是 remove 掉分辨率链接、给一个
        # 固定值 —— 后果是木纹的干湿差（本来由 rough_col 逐像素给）全没了，
        # 一条船成了一块均匀反光的橙褐色塑料。正确做法是在逐像素粗糙度上乘一个系数。
        rmul = nt.nodes.new("ShaderNodeMath")
        rmul.operation = "MULTIPLY"
        rmul.inputs[1].default_value = max(0.42, 1.0 - wet * 0.34)
        nt.links.new(rough_col, rmul.inputs[0])
        nt.links.new(rmul.outputs[0], b.inputs["Roughness"])
        _set(b, spec=0.44)
    return m


def _mul(nt, a, b, fac=1.0, blend="MULTIPLY"):
    """颜色相乘 —— 做"污渍/节环/纤维"比直接给 Base Color 省事，
    因为它只压暗不改色相，叠几层也不会发灰。"""
    mx = nt.nodes.new("ShaderNodeMixRGB")
    mx.blend_type = blend
    mx.inputs["Fac"].default_value = fac
    nt.links.new(a, mx.inputs[1])
    nt.links.new(b, mx.inputs[2])
    return mx.outputs[0]


def bamboo(name="bamboo", body="#A88B52", node_col="#4A3A22", rough=0.45,
           internode=0.33, fiber=45.0, weather=True, dirt_top=1.2,
           patch=0.42, patch_scale=0.62, spec=0.30):
    """竹：竖向纤维 + 横向节 + 大块深浅（老篾与新篾）。

    之前用 Wave 做节的思路不对，记一下为什么：
      Wave 是正弦，"一道窄暗环"要靠在 0.80–0.95 那段极窄区间里取样，
      于是整根竿上到处是明暗条纹 —— 看起来像"压了横纹的木板"，不像竹。
      节必须是一道**确定的**环：Z 除以节距取小数部分，落进 0–0.05 就是节，
      这样每根竿的节距都准，而且能保证节上方有一圈浅色的箍（竹节本来的样子）。

    2026-11-25 补 `patch`：船篷 26 片削得一样黄、一样亮，远看是一排黄铜条。
    真实的篾席每片颜色都不一样（新篾偏青黄、老篾偏褐、靠近灶烟的更黑），
    而且是**成片**地不一样 —— 所以用低频噪声（scale 0.62，波长 ~1.6 m）
    压出几块深浅，比逐片随机更像"用旧了的席子"。
    同时把 spec 从 0.5 降到 0.30：竹不上漆，没有那么大一块镜面高光。
    """
    m, nt, b = _new(name)
    # 竖向纤维：把噪声在 Z 上压扁，横向保持细密 —— 这样法线在四个面上都成立
    vfib, _ = _coord(nt, scale=(fiber, fiber, 1.1))
    fib = _noise(nt, vfib, scale=1.0, detail=8.0, rough=0.72)
    fib_col = _ramp(nt, fib.outputs["Fac"],
                    [(0.30, "#7E6A3E"), (0.52, "#FFFFFF"), (0.74, "#D6C287")])

    # 节：Z → ×(1/节距) → 取小数 → 窄带
    tc = nt.nodes.new("ShaderNodeTexCoord")
    sep = nt.nodes.new("ShaderNodeSeparateXYZ")
    nt.links.new(tc.outputs["Object"], sep.inputs["Vector"])
    mul = nt.nodes.new("ShaderNodeMath")
    mul.operation = "MULTIPLY"
    mul.inputs[1].default_value = 1.0 / internode
    nt.links.new(sep.outputs["Z"], mul.inputs[0])
    fr = nt.nodes.new("ShaderNodeMath")
    fr.operation = "FRACT"
    nt.links.new(mul.outputs[0], fr.inputs[0])
    nod_col = _ramp(nt, fr.outputs[0],
                    [(0.00, "#3E3018"), (0.030, node_col),
                     (0.048, "#8A7440"), (0.075, "#FFFFFF")])

    n_fib = _bump(nt, fib.outputs["Fac"], 0.30, 0.004)
    n_nod = _bump(nt, fr.outputs[0], 0.28, 0.012)
    nt.links.new(n_nod, nt.nodes["Bump"].inputs["Normal"])
    nt.links.new(n_fib, b.inputs["Normal"])

    c = _mul(nt, _const(nt, body), fib_col, 0.8)
    c = _mul(nt, c, nod_col, 1.0)
    if weather:
        c = _weather(nt, c, ao_amt=0.45, ao_dist=0.3, dirt=0.45,
                     dirt_col="#2A2418", top=max(0.4, dirt_top))
    if patch > 0.0:
        # 成片的深浅：老篾偏褐、新篾偏黄，交界处不锐利
        pv = _coord(nt, scale=(patch_scale, patch_scale, patch_scale))[0]
        pn = _noise(nt, pv, scale=1.0, detail=3.0, rough=0.5)
        pt = _ramp(nt, pn.outputs["Fac"],
                   [(0.30, "#6E5A38"), (0.52, "#FFFFFF"), (0.76, "#C8B27C")])
        c = _mul(nt, c, pt, patch)
    nt.links.new(c, b.inputs["Base Color"])
    _set(b, rough=rough, spec=spec)
    m.diffuse_color = srgb(body)
    return m


def _const(nt, hexcol):
    """一个常数色节点（方便接 _mul 的输入）"""
    rgb = nt.nodes.new("ShaderNodeRGB")
    rgb.outputs[0].default_value = srgb(hexcol)
    return rgb.outputs[0]


def oiled_paper(name="oilpaper", base="#2C4457", edge="#3E5C72", rough=0.72,
                fiber=170.0, trans=0.05, weather=True, translucency=0.34,
                trans_tint="#CBD8DF", backlight=0.0):
    """油纸：靛青染色，纤维细密，且**真的透光**。

    油纸最要紧的从来不是纤维，是两件事：
      ① 油斑 —— 刷桐油时厚薄不匀，对着光看是一片片深浅不同的半透明区域；
      ② 透光 —— 这是"纸"和"布/塑料"的分水岭。
    ② 尤其坑：Principled 的 Subsurface 在 EEVEE 里只是漫反射的近似，
    它不会让背后透过来的光把纸面照亮，所以伞面永远是一块塑料板。
    真正的做法是混一个 Translucent BSDF —— 它的定义就是"光穿过去、
    从背面散出来"，正是薄纸的物理模型。混 0.3 左右，伞下立刻亮起来，
    纸的厚度感也从"表皮"变成"一张有正反面的东西"。
    """
    m, nt, b = _new(name)
    vec, _ = _coord(nt, scale=(1.0, 1.0, 1.0))
    fib = _noise(nt, vec, scale=fiber, detail=5.0, rough=0.72)
    blot = _noise(nt, vec, scale=3.4, detail=7.0, rough=0.6, distortion=0.4)
    streak = _noise(nt, vec, scale=26.0, detail=6.0, rough=0.68,
                    distortion=1.1)          # 刷桐油留下的放射状流痕
    col = _ramp(nt, blot.outputs["Fac"], [(0.35, edge), (0.62, base), (0.85, "#1F2C33")])
    scol = _ramp(nt, streak.outputs["Fac"],
                 [(0.32, "#FFFFFF"), (0.70, _grey(0.88)), (0.88, "#FFFFFF")])
    # 0.55 那一档在背光下会把 26 尺度的流痕读成一串"LED 亮点"：
    # 从伞下往上看，伞面上一圈圈珠链 —— s7 的中段是伞的特写，这串灯太扎眼。
    # 流痕本来只是刷桐油留下的淡淡疏密，0.22 才回到"纸"的读法。
    c = _mul(nt, col, scol, 0.22)
    nrm = _bump(nt, fib.outputs["Fac"], 0.30, 0.002)
    # 透光也跟着油斑走：厚的地方不透，薄的地方透
    tr = nt.nodes.new("ShaderNodeMapRange")
    nt.links.new(blot.outputs["Fac"], tr.inputs["Value"])
    tr.inputs["To Min"].default_value = trans * 0.45
    tr.inputs["To Max"].default_value = trans * 1.55
    nt.links.new(tr.outputs["Result"], b.inputs["Transmission Weight"])
    if weather:
        c = _weather(nt, c, ao_amt=0.35, ao_dist=0.3, dirt=0.18,
                     dirt_col="#12202C", top=2.2)
    nt.links.new(c, b.inputs["Base Color"])
    nt.links.new(nrm, b.inputs["Normal"])
    _set(b, rough=rough, ior=1.42, spec=0.10, sss=0.26,
         sss_radius=(1.0, 0.86, 0.66), sss_scale=0.014)
    m.diffuse_color = srgb(base)

    # ---- 透光层：光穿过去，从背面散出来 ----
    # **透光的颜色必须比纸本身亮得多。** 这是 s7 里三柄伞变成三块黑铁皮的真正原因：
    # Translucent BSDF 的颜色是"透过去的光被染成什么色"，把深靛蓝直接接上去，
    # 等于告诉渲染器"透过来的光也被染成深靛蓝"—— 背后哪怕是一片亮天，
    # 出来还是黑的。薄纸的物理事实相反：纤维散射，透过的光**变浅、变暖、
    # 趋于白**。所以这里把同一张油斑贴图先混向 `trans_tint`，再去透光。
    if translucency > 0.0:
        tt = nt.nodes.new("ShaderNodeMixRGB")
        tt.blend_type = "MIX"
        tt.inputs["Fac"].default_value = 0.62
        nt.links.new(c, tt.inputs[1])
        tt.inputs[2].default_value = srgb(trans_tint)
        tl = nt.nodes.new("ShaderNodeBsdfTranslucent")
        nt.links.new(tt.outputs[0], tl.inputs["Color"])
        mix = nt.nodes.new("ShaderNodeMixShader")
        mix.inputs["Fac"].default_value = translucency
        nt.links.new(b.outputs[0], mix.inputs[1])
        nt.links.new(tl.outputs[0], mix.inputs[2])
        surf = mix.outputs[0]
    else:
        surf = b.outputs[0]

    # ---- 背面透光：只给"纸后面没有光"的那一侧补一点 ----
    # Translucent BSDF 在 EEVEE 里拿不到世界光（天空）。于是伞下仰视时，
    # 伞面是一整块纯黑：三柄油纸伞变成三块黑铁皮 —— 这正是 s7 里最显眼的
    # 一处假。物理上伞下看到的纸，是"天光穿过纸再散出来"，所以这里直接
    # 用一个 Emission 顶替，但**只在背面**（Geometry→Backfacing）：
    # 从伞外看还是那张染了靛青的油纸，不会自己发光。
    # 强度还要跟油斑走：纸厚的地方透得少，薄的地方透得多。
    out = None
    for n in nt.nodes:
        if n.type == "OUTPUT_MATERIAL":
            out = n
    if backlight > 0.0:
        # **不能直接拿 `blot` 驱动。** 它是 detail=7 的油斑，最高频次比伞面
        # 本身的尺度还密 —— 拿它当 Emission 的强度，伞下仰视时那张纸就变成
        # 一串串小亮点，沿每根竹骨排成"LED 灯珠"。s7 中段是伞的特写，
        # 二十几根骨上各十几颗灯，一眼就露。
        # 透光该跟着"纸的厚薄"走，那是低频的事：另取一张 detail=2 的同尺度噪声。
        blot_s = _noise(nt, vec, scale=2.6, detail=2.0, rough=0.5)
        geo = nt.nodes.new("ShaderNodeNewGeometry")
        amt = nt.nodes.new("ShaderNodeMapRange")
        nt.links.new(blot_s.outputs["Fac"], amt.inputs["Value"])
        amt.inputs["To Min"].default_value = backlight * 0.55
        amt.inputs["To Max"].default_value = backlight * 1.25
        gate = nt.nodes.new("ShaderNodeMath")
        gate.operation = "MULTIPLY"
        nt.links.new(geo.outputs["Backfacing"], gate.inputs[0])
        nt.links.new(amt.outputs["Result"], gate.inputs[1])
        em = nt.nodes.new("ShaderNodeEmission")
        em.inputs["Color"].default_value = srgb(trans_tint)
        nt.links.new(gate.outputs[0], em.inputs["Strength"])
        mix2 = nt.nodes.new("ShaderNodeMixShader")
        nt.links.new(surf, mix2.inputs[1])
        nt.links.new(em.outputs[0], mix2.inputs[2])
        nt.links.new(gate.outputs[0], mix2.inputs["Fac"])
        surf = mix2.outputs[0]
    if out is not None:
        nt.links.new(surf, out.inputs["Surface"])
    return m


def cloth(name="cloth", base="#2A2F35", weave="#343B42", rough=0.86,
          weave_scale=190.0, sheen=0.35, weather=True, dirt=0.65, dirt_top=0.75):
    """麻：两组交叉的细纹做凹凸，加 sheen，再压一层"大块色差"。

    两条经验：
      · 织纹尺度按真实麻布走 —— 一根纱 1 mm 上下，420 的 scale 是 2.4 mm
        一个循环，在 5 米外等于没有。190（约 5 mm 一个循环）才读得出来。
      · 远看布最要紧的不是织纹，是**拼片的色差**和**下摆的泥**。
    """
    m, nt, b = _new(name)
    vec, _ = _coord(nt, scale=(1.0, 1.0, 1.0))
    w1 = _wave(nt, vec, scale=weave_scale, distortion=0.8, detail=1.0,
               kind="BANDS", direction="X")
    w2 = _wave(nt, vec, scale=weave_scale, distortion=0.8, detail=1.0,
               kind="BANDS", direction="Z")
    blot = _noise(nt, vec, scale=2.2, detail=6.0, rough=0.55)
    panel = _noise(nt, vec, scale=0.9, detail=5.0, rough=0.5)
    col = _ramp(nt, blot.outputs["Fac"], [(0.30, base), (0.70, weave)])
    tone = _ramp(nt, panel.outputs["Fac"], [(0.30, "#FFFFFF"), (0.72, "#8E8878")])
    n1 = _bump(nt, w1.outputs["Fac"], 0.42, 0.003)
    n2 = _bump(nt, w2.outputs["Fac"], 0.42, 0.003)
    nt.links.new(n2, nt.nodes["Bump"].inputs["Normal"])

    c = _mul(nt, col, tone, 0.7)
    if weather:
        c = _weather(nt, c, ao_amt=0.5, ao_dist=0.28, dirt=dirt,
                     dirt_col="#241E17", top=max(0.3, dirt_top))
    nt.links.new(c, b.inputs["Base Color"])
    nt.links.new(n1, b.inputs["Normal"])
    _set(b, rough=rough, sheen=sheen, spec=0.35)
    m.diffuse_color = srgb(base)
    return m


def skin(name="skin", base="#8E6A55", rough=0.55, sss=0.18, tint_attr=None,
         spec=0.42, bump=0.10):
    """皮肤：别用饱和的橙。真人皮肤在阴影里偏灰红，在高光处偏黄白。
    毛孔只负责"不是塑料"，真正让它活的是低频的红白差（血色）。

    tint_attr：给一个**颜色属性名**（顶点色），材质就按它的 alpha 把
    皮肤色混向它的 RGB。唇红缘、睫毛线、鼻孔阴影全靠这个 —— 按面赋材质
    的边界是"一个面的台阶"，1.6 mm 的面就是 1.6 mm 的锯齿；细分到 0.4 mm
    还有 4 px 的台阶。顶点色是在面内插值的，边界永远是一条光滑的曲线，
    而且能做出软过渡（唇红缘本来就不是一条硬边）。
    """
    m, nt, b = _new(name)
    vec, _ = _coord(nt, scale=(1.0, 1.0, 1.0))
    pores = _noise(nt, vec, scale=170.0, detail=6.0, rough=0.7)
    blot = _noise(nt, vec, scale=9.0, detail=5.0, rough=0.55)
    flush = _noise(nt, vec, scale=2.6, detail=4.0, rough=0.5)
    # 三档全部由 base 派生 —— 写死十六进制就等于把 base 这个参数废掉了
    col = _ramp(nt, blot.outputs["Fac"],
                [(0.32, _tone(base, 0.78, 1.14)),
                 (0.62, _tone(base, 1.00, 1.00)),
                 (0.86, _tone(base, 1.24, 0.88))])
    red = _ramp(nt, flush.outputs["Fac"], [(0.40, "#FFFFFF"), (0.75, "#C08A80")])
    nrm = _bump(nt, pores.outputs["Fac"], bump, 0.0015)
    c = _mul(nt, col, red, 0.55)
    if tint_attr:
        at = nt.nodes.new("ShaderNodeVertexColor")
        at.layer_name = tint_attr
        # 顶点色是 sRGB 存的，Blender 的 ShaderNodeVertexColor 直接给线性，
        # 所以这里的 RGB 就是最终颜色，不用再转一次。
        mix = nt.nodes.new("ShaderNodeMix")
        mix.data_type = "RGBA"
        mix.blend_type = "MIX"
        nt.links.new(at.outputs["Alpha"], mix.inputs["Factor"])
        nt.links.new(c, mix.inputs[6])                 # A
        nt.links.new(at.outputs["Color"], mix.inputs[7])   # B
        c = mix.outputs[2]
    c = _weather(nt, c, ao_amt=0.4, ao_dist=0.05, dirt=0.0)
    nt.links.new(c, b.inputs["Base Color"])
    nt.links.new(nrm, b.inputs["Normal"])
    _set(b, rough=rough, sss=sss, sss_radius=(0.36, 0.16, 0.10), spec=spec)
    m.diffuse_color = srgb(base)
    return m


def hair(name="hair", base="#8E877D", streak="#C6BFB2", rough=0.46, spec=0.5,
         fade_attr=None, fade_to="#9A7059", fade_max=0.85):
    """须发：竖向条纹做各向异性，颜色是花白 —— 老人不是纯黑一头

    spec 要能压低：短发在黑发上粗糙度 0.42 + 高光 0.5，被 620 W 主光一照，
    整片读成浅灰 —— 深色头发是靠"几乎没有镜面"才深的，不是靠 base 深。

    fade_attr：发际线的**软边**。头发是独立的一层壳，它在发际线上是一道
    刀切一样的硬边界 —— 无论几何做得多准，渲出来都是一顶扣紧的帽子
    （"泳帽感"的真正来源，不是厚度）。真人发际线是几毫米里由密到稀，
    那几毫米里你看到的是**头皮的底色**混着头发的暗。所以这里用一层
    顶点色把边缘混回肤色，几何不动。fade_to 填束发者自己的肤色。
    """
    m, nt, b = _new(name)
    # 发丝方向：**沿 z 拉长**（梳过去的走向），不是沿 z 压扁。
    # 上一版 scale=(1,1,26) 把 z 乘了 26 —— 噪声沿 z 变化快 26 倍，
    # 于是纹路是**一层层横叠的薄片**，短发渲成一块拉过丝的毛毡。
    # 要的是"细长、竖向"：z 方向除 24（0.042），xy 方向加密到 2 mm 一根。
    vec, _ = _coord(nt, scale=(1.0, 1.0, 0.042))
    st = _noise(nt, vec, scale=420.0, detail=8.0, rough=0.8)
    col = _ramp(nt, st.outputs["Fac"], [(0.30, base), (0.55, streak), (0.78, base)])
    nrm = _bump(nt, st.outputs["Fac"], 0.5, 0.004)
    if fade_attr:
        at = nt.nodes.new("ShaderNodeVertexColor")
        at.layer_name = fade_attr
        # 顶点色的 alpha = "这里有多少头发"。因子要的是"多少肤色" = 1 − alpha。
        # 上一版把 alpha 直接当因子塞进 Factor，而 Factor=1 取 B（肤色）——
        # 于是一整头头发被混成 85% 肤色，渲出来是一只肉色的头套，只有
        # 发际线那一圈（alpha≈0）反而留了点深色。**符号错了，整体反相。**
        inv = nt.nodes.new("ShaderNodeMath")
        inv.operation = "SUBTRACT"
        inv.inputs[0].default_value = 1.0
        nt.links.new(at.outputs["Alpha"], inv.inputs[1])
        scale = nt.nodes.new("ShaderNodeMath")
        scale.operation = "MULTIPLY"
        scale.inputs[1].default_value = fade_max
        nt.links.new(inv.outputs[0], scale.inputs[0])
        mix = nt.nodes.new("ShaderNodeMix")
        mix.data_type = "RGBA"
        mix.blend_type = "MIX"
        # 语义：顶点色的 alpha = "这里有多少头发"。1 全头发，0 全肤色。
        nt.links.new(scale.outputs[0], mix.inputs["Factor"])
        nt.links.new(col, mix.inputs[6])                       # A = 头发
        mix.inputs[7].default_value = srgb(fade_to)            # B = 肤色
        col = mix.outputs[2]
    nt.links.new(col, b.inputs["Base Color"])
    nt.links.new(nrm, b.inputs["Normal"])
    _set(b, rough=rough, aniso=0.7, spec=spec)
    m.diffuse_color = srgb(base)
    return m


def mud(name="mud", dry="#6E6150", wet="#3D3529", puddle=1.0, stones=1.0,
        puddle_lo=0.54, puddle_hi=0.66, gloss=0.11):
    """雨后泥路：底色噪声 + 碎石（Voronoi）+ 积水（低频噪声阈值 → 粗糙度骤降）。

    这里踩过一个坑：积水粗糙度一度给到 0.04，结果整片地面变成"盐碱地"——
    镜面把爆白的地平线原样反射回来，白斑一片。
    湿泥不是镜子：水在泥上，泥在水下，反射被泥底吃掉大半，
    所以粗糙度给 0.09 左右（还是有明确高光，但不会烧白），
    并且积水区要先压暗 —— 水下的泥比干泥深。
    """
    m, nt, b = _new(name)
    vec, obj = _coord(nt, scale=(1.0, 1.0, 1.0))
    blot = _noise(nt, vec, scale=2.4, detail=8.0, rough=0.62, distortion=0.22)
    fine = _noise(nt, vec, scale=26.0, detail=6.0, rough=0.7)
    vor = nt.nodes.new("ShaderNodeTexVoronoi")
    vor.feature = "F1"
    vor.inputs["Scale"].default_value = 46.0
    nt.links.new(vec, vor.inputs["Vector"])

    # 积水遮罩：低频噪声越过阈值的地方积水（阈值窄一点，水才是一个一个坑，不是一片湖）
    pm = nt.nodes.new("ShaderNodeValToRGB")
    pm.color_ramp.elements[0].position = puddle_lo
    pm.color_ramp.elements[0].color = (0, 0, 0, 1)
    pm.color_ramp.elements[1].position = puddle_hi
    pm.color_ramp.elements[1].color = (1, 1, 1, 1)
    nt.links.new(blot.outputs["Fac"], pm.inputs["Fac"])
    puddle_mask = pm.outputs["Color"]

    base_col = _ramp(nt, blot.outputs["Fac"],
                     [(0.30, dry), (0.55, wet), (0.75, "#7B6C57")])
    # 碎石：只做很轻的明暗，别让卵石盖过泥
    stone_mix = _ramp(nt, vor.outputs["Distance"],
                      [(0.00, "#4A4337"), (0.22, "#615849"), (0.55, dry)])
    gravel = nt.nodes.new("ShaderNodeMixRGB")
    gravel.blend_type = "MIX"
    gravel.inputs["Fac"].default_value = 0.28 * stones
    nt.links.new(base_col, gravel.inputs[1])
    nt.links.new(stone_mix, gravel.inputs[2])

    # 积水压暗并偏冷
    wat = nt.nodes.new("ShaderNodeMixRGB")
    wat.blend_type = "MIX"
    nt.links.new(puddle_mask, wat.inputs["Fac"])
    nt.links.new(gravel.outputs[0], wat.inputs[1])
    wat.inputs[2].default_value = srgb("#262B28")

    n1 = _bump(nt, vor.outputs["Distance"], 0.18 * stones, 0.008)
    n2 = _bump(nt, fine.outputs["Fac"], 0.45, 0.004)
    nt.links.new(n2, nt.nodes["Bump"].inputs["Normal"])
    nt.links.new(n1, b.inputs["Normal"])
    nt.links.new(wat.outputs[0], b.inputs["Base Color"])

    # 粗糙度：干土 0.86 → 积水 gloss（0.09 上下）
    rmix = nt.nodes.new("ShaderNodeMapRange")
    nt.links.new(puddle_mask, rmix.inputs["Value"])
    rmix.inputs["To Min"].default_value = 0.86
    rmix.inputs["To Max"].default_value = 0.86 + (gloss - 0.86) * puddle
    nt.links.new(rmix.outputs["Result"], b.inputs["Roughness"])
    _set(b, spec=0.34, ior=1.33)
    m.diffuse_color = srgb(wet)
    return m


def water(name="water", tint="#20302E", ripple=1.0, streak=0.55):
    """水面：反射靠"低粗糙 + 菲涅尔"，起伏靠三层不同波长的噪声。

    上一版在这里栽了个很难看出来的跟头：两层 Bump 的强度给到 0.55 / 0.30、
    Distance 0.06 m —— 那是 6 厘米高的浪。水面上每个像素的法线都指向
    不同方向，屏幕空间反射被散射到四面八方，TAA 一平均就变成一块**灰板**，
    船、山、天全都映不出来。
    真实的水面是分层的：
      · 长波（米级）—— 让远处山的倒影缓慢扭动，是"水"的主要证据；
      · 中波（几十厘米）—— 把倒影拉成竖条；
      · 微波（厘米级）—— 只在镜头脚边看得见，退远了自然被像素吃掉。
    所以强度必须一层比一层小，不能反过来。

    `streak` 把噪声沿 X 拉长：风是单向的，水面上的纹理必然是横向拖丝，
    等比的噪声出来的是一锅粥，看不出风向。
    """
    m, nt, b = _new(name)
    tc = nt.nodes.new("ShaderNodeTexCoord")
    mp = nt.nodes.new("ShaderNodeMapping")
    mp.inputs["Scale"].default_value = (streak, 1.0, 1.0)
    nt.links.new(tc.outputs["Object"], mp.inputs["Vector"])
    vec = mp.outputs["Vector"]

    n1 = _noise(nt, vec, scale=0.95, detail=5.0, rough=0.52)
    n2 = _noise(nt, vec, scale=3.60, detail=6.0, rough=0.55)
    n3 = _noise(nt, vec, scale=13.0, detail=6.0, rough=0.60)

    nrm = _bump(nt, n3.outputs["Fac"], 0.032 * ripple, 0.004)
    for n, st, ds in ((n2, 0.085 * ripple, 0.016), (n1, 0.155 * ripple, 0.05)):
        nb = nt.nodes.new("ShaderNodeBump")
        nb.inputs["Strength"].default_value = st
        nb.inputs["Distance"].default_value = ds
        nt.links.new(n.outputs["Fac"], nb.inputs["Height"])
        nt.links.new(nrm, nb.inputs["Normal"])
        nrm = nb.outputs["Normal"]
    nt.links.new(nrm, b.inputs["Normal"])

    # 粗糙度给一点点变化：完全均匀的水面反射太"硬"，像镜子不像水
    rr = _ramp(nt, n2.outputs["Fac"], [(0.30, _grey(0.030)), (0.72, _grey(0.075))])
    nt.links.new(rr, b.inputs["Roughness"])
    _set(b, base=srgb(tint), ior=1.333, spec=0.5, metal=0.0)
    m.diffuse_color = srgb(tint)
    # 涟漪随时间漂移：给 Mapping 的 Location 挂一个线性驱动
    try:
        fc = mp.inputs["Location"].driver_add("default_value", 2)
        d = fc.driver
        d.type = "SCRIPTED"
        d.expression = "frame*0.0009"
    except Exception:
        pass
    return m


def stone(name="stone", base="#6B6558", rough=0.82, weather=True):
    """石：碎石粒径 3–8 cm，所以 Voronoi 的 scale 给 26 是 3.8 cm —— 对的。
    石头最要紧的是缝里发黑（苔与水锈）和表面被踩出的浅色磨面。"""
    m, nt, b = _new(name)
    vec, _ = _coord(nt, scale=(1.0, 1.0, 1.0))
    vor = nt.nodes.new("ShaderNodeTexVoronoi")
    vor.inputs["Scale"].default_value = 26.0
    nt.links.new(vec, vor.inputs["Vector"])
    geo = nt.nodes.new("ShaderNodeNewGeometry")
    wear = _noise(nt, geo.outputs["Position"], scale=1.4, detail=6.0, rough=0.6)
    col = _ramp(nt, vor.outputs["Distance"],
                [(0.0, "#4C463C"), (0.30, base), (0.8, "#7C7566")])
    wcol = _ramp(nt, wear.outputs["Fac"], [(0.35, "#FFFFFF"), (0.7, "#A9A292")])
    nrm = _bump(nt, vor.outputs["Distance"], 0.28, 0.03)
    c = _mul(nt, col, wcol, 0.6)
    if weather:
        c = _weather(nt, c, ao_amt=0.65, ao_dist=0.25, dirt=0.5,
                     dirt_col="#1F1C16", top=0.6)
    nt.links.new(c, b.inputs["Base Color"])
    nt.links.new(nrm, b.inputs["Normal"])
    _set(b, rough=rough, spec=0.4)
    return m


def plaster(name="plaster", base="#B9B0A0", rough=0.9, weather=True,
            scale=9.0, macro_scale=0.7, contrast=0.42, peel=2.4,
            peel_amt=0.50, tooth=110.0):
    """灰泥：斑驳、起皮、有细孔。起皮靠两道不同尺度的噪声相乘 ——
    一层是大块脱落，一层是边缘的碎裂。

    所有明暗差都从 base 乘倍数算出来。写死 "#B6AD9A" / "#DFD6C2" 只对浅色墙成立，
    一堵深色的内墙会被同一套绝对色撕成"烤焦的大理石"。

    contrast 是斑驳的振幅：外墙 0.5 以上才看得出岁月，
    室内石灰浆（limewash）只要 0.15 —— 否则灯一照就是一块锈斑。
    """
    m, nt, b = _new(name)
    vec, _ = _coord(nt, scale=(1.0, 1.0, 1.0))
    # 尺度全部按"米"来定：2.4 的噪声在 40 米长的墙上是 2.4 米一团的云，
    # 看着像烟。灰泥的斑驳应该在 10–30 厘米，另外给一层细砂。
    n = _noise(nt, vec, scale=scale, detail=9.0, rough=0.62,
               distortion=0.35 * max(0.0, 1.0 - contrast))
    macro = _noise(nt, vec, scale=macro_scale, detail=4.0, rough=0.5)
    fine = _noise(nt, vec, scale=tooth, detail=6.0, rough=0.7)
    pe = _noise(nt, vec, scale=peel, detail=8.0, rough=0.7, distortion=0.5)
    lo = _hex_mul(base, 1.0 - contrast * 0.10)
    hi = _hex_mul(base, 1.0 + contrast * 0.35)
    col = _ramp(nt, n.outputs["Fac"], [(0.34, lo), (0.58, base), (0.80, hi)])
    mcol = _ramp(nt, macro.outputs["Fac"],
                 [(0.35, "#FFFFFF"), (0.70, _grey(1.0 - contrast * 0.35))])
    pcol = _ramp(nt, pe.outputs["Fac"],
                 [(0.46, "#FFFFFF"), (0.58, _grey(1.0 - 0.30 * peel_amt)), (0.66, "#FFFFFF")])
    gcol = _ramp(nt, fine.outputs["Fac"], [(0.30, "#F4F4F4"), (0.72, "#D6D1C7")])
    nrm = _bump(nt, fine.outputs["Fac"], 0.30, 0.004)
    c = _mul(nt, col, mcol, 0.70)
    c = _mul(nt, c, pcol, peel_amt)
    c = _mul(nt, c, gcol, 0.45)
    if weather:
        c = _weather(nt, c, ao_amt=0.30, ao_dist=0.5, dirt=0.55,
                     dirt_col=_hex_mul(base, 0.34), top=1.4)
    nt.links.new(c, b.inputs["Base Color"])
    nt.links.new(nrm, b.inputs["Normal"])
    _set(b, rough=rough, spec=0.3)
    return m


def limewash(name="limewash", base="#6A6355", rough=0.96, tooth=60.0):
    """室内石灰浆：几乎平色，只有极轻的抹痕和吸潮的深浅。

    单独开一个函数而不是给 plaster 传一堆参数 —— 因为它的目标和外墙相反：
    外墙要"老"，要一眼看出风吹日晒；内墙要"平"，它只负责接住灯的光，
    任何明显的斑块在这种近距离下都会读成霉。
    """
    m, nt, b = _new(name)
    vec, _ = _coord(nt, scale=(1.0, 1.0, 1.0))
    drift = _noise(nt, vec, scale=1.9, detail=5.0, rough=0.52)
    trowel = _noise(nt, vec, scale=7.0, detail=4.0, rough=0.5, distortion=0.22)
    grain = _noise(nt, vec, scale=tooth, detail=5.0, rough=0.68)
    col = _ramp(nt, drift.outputs["Fac"],
                [(0.32, _hex_mul(base, 0.90)), (0.66, base), (0.88, _hex_mul(base, 1.07))])
    tcol = _ramp(nt, trowel.outputs["Fac"],
                 [(0.36, "#FFFFFF"), (0.72, _grey(0.955))])
    c = _mul(nt, col, tcol, 0.55)
    # 吸潮：贴地与墙角往上渗，颜色偏冷偏深
    ao = nt.nodes.new("ShaderNodeAmbientOcclusion")
    ao.inputs["Distance"].default_value = 0.55
    damp = _ramp(nt, ao.outputs["AO"], [(0.00, _hex_mul(base, 0.62)), (1.00, "#FFFFFF")])
    c = _mul(nt, c, damp, 0.45)
    nrm = _bump(nt, grain.outputs["Fac"], 0.16, 0.003)
    nt.links.new(c, b.inputs["Base Color"])
    nt.links.new(nrm, b.inputs["Normal"])
    _set(b, rough=rough, spec=0.24)
    m.diffuse_color = srgb(base)
    return m


def lantern_paper(name="lantern", warm="#FFD9A2", glow_col="#FF9E4A", strength=6.0):
    """纸灯：白天是不透明的米纸，点起来是自发光 + 透光。"""
    m, nt, b = _new(name)
    vec, _ = _coord(nt, scale=(1.0, 1.0, 1.0))
    fib = _noise(nt, vec, scale=140.0, detail=5.0, rough=0.7)
    nrm = _bump(nt, fib.outputs["Fac"], 0.2, 0.003)
    nt.links.new(nrm, b.inputs["Normal"])
    _set(b, base=srgb(warm), rough=0.72, emit=srgb(glow_col), emit_s=strength,
         trans=0.35, ior=1.4)
    return m


def paper_page(name="page", base="#D8CFB8", ink="#3A342A"):
    """书页：纸纤维 + 边缘泛黄"""
    m, nt, b = _new(name)
    vec, _ = _coord(nt, scale=(1.0, 1.0, 1.0))
    fib = _noise(nt, vec, scale=200.0, detail=6.0, rough=0.7)
    blot = _noise(nt, vec, scale=5.0, detail=7.0, rough=0.6)
    col = _ramp(nt, blot.outputs["Fac"], [(0.32, "#C4B99E"), (0.62, base), (0.85, "#E6DEC9")])
    nrm = _bump(nt, fib.outputs["Fac"], 0.14, 0.002)
    nt.links.new(col, b.inputs["Base Color"])
    nt.links.new(nrm, b.inputs["Normal"])
    _set(b, rough=0.88, spec=0.25)
    return m


def raw_paper(name="paper_dark", base="#231D17", rough=0.94, fiber=0.11,
              scale=1.0):
    """未上光的暗纸：片尾字卡底、书封、包伞的旧纸都用它。

    字卡底最容易做成"一块填满画面的深色"——那样一眼就是背景板，不是纸。
    真纸必须同时有三层，缺一层就退回"纯色"：
      ① 浆絮 —— 抄纸时纸浆顺水流摊开，云斑是**横向拉长**的，不是圆的。
                这就是为什么下面要单独挂一个 Mapping 把 X 压到 0.30：
                同一个 Noise，等比缩放永远是"霉斑"，非等比才像"抄纸"。
      ② 纤维 —— 更细、更长的一层，只在斜光下才亮起来，是纸"起毛"的证据。
                用 SCREEN 混进去（纸纤维永远比纸亮），不能用 MULTIPLY。
      ③ 灰   —— 极细颗粒藏在纤维之间，把最暗处抬离纯黑，投影时不出死黑块。

    明暗一律从 base 派生（_hex_mul），换底色不必改这里任何一个绝对色。
    """
    m, nt, b = _new(name)
    vec, _ = _coord(nt, scale=(1.0, 1.0, 1.0))

    # ① 浆絮：横向拉长
    mp = nt.nodes.new("ShaderNodeMapping")
    mp.inputs["Scale"].default_value = (0.30 * scale, 1.0 * scale, 1.0 * scale)
    nt.links.new(vec, mp.inputs["Vector"])
    pulp = _noise(nt, mp.outputs["Vector"], scale=2.6, detail=7.0, rough=0.58)
    col = _ramp(nt, pulp.outputs["Fac"],
                [(0.26, _hex_mul(base, 0.82)),
                 (0.60, base),
                 (0.90, _hex_mul(base, 1.14))])

    # ② 纤维：更狠的横向压扁 + 高尺度 → 一根根细横丝
    mpf = nt.nodes.new("ShaderNodeMapping")
    mpf.inputs["Scale"].default_value = (0.52 * scale, 1.0 * scale, 1.0 * scale)
    nt.links.new(vec, mpf.inputs["Vector"])
    fib = _noise(nt, mpf.outputs["Vector"], scale=190.0, detail=7.0, rough=0.82,
                 distortion=0.9)
    fmask = _ramp(nt, fib.outputs["Fac"],
                  [(0.545, "#000000"), (0.680, "#2E2E2E"), (0.860, "#FFFFFF")])
    scr = nt.nodes.new("ShaderNodeMixRGB")
    scr.blend_type = "SCREEN"
    scr.inputs["Fac"].default_value = fiber
    nt.links.new(col, scr.inputs["Color1"])
    nt.links.new(fmask, scr.inputs["Color2"])

    # ③ 灰：只进粗糙度与凹凸，不改色相
    grain = _noise(nt, vec, scale=420.0 * scale, detail=4.0, rough=0.7)
    rr = _ramp(nt, grain.outputs["Fac"],
               [(0.30, _grey(rough - 0.05)), (0.72, _grey(min(1.0, rough + 0.06)))])
    nrm = _bump(nt, fib.outputs["Fac"], 0.16, 0.0012)

    nt.links.new(scr.outputs["Color"], b.inputs["Base Color"])
    nt.links.new(rr, b.inputs["Roughness"])
    nt.links.new(nrm, b.inputs["Normal"])
    _set(b, spec=0.10)
    m.diffuse_color = srgb(base)
    return m


def ceramic(name="celadon", base="#93B7AC", rough=0.16, crackle=1.0,
            glaze=0.55, spots=0.6):
    """青瓷釉：这一层决定灯罩是"瓷"还是"塑料蛋"。

    釉的本质是薄而透的一层玻璃，所以：
      · 开片（crackle）—— 釉和胎收缩率不同，几百年后必然裂成网。
                          Voronoi 的 DISTANCE_TO_EDGE 就是现成的裂纹网络，
                          只要把它压到 0.02 以下当成"线"，就是真开片。
      · 积釉（glaze）  —— 釉在低处、转折处堆厚，颜色更深更透。用 AO 当遮罩。
      · 铁点（spots）  —— 胎土里的铁质烧出来是几个深色小点，青瓷的"身份证"。
    粗糙度必须低（0.12–0.20），不然釉面不会有一条硬高光，读起来还是哑光漆。
    """
    m, nt, b = _new(name)
    vec, _ = _coord(nt, scale=(1.0, 1.0, 1.0))

    # 开片网络
    vor = nt.nodes.new("ShaderNodeTexVoronoi")
    vor.feature = "DISTANCE_TO_EDGE"
    vor.inputs["Scale"].default_value = 34.0
    nt.links.new(vec, vor.inputs["Vector"])
    # 开片要疏密不均，用一层低频噪声扰动输入
    jit = _noise(nt, vec, scale=6.0, detail=4.0, rough=0.5)
    mix = nt.nodes.new("ShaderNodeMixRGB")
    mix.blend_type = "MIX"
    mix.inputs["Fac"].default_value = 0.55
    nt.links.new(vec, mix.inputs[1])
    nt.links.new(jit.outputs["Color"], mix.inputs[2])
    nt.links.new(mix.outputs["Color"], vor.inputs["Vector"])
    crack = _ramp(nt, vor.outputs["Distance"],
                  [(0.000, "#12100C"), (0.014, "#3A342B"), (0.055, "#FFFFFF")])

    # 釉色本身：低频浓淡（同一件瓷器上釉厚釉薄）
    blot = _noise(nt, vec, scale=7.0, detail=8.0, rough=0.6)
    col = _ramp(nt, blot.outputs["Fac"],
                [(0.30, _hex_mul(base, 0.72)), (0.58, base), (0.86, _hex_mul(base, 1.28))])

    # 积釉：AO 越强（缝里、转折处）越暗越深
    ao = nt.nodes.new("ShaderNodeAmbientOcclusion")
    ao.inputs["Distance"].default_value = 0.06
    pool = _ramp(nt, ao.outputs["AO"],
                 [(0.00, _hex_mul(base, 0.55)), (1.00, "#FFFFFF")])
    pooled = _mul(nt, col, pool, fac=glaze)

    # 铁点
    dot = nt.nodes.new("ShaderNodeTexVoronoi")
    dot.inputs["Scale"].default_value = 260.0
    nt.links.new(vec, dot.inputs["Vector"])
    dotc = _ramp(nt, dot.outputs["Distance"],
                 [(0.000, "#2A231A"), (0.055, "#FFFFFF"), (1.000, "#FFFFFF")])
    spotted = _mul(nt, pooled, dotc, fac=spots * 0.55)

    body = _mul(nt, spotted, crack, fac=crackle)
    nt.links.new(body, b.inputs["Base Color"])

    # 开片同时是微观起伏 —— 否则高光是一条死直线，瓷的"润"就没了
    nrm = _bump(nt, vor.outputs["Distance"], 0.10, 0.0012)
    nt.links.new(nrm, b.inputs["Normal"])
    rr = _ramp(nt, blot.outputs["Fac"],
               [(0.25, _grey(rough * 0.55)), (0.75, _grey(rough * 1.5))])
    nt.links.new(rr, b.inputs["Roughness"])
    _set(b, spec=0.62, ior=1.52)
    m.diffuse_color = srgb(base)
    return m


def _hex_mul(hexcol, k):
    """把十六进制色整体乘一个系数（clamp 到 0..1），用来做同色系的浓淡"""
    h = hexcol.lstrip("#")
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    return "#%02X%02X%02X" % tuple(min(255, max(0, int(v * k))) for v in (r, g, b))


def _grey(v):
    """0..1 的灰度 → 十六进制，给只能吃颜色的 ColorRamp 当粗糙度源"""
    c = min(255, max(0, int(round(v * 255.0))))
    return "#%02X%02X%02X" % (c, c, c)


def plain(name, hexcol, rough=0.8, metal=0.0, spec=0.45, rough_var=0.20):
    """兜底：单色但带一点点粗糙度扰动，免得看起来像塑料。

    spec / rough_var 必须能调：**写死 spec=0.45 就是"纸"**。
    0.45 的高光配 rough 0.5 会在球面上摊成一大片奶白的扫光 —— 眼白
    渲出来是一层湿塑料薄膜，巩膜和虹膜的高光连成一片，读成一枚
    玻璃珠。眼球要的是 **rough 0.3 以下的小硬高光**，而角膜缘那种
    结构要的是 **几乎无高光**（spec 0.1）。两者不可能共用一个 0.45。
    """
    m, nt, b = _new(name)
    vec, _ = _coord(nt, scale=(1.0, 1.0, 1.0))
    n = _noise(nt, vec, scale=30.0, detail=5.0, rough=0.6)
    lo = max(0.02, rough - rough_var)
    hi = min(0.98, rough + rough_var)
    # 粗糙度是**线性标量**，不能过 srgb() —— 直接写浮点，所以不能复用 _ramp
    rr = nt.nodes.new("ShaderNodeValToRGB")
    rr.color_ramp.elements[0].position = 0.30
    rr.color_ramp.elements[0].color = (lo, lo, lo, 1.0)
    rr.color_ramp.elements.new(0.70).color = (hi, hi, hi, 1.0)
    nt.links.new(n.outputs["Fac"], rr.inputs["Fac"])
    nt.links.new(rr.outputs["Color"], b.inputs["Roughness"])
    _set(b, base=srgb(hexcol), metal=metal, spec=spec)
    m.diffuse_color = srgb(hexcol)
    return m


# =====================================================================
#  环境：天空 + 太阳 + 雾
# =====================================================================

def setup_sky(elev=16.0, rot=200.0, turbidity=6.5, strength=1.0,
              ground="#4A4A42", dust=0.0, overcast=0.55, flatcol="#8D99A4"):
    """物理天空 + 地面半球补光。

    `overcast` 是这层里最关键的一枪：纯物理天空是"天顶深蓝 → 地平线爆白"，
    那是一条极强的渐变，压在任何几何上都会显得像背景布。
    真实的阴雨天，云层把整片天磨成一块平灰 —— 用一个常数色去混它，
    渐变被压平，画面立刻从"贴纸"变成"空间里的物体"。
    """
    w = bpy.data.worlds.new("Sky")
    scene.world = w
    w.use_nodes = True
    nt = w.node_tree
    for n in list(nt.nodes):
        if n.type != "OUTPUT_WORLD":
            nt.nodes.remove(n)
    out = nt.nodes.get("World Output")

    sky = nt.nodes.new("ShaderNodeTexSky")
    # Blender 5.x 把 Nishita 改名成 MULTIPLE_SCATTERING（单次散射是 SINGLE_SCATTERING）。
    # 4.x 里还叫 NISHITA，按候选逐个试，避免跨版本炸。
    for name in ("MULTIPLE_SCATTERING", "NISHITA", "HOSEK_WILKIE", "PREETHAM"):
        try:
            sky.sky_type = name
            break
        except TypeError:
            continue

    def _sk(attr, val):
        try:
            setattr(sky, attr, val)
        except Exception:
            pass

    _sk("sun_elevation", math.radians(elev))
    _sk("sun_rotation", math.radians(rot))
    _sk("sun_rotation_euler", math.radians(rot))
    _sk("turbidity", turbidity)
    _sk("altitude", 60.0)
    _sk("sun_disc", False)
    _sk("sun_size", math.radians(3.0))
    if dust > 0:
        _sk("dust_density", dust)

    # 压平：物理天空 ↔ 平灰
    flat = nt.nodes.new("ShaderNodeMixRGB")
    flat.blend_type = "MIX"
    flat.inputs["Fac"].default_value = overcast
    flat.inputs[1].default_value = (1, 1, 1, 1)
    nt.links.new(sky.outputs[0], flat.inputs[1])
    flat.inputs[2].default_value = srgb(flatcol)

    bg_sky = nt.nodes.new("ShaderNodeBackground")
    bg_sky.inputs[1].default_value = strength
    nt.links.new(flat.outputs[0], bg_sky.inputs[0])

    bg_gnd = nt.nodes.new("ShaderNodeBackground")
    bg_gnd.inputs[0].default_value = srgb(ground)
    bg_gnd.inputs[1].default_value = strength * 0.55

    geo = nt.nodes.new("ShaderNodeNewGeometry")
    sep = nt.nodes.new("ShaderNodeSeparateXYZ")
    nt.links.new(geo.outputs["Incoming"], sep.inputs["Vector"])
    mr = nt.nodes.new("ShaderNodeMapRange")
    # 注意：世界着色器里 Incoming 是"指向相机"的向量，与视线方向相反。
    # 抬头看天时 Incoming.z 是负的 —— 所以这一段的 From 必须反向写，
    # 否则整片天光会被替换成地面色，画面又闷又平，阴影全靠环境光糊着。
    mr.inputs["From Min"].default_value = 0.05
    mr.inputs["From Max"].default_value = -0.06
    mr.inputs["To Min"].default_value = 0.0
    mr.inputs["To Max"].default_value = 1.0
    nt.links.new(sep.outputs["Z"], mr.inputs["Value"])

    mix = nt.nodes.new("ShaderNodeMixShader")
    nt.links.new(mr.outputs["Result"], mix.inputs[0])
    nt.links.new(bg_gnd.outputs[0], mix.inputs[1])
    nt.links.new(bg_sky.outputs[0], mix.inputs[2])
    nt.links.new(mix.outputs[0], out.inputs["Surface"])
    return w


def setup_sun(energy=4.0, elev=16.0, azim=-32.0, color="#FFF0D8", angle=6.0):
    """真正的太阳：angle 决定影子边缘的软硬。阴雨给大角，出太阳给小角。"""
    bpy.ops.object.light_add(type="SUN", location=(0, 0, 20))
    s = bpy.context.object
    s.name = "sun"
    s.data.energy = energy
    s.data.color = srgb(color)[:3]
    s.data.angle = math.radians(angle)
    # 与旧管线同一套约定：X 是"从头顶往侧边压"，Z 是方位角
    s.rotation_euler = (math.radians(90.0 - elev), 0.0, math.radians(azim))
    try:
        s.data.use_shadow = True
        s.data.use_contact_shadow = True
    except Exception:
        pass
    return s


def add_fog(density=0.010, color="#B7BEBC", height=14.0, size=1800.0, aniso=0.35):
    """空气本身要有体积。没有它，远近山是一个色阶，画面立刻变平面。

    两点关键：
    1) 盒子必须大到相机永远在内部、且顶面在画面外（否则会看到一条硬边灰带）；
    2) 密度必须随高度衰减，否则天顶方向会攒出一条更浓的"云"。
    """
    bpy.ops.mesh.primitive_cube_add(size=size, location=(0, 0, size * 0.45))
    ob = bpy.context.object
    ob.name = "fog_volume"
    m = bpy.data.materials.new("fog")
    m.use_nodes = True
    nt = m.node_tree
    for n in list(nt.nodes):
        if n.type != "OUTPUT_MATERIAL":
            nt.nodes.remove(n)
    out = nt.nodes.get("Material Output")
    vol = nt.nodes.new("ShaderNodeVolumePrincipled")
    vol.inputs["Color"].default_value = srgb(color)
    vol.inputs["Anisotropy"].default_value = aniso

    # 高度衰减：用世界坐标（Geometry→Position），不是物体局部坐标。
    # 局部坐标的 0 在盒子中心（135 m 高处），拿它做阈值等于没做衰减。
    geo = nt.nodes.new("ShaderNodeNewGeometry")
    sep = nt.nodes.new("ShaderNodeSeparateXYZ")
    nt.links.new(geo.outputs["Position"], sep.inputs["Vector"])
    fall = nt.nodes.new("ShaderNodeMapRange")
    fall.inputs["From Min"].default_value = 0.0
    fall.inputs["From Max"].default_value = max(6.0, height * 1.6)
    fall.inputs["To Min"].default_value = 1.0
    fall.inputs["To Max"].default_value = 0.08
    nt.links.new(sep.outputs["Z"], fall.inputs["Value"])
    mul = nt.nodes.new("ShaderNodeMath")
    mul.operation = "MULTIPLY"
    mul.inputs[1].default_value = density
    nt.links.new(fall.outputs["Result"], mul.inputs[0])
    nt.links.new(mul.outputs[0], vol.inputs["Density"])

    nt.links.new(vol.outputs[0], out.inputs["Volume"])
    ob.data.materials.append(m)
    ob.visible_shadow = False
    return ob


def rain_material(name="rain", tint="#A6B3B6", rough=0.22, alpha=0.70,
                  near_fade=(0.34, 1.90), far_fade=None):
    """雨丝：真折射做不到（太细）。

    这里踩过一个反直觉的坑：一开始给水滴 transmission 0.6 + 高光，
    想让它们"接住天光"。结果 EEVEE 里细到亚像素的透明几何既折射不出东西，
    也没有足够的像素做 TAA，最后整片渲染成**一根根白漆划痕**。
    正确的做法是按"雨在画面上是什么"来建模，而不是按"水是什么"：
    雨丝就是一层**半透明的亮灰线** —— alpha 0.5、接近白、粗糙度低，
    背后是暗的它就亮，背后是亮的它就化掉。真实雨景正是这样：
    雨在天上几乎看不见，落到深色的地面、船身、墙面才显出来。

    **近处必须淡出（`near_fade`）。** 雨丝一旦真的按 7.6 m/s 落下来，
    离镜头 30 厘米的那几根在 0.35 快门里会被抹成 0.11 米长的条 ——
    在 46 mm 上就是半个画面高、十几像素宽的一根灰柱，看起来像整幅图上
    裂了一道缝。这不是密度问题，镜头一走过去就必然出现，所以解法只能是
    "贴着镜头的那一层不画"。用 Camera Data 的 View Distance 直接改 alpha，
    比在几何里挖洞干净：洞是挖不干净的（雨在落，机位在动），
    而距离衰减对任何一个机位都成立。

    **高处也得淡出（`far_fade`）。** 这是 s8 俯冲才暴露的问题：从 51 米
    往下看，整片雨域铺在视锥里，远处的雨丝在画面上不到一个像素宽 ——
    TAA 采不到，逐帧闪，一屏细碎的白点比没有雨更糟。远淡出把可见范围
    收到 40 米左右，剩下的交给雾。顺带白送一个好处：镜头降到低空以后
    （s8 第 6 秒离村子 100 米），高层雨自己就全落在淡出区里消失了，
    不用打任何透明度关键帧。
    """
    m, nt, b = _new(name)
    _set(b, base=srgb(tint), rough=rough, spec=0.30, ior=1.33, alpha=alpha)

    # 透明度 = 近淡出 × 远淡出 × rain_fade。三项都是 0~1 的乘数，
    # 任何一个缺席就跳过；`rain_fade` 这个 Value 节点恒定存在，
    # 调用方要"收雨"直接对它打关键帧（s8 落地前那两秒）。
    terms = []
    if near_fade:
        cam = nt.nodes.new("ShaderNodeCameraData")
        mr = nt.nodes.new("ShaderNodeMapRange")
        mr.clamp = True
        mr.inputs["From Min"].default_value = near_fade[0]
        mr.inputs["From Max"].default_value = near_fade[1]
        mr.inputs["To Min"].default_value = 0.0
        mr.inputs["To Max"].default_value = alpha
        nt.links.new(cam.outputs["View Distance"], mr.inputs["Value"])
        terms.append(mr.outputs["Result"])
    if far_fade:
        cam2 = nt.nodes.new("ShaderNodeCameraData")
        mr2 = nt.nodes.new("ShaderNodeMapRange")
        mr2.clamp = True
        mr2.inputs["From Min"].default_value = far_fade[0]
        mr2.inputs["From Max"].default_value = far_fade[1]
        mr2.inputs["To Min"].default_value = 1.0
        mr2.inputs["To Max"].default_value = 0.0
        nt.links.new(cam2.outputs["View Distance"], mr2.inputs["Value"])
        terms.append(mr2.outputs["Result"])

    fade = nt.nodes.new("ShaderNodeValue")
    fade.name = "rain_fade"
    fade.label = "rain_fade"
    fade.outputs[0].default_value = 1.0
    terms.append(fade.outputs[0])

    cur = None
    for t in terms:
        if cur is None:
            cur = t
            continue
        mul = nt.nodes.new("ShaderNodeMath")
        mul.operation = "MULTIPLY"
        mul.use_clamp = True
        nt.links.new(cur, mul.inputs[0])
        nt.links.new(t, mul.inputs[1])
        cur = mul.outputs[0]
    if cur is not None:
        if terms and (near_fade or far_fade):
            nt.links.new(cur, b.inputs["Alpha"])
        else:
            # 没开任何距离淡出：把 fade 乘到常量 alpha 上
            mul = nt.nodes.new("ShaderNodeMath")
            mul.operation = "MULTIPLY"
            mul.use_clamp = True
            mul.inputs[0].default_value = alpha
            nt.links.new(fade.outputs[0], mul.inputs[1])
            nt.links.new(mul.outputs[0], b.inputs["Alpha"])
    for attr, val in (("blend_method", "BLEND"),
                      ("surface_render_method", "BLENDED"),
                      # 雨丝是两面的薄片：开背面剔除会直接把背对镜头的
                      # 一半删掉，画面里只剩零星几根
                      ("use_backface_culling", False),
                      ("show_transparent_back", False)):
        try:
            setattr(m, attr, val)
        except Exception:
            pass
    return m


def plaster_ext(name="plaster_ext", base="#DCD8CA", grime=0.55, streaks=0.60,
                damp=0.42):
    """外墙石灰：**同一面墙上必须同时有三种尺度的脏，缺一层就是水泥。**

      ① 大斑驳（1.6 尺度）：石灰吃水不均，一块一块的深浅；
      ② 竖向雨痕（X/Y 缩到 6、Z 缩到 0.10）：**这是江南外墙最认的一条**——
         檐口滴下来的水在墙上拉出一道道竖条，越靠上越深；
      ③ 勒脚返潮（按 Generated Z 的下沿 18%）：贴地处偏冷偏深，
         再往下是石头，这一段永远比上面湿。
    """
    m, nt, b = _new(name)
    vec, mp = _coord(nt, scale=(1.0, 1.0, 1.0))
    blot = _noise(nt, vec, scale=1.6, detail=6.0, rough=0.55)
    col = _ramp(nt, blot.outputs["Fac"],
                [(0.28, _hex_mul(base, 1.0 - 0.16 * grime)),
                 (0.62, base),
                 (0.90, _hex_mul(base, 1.0 + 0.05 * grime))])
    # ② 雨痕：把坐标在 X/Y 上放大、Z 上压扁 → 噪声被拉成竖条
    # **雨痕要成组、不要成片。** 上一版 (7,7,0.10) 太密，整面墙读成竖条木板；
    # 真的雨痕是"檐口下最重、往下越来越淡、一道一道成组"。
    mp2 = nt.nodes.new("ShaderNodeMapping")
    #  频率是算出来的：映射 0.55 × 噪声 1.7 ≈ 每米 0.9 条 —— 真雨痕的间距
    #  是半米到一米一道。上一版 (3.2 × 1.7 ≈ 5.4 条/米) 正好是木板宽度，
    #  所以整面墙读成竖条木板。
    mp2.inputs["Scale"].default_value = (0.55, 0.55, 0.06)
    nt.links.new(vec, mp2.inputs["Vector"])
    stk = _noise(nt, mp2.outputs["Vector"], scale=1.7, detail=7.0, rough=0.62)
    stcol = _ramp(nt, stk.outputs["Fac"],
                  [(0.32, _hex_mul(base, 1.0 - 0.10 * streaks)),
                   (0.50, "#FFFFFF"), (0.74, _hex_mul(base, 1.0 - 0.05 * streaks))])
    # 高度衰减：Generated Z 越靠上越重（檐口滴水），0.35 以下基本没有了
    tc0 = nt.nodes.new("ShaderNodeTexCoord")
    sep0 = nt.nodes.new("ShaderNodeSeparateXYZ")
    nt.links.new(tc0.outputs["Generated"], sep0.inputs["Vector"])
    hz = _ramp(nt, sep0.outputs["Z"],
               [(0.10, _grey(0.94)), (0.55, _grey(0.985)), (1.0, _grey(1.0))])
    stcol2 = _mul(nt, stcol, hz, 0.9)
    c = _mul(nt, col, stcol2, 0.9)
    # ③ 勒脚返潮：Generated Z 的下沿
    tc = nt.nodes.new("ShaderNodeTexCoord")
    sep = nt.nodes.new("ShaderNodeSeparateXYZ")
    nt.links.new(tc.outputs["Generated"], sep.inputs["Vector"])
    gz = _ramp(nt, sep.outputs["Z"],
               [(0.00, _hex_mul(base, 1.0 - 0.45 * damp)),
                (0.16, _hex_mul(base, 1.0 - 0.12 * damp)),
                (0.34, "#FFFFFF")])
    c = _mul(nt, c, gz, 0.9)
    # 细颗粒
    grain = _noise(nt, vec, scale=90.0, detail=5.0, rough=0.7)
    nrm = _bump(nt, grain.outputs["Fac"], 0.22, 0.004)
    nt.links.new(c, b.inputs["Base Color"])
    nt.links.new(nrm, b.inputs["Normal"])
    _set(b, rough=0.95, spec=0.18)
    m.diffuse_color = srgb(base)
    return m


def roof_tile(name="roof_tile", base="#2E3230", moss=0.30):
    """黛瓦。**一片瓦和一片瓦不能一样**，这是屋顶唯一读得出的细节。

      · 每片瓦的深浅：用 Object Info 的 Random 给一个 ±8% 的明度扰动；
      · 瓦面颗粒：细噪声 + Bump，让高光碎掉；
      · 苔痕：低频噪声压成偏绿的暗斑，只出现在凹处（低值区）。
    """
    m, nt, b = _new(name)
    vec, mp = _coord(nt, scale=(1.0, 1.0, 1.0))
    oi = nt.nodes.new("ShaderNodeObjectInfo")
    rnd = _ramp(nt, oi.outputs["Random"],
                [(0.0, _hex_mul(base, 0.86)), (0.5, base),
                 (1.0, _hex_mul(base, 1.14))])
    grain = _noise(nt, vec, scale=48.0, detail=6.0, rough=0.66)
    gcol = _ramp(nt, grain.outputs["Fac"],
                 [(0.30, _hex_mul(base, 0.90)), (0.70, "#FFFFFF")])
    c = _mul(nt, rnd, gcol, 0.7)
    # 苔：低频、只在低值处
    mossn = _noise(nt, vec, scale=2.6, detail=8.0, rough=0.62)
    mcol = _ramp(nt, mossn.outputs["Fac"],
                 [(0.34, "#FFFFFF"), (0.58, _hex_mul(base, 1.0))])
    c = _mul(nt, c, mcol, 0.5)
    nrm = _bump(nt, grain.outputs["Fac"], 0.30, 0.0025)
    nt.links.new(c, b.inputs["Base Color"])
    nt.links.new(nrm, b.inputs["Normal"])
    _set(b, rough=0.58, spec=0.30)
    m.diffuse_color = srgb(base)
    return m


def stone_ext(name="stone_ext", base="#6E6A5E", damp=0.40):
    """条石/台基。**凿痕 + 返潮**：石头不是水泥，它有方向性的錾痕和地脚的黑。"""
    m, nt, b = _new(name)
    vec, mp = _coord(nt, scale=(1.0, 1.0, 1.0))
    chisel = _noise(nt, vec, scale=(26.0), detail=4.0, rough=0.5)
    mp2 = nt.nodes.new("ShaderNodeMapping")
    mp2.inputs["Scale"].default_value = (1.0, 0.25, 1.0)     # 横向拉长的錾痕
    nt.links.new(vec, mp2.inputs["Vector"])
    ch2 = _noise(nt, mp2.outputs["Vector"], scale=22.0, detail=5.0, rough=0.6)
    col = _ramp(nt, ch2.outputs["Fac"],
                [(0.32, _hex_mul(base, 0.88)), (0.68, _hex_mul(base, 1.08))])
    speck = _noise(nt, vec, scale=180.0, detail=4.0, rough=0.7)
    scol = _ramp(nt, speck.outputs["Fac"],
                 [(0.38, _hex_mul(base, 0.92)), (0.62, "#FFFFFF")])
    c = _mul(nt, col, scol, 0.8)
    tc = nt.nodes.new("ShaderNodeTexCoord")
    sep = nt.nodes.new("ShaderNodeSeparateXYZ")
    nt.links.new(tc.outputs["Generated"], sep.inputs["Vector"])
    gz = _ramp(nt, sep.outputs["Z"],
               [(0.00, _hex_mul(base, 1.0 - 0.5 * damp)), (0.30, "#FFFFFF")])
    c = _mul(nt, c, gz, 0.85)
    nrm = _bump(nt, ch2.outputs["Fac"], 0.35, 0.006)
    nt.links.new(c, b.inputs["Base Color"])
    nt.links.new(nrm, b.inputs["Normal"])
    _set(b, rough=0.90, spec=0.16)
    m.diffuse_color = srgb(base)
    return m


def fabric(name="fabric", base="#33415C", weave=260.0, sheen=0.35, fade=0.18):
    """棉麻布。**布不是石头：它有三件事必须做出来。**

      ① **织纹**：经纬两个方向的细噪（非等比缩放，X 与 Y 各拉一个方向），
         高光因此是碎的，不是一片油亮；
      ② **绒面**：Sheen —— 棉麻在掠射角有一层发白的绒光，石头没有；
      ③ **洗旧的深浅**：低频噪声压出褪色与水渍，新布太匀反而假。

    颜色默认靛蓝（江南土布），换底色不必改结构。
    """
    m, nt, b = _new(name)
    vec, mp = _coord(nt, scale=(1.0, 1.0, 1.0))
    # 经线
    mp_x = nt.nodes.new("ShaderNodeMapping")
    mp_x.inputs["Scale"].default_value = (1.0, 0.08, 1.0)
    nt.links.new(vec, mp_x.inputs["Vector"])
    warp = _noise(nt, mp_x.outputs["Vector"], scale=weave, detail=3.0, rough=0.6)
    # 纬线
    mp_y = nt.nodes.new("ShaderNodeMapping")
    mp_y.inputs["Scale"].default_value = (0.08, 1.0, 1.0)
    nt.links.new(vec, mp_y.inputs["Vector"])
    weft = _noise(nt, mp_y.outputs["Vector"], scale=weave, detail=3.0, rough=0.6)
    wmix = _mul(nt, warp.outputs["Color"], weft.outputs["Color"], 0.5,
                blend="MULTIPLY")
    # 洗旧
    wash = _noise(nt, vec, scale=3.2, detail=6.0, rough=0.58)
    wcol = _ramp(nt, wash.outputs["Fac"],
                 [(0.30, _hex_mul(base, 1.0 - fade)),
                  (0.62, base),
                  (0.90, _hex_mul(base, 1.0 + fade * 0.6))])
    c = _mul(nt, wcol, wmix, 0.55)
    nrm = _bump(nt, wmix, 0.22, 0.0016)
    nt.links.new(c, b.inputs["Base Color"])
    nt.links.new(nrm, b.inputs["Normal"])
    _set(b, rough=0.94, spec=0.12, sheen=sheen, sheen_rough=0.55)
    m.diffuse_color = srgb(base)
    return m


def straw_mat(name="mat", base="#B9A46A", stripe=0.06):
    """草席：一领草席有两样东西——**竖向的草茎**和**横向的编绳**。"""
    m, nt, b = _new(name)
    vec, mp = _coord(nt, scale=(1.0, 1.0, 1.0))
    mp2 = nt.nodes.new("ShaderNodeMapping")
    mp2.inputs["Scale"].default_value = (1.0, 5.0, 1.0)
    nt.links.new(vec, mp2.inputs["Vector"])
    stem = _noise(nt, mp2.outputs["Vector"], scale=48.0, detail=5.0, rough=0.62)
    col = _ramp(nt, stem.outputs["Fac"],
                [(0.34, _hex_mul(base, 0.84)), (0.70, _hex_mul(base, 1.10))])
    # 横向编绳：每 stripe 米一道暗线
    wave = nt.nodes.new("ShaderNodeTexWave")
    wave.wave_type = "BANDS"
    wave.bands_direction = "Y"
    wave.inputs["Scale"].default_value = 1.0 / max(stripe, 0.01)
    nt.links.new(vec, wave.inputs["Vector"])
    rc = _ramp(nt, wave.outputs["Fac"],
               [(0.00, _hex_mul(base, 0.72)), (0.18, "#FFFFFF")])
    c = _mul(nt, col, rc, 0.7)
    nrm = _bump(nt, stem.outputs["Fac"], 0.30, 0.003)
    nt.links.new(c, b.inputs["Base Color"])
    nt.links.new(nrm, b.inputs["Normal"])
    _set(b, rough=0.92, spec=0.14)
    m.diffuse_color = srgb(base)
    return m
