---
name: dragonbones-pipeline
description: Build DragonBones skeletal animation for Cocos Creator 3.8.8 end to end: Ming-Image 2D layer decomposition → TextRig pieces/skeleton/animations → `_ske/_tex/_tex.png` → in-engine playback. Covers layer-count vs frame math, seconds-vs-frames markup, rotation sign, elbow/knee joints and why a rigid piece cannot bend, plus editor limits. Use when the user asks about DragonBones, 拆件, 绑骨, 骨骼动画, Ming 拆件, TextRig, layer decomposition for rigging, Cocos ArmatureDisplay, or why a rigged limb looks stiff/straight.
---

# DragonBones 管线（Cocos 3.8.8）

## 决策

- 需要 idle/attack/hit/die 的英雄和怪物 → **骨骼动画**，不做"静态图 + 整体补间"。
- 拆件用 **Ming-Image 0.2 Design-Layer**（语义层 + 遮挡顺序），不再靠纯多边形硬切。
- 绑骨/装配/导出用 **TextRig**（MIT，本地 WSL，直接出 DragonBones）。
- **不要用 Spine**：Runtimes 许可要求每个使用者持有 Spine Editor 授权，不满足"全流程免费可商用"。
- 50+ 怪物 → 2–6 个家族模板 + skin 复用，不逐只重绑。

## 管线四段（谁做什么）

| 段 | 工具 | 产出 | 谁做创作 |
|---|---|---|---|
| 1 拆件 | Ming-Image Design-Layer（ComfyUI） | N 个 RGBA 图层 + 前后顺序 | 模型 |
| 2 标记 | 手写 JSON | `skeleton.json` / `pieces.json` / `animations.json` | **agent** |
| 3 编译 | TextRig `build_pieces_rig.py` | `_ske.json` + `_tex.json` + `_tex.png` | 工具（纯计算） |
| 4 进引擎 | Cocos Creator 3.8.8 | ArmatureDisplay 播放 | 引擎 |

关键是第 2 段：**骨架和关键帧是 agent 手写的，不是模型生成的**。所以"胳膊是直棍""动作没劲"这类问题先查自己写的 markup，不是查模型。

## 步骤 1：拆件（Ming）

```powershell
cd D:\AIGamePipeline\ImagePipeline
.\runners\switch-model.ps1 -Model mingimage -VramFreeThresholdMiB 6500
python scripts\run_comfy_prompt.py workflows\api-tests\ming02_layer_skel_pelvis.json
```

- 必须用 `EmptyQwenImageLayeredLatentImage(layers=N)`，**不能用 `EmptyLatentImage`**（后者把 batch 当独立图片，输出 N 张一模一样的完整角色）。
- 输出张数 = `4×(N+1)+1`：第 1 张是合成图，之后每层解码成 4 张近似帧，**取 `1+4k`**。
- 层数不是越多越好：512² 下 13 层会把围巾拆错、嘴拆没；6–8 层最稳。
- 拆完做 alpha 阈值清理（`alpha < 40 → 0`），否则叠层发灰。

## 步骤 2：写标记（三条硬约束）

1. **时间单位是秒**。`duration: 1.1` 是 1.1 秒；写成 `36` 会变成 36 秒（1080 帧）。
2. **旋转符号**：负值 = 往下/往前劈，正值 = 往上抬。新骨架先用探针动画（±45° 各停一段）确认方向再编动作。
3. **`rigid` 件只有一根骨**。要弯的关节（肘、膝、腕）必须二选一：
   - **分段 + 两根骨**（首选）：在关节处把贴图切开，`upper_arm` 绑 `arm_l`、`forearm` 绑 `fore_l`（`fore_l.parent = arm_l`）；
   - `deform` 件 + `bones: ["arm_l","fore_l"]` + mesh（会弯，但 2D 里容易被拉成橡皮）。

   只给一根骨就一定会"整条手臂直着转"——这不是切件错误，也不是 TextRig 的错。

关节位置优先按**遮罩中轴/距离变换**推（分叉点=关节，端点=骨两端），不要肉眼估包围盒。

## 步骤 3：构建与自检

```bash
cd /root/mingtest
/root/textrig/pipeline/build_rig.sh <name> source.png skeleton.json animations.json \
    --pieces pieces.json --underlap 10
cd /root/textrig && ./render_all.sh <name> attack 12 384
```

- 分层件统一 `"fill": "extend"` + `--underlap 10`。用 `fill:none` + `--underlap 0` 会在抬臂时露出关节缝。
- 自检看 `out/<name>.debug.png`（切件+骨骼叠加）和 filmstrip：静止区、关节分离、露洞、绘制顺序、循环缝、幅度。
- 循环动画要求每条轨道首尾值相等，否则 `build_pieces_rig` 直接拒绝。

## 步骤 4：进 Cocos / 编辑器限制

- Cocos 3.8.8 支持 DragonBones ≤ 5.6.3，认 `_ske.json` + `_tex.json` + `_tex.png` 三件套。
- **DragonBonesPro 桌面编辑器只认 `.dbproj` 工程，不回读 `_ske.json`**；拖进去会报"动画数据格式错误/导入插件不支持"。要可视化编辑就用 Randabones（MIT，浏览器，导入导出 DragonBones 5.5）。
- 导入前补齐 `skin.name`、`slot.displayIndex`、`slot.color`、`bone.length`、`animation.playTimes`：5.5 规范里 `skin.name` 不是可选字段。
- `ArmatureDisplay` 忽略 anchor/size，外面包固定尺寸节点；`SHARED_CACHE` 不能做每实例换装，用 REALTIME。
- 伤害仍由 `BattleSimulation` 决定，不要用动画帧事件驱动。

## 已知坑速查

| 现象 | 原因 | 处理 |
|---|---|---|
| 动画慢 30 倍 | markup 时间写成帧数 | 用秒 |
| 该劈下去却抬起来 | 旋转符号反了 | 探针动画先测方向 |
| 5 张一样的完整角色 | 用了 `EmptyLatentImage` | 换 layered latent |
| 叠层发灰 | 每层 5% alpha 雾 | 阈值 40 清一次 |
| 抬臂露缝 | 精确切边无余量 | `fill:extend` + `underlap 10` |
| 胳膊是直棍 | 只有一根骨 | 加肘骨 + 分段 |
| 图层拆错/拆碎 | 层数超过 512 能承载的 | 降到 6–8 层 |
| Cocos 报格式错误 | 字段缺失或没三件一起 import | 补 `skin.name` 等 |

## 许可（全链路免费商用）

Ming-Image 0.2 Design-Layer **MIT** → TextRig **MIT** → DragonBones 运行时（Cocos 内置）/ 格式文档 **MIT**。
Spine 相关一律排除。

## 参考

模型路径、workflow 文件、layered latent 参数、TextRig 分层 pieces 示例、实测耗时与图层清单见 [REFERENCE.md](REFERENCE.md)。
