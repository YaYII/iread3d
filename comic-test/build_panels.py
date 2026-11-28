import bpy
import bmesh
import math
import os
import random
from mathutils import Vector

PANEL = os.environ.get("PANEL", "1")
OUTDIR = "/Users/yingyang/Documents/project/workbudyy/iread/comic-test/out"
os.makedirs(OUTDIR, exist_ok=True)

# ---------------- palette ----------------
PAPER = "#E9E1CE"
INK = "#20272A"
INK_SOFT = "#3A464A"
INDIGO = "#2E4C60"
INDIGO_L = "#7C97A6"
OCHRE = "#8A5A3A"
WARM = "#E7B76A"


def srgb(hexstr, alpha=None):
    h = hexstr.lstrip("#")
    vals = [int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4)]
    lin = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in vals]
    return tuple(lin) + ((alpha,) if alpha is not None else ())


def mat(name, hexcol, rough=0.95, emit=0.0):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    b = m.node_tree.nodes.get("Principled BSDF")
    b.inputs["Base Color"].default_value = srgb(hexcol, 1.0)
    b.inputs["Roughness"].default_value = rough
    for key in ("Specular IOR Level", "Specular"):
        if key in b.inputs:
            b.inputs[key].default_value = 0.04
    if emit > 0:
        for key in ("Emission Color", "Emission"):
            if key in b.inputs:
                b.inputs[key].default_value = srgb(hexcol, 1.0)
        if "Emission Strength" in b.inputs:
            b.inputs["Emission Strength"].default_value = emit
    return m


def grad_mat(name, hex_bottom, hex_top, z0, z1):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    nt = m.node_tree
    bsdf = nt.nodes.get("Principled BSDF")
    bsdf.inputs["Roughness"].default_value = 1.0
    for key in ("Specular IOR Level", "Specular"):
        if key in bsdf.inputs:
            bsdf.inputs[key].default_value = 0.02
    tc = nt.nodes.new("ShaderNodeTexCoord")
    sep = nt.nodes.new("ShaderNodeSeparateXYZ")
    mr = nt.nodes.new("ShaderNodeMapRange")
    mr.inputs["From Min"].default_value = z0
    mr.inputs["From Max"].default_value = z1
    ramp = nt.nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.elements[0].color = srgb(hex_bottom, 1.0)
    ramp.color_ramp.elements[1].color = srgb(hex_top, 1.0)
    nt.links.new(tc.outputs["Object"], sep.inputs["Vector"])
    nt.links.new(sep.outputs["Z"], mr.inputs["Value"])
    nt.links.new(mr.outputs["Result"], ramp.inputs["Fac"])
    nt.links.new(ramp.outputs["Color"], bsdf.inputs["Base Color"])
    return m


def look_at(ob, target):
    d = Vector(target) - ob.location
    ob.rotation_euler = d.to_track_quat("-Z", "Y").to_euler()


def sphere(name, loc, scale, m, rot=(0, 0, 0), seg=48, ring=24):
    bpy.ops.mesh.primitive_uv_sphere_add(segments=seg, ring_count=ring, radius=1.0, location=loc)
    ob = bpy.context.object
    ob.name = name
    ob.scale = scale
    ob.rotation_euler = rot
    ob.data.materials.append(m)
    for p in ob.data.polygons:
        p.use_smooth = True
    return ob


def cube(name, loc, scale, m, rot=(0, 0, 0)):
    bpy.ops.mesh.primitive_cube_add(size=1.0, location=loc)
    ob = bpy.context.object
    ob.name = name
    ob.scale = scale
    ob.rotation_euler = rot
    ob.data.materials.append(m)
    return ob


def cyl(name, loc, radius, depth, m, rot=(0, 0, 0), verts=24):
    bpy.ops.mesh.primitive_cylinder_add(vertices=verts, radius=radius, depth=depth, location=loc)
    ob = bpy.context.object
    ob.name = name
    ob.rotation_euler = rot
    ob.data.materials.append(m)
    for p in ob.data.polygons:
        p.use_smooth = True
    return ob


