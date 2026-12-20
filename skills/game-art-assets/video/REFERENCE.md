# 视频线部署细节（四家模型）

本文是 `game-art-video` 的支撑材料：环境构成、权重清单、安装坑、实测数据。

## 一、为什么分成两套 ComfyUI

| 套 | 程序版本 | 端口 | 跑什么 |
|---|---|---|---|
| `VideoPipeline` | ComfyUI **0.36.0** | 8191 | MiniMax H3 |
| `ImagePipeline` | ComfyUI **0.43.0** | 8188 | Wan2.2 系、Kandinsky 6，以及原来的 flux3 / moss |

两个原因：

1. **H3 钉死在 0.36**。0.43 改过 `nodes_minimax_h3.py`（新增 latent upscale 节点、换 `comfy.audio.resample`、改 inpainting mask 填充），升级要重验整条 H3 工作流，没有理由冒险。
2. **Kandinsky 6 的扩展要求 `requires-comfyui = ">=0.38.0"`**，装不进 0.36。它的官方 `pyproject.toml` 写死这条，不是建议。

两套共用一份 venv 外的权重目录 `D:\AIGamePipeline\VideoModels`，通过 `ImagePipeline\configs\video-models-paths.yaml` 挂进去。8GB 显存同一时刻只能起一套。

## 二、权重清单

### MiniMax H3（VideoPipeline\models，37.5 GB）

| 文件 | 大小 |
|---|---|
| `diffusion_models\minimax_h3_fl2va_pruned_int4_convrot_simple.safetensors` | 15.67 GB |
| `text_encoders\qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors` | 14.61 GB |
| `vae\minimax_h3_video_vae_fp16.safetensors` | 4.85 GB |
| `loras\minimax_h3_fl2v_turbo_4step_v1.0_768p_comfyui_bf16.safetensors` | 1.82 GB |
| `vae\minimax_h3_audio_vae_fp32.safetensors` | 0.56 GB |

### Wan2.2 I2V-14B（VideoModels，31.0 GB）

| 文件 | 大小 | 说明 |
|---|---|---|
| `diffusion_models\wan2.2_i2v_high_noise_14B_fp8_scaled.safetensors` | 14.29 GB | 第一阶段，出大结构 |
| `diffusion_models\wan2.2_i2v_low_noise_14B_fp8_scaled.safetensors` | 14.29 GB | 第二阶段，补细节 |
| `loras\wan2.2_i2v_lightx2v_4steps_lora_v1_high_noise.safetensors` | 1.23 GB | 把 20 步压到 4 步 |
| `loras\wan2.2_i2v_lightx2v_4steps_lora_v1_low_noise.safetensors` | 1.23 GB | 同上 |

复用的公共件：`text_encoders\umt5_xxl_fp8_e4m3fn_scaled.safetensors`（6.74 GB）、
`vae\Wan2_1_VAE_bf16.safetensors`（0.25 GB，模板里写的 `wan_2.1_vae.safetensors` 就是它，同一模型不同文件名）。

**必须两个主模型**：Wan2.2 的 14B 是"高噪 → 低噪"两段接力，不是可选其一。

### Wan2.2-Animate-2（VideoModels，25.0 GB）

| 文件 | 大小 |
|---|---|
| `diffusion_models\wan_animate_2_distill_int8_convrot.safetensors` | 16.65 GB |
| `text_encoders\umt5_xxl_fp8_e4m3fn_scaled.safetensors` | 6.74 GB（共用） |
| `vae\Wan2_1_VAE_bf16.safetensors` | 0.25 GB（共用） |
| `clip_vision\clip_vision_h.safetensors` | 1.26 GB |

**不需要 SDPose**：官方模板把驱动视频的原始帧直接喂 `pose_video`，姿态由模型内部处理。

### Kandinsky 6.0 Lite distill（VideoModels，16.5 GB）

| 文件 | 大小 |
|---|---|
| `diffusion_models\Kandinsky-6.0-Lite-distill-5s-Diffusers\transformer\diffusion_pytorch_model.safetensors` | 6.38 GB |
| `text_encoders\qwen_2.5_vl_7b_fp8_scaled.safetensors` | 9.38 GB |
| `text_encoders\clip_l.safetensors` | 0.25 GB |
| `vae\hunyuan_video_vae_bf16.safetensors` | 0.49 GB |

**可以不下音频**：`Kandinsky6Sampler` 的输入里没有音频 VAE，`Kandinsky6AudioVAEDecode` 是独立节点。跳过 `v1-44.pth` + bigvgan 省 2.2 GB。
**可以不下 VSR**：超分模型约 10 GB，出 480p 游戏帧用不上。
**可以不下 BeautifyPrompt 编码器**：它要 `qwen3.5_9b`（约 18 GB），只是改写提示词用的，删掉那个节点即可。

