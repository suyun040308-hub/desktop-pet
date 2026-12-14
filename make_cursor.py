"""캐릭터 위에서 쓰는 '손바닥 편' 커서(hand_open.cur)를 만든다.  python make_cursor.py"""
import math
import os
import struct

from PIL import Image, ImageDraw, ImageFilter

N = 256                                   # 크게 그린 뒤 줄임
INK = (58, 46, 57, 255)
GLOVE = (255, 255, 255, 255)
CUFF = (255, 184, 204, 255)
HOT = (0.50, 0.55)                        # 핫스팟: 손바닥 가운데 (비율)


def outlined(mask, fill, t=15):
    """mask 모양을 fill 색으로 칠하고 바깥에 진한 테두리."""
    img = Image.new("RGBA", (N, N), (0, 0, 0, 0))
    img.paste(INK, (0, 0), mask.filter(ImageFilter.MaxFilter(t)))
    img.paste(fill, (0, 0), mask)
    return img


def add_finger(mask, cx, base, length, w, ang):
    layer = Image.new("L", (N, N), 0)
    ImageDraw.Draw(layer).rounded_rectangle((cx - w / 2, base - length, cx + w / 2, base + 30),
                                           radius=w / 2, fill=255)
    layer = layer.rotate(ang, center=(cx, base), resample=Image.BICUBIC).point(lambda v: 255 if v > 120 else 0)
    return Image.composite(Image.new("L", (N, N), 255), mask, layer)


def draw_hand():
    """통통한 만화 장갑: 흰 장갑 + 분홍 소매."""
    m = Image.new("L", (N, N), 0)
    ImageDraw.Draw(m).ellipse((58, 92, 200, 222), fill=255)              # 손바닥
    for cx, ln, w, ang in ((82, 70, 40, 16), (116, 86, 42, 4), (150, 80, 40, -8), (182, 60, 36, -22)):
        m = add_finger(m, cx, 118, ln, w, ang)
    m = add_finger(m, 66, 178, 58, 42, 62)                                # 엄지
    img = outlined(m, GLOVE)
    d = ImageDraw.Draw(img)
    for x0, x1 in ((99, 101), (133, 135), (166, 168)):                    # 손가락 사이 주름
        d.line((x0, 104, x1, 128), fill=INK, width=7)
    d.arc((92, 150, 168, 200), 200, 340, fill=(210, 202, 212, 255), width=6)
    cuff = Image.new("L", (N, N), 0)                                      # 소매
    ImageDraw.Draw(cuff).rounded_rectangle((78, 200, 182, 246), radius=20, fill=255)
    img.alpha_composite(outlined(cuff, CUFF))
    ImageDraw.Draw(img).line((92, 214, 168, 214), fill=(255, 230, 238, 255), width=6)
    return img


def to_dib(im):
    """32비트 BGRA DIB + AND 마스크 (CUR/ICO 안에 들어가는 형식)."""
    w, h = im.size
    header = struct.pack("<IiiHHIIiiII", 40, w, h * 2, 1, 32, 0, 0, 0, 0, 0, 0)
    px = im.load()
    rows = []
    for y in range(h - 1, -1, -1):                        # 아래에서 위로
        rows.append(b"".join(struct.pack("BBBB", px[x, y][2], px[x, y][1], px[x, y][0], px[x, y][3])
                             for x in range(w)))
    and_row = ((w + 31) // 32) * 4
    and_mask = b"\x00" * (and_row * h)
    return header + b"".join(rows) + and_mask


def save_cur(img, path, sizes=(32,)):
    blobs = []
    for s in sizes:
        blobs.append((s, to_dib(img.resize((s, s), Image.LANCZOS))))
    out = struct.pack("<HHH", 0, 2, len(blobs))
    offset = 6 + 16 * len(blobs)
    entries, data = b"", b""
    for s, blob in blobs:
        hx, hy = int(s * HOT[0]), int(s * HOT[1])
        entries += struct.pack("<BBBBHHII", s % 256, s % 256, 0, 0, hx, hy, len(blob), offset)
        offset += len(blob)
        data += blob
    with open(path, "wb") as fp:
        fp.write(out + entries + data)


if __name__ == "__main__":
    here = os.path.dirname(os.path.abspath(__file__))
    hand = draw_hand().crop((20, 10, 246, 254)).resize((N, N), Image.LANCZOS)   # 여백 줄이기
    save_cur(hand, os.path.join(here, "hand_open.cur"))
    hand.resize((128, 128), Image.LANCZOS).save(os.path.join(here, "hand_open_preview.png"))
    print("saved hand_open.cur")
