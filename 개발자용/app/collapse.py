# -*- coding: utf-8 -*-
"""창을 조그만 동그라미로 접어서 화면 구석에 두는 기능.

- 상단바 더블클릭 또는 ○ 버튼으로 접기
- 동그라미를 클릭하면 원래 창이 다시 펼쳐짐
- 접힌 동그라미들은 화면 오른쪽 아래에 위로 쌓임
"""
import ctypes
from ctypes import wintypes
import tkinter as tk

KEY = "#010203"
D = 52          # 동그라미 지름
MARGIN = 16     # 화면 가장자리 여백
GAP = 8         # 동그라미 사이 간격

CIRCLES = []    # 현재 접혀 있는 동그라미들


def _work_area():
    """작업 영역(작업표시줄 제외) 좌표 — 가려지지 않게 배치하기 위해."""
    try:
        rect = wintypes.RECT()
        ctypes.windll.user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(rect), 0)  # SPI_GETWORKAREA
        return rect.left, rect.top, rect.right, rect.bottom
    except Exception:
        r = CIRCLES[0].master
        return 0, 0, r.winfo_screenwidth(), r.winfo_screenheight()


def reflow():
    """동그라미들을 오른쪽 아래 구석(작업표시줄 위)에 순서대로 배치."""
    if not CIRCLES:
        return
    _l, _t, right, bottom = _work_area()
    for i, c in enumerate(reversed(CIRCLES)):
        c.geometry(f"+{right - D - MARGIN}+{bottom - D - MARGIN - i * (D + GAP)}")


class CollapseCircle(tk.Toplevel):
    def __init__(self, root, icon, bg, outline, on_click, badge=None):
        super().__init__(root)
        self.on_click = on_click
        self.overrideredirect(True)
        self.wm_attributes("-topmost", True)
        self.wm_attributes("-transparentcolor", KEY)
        self.configure(bg=KEY)
        self.geometry(f"{D}x{D}")

        c = tk.Canvas(self, width=D, height=D, bg=KEY, highlightthickness=0)
        c.pack()
        self.canvas = c
        c.create_oval(2, 2, D - 2, D - 2, fill=bg, outline=outline, width=2)
        c.create_text(D / 2, D / 2, text=icon, font=("Segoe UI", 16))
        self._badge = c.create_text(D - 13, 13, text=str(badge) if badge else "",
                                    font=("Segoe UI", 9, "bold"))
        c.tag_bind("all", "<Button-1>", lambda e: on_click())
        c.tag_bind("all", "<Enter>", lambda e: c.itemconfig(1, width=3))
        c.tag_bind("all", "<Leave>", lambda e: c.itemconfig(1, width=2))

        CIRCLES.append(self)
        reflow()

    def set_badge(self, text):
        self.canvas.itemconfig(self._badge, text=str(text) if text else "")

    def destroy(self):
        if self in CIRCLES:
            CIRCLES.remove(self)
        super().destroy()
        reflow()
