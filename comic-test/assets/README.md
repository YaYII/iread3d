# 素材库

《青灯渡异录》第一章的模型不是一个工程文件，是三十多段搭模型的代码。
它们原来全部锁在 `film.py` 的镜头分支里 —— 想要一条船，只能把整镜渲一遍。
这个目录解决的就是这件事：**每件模型单独成一个文件，一行代码取出来。**

```
assets/
  library.py        声明式登记表（20 条）—— 唯一要手改的地方
  make_asset.py     按 id 导出 blend + 缩略图 + 回填数据 + 写清单
  pull.py           在任意工程里"取件"（append）
  demo_pull.py      自测：不碰 film.py，只靠 pull 拼一个镜头
  lib/humanoid.py   人体基模（22 骨），独立模块
  blend/<id>.blend  导出的资产（12 件）
  renders/          缩略图 + library_sheet.png 联系表
  library.json      机器读的清单（尺寸、中心、物体数都是实测）
  CATALOG.md        人读的清单（分类表 + 每件注意事项）
```

---

## 一、三行拿到一件东西

```python
import sys; sys.path.insert(0, "comic-test/assets")
import pull

boat = pull.add("boat_wooden", at=(0, -3, 0), rot=(0, 0, 0.35))
pull.add("umbrella_held", at=(1.2, 0.4, 0))
man  = pull.add("human_male_175", at=(0.5, 1.0, 0), rot=(0, 0, 3.14))
```

`add()` 返回的是**把手**（一个空物体，名字是 `<id>_root`），动它整件跟着动。

不知道有什么：

```python
pull.list_all()            # 按分类列全部
pull.list_all("载具")      # 只看一类
pull.where("boat_wooden")  # 这件多大、原点在哪、能不能动、有什么坑
```

## 二、人能摆姿势

```python
arm = pull.pose(man, [
    ("clavicle.R",  (1,0,0), -14),      # 锁骨分担一点，肩膀才不塌
    ("upper_arm.R", (1,0,0), -72),
    ("upper_arm.R", (0,0,1),  10),      # 同一条骨多轴会自动累乘
    ("forearm.R",   (1,0,0), -62),
])
grip = arm.matrix_world @ arm.pose.bones["hand.R"].head   # 手上东西就放这儿
```

- 角度是**绕世界轴**的度数，不是欧拉角。同一条骨写三行会累乘（早前版本直接赋值，
  写三条只剩最后一条，撑伞的手臂根本不抬 —— 这是本项目踩过的坑）。
- 22 根骨：`root / hips / spine / chest / neck / head / clavicle.R|L /
  upper_arm / forearm / hand / thigh / shin / foot / toe`
- 抬臂别超 90°。体素焊死的身体没有腋窝开口，抬到 104° 三角肌必塌一个坑，
  腋下会拉出一层薄膜 —— 这是线性蒙皮 + 焊接的硬限制，改权重救不了。
  要更高就把角度分给 `clavicle`。

`humanoid.POSES` 里有六套现成的：`stand / umbrella / lantern / stride / bow / reach`。

## 三、约定（全库统一）

| 项 | 值 |
|---|---|
| 单位 | 米 |
| 上 | +Z |
| 角色朝向 | 本地 −Y |
| +X | 角色的**左侧**（所以 `.R` 骨在 −X） |
| 材质 | 全程序化，无贴图、无外部模型、无 UV 依赖 |

**但原点不统一**，因为模型自己说了算 —— 查 `CATALOG.md` 的「原点」一栏：

- 人物、灯柱、石碑：脚底 / 底座，`z=0`
- 船：**舷弧基线**中线，龙骨在 `z=−D`（放到 `z=0` 会沉下去半个船身）
- 伞：伞柄落地点（`umbrella_held` 是柄末端）
- 远山：`base_z=−8`（所以它的 bbox 最低点是 −8，不是 0）

## 四、加一件新资产

1. `library.py` 里加一条，`build` 字段写一句能跑通的构造表达式：

   ```python
   dict(id="lantern_bamboo", cn="竹骨灯笼", cat="道具",
        src="film.py ...", call="...", size=(0.26,0.26,0.42),
        origin="灯笼底", status="ready",
        build='film.build_lantern("lantern", (0,0,0.42), look.lantern_paper())')
   ```

2. 导出：

   ```bash
   "/Applications/Blender.app/Contents/MacOS/Blender" -b --python assets/make_asset.py -- lantern_bamboo
   ```

   想全量重出（约 1 分钟）：`-- all`；只看有什么：`-- list`。

