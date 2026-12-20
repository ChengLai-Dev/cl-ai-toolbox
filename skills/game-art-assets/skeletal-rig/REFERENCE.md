# 2D 骨骼绑定 — 详细资料

## 1. 工具链位置

脚本在项目里（不在本 skill 内），首次使用时从项目复制或直接引用：

| 脚本 | 作用 |
|---|---|
| `tools/rig/rig_source_prepare.py` | 封闭白洞裁决、白描边清除、抹部件、导出部件 |
| `tools/rig/split_rig_parts.py` | 路线 B：沿描边切连通域 + 关节圆盘切口 → file layer 部件 |
| `tools/rig/assemble_parts_sheet.py` | 路线 A：逐件图 → 正向运动学摆位 → 组装 |
| `tools/rig/polygons_to_seeds.py` | 把旧的多边形 pieces.json 转成 seed 配置（迁移用） |
| `tools/rig/build_rig.py` | 调 TextRig 构建 DragonBones，复制产物，可选渲染 GIF |
| `tools/rig/check_animation_holes.py` | 逐帧检测"背景以细缝扎进角色内部" |
| `tools/rig/README.md` | 三条路线的取舍与用法 |

运行环境：WSL Ubuntu 的 `/root/textrig`，venv 在 `pipeline/.venv`。TextRig 是 MIT。

## 2. 目录结构

```
rigs/<rigName>/
├─ build.json            # rigName / 源图 / 产物目录 / TextRig 旋钮 / scale
├─ sheet_assembly.json   # 路线 A：parts 列表 + 骨骼锚点与目标角度
├─ rig_parts.json        # 路线 B：bones.seeds + cuts
├─ skeleton.json         # 生成物：骨骼（绝对像素，y 向下，-90 = 向上）
├─ pieces.json           # 生成物：部件表（file layer + offset）
├─ parts_src/*.png       # 路线 A：逐件原图
├─ parts/*.png           # 生成物：缩放裁切后的部件
├─ animations.json       # 手写：idle / attack / …
└─ source.png            # 生成物：组装后的整图（TextRig 的源图）
```

## 3. 路线 A：`sheet_assembly.json`

```json
{
  "parts": {
    "head":        { "file": "parts_src/skull.png" },
    "upper_arm_l": { "file": "parts_src/upper_arm.png", "mirror": true }
  },
  "rootJoint": [400, 300],
  "boneOrder": ["root", "chest", "head", "pelvis", "..."],
  "drawOrder": ["upper_arm_l", "...", "weapon", "hand_r"],
  "bones": {
    "chest": { "parent": "root", "anchor": "root",
               "axis": "verticalBottom", "rotation": -90, "length": 104 },
    "upper_arm_r": { "parent": "chest", "anchor": "bounds",
                     "anchorRatio": [0.04, 0.20], "rotation": 96,
                     "length": 56, "widthScale": 1.45, "startOffset": 8 },
    "weapon": { "parent": "hand_r", "anchor": "chain", "pullBack": 30,
                "proximal": "lower", "rotation": 215,
                "length": 128, "startOffset": 16 }
  }
}
```

字段含义：

| 字段 | 作用 |
|---|---|
| `anchor` | `root` 放在 rootJoint；`chain` 接父骨末端；`bounds` 放在父骨**摆放后**包围盒的某个比例位置（肩/髋） |
| `axis` | `verticalBottom`（头/胸）`verticalTop`（骨盆）按包围盒定轴；缺省用主轴 |
| `proximal` | `upper`（默认）/`lower`/`left`/`right`：哪一端是枢轴。手必须 `lower` |
| `length` | 目标长度。给了就按它等比缩放部件，关节才能接上 |
| `widthScale` | 只拉宽 X。骨头要"矮胖"时必用 |
| `startOffset` | 沿部件自身轴往回退的像素，用来把枢轴从端点挪到关节球圆心 |
| `pullBack` | 沿**父骨**轴往回退，用来把子骨接到父骨末端内侧 |
| `jointOffset` | 关节位置微调（骨盆往上咬住胸廓就用它） |
| `keepOrientation` | 不旋转，用于脚掌这种"出图时朝向就对"的部件 |
| `mirror` | 水平翻转，左右肢体共用一张图（只出 10 件而不是 16 件） |
| `scale`（顶层） | 组装完整体缩放，用来把图集压到 2048 以内 |

## 4. 路线 B：`rig_parts.json`

```json
{
  "source": "source_prepared.png",
  "bones": { "chest": { "seeds": [[384, 295], [452, 282]] } },
  "cuts": [
    { "x": 196, "y": 312, "radius": 17,
      "owner": "upper_arm_r", "child": "forearm_r", "direction": [-1, 0.5] }
  ]
}
```

