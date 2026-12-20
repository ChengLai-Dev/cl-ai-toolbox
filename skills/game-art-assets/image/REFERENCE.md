# 图像线实测细节与口径说明

本文是 `game-art-image` 的支撑材料。数据来自 2026-11-01 的本地复测：**55 张（FLUX 28 / MOSS 27）**，
同 prompt、同 seed、同分辨率、同参数档。原始图与逐张账本在 `D:\Code\dsh-workspace\Experiment\bench\`。

## 一、测过的环境

| 项 | 值 |
|---|---|
| GPU | RTX 5060 **8GB** / 32GB RAM / Windows 11 |
| 显存基线 | 1.8 GB（关掉 UnrealEditor 后） |
| 后端 | ComfyUI 0.43.0 + torch 2.11.0+cu128，独立 venv |
| FLUX 量化 | DiT int8-convrot + Qwen3-VL-4B int8 + VAE fp16 |
| MOSS 量化 | DiT int8-convrot + Qwen3.5-9B w4a8-gptq + VAE small |

**torch 是 cu128 不是 cu130**：`comfy_kitchen` 的 int8 kernel 被禁用，退回 eager 实现。
耗时因此偏慢，画质不受影响。换 cu130 可能提速，但会破坏与本表数据的可比性。

## 二、关键指标怎么算的（口径很重要）

### 背景纯净度：四角标准差

取图像四角各 12% 区域，算 RGB 标准差再平均。**值越低越接近纯色底**。

实测值：干净底 0.5–2.0；画进了内容 > 6；等距地块类 14–19（含纹理本身）。

### 棋盘格：背景区 FFT 周期峰

对右下角 18% 区域做 FFT，去掉直流分量后取最大峰 / 均值。**规则棋盘格会出强周期峰。**

实测：正常图 15–137，棋盘格图 160–234。这个指标能抓到肉眼在浅灰底上漏看的伪影。

### 锐度：拉普拉斯方差

3×3 拉普拉斯核卷积后取方差。**值越高细节越多。**

实测：金冠特写 FLUX 2820 vs MOSS 2069（1.36×）；短剑特写 FLUX 376.6 vs MOSS 97.2（**3.87×**）。

### 像素画纯度：零差分比例

相邻像素完全相同的比例。**注意：高不代表是像素画，只说明平坦色块多。**

实测 FLUX 0.037–0.275，MOSS 0.248–0.454。MOSS 更高是因为它色块更整，
但它的像素网格并不比 FLUX 严格。**这个指标不建议单独引用。**

### 一致性：颜色直方图距离

16³ bin 的 RGB 直方图交集距离，四视图两两配对取均值。**越低越一致。**

实测：FLUX 0.7653 / MOSS 0.5128。**但本轮不建议采信这个结论**——原因见下节。

## 三、三个不能直接采信的结论

### 1. 一致性数值优势可能是假象

MOSS 把 `character sheet` 按字面理解，输出了三视图（画面里有 3 个角色），
颜色分布被「填满」，反而压低了与其他三张的直方图距离。

**肉眼看**：FLUX 四张的斗篷绿、发色、靴色逐张一致；MOSS 的发色在 `cons-left` 偏橙、`cons-right` 偏红，有漂移。

**结论**：以肉眼为准，本项判 FLUX 略优，MOSS 的量化优势不计入。

### 2. 上采样器消融不是模型对比

MOSS 上采样器的 system prompt 明确要求「以 Studio photograph of… 开头、加细节」，
它实际在**替你重写提示词**。所以开/关是**两个不同的提示词**，不是同一输入的两个渲染。

数据本身有效（118s → 426s，画面更干净、不加装饰），但只能当**流程对比**看。

### 3. FLUX 的 alpha 消融说明参数无效

同 seed、同 prompt，`alpha=16`（μ=2.7726）vs 默认（μ=1.93586）：耗时 33.1s vs 36.7s，
画面肉眼无法区分，仅刀尖角度差几度。

**这个「无差别」本身就是结论**：该参数不是杠杆，不必花时间调。

## 四、逐用例背景数据

四角标准差 / 棋盘格 FFT 峰：

| 用例 | FLUX std | MOSS std | FLUX 峰 | MOSS 峰 |
|---|---|---|---|---|
| prop-photoreal | 4.25 | 0.64 | 64.3 | 18.9 |
| prop-anime | 0.60 | 0.70 | 16.8 | 29.9 |
| prop-pixel | 0.57 | 0.61 | 24.6 | 30.1 |
| prop-isometric | 0.55 | **6.19** | 14.7 | **178.9** ⚠️ |
| icon-anime | 0.54 | 0.56 | 120.2 | 137.4 |
| icon-pixel | 0.60 | **7.21** | 18.3 | **163.1** ⚠️ |
| tile-isometric | 0.56 | **9.80** | 20.3 | **234.0** ⚠️ |
| text-en | 0.90 | 27.90 | 429.0 | 204.0 |
| text-zh | 0.63 | 0.65 | 19.3 | 52.2 |

⚠️ 标记的三张就是棋盘格伪影。**注意只有 3 张**——旧报告说「在 3 个不同用例中重复出现」，
方向对，但范围比「MOSS 不适合做纯色底资产」这种一刀切结论要窄得多。

`text-en` 的 MOSS 27.90 是因为画面边缘有装饰性木纹，不是伪影。

## 五、本轮相对旧基线的三处修正

| 项 | 旧基线（2026-10-30） | 本轮 | 为什么改 |
|---|---|---|---|
| FLUX shift | `alpha=16`（BFL 版） | 模型内置 μ=ln(6.93) | ComfyUI 模板子图里**没有** `ModelSamplingFlux` 节点，内置才是出厂默认 |
| MOSS 负向提示 | 空字符串 | 官方默认负向 | 旧基线与模板不一致 |
| 显示基线显存 | 2.2 GB | 1.8 GB | 关掉 UnrealEditor 后实测 |

## 六、未做的事（结论的边界）

| 未做 | 影响 |
|---|---|
| bf16 对照 | 结论限定在 int8 档 |
| 4K / 2048 极限分辨率 | 极限性能未测（旧基线有，可参考） |
| MOSS 50 步模型卡档 | 未验证 25 步是否牺牲质量 |
| 接抠图模型评估「可抠性」 | 棋盘格对 alpha 通道的实际破坏未量化 |
| 一致性 3 动作 × 4 朝向全量 | 本轮只做 1 动作 × 4 朝向 |

**最有价值的下一步**：接 BiRefNet 实测棋盘格对抠图的真实危害。目前只知道有伪影，
不知道它到底会让抠图失败到什么程度。

## 七、复现路径

```powershell
cd D:\Code\dsh-workspace\Experiment\bench
python run_bench.py --model flux3      # 27 张
python run_bench.py --model moss       # 26 张
python run_bench.py --model flux3 --ablation   # alpha 对照
python run_bench.py --model moss  --ablation   # 上采样器对照
python metrics.py                      # 指标
python contact_sheet.py                # 并排联系表
```

## 八、新增后端：Ideogram 4.6 / SenseNova U1.6（2026-12 验证）

| 项 | Ideogram 4.6 | SenseNova U1.6 |
|---|---|---|
| 权重根目录 | `models\ideogram46` | `models\sensenova` |
| 路径配置 | `configs\ideogram46-paths.yaml` | `configs\sensenova-paths.yaml` |
| 切模型 | `switch-model.ps1 -Model ideogram46` | `switch-model.ps1 -Model sensenova` |
| 可复用 workflow | `workflows\api-tests\ideogram46_slime.json` | `workflows\api-tests\sensenova_slime.json` |
| 提交与轮询 | `scripts\run_comfy_prompt.py <workflow>` | 同左 |
| 1024² 耗时 | 98.5 s | 68.0 s |
| 显存 | 峰值约 7.6 GB（动态加载，权重 9142 MB staged） | 峰值约 7.6 GB（TextEncoder 8955 MB staged） |
| 许可 | Ideogram 4.6 dev：小规模商用（年收入 < 100 万美元），禁托管 API | Apache-2.0 |

关键接线：

```
# Ideogram 4.6
UNETLoader(ideogram_4.6_int8_convrot) + CLIPLoader(type=ideogram4)
→ CLIPTextEncode(JSON caption) → Ideogram4Scheduler(12, 1024, 1024, 1.25, 2.25, 0.25)
→ KSamplerSelect(euler) + RandomNoise + BasicGuider + SamplerCustomAdvanced
→ VAEDecode(flux2-vae) → SaveImage

