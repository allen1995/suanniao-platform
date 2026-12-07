#!/usr/bin/env bash
# 一键预处理脚本：从原始 MP4 / GIF / MP3 提取无裁切 16:9 帧序列与 30fps RMS 音量包络
set -euo pipefail

if [ "$#" -lt 5 ]; then
  echo "用法: $0 <v01_aerial.mp4> <v02_walk.mp4> <v03_oasis.mp4> <blink.gif> <chirp.gif> <vo.mp3>"
  exit 1
fi

V01="$1"
V02="$2"
V03="$3"
GIF_BLINK="$4"
GIF_CHIRP="$5"
VO_MP3="$6"

mkdir -p assets/v01 assets/v02_16x9 assets/v03_16x9 assets/gif_blink assets/gif_chirp

# 1. 满幅 16:9 序列 (1920x1080) 与 16:9 无裁切小窗序列 (1280x720)
ffmpeg -v error -y -i "$V01" -vf "fps=30,scale=1920:1080:force_original_aspect_ratio=decrease,pad=1920:1080:(ow-iw)/2:(oh-ih)/2" -frames:v 300 -q:v 3 "assets/v01/%04d.jpg"
ffmpeg -v error -y -i "$V02" -vf "fps=30,scale=1280:720:force_original_aspect_ratio=decrease,pad=1280:720:(ow-iw)/2:(oh-ih)/2" -frames:v 300 -q:v 3 "assets/v02_16x9/%04d.jpg"
ffmpeg -v error -y -i "$V03" -vf "fps=30,scale=1280:720:force_original_aspect_ratio=decrease,pad=1280:720:(ow-iw)/2:(oh-ih)/2" -frames:v 300 -q:v 3 "assets/v03_16x9/%04d.jpg"

# 2. 提取 IP 动图序列与 30fps 配音 RMS 包络
python3 - << EOF
import os, json, subprocess, numpy as np
from PIL import Image

def dump_gif(gif_path, out_dir):
    im = Image.open(gif_path)
    idx = 0
    try:
        while True:
            fr = im.convert("RGBA").resize((160, 160), Image.Resampling.LANCZOS)
            fr.save(os.path.join(out_dir, f"{idx:03d}.png"))
            idx += 1
            im.seek(im.tell() + 1)
    except EOFError:
        pass
    return idx

n_blink = dump_gif("$GIF_BLINK", "assets/gif_blink")
n_chirp = dump_gif("$GIF_CHIRP", "assets/gif_chirp")

sr = 16000
raw_pcm = subprocess.check_output(["ffmpeg", "-v", "error", "-i", "$VO_MP3", "-f", "s16le", "-ac", "1", "-ar", str(sr), "-"])
y = np.frombuffer(raw_pcm, dtype=np.int16).astype(np.float32) / 32768.0
n_frames = int(len(y) / sr * 30)
rms_env = []
for i in range(max(1, n_frames)):
    s0 = int((i / 30.0) * sr)
    s1 = min(len(y), int(((i + 1) / 30.0) * sr))
    rms = float(np.sqrt(np.mean(y[s0:s1] ** 2))) if s1 > s0 else 0.0
    rms_env.append(rms)
mx = max(rms_env) if max(rms_env) > 1e-4 else 1.0
rms_env = [round(min(1.0, (r / mx) * 1.45), 3) for r in rms_env]

with open("assets/meta.json", "w") as f:
    json.dump({"n_blink": n_blink, "n_chirp": n_chirp, "rms": rms_env}, f)
print(f"Done: blink={n_blink}, chirp={n_chirp}, frames={len(rms_env)}")
EOF
