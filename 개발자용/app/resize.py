# -*- coding: utf-8 -*-
"""창 조작 도우미 — 상하좌우 크기 조절 + z-순서 강제.

- Resizer: 창 가장자리(변/모서리)를 잡아끌어 크기를 조절 (인터넷 창처럼)
  드래그 중에는 bind_all 로 입력을 캡처해서 포인터가 영역을 벗어나도 계속 조절됨
  keep_ratio=True 면 모서리 드래그도 가로:세로 비율을 유지하며 비례 확대/축소
- force_bottom: 고정 해제된 창을 항상 맨 아래로 (Win32 SetWindowPos)
"""
import ctypes
import tkinter as tk
from ctypes import wintypes

# Win32 시그니처 정확히 지정 (64비트에서 HWND 잘림 방지)
try:
    _u = ctypes.windll.user32
    _u.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int,
                                ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_uint]
    _u.SetWindowPos.restype = wintypes.BOOL
except Exception:
    pass

EDGE = 9

CURSORS = {
    "n": "sb_v_double_arrow",
    "s": "sb_v_double_arrow",
    "e": "sb_h_double_arrow",
    "w": "sb_h_double_arrow",
    "ne": "size_ne_sw",
    "nw": "size_nw_se",
    "se": "size_nw_se",
    "sw": "size_ne_sw",
}


class _MONINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
                ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]