导出顺序是 **建模型 → 存干净 .blend → 再布灯出缩略图**。
反过来做的话资产文件里会带三盏面光加一块地板，别人引进来第一件事是删灯。

`library.json` 会**合并**回填，不会因为只导一件就把别的件的实测尺寸洗掉。

## 五、还没有单件文件的 8 件

`lantern_bamboo` `stele` `dock_post` `railing_post` `house_brick`
`stone_bridge` `river` `env_rain_dusk`

它们在 `film.py` 的 `SHOT` 分支里内联搭建，`status="inline"`。
要复用必须先抽成函数（`build_lantern()` / `build_stele()` / `build_bridge()` …），
抽一个就能登记一个。按复用价值排序，灯笼 > 石碑 > 石桥 > 街墙 > 账册 > 青瓷灯。

## 六、已知 bug（都在原 film.py 里，导出时原样带出来了）

| 位置 | 问题 |
|---|---|
| `hanfu()` 材质槽 | 腰带 / 袖缘 / 发带被判成木头（`_family()` 按名字猜材质） |
| `mat("lamp_glow", emit=1.12)` | `emit` 参数被 `_look_mat` 静默忽略，自发光没生效 |
| 雨 `emit=0.35` | 同上 |
| `eave()` | `m_wood` 没生效，所有面 `material_index` 都是 0（整条檐口一色瓦） |
| `moor()` | 缆绳点写死 0.05 而不是船的 `D`，靠泊有缝；缆绳也不跟船浮动 |
| `rod()` | 全项目 0 次调用（死代码，只有 `oar` 借它导出） |
| `s5` 石桥 | 柱头是忘删的临时球，桥面会多一颗浮球 |
| 船灯杆 | 在船尾（`−0.36L`），注释写"船头" |

## 七、踩过的坑（改这些文件之前先看）

**EEVEE 三类伪影，都不是几何问题：**

| 症状 | 原因 | 开关 |
|---|---|---|
| 沿屏幕空间两条笔直明暗带 | 快速 GI | `sc.eevee.use_fast_gi = False` |
| 绕肢体一圈圈等间距横纹（像灯芯绒） | 阴影贴图掠射角 acne | `sc.eevee.shadow_normal_bias = 0.06` |
| 胸口竖带 / 胯部硬边矩形亮斑 | 屏幕空间追踪 | `sc.eevee.use_raytracing = False` |

**人体（`lib/humanoid.py`）：**

- 体素必须小于最细特征的一半。手指直径 16 mm、趾缝 7 mm → **2.6 mm**；
  4.2 mm 会把四指熔成一片。
- 平滑要"弱而多轮"：`smooth_factor=0.22, smooth_iters=16`。
  0.55×10 会把整个人抹成肥皂，0.38×4 又留下横纹。
- 五官位移必须在**细分之后**打（`build_head(..., cuts=3)` 先到 2.2 mm 一格）。
  否则 12 mm 高的睑裂落不到格子上，只能用高斯糊成鼓包。
- 眼不是"窝里的球"，是**眼睑鼓包上开一条缝**：睑裂硬边整体后退 8.2 mm，
  眼球退到开口后 3.8 mm。眼白别用白（`#6B5D4F` 才对）。
- 头发壳的边界要埋进皮肤（发际线处半径系数 0.995 = 皮下 0.4 mm）。
  可见发际线是"壳穿透皮肤"的交线，不是壳自己的边。
- `section_ring` 的方位：`a=0` 在 **+X 侧面**，`a=π/2` 正后，`a=3π/2` 正前。
  按"a=0 是正前"写会让左右不对称。

**其他：**

- `bound_box` 要等一次 `view_layer.update()` 才是真值，否则每个物体都报 ±1.0
  （"包围盒 2.00 × 2.00 × 2.03"就是这么量出来的）。
- 缩略图的地板要放在物体自己的最低点，不能一律 `z=0`：
  远山 `base_z=−8`，地板摆 0 会砍掉 8 米，只剩几个山头浮在地平线上。
- append 集合会留下 `Collection.001`，`pull.add` 已经负责搬走物体再删掉它。

## 八、自测

```bash
"/Applications/Blender.app/Contents/MacOS/Blender" -b --python assets/demo_pull.py
```

不 import film.py，只用 `pull` 从三个 blend 里拼出"老人撑伞立在岸边、船泊着、下雨"，
证明取件、摆姿势、把手定位三件事都是通的。产物 `renders/demo_pull.png`。
