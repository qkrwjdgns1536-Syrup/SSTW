# -*- coding: utf-8 -*-
"""D-Day 위젯 — 방학/개학 등 남은 날짜 카운트다운 관리 (교사용).

- DDayStore: ddays.json 원자적 저장(tmp+rename) + .bak 백업 + 손상 시 복구
  (memo.py 의 NotesStore 와 동일한 안전 패턴)
- DdayWindow: 관리 창 — 항목 추가/삭제 즉시 자동 저장, 헤더 드래그 이동,
  우하단 grip 크기 조절 (resize.Resizer 사용, import 실패 시 폴백)
- days_until(date_str, now=None): 순수 함수 — 남은 일수 (오늘=0, 지나면 음수)
- 전력 절약: 주기적 after() 타이머 절대 없음 — 날짜는 표시 시점에만 계산
"""
import json
import os
import re
import tkinter as tk
import uuid
from datetime import date, datetime
import dialogs as messagebox   # [v2.12.20]

DATA_DIR = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")),
                        "SSTW")
DATA_PATH = os.path.join(DATA_DIR, "ddays.json")

WIN_BG = "#dcecf7"          # 하늘색 패밀리 — 메모(노랑)와 구분되는 위젯 느낌
LIST_BG = "#dcecf7"
HEADER_BG = "#c4dcee"
BORDER = "#a9c6dd"
ACCENT = "#2f6fa8"
TEXT = "#22374a"
MUTE = "#6b8299"
PAST = "#8fa6b8"
TODAY = "#d93025"
ROW_ALT = "#cfe4f2"
ENTRY_BG = "#eef6fc"
ON_ACCENT = "#ffffff"


# -- [색 조합] 동기화 (타이머·시간표·급식과 동시 — 사용자 요청) ----------------
_DEFAULT_COLORS = {k: globals()[k] for k in
                   ("WIN_BG", "LIST_BG", "HEADER_BG", "BORDER", "ACCENT",
                    "TEXT", "MUTE", "PAST", "TODAY", "ROW_ALT", "ENTRY_BG",
                    "ON_ACCENT")}
_COLOR_KEYS = tuple(_DEFAULT_COLORS)


def _hex2rgb(h):
    h = str(h).lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def _rgb2hex(rgb):
    return "#%02x%02x%02x" % tuple(max(0, min(255, int(v))) for v in rgb)


def _mix(a, b, t):
    ra, rb = _hex2rgb(a), _hex2rgb(b)
    return _rgb2hex(tuple(ra[i] + (rb[i] - ra[i]) * t for i in range(3)))


def _lum(h):
    r, g, b = _hex2rgb(h)
    return (0.299 * r + 0.587 * g + 0.114 * b) / 255.0


def apply_scheme_colors(scheme):
    """스킴(dict)에 맞춰 D-Day 전역 색을 덮어쓴다. 없으면 기본 복원."""
    global WIN_BG, LIST_BG, HEADER_BG, BORDER, ACCENT, TEXT, MUTE
    global PAST, TODAY, ROW_ALT, ENTRY_BG, ON_ACCENT
    s = scheme or {}
    bg = s.get("bg") or _DEFAULT_COLORS["WIN_BG"]
    fg = s.get("fg") or _DEFAULT_COLORS["TEXT"]
    accent = s.get("accent") or _DEFAULT_COLORS["ACCENT"]
    track = s.get("track") or _DEFAULT_COLORS["HEADER_BG"]
    muted = s.get("muted") or _DEFAULT_COLORS["MUTE"]
    dark = _lum(bg) < 0.5
    WIN_BG = LIST_BG = bg
    HEADER_BG = track
    BORDER = _mix(track, bg, 0.35)
    ACCENT = accent
    TEXT = fg
    MUTE = muted
    PAST = _mix(fg, bg, 0.5)
    TODAY = "#ff6b5e" if dark else "#d93025"
    ROW_ALT = _mix(bg, track, 0.5)
    ENTRY_BG = _mix(bg, "#ffffff", 0.10 if dark else 0.5)
    ON_ACCENT = s.get("on_accent") or "#ffffff"
    return {k: globals()[k] for k in _COLOR_KEYS}

FONT = ("Segoe UI", 10)
FONT_D = ("Segoe UI", 18, "bold")     # D-42 큰 글씨
FONT_TITLE = ("Segoe UI", 11, "bold")
FONT_HEAD = ("Segoe UI", 11, "bold")

MIN_W, MIN_H = 280, 230   # 가로 더 축소 (사용자 요청)
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


# ---------------------------------------------------------------------------
# 날짜 계산 (순수 함수)
# ---------------------------------------------------------------------------