- **用 seed 点，不用连通域编号**：编号会随预处理（去白边会改亮度）变化，点不会。
- 归属规则是"每个连通域 → 内部最深处离它最近的 seed"，不是"seed 落在哪个连通域"——
  凹形部件（手、骨盆）的重心常常落在部件外面。
- `cuts` 的 `owner` 拿整个圆盘，`child` 拿圆盘外朝 `direction` 那侧。

## 5. `animations.json`

```json
{ "attack": { "duration": 0.7, "loop": false,
  "tracks": [{ "bone": "upper_arm_r", "prop": "rotation",
    "keys": [{"t":0,"v":0,"ease":"sineInOut"}, {"t":0.3,"v":38,"ease":"quadOut"}, {"t":0.7,"v":0}] }] } }
```

- `v` 是**相对静止姿势的增量**，不是绝对角度。
- 可用的 prop：`rotation` / `x` / `y`（骨骼），`display`（swap 部件切换）。
- 缓动：`sineInOut` / `quadOut` / `backOut` 等。
- **`root` 的 `x` 和 `y` 两条轨道，关键帧时间点与缓动必须完全一致**，
  否则报 `paired channel components on bone 'root' disagree on key times/easing`。
- 角色朝左时，"向前冲"是 `x` 取负。

## 6. TextRig 的坑

| 现象 | 原因与修法 |
|---|---|
| `layer offsets ... must be >= 0` | file layer 的 offset 是画布坐标。裁到内容时要把每件裁到自己的 alpha 包围盒再算 offset |
| 整图变形报错 | wholeImage 不能传 `underlap` / `fill_blur`，要去掉所有部件轨道 |
| file layer 不加 underlap | TextRig 的 underlap 只作用于 polygon 部件。用球关节切口代替，不需要 underlap |
| 图集超 2048 | 用 `scale` 整体缩小；小游戏设备 2048 是硬上限 |
| 旋转方向反了 | `cv2.warpAffine` 默认把矩阵当**正向**变换内部求逆。按"目标角度 − 部件自身角度"传即可，取负会反 |
| 缩放后部件整体位移 | 按目标长度缩放后，近端点必须一起换算：`(proximal − origin) * factor`，并把 origin 归零 |
| 黑框 / 透明区变实心 | 已有 alpha 的图不能再按颜色抠。`cutout` 要先判断 `alpha.min() == 0` 就直接用 alpha |

## 7. 逐件出图的 prompt 模板

```
Same art style, same colours, same thick black outline as this cartoon skeleton.
Draw ONLY the <部件名>. <一句话描述形状：几个骨节、球窝在哪、朝向>.
Isolated on a plain white background. Do not draw <相邻部件>, the body or the skull.
```

要点：
- **参考图必须给原图**（`ReferenceMultiLatent`，`resolution: keep resolution`），否则风格会飘成"通用骨头"。
- 一次只描述一件；说"不要画别的"。
- 骨头要粗就说 `SHORT and THICK and chunky, not long and thin`，否则出细长条。
- 左右肢体出一次，装配时镜像。

## 8. 实测数据（2026-11，骷髅怪，8GB 卡）

| 项 | 数值 |
|---|---|
| FLUX 3 Klein 1024² 单张 | 55–63 s |
| 逐件出图 10 件 | 约 10 min |
| 参考图 + 整图拆件（一条 prompt） | 3 次全部失败，件数不对 |
| 原图沿描边切 | 27 个连通域，但**只有一个连通域**含整个角色（描边把它们连起来了） |
| 成品图集 | 926×154（长边远低于 2048） |

## 9. 授权

| 环节 | 许可 |
|---|---|
| TextRig | MIT |
| FLUX 3 Klein（出图） | FLUX Kommunity License：年营收 < 500 万美元可商用，**不允许商用微调** |
| 要完全无限制 | 出图换 MOSS-Image（Apache-2.0），其余环节不变 |
| LaMa（补图，已不推荐） | Apache-2.0 |

## 10. 什么时候别做

- **一张平面插画做不出高质量骨骼动画**。真实项目里 2D 角色是从分层 PSD 开始做的，或者干脆用 3D。
- 如果角色只缺 idle/受击反馈，**静态图 + 程序补间**（受击闪白、入场、死亡淡出、攻击前冲）性价比更高，
  而且不会有接缝问题。
- 独立生成的十件骨头拼起来，能达到"看着像"，但到不了"和原画一致"——
  肩膀内收、前臂从躯干后面出来、脚转正、头压低，这些是人工绑骨师逐件调出来的。
  自动化只能给到"大致合理的骨架"。**这部分工时必须按人工调参预留。**
