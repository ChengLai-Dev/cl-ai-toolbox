---
name: game-art-image
description: 本地多模型生成 2D 游戏静态美术图（FLUX 3 Klein / MOSS-Image / Ideogram 4.6 / SenseNova U1.6），含选型决策、参数档、出图后校验、白边与白洞处理，以及用参考图编辑去掉画进角色内部的白色描边。本机实测：FLUX 1024² 约 35 秒、MOSS 约 116 秒、SenseNova 约 68 秒、Ideogram 4.6 约 99 秒，8GB 显存全部可跑。Use when 要生成道具、图标、立绘、地块、场景背景、宣传图；或问「哪个模型出图好」「Ideogram / SenseNova 怎么跑」「FLUX 和 MOSS 该用哪个」「出图参数怎么设」「背景不干净/有棋盘格怎么办」「中文文字总出错」「抠完还有白边/白圈」「角色轮廓内侧有白线」「出图后怎么验证能不能进引擎」「UI 面板底图怎么改」「提示词存哪」时。
---

# 图像资产生成（FLUX 3 Klein / MOSS-Image / Ideogram 4.6 / SenseNova U1.6）

## 快速开始

```powershell
# 1. 查显存（必须 < 4483 MiB，即总显存 55%）
nvidia-smi --query-gpu=memory.used --format=csv,noheader

# 2. 起服务（四选一，8GB 装不下两个）
cd D:\AIGamePipeline\ImagePipeline
.\runners\switch-model.ps1 -Model flux3        # 或 moss / ideogram46 / sensenova / mingimage

# 等价的手工命令（switch-model 内部就是这条）
.\venv\Scripts\python.exe .\comfy\main.py --listen 127.0.0.1 --port 8188 `
    --extra-model-paths-config .\configs\flux3-paths.yaml `
    --output-directory <输出目录> --disable-auto-launch
```

就绪判据：`http://127.0.0.1:8188/system_stats` 返回 200。
切换模型：停旧进程 → 等显存回落 → 换 `-paths.yaml` 起新的。**不要两个同时跑。**

## 选型：两个模型强弱项互补，别只用一个

| 资产类型 | 选谁 | 依据 |
|---|---|---|
| UI 图标、像素资产 | **MOSS** | 矢量干净度更好，更接近可用图标 |
| 写实材质、高细节道具 | **FLUX** | 锐度 3.87× |
| 角色立绘（单体） | **FLUX** | 不加装饰、不出多视图 |
| 角色转面参考表 | **MOSS** | 会主动输出三视图/五视图 |
| 场景氛围图、宣传图 | **MOSS** | 构图更大胆，色彩更饱和 |
| 像素场景背景 | **FLUX** | 纵深与像素结构更规整 |
| 中文文字 | **MOSS** | FLUX 会出语义替代错字 |
| 英文文字 | 两者皆可 | 都能拼对 |
| 批量试错迭代 | **FLUX** | 快 3.3× |
| 等距 isometric 资产 | **FLUX** | MOSS 在此组合下出棋盘格 |
| 白底角色素材（极粗描边 + 纯白底） | **Ideogram 4.6** | 背景最干净、描边最硬；剪影会跑偏 |
| 插画 / 分镜 / 带氛围的场景 | **SenseNova U1.6** | 质感接近渲染；默认灰底，不适合白底资产 |
| 要拿去拆件绑骨的角色图 | **Ming Design-Layer** | 拆件流程见 `dragonbones-pipeline` |

## 新增后端：Ideogram 4.6 / SenseNova U1.6

两个都能在 8GB 上跑，靠 ComfyUI 0.48 的动态显存加载（权重按层从磁盘流式换入），代价是每步都读盘。

| | Ideogram 4.6 | SenseNova U1.6 |
|---|---|---|
| 权重 | DiT 8.93 GB + Qwen3-VL 8.71 GB + LoRA 0.78 GB + VAE 0.31 GB | checkpoint 16.42 GB + 8 步 LoRA 0.76 GB |
| 路径配置 | `configs\ideogram46-paths.yaml` | `configs\sensenova-paths.yaml` |
| 切模型 | `switch-model.ps1 -Model ideogram46` | `switch-model.ps1 -Model sensenova` |
| 可复用 workflow | `workflows\api-tests\ideogram46_slime.json` | `workflows\api-tests\sensenova_slime.json` |
| 采样 | 12 步，`Ideogram4Scheduler`（mu 1.25 / std 2.25 / alpha 0.25），euler | 8 步，`euler` + `simple`，cfg 1.0，shift 3.0 |
| 1024² 耗时 | 98.5 s | 68.0 s |
| 提示词 | **结构化 JSON caption**（`high_level_description` / `style_description` / `compositional_deconstruction`） | 自然语言长句 |
| 许可 | Ideogram 4.6 dev 许可：小规模商用（年收入 < 100 万美元），禁止托管 API —— **用前复核 LICENSE** | **Apache-2.0** |

