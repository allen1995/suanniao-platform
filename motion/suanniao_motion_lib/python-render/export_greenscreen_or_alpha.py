"""
蒜鸟 IP 视频动效离线批处理脚本（适用于剪映 / Premiere / DaVinci 绿幕或透明叠加素材生成）
依赖: pip install pillow numpy moviepy (本环境已内置)
"""
import os
import numpy as np
from PIL import Image, ImageDraw, ImageFont
from moviepy import VideoClip


def make_suanniao_jelly_card_clip(
    title: str,
    subtitle: str,
    width: int = 1920,
    height: int = 1080,
    duration: float = 3.0,
    fps: int = 30,
    bg_color=(0, 255, 0),  # 默认绿幕，可直接改 (24, 21, 40) 月光夜色
    font_path: str = "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
) -> VideoClip:
    """生成带 Q 弹果冻缓动曲线的卡片入场视频片段"""

    def jelly_ease(t: float) -> float:
        # 近似 cubic-bezier(0.34, 1.56, 0.64, 1) 的回弹曲线
        if t <= 0:
            return 0.0
        if t >= 1:
            return 1.0
        c1 = 1.70158
        c3 = c1 + 1.0
        return 1.0 + c3 * pow(t - 1.0, 3) + c1 * pow(t - 1.0, 2)

    font_title = ImageFont.truetype(font_path, 64) if os.path.exists(font_path) else ImageFont.load_default()
    font_sub = ImageFont.truetype(font_path, 38) if os.path.exists(font_path) else ImageFont.load_default()

    def render_frame(t: float):
        img = Image.new("RGB", (width, height), bg_color)
        draw = ImageDraw.Draw(img)

        enter_p = jelly_ease(min(1.0, t / 0.7))
        idle_y = np.sin(t * 2.5) * 6.0 if t > 0.7 else 0.0

        card_w = int(860 * (0.4 + 0.6 * enter_p))
        card_h = int(320 * (0.4 + 0.6 * enter_p))
        cx, cy = width // 2, int(height // 2 + (1 - enter_p) * 90 + idle_y)
        x0, y0 = cx - card_w // 2, cy - card_h // 2
        x1, y1 = cx + card_w // 2, cy + card_h // 2

        # 左侧薰衣草紫 + 右侧青色边缘光模拟
        draw.rounded_rectangle([x0 - 6, y0, x1 - 6, y1], radius=32, fill=(232, 168, 255))
        draw.rounded_rectangle([x0 + 6, y0, x1 + 6, y1], radius=32, fill=(125, 249, 255))
        # 主粘土白卡片
        draw.rounded_rectangle([x0, y0, x1, y1], radius=32, fill=(247, 248, 252), outline=(255, 255, 255), width=4)

        if enter_p > 0.35:
            draw.text((x0 + 56, y0 + 68), title, font=font_title, fill=(30, 27, 46))
            draw.text((x0 + 56, y0 + 168), subtitle, font=font_sub, fill=(245, 158, 45))

        return np.array(img)

    return VideoClip(render_frame, duration=duration).with_fps(fps)


if __name__ == "__main__":
    clip = make_suanniao_jelly_card_clip(
        title="蒜鸟小课堂：别内耗啦",
        subtitle="遇到烦心事，先吃颗瓜子压压惊",
        duration=2.5,
    )
    clip.write_videofile("suanniao_card_greenscreen.mp4", codec="libx264", audio=False)
    print("Exported suanniao_card_greenscreen.mp4")
