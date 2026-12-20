# DragonBones Pipeline — Reference

## Local installs

| Item | Path |
|---|---|
| WSL distro | `D:\WSL\Ubuntu\ext4.vhdx` |
| TextRig repo | `/root/textrig` (inside WSL) |
| TextRig input | `/root/textrig/input` |
| TextRig output | `/root/textrig/out` |
| Playwright Chromium | `/root/.cache/ms-playwright` |
| u2net weights | `/root/.u2net/u2net.onnx` |
| Windows demo/report | `D:\Code\temp\db_demo` |
| See-through test | `D:\Code\temp\see_through` |

WSL commands:

```powershell
wsl -d Ubuntu -u root -- bash -lc "cd /root/textrig && ./pipeline/.venv/bin/python input/textrig_build.py"
```

TextRig MCP entry (inside WSL):

```text
/root/textrig/mcp/serve.sh
```

## Current test assets

| Rig | Project path | Node in Battle.scene |
|---|---|---|
| Manual polygon | `assets/bundles/battle/art/chars/db/mob_skeleton/` | `Canvas/TopLayer/DragonBonesTest` (inactive) |
| TextRig | `assets/bundles/battle/art/chars/db/textrig/` | `Canvas/TopLayer/DragonBonesTextRigTest` (inactive) |

Both test nodes default inactive. Enable one at a time; they occupy the same position.

## Current results

- Manual: 19 bones, 16 pieces, 1024×512 atlas; rough edges, clipped sword.
- TextRig: 17 bones, 15 pieces, 1285×166 atlas; clean edges, complete sword; same polygons.
- Cocos playback verified for both: idle/attack; TextRig cleaner.
- TextRig output imported and tested in Cocos 3.8.8.
- See-through V3 newest (2026-11-14): skeleton produced only 7 non-empty layers; legs merged into `topwear`; weapon missing. Not suitable for skeletons.
- See-through is suitable for anime humanoid matting/layers, not creature rigs.

## TextRig output contract

- `out/<name>_ske.json`
- `out/<name>_tex.json`
- `out/<name>_tex.png`
- `out/<name>.debug.png`
- `out/mcp-<name>.filmstrip.png`
- `out/mcp-<name>.gif`

Cocos importer recognizes `_ske` / `_tex` suffix.

## Cocos/MCP notes

- After Editor restart, `expected_context` changes. Re-query `get_project_info`.
- MCP HTTP endpoint:
  `http://127.0.0.1:27804/mcp/project/<project_id>/`
- `execute_javascript` context `scene`/`editor`; use `expected_context`.
- Save scene via `Editor.Message.request('scene', 'save-scene')`.
- Do not hand-edit `.scene` JSON.

## Ming-Image 0.2 Design-Layer（拆件阶段）

| 项 | 值 |
|---|---|
| 权重根目录 | `D:\AIGamePipeline\ImagePipeline\models\mingimage` |
| DiT（t2i） | `diffusion_models\ming_image_0.2_design_int8_convrot.safetensors`（5.75 GB） |
| DiT（拆件） | `diffusion_models\ming_image_0.2_design_layer_int8_convrot.safetensors`（5.75 GB） |
| 文本编码器（t2i） | `text_encoders\ming_image_0.2_ling_mini_2.0_w4a8.safetensors`（11.93 GB） |
| 文本编码器（拆件） | `text_encoders\ming_image_0.2_ling_mini_2.0_layer_w4a8.safetensors`（11.93 GB） |
| VAE | `vae\ming_image_vae_bf16.safetensors`（242 MB，4 通道 RGBA 输出） |
| 路径配置 | `configs\mingimage-paths.yaml` |
| 切模型 | `runners\switch-model.ps1 -Model mingimage` |

可直接复用的 workflow：

| 文件 | 用途 | 层数 |
|---|---|---|
| `workflows\api-tests\ming02_layer_true.json` | 通用模板（改 `layers` 和提示词） | 4 |
| `workflows\api-tests\ming02_layer_skel_pelvis.json` | 头骨，骨盆单独一层，腿保持合并 | 7 |
| `workflows\api-tests\ming02_layer_skel.json` | 头骨，粗分组 | 6 |
| `workflows\api-tests\ming02_layer7_hero.json` | 主角，7 层 | 7 |
| `workflows\api-tests\ming02_layer13_hero.json` | 主角，13 层（过度拆分反例） | 13 |

关键节点接线（缺一不可）：

