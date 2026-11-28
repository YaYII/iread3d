# 资产索引（ASSETS.md）

> 本索引汇总源项目 `assets/CATALOG.md`（**已导出 12 / 20 件**）与 `assets/WORLD.md`（**世界资产目录**）的目录 / 章节，列出本仓库可复用的资产。原始清单由 `assets/make_asset.py` 生成；要改登记请先改 `assets/library.py` 再重跑，别直接改 `CATALOG.md`。

**统一约定**：`1 = 1 米`，`+Z` 向上，角色朝向本地 `−Y`，`+X` 是角色左侧。材质全程序化，无贴图、无外部模型、无 UV 依赖。注意**原点不统一**——取件前务必查下表「原点」一栏（船的原点在舷弧基线、龙骨在 `z=−D`；伞在伞柄落地点；远山 `base_z=−8`）。

---

## 一、单件可取资产（`pull.add(id, ...)`）

下列 12 件已导出为 `assets/blend/<id>.blend`，可直接取用；`add()` 返回 `<id>_root` 把手，动把手整件跟着动。

| 分类 | id | 中文名 | 尺寸 (米) | 原点 | 用在 |
|---|---|---|---|---|---|
| 角色 | `human_male_175` | 成年男性人体基模（22 骨可动） | 0.62×0.31×1.75 | 脚底中心 z=0 | s2 老人 / s1 船夫替换件 |
| 角色 | `old_man_kneel` | 跪坐老人（汉服，可选白须） | 0.65×0.70×1.15 | 落地点 base | s2 船首、s6 听雨 |
| 载具 | `boat_wooden` | 木船（可带竹编船篷） | 6.28×1.97×2.04 | 舷弧基线中线，龙骨 z=−D | s1 渡口三条船 |
| 载具 | `boat_small` | 小划子（无篷无灯） | 3.45×1.30×1.15 | 舷弧基线中线，龙骨 −D | s3 夜渡背景 |
| 道具 | `umbrella_oilpaper` | 油纸伞（撑开/收拢/立地） | 1.25×1.25×2.20 | 伞柄落地点 base | s1/s2/s5 |
| 道具 | `umbrella_held` | 油纸伞（手持，无落地环） | 1.25×1.25×2.19 | 伞柄末端 | s2 老人撑伞；握点在末端上方 1.28 m |
| 道具 | `oar` | 橹 / 船桨 | 2.31×0.16×0.21 | p0 | s1 / s3 |
| 建筑 | `eave_tile` | 檐口（筒瓦一排+封檐板+滴水） | 3.06×0.80×0.47 | 檐口线 | s1 房檐、s4 庙檐 |
| 自然 | `ridge_far` | 远山脊（真山脊，非压扁球） | 420×72.12×29.68 | base_z=−8 | s1/s2/s3 远景 |
| 自然 | `wet_ground` | 湿泥地（碎石+积水） | 16×16×0 | z=0 | s1 渡口地面、s4 泥路 |
| 自然 | `stone_scatter` | 散石（几百颗一个网格） | 5.93×6.02×0.09 | 地面 z=0 | s1 / s4 |
| 特效 | `rain` | 雨丝网格（纺锤形，整体位移循环） | 17.96×17.97×7.88 | 空间包围盒 | s1/s2/s6 全部雨戏 |

### 尚未独立的 8 件（内联在 `film.py` 的 `SHOT` 分支，`status="inline"`）

`lantern_bamboo`（竹骨灯笼，自发光）· `stele`（石碑，含碑座/碑额/刻字槽）· `dock_post`（渡口灯柱/系船桩）· `railing_post`（石栏望柱+栏板）· `house_brick`（砖瓦房）· `stone_bridge`（五孔石桥）· `river`（带涟漪河面）· `env_rain_dusk`（黄昏雨景环境预设，非几何体）。

要复用必须先抽成 `build_lantern()` / `build_stele()` / `build_bridge()` 等函数；按复用价值排序：灯笼 > 石碑 > 石桥 > 街墙 > 账册 > 青瓷灯。

### 取用示例

