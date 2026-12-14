"""몽이 얼굴 아이콘(pet.ico)을 만든다.  python make_icon.py"""
import math
import os

from PIL import Image, ImageDraw

INK = (58, 46, 57, 255)
BODY = (255, 214, 224, 255)
CHEEK = (255, 143, 171, 255)
EAR_IN = (255, 143, 171, 255)
BELLY = (255, 250, 245, 255)

N = 1024                     # 크게 그린 뒤 줄여서 부드럽게
img = Image.new("RGBA", (N, N), (0, 0, 0, 0))
d = ImageDraw.Draw(img)
s = N / 256
lw = int(9 * s)


def P(*pts):
    return [(x * s, y * s) for x, y in pts]


def ear(cx, side):
    outer = P((cx - 34, 110), (cx + side * 8, 18), (cx + 34, 110))
    d.polygon(outer, fill=BODY, outline=INK, width=lw)
    inner = P((cx - 16, 96), (cx + side * 6, 46), (cx + 16, 96))
    d.polygon(inner, fill=EAR_IN)


ear(70, -1)
ear(186, 1)
# 몸(얼굴)
d.ellipse(P((14, 52), (242, 250)), fill=BODY, outline=INK, width=lw)
# 배
d.ellipse(P((64, 168), (192, 246)), fill=BELLY)
# 눈
for ex in (92, 164):
    d.ellipse(P((ex - 13, 112), (ex + 13, 150)), fill=INK)
    d.ellipse(P((ex - 6, 118), (ex + 3, 130)), fill=(255, 255, 255, 255))
# 볼
for cx in (56, 200):
    d.ellipse(P((cx - 20, 150), (cx + 20, 170)), fill=CHEEK)
# 입 (w 모양)
pts = []
for k in range(41):
    u = k / 40
    x = 110 + 36 * u
    y = 160 + 7 * abs(math.sin(u * math.pi * 2))
    pts.append((x * s, y * s))
d.line(pts, fill=INK, width=int(6 * s), joint="curve")

out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "pet.ico")
img.resize((256, 256), Image.LANCZOS).save(
    out, sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
img.resize((256, 256), Image.LANCZOS).save(out.replace(".ico", "_icon.png"))
print(out)