def days_until(date_str, now=None):
    """"YYYY-MM-DD" 날짜까지 남은 일수를 int 로 반환한다.

    - 오늘이면 0, 지나면 음수
    - now 에 date 또는 datetime 을 주면 그 날짜 기준 (테스트 용이)
    - 잘못된 형식/존재하지 않는 날짜(예: 2023-02-29)는 ValueError
    """
    if not isinstance(date_str, str) or not _DATE_RE.match(date_str):
        raise ValueError(f"날짜는 YYYY-MM-DD 형식이어야 합니다: {date_str!r}")
    y, m, d = map(int, date_str.split("-"))
    target = date(y, m, d)            # 2023-02-29 등 → ValueError
    if now is None:
        today = date.today()
    elif isinstance(now, datetime):
        today = now.date()
    elif isinstance(now, date):
        today = now
    else:
        raise ValueError(f"now 는 date/datetime 이어야 합니다: {now!r}")
    return (target - today).days


def dday_text(days):
    """남은 일수를 표시 문자열로: 42→'D-42', 0→'D-Day', -3→'D+3'."""
    if days is None:
        return "—"
    if days > 0:
        return f"D-{days}"
    if days == 0:
        return "D-Day"
    return f"D+{-days}"


# ---------------------------------------------------------------------------
# 리사이저 폴백 (resize.py 를 못 쓰는 환경에서도 우하단 크기 조절이 되게)
# ---------------------------------------------------------------------------

class _FallbackResizer:
    """resize.Resizer 의 최소 구현 — 우하단(SE) 드래그만 지원."""

    def __init__(self, win, on_end=None, min_w=120, min_h=80, **_kw):
        self.win = win
        self.on_end = on_end
        self.min_w, self.min_h = min_w, min_h
        self.active = False
        self._sx = self._sy = self._sw = self._sh = 0
        win.bind_all("<B1-Motion>", self._motion, add="+")
        win.bind_all("<ButtonRelease-1>", self._release, add="+")

    def start(self, _zone, event):
        self._sx, self._sy = event.x_root, event.y_root
        self._sw, self._sh = self.win.winfo_width(), self.win.winfo_height()
        self.active = True

    def _motion(self, e):
        if not self.active:
            return
        try:
            w = max(self.min_w, self._sw + e.x_root - self._sx)
            h = max(self.min_h, self._sh + e.y_root - self._sy)
            self.win.geometry(f"{int(w)}x{int(h)}")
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


def _fallback_strips(_win, _resizer, _bg):
    return []


try:
    from resize import Resizer, add_note_strips   # noqa: F401  (앱 패키지 내)
except Exception:                                  # 단독 실행/폴백
    Resizer = _FallbackResizer
    add_note_strips = _fallback_strips


# ---------------------------------------------------------------------------
# D-Day 저장소 (ddays.json)
# ---------------------------------------------------------------------------