```python
import sys; sys.path.insert(0, "assets")
import pull
boat = pull.add("boat_wooden", at=(0, -3, 0), rot=(0, 0, 0.35))
pull.add("umbrella_held", at=(1.2, 0.4, 0))
man = pull.add("human_male_175", at=(0.5, 1.0, 0), rot=(0, 0, 3.14))
arm = pull.pose(man, [("clavicle.R",(1,0,0),-14), ("upper_arm.R",(1,0,0),-72)])
```

`humanoid.POSES` 提供六套现成姿势：`stand / umbrella / lantern / stride / bow / reach`。抬臂别超 90°（体素焊死的身体没有腋窝开口）。

---

## 二、世界资产（`WORLD.md` 目录）

世界从同一套资产取用，分四层、不许跨层：`build_world()`（地形+村子+埠头+器物，一次建好）→ `set_time()`（只动太阳/月亮/雾/曝光）→ `shoot()`（只改机位）→ `stage()` / `cue()`（人物只改位置朝向，不换模型）。

| 章节 | 函数 | 产出 |
|---|---|---|
| 2.1 地形 | `river_bed` `bank_near` `world_fields` `world_lane` `world_hills` `ridge` `scatter_stones` `shore_trees` | 河床+水面、岸、水田（湿/半湿/干/茬四档）、驿道、远山、散石、村后树丛 |
| 2.2 建筑 | `shore_village` `eave` `jetty` | 一排临河房子（檐高逐间变化、敞厅/门板/亮窗/屋内灯）、檐口、埠头 |
| 2.3 器物 | `boat` `umbrella` `paper_lantern` `moor` `wet_ground` | 木船（可加篷/桨/锚）、油纸伞、纸灯笼（内置点光 `use_shadow=False`）、系船桩、湿泥 |
| 2.4 人物 | `hanfu` `_person` `_gait` `_stand_hail` `_mix` `_spec` | 汉服人形、站立走位、走路循环/招手/姿态插值、段落谱→逐帧姿态 |
| 2.5 天与天气 | `PRESETS` `setup_env` `rain_mesh` `rain_anim` | `rain_dusk / rain_day / overcast_close / night / dusk_river / card` 六套预设；三层雨 |

**已建成（本轮）**：`creek()` 水口溪汊 · `arch_bridge()` 单孔石拱桥（21 块拱石）· `shrine()` 土地庙 · `grove()` 风水林 · `ancestral_hall()` 祠堂（11×9×4.15）· `world_town()` 乡镇 · `world_farmsteads()` 成列农舍 · `field_hut()` 田寮 · `world_canal()` 引水渠 · `SEASON=flood` 水位季节 · `egret/duck/dog` 动物 · `douli()` 斗笠 · `SHOT=9` 导出 `out/world.glb`（152 物件 / 226 万面 / 141 材质 / 92 MB，回导验证通过）。

> 注：动物（水牛/白鹭/土狗/家鸭）**已撤出画面**——"盒子+椭球"做建筑够用、做动物不够；`ANIMALS=1` 可放回作对照。

### 坐标与尺度（唯一口径）

| 量 | 值 |
|---|---|
| 水面 / 岸顶 / 埠头甲板 | `z=0` / `z=0.150` / `z=0.665` |
| 河岸线 | `edge(x)=4.32+0.60·sin(0.52x+1.05)+0.20·sin(1.78x+0.35)`，水在 `y>edge` |
| 沿河街 / 村子 / 埠头 | `y∈[1.20,4.20]` / `x∈[-44,-9], y∈[-6.4,1.2]` / `x=1.55, y∈[2.90,7.42]` |
| 站立眼高 / 路灯灯心 / 檐口 | 1.55–1.65 / 2.30 / 3.40±0.6 |
| 水位 | 常水 0，汛 +0.42，枯 −0.34 |

---

## 三、室内与家具

按《鲁班经》（王世襄释读，鲁班尺 1 尺=27.5 cm）1:1 制作：八仙桌高 2 尺 5≈0.69 m、长 3 尺 3≈0.91 m、宽 2 尺 4≈0.66 m；脚凳高 5 寸≈0.14 m。