def clamp_to_screen(x, y, w, h, sw, sh):
    """저장된 창 위치를 '그 창이 있던 모니터' 안으로 보정한다 (듀얼 모니터 대응).

    [v2.12 버그 수정] 예전엔 주 모니터 크기(winfo_screenwidth)로만 잘라서
    보조 모니터에 둔 타이머·메모가 다시 켤 때마다 주 모니터로 끌려왔다.
    창 가운데 점이 속한(없으면 가장 가까운) 모니터의 작업 영역 안으로만 맞춘다.
    Win32 를 못 쓰는 환경이면 예전처럼 주 화면(sw×sh) 기준.
    """
    left, top, right, bottom = 0, 0, sw, sh
    try:
        pt = wintypes.POINT(int(x + w // 2), int(y + h // 2))
        u = ctypes.windll.user32
        hmon = u.MonitorFromPoint(pt, 2)  # MONITOR_DEFAULTTONEAREST
        mi = _MONINFO()
        mi.cbSize = ctypes.sizeof(_MONINFO)
        if hmon and u.GetMonitorInfoW(hmon, ctypes.byref(mi)):
            r = mi.rcWork
            left, top, right, bottom = r.left, r.top, r.right, r.bottom
    except Exception:
        pass
    x = max(left, min(int(x), right - w))
    y = max(top, min(int(y), bottom - h))
    return x, y


def work_area(x, y, sw=1920, sh=1080):
    """[v2.12.20] (x, y) 가 속한(없으면 가장 가까운) 모니터의 작업 영역 (l, t, r, b).
    Win32 를 못 쓰는 환경이면 주 화면(sw×sh)."""
    try:
        pt = wintypes.POINT(int(x), int(y))
        u = ctypes.windll.user32
        hmon = u.MonitorFromPoint(pt, 2)
        mi = _MONINFO()
        mi.cbSize = ctypes.sizeof(_MONINFO)
        if hmon and u.GetMonitorInfoW(hmon, ctypes.byref(mi)):
            r = mi.rcWork
            return r.left, r.top, r.right, r.bottom
    except Exception:
        pass
    return 0, 0, sw, sh


def win_rect(win):
    """창의 화면 위치·크기 (x, y, w, h) — 아직 안 그려졌으면 요청 크기."""
    try:
        win.update_idletasks()
    except Exception:
        pass
    w = win.winfo_width()
    h = win.winfo_height()
    if w <= 1 or h <= 1:
        w, h = win.winfo_reqwidth(), win.winfo_reqheight()
    return win.winfo_rootx(), win.winfo_rooty(), w, h


def same_monitor(rect_a, rect_b, sw=1920, sh=1080):
    """두 창(x, y, w, h)의 가운데가 같은 모니터 작업 영역에 있나."""
    ax, ay, aw, ah = rect_a
    bx, by, bw, bh = rect_b
    return (work_area(ax + aw // 2, ay + ah // 2, sw, sh) ==
            work_area(bx + bw // 2, by + bh // 2, sw, sh))


def place_beside(anchor, w, h, sw=1920, sh=1080, gap=8):
    """[v2.12.20] 기준 창(타이머) '옆'에 w×h 창을 둘 자리 — 같은 모니터 안에서
    오른쪽 → 왼쪽 → 아래 → 위 순으로 들어가는 곳, 없으면 그 모니터 가운데.
    (설정창이 타이머가 있는 보조 모니터가 아니라 주 모니터에 뜨던 문제 — 사용자 요청)"""
    ax, ay, aw, ah = anchor
    l, t, r, b = work_area(ax + aw // 2, ay + ah // 2, sw, sh)
    tries = ((ax + aw + gap, ay), (ax - w - gap, ay),
             (ax, ay + ah + gap), (ax, ay - h - gap))
    for x, y in tries:
        if x >= l and x + w <= r and y + h <= b + h // 3 and y >= t:
            return clamp_in(x, y, w, h, (l, t, r, b))
    return clamp_in(l + (r - l - w) // 2, t + (b - t - h) // 2, w, h, (l, t, r, b))


def center_over(parent, w, h, sw=1920, sh=1080):
    """부모 창(x, y, w, h) 가운데 — 부모가 있는 모니터 안으로."""
    px, py, pw, ph = parent
    area = work_area(px + pw // 2, py + ph // 2, sw, sh)
    return clamp_in(px + (pw - w) // 2, py + (ph - h) // 2, w, h, area)


def clamp_in(x, y, w, h, area):
    l, t, r, b = area
    x = max(l, min(int(x), r - w))
    y = max(t, min(int(y), b - h))
    return x, y


def force_bottom(win):
    """창을 z-순서 맨 아래로 내린다 (topmost 해제 상태에서만 의미 있음)."""
    try:
        hwnd = int(win.wm_frame(), 16)
    except Exception:
        try:
            hwnd = win.winfo_id()
        except Exception:
            return
    try:
        # HWND_BOTTOM=1, SWP_NOMOVE|SWP_NOSIZE|SWP_NOACTIVATE=0x13
        ctypes.windll.user32.SetWindowPos(
            wintypes.HWND(hwnd), wintypes.HWND(1), 0, 0, 0, 0, 0x0013)
    except Exception:
        pass


def key_down(vk):
    """키가 눌려 있는지 (가상 키 코드)."""
    try:
        return bool(ctypes.windll.user32.GetAsyncKeyState(vk) & 0x8000)
    except Exception:
        return False


class Resizer:
    def __init__(self, win, on_end=None, min_w=120, min_h=80, max_w=4000, max_h=3000,
                 keep_ratio=False):
        self.win = win
        self.on_end = on_end
        self.min_w, self.min_h = min_w, min_h
        self.max_w, self.max_h = max_w, max_h
        # keep_ratio=True: 모서리 존(nw/ne/sw/se) 드래그는 가로:세로 비율을
        # 유지하며 비례 확대/축소 (위젯 창은 keep_ratio=True 사용 예정,
        # 메모 StickyNote 는 False 로 자유 크기 유지)
        self.keep_ratio = keep_ratio
        self.active = False
        self._zone = None
        self._sx = self._sy = 0
        self._sw = self._sh = 0
        self._gx = self._gy = 0
        # 모든 창의 리사이저가 공유하지만, 활성 상태인 것만 반응
        win.bind_all("<B1-Motion>", self._motion, add="+")
        win.bind_all("<ButtonRelease-1>", self._release, add="+")

    def start(self, zone, event):
        self._zone = zone
        self._sx, self._sy = event.x_root, event.y_root
        self._sw, self._sh = self.win.winfo_width(), self.win.winfo_height()
        self._gx, self._gy = self.win.winfo_rootx(), self.win.winfo_rooty()
        self.active = True

    def _ratio_size(self, w, h):
        """드래그 결과를 시작 시점의 가로:세로 비율에 맞는 크기로 환산한다.
        드래그 델타 중 주축(변화가 더 큰 축) 기준으로 스케일을 계산하고,
        최소/최대 크기 안에서도 비율이 깨지 않게 스케일 자체를 클램프한다."""
        if self._sw <= 0 or self._sh <= 0:
            return w, h
        # 주축: 시작 크기 대비 변화량이 더 큰 축
        if abs(w - self._sw) >= abs(h - self._sh):
            scale = w / self._sw
        else:
            scale = h / self._sh
        lo = max(self.min_w / self._sw, self.min_h / self._sh)
        hi = min(self.max_w / self._sw, self.max_h / self._sh)
        scale = max(lo, min(hi, scale))
        return self._sw * scale, self._sh * scale

    def _motion(self, e):
        if not self.active:
            return
        try:
            dx, dy = e.x_root - self._sx, e.y_root - self._sy
            z = self._zone
            w, h = self._sw, self._sh
            x, y = self._gx, self._gy
            if "e" in z:
                w = self._sw + dx
            if "s" in z:
                h = self._sh + dy
            if "w" in z:
                w = self._sw - dx
            if "n" in z:
                h = self._sh - dy
            if self.keep_ratio and len(z) == 2:
                # 모서리 존: 비율 유지 (변 존 n/s/e/w 는 항상 자유 크기)
                w, h = self._ratio_size(w, h)
            w = max(self.min_w, min(self.max_w, w))
            h = max(self.min_h, min(self.max_h, h))
            if "w" in z:
                x = self._gx + self._sw - w
            if "n" in z:
                y = self._gy + self._sh - h
            self.win.geometry(f"{int(w)}x{int(h)}+{int(x)}+{int(y)}")
        except tk.TclError:
            self.active = False

    def _release(self, _e):
        if not self.active:
            return
        self.active = False
        if self.on_end is not None:
            try:
                self.on_end(self.win.winfo_width(), self.win.winfo_height())
            except tk.TclError:
                pass


def add_note_strips(win, resizer, bg):
    """창 가장자리에 크기 조절용 히트 프레임 8개를 얹는다 (배경색과 같아 안 보임).
    만든 프레임 목록을 반환한다 — 메모 색이 바뀌면 배경색을 다시 칠할 수 있다."""
    e = EDGE
    strips = []

    def strip(zone, **pl):
        f = tk.Frame(win, bg=bg, cursor=CURSORS[zone])
        f.place(**pl)
        f.bind("<Button-1>", lambda ev, z=zone: resizer.start(z, ev))
        strips.append(f)
        return f

    strip("n", relx=0, rely=0, relwidth=1, height=e)
    strip("s", relx=0, rely=1, relwidth=1, height=e, y=-e)
    strip("w", relx=0, rely=0, relheight=1, width=e)
    strip("e", relx=1, rely=0, relheight=1, width=e, x=-e)
    strip("nw", relx=0, rely=0, width=e, height=e)
    strip("ne", relx=1, rely=0, width=e, height=e, x=-e)
    strip("sw", relx=0, rely=1, width=e, height=e, y=-e)
    strip("se", relx=1, rely=1, width=e, height=e, x=-e, y=-e)
    return strips