class DDayStore:
    """항목: {"id": str, "title": str, "date": "YYYY-MM-DD", "color": str?}
    리스트 순서를 그대로 보존한다."""

    def __init__(self, path=None):
        self.path = path or DATA_PATH
        self.items = []
        self._load()

    def _load(self):
        data = None
        for path in (self.path, self.path + ".bak"):
            try:
                with open(path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                break
            except FileNotFoundError:
                continue
            except Exception:
                # [v2.12] 깨진 파일은 보관 (다음 저장이 덮어써 D-Day 가 사라지는 일 방지)
                try:
                    import shutil
                    import time as _t
                    shutil.copy2(path, path + ".broken-" + _t.strftime("%Y%m%d-%H%M%S"))
                except Exception:
                    pass
                continue
        self.items = [it for it in (data or {}).get("ddays", [])
                      if isinstance(it, dict) and it.get("id")]
        # 불러오기에 성공하면 백업본을 남겨 둔다 (파일 손상에 대비)
        if data is not None:
            try:
                os.makedirs(os.path.dirname(self.path), exist_ok=True)
                with open(self.path + ".bak", "w", encoding="utf-8") as f:
                    json.dump(data, f, ensure_ascii=False, indent=2)
            except Exception:
                pass

    def save(self):
        """원자적 저장 — 저장 도중 전원이 나가도 파일이 깨지지 않는다.
        같은 내용을 .bak 에도 남겨 둬서 파일이 깨져도 복구할 수 있다."""
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            payload = json.dumps({"ddays": self.items},
                                 ensure_ascii=False, indent=2)
            for target in (self.path, self.path + ".bak"):
                tmp = target + ".tmp"
                with open(tmp, "w", encoding="utf-8") as f:
                    f.write(payload)
                    f.flush()
                    os.fsync(f.fileno())
                os.replace(tmp, target)
        except Exception:
            pass

    def add(self, title, date_str, color=None):
        item = {"id": uuid.uuid4().hex[:12], "title": title, "date": date_str}
        if color:
            item["color"] = color
        self.items.append(item)       # 순서 보존: 뒤에 추가
        self.save()
        return item

    def get(self, item_id):
        return next((it for it in self.items if it.get("id") == item_id), None)

    def remove(self, item_id):
        self.items = [it for it in self.items if it.get("id") != item_id]
        self.save()


# ---------------------------------------------------------------------------
# D-Day 관리 창
# ---------------------------------------------------------------------------

def _placeholder(entry, text, color):
    """Entry 자리표시자 — 포커스 전까지 회색 안내문 (입력 방해 없음)."""
    def _show():
        if not entry.get():
            entry.insert(0, text)
            entry.config(fg=color)
            entry._ph = True
    def _hide(_e=None):
        if getattr(entry, "_ph", False):
            entry._ph = False
            entry.delete(0, tk.END)
            entry.config(fg=TEXT)
    entry._ph = False
    entry._ph_text = text
    entry.bind("<FocusIn>", _hide)
    entry.bind("<FocusOut>", lambda e: _show())
    _show()


def _hide_placeholder(entry):
    if getattr(entry, "_ph", False):
        entry._ph = False
        entry.delete(0, tk.END)
        entry.config(fg=TEXT)


def _get_text(entry):
    """실제 입력값만 돌려준다 — placeholder 문구가 남아 있으면 빈 값으로."""
    t = entry.get()
    if t == getattr(entry, "_ph_text", None):
        return ""
    return t



class CalendarFrame(tk.Frame):
    """한 달 달력 — 날짜 클릭 선택, 공휴일/휴업일 빨강, 년·월 클릭 변경.

    공휴일은 학교 정보가 설정돼 있으면 NEIS 학교일정에서 읽어온다
    (월 단위 조회 — 전력 절약). 바깥에 테두리를 두른다.
    """

    def __init__(self, master, on_pick, bg, fg, accent, mute, font=("Segoe UI", 9),
                 widget_ref=None):
        super().__init__(master, bg=mute, padx=2, pady=2)   # 테두리(2px)
        self._widget_ref = widget_ref   # [v2.12] 첫 달 휴업일도 표시되도록 그리기 전에 연결
        self.on_pick = on_pick
        self.bg, self.fg, self.accent, self.mute = bg, fg, accent, mute
        self.font = font
        today = date.today()
        self.year, self.month = today.year, today.month
        self.holidays = {}
        inner = tk.Frame(self, bg=bg)
        inner.pack(fill="x")
        top = tk.Frame(inner, bg=bg)
        top.pack(fill="x", pady=(4, 0))
        b1 = tk.Label(top, text="◀", bg=bg, fg=fg, font=("Segoe UI", 10, "bold"),
                      cursor="hand2", padx=6)
        b1.pack(side="left")
        b1.bind("<Button-1>", lambda e: self._shift(-1))
        b2 = tk.Label(top, text="▶", bg=bg, fg=fg, font=("Segoe UI", 10, "bold"),
                      cursor="hand2", padx=6)
        b2.pack(side="right")
        b2.bind("<Button-1>", lambda e: self._shift(1))
        # 년 / 월 — 클릭하면 바로 변경
        mid = tk.Frame(top, bg=bg)
        mid.pack(side="left", expand=True)
        self.year_lbl = tk.Label(mid, text="", bg=bg, fg=fg, cursor="hand2",
                                 font=("Segoe UI", 10, "bold"))
        self.year_lbl.pack(side="left")
        self.month_lbl = tk.Label(mid, text="", bg=bg, fg=self.accent, cursor="hand2",
                                  font=("Segoe UI", 10, "bold"))
        self.month_lbl.pack(side="left")
        self.year_lbl.bind("<Button-1>", lambda e: self._edit_ym("y"))
        self.month_lbl.bind("<Button-1>", lambda e: self._edit_ym("m"))
        self.gridf = tk.Frame(inner, bg=bg)
        self.gridf.pack(padx=4, pady=4)
        self._rebuild()

    def _edit_ym(self, which):
        """년(또는 월) 클릭 → 작은 팝업에서 숫자를 바꾼다."""
        pop = tk.Toplevel(self)
        pop.overrideredirect(True)
        pop.configure(bg=self.accent, padx=2, pady=2)
        f = tk.Frame(pop, bg=self.bg)
        f.pack(padx=8, pady=6)
        tk.Label(f, text="년" if which == "y" else "월", bg=self.bg, fg=self.fg,
                 font=("Segoe UI", 9)).pack(side="left")
        v = tk.StringVar(value=str(self.year if which == "y" else self.month))
        sp = tk.Spinbox(f, from_=(1900 if which == "y" else 1),
                        to=(2100 if which == "y" else 12),
                        textvariable=v, width=6, font=("Segoe UI", 10))
        sp.pack(side="left", padx=4)

        def ok(_e=None):
            try:
                val = int(sp.get())
            except ValueError:
                val = None
            if val is not None:
                if which == "y":
                    self.year = max(1900, min(2100, val))
                else:
                    self.month = max(1, min(12, val))
            pop.destroy()
            self._rebuild()
        tk.Button(f, text="확인", command=ok, font=("Segoe UI", 9),
                  bg=self.accent, fg="white", bd=0, padx=8).pack(side="left")
        sp.bind("<Return>", ok)
        try:
            pop.geometry(f"+{self.winfo_rootx() + 60}+{self.winfo_rooty() + 24}")
            sp.focus_force()
            sp.select_range(0, tk.END)
        except Exception:
            pass

    def _shift(self, delta):
        m = self.month + delta
        y = self.year
        if m < 1:
            y, m = y - 1, 12
        elif m > 12:
            y, m = y + 1, 1
        self.year, self.month = y, m
        self._rebuild()

    _HOL_CACHE = {}     # (org, code, yyyymm) → {ymd: 일정명} — 실행 중에만 기억

    def _load_holidays(self):
        """[v2.12] 학사일정은 백그라운드에서 — 예전엔 달을 넘길 때마다 화면 스레드에서
        NEIS 를 기다려 학교망에서 달력이 수십 초씩 멈췄다. 받기 전엔 일요일만 빨강."""
        try:
            widget = getattr(self, "_widget_ref", None)
            n = dict((widget.cfg.get("neis") or {}) if widget is not None else {})
        except Exception:
            n = {}
        yyyymm = f"{self.year:04d}{self.month:02d}"
        if not (n.get("org") and n.get("code")):
            self.holidays = {}
            return
        key = (n.get("org"), n.get("code"), yyyymm)
        if key in self._HOL_CACHE:
            self.holidays = self._HOL_CACHE[key]
            return
        self.holidays = {}
        if getattr(self, "_hol_busy", None) == key:
            return
        self._hol_busy = key

        def _work():
            try:
                import neis
                got = neis.holidays_month(n, yyyymm)
            except Exception:
                got = {}

            def _done():
                self._hol_busy = None
                self._HOL_CACHE[key] = got
                try:
                    if self.winfo_exists() and f"{self.year:04d}{self.month:02d}" == yyyymm and got:
                        self.holidays = got
                        self._draw_grid()
                except Exception:
                    pass
            try:
                self.after(0, _done)
            except Exception:
                pass
        import threading
        threading.Thread(target=_work, daemon=True).start()

    def _rebuild(self):
        self.year_lbl.config(text=f"{self.year}년")
        self.month_lbl.config(text=f" {self.month}월")
        self._load_holidays()
        self._draw_grid()

    def _draw_grid(self):
        for c in self.gridf.winfo_children():
            c.destroy()
        for d, lbl in enumerate(("일", "월", "화", "수", "목", "금", "토")):
            tk.Label(self.gridf, text=lbl, bg=self.bg, fg=self.mute,
                     font=("Segoe UI", 8, "bold"), width=4).grid(row=0, column=d)
        import calendar as _cal
        cal = _cal.Calendar(firstweekday=6)     # 일요일 시작
        for r, week in enumerate(cal.monthdayscalendar(self.year, self.month), start=1):
            for ccol, day in enumerate(week):
                if not day:
                    tk.Label(self.gridf, text="", bg=self.bg, width=4).grid(row=r, column=ccol)
                    continue
                ymd = f"{self.year:04d}{self.month:02d}{day:02d}"
                dow = ccol                          # 0=일
                ev = self.holidays.get(ymd, "")
                hol = (dow == 0 or "휴업" in ev or "공휴" in ev or "명절" in ev
                       or "설날" in ev or "추석" in ev or "성탄" in ev)
                col = ("#d93025" if hol else self.fg)
                txt = str(day) + ("·" if ev else "")
                cell = tk.Label(self.gridf, text=txt, bg=self.bg, fg=col,
                                font=self.font, width=4, cursor="hand2")
                cell.grid(row=r, column=ccol)
                cell.bind("<Button-1>", lambda e, y=self.year, m=self.month, dd=day:
                          self.on_pick(f"{y:04d}-{m:02d}-{dd:02d}"))



def _work_area(x, y, sw, sh):
    """(x, y) 가 속한 모니터의 작업 영역 (left, top, right, bottom) — 실패 시 주 화면."""
    try:
        import ctypes
        from ctypes import wintypes

        class _MI(ctypes.Structure):
            _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
                        ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]
        u = ctypes.windll.user32
        hmon = u.MonitorFromPoint(wintypes.POINT(int(x), int(y)), 2)
        mi = _MI()
        mi.cbSize = ctypes.sizeof(_MI)
        if hmon and u.GetMonitorInfoW(hmon, ctypes.byref(mi)):
            r = mi.rcWork
            return r.left, r.top, r.right, r.bottom
    except Exception:
        pass
    return 0, 0, sw, sh