def cone(name, loc, r1, r2, depth, m, rot=(0, 0, 0), verts=40):
    bpy.ops.mesh.primitive_cone_add(vertices=verts, radius1=r1, radius2=r2, depth=depth, location=loc)
    ob = bpy.context.object
    ob.name = name
    ob.rotation_euler = rot
    ob.data.materials.append(m)
    for p in ob.data.polygons:
        p.use_smooth = True
    return ob


def boat(name, loc, L, W, D, m, rot=(0, 0, 0), rings=16, sides=9):
    me = bpy.data.meshes.new(name)
    bm = bmesh.new()
    secs = []
    for i in range(1, rings):
        t = i / rings
        x = -L / 2 + L * t
        k = math.sin(math.pi * t) ** 0.42
        w = (W / 2) * k
        sheer = D * 0.55 + D * 0.45 * (1 - k) ** 2
        ring = []
        for j in range(sides):
            a = math.pi * j / (sides - 1)
            y = -w * math.cos(a)
            z = sheer - (sheer + D) * math.sin(a) ** 0.85
            ring.append(bm.verts.new((x, y, z)))
        secs.append(ring)
    for i in range(len(secs) - 1):
        for j in range(sides - 1):
            bm.faces.new((secs[i][j], secs[i][j + 1], secs[i + 1][j + 1], secs[i + 1][j]))
    tip_b = bm.verts.new((-L / 2, 0, D * 0.75))
    tip_s = bm.verts.new((L / 2, 0, D * 0.75))
    for j in range(sides - 1):
        bm.faces.new((tip_b, secs[0][j + 1], secs[0][j]))
        bm.faces.new((tip_s, secs[-1][j], secs[-1][j + 1]))
    bm.normal_update()
    bm.to_mesh(me)
    bm.free()
    ob = bpy.data.objects.new(name, me)
    ob.location = loc
    ob.rotation_euler = rot
    bpy.context.scene.collection.objects.link(ob)
    ob.data.materials.append(m)
    for p in ob.data.polygons:
        p.use_smooth = True
    return ob


def rain(name, count, x_range, y_range, z_range, width=0.006, m=None, face_y=1.0):
    me = bpy.data.meshes.new(name)
    bm = bmesh.new()
    random.seed(7)
    for _ in range(count):
        x = random.uniform(*x_range)
        y = random.uniform(*y_range)
        z = random.uniform(*z_range)
        h = random.uniform(0.22, 0.55)
        v = [bm.verts.new((x - width, y, z)), bm.verts.new((x + width, y, z)),
             bm.verts.new((x + width, y, z - h)), bm.verts.new((x - width, y, z - h))]
        bm.faces.new(v)
    bm.to_mesh(me)
    bm.free()
    ob = bpy.data.objects.new(name, me)
    bpy.context.scene.collection.objects.link(ob)
    if m:
        ob.data.materials.append(m)
    return ob


bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene

M_INK = mat("ink", INK)
M_INK_SOFT = mat("ink_soft", INK_SOFT)
M_INDIGO = mat("indigo", INDIGO)
M_INDIGO_L = mat("indigo_l", INDIGO_L)
M_OCHRE = mat("ochre", OCHRE)
M_PAPER = mat("paper", PAPER)


def setup_world(color=PAPER, strength=1.0):
    w = bpy.data.worlds.new("W")
    scene.world = w
    w.use_nodes = True
    bg = w.node_tree.nodes.get("Background")
    bg.inputs["Color"].default_value = srgb(color, 1.0)
    bg.inputs["Strength"].default_value = strength


def setup_light(energy=2.0, rot=(50, 0, -30), color="#FFF7E8", angle=25):
    bpy.ops.object.light_add(type="SUN", location=(0, 0, 10))
    s = bpy.context.object
    s.data.energy = energy
    s.data.angle = math.radians(angle)
    s.data.color = srgb(color)
    s.rotation_euler = (math.radians(rot[0]), math.radians(rot[1]), math.radians(rot[2]))
    return s


