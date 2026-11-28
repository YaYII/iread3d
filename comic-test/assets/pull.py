# -*- coding: utf-8 -*-
"""
从素材库里"取件"—— 一行拿一件，不用再重跑整镜。

    import pull
    boat = pull.add("boat_wooden", at=(0.0, -3.0, 0.0), rot=(0, 0, 0.35))
    pull.add("umbrella_oilpaper", at=(1.2, 0.4, 0.0))

    pull.list_all()          # 有什么
    pull.where("boat_wooden")  # 这件多大、原点在哪、能不能动

原理：每件资产是一个 assets/blend/<id>.blend，里面只有一个叫 "Collection"
的集合，装着这件东西的全部物体（父级空物体也算）。所以 append 那个集合
就等于把整件东西原样搬过来，材质跟着来，不用管材质路径。

append 的坑：Blender 每次 append 集合都会在场景里新建一个 "Collection.001"
并链到 Scene Collection 下。这里 append 完立刻把物体搬到目标集合、然后把这个
临时集合删掉 —— 否则一个镜头里拼十件东西，大纲里就多十个空集合。
"""
import bpy
import os
import sys
import json
from mathutils import Vector

HERE = os.path.dirname(os.path.abspath(__file__))
BLEND = os.path.join(HERE, "blend")
META = os.path.join(HERE, "library.json")
LIBDIR = os.path.join(HERE, "lib")
if LIBDIR not in sys.path:
    sys.path.insert(0, LIBDIR)

import humanoid                                        # noqa: E402  （要 LIBDIR 先进 sys.path）


def _meta():
    if not os.path.exists(META):
        return {}
    with open(META) as f:
        return {e["id"]: e for e in json.load(f)["assets"]}


def list_all(cat=None):
    """按类打印。cat=None 打全部。顺类序跟 library.CATS 一致，不是按拼音。"""
    import library as lb
    order = {c: i for i, c in enumerate(lb.CATS)}
    for e in sorted(_meta().values(), key=lambda e: (order.get(e.get("cat"), 99), e["id"])):
        if cat and e.get("cat") != cat:
            continue
        has = "blend" if os.path.exists(os.path.join(BLEND, e["id"] + ".blend")) else "  —  "
        print("%-6s %-20s %-26s %s" % (has, e["id"], e.get("cn", ""), e.get("status", "")))


def where(aid):
    e = _meta().get(aid)
    if not e:
        raise KeyError("素材库里没有 %r，先 pull.list_all() 看看" % aid)
    print("%s  %s" % (aid, e.get("cn")))
    print("  源码   %s" % e.get("src"))
    print("  调用   %s" % e.get("call"))
    print("  尺寸   %s" % (e.get("bbox") and " × ".join("%.2f" % v for v in e["bbox"]) or e.get("size")))
    print("  原点   %s   朝向 %s" % (e.get("origin"), e.get("facing")))
    print("  可动   %s" % e.get("motion"))
    print("  用在   %s" % e.get("used"))
    if e.get("note"):
        print("  注意   %s" % e["note"])
    return e


def add(aid, at=(0.0, 0.0, 0.0), rot=(0.0, 0.0, 0.0), scale=1.0,
        coll=None, group=True):
    """把一件资产拼进当前场景，返回新加的**根**物体列表。

    at/rot/scale 给的是整件资产的原点 —— 也就是登记表里 origin 那一栏。
    group=True 会额外建一个空物体当把手，动它就整件跟着动；
    group=False 直接返回资产自己的根（船这种只有一个物体时更好用）。
    """
    path = os.path.join(BLEND, aid + ".blend")
    if not os.path.exists(path):
        raise IOError("没有 %s —— 先跑 assets/make_asset.py -- %s" % (path, aid))

    before = set(bpy.data.objects)
    before_coll = set(bpy.data.collections)
    bpy.ops.wm.append(filepath=path,
                      directory=os.path.join(path, "Collection"),
                      filename="Collection")
    new = [o for o in bpy.data.objects if o not in before]
    if not new:
        raise RuntimeError("append 了 %s 但没拿到物体" % aid)

    # 目标集合
    if coll is None:
        coll = bpy.context.scene.collection
    for o in new:
        for c in list(o.users_collection):
            c.objects.unlink(o)
        coll.objects.link(o)
    # 收拾 append 留下的临时集合
    for c in [c for c in bpy.data.collections if c not in before_coll]:
        if not c.objects and not c.children:
            bpy.data.collections.remove(c)

    roots = [o for o in new if o.parent is None or o.parent not in new]

    if not group:
        for o in roots:
            o.location = Vector(at) + o.location
            o.rotation_euler = [a + b for a, b in zip(o.rotation_euler, rot)]
            o.scale = (scale, scale, scale)
        return roots

    # 把手的名字要带 _root：直接叫 aid 的话会和资产本体重名，
    # 最后变成 "boat_wooden" + "boat_wooden.001"，大纲里分不清谁是把手
    e = bpy.data.objects.new(aid + "_root", None)
    e.empty_display_size = 0.25
    e.empty_display_type = "PLAIN_AXES"
    coll.objects.link(e)
    e.location = Vector(at)
    e.rotation_euler = rot
    e.scale = (scale, scale, scale)
    for o in roots:
        keep = o.matrix_world.copy()
        o.parent = e
        o.matrix_parent_inverse = e.matrix_world.inverted()
        o.matrix_world = keep
    return [e]


def pose(roots, spec):
    """给自己的基模摆姿势。roots 是 add() 的返回值。

    spec 形如 [("upper_arm.R", (1,0,0), -72), ("forearm.R", (1,0,0), -60)]
    角度是**绕世界轴**的度数，同一条骨多轴会自动累乘（不会互相覆盖）。
    """
    arm = None
    for o in roots:
        if o.type == "ARMATURE":
            arm = o
        for ch in o.children_recursive:
            if ch.type == "ARMATURE":
                arm = ch
    if arm is None:
        raise RuntimeError("这组物体里没有骨架")
    humanoid.apply_pose(arm, spec)
    return arm
