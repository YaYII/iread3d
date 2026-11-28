# iread3d · 江南水乡 3D 素材库

这是一个**独立仓库**：从 iRead iOS 项目中拆分出来的 Blender 3D 素材工程，与 iOS 应用代码不再共处一个仓库。源工程位于 `iread/comic-test/`，本仓库只承载可复用的三维资产、材质与生成脚本。

## 这个项目是什么

- **江南水乡动画素材库**：一座沿河列状村落（渡口、石桥、祠堂、农舍、埠头、水田、远山）以及其中的人、船、伞、灯笼、家具。
- **纯程序化生成**：全部用 `bpy` / `bmesh` 在 Blender 里算出来，**没有贴图、没有外部模型、没有 UV 依赖**，每一帧都可以用脚本复现。
- **1:1 米制**：`1 单位 = 1 米`，`+Z` 向上，角色朝向本地 `−Y`；水面 `z=0`，站立眼高 1.55–1.65 m，成年人 1.75 m。资产的实际尺寸、原点和已知问题见 `ASSETS.md`。
- **用途**：作为素材供 DeepSeek 制作视频时取用（镜头、光、水、雨、人物都从同一套资产取，不再为某一条片子另建一个世界）。

## 如何运行

需要 Blender（命令行里 `blender` 指向可执行文件，macOS 上通常是 `/Applications/Blender.app/Contents/MacOS/Blender`）。所有参数通过**环境变量**传入：

```bash
# 出第 1 镜（SHOT=0..8；SHOT=0 出预览帧，SHOT=9 导出 GLB 世界）
SHOT=1 blender -b --python film.py

# 低分辨率快速预览
SHOT=1 RES=720 QUICK=1 blender -b --python film.py

# 资产审计：把某件资产放到转台上出四视图 / 360°
ASSET=boat SHOT=A blender -b --python film.py
ASSET=umbrella SHOT=A blender -b --python film.py

# 只加载构建函数、不渲任何镜头
ASSET_ONLY=1 blender -b --python film.py
```

常用环境变量：

| 变量 | 作用 |
|---|---|
| `SHOT` | `0..8` 分镜；`A` 为资产审计（转台）；`9` 导出 `out/world.glb` |
| `ASSET` | 审计对象：`umbrella` `boat` `lantern` `hut` `farmhouse` `bridge` `shrine` `hall` `gear` `fieldhut` `interior` 等 |
| `RES` | `720` / `1080`（默认 1080） |
| `QUICK` | `1` 快速预览 |
| `OUTROOT` | 渲染输出根目录（默认 `film/`） |
| `TT` / `TT_N` | `TT=1` 出 360° 转台视频，`TT_N` 改帧数（默认 72） |
| `PERSON` / `HUMAN` | 放入 1:1 人形作比例尺 |
| `SEASON` | 水位季节，如 `flood`（水面 +0.42） |
| `REAL` | `1` 写实层；`0` 回到"墨色剪影 + 纸纹"外观 |

取用已导出的单件资产（无需运行整镜）：

```python
import sys; sys.path.insert(0, "assets")
import pull
boat = pull.add("boat_wooden", at=(0, -3, 0), rot=(0, 0, 0.35))
pull.add("umbrella_held", at=(1.2, 0.4, 0))
```

## 资产清单

- **建筑**：临河村落 `shore_village`、砖瓦房 `house_brick`、农舍 `farmhouse`、祠堂 `ancestral_hall`、土地庙 `shrine`、五孔石桥 `stone_bridge` / 单孔石拱桥 `arch_bridge`、埠头 `jetty`、檐口 `eave_tile`。室内家具（架子床、八仙桌、条案、柜、灶台等）按《鲁班经》尺寸 1:1 建，架子床与布幔已抽成 skill。
- **家具 / 道具**：架子床（床面离地 70 cm、两级踏步、四柱承尘、直棂围栏、褥被枕帐）、油纸伞 `umbrella_oilpaper` / `umbrella_held`、竹骨灯笼 `lantern_bamboo`、石碑 `stele`、系船桩 `dock_post`、橹 `oar`、渔具 `fish_gear`。
- **人形**：成年男性基模 `human_male_175`（22 骨可动，七头身 1.75 m，六套现成姿势）、跪坐老人 `old_man_kneel`、汉服人形 `hanfu`、走路/招手/姿态插值 `_gait` / `_stand_hail` / `_mix`。对应 skill 脚本为 `person.py`。
- **载具 / 自然 / 特效**：木船 `boat_wooden`、小划子 `boat_small`、远山 `ridge_far`、湿泥地 `wet_ground`、散石 `stone_scatter`、河面 `river`、雨丝 `rain`。
- **材质（全程序化节点）**：`look.limewash` `look.wood` `look.fabric` `look.straw_mat` `look.plaster_ext` `look.roof_tile` `look.stone_ext`，以及 `look.lantern_paper`。外墙三层脏（大斑驳 / 竖向雨痕 / 勒脚返潮）、瓦片随机色差与苔痕、石材錾痕均按频率计算而非手调。

完整清单、尺寸、原点、取用方式与已知问题见 `ASSETS.md`（并参见源项目 `assets/CATALOG.md`、`assets/WORLD.md`）。

## 目录结构

```
iread3d/
├── README.md        # 本文件：项目说明与运行方式
├── ASSETS.md        # 资产索引：有哪些可复用资产、怎么取
├── LICENSE          # MIT License
├── .gitignore       # 排除 out/、film/audit/、*.blend1 等中间产物
├── film.py          # 分镜（SHOT=0..8）、审计（SHOT=A）与模型构建函数
├── look.py          # 材质节点库
├── assets/          # library.py / pull.py / make_asset.py、blend/、CATALOG.md、WORLD.md
└── tools/           # 探针脚本（若存在）
```

`out/`、`film/sN/` 与审计帧、`.blend1` 备份均为**渲染中间产物，不进 git**。

## 与 iRead iOS 项目的关系

本仓库已从 iRead iOS 项目中**拆分独立**：iOS 应用的源码、资源与工程配置留在原仓库，三维素材的生成逻辑与资产库迁移到本仓库。两边不共享构建流程；视频制作方只需本仓库的 Blender 脚本与 `assets/` 即可复现全部素材。