def setup_camera(loc, target, lens=60):
    bpy.ops.object.camera_add(location=loc)
    cam = bpy.context.object
    cam.data.lens = lens
    look_at(cam, target)
    scene.camera = cam
    return cam


def make_paper_image():
    import numpy as np
    W = scene.render.resolution_x
    H = scene.render.resolution_y
    rng = np.random.default_rng(11)
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    blotch = (0.018 * np.sin(xx / 143.0 + 0.7) * np.sin(yy / 97.0 + 1.3)
              + 0.014 * np.sin(xx / 61.0 - 2.1) * np.sin(yy / 233.0 + 0.4)
              + 0.010 * np.sin((xx + yy) / 37.0))
    grain = rng.normal(0.0, 0.030, (H, W)).astype(np.float32)
    v = np.clip(1.0 + blotch + grain, 0.86, 1.10)
    px = np.empty((H, W, 4), dtype=np.float32)
    px[..., 0] = v * 1.000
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
        mix.inputs[0].default_value = 0.85
        a_in, b_in, out_sock = mix.inputs[1], mix.inputs[2], mix.outputs[0]
    except Exception:
        mix = nodes.new("ShaderNodeMix")
        mix.data_type = "RGBA"
        mix.blend_type = "MULTIPLY"
        mix.inputs[0].default_value = 0.85
        a_in, b_in, out_sock = mix.inputs[6], mix.inputs[7], mix.outputs[2]
    out = nodes.new("NodeGroupOutput")
    links.new(rl.outputs["Image"], a_in)
    links.new(tex.outputs["Image"], b_in)
    links.new(out_sock, out.inputs[0])


def setup_render(name, samples=32):
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.samples = samples
    scene.cycles.use_denoising = True
    scene.cycles.max_bounces = 3
    scene.render.resolution_x = 1600
    scene.render.resolution_y = 1067
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    scene.render.filepath = os.path.join(OUTDIR, name)
    try:
        scene.view_settings.view_transform = "Standard"
        scene.view_settings.look = "None"
    except Exception:
        pass
    add_paper_overlay()


# =====================================================================
if PANEL == "1":
    setup_world(PAPER, 1.05)
    setup_light(1.5, (58, 0, -22))
    m_water = bpy.data.materials.new("water")
    m_water.use_nodes = True
    _b = m_water.node_tree.nodes.get("Principled BSDF")
    _b.inputs["Base Color"].default_value = srgb("#9BA79C", 1.0)
    _b.inputs["Roughness"].default_value = 0.16
    for _k in ("Specular IOR Level", "Specular"):
        if _k in _b.inputs:
            _b.inputs[_k].default_value = 0.55
    m_far = mat("far", "#9FB0B2")
    m_m1 = mat("m1", "#7B8F96")
    m_m2 = mat("m2", "#98A9AC")
    m_m3 = mat("m3", "#B4C1C0")
    m_rain = mat("rain", "#8FA0A2", emit=0.35)
    m_mist = mat("mist", "#E9E1CE", rough=1.0)

    bpy.ops.mesh.primitive_plane_add(size=400, location=(0, 60, 0))
    bpy.context.object.data.materials.append(m_water)

    sphere("m_far_edge", (0, 150, -2.0), (120.0, 24.0, 3.2), m_m3)
    sphere("m1", (-14, 132, -2.6), (62.0, 20.0, 9.5), m_m1)
    sphere("m0", (24, 145, -3.0), (70.0, 22.0, 11.0), m_m2)
    sphere("m2", (38, 118, -2.4), (50.0, 18.0, 7.0), m_m3)
    sphere("m3", (-52, 108, -2.2), (42.0, 16.0, 6.2), m_m2)
    sphere("bank", (6, 62, -1.4), (34.0, 7.0, 1.5), m_far)

    haze = mat("haze", PAPER)
    haze.node_tree.nodes["Principled BSDF"].inputs["Alpha"].default_value = 0.55


    boats = [(-3.2, 2.0, 0.0, 4.3, 1.18, 0.46, 0.10),
             (2.4, 7.6, 0.0, 3.5, 0.98, 0.40, -0.24),
             (6.8, 13.2, 0.0, 3.0, 0.86, 0.34, 0.32)]
    for i, (x, y, z, L, W, D, rz) in enumerate(boats):
        boat(f"boat_{i}", (x, y, z), L, W, D, M_INK, rot=(0, 0, rz))
        px = x - (L / 2 + 0.35) * math.cos(rz)
        py = y + (L / 2 + 0.35) * math.sin(rz)
        cyl(f"post_{i}", (px, py, 0.55), 0.045, 1.10, M_INK, verts=10)
        a = Vector((x - (L / 2 - 0.1) * math.cos(rz), y + 0.05, D * 0.7))
        b = Vector((px, py, 1.02))
        d = b - a
        ob = cyl(f"rope_{i}", ((a.x + b.x) / 2, (a.y + b.y) / 2, (a.z + b.z) / 2),
                 0.010, d.length, M_INK, verts=6)
        ob.rotation_mode = "QUATERNION"
        ob.rotation_quaternion = d.to_track_quat("Z", "Y")

    rain("rain", 700, (-8, 8), (-6, 18), (0.2, 7.5), 0.0035, m_rain)
    setup_camera((0.2, -6.6, 1.30), (-0.4, 14, 1.30), 46)
    setup_render("p1.png")

