# -*- coding: utf-8 -*-
"""
素材库登记表。

为什么要有这个文件
------------------
《青灯渡异录》全片 30 多件模型都是 film.py 里现场用 bpy/bmesh 搭的，
但除了人体，其余**一件都没被单独导出过** —— 想用某条船，只能把整镜渲一遍。
于是每做一个新镜头，都要重新发现"船已经有了"。

这里做的是一份**声明式目录**：每件模型一条记录，写清楚它在哪、怎么调、
多大、朝哪、能不能动、进过哪个镜头。`make_asset.py` 按 id 把它导出成
assets/blend/<id>.blend，之后任何工程 delete-all → append 就能用。

字段
----
id       唯一名（英文，`类型_特征`）
cn       中文名
cat      分类：角色 / 载具 / 建筑 / 道具 / 自然 / 特效 / 光环境
src      源码位置 `文件:行 函数()`
call     调用签名（照抄函数定义，不猜）
size     大致包围盒 (x, y, z) 米；None = 还没量
facing   朝向
origin   原点位置
mats     材质来源
motion   可动性
used     出现在哪个镜头
status   ready = 已能单独导出；inline = 只存在于镜头分支里，需要先抽成函数
build    给 make_asset.py 的构造表达式（只有 ready 才有）
"""

CAM = "机位/参数，不是几何"
NO_GEO = "无独立几何"