- **房间分配**：正屋明间（条案+八仙桌+两椅+茶具）、东次间后次卧（架子床+衣柜）、西次间后书房（书桌+书架+笔砚）、后堂东主卧（架子床+梳妆台+衣柜）、西厢厨房（灶台+案板+碗架+水缸）、东厢柴房。
- **构造规矩**：开间取奇数 3/5、每间面阔 3–4 m；进深 5–9 檩；穿斗式柱承檩；空斗墙/编竹抹灰、墙脚片石、室内石板；四水归堂；罩/木鬲扇/屏门分隔；下砖上木；漏窗；出檐深。面阔进深是**轴线尺寸**，净宽=轴线−墙厚(0.14 m)−柱半径。
- **架子床**（已抽成 skill `~/.workbuddy/skills/jiangnan-house/scripts/bedding.py`）：床面离地 **70 cm**、两级踏步（0.22/0.34 m）、四柱承尘（总高 2.35 m）、三面直棂围栏、褥厚 1.6 cm、被厚 15.5 cm、半透明帐子（Alpha 0.32，白天只挂后幅与两侧后半段）。`demo_bed.py` 出四视图自检。
- **人形比例尺**（skill `person.py`）：1:1 低模古装人形，七头身 1.75 m，眉眼鼻嘴耳、发髻簪、交领右衽、腰带带尾、衣身竖褶。`ASSET=farmhouse PERSON=1 SHOT=A` 单渲人四视图，`TOUR=1` 走村道→台门→天井→明间→书房→卧室。

---

## 四、材质节点库（`look.py`）

| 函数 | 用途 |
|---|---|
| `limewash`（line 776） | 石灰抹面 |
| `wood`（line 214） | 旧木、家具、梁架 |
| `fabric`（line 1351） | 布幔、衣物 |
| `straw_mat`（line 1390） | 草席、藤席 |
| `plaster_ext`（line 1235） | 外墙：大斑驳 ~1.6/m + 竖向雨痕 0.9 条/m + 勒脚返潮（Generated Z 下沿 18%） |
| `roof_tile`（line 1292） | 瓦：Object Info Random ±14% 深浅 + 细颗粒 Bump + 凹处低频苔痕 |
| `stone_ext`（line 1322） | 石：横向拉长錾痕（Y×0.25）+ 细石渣 + 地脚发黑 |
| `lantern_paper`（line 806） | 灯笼纸罩自发光 |

三种脏的**频率必须算不能凭感觉调**：第一版雨痕 5.4 条/米把整面墙读成竖向木板，真雨痕是半米到一米一道。

---

## 五、已知问题与自检

- **已知 bug**（导出时原样带出）：`hanfu()` 腰带/袖缘/发带被 `_family()` 猜成木头；`mat(emit=)` 自发光被静默忽略（灯笼/雨）；`eave()` 的 `m_wood` 没生效（整条檐口一色瓦）；`moor()` 缆绳点写死 0.05 而非船的 `D`（靠泊有缝）；s5 石桥柱头是忘删的临时球；`railing_post` 桥面多一颗浮球；`umbrella_held` 撑伞握点要减 1.28 m；`stone_scatter` 的 xr/yr 是区间元组不是半径。
- **结构验收**：每件资产必须过转台才算建完——`ASSET=xxx TT=1 SHOT=A` 出一圈 72 帧；四视图（0/90/180/270）看结构，建筑旁放 1.75 m 人作比例尺。已通过农家院（11.4×8.0、91 m²、穿斗七柱三穿）、祠堂、石拱桥、土地庙、纸灯笼、田寮、渔具、油纸伞等的参数级修复。
- **EEVEE 伪影**：屏幕两条明暗带→`use_fast_gi=False`；圈状横纹→`shadow_normal_bias=0.06`；胸口竖带/胯部亮斑→`use_raytracing=False`。
- **自测**：`blender -b --python assets/demo_pull.py`（不 import film.py，只靠 pull 拼一镜）；`ASSET_ONLY=1 blender -b --python film.py`（只加载构建函数）。