# =====================================================================
elif PANEL == "2":
    setup_world(PAPER, 0.95)
    setup_light(2.0, (52, 0, -32))
    m_wall = mat("wall", "#DCD3BE")
    m_ground = mat("ground", "#C4BBA6")
    m_um = mat("umbrella", INDIGO)
    m_um2 = mat("umbrella2", "#3A5D73")
    m_wood = mat("wood", "#7A5B40")
    m_rain = mat("rain", "#8FA0A2", emit=0.30)

    cube("wall", (0, 5.2, 3.0), (40, 0.4, 6.4), m_wall)
    cube("ground", (0, 0, -0.05), (40, 14, 0.1), m_ground)


    umbrellas = [(-1.75, 2.20, 1.02, -0.34, 0.54), (-1.02, 2.16, 0.98, -0.30, 0.52),
                 (-0.30, 2.22, 1.04, -0.36, 0.55), (1.05, 2.18, 1.00, -0.31, 0.53),
                 (1.72, 2.24, 1.05, -0.35, 0.54)]
    for i, (x, y, z, rx, r) in enumerate(umbrellas):
        mm = m_um if i % 2 == 0 else m_um2
        cone(f"um_{i}", (x, y, z), r, 0.02, 0.30, mm, rot=(rx, 0, 0), verts=64)
        cyl(f"handle_{i}", (x, y + 0.10, z * 0.5), 0.015, z, m_wood, verts=8)

    sx = 0.92
    cone("robe", (sx, 3.05, 0.50), 0.26, 0.13, 0.98, M_INK, verts=40)
    sphere("head", (sx, 3.02, 1.09), (0.105, 0.10, 0.115), M_INK)
    sphere("bun", (sx, 3.12, 1.17), (0.05, 0.045, 0.045), M_INK)
    cyl("arm_l", (sx - 0.20, 2.94, 0.66), 0.045, 0.46, M_INK, rot=(0.55, 0, 0.12), verts=10)
    cyl("arm_r", (sx + 0.20, 2.94, 0.66), 0.045, 0.46, M_INK, rot=(0.55, 0, -0.12), verts=10)

    rain("rain", 520, (-5, 5), (-3, 3), (0.3, 5.2), 0.0022, m_rain)
    setup_camera((0.10, -3.1, 1.20), (-0.28, 2.4, 0.95), 48)
    setup_render("p2.png")