LIB = [
    # ============================ 角色 ============================
    dict(id="human_male_175", cn="成年男性人体基模（22 骨可动）", cat="角色",
         src="assets/lib/humanoid.py:build()",
         call="hu.build(H=1.750, name='human', hair=True, use_eyes=True, voxel=0.0026)",
         size=(0.47, 0.30, 1.75), facing="-Y", origin="脚底中心, z=0",
         mats=["look.skin('skin_body')", "look.hair('hair_short')",
               "look.plain('eye_white'/'eye_iris')"],
         motion="22 根骨 + 距离权重蒙皮；6 种预设姿势 stand/umbrella/lantern/stride/bow/reach",
         used="尚未接回 film.py；s2 老人、s1 船夫的替换件",
         status="ready",
         build='hu.build(H=1.750, name="human_male_175", hair=True, use_eyes=True, voxel=0.0026)',
         note="7.5 头身。体素 2.6 mm 融合成一个连续表面；手指、趾缝、睑裂都靠这个尺度活下来。"),

    dict(id="old_man_kneel", cn="跪坐老人（汉服，可选白须）", cat="角色",
         src="film.py:918 hanfu()",
         call="film.hanfu(prefix, base, facing=0.0, s=1.0, beard=True)",
         size=(0.95, 0.80, 1.05), facing="本地 -Y", origin="落地点 base",
         mats=["film.figure_mats()"],
         motion="无骨骼（整件是静态网格，抬手要另加）",
         used="s2 船首老人、s6 听雨老人",
         status="ready",
         build='film.hanfu("old_man", (0, 0, 0), 0.0, 1.0, True)',
         note="下裙 18 道褶，环向采样 96。袖口/腰带/领口的材质槽有 bug（继承了木头），见清单末尾。"),

    # ============================ 载具 ============================
    dict(id="boat_wooden", cn="木船（可带竹编船篷）", cat="载具",
         src="film.py:483 boat()",
         call="film.boat(name, loc, L, W, D, m, rot=(0,0,0), rings=18, sides=9, gear=True, canopy=False, lantern=False)",
         size=(6.28, 1.97, 2.04), facing="-Y 船头",
         origin="舷弧基线中线（龙骨在 z=-D，不是 0）",
         mats=["film.wood_mats() 三色木材", "film.M_INK", "look.paper（篷）"],
         motion="整体成组 → 浮动关键帧；漂船另加旋转",
         used="s1 渡口（三条：待渡/在渡/已渡）",
         status="ready",
         build='film.boat("boat_wooden", (0, 0, 0), 6.2, 1.9, 0.95, film.M_INK, '
               'canopy=True, lantern=True)',
         note="壳体+压条+护舷木+座板+船底板+橹+系缆桩全在一个网格里，因为要整体做浮动。"),

    dict(id="boat_small", cn="小划子（无篷无灯）", cat="载具",
         src="film.py:483 boat()",
         call="同上，L 3.4 / canopy=False",
         size=(3.45, 1.30, 1.14), facing="-Y",
         origin="舷弧基线中线（龙骨在 -D）",
         mats=["film.wood_mats()"], motion="同 boat_wooden",
         used="s3 夜渡背景", status="ready",
         build='film.boat("boat_small", (0, 0, 0), 3.4, 1.25, 0.62, film.M_INK, '
               'rings=14, sides=8, canopy=False, lantern=False)'),

    # ============================ 道具 ============================
    dict(id="umbrella_oilpaper", cn="油纸伞（可撑开/收拢/立地）", cat="道具",
         src="film.py:750 umbrella()",
         call="film.umbrella(name, base, h, r, canopy_h, m_canopy, m_rib, m_wood, m_rope, "
              "rot=(0,0,0), ribs=12, closed=False, stand=False)",
         size=(1.30, 1.30, 2.25), facing="绕 Z 由 rot 定", origin="伞柄落地点 base",
         mats=["look.paper（伞面）", "木材", "绳索"], motion="无骨骼；rot 绕落地点转",
         used="s1 船夫、s2 老人、s5 岸边",
         status="ready",
         build='film.umbrella("umbrella", (0, 0, 0), 1.95, 0.62, 0.30, '
               'look.oiled_paper("umb_paper", trans_tint="#D9C39B", translucency=0.24, backlight=0.30), '
               'look.plain("umb_rib", "#3A3024", rough=0.88), '
               'look.plain("umb_pole", "#4A3B2A", rough=0.84), '
               'look.plain("umb_rope", "#6B5B44", rough=0.9), ribs=12, stand=True)',
         note="h 是伞面中心离地高度；倾斜必须绕 base 转，否则伞会连柄一起飘在半空。"),

    dict(id="umbrella_held", cn="油纸伞（手持版，无落地环）", cat="道具",
         src="film.py:750 umbrella()",
         call="同 umbrella_oilpaper，但 stand=False",
         size=(1.25, 1.25, 2.20), facing="伞面朝上", origin="伞柄末端",
         mats=["look.oiled_paper（伞面）", "木材"], motion="无骨骼；挂到手上后随臂动",
         used="s2 老人撑伞（配 humanoid 的 umbrella 姿势）",
         status="ready",
         build='film.umbrella("umbrella", (0, 0, 0), 1.95, 0.62, 0.30, '
               'look.oiled_paper("umb_paper", trans_tint="#D9C39B", translucency=0.24, backlight=0.30), '
               'look.plain("umb_rib", "#3A3024", rough=0.88), '
               'look.plain("umb_pole", "#4A3B2A", rough=0.84), '
               'look.plain("umb_rope", "#6B5B44", rough=0.9), ribs=12)',
         note="伞柄末端到伞面中心是 1.95 m。手里的握点大约在末端上方 1.28 m，"
              "所以 pull.add 时用 grip - (0,0,1.28)。"),

    dict(id="lantern_bamboo", cn="竹骨灯笼（自发光）", cat="道具",
         src="film.py SM_GLOW / s2 分支（inline）",
         call="无独立函数：s2 里内联搭建，含竹骨、纸罩、顶盖、提梁",
         size=(0.26, 0.26, 0.42), facing="—", origin="灯笼底",
         mats=["look.paper + 自发光（>1 会糊白，实测要压住）"],
         motion="随父级提梁摆动", used="s2 全片主光、s3 河面漂灯",
         status="inline",
         note="要复用必须先抽成 build_lantern()。自发光强度参数目前被忽略（传了没用）。"),

    dict(id="stele", cn="石碑（含碑座、碑额、刻字槽）", cat="道具",
         src="film.py s1 分支（inline）",
         call="无独立函数：渡口场景里内联",
         size=(0.55, 0.28, 1.45), facing="—", origin="碑座底 z=0",
         mats=["石材（look.grain/weather）"], motion="静态", used="s1 渡口标志物",
         status="inline"),

    dict(id="dock_post", cn="渡口灯柱 / 系船桩", cat="道具",
         src="film.py:1712 moor() + s1 内联灯柱",
         call="film.moor(x, y, L, rz, D=0.46) 只做系缆，桩体另建",
         size=(0.16, 0.16, 1.70), facing="—", origin="地面 z=0",
         mats=["木材", "绳索"], motion="静态", used="s1 渡口",
         status="inline", note="moor() 已知 bug：缆绳点用的是 0.05，不是船的 D —— 靠泊有缝。"),

    dict(id="oar", cn="橹 / 船桨", cat="道具",
         src="film.py:729 rod() 组合 / boat(gear=True) 内建",
         call="film.rod(name, p0, p1, r, m, verts=8, parent=None)",
         size=(2.4, 0.08, 0.08), facing="沿 p0→p1", origin="p0",
         mats=["木材"], motion="随船；划动需单独打关键帧", used="s1 / s3",
         status="ready", build='film.rod("oar", (0, 0, 0), (2.3, 0.1, 0.15), 0.03, film.M_INK)'),

    dict(id="railing_post", cn="石栏望柱 + 栏板", cat="道具",
         src="film.py s5 分支（inline）",
         call="无独立函数：石桥栏板内联，0.86 m 柱子 × 若干，柱头雕球",
         size=(0.18, 0.18, 1.15), facing="沿桥向", origin="地面 z=0",
         mats=["石材"], motion="静态", used="s5 石桥",
         status="inline", note="s5 已知 bug：柱头是临时球，忘删了，桥面会多一颗浮球。"),

    # ============================ 建筑 ============================
    dict(id="house_brick", cn="砖瓦房（墙+檐+窗+门）", cat="建筑",
         src="film.py s1 分支（inline，约 1639~1673）",
         call="无独立函数：s1 岸上建筑群内联；檐口可调 eave()",
         size=(6.0, 4.2, 3.6), facing="—", origin="地面 z=0",
         mats=["砖 / 瓦（look）", "木材"], motion="静态", used="s1 岸上村落",
         status="inline"),

    dict(id="eave_tile", cn="檐口（筒瓦一排+封檐板+滴水）", cat="建筑",
         src="film.py:1571 eave()",
         call="film.eave(name, x0, x1, y, z, m_tile, m_wood, tile_w=0.165, depth=0.62, "
              "rise=0.32, drip=True)",
         size=(3.0, 0.62, 0.42), facing="沿 x0→x1 铺", origin="檐口线",
         mats=["瓦", "木材"], motion="静态", used="s1 房檐、s4 庙檐",
         status="ready",
         build='film.eave("eave", -1.5, 1.5, 0.0, 2.6, '
               'look.plain("tile_dark", "#3F4245", rough=0.80), film.M_INK)',
         note="已知 bug：m_wood 没生效，所有面材质索引都是 0（整条檐口是一色瓦）。"),

    dict(id="stone_bridge", cn="五孔石桥", cat="建筑",
         src="film.py s5 分支（inline）",
         call="无独立函数：桥面平面在 z 2.05 左右，5 个桥墩 x=-7.6..7.6 竖立于河底",
         size=(19.2, 3.0, 2.2), facing="沿 X", origin="桥面中线",
         mats=["石材"], motion="静态", used="s5 全镜",
         status="inline"),

    # ============================ 自然 ============================
    dict(id="ridge_far", cn="远山脊（一道真山脊，非压扁球）", cat="自然",
         src="film.py:1520 ridge()",
         call="film.ridge(name, y, h, m, width=420.0, seed=3, depth=1.35, base_z=-8.0, n=240)",
         size=(420.0, 60.0, 40.0), facing="沿 X 展开", origin="base_z",
         mats=["水墨（按雾衰减混天色）"], motion="静态", used="s1/s2/s3 全部远景",
         status="ready",
         build='film.ridge("ridge_far", 60.0, 26.0, '
               'look.plain("ridge_ink", "#2A3038", rough=0.97))'),

    dict(id="wet_ground", cn="湿泥地（碎石+积水）", cat="自然",
         src="film.py:1631 wet_ground()",
         call="film.wet_ground(size=400, wet='#8C8474', dry='#BDB4A0', radius=2.6)",
         size=(400.0, 400.0, 0.0), facing="水平", origin="z=0",
         mats=["look.mud（积水粗糙度 0.09 — 更低会烧白）"],
         motion="静态", used="s1 渡口地面、s4 泥路",
         status="ready", build='film.wet_ground(size=16.0)',
         note="导出的是一块 16 米样片（水洼和石子看得见）；s1 实际铺 400 米。"),

    dict(id="stone_scatter", cn="散石（几百颗一个网格）", cat="自然",
         src="film.py:1674 scatter_stones()",
         call="film.scatter_stones(prefix, count, xr, yr, rmin=0.018, rmax=0.070, m=None, "
              "seed=7, sink=0.42, flat=0.58, subdiv=1)",
         size=(12.0, 12.0, 0.1), facing="—", origin="地面 z=0",
         mats=["石材"], motion="静态", used="s1 / s4 全部地面",
         status="ready",
         build='film.scatter_stones("stones", 220, (-3.0, 3.0), (-3.0, 3.0))',
         note="xr/yr 是区间元组，不是半径 —— 传 6.0 会在 uniform(*6.0) 上炸。"),

    dict(id="river", cn="河面（带涟漪的水面）", cat="自然",
         src="film.py s3 分支（inline）",
         call="无独立函数：s3 河面在 z=-0.34，反射天光 + 法线扰动（EEVEE 下 SSR 靠法线扰动）",
         size=(60.0, 30.0, 0.0), facing="水平", origin="z=-0.34",
         mats=["水体（粗糙度极低 + 法线扰动）"], motion="涟漪动画",
         used="s3 夜渡", status="inline"),

    # ============================ 特效 ============================
    dict(id="rain", cn="雨丝网格（纺锤形，整体位移循环）", cat="特效",
         src="film.py:1172 rain_mesh() / 1205 rain_anim()",
         call="film.rain_mesh(name, count, xr, yr, zr, width, m, hmin=0.18, hmax=0.42)",
         size=(20.0, 20.0, 8.0), facing="—", origin="空间包围盒",
         mats=["半透明白"], motion="rain_anim 循环下落",
         used="s1 / s2 / s6 全部雨戏",
         status="ready", bg="#33383D",
         build='film.rain_mesh("rain", 1400, (-9.0, 9.0), (-9.0, 9.0), (-0.5, 7.0), '
               '0.003, look.rain_material("rain"))',
         note="必须做成纺锤（上下收尖）。矩形条在 1080p 里只有 1 px 宽，上下是刀切直角。"),

    # ============================ 光环境 ============================
    dict(id="env_rain_dusk", cn="黄昏雨景环境（天光+雾+三灯）", cat="光环境",
         src="film.py:1253 setup_env()",
         call="film.setup_env(preset='rain_dusk', azim=145.0, **kw)",
         size=None, facing="—", origin="—", mats=[CAM], motion=NO_GEO,
         used="s1 / s3 / s6", status="ready", build=None,
         note="这是环境预设不是几何体，make_asset 不导出它，只登记。"),
]


# =====================================================================
CATS = ["角色", "载具", "道具", "建筑", "自然", "特效", "光环境"]


def by_id(i):
    for e in LIB:
        if e["id"] == i:
            return e
    return None


def by_cat(c):
    return [e for e in LIB if e["cat"] == c]


def ready():
    return [e for e in LIB if e["status"] == "ready" and e.get("build")]


def dump():
    return {"version": 1, "project": "青灯渡异录 第一章", "unit": "meter",
            "facing": "-Y", "up": "+Z",
            "defaults": {"engine": "EEVEE", "view": "AgX - Punchy",
                         "materials": "look.py 全程序化，无贴图"},
            "count": len(LIB), "cats": CATS, "assets": LIB}


if __name__ == "__main__":
    import json
    import os
    out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "library.json")
    with open(out, "w") as f:
        json.dump(dump(), f, ensure_ascii=False, indent=2)
    print("WROTE", out, len(LIB), "件")
