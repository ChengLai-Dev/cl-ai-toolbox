---
name: fast-download
description: 在国内网络下载 Git 仓库、GitHub Release 资产、pip/uv/npm 包、HuggingFace/ModelScope 模型、PyTorch wheel、Docker 镜像时先实测速度选最快的源，并做分级哈希校验。Use when 下载任何文件/模型/依赖、git clone 超时中断、下载 releases/download 资产、pip/uv/pip install 慢、npm install 慢、hf download 卡住、或官方源报 early EOF、connection timed out。
---

# 快速下载源

官方源在国内多数不可达。按决策表选源，失败后走降级链。

## 强制前置：先测速，再下载

**任何下载/安装动作开始前必须执行，禁止不测速直接开下：**

1. 先跑 `probe.ps1` 或对候选源做 ≥20MB 的实测（1MB 样本只用于横向比较，不能当真实带宽）。
2. 按实测吞吐选源；候选源实测 **< 1 MB/s、不足最快候选源的 1/3、或明显低于历史正常值** → 判定为速度异常，**禁止开下**，立即换下一个候选源并复测。
3. 大文件开下后盯前 20–50MB 的实际吞吐；出现停滞、超时或远低于实测速度，立即中止换源，不要干等。
4. 禁止因为「官方源应该没问题」就直接用 `download.pytorch.org`、`github.com`、`huggingface.co`、`pypi.org` 等官方源开下。

## 决策表

| 场景 | 首选 | 备选 |
|---|---|---|
| GitHub clone / Release / raw | `gh-proxy.com` 前缀 | `ghfast.top` 前缀 |
| pip / uv | 华为云 | 腾讯云 → 阿里云 |
| npm | npmmirror | 腾讯云 |
| HuggingFace | ModelScope | hf-mirror |
| PyTorch wheel（uv/pip 的 `+cuXXX`） | 先测速：上交镜像 `mirror.sjtu.edu.cn/pytorch-wheels/cuXXX/` | 官方 `download.pytorch.org`（实测常仅 0.2–0.3 MB/s，最后才选） |

速度数据、失效源清单、全局配置见 `REFERENCE.md`。

## 执行

### Git

```
git clone https://gh-proxy.com/https://github.com/OWNER/REPO.git
curl.exe -L -O "https://gh-proxy.com/https://github.com/OWNER/REPO/releases/download/TAG/FILE"
```

前缀只作用于本次命令，`git push` 走原地址。子模块要单独加前缀。优先 `--depth 1 --single-branch`。

### pip / npm

```
pip install -i https://repo.huaweicloud.com/repository/pypi/simple --trusted-host repo.huaweicloud.com PACKAGE
npm install --registry https://registry.npmmirror.com PACKAGE
```

### PyTorch wheel（uv / pip）

`torch==X.Y.Z+cuNNN` 官方源 `download.pytorch.org` 在国内实测只有 0.2–0.3 MB/s，3GB 的 wheel 要下几个小时。必须先测速再选：

```powershell
# 先测：官方 vs 上交镜像（各取 20MB Range）
curl.exe -o NUL -s -L --max-time 8 --range 0-20971519 -w "%{speed_download}`n" `
  "https://mirror.sjtu.edu.cn/pytorch-wheels/cu128/torch-2.8.0%2Bcu128-cp311-cp311-win_amd64.whl"
curl.exe -o NUL -s -L --max-time 8 --range 0-20971519 -w "%{speed_download}`n" `
  "https://download.pytorch.org/whl/cu128/torch-2.8.0%2Bcu128-cp311-cp311-win_amd64.whl"
```

实测（2026-12-17，20MB 样本）：上交镜像 **6.86 MB/s**，官方 **0.26 MB/s**（差 26 倍）。选快源后通过 `UV_DEFAULT_INDEX` / `--index-url` / `--extra-index-url` 指过去；若 `uv sync` 已按 `uv.lock` 走官方源，改 `pyproject.toml` 的 `[[tool.uv.index]]` 或先在浏览器/curl 把 wheel 下到本地再用 `uv pip install` 装。

### HuggingFace

```
$env:HF_ENDPOINT = "https://hf-mirror.com"
hf download REPO_ID --local-dir DEST
```

ModelScope 更快，但同名仓库不是字节级镜像，替换前先比对文件。

## 降级链

```
首选 → 备选 → 官方直连
```

只在上一级失败时降级，逐级记录失败原因。

## 分级校验

| 级别 | 对象 | 做法 |
|---|---|---|
| 强制 | GitHub Release | `assets[].digest` 对比 `Get-FileHash` |
| 强制 | 模型权重 | `hf download` 内置校验；ModelScope 替代品逐文件比对 |
| 交给工具 | pip / npm / git | `--require-hashes`、lockfile `integrity`、commit SHA |

```powershell
$rel = curl.exe -s "https://api.github.com/repos/OWNER/REPO/releases/latest" | ConvertFrom-Json
$rel.assets | Select-Object name, size, digest
Get-FileHash .\FILE -Algorithm SHA256
```

## 注意

- 小文件测不出真实带宽，判断速度用 20MB 以上的样本。
- 复测：`pwsh -NoProfile -File "D:\Code\.config\opencode\skills\fast-download\scripts\probe.ps1" -Type all`