# SenseNova U1.6
CheckpointLoaderSimple(sensenova_u1.6_8b_mot_int8_convrot)
→ LoraLoaderModelOnly(8step LoRA) → SenseNovaSamplingOptions(shift=3.0)
→ CLIPTextEncode(pos/neg) → SenseNovaConditioning(task="image")
→ KSampler(8 步, cfg 1.0, euler/simple, EmptyHiDreamO1LatentImage 1024²)
→ VAEDecode → SaveImage
```

踩过的坑：

1. **SenseNova 不能用 `SenseNovaInterleaveDecode`** 解 `task=image` 的结果，那个节点要求 interleave/self-correction 的 conditioning，会抛 `ValueError`。走普通 `VAEDecode`。
2. **Ideogram 只吃结构化 JSON caption**；`style_description` 必须含 `aesthetics` / `lighting` / `medium` + (`photo` 或 `art_style`)，键顺序严格。
3. **SenseNova 的 VAE 输出是 RGBA**，但生成内容仍偏"渲染感"，白底提示词不保证纯白。
4. 两者都要求**同一时刻只跑一个模型**：16 GB 级权重靠磁盘流式换入，两个同时开会互相拖死。


每张图的 prompt / seed / 步数 / CFG / sampler / 耗时 / 峰值显存写在同名 `.json` 账本里。

## 八、白边与白洞实测（2026-11-29）

### 两类白边要分开

对 512² 骷髅源图沿轮廓逐层采样：

| 位置 | 像素特征 | 结论 |
|---|---|---|
| 剪影外圈 1px | `alpha=127`、`RGB=(255,255,255)` | 抠图残留：RGB 里混着白底 |
| 黑描边内侧 1~3px | `alpha=255`、`RGB=(255,255,255)` | 画进图里的白描边，不是残留 |

抠图类模型（BiRefNet / RMBG / SAM / ViTMatte）只输出剪影 alpha，第二类对它不可见——
所以"换个更好的抠图模型"解决不了内侧白线，这一点先确认再选方案。

### 规则法能到哪一步

几何判据（亮 + 中性 + 剪影 12px 内 + 外侧 3px 内有深色描边 → 用描边色填）：

- 剪影 12px 内亮中性像素：**1837 → 137**
- 游戏内截图：外圈干净了，**内侧轮廓白线仍在**
- 附带代价：描边视觉上加粗 1~2px

封闭白洞（手臂与身体之间）另有一条判据：洞被深色描边围着，骨白高光被暖色填充围着。
实测外圈 2px 内深色占比：真洞 0.44 / 0.44，高光 0.27 / 0.00，阈值 0.35 可分。

### 参考图编辑的结果

同一个源图，FLUX 3 Klein 参考图编辑（`ReferenceMultiLatent` 路径，keep resolution）：

| 项 | 值 |
|---|---|
| 步数 / CFG / sampler / scheduler / denoise | 16 / 1.0 / euler / simple / 1.0 |
| 分辨率 | 与输入一致（512²） |
| 耗时 | 约 60–90 s（8GB，含加载） |
| 白边 | 整圈为零，黑描边完整 |
| 细节代价 | 剑刃高光、肋骨细节轻微简化 |
| 输出 | 黑底 RGB，无 alpha；**沿用原图 alpha** 即可，位置对得上 |

提示词（实测有效的那一条）：

```
Remove the white outline stroke around the skeleton: the white rim inside the black
contour must be filled with the neighbouring bone, cloth and metal colours. Keep the
black contour line, the sword, the pose and every other detail unchanged.
```

换成弱一点的措辞（"recolor the thin white rim…"）会残留一块白，说明这类编辑对指令强度敏感，
不要指望换个同义词还有同样效果。

### ComfyUI 图的两个坑

1. `ReferenceMultiLatent` 的 `resolution` 在 API 格式里必须是**字符串**（`"keep resolution"`）；
   写成 `{"resolution": "keep resolution"}` 会报 `execute() missing 1 required positional argument`。
2. `SaveImage` 输出名固定，多组实验要自己加前缀区分，否则互相覆盖。

脚本：`scripts/flux_remove_white_rim.py`（编辑 + 套 alpha，一条命令）。