## 三、安装坑（按踩坑顺序）

### 1. `kandinsky6-sr` 扩展会破坏基础模型加载

```
KeyError: 'sr_params'
  @ kandinsky6_vsr/runtime/pipeline/diffusers_bundle.py: sr_params = dit_params.pop(SR_PARAMS_KEY)
```

超分扩展会拦截 Kandinsky 的加载路径，并无条件 `pop('sr_params')`——这个键只有 VSR bundle 里有。装了它，普通 Lite 模型直接加载失败。**不用超分就把 `custom_nodes\kandinsky6-sr` 移走。**

### 2. `extra_model_paths.yaml` 不能写成块字符串

```yaml
video_models: |            # ← 错，section 变成字符串
  base_path: ...
```

报 `AttributeError: 'str' object has no attribute 'pop'`。正确写法是不带 `|` 的嵌套映射。

### 3. Windows 上 `unet_name` 用反斜杠

`/models/diffusion_models` 返回的是 `Kandinsky-6.0-Lite-distill-5s-Diffusers\\transformer\\...`，用正斜杠提交会 `value_not_in_list`。**别硬编码，运行时从接口查。**

### 4. Animate-2 在 480×640 / 73 帧会原生崩溃

跑满 20 分钟后 `Fatal Python error: Aborted`，ComfyUI 进程直接消失，日志里没有 CUDA 报错。
33 帧 / 384×512 可以稳定跑完（1125 秒）。**先用小尺寸验证链路，再往上加。**

### 5. 官方模板是 UI 格式且带 subgraph

`/prompt` 只收 API 格式。转换时两个坑：
- `links` 可能是数组 `[id, 源, 源槽, 目标, 目标槽, 类型]` 而不是字典
- subgraph 的边界是 `origin_id = -10`（输入）/ `target_id = -20`（输出），要对着**实例节点自己的 inputs** 解析，不能用 subgraph 内部的 `linkIds`

widget 值错位是另一个坑：某个输入被连了线之后，UI 的 `widgets_values` 里**仍然留着**那个值，按位置赋值会把后面的参数整体错位一格。转换完要逐个核对关键节点的数值。

## 四、下载

| 源 | 实测速度 | 备注 |
|---|---|---|
| `modelscope.cn` | **19~27 MB/s** | 首选，Comfy-Org 的重打包仓库都有 |
| `huggingface.co` 直连 | 0.36 MB/s | 33 小时下不完 43 GB |
| `hf-mirror.com` | 0.22~0.68 MB/s | 备选 |

ModelScope 的 Comfy-Org 仓库和 HF 是同一批文件（大小逐字节一致，小的 config 文件 SHA256 相同），可以直接用。

## 五、端到端实测记录

| 模型 | 分辨率 / 帧数 / fps | 耗时 | 折算每秒成片 | 剪影高度波动 |
|---|---|---|---|---|
| Wan2.2 I2V-14B（4 步） | 480×640 / 33 / 16 | 90 s | 44 s | 2.3% |
| Wan2.2 I2V-14B（4 步） | 480×640 / 41 / 16 | 120 s | 47 s | 2.3% |
| MiniMax H3（4 步） | 480×640 / 73 / 24 | 160~735 s | 53~242 s | 20.2% |
| Kandinsky 6 Lite（10 步） | 480×640 / 121 / 24 | 530 s | 105 s | 6.7% |
| Wan2.2-Animate-2（10 步） | 384×512 / 33 / 24 | 1125 s | 818 s | 11.0% |

H3 的 160 秒是模型已驻留时的热跑，735 秒是冷启动第一次。

## 六、H3 的两条许可义务（分开看）

HuggingFace `MiniMaxAI/MiniMax-H3/LICENSE` 原文：

1. **标注**："You shall prominently display 'MiniMax H3' **on the user interface** of commercial product or service that uses MiniMax H3 or MiniMax H3 Works." —— 加载页底部可以做，要求是"显著"（能看清的字号）。
2. **许可证副本**："You must provide a copy of this Agreement to all such Third Parties…"，并附声明 "MiniMax H3 is licensed under the MiniMax H3 Community License Agreement, Copyright © 2026 MiniMax. All Rights Reserved." —— 这条和标注是两件事，需要在设置页放"关于/开源许可"。

地域限制是另一条：只在 Applicable Territory（排除美/欧/英/韩）内分发。