# =====================================================================
elif PANEL == "3":
    setup_world(PAPER, 0.95)
    setup_light(2.1, (54, 0, -34))
    m_ground = mat("ground", "#BCB3A0")
    m_um = mat("umbrella", INDIGO)
    m_wood = mat("wood", "#6E5138")
    m_rain = mat("rain", "#8FA0A2", emit=0.28)

    bpy.ops.mesh.primitive_plane_add(size=40, location=(0, 0, 0))
    bpy.context.object.data.materials.append(m_ground)

    cone("um", (0, 0.35, 1.06), 0.62, 0.015, 0.34, m_um, rot=(-0.12, 0, 0.05), verts=64)
    cyl("handle", (0, 0.38, 0.53), 0.014, 1.06, m_wood, verts=8)
    cyl("tip", (0, 0.38, 1.27), 0.022, 0.10, m_wood, verts=8)

    for i, (rx, ry, rr, dz) in enumerate([(0.30, 0.05, 0.10, 0.0), (-0.28, 0.12, 0.09, 0.0), (0.05, -0.20, 0.07, 0.02)]):
        cyl(f"ripple_{i}", (rx, 0.5 + ry, 0.006 + dz), rr, 0.004, m_ground, verts=32)

    rain("rain", 760, (-3.2, 3.2), (-1.6, 3.0), (0.2, 4.2), 0.0024, m_rain)
    setup_camera((1.35, -2.55, 1.72), (-0.05, 0.35, 0.92), 55)
    setup_render("p3.png")

# =====================================================================
elif PANEL == "4":
    setup_world("#131A1C", 1.0)
    m_table = mat("table", "#4E3B2A")
    m_paper = mat("paper_sheet", "#E8DEC6")
    m_celadon = mat("celadon", "#93B7AC", rough=0.3)
    m_warm = mat("lamp_core", "#F2C98E", emit=2.2)
    m_ink = mat("ink", "#241F19")
    m_rain = mat("rain", "#7E9599", emit=0.5)

    cube("table", (0, 0.1, 0.42), (2.2, 1.3, 0.07), m_table)
    cube("edge", (0, -0.48, 0.30), (2.2, 0.10, 0.16), m_table)

    cyl("lamp_base", (0.62, 0.32, 0.47), 0.10, 0.04, m_celadon, verts=40)
    bpy.ops.mesh.primitive_uv_sphere_add(segments=40, ring_count=24, radius=1.0, location=(0.62, 0.32, 0.64))
    shade = bpy.context.object
    shade.scale = (0.115, 0.115, 0.155)
    shade.data.materials.append(m_warm)
    for p_ in shade.data.polygons:
        p_.use_smooth = True

    bpy.ops.object.light_add(type="POINT", location=(0.62, 0.32, 0.66))
    lp = bpy.context.object
    lp.data.energy = 26
    lp.data.color = srgb("#FFC182")
    lp.data.shadow_soft_size = 0.09

    bpy.ops.object.light_add(type="AREA", location=(-0.9, -1.0, 1.3))
    fill = bpy.context.object
    fill.data.energy = 12
    fill.data.size = 1.6
    fill.data.color = srgb("#8FA6B8")
    look_at(fill, (0.0, 0.2, 0.5))

    cube("book_l", (-0.32, 0.16, 0.475), (0.50, 0.66, 0.010), m_paper, rot=(0, 0.05, -0.10))
    cube("book_r", (0.14, 0.16, 0.475), (0.44, 0.66, 0.010), m_paper, rot=(0, -0.05, -0.10))
    cyl("brush", (-0.70, 0.42, 0.49), 0.011, 0.44, m_ink, rot=(0, 1.42, 0.30), verts=10)

    rain("rain_night", 220, (-2.4, 1.8), (1.6, 3.4), (0.2, 2.2), 0.0035, m_rain)
    setup_camera((-0.34, -1.45, 1.10), (0.18, 0.24, 0.52), 46)
    setup_render("p4.png", samples=48)

bpy.ops.wm.save_as_mainfile(filepath=os.path.join(OUTDIR, f"panel{PANEL}.blend"))
print("BUILD OK", PANEL)
bpy.ops.render.render(write_still=True)
print("RENDERED", scene.render.filepath)
