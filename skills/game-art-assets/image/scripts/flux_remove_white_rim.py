"""用本地 ComfyUI 的 FLUX 3 Klein（参考图编辑）去掉 AI 出图里画进角色的白色描边，
再把原图的 alpha 带回来，输出可直接进切件管线的 RGBA PNG。

为什么不是抠图：白色描边在角色内部，任何 matte/分割模型都判定它是角色的一部分。
参考图编辑模型会按指令重画这一圈，代价是细节会轻微简化。

用法：
    python flux_remove_white_rim.py --input source.png --output clean.png
    python flux_remove_white_rim.py --input source.png --output clean.png --seed 7

前提：ComfyUI 已用 flux3 模型起在 127.0.0.1:8188（见 skill 的快速开始）。
"""

import argparse
import json
import os
import time
import urllib.parse
import urllib.request
import uuid

import numpy as np
from PIL import Image

DEFAULT_HOST = "http://127.0.0.1:8188"
DEFAULT_PROMPT = (
    "Remove the white outline stroke around the character: the white rim inside the black "
    "contour must be filled with the neighbouring colours. Keep the black contour line, the "
    "pose and every other detail unchanged."
)
FLUX = {
    "model": "flux3-image-klein-int8-convrot.safetensors",
    "clip": "qwen3vl_4b_int8_convrot.safetensors",
    "vae": "flux2-vae.safetensors",
    "steps": 16,
    "cfg": 1.0,
    "sampler": "euler",
    "scheduler": "simple",
}


def post_json(host, path, payload):
    request = urllib.request.Request(
        host + path, data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=60) as response:
        return json.loads(response.read().decode("utf-8"))


def get_json(host, path):
    with urllib.request.urlopen(host + path, timeout=60) as response:
        return json.loads(response.read().decode("utf-8"))


def upload_image(host, path):
    boundary = "----rim" + uuid.uuid4().hex
    with open(path, "rb") as handle:
        content = handle.read()
    body = b""
    body += ("--%s\r\nContent-Disposition: form-data; name=\"image\"; filename=\"%s\"\r\n"
             "Content-Type: image/png\r\n\r\n" % (boundary, os.path.basename(path))).encode("utf-8")
    body += content
    body += ("\r\n--%s\r\nContent-Disposition: form-data; name=\"overwrite\"\r\n\r\ntrue\r\n"
             "--%s--\r\n" % (boundary, boundary)).encode("utf-8")
    request = urllib.request.Request(
        host + "/upload/image", data=body,
        headers={"Content-Type": "multipart/form-data; boundary=%s" % boundary})
    with urllib.request.urlopen(request, timeout=120) as response:
        return json.loads(response.read().decode("utf-8"))["name"]


def build_graph(image_name, prompt, seed, prefix):
    return {
        "1": {"class_type": "UNETLoader",
              "inputs": {"unet_name": FLUX["model"], "weight_dtype": "default"}},
        "2": {"class_type": "CLIPLoader",
              "inputs": {"clip_name": FLUX["clip"], "type": "flux3", "device": "default"}},
        "3": {"class_type": "VAELoader", "inputs": {"vae_name": FLUX["vae"]}},
        "4": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["2", 0], "text": prompt}},
        "11": {"class_type": "LoadImage", "inputs": {"image": image_name, "upload": "image"}},
        # resolution 必须是字符串选项；写成 {"resolution": ...} 会报 missing argument
        "17": {"class_type": "ReferenceMultiLatent",
               "inputs": {"positive": ["4", 0], "vae": ["3", 0],
                          "resolution": "keep resolution", "images.image0": ["11", 0]}},
        "7": {"class_type": "KSampler",
              "inputs": {"model": ["1", 0], "positive": ["17", 0], "negative": ["17", 1],
                         "latent_image": ["17", 2], "seed": seed,
                         "steps": FLUX["steps"], "cfg": FLUX["cfg"],
                         "sampler_name": FLUX["sampler"], "scheduler": FLUX["scheduler"],
                         "denoise": 1.0}},
        "8": {"class_type": "VAEDecode", "inputs": {"samples": ["7", 0], "vae": ["3", 0]}},
        "9": {"class_type": "SaveImage", "inputs": {"images": ["8", 0], "filename_prefix": prefix}},
    }


def run_edit(host, image_name, prompt, seed, prefix, timeout):
    response = post_json(host, "/prompt", {"prompt": build_graph(image_name, prompt, seed, prefix),
                                           "client_id": "white-rim-remover"})
    prompt_id = response.get("prompt_id")
    if not prompt_id:
        raise RuntimeError("提交失败：%s" % response)
    deadline = time.time() + timeout
    while time.time() < deadline:
        history = get_json(host, "/history/" + prompt_id)
        if prompt_id in history:
            entry = history[prompt_id]
            if entry.get("status", {}).get("status_str") == "error":
                raise RuntimeError("执行失败：%s" % json.dumps(entry["status"], ensure_ascii=False)[:800])
            images = [item for node in (entry.get("outputs") or {}).values()
                      for item in node.get("images", [])]
            if images:
                return images[0]
        time.sleep(2)
    raise RuntimeError("超时：%s" % prompt_id)


def download(host, image_info, output_path):
    query = urllib.parse.urlencode({
        "filename": image_info["filename"],
        "subfolder": image_info.get("subfolder", ""),
        "type": image_info.get("type", "output"),
    })
    with urllib.request.urlopen(host + "/view?" + query, timeout=120) as response:
        data = response.read()
    with open(output_path, "wb") as handle:
        handle.write(data)


def main():
    parser = argparse.ArgumentParser(description="去掉角色内部的白色描边（FLUX 参考图编辑）")
    parser.add_argument("--input", required=True, help="带 alpha 的源图")
    parser.add_argument("--output", required=True, help="输出 RGBA PNG")
    parser.add_argument("--prompt", default=DEFAULT_PROMPT)
    parser.add_argument("--seed", type=int, default=1001)
    parser.add_argument("--host", default=DEFAULT_HOST)
    parser.add_argument("--timeout", type=int, default=900)
    arguments = parser.parse_args()

    original = Image.open(arguments.input).convert("RGBA")
    image_name = upload_image(arguments.host, arguments.input)
    raw_path = os.path.splitext(arguments.output)[0] + "_flux_rgb.png"
    info = run_edit(arguments.host, image_name, arguments.prompt, arguments.seed,
                    "white_rim_fix", arguments.timeout)
    download(arguments.host, info, raw_path)

    # FLUX 输出是不带 alpha 的黑底图：位置和输入一致，直接沿用原图 alpha
    edited = Image.open(raw_path).convert("RGB")
    if edited.size != original.size:
        edited = edited.resize(original.size, Image.LANCZOS)
    result = edited.convert("RGBA")
    result.putalpha(original.getchannel("A"))
    result.save(arguments.output)

    alpha = np.array(result.getchannel("A"))
    print("输出 %s（透明像素 %d）" % (arguments.output, int((alpha == 0).sum())))
    print("中间产物 %s" % raw_path)


if __name__ == "__main__":
    main()
