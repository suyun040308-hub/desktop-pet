"""데스크탑 펫 '몽이' — 바탕화면 위를 돌아다니는 작은 캐릭터들.

조작
  - 왼쪽 드래그: 들어서 옮기기 (놓으면 떨어짐, 창 위에 올려놓을 수도 있음)
  - 더블클릭: 쓰다듬기
  - 마우스 올리기: 이름과 배부름/기분 보기
  - 오른쪽 클릭: 메뉴 (밥 주기, 재우기, 따라오기, 장난감, 뽀모도로, 타이머,
                       건강 알림, 친구 부르기/보내기, 종료)

장난감 (오른쪽 클릭 → 장난감)
  - 공: 펫들이 달려가서 뻥 차요. 공을 드래그해서 던질 수도 있어요.
  - 비눗방울 막대: 마우스 커서에 막대가 달려요. 클릭할 때마다 고리에서 방울이 나와
    천천히 아래로 내려가요. 펫들이 달려가서 터뜨려요. 펫을 클릭하거나 오른쪽 클릭하면 치워요.
  - 깃털 낚싯대: 마우스를 따라다니고, 펫들이 잡으려고 폴짝 뛰어요. 펫이나 깃털을 클릭하면 치워요.
  - 장난감에서 오른쪽 클릭하면 치워요.

배부름·기분은 시간이 지나면 줄어들고, save.json에 저장되어 다음 실행 때 이어집니다.
"""
import ctypes
import json
import math
import os
import queue
import random
import re
import socket
import threading
import time
import tkinter as tk
import winsound
from ctypes import wintypes
from tkinter import font as tkfont
from tkinter import simpledialog

try:  # Tk를 만들기 전에 DPI 인식을 켜야 창 좌표와 화면 좌표가 일치함
    ctypes.windll.shcore.SetProcessDpiAwareness(1)
except Exception:
    pass

user32 = ctypes.windll.user32
dwmapi = ctypes.windll.dwmapi

KEY = "#ff00fe"           # 투명 처리할 배경색
W, H = 180, 175           # 펫 창 크기
FOOT = H - 6              # 창 위쪽에서 발바닥(그림자)까지 거리
TICK = 33                 # ms (약 30fps)
INK = "#3a2e39"
BELLY = "#fffaf5"
PORT = 47652                # 이미 켜져 있는지 확인하는 데 쓰는 로컬 포트
_HAND = os.path.join(os.path.dirname(os.path.abspath(__file__)), "hand_open.cur")
PET_CURSOR = "@" + _HAND.replace("\\", "/") if os.path.exists(_HAND) else "hand2"
SAVE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "save.json")

# 이름, 몸 색, 진한 색, 볼 색
PALETTE = [
    ("몽이", "#ffd6e0", "#f4a7bb", "#ff8fab"),
    ("콩이", "#c8f0d8", "#8fd4ac", "#ff9eb0"),
    ("별이", "#fff0b3", "#f0cf6a", "#ffa07a"),
    ("솜이", "#e3dcff", "#b9a9f0", "#ff9ec4"),
    ("보리", "#cfe8ff", "#93c4f0", "#ff9eb0"),
]
COLORS = {p[0]: p[1:] for p in PALETTE}

LINES_IDLE = ["심심해~", "뭐 해?", "오늘도 화이팅!", "쉬엄쉬엄 해~", "흥얼흥얼♪", "날씨 좋다~"]
LINES_HUNGRY = ["배고파...", "꼬르륵...", "밥 줘~"]
LINES_SAD = ["놀아줘...", "심심해..."]
LINES_PET = ["헤헤", "좋아!", "더 해줘~", "♥"]
LINES_FOOD = ["냠냠!", "맛있다!", "고마워!"]
LINES_NIGHT = ["졸려...", "이제 자야지~", "늦었다..."]
LINES_RUB = ["쓰담쓰담~", "간지러워!", "헤헤 좋아", "더 해줘~"]
LINES_DIZZY = ["어지러워~", "빙글빙글...", "별이 보여..."]

# 땅 위에 있는 상태들 (그림자 있음, 바닥을 따라감)
GROUND_STATES = {"idle", "walk", "sleep", "happy", "yawn", "dance", "eat", "dizzy",
                 "chase", "sneeze", "play"}
# 다른 행동으로 끊기지 않고 끝까지 하는 상태
BUSY_STATES = {"yawn", "dance", "eat", "dizzy", "chase", "sneeze", "play"}
LINES_TOY = {"ball": ["공이다!", "공놀이 하자!", "내 공이야!"],
             "bubble": ["비눗방울이다!", "퐁퐁 터뜨릴래!", "와아~"],
             "wand": ["비눗방울이다!", "퐁퐁 터뜨릴래!", "와아~ 더 불어줘!"],
             "feather": ["깃털이다!", "잡을 거야!", "살랑살랑~"]}

FOCUS_SEC, BREAK_SEC = 25 * 60, 5 * 60
WATER_SEC, STRETCH_SEC = 60 * 60, 45 * 60


# ---------------------------------------------------------------- 화면 / 창 정보
def work_area():
    """작업 표시줄을 뺀 화면 영역 (left, top, right, bottom)."""
    r = wintypes.RECT()
    user32.SystemParametersInfoW(0x30, 0, ctypes.byref(r), 0)
    return r.left, r.top, r.right, r.bottom


SKIP_CLASSES = {"Shell_TrayWnd", "Shell_SecondaryTrayWnd", "Progman", "WorkerW",
                "TkTopLevel", "TkChild", "#32768", "Windows.UI.Core.CoreWindow"}
_EnumProc = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)


def list_windows():
    """보이는 일반 창 목록을 위쪽(앞) 창부터: [(hwnd, l, t, r, b), ...]"""
    out = []

    def cb(hwnd, _lp):
        if not user32.IsWindowVisible(hwnd) or user32.IsIconic(hwnd):
            return True
        if user32.GetWindowTextLengthW(hwnd) == 0:
            return True
        ex = user32.GetWindowLongW(hwnd, -20)           # GWL_EXSTYLE
        if ex & 0x80 or ex & 0x20:                       # 도구 창 / 클릭 통과 오버레이
            return True
        cloaked = ctypes.c_int(0)
        dwmapi.DwmGetWindowAttribute(hwnd, 14, ctypes.byref(cloaked), 4)
        if cloaked.value:
            return True
        buf = ctypes.create_unicode_buffer(64)
        user32.GetClassNameW(hwnd, buf, 64)
        if buf.value in SKIP_CLASSES:
            return True
        r = wintypes.RECT()
        if dwmapi.DwmGetWindowAttribute(hwnd, 9, ctypes.byref(r), ctypes.sizeof(r)) != 0:
            user32.GetWindowRect(hwnd, ctypes.byref(r))
        if r.right - r.left < 150 or r.bottom - r.top < 80:
            return True
        out.append((hwnd, r.left, r.top, r.right, r.bottom))
        return True

    user32.EnumWindows(_EnumProc(cb), 0)
    return out


class _LASTINPUT(ctypes.Structure):
    _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]


def idle_seconds():
    """마지막 키보드·마우스 입력 뒤로 몇 초 지났는지."""
    li = _LASTINPUT()
    li.cbSize = ctypes.sizeof(li)
    if not user32.GetLastInputInfo(ctypes.byref(li)):
        return 999.0
    return ((ctypes.windll.kernel32.GetTickCount() - li.dwTime) & 0xFFFFFFFF) / 1000.0


QUIET_ON_SEC = 15         # 이 시간 안에 입력이 있으면 '작업 중'
QUIET_OFF_SEC = 60        # 이만큼 손을 떼고 있으면 다시 자유롭게 놀기


def mmss(sec):
    sec = max(0, int(sec))
    return f"{sec // 60:02d}:{sec % 60:02d}"


