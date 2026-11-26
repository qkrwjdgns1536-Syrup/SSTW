# -*- coding: utf-8 -*-
"""창을 조그만 동그라미로 접어서 화면 구석에 두는 기능.

- 상단바 더블클릭 또는 ○ 버튼으로 접기
- 동그라미를 클릭하면 원래 창이 다시 펼쳐짐
- 타이머=앰버색 시계 아이콘, 메모=크림색 메모 아이콘 (그림으로 직접 그려서 항상 표시)
- 접힌 동그라미들은 화면 오른쪽 아래(작업표시줄 위)에 위로 쌓임
"""
import ctypes
from ctypes import wintypes
import tkinter as tk

KEY = "#010203"
D = 60             # 동그라미 지름
MARGIN = 18        # 화면 가장자리 여백
GAP = 16           # 동그라미 사이 간격

RING = "#23252e"   # 공통 외곽 링 (계단 현상을 눌러줌)

CIRCLES = []       # 현재 접혀 있는 동그라미들


def _work_area():
    """작업 영역(작업표시줄 제외) 좌표 — 가려지지 않게 배치하기 위해."""
    try:
        rect = wintypes.RECT()
        ctypes.windll.user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(rect), 0)
        return rect.left, rect.top, rect.right, rect.bottom
    except Exception:
        r = CIRCLES[0].master
        return 0, 0, r.winfo_screenwidth(), r.winfo_screenheight()


def reflow():
    """동그라미들을 오른쪽 아래 구석(작업표시줄 위)에 위로 쌓이게 배치."""
    if not CIRCLES:
        return
    _l, _t, right, bottom = _work_area()
    for i, c in enumerate(reversed(CIRCLES)):
        x = right - D - MARGIN
        y = bottom - D - MARGIN - i * (D + GAP)
        c.geometry(f"+{x}+{y}")
        c.update_idletasks()
        if (c.winfo_x(), c.winfo_y()) != (x, y):
            c.geometry(f"+{x}+{y}")   # 간혹 첫 위치 지정이 무시되는 환경 대비 재시도
        c.lift()


# ---------------------------------------------------------------------------
# 아이콘 (이모지 없이 벡터로 직접 그림 — 어떤 환경에서도 항상 보임)
# ---------------------------------------------------------------------------

def _draw_timer_icon(c):
    """시계: 다이얼 + 시침/분침 + 중심점."""
    cx = cy = D / 2
    c.create_oval(14, 14, D - 14, D - 14, outline=RING, width=3)
    c.create_line(cx + 1, cy, cx + 1, cy - 11, width=3, fill=RING, capstyle="round")
    c.create_line(cx, cy, cx - 8, cy + 4, width=3, fill=RING, capstyle="round")
    c.create_oval(cx - 2.5, cy - 2.5, cx + 2.5, cy + 2.5, fill=RING, outline="")


def _draw_memo_icon(c):
    """메모: 종이 + 줄."""
    x1, y1, x2, y2 = 17, 15, D - 17, D - 15
    c.create_rectangle(x1, y1, x2, y2, outline=RING, width=3)
    for i in range(3):
        y = y1 + 8 + i * 8
        c.create_line(x1 + 6, y, x2 - 6, y, width=2, fill=RING, capstyle="round")


# ---------------------------------------------------------------------------

class CollapseCircle(tk.Toplevel):
    def __init__(self, root, kind, on_click, badge=None):
        """kind: 'timer'(앰버) 또는 'memo'(크림)."""
        super().__init__(root)
        self.on_click = on_click
        self.overrideredirect(True)
        self.wm_attributes("-topmost", True)
        self.wm_attributes("-transparentcolor", KEY)
        self.configure(bg=KEY)
        self.geometry(f"{D}x{D}")

        bg = "#f5c542" if kind == "timer" else "#fdf3a0"
        c = tk.Canvas(self, width=D, height=D, bg=KEY, highlightthickness=0)
        c.pack()
        self.canvas = c
        # 두꺼운 외곽 링 + 채움 (투명 처리의 거친 가장자리를 링이 눌러줌)
        c.create_oval(1, 1, D - 1, D - 1, fill=bg, outline=RING, width=3)
        if kind == "timer":
            _draw_timer_icon(c)
        else:
            _draw_memo_icon(c)
        # 개수 배지 (있을 때만)
        self._badge_bg = c.create_oval(D - 22, 1, D - 1, 22, fill=RING, outline="")
        self._badge = c.create_text(D - 11.5, 11.5, text=str(badge) if badge else "",
                                    fill="#fffbe0", font=("Segoe UI", 9, "bold"))
        if not badge:
            c.itemconfigure(self._badge_bg, state="hidden")
            c.itemconfigure(self._badge, state="hidden")

        c.tag_bind("all", "<Button-1>", lambda e: on_click())
        c.tag_bind("all", "<Enter>", lambda e: c.itemconfig(1, width=4))
        c.tag_bind("all", "<Leave>", lambda e: c.itemconfig(1, width=3))

        CIRCLES.append(self)
        reflow()

    def set_badge(self, text):
        if text:
            self.canvas.itemconfigure(self._badge_bg, state="normal")
            self.canvas.itemconfigure(self._badge, state="normal")
            self.canvas.itemconfig(self._badge, text=str(text))
        else:
            self.canvas.itemconfigure(self._badge_bg, state="hidden")
            self.canvas.itemconfigure(self._badge, state="hidden")

    def destroy(self):
        if self in CIRCLES:
            CIRCLES.remove(self)
        super().destroy()
        reflow()