三条硬坑：

1. **Ideogram 必须给 JSON caption**，纯文本提示词会被它的 magic-prompt 改写；`style_description` 的键顺序是严格的（photo 与 art_style 二选一）。
2. **SenseNova 的 `task=image` 走普通 `VAEDecode`**，不要接 `SenseNovaInterleaveDecode`（那个只接受 interleave / self-correction 的 conditioning，会直接报错）。
3. **SenseNova 默认不出纯白底**：提示词写 `pure white background` 仍会出浅灰，做白底资产需要后期抠底或换 Ideogram / Ming。

选型结论（同一张史莱姆提示词实测）：

- **Ming** 最贴 chibi 游戏素材（圆胖剪影、粗黑边、白底）；
- **Ideogram** 纯净度最高、白底最干净，但会把"圆团"画成"带尾巴的怪物"，剪影不可控；
- **SenseNova** 质感和光影最好，但偏插画/分镜，灰底 + 腮红渐变，不适合直接进引擎。


## 参数档（用官方模板默认，别乱改）

| | FLUX 3 Klein | MOSS-Image |
|---|---|---|
| 步数 | 16（蒸馏版） | 25 |
| CFG | 1.0 | 2.5 |
| sampler / scheduler | `euler` / `simple` | `er_sde` / `simple` |
| shift | 内置 μ=ln(6.93) | 内置 5.0 |
| 负向提示 | 空 | `nsfw, worst quality, bad anatomy, watermark, jpeg artifact` |
| SLG | — | 单层 `22`，0.0–0.5 |

三条硬结论：

1. **别调 `alpha`（timestep shift）**。实测同 seed 下 `alpha=16` 与默认档肉眼无差别，不是调节杠杆。
2. **负向提示别留空**（MOSS）。空字符串与官方模板不一致。
3. **上采样器默认关掉**。开了两边各自用自家 LLM 改写提示词，A/B 就无意义了。要开须接受 MOSS 耗时 ×3.7。

## 速度（本机实测，含加载与解码）

FLUX 35.0 s / MOSS 116.0 s @1024²；512² 时 11.2 / 37.9 s；竖版 1024×1536 时 51.0 / 172.0 s。
峰值显存 7482–7673 MiB，55 张 0 次 OOM。8 小时窗口：FLUX ≈820 张，MOSS ≈250 张（快 3.3×）。
完整分辨率对照表见 [REFERENCE.md](REFERENCE.md)。

## 提示词存档（每次生成必做）

**生成任何资产，都必须把提示词与参数存一份副本**，否则后续改图无从下手、也复现不了。

**双向必须能查**：拿到图要能查到提示词，拿到提示词要能查到图。靠两条同时成立：

1. **镜像路径（人可读）**

   ```
   assets/bundles/battle/art/ui/panel_wood.png
   tools/art-prompts/bundles/battle/art/ui/panel_wood.md
   ```

   规则：去掉 `assets/` 前缀，换成 `tools/art-prompts/`，扩展名换成 `.md`。**同名同路径，直接推导，不需要索引表。**
   侧车文件首行必须写 `asset: db://...`，防止图片被移动后断链。

2. **PNG 元数据（机器可读，图离开仓库也在）**

   项目里所有 AI 生成的图必须写入这些 tEXt 块：

   | 键 | 内容 |
   |---|---|
   | `prompt` | ComfyUI 原始 API 图 JSON（原样，可复现） |
   | `ai_prompt` | 纯提示词文本 |
   | `ai_negative` | 负向提示词 |
   | `ai_seed` / `ai_model` / `ai_params` | seed、模型文件名、steps/cfg/sampler |
   | `ai_workflow` | `text2img` 或 `flux3 reference edit (...)` |
   | `ai_source` | ComfyUI 输出文件名 |
   | `ai_asset` | `db://` 资源路径 |

   查回提示词：

   ```powershell
   python -c "from PIL import Image; im=Image.open(r'assets\...\xxx.png'); print(im.info['ai_prompt']); print(im.info['ai_seed'])"
   ```