class DdayWindow(tk.Toplevel):
    """제목 "D-Day" 의 관리 창.

    - 상단: 제목 입력 + 날짜 입력(자동 하이픈) + 추가 버튼
    - 목록: D-N 큰 글씨 + 제목 + 날짜 + 삭제(✕, 확인)
    - 헤더 드래그로 이동, 우하단 grip 로 크기 조절
    - 닫기 = 저장 후 진짜 닫기 (숨김 아님)
    """

    def __init__(self, master=None, store=None, confirm=None, widget_ref=None):
        super().__init__(master)
        self.widget_ref = widget_ref
        self.store = store if store is not None else DDayStore()
        # 삭제 확인 콜백 — 기본은 yes/no 확인창 (테스트에서 주입 가능)
        self._confirm = confirm if confirm is not None else messagebox.askyesno
        self._rows = []               # (item_id, dday_label) — 날짜 갱신용
        # [색 조합] 적용 — 타이머·시간표·급식과 동기화 (사용자 요청)
        self._colors = apply_scheme_colors(getattr(self.widget_ref, "scheme", None))

        # 메모처럼: OS 타이틀바 없는 떠 있는 위젯
        self.overrideredirect(True)
        self.configure(bg=WIN_BG, highlightbackground=BORDER,
                       highlightthickness=1)
        self.pinned = True
        try:
            self.attributes("-topmost", True)
        except Exception:
            pass
        # 타이머 기준으로 배치 (사용자 요청: 주모니터가 아닌 타이머 기준)
        W, H = 440, 360
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        try:
            px, py = self.master.winfo_x(), self.master.winfo_y()
            pw, ph = self.master.winfo_width(), self.master.winfo_height()
            x, y = px, py + ph + 8
            # [v2.12.7] D-Day 창(440)은 타이머(336)보다 넓다 — 타이머가 화면 오른쪽에 있으면
            # 오른쪽 끝을 타이머에 맞춘다 (예전엔 화면 밖으로 나가 ✕ 가 안 보였다 — 사용자 요청)
            mx0, _my0, mx1, _my1 = _work_area(px + pw // 2, py + ph // 2, sw, sh)
            if x + W > mx1 - 8:
                x = px + pw - W
            x = max(mx0 + 8, x)
        except Exception:
            x, y = max(8, sw - W - 60), max(8, sh // 2 - 220)
        # 위치 기억 — 사용자가 옮긴 곳에서 다시 열림 (시간표·급식과 동일, 사용자 요청)
        try:
            saved = ((self.widget_ref.cfg.get("win_pos") or {}).get("dday") or [])
            if len(saved) == 2:
                # [v2.12.20] 타이머와 같은 모니터에 저장된 위치일 때만 (사용자 요청)
                from resize import same_monitor
                m = self.master
                if same_monitor((int(saved[0]), int(saved[1]), W, H),
                                (m.winfo_x(), m.winfo_y(), m.winfo_width(), m.winfo_height()),
                                sw, sh):
                    x, y = int(saved[0]), int(saved[1])
        except Exception:
            pass
        # 어떤 경우에도 창 전체가 그 모니터 안에 보이게 (저장된 위치가 화면 밖이어도)
        try:
            from resize import clamp_to_screen
            x, y = clamp_to_screen(x, y, W, H, sw, sh)
        except Exception:
            x, y = max(0, min(x, sw - W)), max(0, min(y, sh - H))
        self._last_xy = None
        self._save_job = None
        self.geometry(f"{W}x{H}+{x}+{y}")
        self.bind("<Configure>", self._on_move)
        self.minsize(MIN_W, MIN_H)

        # -- 헤더 (📌 고정 / 드래그 이동 / ✕ 닫기) -------------------------
        self.header = tk.Frame(self, bg=HEADER_BG, height=34)
        self.header.pack(fill="x")
        self.header.pack_propagate(False)
        self.pin_lbl = tk.Label(self.header, text="📌", bg=HEADER_BG, fg=TEXT,
                                font=("Segoe UI", 12), cursor="hand2", padx=4)
        self.pin_lbl.pack(side="left", fill="y")
        self.pin_lbl.bind("<Button-1>", self._toggle_pin)
        head_lbl = tk.Label(self.header, text="D-Day", bg=HEADER_BG,
                            fg=TEXT, font=FONT_HEAD, padx=4)
        head_lbl.pack(side="left", fill="y")
        x_lbl = tk.Label(self.header, text="✕", bg=HEADER_BG, fg=MUTE,
                         font=("Segoe UI", 12), cursor="hand2", padx=10)
        x_lbl.pack(side="right", fill="y")
        x_lbl.bind("<Button-1>", lambda e: self.destroy())
        for w in (self.header, head_lbl):
            w.bind("<Button-1>", self._drag_start)
            w.bind("<B1-Motion>", self._drag_move)

        # -- 입력 행: 제목 + 날짜 + 추가 ---------------------------------
        top = tk.Frame(self, bg=WIN_BG, padx=8, pady=6)
        top.pack(fill="x")
        self.ent_title = tk.Entry(top, font=FONT,
                                  bg=ENTRY_BG, fg=TEXT,
                                  insertbackground=TEXT,
                                  relief="solid", bd=1,
                                  highlightthickness=1,
                                  highlightbackground=BORDER)
        self.ent_title.pack(side="left", fill="x", expand=True, padx=(2, 6),
                            ipady=4)
        _placeholder(self.ent_title, "이름 (예: 겨울방학식)", MUTE)
        self.ent_date = tk.Entry(top, font=FONT, width=11,
                                 bg=ENTRY_BG, fg=TEXT, insertbackground=TEXT,
                                 relief="solid", bd=1,
                                 highlightthickness=1,
                                 highlightbackground=BORDER)
        self.ent_date.pack(side="left", padx=(0, 6), ipady=4)
        _placeholder(self.ent_date, "2027-01-07", MUTE)
        self.ent_date.bind("<KeyRelease>", self._auto_hyphen)
        self.cal_btn = tk.Button(top, text="📅", font=FONT, bd=0, relief="flat",
                                 bg=ACCENT, fg=ON_ACCENT, padx=8,
                                 command=self.toggle_calendar)
        self.cal_btn.pack(side="left", padx=(0, 4))
        btn_add = tk.Button(top, text="추가", font=FONT, command=self.add_from_input,
                            relief="flat", bg=ACCENT, fg=ON_ACCENT,
                            activebackground=_mix(ACCENT, "#000000", 0.3),
                            activeforeground=ON_ACCENT,
                            padx=10)
        btn_add.pack(side="left")
        try:
            import ime_fix
            ime_fix.install(self.ent_title, ENTRY_BG, TEXT, FONT)
        except Exception:
            pass
        self.ent_title.bind("<Return>", lambda e: self.add_from_input())
        self.ent_date.bind("<Return>", lambda e: self.add_from_input())

        # 상태 메시지 (입력 오류 안내 — 모달 없이)
        self.status = tk.Label(self, text="", bg=WIN_BG, fg=TODAY,
                               font=("Segoe UI", 9), anchor="w", padx=10)
        self.status.pack(fill="x")

        # -- 달력 (토글) --------------------------------------------------
        self.cal = None

        # -- 목록 (스크롤) ------------------------------------------------
        body = tk.Frame(self, bg=LIST_BG)
        body.pack(fill="both", expand=True)
        self.canvas = tk.Canvas(body, bg=LIST_BG, highlightthickness=0)
        self.vsb = tk.Scrollbar(body, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=self.vsb.set)
        self.canvas.pack(side="left", fill="both", expand=True)
        self._sb_shown = False   # 스크롤바는 내용이 넘칠 때만 (메모와 동일 정책)
        self.listframe = tk.Frame(self.canvas, bg=LIST_BG)
        self._listwin = self.canvas.create_window((0, 0), window=self.listframe,
                                                  anchor="nw")
        self.listframe.bind("<Configure>", self._on_list_cfg)
        self.canvas.bind(
            "<Configure>",
            lambda e: self.canvas.itemconfigure(self._listwin, width=e.width))
        self.bind("<MouseWheel>", self._on_wheel)

        # -- 우하단 grip (크기 조절) -------------------------------------
        self.grip = tk.Label(self, text="◢", bg=WIN_BG, fg=MUTE,
                             font=("Segoe UI", 8), cursor="size_nw_se")
        self.grip.place(relx=1.0, rely=1.0, anchor="se")
        self.grip.bind("<Button-1>", lambda e: self._resizer.start("se", e))
        self._resizer = Resizer(self, min_w=MIN_W, min_h=MIN_H)
        self._strips = add_note_strips(self, self._resizer, WIN_BG)
        self.grip.lift()

        # -- 닫기 = 저장 후 진짜 닫기 ------------------------------------
        self.protocol("WM_DELETE_WINDOW", self._on_close)

        self.rebuild()

    # -- [색 조합] 동기화 (타이머·시간표·급식과 동시 — 사용자 요청) ----------
    def _remap_colors(self, mapping):
        """위젯 트리의 옛 색값을 새 색값으로 바꾼다."""
        attrs = ("bg", "fg", "activebackground", "activeforeground",
                 "insertbackground", "highlightbackground", "selectbackground",
                 "selectforeground", "troughcolor")

        def walk(w):
            for a in attrs:
                try:
                    cur = str(w.cget(a))
                except Exception:
                    continue
                if cur in mapping:
                    try:
                        w.configure(**{a: mapping[cur]})
                    except Exception:
                        pass
            for ch in w.winfo_children():
                walk(ch)
        walk(self)

    def refresh(self):
        """[색 조합] 변경 즉시 반영 + 목록 갱신 (apply_scheme 에서 호출)."""
        old = getattr(self, "_colors", None) or {}
        new = apply_scheme_colors(getattr(self.widget_ref, "scheme", None))
        mapping = {old[k]: new[k] for k in new
                   if old.get(k) and old[k] != new[k]}
        if mapping:
            self._remap_colors(mapping)
            try:
                self.configure(bg=new["WIN_BG"],
                               highlightbackground=new["BORDER"])
            except Exception:
                pass
        self._colors = new
        try:
            self.refresh_days()
        except Exception:
            pass

    # -- 위치 기억 (시간표·급식과 동일 — 사용자 요청) ------------------------
    def _on_move(self, e):
        if e.widget is not self:
            return
        xy = (self.winfo_x(), self.winfo_y())
        if xy == getattr(self, "_last_xy", None):
            return
        self._last_xy = xy
        try:
            self.widget_ref.cfg.setdefault("win_pos", {})["dday"] = [xy[0], xy[1]]
            if self._save_job:
                try:
                    self.after_cancel(self._save_job)
                except Exception:
                    pass
            self._save_job = self.after(600, self._save_pos)
        except Exception:
            pass

    def _save_pos(self):
        try:
            from schedule_timer import save_config
            save_config(self.widget_ref.cfg)
        except Exception:
            pass

    def toggle_calendar(self):
        """달력을 열어 날짜를 클릭으로 선택한다."""
        if self.cal is not None and self.cal.winfo_exists():
            self.cal.destroy()
            self.cal = None
            self.geometry(f"{self.winfo_width()}x{getattr(self, '_h_keep', 360)}")
            return
        self._h_keep = max(self.winfo_height(), 230)
        c = CalendarFrame(self, on_pick=self._pick_date,
                          bg=WIN_BG, fg=TEXT, accent=ACCENT, mute=MUTE,
                          widget_ref=getattr(self, "widget_ref", None))
        c.pack(fill="x", before=self.status)
        self.cal = c
        self.geometry("")   # 내용에 맞게 자동 높이

    def _pick_date(self, ymd):
        _hide_placeholder(self.ent_date)
        self.ent_date.delete(0, tk.END)
        self.ent_date.insert(0, ymd)
        if self.cal is not None:
            self.cal.destroy()
            self.cal = None
            self.geometry(f"{self.winfo_width()}x{getattr(self, '_h_keep', 360)}")
        self.ent_date.focus_set()


    # -- 날짜 입력 자동 하이픈 ("20270107" → "2027-01-07") ----------------
    def _auto_hyphen(self, _event=None):
        raw = _get_text(self.ent_date)
        digits = "".join(c for c in raw if c.isdigit())[:8]
        out = digits[:4]
        if len(digits) > 4:
            out += "-" + digits[4:6]
        if len(digits) > 6:
            out += "-" + digits[6:8]
        if out != raw:
            self.ent_date.delete(0, tk.END)
            self.ent_date.insert(0, out)

    def _norm_date(self):
        """입력값을 YYYY-MM-DD 로 정규화. 못 만들면 None."""
        self._auto_hyphen()
        s = self.ent_date.get().strip()
        return s if _DATE_RE.match(s) else None

    # -- 추가 / 삭제 (즉시 자동 저장) ------------------------------------
    def add_from_input(self):
        title = _get_text(self.ent_title).strip()
        date_str = self._norm_date()
        if not title:
            self._set_status("제목을 입력하세요")
            return None
        if not date_str:
            self._set_status("날짜는 2027-01-07 형식으로 입력하세요")
            return None
        try:
            y, m, d = map(int, date_str.split("-"))
            date(y, m, d)
        except ValueError:
            self._set_status("존재하지 않는 날짜입니다")
            return None
        item = self.store.add(title, date_str)   # 저장 즉시 반영
        self.ent_title.delete(0, tk.END)
        self.ent_date.delete(0, tk.END)
        self._set_status("")
        self.rebuild()
        self.ent_title.focus_set()
        return item

    def delete_item(self, item_id):
        item = self.store.get(item_id)
        if item is None:
            return False
        if not self._confirm("삭제 확인", f"'{item.get('title', '')}' 항목을 삭제할까요?"):
            return False
        self.store.remove(item_id)               # 저장 즉시 반영
        self.rebuild()
        return True

    def _set_status(self, text):
        self.status.configure(text=text)

    def _on_list_cfg(self, _e=None):
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))
        self._sync_scrollbar()

    def _sync_scrollbar(self):
        """내용이 캔버스를 넘칠 때만 스크롤바를 보인다 (메모와 동일).
        이벤트 시점에만 호출 — 주기 타이머 없음(가벼운 앱 최우선)."""
        try:
            if not self.canvas.winfo_exists():
                return
            bbox = self.canvas.bbox("all")
            need = bool(bbox) and bbox[3] > self.canvas.winfo_height() + 2
            if need == self._sb_shown:
                return
            self._sb_shown = need
            if need:
                self.vsb.pack(side="right", fill="y", before=self.canvas)
            else:
                self.vsb.pack_forget()
        except tk.TclError:
            pass

    # -- 목록 표시 --------------------------------------------------------
    def rebuild(self):
        for child in self.listframe.winfo_children():
            child.destroy()
        self._rows = []
        if not self.store.items:
            tk.Label(self.listframe, text="추가 버튼으로 D-Day 를 등록하세요",
                     bg=LIST_BG, fg=MUTE, font=FONT, pady=20).pack(fill="x")
            return
        for i, item in enumerate(self.store.items):
            self._make_row(i, item)

    def _make_row(self, i, item):
        bg = ROW_ALT if i % 2 else LIST_BG
        row = tk.Frame(self.listframe, bg=bg, pady=6, padx=8)
        row.pack(fill="x")

        days = self._days_of(item)
        dtext = dday_text(days)
        dfill = TODAY if days == 0 else (PAST if (days is not None and days < 0) else ACCENT)
        d_lbl = tk.Label(row, text=dtext, bg=bg, fg=dfill, font=FONT_D,
                         width=7, anchor="w")
        d_lbl.pack(side="left")
        self._rows.append((item.get("id"), d_lbl, item.get("date")))

        # 색상 강조 (선택 항목)
        color = item.get("color")
        if color:
            tk.Frame(row, bg=color, width=4).pack(side="left", fill="y",
                                                  padx=(0, 6))

        mid = tk.Frame(row, bg=bg)
        mid.pack(side="left", fill="x", expand=True)
        tk.Label(mid, text=item.get("title", ""), bg=bg, fg=TEXT,
                 font=FONT_TITLE, anchor="w").pack(fill="x")
        tk.Label(mid, text=item.get("date", ""), bg=bg, fg=MUTE,
                 font=("Segoe UI", 9), anchor="w").pack(fill="x")

        x_lbl = tk.Label(row, text="✕", bg=bg, fg=MUTE,
                         font=("Segoe UI", 11), cursor="hand2", padx=6)
        x_lbl.pack(side="right")
        x_lbl.bind("<Button-1>",
                   lambda e, iid=item.get("id"): self.delete_item(iid))

    def _days_of(self, item):
        try:
            return days_until(item.get("date"))
        except ValueError:
            return None

    def refresh_days(self):
        """표시 시점에 남은 일수를 다시 계산한다 (주기 타이머 없음)."""
        for item_id, lbl, date_str in self._rows:
            try:
                days = days_until(date_str)
            except ValueError:
                days = None
            bg = lbl.cget("background")
            dfill = TODAY if days == 0 else (PAST if (days is not None and days < 0)
                                             else ACCENT)
            lbl.configure(text=dday_text(days), fg=dfill, bg=bg)

    # -- 이동 / 크기 조절 / 스크롤 ---------------------------------------
    def _toggle_pin(self, _e=None):
        self.pinned = not self.pinned
        try:
            self.attributes("-topmost", self.pinned)
        except Exception:
            pass
        self.pin_lbl.config(text="📌" if self.pinned else "📍")
        if self.pinned:
            self.lift()

    def _drag_start(self, e):
        self._dx = e.x_root - self.winfo_x()
        self._dy = e.y_root - self.winfo_y()

    def _drag_move(self, e):
        self.geometry(f"+{e.x_root - self._dx}+{e.y_root - self._dy}")

    def _on_wheel(self, e):
        self.canvas.yview_scroll(int(-e.delta / 120), "units")

    # -- 닫기: 숨김이 아니라 저장 후 진짜 닫기 ---------------------------
    def _on_close(self):
        self.store.save()
        self.destroy()
