"""Generate assets/zhiban.ico using Pillow (no external image assets)."""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

OUT = Path(__file__).resolve().parent / "zhiban.ico"


def build(size: int = 256) -> Image.Image:
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    s = size
    draw.rounded_rectangle((6, 6, s - 6, s - 6), radius=int(s * 0.22), fill=(29, 78, 216, 255))
    # Headset arc
    w = max(6, int(s * 0.055))
    draw.arc((int(s * 0.20), int(s * 0.20), int(s * 0.80), int(s * 0.80)),
             start=180, end=360, fill=(255, 255, 255, 255), width=w)
    draw.rounded_rectangle((int(s * 0.16), int(s * 0.48), int(s * 0.29), int(s * 0.72)),
                           radius=int(s * 0.05), fill=(255, 255, 255, 255))
    draw.rounded_rectangle((int(s * 0.71), int(s * 0.48), int(s * 0.84), int(s * 0.72)),
                           radius=int(s * 0.05), fill=(255, 255, 255, 255))
    # Sound wave bars
    for x, h in ((0.40, 0.16), (0.50, 0.28), (0.60, 0.16)):
        cx = int(s * x)
        half = int(s * h / 2)
        draw.rounded_rectangle((cx - int(s * 0.022), int(s * 0.60) - half,
                                cx + int(s * 0.022), int(s * 0.60) + half),
                               radius=int(s * 0.02), fill=(147, 197, 253, 255))
    return img


if __name__ == "__main__":
    build().save(OUT, format="ICO", sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    print(f"wrote {OUT}")