**后处理必须补写元数据**：抠底、缩放、`tools/compress_assets.py` 压图都会丢 tEXt 块，保存完要重新写一遍。


必须包含：

| 项 | 说明 |
|---|---|
| 模型与节点 | `flux3` / `moss`，text2img 还是 `ReferenceMultiLatent` 参考图编辑 |
| 参数 | steps / cfg / sampler / scheduler / 分辨率 / seed |
| 提示词 | 原文照抄，一次迭代一段 |
| 输入图 | 参考图路径（编辑类必须有） |
| 后处理 | 抠底、缩放、alpha 取自哪张 |
| 产物 | 最终文件路径与尺寸 |
| 结论 | 哪版采用、为什么弃用 |

反面案例：2026-11 生成掉落面板底图时没存提示词，只能凭记忆重写，白白多跑两轮。

## UI 面板 / 九宫格底图

**要保住材质质感，必须用参考图编辑，不要纯文生图。**

- 纯文生图（`build_flux` 走 UNETLoader → KSampler）出来的面板是"通用木头"，原图的抛光、黄铜内框、木纹方向全丢，看起来平。
- 改现有底图走 `ReferenceMultiLatent` + `resolution: keep resolution`，提示词只描述"要改什么、其余保持不变"。
- 一次只改一个变量（例如先去掉金属包角，再加"去掉羊皮纸角饰"），别和换材质混在一起。
- 编辑后用 `RGB 取编辑结果 + alpha 取原图`，位置一致，不用重新抠。
- 九宫格 insets 按**贴图空间**里的边框厚度量，不要按显示尺寸；面板尺寸固定时优先用 `SIMPLE` + 1:1 贴图，避免拉伸。
- 改 UI 元素大小改 `Layout` 的 `Cell Size`，**不要拖节点缩放手柄**——缩放不改格位，会露出背景缝。
- **入库前必须按最终尺寸预演**：把新图按引擎里的真实显示尺寸（含九宫格 insets）+ 实际内容（格子/文字）拼一张模拟图自查，确认边角、留白、遮挡都成立，再覆盖资产。只看 1:1 原图会漏掉拉伸和裁切问题。


## 参考图编辑：什么能改、什么改不动

`ReferenceMultiLatent` + `resolution: keep resolution` 会**原样保留画布和构图**（实测 512² 输出与输入的包围盒差 1px 以内，IoU 0.95），改的是画的内容。

| 想要的改动 | 实测结果 |
|---|---|
| 换姿势（手臂抬起、身体前倾） | ✅ 明显，能出完全不同的动作 |
| 换局部材质、去白边 | ✅ 一次改一个变量就稳 |
| 微妙动作（呼吸起伏、手指微动） | ❌ 要么几乎不动（相邻帧 IoU 0.98，差异是整幅 1px 重绘噪声），要么把整只角色画大 10%+ |
| 保持绝对尺寸不变 | ❌ 改姿势时角色会重画，身高浮动 3~6% |

**两张参考图可以做"风格 + 姿势"分离**：`images.image0` 放风格基准图，`images.image1` 放姿势来源（骨骼渲染图或视频抽帧），提示词写"用第一张的风格画第二张的姿势"。实测姿势跟得住，但**身体比例会被姿势图带过去**。

**一次只改一个变量**在这里同样是铁律：同时要求改姿势 + 保尺寸，两个都会失守。

## 帧间一致性要靠量，不靠看

要判断一组图能不能当序列帧，量三个数：

| 指标 | 算法 | 阈值 |
|---|---|---|
| 剪影高度波动 | 每帧 alpha 的行跨度 | < 3%（> 6% 一定看得出变大变小） |
| 头部宽度 | 剪影上部 45% 内最宽的一行 | 用来区分"整体缩放"和"头部转动" |
| 相邻帧变化率 | `\|a-b\|>30` 的像素占比 | 呼吸类 < 5%，攻击类 15~30% |

只看定格图会漏掉"每帧都在轻微重绘"——单帧看不出来，连起来播就是抖动。

## 出图后必做校验

肉眼看着对 ≠ 能进引擎。

| 检查项 | 判据 |
|---|---|
| 背景纯净度（四角 12% 标准差） | < 3 才算纯色底；干净底 0.5–2，画进内容 > 6 |
| 透明底 | 有 alpha 且边缘无白边（两类白边见下一节，别只看外圈） |
| 像素画真伪（零差分比例） | < 0.05 基本不是像素画 |
| 文字正确性 | **中文必过 OCR**，FLUX 会出语义替代错字 |
| 尺寸 | 目标尺寸的整数倍 |