```
UNETLoader(design_layer) ─┐
CLIPLoader(type=qwen_image)├─ TextEncodeMingImageEdit(clip, vae, prompt, images.image_1)
VAELoader ────────────────┘
LoadImage ────────────────┘
ModelSamplingFlux(1.15, 0.5, W, H) → BasicScheduler(simple, 12) → SamplerCustomAdvanced
EmptyQwenImageLayeredLatentImage(W, H, layers=N, batch=1) → latent
CFGGuider(cfg=2.0, negative=TextEncodeMingImageEdit(prompt="")) → SamplerCustomAdvanced
VAEDecode → SaveImage
```

实测（RTX 5060 8GB，512²，12 步，cfg 2.0）：

| 层数 | 输出张数 | 耗时 |
|---|---|---|
| 4 | 17 | 186 s |
| 6 | 25 | 229 s |
| 7 | 29 | 294 s |
| 8 | 33 | ~330 s |
| 13 | 53 | 471 s |

输出解读：`4×(N+1)+1` 张，第 1 张是合成图，之后每组 4 张是同一层，取 `1+4k`。

分层提示词写法（官方层规范格式，比 JSON caption 稳）：

```
Decompose this image into 7 layers with the following specifications:

Number of layers: 7
Layer 1: Head. ...
Layer 2: Sword. ...
Layer 7: Background. Plain pure white backdrop.
```

## TextRig 分层件接法（已有图层时）

`pieces.json` 直接引用分层 PNG，不需要多边形：

```json
{
  "version": 1,
  "pieces": [
    {"name": "legs", "type": "rigid", "bone": "hips", "fill": "extend",
     "source": {"file": "layers/legs.png", "offset": [201, 317]}},
    {"name": "ribcage", "type": "rigid", "bone": "chest", "fill": "extend",
     "source": {"file": "layers/ribcage.png", "offset": [227, 203]}},
    {"name": "arm_l", "type": "rigid", "bone": "arm_l", "fill": "extend",
     "source": {"file": "layers/arm_l.png", "offset": [179, 234]}}
  ]
}
```

- 顺序 = 绘制顺序，**从后到前**；`offset` 是该层左上角在整张画布里的像素坐标（先裁到包围盒）。
- 一个层里有多块不相连的部件（如两条手臂）先按连通域拆开，各绑一根骨。
- 构建命令带 `--underlap 10`；`fill: none` 只适用于自带下压余量的人工分层。

## DragonBones 5.5 字段清单（导入前检查）

| 层级 | 字段 | 说明 |
|---|---|---|
| 根 | `name` / `version` / `compatibleVersion` / `frameRate` | version 填 `5.5` |
| armature | `name` / `bone` / `slot` / `skin` / `animation` / `defaultActions` | |
| bone | `name` / `parent` / `transform` / `length` | `length` 不是可选项 |
| slot | `name` / `parent` / `displayIndex` / `color` | |
| skin | **`name`** / `slot[].display[]` | `name` 缺了有的解析器直接判无效 |
| animation | `name` / `duration`（帧）/ `playTimes` / `bone[]` | |

## 可用的免费 DragonBones 编辑器

| 工具 | 许可 | 能做什么 |
|---|---|---|
| Randabones | MIT | 浏览器本地，导入/导出 DragonBones 5.5（`_ske/_tex/_tex.png`），带自动权重、alpha 描边、三角剖分 |
| LoongBones 在线版 | 免费在线 | 支持"导入数据文件"（三件一起拖）；工程存云端 |
| DragonBonesPro 桌面 5.5 | 免费 | **只认 `.dbproj`**，不能回读 `_ske.json` |

## Licenses

- TextRig: MIT.
- TextRig u2net background removal: U²-Net, Apache-2.0.
- Ming-Image 0.2 Design / Design-Layer: **MIT**（含拆件用途）。
- DragonBones 格式文档与 Tools（`2db` / `db2`）: MIT；Cocos 3.8 内置 DragonBones 运行时随引擎。
- See-through code: Apache-2.0.
- See-through LayerDiff/Marigold weights: OpenRAIL++（商用需遵守使用限制）。
- Qwen-Image-Layered: Apache-2.0, 20B；8GB 显存不现实。
- **Spine 一律排除**：Runtimes 许可要求每个使用者持有 Spine Editor 授权。

## Known failure modes

1. White enclosed hole kept as opaque white because alpha=255.
2. Polygon claims neighbor gap → background travels with piece.
3. `SHARED_CACHE` + per-instance换装 → shared baked frames, wrong/identical weapons.
4. ArmatureDisplay anchor/size ignored → HpBar/position offset.
5. Missing Playwright system libs → install-deps.
6. Cocos asset cache → refresh asset-db and reload preview.