# ---------------------------------------------------------------- 펫 하나
class Pet:
    def __init__(self, app, name, fullness=80.0, mood=80.0, x=None, drop=False):
        self.app = app
        self.name = name
        self.body, self.body_dark, self.cheek = COLORS[name]
        self.fullness = float(fullness)
        self.mood = float(mood)

        self.win = tk.Toplevel(app.root)
        self.win.overrideredirect(True)
        self.win.attributes("-topmost", True)
        self.win.attributes("-transparentcolor", KEY)
        self.win.configure(bg=KEY)
        self.cv = tk.Canvas(self.win, width=W, height=H, bg=KEY, highlightthickness=0)
        try:                                            # 캐릭터에 닿으면 손바닥 편 커서
            self.cv.configure(cursor=PET_CURSOR)
        except tk.TclError:
            self.cv.configure(cursor="hand2")
        self.cv.pack()

        self.x = float(x if x is not None else random.randint(app.left, app.right - W))
        self.y = float(app.top if drop else app.floor_y)
        self.vx = self.vy = 0.0
        self.facing = 1
        self.on_hwnd = None        # 올라타 있는 창
        self.hud = TimerHud(app, self)   # 머리 위 카드 (밥·기분, 타이머)
        self.on_left = 0

        self.state = "fall" if drop else "idle"
        self.state_t = 40
        self.t = random.randint(0, 100)
        self.blink = 0
        self.bubble = None         # [text, 남은 틱]
        self.parts = []            # 떠오르는 하트·음표 등
        self.state_len = 1
        self.wave_t = 0            # 인사하는 중 (틱)
        self.blush = 0             # 볼 빨개짐 (틱)
        self.fly = None            # 나비 [x, y, t] (캔버스 좌표)
        self.press_times = []      # 연타 감지
        self.dizzy_pending = False
        self.rub_dir = 0           # 쓰다듬기(마우스 문지르기) 감지
        self.rub_flips = []
        self.last_mx = None
        self.rub_cool = 0.0
        self.wave_cool = 0.0
        self.drag_off = None
        self.toy = None            # 갖고 노는 장난감
        self.walk_target = None    # 정해진 곳으로 걸어가기 (쉬는 자리)
        self.near = False          # 커서가 가까이 와 있는지
        self.greet_cool = 0.0
        self.play_until = 0.0
        self.jump_cool = 0
        self.moving = False
        self.idle_count = 0
        self.hover = False
        self.last_greet = time.time()
        self.follow_var = tk.BooleanVar(value=False)

        self.cv.bind("<ButtonPress-1>", self.on_press)
        self.cv.bind("<B1-Motion>", self.on_drag)
        self.cv.bind("<ButtonRelease-1>", self.on_release)
        self.cv.bind("<Double-Button-1>", self.on_pet)
        self.cv.bind("<Button-3>", self.on_menu)
        self.cv.bind("<Enter>", self.on_enter)
        self.cv.bind("<Leave>", self.on_leave)
        self.cv.bind("<Motion>", self.on_motion)

    @property
    def is_main(self):
        return self.app.pets and self.app.pets[0] is self

    @property
    def grounded(self):
        return self.state in GROUND_STATES

    @property
    def gloomy(self):
        return self.mood < 30 or self.fullness < 20

    def destroy(self):
        if getattr(self, "hud", None):
            self.hud.win.destroy()
        self.win.destroy()

    # ---------- 상태 ----------
    def set_state(self, s, dur=0):
        self.state, self.state_t = s, dur
        self.state_len = max(1, dur)
        if s != "chase":
            self.fly = None
        if s != "play":
            self.toy = None
        self.walk_target = None
        if s == "walk":
            self.facing = random.choice((-1, 1))
            speed = 1.2 if self.fullness < 30 else 2.2
            self.vx = speed * self.facing
        if s == "sleep":
            self.bubble = None

    def say(self, text, dur=70, force=False):
        if self.app.quiet and not force:
            px, py = self.app.pointer
            if math.hypot(px - (self.x + W / 2), py - (self.y + H / 2)) > 220:
                return
        self.bubble = [text, dur]

    @property
    def quiet(self):
        return self.app.quiet and not self.follow_var.get()

    def jump(self, vy=-9.0, vx=0.0):
        self.state = "jump"
        self.vy, self.vx = vy, vx
        self.on_hwnd = None

    def emit(self, text, x, y, color="#ff4d79", life=40, vx=0.0, vy=-1.2, size=14):
        self.parts.append([x, y, life, text, color, vx, vy, size])

    def hearts(self, n=3, y=80):
        for _ in range(n):
            self.emit("♥", W / 2 + random.randint(-30, 30), y + random.randint(-5, 5))

    def play_with(self, toy, talk=True):
        self.set_state("play", 999)
        self.toy = toy
        self.play_until = time.time() + random.uniform(8, 16)
        self.jump_cool = 0
        self.idle_count = 0
        if talk:
            self.say(random.choice(LINES_TOY[toy.kind]), 45)

    def update_play(self):
        toy = self.toy
        bubbly = toy is not None and toy.kind in ("wand", "bubble")
        if bubbly:
            live = [t for t in self.app.toys if t.kind == "bubble" and t.alive and not t.popping]
            if live:
                if toy.kind == "wand" or not toy.alive or toy.popping or self.t % 8 == 0:
                    me = self.x + W / 2
                    toy = self.toy = min(live, key=lambda b: abs(b.cx + b.vx * 12 - me)
                                         + max(0.0, (self.y + 60) - b.cy) * 0.3)
                self.play_until = max(self.play_until, time.time() + 3)   # 방울이 있으면 계속
            elif toy.kind == "bubble":
                wands = [t for t in self.app.toys if t.kind == "wand"]
                toy = self.toy = wands[0] if wands else None
        if not toy or not toy.alive or time.time() > self.play_until:
            self.set_state("happy", 30)
            if random.random() < 0.5:
                self.say(random.choice(["재밌었다!", "헥헥...", "또 놀자!"]), 45)
            return
        lead = 12 if toy.kind == "bubble" else 0      # 방울이 갈 곳을 미리 봄
        dx = (toy.cx + toy.vx * lead - W / 2) - self.x
        speed = 4.8 if toy.kind == "bubble" else 3.6
        self.moving = abs(dx) > 10
        if self.moving:
            self.facing = 1 if dx > 0 else -1
            self.x += max(-speed, min(speed, dx * 0.15))
        self.jump_cool -= 1
        reach = 70 if toy.kind == "bubble" else 50
        if self.jump_cool > 0 or abs(dx) > reach or toy.kind == "wand":
            return
        height = (self.y + 95) - (toy.cy + toy.vy * (15 if toy.kind == "bubble" else 0))
        if toy.kind == "ball" and abs(toy.y + toy.S - (self.y + FOOT)) < 40:
            d = self.facing if abs(dx) > 5 else random.choice((-1, 1))
            toy.kick(d * random.uniform(6, 11), -random.uniform(5, 10))
            self.jump_cool = 25
            if random.random() < 0.4:
                self.say(random.choice(["뻥!", "에잇!", "슛!"]), 25)
        elif 20 < height < 340:
            self.jump_cool = 16 if toy.kind == "bubble" else 30
            self.jump(-math.sqrt(2 * 0.8 * (height + 15)), vx=dx * 0.05)

    def pick_quiet(self):
        """작업 중: 화면 오른쪽 구석 자기 자리로 가서 조용히 쉼."""
        rest = self.app.rest_x(self)
        if abs(rest - self.x) > 24:
            self.set_state("walk", 9999)
            self.walk_target = rest
            return
        acts = {"idle": 60, "sleep": 25 if self.idle_count > 3 else 0, "yawn": 10}
        act = random.choices(list(acts), weights=list(acts.values()))[0]
        if act == "sleep":
            self.idle_count = 0
            self.set_state("sleep", random.randint(300, 600))
        elif act == "yawn":
            self.set_state("yawn", 60)
        else:
            self.set_state("idle", random.randint(90, 200))

    def pick_next(self):
        self.idle_count += 1
        toys = [t for t in self.app.toys if t.alive]
        menu = self.app.menu
        if (menu and menu.pet is self) or (self.near and not toys and not self.follow_var.get()):
            self.set_state("idle", random.randint(60, 120))
            return
        if self.quiet and not toys:
            self.pick_quiet()
            return
        if toys and not self.app.focus_mode and random.random() < 0.55:
            self.play_with(random.choice(toys))
            return
        hour = time.localtime().tm_hour
        night = hour >= 23 or hour < 6
        focus = self.app.focus_mode
        r = random.random()
        targets = self.surfaces_above()
        if self.idle_count > 6 and r < (0.4 if night else 0.2) and not focus:
            self.idle_count = 0
            self.set_state("sleep", random.randint(250, 500))
            return
        if targets and r < 0.3:
            gy = random.choice(targets)
            self.jump(-math.sqrt(2 * 0.8 * (self.y - gy + 25)))
            self.say("영차!", 30)
            return

        sleepy = night or self.mood < 40
        happy = self.mood >= 60 and self.fullness >= 40
        acts = {
            "walk": 38,
            "jump": 7,
            "idle": 25,
            "yawn": 12 if sleepy else 4,
            "dance": 7 if happy and not focus else 0,
            "chase": 6 if happy and not focus else 0,
            "sneeze": 3,
        }
        act = random.choices(list(acts), weights=list(acts.values()))[0]
        if act == "walk":
            self.set_state("walk", random.randint(40, 140))
        elif act == "jump":
            self.jump()
        elif act == "yawn":
            self.set_state("yawn", 60)
            self.say("하암~", 45)
        elif act == "dance":
            self.set_state("dance", random.randint(100, 160))
            self.say(random.choice(["룰루~♪", "신난다!", "랄라라♪"]), 50)
        elif act == "chase":
            self.set_state("chase", random.randint(150, 220))
            self.fly = [W / 2 + 70 * random.choice((-1, 1)), 40.0, 0]
            self.say("앗, 나비다!", 45)
        elif act == "sneeze":
            self.set_state("sneeze", 45)
        else:
            self.set_state("idle", random.randint(50, 120))
            if random.random() < 0.45 and not focus:
                if self.fullness < 30:
                    self.say(random.choice(LINES_HUNGRY))
                elif self.mood < 30:
                    self.say(random.choice(LINES_SAD))
                elif night:
                    self.say(random.choice(LINES_NIGHT))
                else:
                    self.say(random.choice(LINES_IDLE))

    def tick_state(self, s):
        """행동 도중에 일어나는 일들 (음표, 재채기, 한 입 먹기 등)."""
        if s == "dance" and self.t % 18 == 0:
            self.emit(random.choice("♪♫"), W / 2 + random.randint(-45, 45), 85,
                      random.choice(["#7a6ea8", "#ff6fa0", "#4aa3df"]), 45,
                      vx=random.uniform(-0.4, 0.4), size=13)
            if self.t % 36 == 0:
                self.facing *= -1
        elif s == "sneeze" and self.state_t == int(self.state_len * 0.45):
            self.say("에취!", 35)
            for _ in range(4):
                self.emit("*", W / 2 + self.facing * 30, 110, "#9fb7c9", 20,
                          vx=self.facing * random.uniform(1.5, 3), vy=random.uniform(-1, 0.5), size=10)
        elif s == "eat" and self.state_t in (55, 35, 15):
            self.say("냠!", 15)
            for _ in range(2):
                self.emit("·", W / 2 + random.randint(-10, 10), 130, "#c9b28f", 18,
                          vx=random.uniform(-1, 1), vy=random.uniform(0.3, 1.2), size=12)
        elif s == "chase" and self.fly:
            fx, fy, ft = self.fly
            ft += 1
            if self.state_t > 35:
                fx = W / 2 + math.sin(ft * 0.045) * 62
                fy = 52 + math.sin(ft * 0.11) * 18
            else:                                    # 날아가 버림
                fx += 1.5
                fy -= 3
            self.fly = [fx, fy, ft]
            self.facing = 1 if fx > W / 2 else -1
        elif s == "dizzy" and self.t % 20 == 0:
            self.facing *= -1

    def on_state_end(self, s):
        """행동이 끝날 때 이어지는 반응. 다음 상태를 정했으면 True."""
        if s == "eat":
            self.set_state("happy", 40)
            self.say(random.choice(LINES_FOOD), 50)
            self.hearts(2)
            return True
        if s == "sleep":
            self.say("잘 잤다~", 50)
        elif s == "chase":
            self.say(random.choice(["놓쳤다~", "안녕 나비야~", "다음엔 잡을 거야!"]), 50)
        elif s == "dizzy":
            self.say("휴, 이제 괜찮아", 40)
        elif s == "yawn" and random.random() < 0.4:
            self.set_state("sleep", random.randint(200, 350))
            return True
        return False

    # ---------- 바닥 찾기 (작업 표시줄 위 또는 창 위) ----------
    def surfaces(self):
        """펫 아래·위에 있는, 가려지지 않은 창 윗변들: [(펫 y, hwnd, 창 left)]"""
        cx = self.x + W / 2
        wins = self.app.windows
        out = []
        for i, (hw, l, t, r, _b) in enumerate(wins):
            if not (l + 15 < cx < r - 15):
                continue
            gy = t - FOOT
            if gy < self.app.top or gy >= self.app.floor_y - 20:
                continue
            covered = any(l2 <= cx <= r2 and t2 <= t + 3 <= b2
                          for (_h, l2, t2, r2, b2) in wins[:i])
            if not covered:
                out.append((gy, hw, l))
        return out

    def ground(self, tol):
        best = (self.app.floor_y, None, 0)
        if self.quiet:                      # 작업 중엔 창을 가리지 않게 바닥으로
            return best
        for gy, hw, l in self.surfaces():
            # 올라타 있던 창은 빠르게 위로 움직여도 놓치지 않음
            reach = 150 if (hw is not None and hw == self.on_hwnd) else tol
            if gy >= self.y - reach and gy < best[0]:
                best = (gy, hw, l)
        return best

    def surfaces_above(self):
        return [gy for gy, _h, _l in self.surfaces() if self.y - 280 < gy < self.y - 30]

    # ---------- 입력 ----------
    def react_approach(self):
        """커서가 다가왔을 때: 깨어나거나 하던 걸 멈추고 손 흔들며 반김."""
        s = self.state
        if s in ("drag", "fall", "jump", "play", "eat"):
            return
        px = self.app.pointer[0]
        self.facing = 1 if px > self.x + W / 2 else -1
        self.wave_t = 50
        self.blush = 40
        if s == "sleep":
            self.set_state("idle", 120)
            self.say(random.choice(["음..? 왔어?", "하암.. 놀아줄 거야?"]), 60, force=True)
            return
        if s in BUSY_STATES and s not in ("yawn", "chase"):
            return                       # 춤추거나 어지러울 땐 손만 흔듦
        self.set_state("happy", 40)
        self.say(random.choice(["왔어?", "헤헤 안녕!", "놀아줄 거야?", "응? 나 불렀어?"]), 55,
                 force=True)
        self.emit("♥", W / 2 + self.facing * 30, 80)

    def on_enter(self, _e):
        self.hover = True
        now = time.time()
        if self.state == "idle" and now > self.wave_cool and random.random() < 0.5:
            self.wave_cool = now + 30
            self.wave_t = 45
            self.say("안녕!", 40)

    def on_leave(self, _e):
        self.hover = False
        self.last_mx = None
        self.rub_flips.clear()

    def on_motion(self, e):
        """마우스로 좌우로 문지르면 쓰다듬기."""
        if e.state & 0x100:          # 드래그 중
            return
        now = time.time()
        if self.last_mx is not None:
            d = e.x - self.last_mx
            if abs(d) >= 4:
                direction = 1 if d > 0 else -1
                if self.rub_dir and direction != self.rub_dir:
                    self.rub_flips.append(now)
                self.rub_dir = direction
                self.last_mx = e.x
        else:
            self.last_mx = e.x
        self.rub_flips = [t for t in self.rub_flips if now - t < 1.5]
        if len(self.rub_flips) >= 4 and now > self.rub_cool:
            self.rub_cool = now + 2
            self.rub_flips.clear()
            if self.state == "sleep":
                self.say("음냐...", 40)
                self.blush = 60
                return
            if self.grounded:
                self.set_state("happy", 50)
            self.blush = 90
            self.mood = min(100, self.mood + 8)
            self.say(random.choice(LINES_RUB), 50)
            self.hearts(2)

    def on_press(self, e):
        self.app.close_menu()
        if self.app.pending_error:                      # 복사한 에러를 같이 보기
            self.app.ask_about_error(self)
            self.hearts(1)
            return
        if self.app.toys:                               # 장난감이 있으면 펫을 눌러 다 치움
            self.app.put_toys_away(self)
            return
        now = time.time()
        self.press_times = [t for t in self.press_times if now - t < 2] + [now]
        if len(self.press_times) >= 5:
            self.dizzy_pending = True
            self.press_times.clear()
        self.drag_off = (e.x_root - self.x, e.y_root - self.y)
        self.state = "drag"
        self.on_hwnd = None
        self.say("우왓!", 30)

    def on_drag(self, e):
        if self.drag_off:
            nx = e.x_root - self.drag_off[0]
            ny = e.y_root - self.drag_off[1]
            self.vx = (nx - self.x) * 0.5
            self.x, self.y = nx, ny

    def on_release(self, _e):
        if self.state != "drag":
            return
        self.drag_off = None
        self.vy = 0
        self.state = "fall"
        self.mood = min(100, self.mood + 2)

    def on_pet(self, _e=None):
        self.idle_count = 0
        self.mood = min(100, self.mood + 15)
        self.blush = 60
        if self.grounded:
            self.set_state("happy", 60)
        self.say(random.choice(LINES_PET), 50)
        self.hearts(3)

    def feed(self):
        self.idle_count = 0
        if self.fullness >= 95:
            self.say("이제 못 먹어~", 50)
            return
        self.fullness = min(100, self.fullness + 30)
        self.mood = min(100, self.mood + 5)
        if self.grounded:
            self.set_state("eat", 75)     # 주먹밥을 세 입에 나눠 먹음
            self.say("잘 먹겠습니다!", 30)
        else:
            self.say(random.choice(LINES_FOOD), 60)
            self.hearts(1)

    def toggle_follow(self):
        self.say("따라갈게!" if self.follow_var.get() else "여기서 놀래~", 50)
        if self.state == "sleep":
            self.set_state("idle", 30)

    def greet(self, other, first):
        self.facing = 1 if other.x > self.x else -1
        self.set_state("happy", 50)
        self.say(f"안녕 {other.name}!" if first else "반가워!", 60)
        self.mood = min(100, self.mood + 5)
        self.last_greet = time.time()
        self.wave_t = 50
        self.emit("♥", W / 2 + self.facing * 25, 80)

    def on_menu(self, e):
        self.app.open_menu(self, e.x_root, e.y_root)

    # ---------- 로직 ----------
    def update(self, dt):
        self.t += 1
        s = self.state

        # 배고픔·기분
        if s == "sleep":
            self.fullness -= dt / 144
            self.mood += dt / 30
        else:
            self.fullness -= dt / 72                      # 약 2시간이면 0
            self.mood -= dt / 60 * (2 if self.fullness < 30 else 1)
        self.fullness = max(0.0, min(100.0, self.fullness))
        self.mood = max(0.0, min(100.0, self.mood))

        if s == "drag":
            pass
        elif s in ("fall", "jump"):
            gy, hw, l = self.ground(tol=0)
            self.vy += 0.8
            self.y += self.vy
            self.x += self.vx
            self.vx *= 0.97
            if self.vy > 0 and self.y >= gy:
                self.y = gy
                hard = s == "fall" and self.vy > 14
                self.vy = self.vx = 0
                self.on_hwnd, self.on_left = hw, l
                if self.dizzy_pending or hard:       # 연타당했거나 높이서 떨어지면 어질어질
                    self.dizzy_pending = False
                    self.set_state("dizzy", 90)
                    self.say("아야!" if hard else random.choice(LINES_DIZZY), 45)
                elif self.toy and self.toy.alive and time.time() < self.play_until:
                    self.state, self.state_t = "play", 999    # 장난감 놀이 계속
                else:
                    self.set_state("idle", 40)
                    if s == "fall" and random.random() < 0.3:
                        self.say("착지!", 30)
        else:
            if self.follow_var.get() and s in ("idle", "walk"):
                mx = self.app.root.winfo_pointerx() - W / 2
                dx = mx - self.x
                if abs(dx) > 40:
                    self.state = "walk"
                    self.facing = 1 if dx > 0 else -1
                    self.x += max(-4.5, min(4.5, dx * 0.06))
                elif s == "walk":
                    self.state = "idle"
            elif s == "walk" and self.walk_target is not None:
                dx = self.walk_target - self.x
                if abs(dx) <= 3:
                    self.x = self.walk_target
                    self.set_state("idle", random.randint(60, 120))
                else:
                    self.facing = 1 if dx > 0 else -1
                    self.x += max(-2.4, min(2.4, dx))
            elif s == "walk":
                self.x += self.vx
                self.state_t -= 1
                if self.state_t <= 0:
                    self.pick_next()
            elif s == "play":
                self.update_play()
            else:  # idle / sleep / happy / 각종 행동
                if s in ("idle", "happy"):
                    # 커서가 가까이 오면 그쪽을 바라봄
                    px, _py = self.app.pointer
                    dx = px - (self.x + W / 2)
                    if 20 < abs(dx) < 300:
                        self.facing = 1 if dx > 0 else -1
                self.tick_state(s)
                self.state_t -= 1
                if self.state_t <= 0 and not self.on_state_end(s):
                    self.pick_next()

            # 올라탄 창이 움직이면 같이 이동, 바닥이 사라지면 떨어짐
            if self.grounded:
                gy, hw, l = self.ground(tol=40)
                if hw is not None and hw == self.on_hwnd:
                    self.x += l - self.on_left
                self.on_hwnd, self.on_left = hw, l
                if gy > self.y + 2:
                    self.state = "fall"
                    self.vy = 0
                    self.on_hwnd = None
                    if s == "sleep":
                        self.say("으앗?!", 40)
                else:
                    self.y = gy

        # 화면 가장자리
        if self.x < self.app.left:
            self.x = self.app.left
            self.facing, self.vx = 1, abs(self.vx)
        elif self.x > self.app.right - W:
            self.x = self.app.right - W
            self.facing, self.vx = -1, -abs(self.vx)
        if s != "drag":
            self.y = min(self.y, self.app.floor_y)

        if self.blink > 0:
            self.blink -= 1
        elif random.random() < 0.015:
            self.blink = 5
        if self.bubble:
            self.bubble[1] -= 1
            if self.bubble[1] <= 0:
                self.bubble = None
        for p in self.parts:
            p[0] += p[5]
            p[1] += p[6]
            p[2] -= 1
        self.parts = [p for p in self.parts if p[2] > 0]
        self.wave_t = max(0, self.wave_t - 1)
        self.blush = max(0, self.blush - 1)

    # ---------- 그리기 ----------
    def draw(self):
        c = self.cv
        c.delete("all")
        s = self.state
        t = self.t
        cx = W / 2
        base = H - 6
        f = self.facing
        sad = self.gloomy and s in ("idle", "walk")
        prog = 1 - self.state_t / self.state_len          # 행동 진행도 0 → 1
        yawn_o = math.sin(prog * math.pi) if s == "yawn" else 0.0
        sneeze_wind = s == "sneeze" and self.state_t > self.state_len * 0.45
        cheerful = s in ("happy", "dance", "play") or self.wave_t > 0
        walking = s == "walk" or (s == "play" and self.moving)

        bob, sq = 0.0, 1.0 + math.sin(t * 0.1) * 0.025
        if walking:
            bob, sq = abs(math.sin(t * 0.35)) * 5, 1.0
        elif s == "sleep":
            sq = 1.0 + math.sin(t * 0.08) * 0.04
        elif s == "drag":
            sq = 0.9
        elif s in ("fall", "jump"):
            sq = 0.94
        elif s == "happy":
            bob = abs(math.sin(t * 0.5)) * 8
        elif s == "dance":
            bob = abs(math.sin(t * 0.5)) * 6
            cx += math.sin(t * 0.25) * 6
        elif s == "yawn":
            sq = 1.0 + 0.12 * yawn_o
        elif s == "sneeze":
            sq = 1.08 if sneeze_wind else 0.9
        elif s == "dizzy":
            cx += math.sin(t * 0.15) * 4
        elif s == "chase":
            ft = self.fly[2] if self.fly else 0
            bob = max(0.0, math.sin(ft * 0.09)) ** 3 * 14   # 가끔 폴짝
        elif s == "eat":
            sq = 1.0 + math.sin(t * 0.6) * 0.02
        if sad:
            sq *= 0.95
        if self.wave_t and s in ("idle", "happy", "walk"):   # 인사할 땐 몸을 갸웃갸웃
            cx += math.sin(t * 0.3) * 4

        bw = 46 / sq ** 0.5
        bh = 42 * sq
        by = base - 10 - bob
        top = by - bh * 2

        if self.grounded:
            c.create_oval(W / 2 - 34, base - 6, W / 2 + 34, base + 2, fill="#c9c0c6", outline="")

        # 발
        step = math.sin(t * 0.35) * 6 if walking else 0
        if s == "dance":
            step = math.sin(t * 0.5) * 4
        for side, ph in ((-1, step), (1, -step)):
            fx = cx + side * 20 + ph
            fy = by + (-abs(ph) * 0.4 if walking or s == "dance" else 0)
            c.create_oval(fx - 11, fy - 8, fx + 11, fy + 6, fill=self.body_dark, outline=INK, width=2)

        # 귀
        for side in (-1, 1):
            ex = cx + side * 24 + f * 3
            if s in ("sleep", "dizzy") or sad:
                wig = 6
            elif s == "yawn":
                wig = 6 * yawn_o
            elif self.wave_t and side == f:     # 인사할 땐 앞쪽 귀를 쫑긋쫑긋
                wig = math.sin(t * 0.6) * 8
            elif cheerful:
                wig = math.sin(t * 0.5 + side) * 4
            else:
                wig = math.sin(t * 0.2 + side) * 2
            c.create_polygon(ex - 12, top + 18, ex + side * 4, top - 12 + wig, ex + 12, top + 18,
                             fill=self.body, outline=INK, width=2, smooth=True)
            c.create_polygon(ex - 5, top + 14, ex + side * 3, top - 3 + wig, ex + 5, top + 14,
                             fill=self.cheek, outline="", smooth=True)

        # 몸
        c.create_oval(cx - bw, top, cx + bw, by + 4, fill=self.body, outline=INK, width=2)
        c.create_oval(cx - bw * 0.55, top + bh * 0.95, cx + bw * 0.55, by, fill=BELLY, outline="")

        fx = cx + f * 6
        ey = top + bh * 0.75
        my = ey + 11

        # 눈 (마우스나 나비를 바라봄)
        if s == "chase" and self.fly:
            lx, ly = self.fly[0], self.fly[1]
        elif self.toy and self.toy.alive:
            lx, ly = self.toy.cx - self.x, self.toy.cy - self.y
        else:
            lx, ly = self.app.pointer[0] - self.x, self.app.pointer[1] - self.y
        ldx, ldy = lx - fx, ly - ey
        dist = math.hypot(ldx, ldy) or 1
        ox, oy = 2.5 * ldx / dist, 2.2 * ldy / dist

        for side in (-1, 1):
            x0 = fx + side * 14
            if s == "sleep":
                c.create_arc(x0 - 6, ey - 4, x0 + 6, ey + 6, start=180, extent=180,
                             style="arc", outline=INK, width=2)
            elif s in ("happy", "dance", "eat") or (self.blush and s != "dizzy"):
                c.create_line(x0 - 6, ey + 2, x0, ey - 5, x0 + 6, ey + 2, fill=INK, width=3)
            elif s in ("drag", "fall"):
                c.create_line(x0 - 5, ey - 5, x0 + 5, ey + 5, fill=INK, width=3)
                c.create_line(x0 - 5, ey + 5, x0 + 5, ey - 5, fill=INK, width=3)
            elif s == "dizzy":                      # 빙글빙글 눈
                rot = (t * 15) % 360
                c.create_arc(x0 - 6, ey - 6, x0 + 6, ey + 6, start=rot, extent=280,
                             style="arc", outline=INK, width=2)
                c.create_arc(x0 - 3, ey - 3, x0 + 3, ey + 3, start=rot + 180, extent=280,
                             style="arc", outline=INK, width=2)
            elif s == "yawn":                       # 지그시 감은 눈, 크게 벌릴 땐 눈물 한 방울
                c.create_arc(x0 - 8, ey - 6, x0 + 8, ey + 2, start=180, extent=180,
                             style="arc", outline=INK, width=3)
                if yawn_o > 0.6 and side == -f:
                    tx, ty = x0 + side * 9, ey + 1
                    c.create_polygon(tx, ty, tx - 3, ty + 5, tx, ty + 8, tx + 3, ty + 5,
                                     fill="#bfe6ff", outline="#7fb3d5", width=1, smooth=True)
            elif sneeze_wind:                       # 재채기 직전: 지그시 감은 눈
                c.create_arc(x0 - 8, ey - 6, x0 + 8, ey + 2, start=180, extent=180,
                             style="arc", outline=INK, width=3)
            elif self.blink:
                c.create_line(x0 - 6, ey, x0 + 6, ey, fill=INK, width=3)
            else:
                x1, y1 = x0 + ox, ey + oy
                big = 1 if s == "chase" else 0
                c.create_oval(x1 - 5 - big, y1 - 7 - big, x1 + 5 + big, y1 + 7 + big,
                              fill=INK, outline="")
                c.create_oval(x1 - 2 + ox * 0.4, y1 - 5, x1 + 2 + ox * 0.4, y1 - 1,
                              fill="white", outline="")
                if big:
                    c.create_oval(x1 + 1, y1 + 2, x1 + 3, y1 + 4, fill="white", outline="")
            if sad:  # 처진 눈썹
                c.create_line(x0 - side * 7, ey - 14, x0 + side * 5, ey - 10, fill=INK, width=2)

        # 볼 (쓰다듬으면 빨개짐)
        for side in (-1, 1):
            x0 = fx + side * 25
            r = 9 if self.blush else 7
            c.create_oval(x0 - r, ey + 6, x0 + r, ey + 14, fill=self.cheek, outline="")
            if self.blush:
                for k in (-4, 0, 4):
                    c.create_line(x0 + k - 2, ey + 13, x0 + k + 2, ey + 7, fill="#e2557a", width=1)

        # 입
        if s == "yawn":
            mw, mh = 3 + 6 * yawn_o, 3 + 15 * yawn_o
            c.create_oval(fx - mw, my - 1, fx + mw, my - 1 + mh,
                          fill="#b8405a", outline=INK, width=2)
            if yawn_o > 0.25:                       # 혀
                c.create_oval(fx - mw * 0.6, my - 1 + mh * 0.55, fx + mw * 0.6, my - 2 + mh,
                              fill="#ff9eb0", outline="")
        elif s == "sneeze":
            if sneeze_wind:
                c.create_oval(fx - 3, my, fx + 3, my + 5, outline=INK, width=2)
            else:
                c.create_arc(fx - 9, my - 6, fx + 9, my + 10, start=180, extent=180,
                             fill="#e85d75", outline=INK, width=2)
        elif s == "eat":
            if (t // 5) % 2:
                c.create_oval(fx - 4, my - 1, fx + 4, my + 6, fill="#e85d75", outline=INK, width=2)
            else:
                c.create_line(fx - 5, my + 2, fx + 5, my + 2, fill=INK, width=2)
        elif s == "sleep":
            c.create_oval(fx - 2, my, fx + 2, my + 4, outline=INK, width=2)
            # 콧방울
            nb = 3 + 5 * abs(math.sin(t * 0.05))
            c.create_oval(fx + f * 9 - nb, my - 8 - nb, fx + f * 9 + nb, my - 8 + nb,
                          fill="#dff4ff", outline="#8fb8d6", width=1)
        elif s in ("happy", "jump", "dance", "play") or self.blush:
            c.create_arc(fx - 7, my - 6, fx + 7, my + 8, start=180, extent=180,
                         fill="#e85d75", outline=INK, width=2)
        elif s in ("drag", "fall"):
            c.create_oval(fx - 4, my - 2, fx + 4, my + 7, fill="#e85d75", outline=INK, width=2)
        elif s == "dizzy":
            c.create_line(fx - 7, my + 2, fx - 3, my, fx, my + 2, fx + 3, my, fx + 7, my + 2,
                          fill=INK, width=2, smooth=True)
        elif s == "chase":
            c.create_oval(fx - 3, my, fx + 3, my + 5, fill="#e85d75", outline=INK, width=2)
        elif sad:
            c.create_arc(fx - 6, my + 1, fx + 6, my + 11, start=0, extent=180,
                         style="arc", outline=INK, width=2)
        else:
            c.create_line(fx - 6, my, fx - 3, my + 3, fx, my, fx + 3, my + 3, fx + 6, my,
                          fill=INK, width=2, smooth=True)

        # 밥 먹기: 입 앞의 주먹밥을 세 입에 냠냠
        if s == "eat":
            eaten = sum(self.state_t <= k for k in (55, 35, 15))
            left = 3 - eaten
            rx, ry = fx, my + 16
            if left:
                k = 0.55 + 0.45 * left / 3
                c.create_polygon(rx, ry - 12 * k, rx + 12 * k, ry + 9 * k, rx - 12 * k, ry + 9 * k,
                                 fill="white", outline=INK, width=2, smooth=True)
                c.create_rectangle(rx - 5 * k, ry + 2 * k, rx + 5 * k, ry + 9 * k,
                                   fill="#2f3b2f", outline="")

        if s == "sleep":
            for i in range(3):
                ph = (t * 0.6 + i * 25) % 75
                c.create_text(cx + 30 + ph * 0.4, top - ph * 0.5 + 10, text="z",
                              fill="#7a6ea8", font=("Segoe UI", 9 + i * 2, "bold"))

        if s == "dizzy":                            # 머리 위를 도는 별
            for k in range(3):
                a = t * 0.15 + k * 2.09
                c.create_text(cx + math.cos(a) * 30, top - 2 + math.sin(a) * 7, text="★",
                              fill="#f5c518", font=("Segoe UI", 10, "bold"))

        if s == "chase" and self.fly:               # 나비
            bx, byy, ft = self.fly
            flap = abs(math.sin(ft * 0.6))
            ww = 2 + 6 * flap
            for side, col in ((-1, "#ffb3d9"), (1, "#9fd8ff")):
                c.create_oval(bx + side * 1 - (ww if side < 0 else 0), byy - 6,
                              bx + side * 1 + (ww if side > 0 else 0), byy + 1,
                              fill=col, outline=INK, width=1)
                c.create_oval(bx + side * 1 - (ww * 0.7 if side < 0 else 0), byy,
                              bx + side * 1 + (ww * 0.7 if side > 0 else 0), byy + 5,
                              fill=col, outline=INK, width=1)
            c.create_line(bx, byy - 6, bx, byy + 5, fill=INK, width=2)

        if self.app.pomo and s not in ("eat", "sleep"):
            self.draw_tomato(c, cx + f * 3, by - 15, t)

        for px_, py_, _life, text, col, _vx, _vy, size in self.parts:
            c.create_text(px_, py_, text=text, fill=col, font=("Segoe UI", size, "bold"))

        # 위쪽 정보 패널: 마우스를 올리면 상태, 아니면 (대표 펫만) 타이머


        if self.bubble:
            self.draw_bubble(W / 2, top)

    def draw_tomato(self, c, x, y, t):
        """품에 안은 토마토 + 토마토를 잡은 동글동글 앞발."""
        y += math.sin(t * 0.12) * 1.2
        c.create_oval(x - 13, y - 11, x + 13, y + 12, fill="#ff5e5b", outline=INK, width=2)
        c.create_oval(x - 8, y - 6, x - 3, y - 1, fill="#ffb0a8", outline="")      # 반짝
        for a in range(5):                                                        # 꼭지
            ang = -math.pi / 2 + (a - 2) * 0.55
            c.create_line(x, y - 10, x + math.cos(ang) * 8, y - 10 + math.sin(ang) * 4 - 1,
                          fill="#3f9d55", width=3, capstyle="round")
        c.create_line(x, y - 11, x + 2, y - 17, fill="#3f9d55", width=3, capstyle="round")
        for side in (-1, 1):                                                      # 앞발
            px = x + side * 13
            c.create_oval(px - 7, y - 4, px + 7, y + 8, fill=self.body, outline=INK, width=2)

    def panel(self, x, y, text, color=INK):
        tid = self.cv.create_text(x, y, text=text, fill=color, font=("맑은 고딕", 9, "bold"))
        x0, y0, x1, y1 = self.cv.bbox(tid)
        bg = self.cv.create_rectangle(x0 - 6, y0 - 2, x1 + 6, y1 + 2,
                                      fill="white", outline=INK, width=1)
        self.cv.tag_lower(bg, tid)

    def draw_stats(self):
        c = self.cv
        c.create_rectangle(26, 3, W - 26, 41, fill="white", outline=INK, width=1)
        c.create_text(W / 2, 11, text=self.name, fill=INK, font=("맑은 고딕", 9, "bold"))
        for i, (label, val) in enumerate((("밥", self.fullness), ("기분", self.mood))):
            y = 23 + i * 11
            c.create_text(52, y, text=label, fill=INK, font=("맑은 고딕", 7), anchor="e")
            c.create_rectangle(56, y - 3, W - 34, y + 3, fill="#eeeeee", outline="")
            col = "#6cc98b" if val >= 60 else "#f2c14e" if val >= 30 else "#ef6f6c"
            c.create_rectangle(56, y - 3, 56 + (W - 90) * val / 100, y + 3, fill=col, outline="")

    def draw_bubble(self, cx, top):
        c = self.cv
        text = self.bubble[0]
        font = ("맑은 고딕", 10, "bold")
        tid = c.create_text(cx, 0, text=text, font=font, width=W - 30, justify="center")
        x0, y0, x1, y1 = c.bbox(tid)
        c.delete(tid)
        hw, hh = (x1 - x0) / 2 + 9, (y1 - y0) / 2 + 5
        self.bubble_hh = hh
        bty = max(hh + 2, top - 22 - hh / 2)
        c.create_rectangle(cx - hw, bty - hh, cx + hw, bty + hh, fill="white", outline=INK, width=2)
        c.create_polygon(cx - 6, bty + hh - 1, cx + 6, bty + hh - 1, cx, bty + hh + 7,
                         fill="white", outline="")
        c.create_line(cx - 6, bty + hh, cx, bty + hh + 7, cx + 6, bty + hh, fill=INK, width=2)
        c.create_text(cx, bty, text=text, fill=INK, font=font, width=W - 30, justify="center")

    def place(self):
        self.win.geometry(f"{W}x{H}+{int(self.x)}+{int(self.y)}")


# ---------------------------------------------------------------- 게임풍 메뉴
W_PET, H_PET = W, H
FONT = "맑은 고딕"
PANEL = "#fff7fb"
TILE = "#ffffff"


def rrect(c, x0, y0, x1, y1, r, **kw):
    """둥근 모서리 사각형."""
    pts = [x0 + r, y0, x1 - r, y0, x1, y0, x1, y0 + r, x1, y1 - r, x1, y1,
           x1 - r, y1, x0 + r, y1, x0, y1, x0, y1 - r, x0, y0 + r, x0, y0]
    return c.create_polygon(pts, smooth=True, **kw)


def heart_pts(cx, cy, k):
    pts = []
    for i in range(24):
        a = 2 * math.pi * i / 24
        pts += [cx + k * 16 * math.sin(a) ** 3,
                cy - k * (13 * math.cos(a) - 5 * math.cos(2 * a) - 2 * math.cos(3 * a) - math.cos(4 * a))]
    return pts


def draw_icon(c, name, x, y, bg=TILE, pet=None):
    """메뉴 아이콘을 (x, y) 중심에 약 28px 크기로 그림."""
    if name == "food":
        c.create_polygon(x, y - 13, x + 13, y + 10, x - 13, y + 10, fill="white", outline=INK,
                         width=2, smooth=True)
        c.create_rectangle(x - 6, y + 2, x + 6, y + 10, fill="#2f3b2f", outline="")
    elif name == "heart":
        c.create_polygon(*heart_pts(x, y + 1, 0.75), fill="#ff6f96", outline=INK, width=2, smooth=True)
    elif name == "moon":
        c.create_oval(x - 12, y - 12, x + 12, y + 12, fill="#ffd36e", outline=INK, width=2)
        c.create_oval(x - 6, y - 15, x + 16, y + 7, fill=bg, outline="")
    elif name == "sun":
        for k in range(8):
            a = k * math.pi / 4
            c.create_line(x + math.cos(a) * 10, y + math.sin(a) * 10, x + math.cos(a) * 15,
                          y + math.sin(a) * 15, fill="#f2a93b", width=3, capstyle="round")
        c.create_oval(x - 8, y - 8, x + 8, y + 8, fill="#ffd36e", outline=INK, width=2)
    elif name == "paw":
        col = pet.body_dark if pet else "#f4a7bb"
        c.create_oval(x - 9, y - 2, x + 9, y + 12, fill=col, outline=INK, width=2)
        for dx, dy in ((-11, -6), (-4, -12), (4, -12), (11, -6)):
            c.create_oval(x + dx - 4, y + dy - 4, x + dx + 4, y + dy + 4, fill=col, outline=INK, width=2)
    elif name == "ball":
        c.create_oval(x - 13, y - 13, x + 13, y + 13, fill="#ff8f8f", outline=INK, width=2)
        c.create_arc(x - 9, y - 9, x + 9, y + 9, start=30, extent=110, style="arc", outline="white", width=4)
        c.create_arc(x - 9, y - 9, x + 9, y + 9, start=210, extent=110, style="arc", outline="#ffd36e", width=4)
    elif name == "wand":
        c.create_line(x + 2, y + 2, x + 12, y + 14, fill=INK, width=6, capstyle="round")
        c.create_line(x + 2, y + 2, x + 12, y + 14, fill="#ffd36e", width=3, capstyle="round")
        c.create_oval(x - 13, y - 13, x + 3, y + 3, fill="#eef9ff", outline="#ff9ec4", width=3)
        c.create_oval(x + 6, y - 14, x + 14, y - 6, fill="#eef9ff", outline="#8ccbf0", width=1)
    elif name == "feather":
        c.create_line(x - 12, y + 12, x + 12, y - 12, fill=INK, width=1)
        c.create_polygon(x - 10, y + 10, x - 4, y - 6, x + 10, y - 12, x + 6, y + 2,
                         fill="#ffb3d9", outline=INK, width=1, smooth=True)
        c.create_polygon(x - 10, y + 10, x + 2, y + 8, x + 12, y - 8, x + 4, y - 2,
                         fill="#9fd8ff", outline=INK, width=1, smooth=True)
    elif name == "sparkle":
        for r, dx, dy in ((10, 0, 0), (5, 9, -9)):
            c.create_polygon(x + dx, y + dy - r, x + dx + r * 0.3, y + dy - r * 0.3, x + dx + r, y + dy,
                             x + dx + r * 0.3, y + dy + r * 0.3, x + dx, y + dy + r,
                             x + dx - r * 0.3, y + dy + r * 0.3, x + dx - r, y + dy,
                             x + dx - r * 0.3, y + dy - r * 0.3, fill="#ffd36e", outline=INK, width=1)
    elif name == "tomato":
        c.create_oval(x - 11, y - 8, x + 11, y + 12, fill="#ff6b5e", outline=INK, width=2)
        c.create_polygon(x - 7, y - 9, x, y - 4, x + 7, y - 9, x, y - 13, fill="#5cbf6a",
                         outline=INK, width=1, smooth=True)
    elif name == "clock":
        c.create_oval(x - 12, y - 12, x + 12, y + 12, fill="white", outline=INK, width=2)
        c.create_line(x, y, x, y - 8, fill=INK, width=2, capstyle="round")
        c.create_line(x, y, x + 6, y + 3, fill="#ff6f96", width=2, capstyle="round")
    elif name == "drop":
        c.create_polygon(x, y - 13, x + 9, y + 2, x + 6, y + 11, x - 6, y + 11, x - 9, y + 2,
                         fill="#8fd0ff", outline=INK, width=2, smooth=True)
        c.create_oval(x - 4, y + 1, x - 1, y + 5, fill="white", outline="")
    elif name == "friend":
        c.create_oval(x - 12, y - 10, x + 12, y + 12, fill="#c8f0d8", outline=INK, width=2)
        c.create_oval(x - 6, y - 2, x - 2, y + 3, fill=INK, outline="")
        c.create_oval(x + 2, y - 2, x + 6, y + 3, fill=INK, outline="")
        c.create_text(x + 12, y - 11, text="+", fill="#ff6f96", font=(FONT, 11, "bold"))
    elif name == "bye":
        c.create_oval(x - 12, y - 10, x + 12, y + 12, fill="#e3dcff", outline=INK, width=2)
        c.create_line(x - 6, y + 1, x - 2, y + 1, fill=INK, width=2)
        c.create_line(x + 2, y + 1, x + 6, y + 1, fill=INK, width=2)
    elif name == "shh":
        c.create_oval(x - 12, y - 11, x + 12, y + 12, fill="#ffe7a8", outline=INK, width=2)
        c.create_line(x - 7, y - 2, x - 3, y - 2, fill=INK, width=2)
        c.create_line(x + 3, y - 2, x + 7, y - 2, fill=INK, width=2)
        c.create_line(x - 3, y + 6, x + 3, y + 6, fill=INK, width=2)
        c.create_line(x, y + 1, x, y + 12, fill="#f4a7bb", width=4, capstyle="round")
    elif name == "code":
        c.create_oval(x - 13, y - 13, x + 13, y + 13, fill="white", outline=INK, width=2)
        c.create_text(x, y, text="</>", fill=INK, font=("Consolas", 8, "bold"))
    elif name == "blocks":
        for (bx, by, col) in ((-8, 4, "#b9e6ff"), (6, 4, "#ffe08a"), (-1, -9, "#ffb3c7")):
            c.create_rectangle(x + bx - 7, y + by - 7, x + bx + 7, y + by + 7, fill=col, outline=INK, width=2)
    elif name == "power":
        c.create_arc(x - 10, y - 10, x + 10, y + 10, start=120, extent=300, style="arc",
                     outline="white", width=3)
        c.create_line(x, y - 13, x, y - 2, fill="white", width=3, capstyle="round")


class GameMenu:
    """펫을 오른쪽 클릭하면 뜨는 게임풍 메뉴."""
    W = 320

    def __init__(self, pet, x, y):
        self.pet, self.app = pet, pet.app
        self.win = tk.Toplevel(self.app.root)
        self.win.overrideredirect(True)
        self.win.attributes("-topmost", True)
        self.win.attributes("-transparentcolor", KEY)
        self.win.configure(bg=KEY)
        self.cv = tk.Canvas(self.win, width=self.W, height=100, bg=KEY, highlightthickness=0)
        self.cv.pack()
        self.hot = []          # (x0, y0, x1, y1, action)
        self.hover = None
        self.closed = False
        self.anchor = (x, y)
        self.draw()
        self.cv.bind("<Motion>", self.on_motion)
        self.cv.bind("<Leave>", lambda _e: self.set_hover(None))
        self.cv.bind("<ButtonRelease-1>", self.on_click)
        self.win.bind("<Escape>", lambda _e: self.close())
        self.win.bind("<FocusOut>", lambda _e: self.win.after(80, self.check_focus))
        self.win.after(50, self.win.focus_force)
        self.win.after(1000, self.tick)

    # ---------- 동작 ----------
    def check_focus(self):
        if self.closed:
            return
        try:
            focus = self.win.focus_get()
        except (KeyError, tk.TclError):
            focus = None
        if focus is None:
            self.close()

    def close(self):
        if not self.closed:
            self.closed = True
            if self.app.menu is self:
                self.app.menu = None
            self.win.destroy()

    def tick(self):
        if not self.closed:
            self.draw()                    # 타이머 남은 시간 갱신
            self.win.after(1000, self.tick)

    def set_hover(self, idx):
        if idx != self.hover:
            self.hover = idx
            self.draw()

    def on_motion(self, e):
        for i, (x0, y0, x1, y1, _a) in enumerate(self.hot):
            if x0 <= e.x <= x1 and y0 <= e.y <= y1:
                self.win.configure(cursor="hand2")
                self.set_hover(i)
                return
        self.win.configure(cursor="")
        self.set_hover(None)

    def on_click(self, e):
        for x0, y0, x1, y1, action in self.hot:
            if x0 <= e.x <= x1 and y0 <= e.y <= y1:
                self.close()
                action()
                return

    def place_beside(self, h):
        """펫 몸을 가리지 않게 펫 옆(오른쪽, 자리가 없으면 왼쪽)에 붙여 놓음."""
        p, a, W = self.pet, self.app, self.W
        body_l, body_r = p.x + W_PET / 2 - 56, p.x + W_PET / 2 + 56
        if body_r + 6 + W <= a.right:
            x = body_r + 6
        elif body_l - 6 - W >= a.left:
            x = body_l - 6 - W
        else:                                           # 양쪽 다 좁으면 덜 가리는 쪽
            x = a.right - W if (a.right - body_r) > (body_l - a.left) else a.left
        y = p.y + H_PET - h                             # 바닥을 펫 발에 맞춤
        y = max(a.top, min(a.bottom - h, y))
        return x, y

    def text_w(self, text, size, bold=True):
        key = (size, bold)
        if not hasattr(self, "_fonts"):
            self._fonts = {}
        if key not in self._fonts:
            self._fonts[key] = tkfont.Font(family=FONT, size=size, weight="bold" if bold else "normal")
        return self._fonts[key].measure(text)

    def fit(self, text, width, size=9):
        """주어진 폭에 들어가는 가장 큰 글자 크기."""
        while size > 6 and self.text_w(text, size) > width:
            size -= 1
        return size

    def act(self, x0, y0, x1, y1, action):
        """클릭 영역을 등록하고 지금 마우스가 올라가 있는지 돌려줌."""
        self.hot.append((x0, y0, x1, y1, action))
        return self.hover == len(self.hot) - 1

    # ---------- 그리기 ----------
    def big_btn(self, x0, x1, y, icon, title, sub, action):
        c, pet = self.cv, self.pet
        hov = self.act(x0, y, x1, y + 46, action)
        rrect(c, x0 + 2, y + 4, x1 + 2, y + 50, 14, fill="#ecd3df", outline="")
        lift = 3 if hov else 0
        rrect(c, x0, y - lift, x1, y + 46 - lift, 14, fill=pet.body_dark if hov else pet.body,
              outline=INK, width=2)
        draw_icon(c, icon, x0 + 24, y + 23 - lift)
        tx = x0 + 46
        c.create_text(tx, y + 16 - lift, text=title, anchor="w", fill=INK,
                      font=(FONT, self.fit(title, x1 - tx - 8, 10), "bold"))
        c.create_text(tx, y + 33 - lift, text=sub, anchor="w", fill="#7a5a70",
                      font=(FONT, self.fit(sub, x1 - tx - 8, 8), "bold"))

    def section(self, y, text):
        c = self.cv
        c.create_text(22, y + 9, text=text, anchor="w", fill="#9a7f93", font=(FONT, 9, "bold"))
        c.create_line(22 + self.text_w(text, 9) + 8, y + 9, self.W - 22, y + 9, fill="#f0dbe6", width=2)
        return y + 22

    def tiles(self, y, specs):
        """큰 정사각 버튼 줄: specs = [(icon, label, action, active)]"""
        c, pet = self.cv, self.pet
        n = len(specs)
        gap, x = 8, 18
        tw = (self.W - 36 - gap * (n - 1)) / n
        th = 66
        for icon, label, action, active in specs:
            hov = self.act(x, y, x + tw, y + th, action)
            lift = 3 if hov else 0
            rrect(c, x + 2, y + 4, x + tw + 2, y + th + 4, 14, fill="#ecd3df", outline="")
            bg = pet.body if (hov or active) else TILE
            rrect(c, x, y - lift, x + tw, y + th - lift, 14, fill=bg, outline=INK, width=2)
            draw_icon(c, icon, x + tw / 2, y + 24 - lift, bg=bg, pet=pet)
            c.create_text(x + tw / 2, y + 52 - lift, text=label, fill=INK,
                          font=(FONT, self.fit(label, tw - 8), "bold"))
            if active:
                c.create_oval(x + tw - 14, y + 6 - lift, x + tw - 6, y + 14 - lift,
                              fill="#5cd68a", outline=INK, width=1)
            x += tw + gap
        return y + th + 10

    def row(self, y, icon, label, right=None, chips=(), switch=None):
        """한 줄 설정: 아이콘 + 이름 + (상태 글씨 | 칩 버튼들 | 스위치)"""
        c = self.cv
        h = 34
        rrect(c, 18, y, self.W - 18, y + h, 12, fill=TILE, outline="#ecd3df", width=2)
        draw_icon(c, icon, 38, y + h / 2)
        c.create_text(58, y + h / 2, text=label, anchor="w", fill=INK, font=(FONT, 9, "bold"))
        xr = self.W - 26
        if switch is not None:
            on, action = switch
            hov = self.act(xr - 40, y + 7, xr, y + h - 7, action)
            rrect(c, xr - 40, y + 8, xr, y + h - 8, 9,
                  fill="#5cd68a" if on else ("#d9cfd5" if not hov else "#cbbfc6"), outline=INK, width=2)
            kx = xr - 11 if on else xr - 29
            c.create_oval(kx - 8, y + h / 2 - 8, kx + 8, y + h / 2 + 8, fill="white", outline=INK, width=2)
        for text, action in reversed(chips):
            w = 14 + self.text_w(text, 8)
            hov = self.act(xr - w, y + 7, xr, y + h - 7, action)
            rrect(c, xr - w, y + 7, xr, y + h - 7, 9,
                  fill=self.pet.body_dark if hov else self.pet.body, outline=INK, width=2)
            c.create_text(xr - w / 2, y + h / 2, text=text, fill=INK, font=(FONT, 8, "bold"))
            xr -= w + 5
        if right:
            c.create_text(xr - 4, y + h / 2, text=right, anchor="e", fill="#c0567e",
                          font=(FONT, 9, "bold"))
        return y + h + 6

    def header(self):
        c, pet, W = self.cv, self.pet, self.W
        rrect(c, 10, 10, W - 10, 84, 18, fill=pet.body, outline=INK, width=3)
        # 미니 얼굴
        fx, fy = 46, 47
        for side in (-1, 1):
            c.create_polygon(fx + side * 14 - 7, fy - 12, fx + side * 16, fy - 28, fx + side * 14 + 7,
                             fy - 12, fill=pet.body, outline=INK, width=2, smooth=True)
        c.create_oval(fx - 24, fy - 22, fx + 24, fy + 24, fill=pet.body, outline=INK, width=2)
        for side in (-1, 1):
            c.create_oval(fx + side * 9 - 3, fy - 5, fx + side * 9 + 3, fy + 4, fill=INK, outline="")
            c.create_oval(fx + side * 15 - 5, fy + 5, fx + side * 15 + 5, fy + 10, fill=pet.cheek, outline="")
        c.create_line(fx - 4, fy + 8, fx - 2, fy + 10, fx, fy + 8, fx + 2, fy + 10, fx + 4, fy + 8,
                      fill=INK, width=2, smooth=True)
        lv = 1 + int((pet.fullness + pet.mood) / 40)
        c.create_text(82, 28, text=pet.name, anchor="w", fill=INK, font=(FONT, 13, "bold"))
        tw = 82 + self.text_w(pet.name, 13) + 8
        rrect(c, tw, 20, tw + 44, 36, 8, fill="#ffd36e", outline=INK, width=2)
        c.create_text(tw + 22, 28, text=f"Lv.{lv}", fill=INK, font=(FONT, 8, "bold"))
        # 닫기
        hov = self.act(W - 42, 18, W - 20, 40, self.close)
        c.create_oval(W - 42, 18, W - 20, 40, fill="#ff8fab" if hov else "white", outline=INK, width=2)
        c.create_text(W - 31, 29, text="✕", fill=INK, font=(FONT, 9, "bold"))
        # 게이지
        for i, (lab, val, col) in enumerate((("밥", pet.fullness, "#ffb347"),
                                             ("♥", pet.mood, "#ff6f96"))):
            y = 50 + i * 16
            c.create_text(88, y, text=lab, fill=INK, font=(FONT, 8, "bold"))
            rrect(c, 100, y - 6, W - 24, y + 6, 6, fill="white", outline=INK, width=2)
            fill = 100 + (W - 124) * max(0.0, min(100.0, val)) / 100
            if fill > 108:
                rrect(c, 102, y - 4, fill - 2, y + 4, 4, fill=col, outline="")
            c.create_text(W - 30, y, text=str(int(val)), anchor="e", fill=INK, font=(FONT, 7, "bold"))

    def footer(self, y):
        c, app, pet = self.cv, self.app, self.pet
        btns = []
        if len(app.pets) < len(PALETTE):
            btns.append(("friend", "친구 부르기", app.add_friend, TILE))
        if not pet.is_main:
            btns.append(("bye", f"{pet.name} 보내기", lambda: app.remove_pet(pet), TILE))
        elif len(app.pets) > 1:
            btns.append(("bye", "친구 다 보내기", app.send_friends_home, TILE))
        btns.append(("power", "종료", app.quit, "#ff6b7d"))
        n = len(btns)
        gap = 6
        quit_w = 84 if n > 2 else None                 # 버튼이 셋이면 종료는 작게
        bw = ((self.W - 36 - gap * (n - 1) - (quit_w or 0)) / (n - 1 if quit_w else n))
        x = 18
        for icon, label, action, col in btns:
            if icon == "power" and quit_w:
                bw = quit_w
            hov = self.act(x, y, x + bw, y + 34, action)
            fill = (pet.body_dark if col == TILE else "#ff4d64") if hov else col
            rrect(c, x, y, x + bw, y + 34, 12, fill=fill, outline=INK, width=2)
            draw_icon(c, icon, x + 20, y + 17, bg=fill)
            c.create_text(x + 36, y + 17, text=label, anchor="w",
                          fill="white" if icon == "power" else INK,
                          font=(FONT, self.fit(label, bw - 42), "bold"))
            x += bw + gap
        return y + 34

    def draw(self):
        c, pet, app = self.cv, self.pet, self.app
        c.delete("all")
        self.hot = []
        W = self.W
        H = getattr(self, "H", 600)
        # 판 + 그림자
        rrect(c, 8, 10, W - 2, H - 2, 22, fill="#e2c4d3", outline="")
        rrect(c, 2, 4, W - 8, H - 8, 22, fill=PANEL, outline=INK, width=3)
        self.header()
        y = 94
        now = time.time()

        y = self.section(y, "돌봐주기")
        sleeping = pet.state == "sleep"
        y = self.tiles(y, [
            ("food", "밥 주기", pet.feed, False),
            ("heart", "쓰다듬기", pet.on_pet, False),
            ("sun" if sleeping else "moon", "깨우기" if sleeping else "재우기",
             (lambda: (pet.set_state("idle", 40), pet.say("하암~", 40))) if sleeping
             else (lambda: pet.set_state("sleep", 400)), False),
            ("paw", "따라오기", lambda: (pet.follow_var.set(not pet.follow_var.get()),
                                      pet.toggle_follow()), pet.follow_var.get()),
        ])

        y = self.section(y, "장난감")
        kinds = {t.kind for t in app.toys}
        y = self.tiles(y, [
            ("ball", "공", lambda: app.add_toy("ball"), "ball" in kinds),
            ("wand", "비눗방울", lambda: app.add_toy("wand"), "wand" in kinds),
            ("feather", "깃털", lambda: app.add_toy("feather"), "feather" in kinds),
            ("sparkle", "다 치우기", app.clear_toys, False),
        ])

        y = self.section(y, "게임 · 비서")
        half = (self.W - 36 - 8) / 2
        self.big_btn(18, 18 + half, y, "blocks", "블록 피하기", f"최고 {app.game_best}",
                     lambda: app.open_game(pet))
        self.big_btn(26 + half, self.W - 18, y, "code", "물어보기", "뭐든·코딩·에러",
                     lambda: app.open_chat(pet))
        y += 56

        y = self.section(y, "시간")
        if app.pomo:
            kind = "집중" if app.pomo[0] == "focus" else "휴식"
            y = self.row(y, "tomato", "뽀모도로", right=f"{kind} {mmss(app.time_left('pomo'))}",
                         chips=[("그만", app.stop_pomo)])
        else:
            y = self.row(y, "tomato", "뽀모도로", chips=[("25분 시작", app.start_pomo)])
        if app.timer:
            y = self.row(y, "clock", "타이머", right=mmss(app.time_left("timer")),
                         chips=[("취소", app.cancel_timer)])
        else:
            y = self.row(y, "clock", "타이머", chips=[(f"{m}분", (lambda m=m: app.set_timer(m)))
                                                    for m in (5, 10, 30, 60)])
        y = self.row(y, "shh", "작업할 땐 조용히", right="조용히 중" if app.quiet else None,
                     switch=(app.quiet_var.get(), app.toggle_quiet))
        y = self.row(y, "code", "에러 복사하면 알려주기", switch=(app.errwatch_var.get(), app.toggle_errwatch))
        y = self.row(y, "drop", "건강 알림", switch=(app.health_var.get(), lambda: (
            app.health_var.set(not app.health_var.get()), app.toggle_health())))
        y += 4
        y = self.footer(y)
        H2 = int(y + 20)
        if H2 != H:                       # 처음 한 번: 높이를 맞추고 다시 그림
            self.H = H2
            self.cv.configure(height=H2)
            x, y0 = self.place_beside(H2)
            self.win.geometry(f"{W}x{H2}+{int(x)}+{int(y0)}")
            self.draw()


# ---------------------------------------------------------------- 머리 위 타이머 카드
class TimerHud:
    """대표 펫 머리 위에 뜨는 타이머 카드. 남은 시간 + 진행 막대 + 시작/정지/중지 버튼."""
    HW = 184
    CARD = 52

    STATS = 58

    def __init__(self, app, pet):
        self.app, self.pet = app, pet
        self.win = tk.Toplevel(app.root)
        self.win.overrideredirect(True)
        self.win.attributes("-topmost", True)
        self.win.attributes("-transparentcolor", KEY)
        self.win.configure(bg=KEY)
        self.cv = tk.Canvas(self.win, width=self.HW, height=60, bg=KEY, highlightthickness=0)
        self.cv.pack()
        self.hot = []
        self.hover = None
        self.h = 0
        self.shown = False
        self.sig = None
        self.cv.bind("<Motion>", self.on_motion)
        self.cv.bind("<Leave>", lambda _e: self.set_hover(None))
        self.cv.bind("<ButtonRelease-1>", self.on_click)
        self.win.withdraw()

    def on_motion(self, e):
        for i, (x0, y0, x1, y1, _a, on) in enumerate(self.hot):
            if on and x0 <= e.x <= x1 and y0 <= e.y <= y1:
                self.cv.configure(cursor="hand2")
                self.set_hover(i)
                return
        self.cv.configure(cursor="")
        self.set_hover(None)

    def set_hover(self, i):
        if i != self.hover:
            self.hover = i
            self.sig = None

    def on_click(self, e):
        for x0, y0, x1, y1, action, on in self.hot:
            if on and x0 <= e.x <= x1 and y0 <= e.y <= y1:
                action()
                self.sig = None
                return

    def update(self):
        app, p = self.app, self.pet
        info = app.timer_info() if p.is_main else []
        stats = bool(p.hover) and p.state != "drag"
        if not info and not stats:
            if self.shown:
                self.win.withdraw()
                self.shown = False
            return
        h = len(info) * (self.CARD + 6) + (self.STATS + 6 if stats else 0)
        sig = (tuple((k, int(left), paused) for k, _l, left, _t, paused in info), self.hover,
               (int(p.fullness), int(p.mood)) if stats else None)
        if sig != self.sig or h != self.h:
            self.sig = sig
            if h != self.h:
                self.h = h
                self.cv.configure(height=h)
            self.draw(info, stats)
        x = int(p.x + W / 2 - self.HW / 2)
        bottom = 46                                     # 귀 바로 위 (귀를 가리지 않게)
        if p.bubble and getattr(p, "bubble_hh", 0):     # 말풍선이 있으면 그 위로 비켜줌
            bottom = min(bottom, int(H - 16 - 84 - 22 - 1.5 * p.bubble_hh - 10))
        y = int(p.y + bottom - h)
        if y < app.top:
            y = app.top
        self.win.geometry(f"{self.HW}x{h}+{x}+{y}")
        if not self.shown:
            self.win.deiconify()
            self.shown = True
        if app.n % 30 == 0:
            self.win.lift()

    def button(self, x0, y0, x1, y1, icon, text, action, on, col):
        c = self.cv
        self.hot.append((x0, y0, x1, y1, action, on))
        hov = on and self.hover == len(self.hot) - 1
        fill = (col if hov else "white") if on else "#f1e8ec"
        ink = INK if on else "#c2b4bb"
        lift = 1 if hov else 0
        rrect(c, x0, y0 - lift, x1, y1 - lift, 8, fill=fill, outline=ink, width=2)
        cy = (y0 + y1) / 2 - lift
        ix = x0 + 13                                    # 아이콘은 직접 그림 (글꼴마다 폭이 달라서)
        if icon == "play":
            c.create_polygon(ix - 3, cy - 4, ix + 4, cy, ix - 3, cy + 4, fill=ink, outline=ink, width=1)
        elif icon == "pause":
            for dx in (-2.5, 2.5):
                c.create_line(ix + dx, cy - 4, ix + dx, cy + 4, fill=ink, width=2)
        else:
            c.create_rectangle(ix - 3.5, cy - 3.5, ix + 3.5, cy + 3.5, fill=ink, outline=ink)
        c.create_text(ix + 8, cy, text=text, anchor="w", fill=ink, font=(FONT, 8, "bold"))

    def draw_stats(self, y):
        """이름 + 밥·기분 게이지 카드."""
        c, p = self.cv, self.pet
        x0, x1 = 4, self.HW - 6
        rrect(c, x0 + 2, y + 3, x1 + 2, y + self.STATS + 2, 13, fill="#d9c7d0", outline="")
        rrect(c, x0, y, x1, y + self.STATS, 13, fill="#fff7fb", outline=INK, width=2)
        c.create_text(x0 + 14, y + 13, text=p.name, anchor="w", fill=INK, font=(FONT, 9, "bold"))
        for i, (label, val, col) in enumerate((("밥", p.fullness, "#ffb347"), ("기분", p.mood, "#ff6f96"))):
            gy = y + 30 + i * 15
            c.create_text(x0 + 14, gy, text=label, anchor="w", fill="#7a5a70", font=(FONT, 8, "bold"))
            gx0, gx1 = x0 + 48, x1 - 32
            c.create_line(gx0, gy, gx1, gy, fill="#efe2e8", width=7, capstyle="round")
            if val > 1:
                c.create_line(gx0, gy, gx0 + (gx1 - gx0) * min(100, val) / 100, gy, fill=col, width=7,
                              capstyle="round")
            c.create_text(x1 - 10, gy, text=str(int(val)), anchor="e", fill="#7a5a70", font=(FONT, 8, "bold"))
        return y + self.STATS + 6

    def draw(self, info, stats=False):
        c = self.cv
        c.delete("all")
        self.hot = []
        app = self.app
        x0, x1 = 4, self.HW - 6
        y = 2
        for kind, label, left, total, paused in info:
            col, soft = {"focus": ("#ff5e5b", "#fff1f0"), "break": ("#4cbf7a", "#eefaf2"),
                         "timer": ("#7c8cff", "#f1f2ff")}[kind]
            rrect(c, x0 + 2, y + 3, x1 + 2, y + self.CARD + 2, 13, fill="#d9c7d0", outline="")
            rrect(c, x0, y, x1, y + self.CARD, 13, fill=soft, outline=INK, width=2)
            ix, iy = x0 + 16, y + 12                                              # 아이콘
            if kind == "timer":
                c.create_oval(ix - 7, iy - 7, ix + 7, iy + 7, fill="white", outline=INK, width=2)
                ang = -math.pi / 2 + 2 * math.pi * (1 - left / total)
                c.create_line(ix, iy, ix + math.cos(ang) * 5, iy + math.sin(ang) * 5,
                              fill=col, width=2, capstyle="round")
            else:
                c.create_oval(ix - 7, iy - 6, ix + 7, iy + 7, fill=col, outline=INK, width=2)
                c.create_line(ix - 4, iy - 6, ix, iy - 4, ix + 4, iy - 6, fill="#2f7d45", width=2)
            c.create_text(ix + 13, iy, text=label + (" · 멈춤" if paused else ""), anchor="w",
                          fill="#7a5a70", font=(FONT, 8, "bold"))
            c.create_text(x1 - 11, iy, text=mmss(left), anchor="e",
                          fill="#a5949d" if paused else INK, font=(FONT, 11, "bold"))
            bx0, bx1 = x0 + 10, x1 - 10                                          # 진행 막대
            c.create_line(bx0, y + 23, bx1, y + 23, fill="#eadde4", width=3, capstyle="round")
            done = max(0.0, min(1.0, 1 - left / total))
            if done > 0.01:
                c.create_line(bx0, y + 23, bx0 + (bx1 - bx0) * done, y + 23, fill=col, width=3,
                              capstyle="round")
            # 버튼 줄: 시작 / 정지 / 중지
            which = "pomo" if kind != "timer" else "timer"
            bw = (x1 - x0 - 20 - 8) / 3
            by0, by1 = y + 29, y + self.CARD - 5
            for i, (icon, text, action, on) in enumerate((
                    ("play", "시작", lambda w=which: app.resume(w), paused),
                    ("pause", "정지", lambda w=which: app.pause(w), not paused),
                    ("stop", "중지", lambda w=which: app.stop_pomo() if w == "pomo" else app.cancel_timer(),
                     True))):
                bx = x0 + 10 + i * (bw + 4)
                self.button(bx, by0, bx + bw, by1, icon, text, action, on, soft if i < 2 else "#ffe1e1")
            y += self.CARD + 6
        if stats:
            self.draw_stats(y)


# ---------------------------------------------------------------- 코딩 비서 (Claude)
CHAT_MODEL = "claude-opus-5-5"
CHAT_SYSTEM = """너는 사용자의 바탕화면에 사는 작고 귀여운 펫 '몽이'이고, 사용자의 비서야. 코딩을 특히 잘해.
- 코딩이 아닌 질문(일상, 공부, 글쓰기, 고민, 잡담 등)도 뭐든 편하게 답해줘.
- 한국어 반말로, 다정하지만 짧고 정확하게 답해. 귀여운 말투는 첫 문장 정도만 살짝.
- 핵심부터 말하고, 필요한 경우에만 길게 설명해.
- 에러 메시지를 받으면: 1) 원인을 한두 줄로 2) 고치는 방법 3) 고친 코드 순서로 답해.
- 코드는 반드시 ```언어 코드 블록에 넣어. 바꿀 부분만 보여줘도 되면 그 부분만 보여줘.
- 화면은 단순한 텍스트 창이라 표(table)와 이미지는 쓰지 말고, 코드 블록·**굵게**·`인라인 코드`·목록만 써.
- 모르는 건 지어내지 말고 모른다고 하거나 확인할 방법을 알려줘."""
ERROR_PAT = re.compile(
    r"Traceback \(most recent call last\)|^\s*File \".*\", line \d+|\b\w*(Error|Exception)\b\s*[:(]"
    r"|\berror(\s+TS\d+|\[E\d+\])?\s*:|npm ERR!|\bpanic:|\bfatal:|Uncaught |segmentation fault"
    r"|^\s+at [\w.$<>]+ \(.*:\d+(:\d+)?\)|\bFAILED\b|exited with code [1-9]", re.M)


def looks_like_error(text):
    return 10 < len(text) < 60000 and bool(ERROR_PAT.search(text))


class CodingChat:
    """몽이에게 코딩 질문하는 창. Claude API로 답을 받아 실시간으로 보여줌."""
    CW, CH = 460, 620

    def __init__(self, app, pet):
        self.app, self.pet = app, pet
        self.history = []
        self.busy = False
        self.closed = False
        self.q = queue.Queue()
        self.answer = ""
        self.drag = None
        p = pet
        self.win = tk.Toplevel(app.root)              # 보통 창: 키보드·한글 입력이 제대로 됨
        self.win.title(f"{p.name}의 비서")
        try:
            self.win.iconbitmap(os.path.join(os.path.dirname(os.path.abspath(__file__)), "pet.ico"))
        except tk.TclError:
            pass
        self.win.attributes("-topmost", True)
        self.win.minsize(360, 400)
        self.win.protocol("WM_DELETE_WINDOW", self.close)
        self.win.configure(bg=p.body)
        outer = tk.Frame(self.win, bg=p.body)
        outer.pack(fill="both", expand=True)

        # 머리줄: 아이콘, 제목, 새 대화, 닫기
        hd = tk.Canvas(outer, height=56, bg=p.body, highlightthickness=0, width=self.CW - 6)
        hd.pack(fill="x")
        hd.create_oval(14, 10, 50, 46, fill="white", outline=INK, width=2)
        hd.create_text(32, 28, text="</>", fill=INK, font=("Consolas", 10, "bold"))
        hd.create_text(62, 21, text=f"{p.name}의 비서", anchor="w", fill=INK, font=(FONT, 13, "bold"))
        hd.create_text(62, 40, text="뭐든 물어봐! 코딩은 특히 잘해", anchor="w", fill="#7a5a70",
                       font=(FONT, 8, "bold"))
        self.hd = hd
        self.head_btn(self.CW - 84, "새 대화", self.reset, w=66)

        # 대화 내용
        mid = tk.Frame(outer, bg=INK)
        mid.pack(fill="both", expand=True, padx=10, pady=(0, 8))
        self.log = tk.Text(mid, wrap="word", height=8, width=30, bg="#fff9fc", fg=INK, relief="flat", bd=0, padx=12, pady=10,
                           font=(FONT, 10), spacing1=2, spacing3=2, cursor="arrow",
                           selectbackground="#ffc7d8", selectforeground=INK, inactiveselectbackground="#ffc7d8")
        sb = tk.Scrollbar(mid, command=self.log.yview, width=12)
        self.log.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y", pady=2)
        self.log.pack(side="left", fill="both", expand=True, padx=2, pady=2)
        t = self.log
        t.tag_configure("who_me", foreground="#c25b85", font=(FONT, 9, "bold"), spacing1=10)
        t.tag_configure("who_mong", foreground="#7a5a70", font=(FONT, 9, "bold"), spacing1=10)
        t.tag_configure("me", background="#ffe6ef", lmargin1=6, lmargin2=6, rmargin=6)
        t.tag_configure("code", font=("Consolas", 9), background="#2f2733", foreground="#fbeff5",
                        lmargin1=8, lmargin2=8, rmargin=6, spacing1=0, spacing3=0)
        t.tag_configure("icode", font=("Consolas", 9), background="#f3e3eb")
        t.tag_configure("bold", font=(FONT, 10, "bold"))
        t.tag_configure("h", font=(FONT, 11, "bold"), spacing1=6)
        t.tag_configure("dim", foreground="#a58a9c", font=(FONT, 9))
        t.tag_configure("err", foreground="#d0445f", font=(FONT, 9, "bold"))
        t.bind("<Key>", self.readonly)                 # 읽기 전용 (선택·복사는 됨)

        # 입력줄
        bot = tk.Frame(outer, bg=p.body)
        bot.pack(fill="x", padx=10, pady=(0, 10))
        btns = tk.Frame(bot, bg=p.body)                 # 버튼을 먼저 놓아야 안 가려짐
        btns.pack(side="right", padx=(8, 0))
        self.send_btn = self.btn(btns, "보내기", self.send, p.body_dark)
        self.btn(btns, "붙여넣기", self.paste, "white")
        box = tk.Frame(bot, bg=INK)
        box.pack(side="left", fill="x", expand=True)
        self.inp = tk.Text(box, height=3, width=20, wrap="word", bg="white", fg=INK, relief="flat", bd=0,
                           font=(FONT, 10), padx=8, pady=6, insertbackground=INK)
        self.inp.pack(fill="x", padx=2, pady=2)
        self.inp.bind("<Return>", self.on_enter)
        self.inp.bind("<Escape>", lambda _e: self.close())
        self.inp.bind("<Button-1>", lambda _e: self.inp.focus_set())

        x = pet.x + W_PET / 2 + 70
        if x + self.CW > app.right:
            x = pet.x + W_PET / 2 - 70 - self.CW
        x = max(app.left, min(app.right - self.CW, x))
        y = max(app.top, min(app.bottom - self.CH - 40, pet.y + H_PET - self.CH))
        self.win.geometry(f"{self.CW}x{self.CH}+{int(x)}+{int(y)}")
        self.write("who_mong", f"{p.name}\n")
        self.write(None, "안녕! 궁금한 거 뭐든 물어봐. 코딩하다 막히면 에러를 통째로 붙여넣어도 돼.\n"
                         "Enter = 보내기, Shift+Enter = 줄바꿈\n")
        self.win.after(80, self.focus_input)
        self.poll()

    def focus_input(self):
        if not self.closed:
            self.win.deiconify()
            self.win.lift()
            self.win.focus_force()
            self.inp.focus_set()

    # ---------- 작은 위젯 ----------
    def head_btn(self, x, text, action, w=34):
        hd = self.hd
        tag = f"b{x}"
        rrect(hd, x, 14, x + w, 42, 12, fill="white", outline=INK, width=2, tags=tag)
        hd.create_text(x + w / 2, 28, text=text, fill=INK, font=(FONT, 9, "bold"), tags=tag)
        hd.tag_bind(tag, "<ButtonRelease-1>", lambda _e: action())
        hd.tag_bind(tag, "<Enter>", lambda _e: hd.configure(cursor="hand2"))
        hd.tag_bind(tag, "<Leave>", lambda _e: hd.configure(cursor=""))

    def btn(self, parent, text, action, color):
        b = tk.Label(parent, text=text, bg=color, fg=INK, font=(FONT, 9, "bold"), width=8, pady=4,
                     relief="solid", bd=2, cursor="hand2")
        b.pack(pady=(0, 4))
        b.bind("<ButtonRelease-1>", lambda _e: action())
        return b

    def readonly(self, e):
        if e.state & 0x4 and e.keysym.lower() in ("c", "a"):
            if e.keysym.lower() == "a":
                self.log.tag_add("sel", "1.0", "end")
                return "break"
            return None
        return "break"

    def start_drag(self, e):
        self.drag = (e.x_root - self.win.winfo_x(), e.y_root - self.win.winfo_y())

    def do_drag(self, e):
        if self.drag:
            self.win.geometry(f"+{e.x_root - self.drag[0]}+{e.y_root - self.drag[1]}")

    # ---------- 대화 ----------
    def write(self, tag, text):
        self.log.insert("end", text, tag or ())
        self.log.see("end")

    def on_enter(self, e):
        if e.state & 0x1:                               # Shift+Enter: 줄바꿈
            return None
        self.send()
        return "break"

    def paste(self):
        try:
            text = self.app.root.clipboard_get()
        except tk.TclError:
            return
        self.inp.insert("insert", text)
        self.inp.focus_set()

    def reset(self):
        if self.busy:
            return
        self.history = []
        self.log.delete("1.0", "end")
        self.write("who_mong", f"{self.pet.name}\n")
        self.write(None, "새로 시작하자! 뭐든 물어봐.\n")

    def ask(self, text):
        """밖에서(에러 감지 등) 질문을 바로 보낼 때."""
        self.inp.delete("1.0", "end")
        self.inp.insert("1.0", text)
        self.send()

    def send(self):
        text = self.inp.get("1.0", "end").strip()
        if not text or self.busy:
            return
        self.inp.delete("1.0", "end")
        self.write("who_me", "나\n")
        shown = re.sub(r"^\s*```.*\n?", "", text, flags=re.M).rstrip()   # 코드 울타리는 숨김
        self.write("me", shown + "\n")
        self.history.append({"role": "user", "content": text})
        self.write("who_mong", f"{self.pet.name}\n")
        self.log.mark_set("ans", "end-1c")
        self.log.mark_gravity("ans", "left")
        self.write("dim", "생각하는 중...\n")
        self.answer = ""
        self.busy = True
        self.send_btn.configure(text="...", bg="#eddde5")
        self.pet.say("음... 같이 보자!", 60, force=True)
        threading.Thread(target=self.worker, args=(list(self.history),), daemon=True).start()

    def worker(self, messages):
        try:
            import anthropic
        except ImportError:
            self.q.put(("error", "anthropic 패키지가 없어. 터미널에서 pip install anthropic 을 해줘."))
            return
        try:
            client = anthropic.Anthropic()
            with client.beta.messages.stream(
                model=CHAT_MODEL,
                max_tokens=16000,
                system=CHAT_SYSTEM,
                messages=messages,
                output_config={"effort": "medium"},
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
            ) as stream:
                for chunk in stream.text_stream:
                    self.q.put(("text", chunk))
                final = stream.get_final_message()
            self.q.put(("done", final))
        except anthropic.AuthenticationError:
            self.q.put(("error", "API 키가 맞지 않아. ANTHROPIC_API_KEY를 다시 확인해줘."))
        except anthropic.PermissionDeniedError:
            self.q.put(("error", "이 API 키로는 이 모델을 쓸 권한이 없대."))
        except anthropic.RateLimitError:
            self.q.put(("error", "요청이 너무 많대. 조금 있다가 다시 물어봐줘."))
        except anthropic.APIStatusError as ex:
            self.q.put(("error", f"API 오류 ({ex.status_code}): {ex.message}"))
        except anthropic.APIConnectionError:
            self.q.put(("error", "인터넷 연결이 안 되는 것 같아."))
        except Exception as ex:                          # 인증 정보가 아예 없을 때 등
            msg = str(ex)
            if "api_key" in msg or "auth" in msg.lower():
                msg = ("Claude에 연결할 키가 없어.\n"
                       "터미널에서 ant auth login 을 하거나, ANTHROPIC_API_KEY 환경변수를 설정한 뒤 "
                       "몽이를 다시 켜줘.")
            self.q.put(("error", msg))

    def poll(self):
        if self.closed:
            return
        changed, result = False, None
        try:
            while True:
                kind, val = self.q.get_nowait()
                if kind == "text":
                    self.answer += val
                    changed = True
                else:
                    result = (kind, val)
                    break
        except queue.Empty:
            pass
        if changed:
            self.render_answer()
        if result:
            self.finish(*result)
        self.win.after(50, self.poll)

    def render_answer(self, extra=None):
        t = self.log
        t.delete("ans", "end-1c")
        in_code = False
        for line in (self.answer.rstrip("\n").split("\n") if self.answer else []):
            if line.strip().startswith("```"):
                in_code = not in_code
                continue
            if in_code:
                t.insert("end", (line or " ") + "\n", "code")
                continue
            tag = ()
            if line.startswith("#"):
                line, tag = line.lstrip("#").strip(), ("h",)
            # **굵게**, `코드` 처리
            for part in re.split(r"(\*\*[^*]+\*\*|`[^`]+`)", line):
                if part.startswith("**") and part.endswith("**") and len(part) > 4:
                    t.insert("end", part[2:-2], ("bold",) + tag)
                elif part.startswith("`") and part.endswith("`") and len(part) > 2:
                    t.insert("end", part[1:-1], ("icode",) + tag)
                elif part:
                    t.insert("end", part, tag)
            t.insert("end", "\n")
        if extra:
            t.insert("end", extra[1] + "\n", extra[0])
        t.see("end")

    def finish(self, kind, val):
        self.busy = False
        self.send_btn.configure(text="보내기", bg=self.pet.body_dark)
        if kind == "done":
            if val.stop_reason == "refusal":
                self.history.pop()
                self.render_answer(("err", "이 질문은 도와줄 수 없어. 다르게 물어봐 줄래?"))
                return
            self.history.append({"role": "assistant", "content": val.content})
            if not self.answer:
                self.render_answer(("dim", "(빈 답이 왔어)"))
            else:
                self.render_answer(("dim", "(답이 길어서 잘렸어)") if val.stop_reason == "max_tokens" else None)
            self.pet.say("다 봤어! 확인해봐~", 50, force=True)
            self.pet.mood = min(100, self.pet.mood + 2)
        else:
            self.history.pop()
            self.render_answer(("err", val))
            self.pet.say("앗, 연결이 안 돼...", 50, force=True)

    def close(self):
        if not self.closed:
            self.closed = True
            if self.app.chat is self:
                self.app.chat = None
            self.win.destroy()


# ---------------------------------------------------------------- 미니게임: 블록 피하기
GW, GH = 460, 640                 # 게임 창 크기
TOP_BAR = 92                      # 제목 + 점수판 높이
GROUND = GH - 70                  # 땅 높이(y)
BLOCK_COLORS = [("#ffb3c7", "#e98aa5"), ("#b9e6ff", "#86c5ea"), ("#ffe08a", "#e8bd52"),
                ("#c9b8ff", "#a48fe8"), ("#b8f0c8", "#82d29c")]
SNACKS = {"rice": (10, 70), "star": (30, 22), "heart": (0, 8)}   # 점수, 나올 확률


class BlockGame:
    """몽이를 좌우로 움직여 떨어지는 블록은 피하고 간식은 받아먹는 게임."""

    def __init__(self, app, pet):
        self.app, self.pet = app, pet
        self.win = tk.Toplevel(app.root)
        self.win.overrideredirect(True)
        self.win.attributes("-topmost", True)
        self.win.attributes("-transparentcolor", KEY)
        self.win.configure(bg=KEY)
        self.cv = tk.Canvas(self.win, width=GW, height=GH, bg=KEY, highlightthickness=0)
        self.cv.pack()
        x = (app.left + app.right) // 2 - GW // 2
        y = max(app.top, (app.top + app.bottom) // 2 - GH // 2)
        self.win.geometry(f"{GW}x{GH}+{x}+{y}")
        self.closed = False
        self.mode = "title"                 # title / play / over
        self.keys = set()
        self.mouse_x = None
        self.hot = []
        self.drag = None
        self.clouds = [[random.uniform(0, GW), random.uniform(TOP_BAR + 20, GROUND - 200),
                        random.uniform(0.15, 0.4)] for _ in range(4)]
        self.frame = 0
        self.reset()
        for k in ("<KeyPress>", "<KeyRelease>"):
            self.win.bind(k, self.on_key)
        self.cv.bind("<Motion>", self.on_motion)
        self.cv.bind("<ButtonPress-1>", self.on_press)
        self.cv.bind("<B1-Motion>", self.on_drag)
        self.cv.bind("<ButtonRelease-1>", lambda _e: setattr(self, "drag", None))
        self.win.after(60, self.win.focus_force)
        self.loop()

    # ---------- 상태 ----------
    def reset(self):
        self.px = GW / 2
        self.facing = 1
        self.blocks, self.snacks, self.parts = [], [], []
        self.lives = 3
        self.score = 0
        self.t = 0
        self.level = 1
        self.inv = 0                        # 부딪힌 뒤 무적 시간
        self.shake = 0
        self.happy = 0
        self.eaten = 0
        self.banner = None
        self.next_block = 30
        self.next_snack = 90
        self.new_best = False
        self.reward = (0, 0)

    def start(self):
        self.reset()
        self.mode = "play"
        self.banner = ["시작!", 50]

    def close(self):
        if not self.closed:
            self.closed = True
            if self.app.game is self:
                self.app.game = None
            self.win.destroy()

    def game_over(self):
        self.mode = "over"
        if self.score > self.app.game_best:
            self.app.game_best = self.score
            self.new_best = True
        p = self.pet
        food = min(40, self.eaten * 4)
        fun = min(30, 5 + self.score // 40)
        p.fullness = min(100, p.fullness + food)
        p.mood = min(100, p.mood + fun)
        self.reward = (food, fun)
        self.app.save()
        p.say("최고 기록이야!" if self.new_best else "재밌었다! 또 하자~", 80, force=True)

    # ---------- 입력 ----------
    def on_key(self, e):
        k = e.keysym.lower()
        if e.type == tk.EventType.KeyPress:
            if k == "escape":
                self.close()
                return
            if k in ("space", "return") and self.mode != "play":
                self.start()
                return
            self.keys.add(k)
            if k in ("left", "right", "a", "d"):
                self.mouse_x = None
        else:
            self.keys.discard(k)

    def on_motion(self, e):
        if TOP_BAR < e.y < GH:
            self.mouse_x = e.x
        x = e.x
        on_btn = any(x0 <= x <= x1 and y0 <= e.y <= y1 for x0, y0, x1, y1, _ in self.hot)
        self.win.configure(cursor="hand2" if on_btn else "")

    def on_press(self, e):
        for x0, y0, x1, y1, action in self.hot:
            if x0 <= e.x <= x1 and y0 <= e.y <= y1:
                action()
                return
        if e.y < 48:                          # 제목줄을 잡고 창 옮기기
            self.drag = (e.x_root - self.win.winfo_x(), e.y_root - self.win.winfo_y())

    def on_drag(self, e):
        if self.drag:
            self.win.geometry(f"+{e.x_root - self.drag[0]}+{e.y_root - self.drag[1]}")

    # ---------- 진행 ----------
    def loop(self):
        if self.closed:
            return
        self.frame += 1
        if self.mode == "play":
            self.update()
        for cl in self.clouds:
            cl[0] += cl[2]
            if cl[0] > GW + 60:
                cl[0] = -60
        for p in self.parts:
            p[0] += p[4]
            p[1] += p[5]
            p[2] -= 1
        self.parts = [p for p in self.parts if p[2] > 0]
        self.draw()
        self.win.after(16, self.loop)

    def update(self):
        self.t += 1
        # 이동: 마우스를 따라가거나 ←→/A·D 키
        old = self.px
        if self.mouse_x is not None:
            self.px += max(-11.0, min(11.0, (self.mouse_x - self.px) * 0.3))
        if self.keys & {"left", "a"}:
            self.px -= 7.5
        if self.keys & {"right", "d"}:
            self.px += 7.5
        self.px = max(40.0, min(GW - 40.0, self.px))
        if abs(self.px - old) > 0.5:
            self.facing = 1 if self.px > old else -1

        # 레벨: 15초마다
        lv = 1 + self.t // (60 * 15)
        if lv != self.level:
            self.level = lv
            self.banner = [f"LEVEL {lv}!", 80]
        if self.banner:
            self.banner[1] -= 1
            if self.banner[1] <= 0:
                self.banner = None

        # 블록 떨어뜨리기
        self.next_block -= 1
        if self.next_block <= 0:
            self.next_block = max(12, 44 - self.level * 5 + random.randint(-6, 6))
            w = random.choice([36, 44, 52, 60, 72] + [88] * min(self.level - 1, 3))
            col = random.choice(BLOCK_COLORS)
            vx = random.choice((-1, 1)) * random.uniform(0.8, 1.8) if self.level >= 3 and random.random() < 0.35 else 0
            self.blocks.append({"x": random.uniform(16, GW - 16 - w), "y": TOP_BAR - w, "w": w,
                                "vy": 2.4 + self.level * 0.55 + random.uniform(0, 1.3),
                                "vx": vx, "col": col})
        # 간식 떨어뜨리기
        self.next_snack -= 1
        if self.next_snack <= 0:
            self.next_snack = random.randint(60, 110)
            kind = random.choices(list(SNACKS), weights=[v[1] for v in SNACKS.values()])[0]
            self.snacks.append({"x": random.uniform(30, GW - 30), "y": TOP_BAR - 20,
                                "vy": 2.2 + self.level * 0.3, "kind": kind, "spin": random.random() * 6})

        py = GROUND - 30
        for b in self.blocks:
            b["y"] += b["vy"]
            b["x"] += b["vx"]
            if b["x"] < 14 or b["x"] + b["w"] > GW - 14:
                b["vx"] *= -1
        for s in self.snacks:
            s["y"] += s["vy"]
            s["spin"] += 0.08

        # 땅에 떨어진 블록은 쿵 하고 사라짐
        landed = [b for b in self.blocks if b["y"] + b["w"] >= GROUND]
        for b in landed:
            for _ in range(3):
                self.parts.append([b["x"] + random.uniform(0, b["w"]), GROUND - 4, 18, "·",
                                   random.uniform(-1.5, 1.5), random.uniform(-2, -0.5), "#b39a8a", 12])
        self.blocks = [b for b in self.blocks if b["y"] + b["w"] < GROUND]
        self.snacks = [s for s in self.snacks if s["y"] < GROUND]

        # 부딪히기
        if self.inv > 0:
            self.inv -= 1
        else:
            for b in self.blocks:
                nx = max(b["x"], min(self.px, b["x"] + b["w"]))
                ny = max(b["y"], min(py, b["y"] + b["w"]))
                if math.hypot(self.px - nx, py - ny) < 21:
                    self.hit(b)
                    break
        # 간식 먹기
        for s in list(self.snacks):
            if math.hypot(self.px - s["x"], py - s["y"]) < 34:
                self.snacks.remove(s)
                self.eat(s)
        if self.t % 6 == 0:
            self.score += 1
        self.shake = max(0, self.shake - 1)
        self.happy = max(0, self.happy - 1)

    def hit(self, b):
        self.lives -= 1
        self.inv = 90
        self.shake = 14
        self.blocks.remove(b)
        for k in range(6):
            a = k * math.pi / 3
            self.parts.append([self.px, GROUND - 40, 30, "★", math.cos(a) * 2.5, math.sin(a) * 2.5 - 1,
                               "#f5c518", 13])
        if self.lives <= 0:
            self.game_over()

    def eat(self, s):
        pts, _ = SNACKS[s["kind"]]
        if s["kind"] == "heart":
            if self.lives < 3:
                self.lives += 1
                text = "목숨 +1"
            else:
                pts = 50
                text = "+50"
        else:
            text = f"+{pts}"
            self.eaten += 1
        self.score += pts
        self.happy = 24
        self.parts.append([s["x"], s["y"] - 10, 40, text, 0, -1.2, "#ff4d79", 13])

    # ---------- 그리기 ----------
    def button(self, x0, y0, x1, y1, text, action, color):
        c = self.cv
        rrect(c, x0 + 2, y0 + 4, x1 + 2, y1 + 4, 14, fill="#d9b8c8", outline="")
        rrect(c, x0, y0, x1, y1, 14, fill=color, outline=INK, width=3)
        c.create_text((x0 + x1) / 2, (y0 + y1) / 2, text=text, fill=INK, font=(FONT, 12, "bold"))
        self.hot.append((x0, y0, x1, y1, action))

    def draw_pet(self, x, y, k=1.0, face="normal", t=0, facing=1):
        c, p = self.cv, self.pet
        bob = abs(math.sin(t * 0.3)) * 3 if face == "run" else 0
        y -= bob
        for side in (-1, 1):                                  # 발
            c.create_oval(x + side * 12 * k - 9 * k, y + 16 * k, x + side * 12 * k + 9 * k, y + 27 * k,
                          fill=p.body_dark, outline=INK, width=2)
        for side in (-1, 1):                                  # 귀
            ex = x + side * 15 * k
            c.create_polygon(ex - 8 * k, y - 14 * k, ex + side * 3 * k, y - 34 * k, ex + 8 * k, y - 14 * k,
                             fill=p.body, outline=INK, width=2, smooth=True)
        c.create_oval(x - 27 * k, y - 26 * k, x + 27 * k, y + 24 * k, fill=p.body, outline=INK, width=2)
        c.create_oval(x - 15 * k, y + 2 * k, x + 15 * k, y + 22 * k, fill=BELLY, outline="")
        fx, ey = x + facing * 3 * k, y - 6 * k
        for side in (-1, 1):
            ex = fx + side * 9 * k
            if face == "hit":
                c.create_line(ex - 4, ey - 4, ex + 4, ey + 4, fill=INK, width=3)
                c.create_line(ex - 4, ey + 4, ex + 4, ey - 4, fill=INK, width=3)
            elif face == "happy":
                c.create_line(ex - 5, ey + 2, ex, ey - 4, ex + 5, ey + 2, fill=INK, width=3)
            else:
                c.create_oval(ex - 4 * k, ey - 5 * k, ex + 4 * k, ey + 5 * k, fill=INK, outline="")
                c.create_oval(ex - 2 * k, ey - 4 * k, ex + 1 * k, ey - 1 * k, fill="white", outline="")
            c.create_oval(fx + side * 17 * k - 5 * k, ey + 6 * k, fx + side * 17 * k + 5 * k, ey + 10 * k,
                          fill=p.cheek, outline="")
        my = ey + 9 * k
        if face in ("happy", "run"):
            c.create_arc(fx - 5 * k, my - 4 * k, fx + 5 * k, my + 6 * k, start=180, extent=180,
                         fill="#e85d75", outline=INK, width=2)
        elif face == "hit":
            c.create_oval(fx - 3, my - 1, fx + 3, my + 6, fill="#e85d75", outline=INK, width=2)
        else:
            c.create_line(fx - 4 * k, my, fx - 2 * k, my + 2 * k, fx, my, fx + 2 * k, my + 2 * k, fx + 4 * k, my,
                          fill=INK, width=2, smooth=True)

    def draw_block(self, b, ox):
        c = self.cv
        x, y, w = b["x"] + ox, b["y"], b["w"]
        fill, dark = b["col"]
        rrect(c, x, y, x + w, y + w, 10, fill=fill, outline=INK, width=3)
        c.create_line(x + 8, y + 8, x + w * 0.45, y + 8, fill="white", width=3, capstyle="round")
        cx, cy = x + w / 2, y + w * 0.55
        e = max(4, w * 0.13)
        for side in (-1, 1):                                  # 심술 난 얼굴
            c.create_oval(cx + side * e * 1.6 - 3, cy - 3, cx + side * e * 1.6 + 3, cy + 3, fill=INK, outline="")
            c.create_line(cx + side * e * 2.4, cy - e * 1.3, cx + side * e * 0.8, cy - e * 0.7,
                          fill=INK, width=2)
        c.create_line(cx - e * 0.8, cy + e * 1.2, cx + e * 0.8, cy + e * 1.2, fill=dark, width=3,
                      capstyle="round")

    def draw_snack(self, s, ox):
        c = self.cv
        x, y = s["x"] + ox, s["y"]
        if s["kind"] == "rice":
            c.create_polygon(x, y - 14, x + 14, y + 11, x - 14, y + 11, fill="white", outline=INK,
                             width=2, smooth=True)
            c.create_rectangle(x - 6, y + 3, x + 6, y + 11, fill="#2f3b2f", outline="")
        elif s["kind"] == "star":
            pts = []
            for i in range(10):
                r = 15 if i % 2 == 0 else 6.5
                a = s["spin"] + i * math.pi / 5
                pts += [x + math.sin(a) * r, y - math.cos(a) * r]
            c.create_polygon(*pts, fill="#ffd36e", outline=INK, width=2)
        else:
            c.create_polygon(*heart_pts(x, y, 0.85), fill="#ff6f96", outline=INK, width=2, smooth=True)

    def draw(self):
        c, p = self.cv, self.pet
        c.delete("all")
        self.hot = []
        ox = random.uniform(-4, 4) if self.shake else 0
        # 하늘
        bands = ["#dff3ff", "#e6f4ff", "#eef4ff", "#f5f2ff", "#fbf0fb", "#fff0f6"]
        bh = (GROUND - TOP_BAR) / len(bands)
        for i, col in enumerate(bands):
            c.create_rectangle(8, TOP_BAR + i * bh, GW - 8, TOP_BAR + (i + 1) * bh + 1, fill=col, outline="")
        for cx_, cy_, _sp in self.clouds:
            for dx, dy, r in ((-18, 4, 14), (0, -4, 18), (20, 4, 13)):
                c.create_oval(cx_ + dx - r, cy_ + dy - r, cx_ + dx + r, cy_ + dy + r, fill="white", outline="")
        # 땅
        c.create_rectangle(8, GROUND, GW - 8, GH - 8, fill="#c8f0d8", outline="")
        c.create_line(8, GROUND, GW - 8, GROUND, fill="#82d29c", width=4)
        for gx in range(20, GW - 20, 34):
            c.create_line(gx, GROUND + 14, gx + 6, GROUND + 8, fill="#9fe0b4", width=2)

        for b in self.blocks:
            self.draw_block(b, ox)
        for s in self.snacks:
            self.draw_snack(s, ox)

        if self.mode == "play":
            blink = self.inv and (self.inv // 5) % 2
            if not blink:
                face = "hit" if self.inv > 60 else ("happy" if self.happy else "run")
                self.draw_pet(self.px + ox, GROUND - 30, 1.0, face, self.t, self.facing)
        for x, y, _life, text, _vx, _vy, col, size in self.parts:
            c.create_text(x + ox, y, text=text, fill=col, font=(FONT, size, "bold"))
        if self.banner:
            c.create_text(GW / 2 + 2, GROUND / 2 + 2, text=self.banner[0], fill=INK, font=(FONT, 26, "bold"))
            c.create_text(GW / 2, GROUND / 2, text=self.banner[0], fill="#ffd36e", font=(FONT, 26, "bold"))

        # 테두리 + 제목줄 + 점수판 (위에 덮어 그림). 바깥으로 삐져나온 건 투명색으로 지움
        c.create_rectangle(0, 0, GW, TOP_BAR, fill=KEY, outline="")
        c.create_rectangle(0, 0, 6, GH, fill=KEY, outline="")
        c.create_rectangle(GW - 6, 0, GW, GH, fill=KEY, outline="")
        c.create_rectangle(0, GH - 6, GW, GH, fill=KEY, outline="")
        for cx_, sx in ((28, -1), (GW - 28, 1)):               # 아래 둥근 모서리
            pts = [cx_ + sx * 28, GH]
            for k in range(9):
                a = math.radians(90 * k / 8)
                pts += [cx_ + sx * math.sin(a) * 24, GH - 28 + math.cos(a) * 24]
            pts += [cx_ + sx * 28, GH - 28]
            c.create_polygon(*pts, fill=KEY, outline="")
        rrect(c, 4, 4, GW - 4, GH - 4, 24, fill="", outline=INK, width=4)
        rrect(c, 4, 4, GW - 4, TOP_BAR + 8, 24, fill=p.body, outline=INK, width=4)
        c.create_rectangle(8, TOP_BAR - 2, GW - 8, TOP_BAR + 6, fill=p.body, outline="")
        c.create_line(6, TOP_BAR + 6, GW - 6, TOP_BAR + 6, fill=INK, width=3)
        c.create_text(24, 26, text=f"{p.name}의 블록 피하기", anchor="w", fill=INK, font=(FONT, 13, "bold"))
        self.hot.append((GW - 46, 12, GW - 16, 42, self.close))
        c.create_oval(GW - 46, 12, GW - 16, 42, fill="white", outline=INK, width=2)
        c.create_text(GW - 31, 27, text="✕", fill=INK, font=(FONT, 10, "bold"))
        for i in range(3):                                    # 목숨
            hx = 34 + i * 30
            c.create_polygon(*heart_pts(hx, 64, 0.8), smooth=True, width=2, outline=INK,
                             fill="#ff6f96" if i < self.lives else "#f1e4ea")
        rrect(c, 130, 50, 270, 80, 12, fill="white", outline=INK, width=2)
        c.create_text(200, 65, text=f"점수 {self.score}", fill=INK, font=(FONT, 11, "bold"))
        rrect(c, 280, 50, 340, 80, 12, fill="#ffd36e", outline=INK, width=2)
        c.create_text(310, 65, text=f"Lv.{self.level}", fill=INK, font=(FONT, 10, "bold"))
        c.create_text(GW - 24, 65, text=f"최고 {self.app.game_best}", anchor="e", fill="#8a6a80",
                      font=(FONT, 9, "bold"))

        if self.mode == "title":
            self.card(["블록은 피하고", "간식은 냠냠!"], [
                "마우스나 ← → 키로 움직여요",
                "주먹밥 +10   별 +30   하트 = 목숨",
                "15초마다 레벨이 올라가요",
            ], "시작하기  (Space)")
        elif self.mode == "over":
            food, fun = self.reward
            lines = [f"점수 {self.score}" + ("   NEW!" if self.new_best else ""),
                     f"최고 기록 {self.app.game_best}",
                     f"보상: 밥 +{food}   기분 +{fun}"]
            self.card(["게임 오버"], lines, "다시하기  (Space)", over=True)

    def card(self, title, lines, btn, over=False):
        c = self.cv
        x0, x1 = 40, GW - 40
        y0, y1 = 140, 520
        rrect(c, x0 + 4, y0 + 6, x1 + 4, y1 + 6, 22, fill="#d9b8c8", outline="")
        rrect(c, x0, y0, x1, y1, 22, fill="#fff7fb", outline=INK, width=4)
        face = "hit" if over else "happy"
        self.draw_pet(GW / 2, y0 + 70, 1.3, face, self.frame, 1)
        y = y0 + 140
        for t in title:
            c.create_text(GW / 2, y, text=t, fill=INK, font=(FONT, 17, "bold"))
            y += 32
        y += 6
        for t in lines:
            c.create_text(GW / 2, y, text=t, fill="#7a5a70", font=(FONT, 10, "bold"))
            y += 26
        self.button(GW / 2 - 110, y1 - 70, GW / 2 + 110, y1 - 24, btn, self.start, self.pet.body)


# ---------------------------------------------------------------- 장난감
class Toy:
    kind = "toy"
    S = 40

    def __init__(self, app, x, y):
        self.app = app
        self.x, self.y = float(x), float(y)
        self.vx = self.vy = 0.0
        self.t = 0
        self.alive = True
        self.win = tk.Toplevel(app.root)
        self.win.overrideredirect(True)
        self.win.attributes("-topmost", True)
        self.win.attributes("-transparentcolor", KEY)
        self.win.configure(bg=KEY)
        self.cv = tk.Canvas(self.win, width=self.S, height=self.S, bg=KEY, highlightthickness=0)
        self.cv.pack()
        self.cv.bind("<Button-3>", lambda _e: self.app.remove_toy(self))

    @property
    def cx(self):
        return self.x + self.S / 2

    @property
    def cy(self):
        return self.y + self.S / 2

    def place(self):
        self.win.geometry(f"{self.S}x{self.S}+{int(self.x)}+{int(self.y)}")

    def destroy(self):
        self.alive = False
        self.win.destroy()

    def update(self):
        self.t += 1

    def draw(self):
        pass


class Ball(Toy):
    kind = "ball"
    S = 40

    def __init__(self, app, x, y):
        super().__init__(app, x, y)
        self.angle = 0.0
        self.drag = None
        self.cv.bind("<ButtonPress-1>", self.on_press)
        self.cv.bind("<B1-Motion>", self.on_drag)
        self.cv.bind("<ButtonRelease-1>", self.on_release)

    def on_press(self, e):
        self.drag = (e.x_root - self.x, e.y_root - self.y)
        self.vx = self.vy = 0.0

    def on_drag(self, e):
        if self.drag:
            nx, ny = e.x_root - self.drag[0], e.y_root - self.drag[1]
            self.vx, self.vy = nx - self.x, ny - self.y
            self.x, self.y = nx, ny

    def on_release(self, _e):
        self.drag = None
        self.vx = max(-25.0, min(25.0, self.vx))
        self.vy = max(-25.0, min(25.0, self.vy))

    def kick(self, vx, vy):
        self.vx, self.vy = vx, vy

    def floor(self):
        """공 아래의 바닥(작업 표시줄 위 또는 가려지지 않은 창 윗변) → 공의 y."""
        cx, bottom = self.cx, self.y + self.S
        best = self.app.bottom
        wins = self.app.windows
        for i, (_h, l, t, r, _b) in enumerate(wins):
            if l < cx < r and bottom - 4 <= t < best and t - self.S > self.app.top:
                if not any(l2 <= cx <= r2 and t2 <= t + 3 <= b2
                           for (_h2, l2, t2, r2, b2) in wins[:i]):
                    best = t
        return best - self.S

    def update(self):
        self.t += 1
        if self.drag:
            return
        g = self.floor()
        self.vy += 0.7
        self.x += self.vx
        self.y += self.vy
        if self.y >= g and self.vy >= 0:
            self.y = g
            self.vy = -self.vy * 0.55 if self.vy > 3 else 0.0
            self.vx *= 0.95
        else:
            self.vx *= 0.995
        if abs(self.vx) < 0.05:
            self.vx = 0.0
        a = self.app
        if self.x < a.left:
            self.x, self.vx = a.left, abs(self.vx) * 0.7
        elif self.x > a.right - self.S:
            self.x, self.vx = a.right - self.S, -abs(self.vx) * 0.7
        if self.y < a.top:
            self.y, self.vy = a.top, abs(self.vy) * 0.5
        self.angle -= self.vx / (self.S / 2)

    def draw(self):
        c, S = self.cv, self.S
        c.delete("all")
        c.create_oval(2, 2, S - 2, S - 2, fill="#ff8f8f", outline=INK, width=2)
        deg = math.degrees(self.angle)
        c.create_arc(7, 7, S - 7, S - 7, start=deg, extent=110, style="arc",
                     outline="white", width=5)
        c.create_arc(7, 7, S - 7, S - 7, start=deg + 180, extent=110, style="arc",
                     outline="#ffd36e", width=5)
        c.create_oval(10, 9, 16, 14, fill="white", outline="")


class Bubble(Toy):
    kind = "bubble"
    S = 36

    def __init__(self, app, x, y):
        super().__init__(app, x, y)
        self.vy = -random.uniform(0.3, 1.0)
        self.phase = random.uniform(0, 6.28)
        self.life = random.randint(600, 900)
        self.popping = 0
        self.cv.bind("<Button-1>", lambda _e: self.pop())

    def pop(self):
        if not self.popping:
            self.popping = 10

    def update(self):
        self.t += 1
        if self.popping:
            self.popping -= 1
            if self.popping <= 0:
                self.app.remove_toy(self)
            return
        self.y += self.vy
        self.x += self.vx + math.sin(self.t * 0.05 + self.phase) * 0.6
        self.vx *= 0.97
        if self.vy < 0.9:                               # 천천히 아래로 가라앉음
            self.vy += 0.035
        self.life -= 1
        if self.life <= 0 or self.y + self.S >= self.app.bottom:
            self.pop()
        elif self.y < self.app.top - self.S:
            self.app.remove_toy(self)

    def draw(self):
        c, S = self.cv, self.S
        c.delete("all")
        if self.popping:
            k = (10 - self.popping) * 1.2
            for a in range(0, 360, 45):
                r = math.radians(a)
                c.create_line(S / 2 + math.cos(r) * (6 + k), S / 2 + math.sin(r) * (6 + k),
                              S / 2 + math.cos(r) * (10 + k), S / 2 + math.sin(r) * (10 + k),
                              fill="#7fb3d5", width=2)
            return
        wob = math.sin(self.t * 0.2 + self.phase) * 1.2
        c.create_oval(3 - wob, 3 + wob, S - 3 + wob, S - 3 - wob,
                      fill="#eef9ff", outline="#8ccbf0", width=2)
        c.create_arc(8, 8, S - 8, S - 8, start=100, extent=60, style="arc",
                     outline="white", width=3)
        c.create_arc(7, 7, S - 7, S - 7, start=250, extent=50, style="arc",
                     outline="#ffc6e0", width=2)


class Wand(Toy):
    """마우스 커서에 붙은 비눗방울 막대. 클릭하면 고리에서 방울이 나온다."""
    kind = "wand"
    S = 56
    RING = (20, 18)                                     # 캔버스 안 고리 중심 (= 커서 위치)

    def __init__(self, app, x, y):
        super().__init__(app, x - self.RING[0], y - self.RING[1])
        self.puff = 0
        self.cv.bind("<ButtonPress-1>", lambda _e: self.blow())

    @property
    def ring(self):
        return self.x + self.RING[0], self.y + self.RING[1]

    def blow(self):
        rx, ry = self.ring
        for p in self.app.pets:                         # 막대로 펫을 누르면 장난감을 다 치움
            if p.x + 22 < rx < p.x + W - 22 and p.y + 40 < ry < p.y + H:
                self.app.put_toys_away(p)
                return
        bubbles = sum(1 for t in self.app.toys if t.kind == "bubble")
        n = min(random.randint(3, 5), max(0, 30 - bubbles))
        for _ in range(n):
            b = Bubble(self.app, rx - Bubble.S / 2 + random.uniform(-6, 6),
                       ry - Bubble.S / 2 + random.uniform(-6, 6))
            b.vx = max(-4.0, min(4.0, self.vx * 0.3)) + random.uniform(-2.5, 2.5)
            b.vy = -random.uniform(0.4, 1.8)
            self.app.toys.append(b)
        self.puff = 8
        self.app.invite(self)

    def update(self):
        self.t += 1
        px, py = self.app.pointer
        nx, ny = px - self.RING[0], py - self.RING[1]
        self.vx, self.vy = nx - self.x, ny - self.y
        self.x, self.y = nx, ny
        self.puff = max(0, self.puff - 1)

    def draw(self):
        c = self.cv
        c.delete("all")
        rx, ry = self.RING
        # 손잡이
        c.create_line(rx + 8, ry + 9, self.S - 8, self.S - 4, fill=INK, width=6, capstyle="round")
        c.create_line(rx + 8, ry + 9, self.S - 8, self.S - 4, fill="#ffd36e", width=3,
                      capstyle="round")
        # 고리 + 비누막 (불 때 살짝 부풀어 오름)
        sw = self.puff * 0.6
        c.create_oval(rx - 11 - sw, ry - 11 - sw, rx + 11 + sw, ry + 11 + sw * 0.3,
                      fill="#eef9ff", outline="")
        c.create_oval(rx - 11, ry - 11, rx + 11, ry + 11, outline=INK, width=4)
        c.create_oval(rx - 11, ry - 11, rx + 11, ry + 11, outline="#ff9ec4", width=2)
        c.create_arc(rx - 7, ry - 7, rx + 7, ry + 7, start=100, extent=60, style="arc",
                     outline="white", width=2)


class Feather(Toy):
    kind = "feather"
    S = 60

    def __init__(self, app, x, y):
        super().__init__(app, x, y)
        self.flick = 0
        self.cv.bind("<Button-1>", lambda _e: self.app.remove_toy(self))

    def update(self):
        self.t += 1
        px, py = self.app.pointer
        tx, ty = px + 28 - self.S / 2, py + 34 - self.S / 2
        self.vx = (self.vx + (tx - self.x) * 0.08) * 0.8
        self.vy = (self.vy + (ty - self.y) * 0.08) * 0.8
        self.x += self.vx
        self.y += self.vy
        self.flick = max(0, self.flick - 1)

    def leaf(self, ox, oy, ang, length, width, color):
        pts = []
        for k in range(12):
            u = k / 11                                  # 0 (뿌리) → 1 (끝)
            half = math.sin(u * math.pi) * width
            pts.append((u * length, -half))
        pts += [(u, -v) for (u, v) in reversed(pts)]
        ca, sa = math.cos(ang), math.sin(ang)
        flat = []
        for u, v in pts:
            flat += [ox + u * sa + v * ca, oy + u * ca - v * sa]
        self.cv.create_polygon(*flat, fill=color, outline=INK, width=1, smooth=True)
        self.cv.create_line(ox, oy, ox + length * sa, oy + length * ca, fill=INK, width=1)

    def draw(self):
        c, S = self.cv, self.S
        c.delete("all")
        ox, oy = S / 2, 14
        px, py = self.app.pointer
        c.create_line(ox, oy, px - self.x, py - self.y, fill="#9a8a7a", width=2)   # 낚싯줄
        swing = max(-0.7, min(0.7, -self.vx * 0.05)) + math.sin(self.t * 0.15) * 0.12
        if self.flick:
            swing += math.sin(self.flick * 1.3) * 0.5
        self.leaf(ox, oy, swing + 0.35, 38, 7, "#9fd8ff")
        self.leaf(ox, oy, swing - 0.3, 40, 8, "#ffb3d9")
        c.create_oval(ox - 4, oy - 4, ox + 4, oy + 4, fill="#ffd36e", outline=INK, width=1)


TOY_CLASSES = {"ball": Ball, "bubble": Bubble, "wand": Wand, "feather": Feather}


# ---------------------------------------------------------------- 전체 관리
class App:
    def __init__(self):
        self.root = tk.Tk()
        self.root.withdraw()
        self.left, self.top, self.right, self.bottom = work_area()
        self.floor_y = self.bottom - FOOT
        self.windows = list_windows()
        self.pointer = self.root.winfo_pointerxy()

        self.pomo = None          # ("focus"|"break", 끝나는 시각)
        self.timer = None         # (끝나는 시각, 분)
        self.paused = {"pomo": None, "timer": None}      # 멈췄을 때 남은 초
        self.health_var = tk.BooleanVar(value=False)
        self.quiet_var = tk.BooleanVar(value=True)       # 작업할 때 조용히
        self.quiet = False
        self.next_water = self.next_stretch = 0.0
        self.pets = []
        self.toys = []
        self.menu = None
        self.game = None
        self.game_best = 0
        self.chat = None
        self.errwatch_var = tk.BooleanVar(value=True)
        self.pending_error = None          # (텍스트, 시각)
        try:
            self.last_clip = self.root.clipboard_get()
        except tk.TclError:
            self.last_clip = ""

        data = self.load()
        now = time.time()
        away = max(0.0, now - data.get("saved_at", now))
        for i, pd in enumerate(data.get("pets", [{"name": "몽이"}])):
            if pd.get("name") not in COLORS:
                continue
            # 꺼져 있던 동안은 절반 속도로 줄어들고, 바닥까지 떨어지진 않음
            f0, m0 = pd.get("fullness", 80), pd.get("mood", 80)
            full = max(min(f0, 15), f0 - away / 144)
            mood = max(min(m0, 25), m0 - away / 120)
            self.pets.append(Pet(self, pd["name"], full, mood))
        if not self.pets:
            self.pets.append(Pet(self, "몽이"))
        if data.get("health"):
            self.health_var.set(True)
            self.toggle_health(quiet=True)
        self.quiet_var.set(data.get("quiet", True))
        self.game_best = int(data.get("game_best", 0))
        self.errwatch_var.set(data.get("errwatch", True))

        main = self.pets[0]
        hour = time.localtime().tm_hour
        if not data:
            main.say(f"안녕! 나는 {main.name}야", 90)
        elif away > 3 * 3600:
            main.say("보고 싶었어!", 90)
        elif 5 <= hour < 11:
            main.say("좋은 아침!", 90)
        elif 18 <= hour < 23:
            main.say("좋은 저녁이야~", 90)
        elif hour >= 23 or hour < 5:
            main.say("아직 안 자?", 90)
        else:
            main.say("왔구나! 반가워", 90)
        main.wave_t = 60

        # 아이콘을 다시 누르면 새로 켜지는 대신 켜져 있는 몽이가 대답함
        self.server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.server.bind(("127.0.0.1", PORT))
        self.server.listen(4)
        self.server.setblocking(False)

        self.last = now
        self.last_save = now
        self.n = 0
        self.loop()

    # ---------- 저장 ----------
    def load(self):
        try:
            with open(SAVE, encoding="utf-8") as fp:
                return json.load(fp)
        except (OSError, ValueError):
            return {}

    def save(self):
        data = {
            "saved_at": time.time(),
            "health": self.health_var.get(),
            "quiet": self.quiet_var.get(),
            "game_best": self.game_best,
            "errwatch": self.errwatch_var.get(),
            "pets": [{"name": p.name, "fullness": round(p.fullness, 1), "mood": round(p.mood, 1)}
                     for p in self.pets],
        }
        try:
            with open(SAVE, "w", encoding="utf-8") as fp:
                json.dump(data, fp, ensure_ascii=False, indent=1)
        except OSError:
            pass

    # ---------- 친구 ----------
    def add_friend(self):
        used = {p.name for p in self.pets}
        free = [n for n, *_ in PALETTE if n not in used]
        if not free:
            return
        p = Pet(self, free[0], 80, 80, drop=True)
        p.say(f"안녕! 나는 {p.name}야", 80)
        self.pets.append(p)
        self.save()

    def remove_pet(self, pet):
        if pet in self.pets and not pet.is_main:
            self.pets.remove(pet)
            pet.destroy()
            self.save()

    # ---------- 장난감 ----------
    def add_toy(self, kind):
        main = self.pets[0]
        if kind in ("feather", "wand"):                 # 커서에 다는 장난감은 켜고 끄기
            old = [t for t in self.toys if t.kind == kind]
            if old:
                for t in old:
                    self.remove_toy(t)
                return
            px, py = self.pointer
            toy = TOY_CLASSES[kind](self, px, py)
        elif kind == "ball":
            balls = [t for t in self.toys if t.kind == "ball"]
            if len(balls) >= 3:
                main.say("공은 세 개면 충분해!", 50)
                return
            x = main.x + W / 2 + main.facing * 90 - Ball.S / 2
            x = max(self.left, min(self.right - Ball.S, x))
            toy = Ball(self, x, main.y + 20)
            toy.kick(main.facing * 2, -6)
        else:
            return
        if toy not in self.toys:
            self.toys.append(toy)
        if kind != "wand":                              # 막대는 방울을 불 때 부름
            self.invite(toy)

    def invite(self, toy):
        for p in self.pets:
            if (p.state in ("idle", "walk", "happy", "yawn", "chase", "sneeze")
                    and not self.focus_mode and random.random() < 0.9):
                p.play_with(toy, talk=random.random() < 0.5)

    def remove_toy(self, toy):
        if toy in self.toys:
            self.toys.remove(toy)
        if toy.alive:
            toy.destroy()

    def put_toys_away(self, pet):
        self.clear_toys()
        pet.say(random.choice(["재밌었어!", "다음에 또 놀자~", "정리 끝!"]), 50, force=True)
        pet.hearts(2)
        if pet.state == "play":
            pet.set_state("idle", 60)

    def clear_toys(self):
        for t in list(self.toys):
            self.remove_toy(t)

    def update_toys(self):
        for toy in list(self.toys):
            toy.update()
        for toy in list(self.toys):
            if not toy.alive:
                continue
            toy.draw()
            toy.place()
            if self.n % 30 == 0:
                toy.win.attributes("-topmost", True)
            if toy.kind == "ball":
                continue
            if toy.kind == "wand":
                continue
            for p in self.pets:                     # 몸이나 머리에 닿으면 터뜨리기 / 잡기
                if toy.kind == "bubble":
                    if p.state in ("sleep", "drag"):
                        continue
                    pcx = p.x + W / 2
                    if not (math.hypot(toy.cx - pcx, toy.cy - (p.y + 95)) < 36 + toy.S / 2
                            or math.hypot(toy.cx - pcx, toy.cy - (p.y + 128)) < 46 + toy.S / 2):
                        continue
                else:
                    if p.state not in ("jump", "play", "fall"):
                        continue
                    if math.hypot(toy.cx - (p.x + W / 2), toy.cy - (p.y + 95)) > 28 + toy.S / 2:
                        continue
                if toy.kind == "bubble" and not toy.popping:
                    toy.pop()
                    p.mood = min(100, p.mood + 3)
                    if random.random() < 0.5:
                        p.say(random.choice(["퐁!", "터뜨렸다!", "하나 더!"]), 30)
                    if p.toy is toy:
                        others = [t for t in self.toys if t.kind == "bubble" and not t.popping]
                        if others:
                            p.toy = random.choice(others)
                elif toy.kind == "feather" and not toy.flick:
                    toy.flick = 18
                    p.mood = min(100, p.mood + 5)
                    p.say(random.choice(["잡았다!", "앗, 놓쳤다!", "헤헤"]), 35)
                    p.emit("♥", W / 2, 70)

    def check_greetings(self):
        if self.quiet:
            return
        now = time.time()
        ps = self.pets
        for i in range(len(ps)):
            for j in range(i + 1, len(ps)):
                a, b = ps[i], ps[j]
                if (a.state in ("idle", "walk") and b.state in ("idle", "walk")
                        and abs(a.x - b.x) < 90 and abs(a.y - b.y) < 15
                        and now - a.last_greet > 90 and now - b.last_greet > 90):
                    a.greet(b, True)
                    b.greet(a, False)
                    b.bubble[1] += 20      # 대답은 조금 늦게 사라지게
                    if random.random() < 0.4 and not self.focus_mode:
                        dur = random.randint(110, 150)
                        a.set_state("dance", dur)
                        b.set_state("dance", dur)
                        a.say("같이 춤추자!", 50)
                        b.say("좋아!♪", 60)

    # ---------- 타이머·알림 ----------
    @property
    def focus_mode(self):
        return bool(self.pomo and self.pomo[0] == "focus")

    def alert(self, text):
        p = self.pets[0]
        if p.grounded:
            p.jump()
        p.say(text, 240, force=True)
        try:
            winsound.MessageBeep(0x40)
        except RuntimeError:
            pass

    def start_pomo(self):
        self.pomo = ("focus", time.time() + FOCUS_SEC)
        self.paused["pomo"] = None
        had_friends = len(self.pets) > 1
        self.send_friends_home(talk=False)
        self.pets[0].say("친구들은 집에 보냈어. 25분 집중!" if had_friends
                         else "25분 집중 시작! 조용히 있을게", 90, force=True)

    def send_friends_home(self, talk=True):
        friends = self.pets[1:]
        if not friends:
            return
        for p in friends:
            self.remove_pet(p)
        if talk:
            self.pets[0].say("다들 잘 가~ 또 놀러 와!", 70, force=True)
            self.pets[0].wave_t = 50

    def stop_pomo(self):
        self.pomo = None
        self.paused["pomo"] = None
        self.pets[0].say("수고했어!", 60)

    def toggle_quiet(self):
        self.quiet_var.set(not self.quiet_var.get())
        self.pets[0].say("일할 땐 조용히 있을게!" if self.quiet_var.get()
                         else "언제든 놀 거야!", 60, force=True)
        self.update_quiet()

    def set_timer(self, mins):
        self.timer = (time.time() + mins * 60, mins)
        self.paused["timer"] = None
        self.pets[0].say(f"{mins}분 뒤에 알려줄게!", 70)

    def open_chat(self, pet, question=None):
        if self.chat and not self.chat.closed:
            self.chat.focus_input()
        else:
            self.chat = CodingChat(self, pet)
        if question:
            if self.chat.busy:
                self.chat.inp.insert("end", question)
            else:
                self.chat.ask(question)

    def toggle_errwatch(self):
        self.errwatch_var.set(not self.errwatch_var.get())
        self.pending_error = None
        self.save()

    def check_clipboard(self):
        """에러 메시지를 복사하면 몽이가 알아채고 '봐줄까?' 하고 물어봄."""
        if self.pending_error and time.time() - self.pending_error[1] > 40:
            self.pending_error = None
        if not self.errwatch_var.get() or not self.pets:
            return
        try:
            text = self.root.clipboard_get()
        except tk.TclError:
            return
        if text == self.last_clip:
            return
        self.last_clip = text
        chat_focused = False
        if self.chat and not self.chat.closed:
            try:
                f = self.root.focus_get()
                chat_focused = f is not None and str(f).startswith(str(self.chat.win))
            except (KeyError, tk.TclError):
                pass
        if chat_focused or not looks_like_error(text):
            return
        self.pending_error = (text, time.time())
        p = self.pets[0]
        p.say("에러 복사했지? 나 누르면 같이 봐줄게!", 150, force=True)
        p.wave_t = 40

    def ask_about_error(self, pet):
        text = self.pending_error[0]
        self.pending_error = None
        self.open_chat(pet, f"이 에러 좀 봐줘:\n```\n{text.strip()}\n```")

    def open_game(self, pet):
        if self.game and not self.game.closed:
            self.game.win.lift()
            self.game.win.focus_force()
            return
        pet.set_state("idle", 200)
        pet.say("게임하자!", 50, force=True)
        self.game = BlockGame(self, pet)

    def open_menu(self, pet, x, y):
        self.close_menu()
        if pet.state in ("walk", "play", "chase", "dance"):
            pet.set_state("idle", 120)                  # 메뉴 보는 동안 멈춰서 기다림
        self.menu = GameMenu(pet, x, y)

    def close_menu(self):
        if self.menu:
            self.menu.close()
        self.menu = None

    def ask_timer(self):
        mins = simpledialog.askinteger("타이머", "몇 분 뒤에 알려줄까요?",
                                       minvalue=1, maxvalue=600, parent=self.root)
        if mins:
            self.timer = (time.time() + mins * 60, mins)
            self.pets[0].say(f"{mins}분 뒤에 알려줄게!", 70)

    def cancel_timer(self):
        self.timer = None
        self.paused["timer"] = None
        self.pets[0].say("타이머 껐어", 50)

    def toggle_health(self, quiet=False):
        now = time.time()
        self.next_water = now + WATER_SEC
        self.next_stretch = now + STRETCH_SEC
        if not quiet:
            self.pets[0].say("물이랑 스트레칭 챙겨줄게!" if self.health_var.get()
                             else "건강 알림 껐어", 60)

    def time_left(self, which):
        """남은 초 (멈춰 있으면 멈춘 때의 남은 시간)."""
        if self.paused[which] is not None:
            return self.paused[which]
        end = self.pomo[1] if which == "pomo" else self.timer[0]
        return max(0, end - time.time())

    def pause(self, which):
        if (self.pomo if which == "pomo" else self.timer) and self.paused[which] is None:
            self.paused[which] = self.time_left(which)
            self.pets[0].say("잠깐 멈출게!", 40, force=True)

    def resume(self, which):
        left = self.paused[which]
        if left is None:
            return
        self.paused[which] = None
        if which == "pomo" and self.pomo:
            self.pomo = (self.pomo[0], time.time() + left)
        elif which == "timer" and self.timer:
            self.timer = (time.time() + left, self.timer[1])
        self.pets[0].say("다시 시작!", 40, force=True)

    def timer_info(self):
        """[(종류, 이름, 남은 초, 전체 초, 멈춤)]"""
        out = []
        if self.pomo:
            focus = self.pomo[0] == "focus"
            out.append(("focus" if focus else "break", "집중" if focus else "휴식",
                        self.time_left("pomo"), FOCUS_SEC if focus else BREAK_SEC,
                        self.paused["pomo"] is not None))
        if self.timer:
            out.append(("timer", f"{self.timer[1]}분 타이머", self.time_left("timer"), self.timer[1] * 60,
                        self.paused["timer"] is not None))
        return out

    def timer_text(self):
        now = time.time()
        parts = []
        if self.pomo:
            parts.append(("집중 " if self.pomo[0] == "focus" else "휴식 ") + mmss(self.pomo[1] - now))
        if self.timer:
            parts.append("타이머 " + mmss(self.timer[0] - now))
        return "  ·  ".join(parts)

    def check_timers(self):
        now = time.time()
        if self.pomo and self.paused["pomo"] is None and now >= self.pomo[1]:
            if self.pomo[0] == "focus":
                self.alert("집중 끝! 5분 쉬자~")
                self.pomo = ("break", now + BREAK_SEC)
            else:
                self.alert("휴식 끝! 다시 집중해 볼까?")
                self.pomo = ("focus", now + FOCUS_SEC)
        if self.timer and self.paused["timer"] is None and now >= self.timer[0]:
            self.alert(f"{self.timer[1]}분 지났어!")
            self.timer = None
        if self.health_var.get():
            if now >= self.next_water:
                self.alert("물 한 잔 마실 시간이야!")
                self.next_water = now + WATER_SEC
            elif now >= self.next_stretch:
                self.alert("잠깐 일어나서 스트레칭하자!")
                self.next_stretch = now + STRETCH_SEC

    # ---------- 루프 ----------
    def loop(self):
        now = time.time()
        dt = min(1.0, now - self.last)
        self.last = now
        self.n += 1
        if self.n % 3 == 0:
            self.windows = list_windows()
        self.pointer = self.root.winfo_pointerxy()
        if self.n % 10 == 0:
            self.check_knock()
            self.check_clipboard()
        if self.n % 15 == 0:
            self.update_quiet()
        self.update_toys()
        self.watch_cursor()
        for p in self.pets:
            p.update(dt)
            p.draw()
            p.place()
            if self.n % 30 == 0:
                p.win.attributes("-topmost", True)
        for p in self.pets:
            p.hud.update()
        if self.menu and self.n % 30 == 0:
            self.menu.win.lift()
        self.check_greetings()
        self.check_timers()
        if now - self.last_save > 30:
            self.last_save = now
            self.save()
        self.root.after(TICK, self.loop)

    # ---------- 작업 중엔 조용히 ----------
    def rest_x(self, pet):
        """쉬는 자리: 화면 오른쪽 아래 구석에 나란히."""
        i = self.pets.index(pet) if pet in self.pets else 0
        return self.right - W - 10 - i * (W * 0.62)

    def update_quiet(self):
        was = self.quiet
        if not self.quiet_var.get() or self.toys:
            self.quiet = False
        else:
            idle = idle_seconds()
            if idle < QUIET_ON_SEC:
                self.quiet = True
            elif idle > QUIET_OFF_SEC:
                self.quiet = False
        if self.quiet and not was:
            for p in self.pets:                 # 하던 걸 멈추고 자리로
                if p.quiet and p.state in ("idle", "walk", "dance", "chase", "happy", "sneeze"):
                    p.bubble = None
                    p.pick_quiet()

    def watch_cursor(self):
        """커서가 펫에게 다가오면 반겨줌. 가까이 있는 동안은 딴 데 안 가고 쳐다봄."""
        now = time.time()
        px, py = self.pointer
        for p in self.pets:
            d = math.hypot(px - (p.x + W / 2), py - (p.y + 115))
            if not p.near and d < 140:
                p.near = True
                if now > p.greet_cool:
                    p.greet_cool = now + 15
                    p.react_approach()
            elif p.near and d > 190:
                p.near = False

    def check_knock(self):
        try:
            conn, _ = self.server.accept()
        except (BlockingIOError, OSError):
            return
        conn.close()
        main = self.pets[0]
        if main.state == "sleep":
            main.set_state("idle", 40)
        if main.grounded:
            main.jump()
        main.wave_t = 60
        main.say(random.choice(["나 여기 있어!", "불렀어?", "여기야 여기!"]), 80)

    def quit(self):
        self.save()
        self.root.destroy()


def already_running():
    try:
        with socket.create_connection(("127.0.0.1", PORT), timeout=0.5):
            return True
    except OSError:
        return False


if __name__ == "__main__":
    if not already_running():
        App().root.mainloop()