**棋盘格要专门查**：背景区 FFT 周期峰，棋盘格 160–234，正常图 15–137。浅灰底上肉眼极易漏看。

## 白边 / 白洞（做角色类资产时最常返工的一项）

两种白边的性质不同，解法也不同，先分清再动手：

| 现象 | 性质 | 解法 |
|---|---|---|
| 剪影**外圈** 1px 白（alpha 半透明、RGB 偏白） | 从白底抠图的残留 | 现成工具一步：GIMP「颜色到 Alpha」、Photopea「Remove White Matte」、ImageMagick 批处理 |
| 黑描边**内侧** 1~3px 实心白（alpha=255） | **画进图里的白描边**，每条轮廓都有 | 抠图模型全部无效（它判定这是角色本体），必须用参考图编辑重画 |

本机实测（骷髅 512²）：规则处理只能把外圈清掉——剪影 12px 内亮中性像素 1837 → 137，但**游戏里仍能看到黑线内侧那圈白**。改成 FLUX 3 Klein 参考图编辑后，整圈白线为零。

```powershell
# 需要 ComfyUI 已用 flux3 起好（见上文快速开始）
python scripts\flux_remove_white_rim.py --input source.png --output clean.png
```

脚本做两步：参考图编辑重画这一圈 → 沿用原图 alpha（位置一致，不用重新抠）。输出可直接进切件/龙骨管线。

代价与纪律：重画会让细节轻微简化（剑刃、肋骨），所以**先跑一张给人看，别直接全量替换**；一次只改一个提示词变量，别和别的编辑混在一起。

## 三个已知缺陷

1. **MOSS 棋盘格 —— 定向触发**：`isometric` + 「纯色底/单件」组合才触发。实测 16 个道具图标中 3 张触发，其余 13 张背景标准差 < 1，与 FLUX 同级。**不是普遍缺陷。**
2. **FLUX 中文错字 —— 语义替代**：「丹药铺」出成「丹**菊**铺」，`菊` 是真实汉字。好消息是这能用 OCR 拦截后重抽，不是笔画崩坏。
3. **MOSS 多视图倾向**：提示词含 `character sheet` 时按字面输出三视图。要单张立绘走 FLUX。

**地块两者都不合格**：FLUX 边缘是硬切方形不是菱形 footprint；MOSS 菱形正确但带棋盘格。一律要后期 seamless。

## 许可证（商用是硬差异）

| | FLUX 3 Klein | MOSS-Image | Ideogram 4.6 | SenseNova U1.6 |
|---|---|---|---|---|
| 许可 | FLUX Kommunity License | **Apache-2.0** | Ideogram 4.6 dev（小规模商用，禁托管） | **Apache-2.0** |
| 商用出图 | 年营收 < $5M | 无限制 | 年收入 < $100 万 | 无限制 |
| 商用微调 | **不允许** | 允许 | 查 LICENSE | 允许 |

要 LoRA 微调或营收不确定 → **只能走 MOSS / SenseNova**。Ideogram 的授权门槛最低，用前必须复核它随权重附带的 LICENSE。

**不要用 Spine**：Spine Runtimes 要求每个使用者持有 Spine Editor 授权，不满足"全流程免费可商用"。2D 骨骼动画走 DragonBones（见 `dragonbones-pipeline`）。

完整实测数据、指标口径、逐用例表与未做项见 [REFERENCE.md](REFERENCE.md)。

## 反模式

- ❌ 只用一个模型。强弱项互补，单模型必在某类资产上吃亏。
- ❌ 调 `alpha`。实测无效。
- ❌ 开着上采样器做 A/B。两边各自改写提示词，对比无意义。
- ❌ 信一致性直方图指标。MOSS 多视图会压低数值，是假象。
- ❌ 拿裸出图的等距水井当透明底资产。棋盘格会被抠图工具当真实像素。
- ❌ 指望 BiRefNet / RMBG / SAM 去掉黑线内侧的白描边。它们只回答"哪里是角色"，内侧白线被判定为角色本体。
- ❌ 把 FLUX 重画版直接全量替换。重画会简化细节，先出一张给人看。
- ❌ 生成完不存提示词。没有副本就无法复现、无法定向微调。
- ❌ 用纯文生图重做需要保材质的 UI 底图。走参考图编辑。
- ❌ 用参考图编辑做"微动作"（呼吸、手指动）。它要么不动，要么把整只角色画大；微动作走骨骼或视频线。
