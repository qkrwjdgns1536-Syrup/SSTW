# -*- coding: utf-8 -*-
"""시간표 타이머 위젯 - 데스크톱에 고정되는 시간표 카운트다운 위젯."""
import json
import os
import re
import sys
import tkinter as tk
import tkinter.font as tkfont
from datetime import datetime
from tkinter import ttk, messagebox, simpledialog

from collapse import CollapseCircle, CIRCLES
from memo import NoteManager

try:
    import winsound
except Exception:  # pragma: no cover - non-Windows
    winsound = None

APP_NAME = "시간표 타이머 위젯"
CONFIG_DIR = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "ScheduleTimerWidget")
CONFIG_PATH = os.path.join(CONFIG_DIR, "config.json")

DAYS_KR = ["월", "화", "수", "목", "금", "토", "일"]

# 색상 테마
KEY_COLOR = "#010203"       # 투명 처리용 키 컬러
C_BG = "#20222c"
C_BG_WARN = "#7a5f00"
C_BG_URGENT = "#7c1f2b"
C_TEXT = "#f2f4f8"
C_MUTED = "#a7adc0"
C_ACCENT = "#f5c542"
C_TIME = "#ffd166"       # 줄글 속 시각 강조색
C_TEXT_WARN = "#fff3d6"
C_TEXT_URGENT = "#ffd9dd"

WIDGET_W, WIDGET_H = 336, 182
TIME_RE = re.compile(r"^\s*(\d{1,2})[:.](\d{2})\s*$")

# ---------------------------------------------------------------------------
# 설정 / 시간표 데이터
# ---------------------------------------------------------------------------

def default_groups():
    """기본 요일별 시간표.

    - 화/목: 7교시까지 운영 + 16:30 퇴근
    - 월/수/금: 6교시까지만 운영 + 16:30 퇴근
    """
    base = [
        {"name": "조회시간", "start": "08:40", "end": "08:50"},
        {"name": "1교시", "start": "09:00", "end": "09:45"},
        {"name": "2교시", "start": "09:55", "end": "10:40"},
        {"name": "3교시", "start": "10:50", "end": "11:35"},
        {"name": "4교시", "start": "11:45", "end": "12:30"},
        {"name": "점심시간", "start": "12:30", "end": "13:35"},
        {"name": "5교시", "start": "13:35", "end": "14:20"},
        {"name": "6교시", "start": "14:30", "end": "15:15"},
    ]
    return [
        {"name": "화/목 시간표", "days": [1, 3],    # 화 · 목
         "blocks": [dict(b) for b in base] + [
             {"name": "7교시", "start": "15:25", "end": "16:10"},
             {"name": "퇴근", "start": "16:10", "end": "16:30"},
         ]},
        {"name": "월/수/금 시간표", "days": [0, 2, 4],  # 월 · 수 · 금
         "blocks": [dict(b) for b in base] + [
             {"name": "퇴근", "start": "15:15", "end": "16:30"},
         ]},
    ]


def default_config():
    return {
        "groups": default_groups(),
        "warn_minutes": 5,
        "sound": False,
        "opacity": 0.97,
        "layer": "top",
        "pos": None,
        "first_run": True,
    }


def load_config():
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            cfg = json.load(f)
    except Exception:
        cfg = default_config()
    d = default_config()
    for k, v in d.items():
        cfg.setdefault(k, v)
    # 구버전 단일 시간표 설정은 요일별 기본 시간표로 교체
    cfg.pop("blocks", None)
    cfg.pop("days", None)
    if not cfg.get("groups"):
        cfg["groups"] = default_groups()
    return cfg


def save_config(cfg):
    os.makedirs(CONFIG_DIR, exist_ok=True)
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)


def hm_to_min(s):
    m = TIME_RE.match(str(s))
    if not m:
        raise ValueError(f"잘못된 시각: {s}")
    h, mi = int(m.group(1)), int(m.group(2))
    if h > 23 or mi > 59:
        raise ValueError(f"잘못된 시각: {s}")
    return h * 60 + mi


def min_to_hm(v):
    v = int(v) % (24 * 60)
    return f"{v // 60:02d}:{v % 60:02d}"


def fmt_countdown(sec):
    sec = max(0, int(sec))
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    if h:
        return f"{h}:{m:02d}:{s:02d}"
    return f"{m:02d}:{s:02d}"


def sorted_blocks(blocks):
    out = []
    for b in blocks:
        s = hm_to_min(b["start"])
        e = hm_to_min(b["end"])
        if e <= s:
            raise ValueError(f"'{b['name']}' 종료 시각이 시작 시각보다 빠릅니다")
        out.append({"name": b["name"] or "일정", "start": s, "end": e})
    out.sort(key=lambda x: x["start"])
    for a, b in zip(out, out[1:]):
        if b["start"] < a["end"]:
            raise ValueError(f"'{a['name']}'과(와) '{b['name']}' 일정이 겹칩니다")
    return out


def group_for_today(groups, weekday):
    """오늘 요일이 속한 시간표 그룹 (앞쪽 그룹 우선)."""
    for g in groups:
        if weekday in g.get("days", []):
            return g
    return None


# ---------------------------------------------------------------------------
# 현재 상태 계산
# ---------------------------------------------------------------------------

def compute_status(blocks, now_min, now_sec, today_active=True):
    """now_min: 자정 기준 분, now_sec: 초. 상태 dict 반환."""
    sec_of_day = now_min * 60 + now_sec
    if not today_active:
        return {"state": "rest", "title": "휴식일",
                "countdown": None, "progress": None,
                "spans": [("오늘은 시간표가 없는 날이에요", "t")]}
    if not blocks:
        return {"state": "noschedule", "title": "시간표 없음",
                "countdown": None, "progress": None,
                "spans": [("설정에서 시간표를 입력해 주세요", "t")]}

    first, last = blocks[0], blocks[-1]

    # 현재 진행 중인 일정
    for b in blocks:
        if b["start"] * 60 <= sec_of_day < b["end"] * 60:
            remain = b["end"] * 60 - sec_of_day
            total = (b["end"] - b["start"]) * 60
            nxt = next((x for x in blocks if x["start"] >= b["end"]), None)
            if b["name"] == "퇴근":
                # 퇴근 블록: "지금 · 퇴근" 대신 퇴근까지 남은 시간을 보여줌
                spans = [("오늘 ", "t"), (min_to_hm(b["end"]), "time"), (" 퇴근", "t")]
                title = "퇴근까지"
            else:
                spans = [(min_to_hm(b["end"]), "time"), (" 종료", "t")]
                if nxt:
                    spans += [("  ·  다음: ", "t"), (nxt["name"], "t"), (" ", "t"),
                              (min_to_hm(nxt["start"]), "time")]
                title = f"지금 · {b['name']}"
            return {"state": "in", "title": title, "block": b,
                    "countdown": remain, "progress": 1 - remain / total, "spans": spans}

    # 일정 시작 전
    if sec_of_day < first["start"] * 60:
        remain = first["start"] * 60 - sec_of_day
        return {"state": "before", "title": f"{first['name']}까지",
                "countdown": remain, "progress": None,
                "spans": [("오늘 일정 ", "t"), (min_to_hm(first["start"]), "time"),
                          (" 시작  ·  ", "t"), (first["name"], "t")]}

    # 일정 종료 후
    if sec_of_day >= last["end"] * 60:
        return {"state": "after", "title": "오늘 일정 종료",
                "countdown": None, "progress": None,
                "spans": [("오늘 일정은 ", "t"), (min_to_hm(last["end"]), "time"),
                          ("에 끝났어요", "t")]}

    # 일정 사이 (쉬는 시간)
    prev = None
    for b in blocks:
        if b["end"] * 60 <= sec_of_day:
            prev = b
        elif b["start"] * 60 > sec_of_day:
            nxt = b
            break
    remain = nxt["start"] * 60 - sec_of_day
    gap = (nxt["start"] - prev["end"]) * 60 if prev else remain
    if nxt["name"] == "퇴근":
        spans = [("오늘 ", "t"), (min_to_hm(nxt["start"]), "time"), (" 퇴근", "t")]
    else:
        spans = [("다음: ", "t"), (nxt["name"], "t"), (" ", "t"),
                 (min_to_hm(nxt["start"]), "time"), (" 시작", "t")]
    return {"state": "gap", "title": "쉬는 시간",
            "countdown": remain, "progress": 1 - remain / max(1, gap),
            "spans": spans}


# ---------------------------------------------------------------------------
# 붙여넣기에서 시간표 파싱
# ---------------------------------------------------------------------------

def parse_pasted(text):
    """한 줄에 '이름 시작 종료' 또는 '시작-종료 이름' 형태를 인식."""
    blocks = []
    line_re = re.compile(
        r"(?:(오전|오후)\s*)?(\d{1,2})\s*[:.시]\s*(?:(\d{1,2})\s*분?)?\s*(?:~|-|–|—|부터)?\s*"
        r"(?:(오전|오후)\s*)?(\d{1,2})\s*[:.시]\s*(?:(\d{1,2})\s*분?)?"
    )

    def conv(ap, h, m):
        h, m = int(h), int(m or 0)
        if ap == "오후" and h < 12:
            h += 12
        if ap == "오전" and h == 12:
            h = 0
        return h * 60 + m

    for i, raw in enumerate(text.splitlines()):
        line = raw.strip()
        if not line:
            continue
        m = line_re.search(line)
        if not m:
            continue
        s = conv(m.group(1), m.group(2), m.group(3))
        e = conv(m.group(4), m.group(5), m.group(6))
        if e <= s:
            continue
        name = (line[:m.start()] + " " + line[m.end():]).strip(" \t-~·,|")
        if not name:
            name = f"{len(blocks) + 1}교시"
        blocks.append({"name": name, "start": min_to_hm(s), "end": min_to_hm(e)})
    return blocks


# ---------------------------------------------------------------------------
# 위젯 UI
# ---------------------------------------------------------------------------

class Widget:
    def __init__(self, root, cfg):
        self.root = root
        self.cfg = cfg
        root.overrideredirect(True)
        root.wm_attributes("-topmost", True)
        root.wm_attributes("-transparentcolor", KEY_COLOR)
        root.wm_attributes("-alpha", float(cfg.get("opacity", 0.97)))
        root.configure(bg=KEY_COLOR)

        self.canvas = tk.Canvas(root, width=WIDGET_W, height=WIDGET_H,
                                bg=KEY_COLOR, highlightthickness=0, bd=0)
        self.canvas.pack()

        r = 18
        self.rect = self._rounded_rect(1, 1, WIDGET_W - 2, WIDGET_H - 2, r, fill=C_BG, outline="#3a3e4d", width=1)

        self.title = self.canvas.create_text(20, 24, text="⏰ 시간표 타이머", anchor="w",
                                             fill=C_MUTED, font=("Segoe UI", 10, "bold"))
        self.state_text = self.canvas.create_text(20, 52, text="", anchor="w",
                                                  fill=C_TEXT, font=("Segoe UI", 13, "bold"))
        self.big = self.canvas.create_text(20, 98, text="--:--", anchor="w",
                                           fill=C_ACCENT, font=("Segoe UI", 38, "bold"))
        self.pbar_bg = self.canvas.create_rectangle(20, 132, WIDGET_W - 20, 138, fill="#3a3e4d", outline="")
        self.pbar = self.canvas.create_rectangle(20, 132, 20, 138, fill=C_ACCENT, outline="")
        self.line_font = tkfont.Font(family="Segoe UI", size=9)
        self._line_items = []
        self._line_cache = None

        self.buttons = {}
        self._btn("collapse", "○", self.toggle_collapse, WIDGET_W - 156)
        self._btn("memo", "📝", self.new_note, WIDGET_W - 124)
        self._btn("settings", "⚙", self.open_settings, WIDGET_W - 92)
        self._btn("full", "⛶", self.open_fullscreen, WIDGET_W - 60)
        self._btn("close", "✕", self.quit_app, WIDGET_W - 28)

        self.canvas.tag_bind(self.rect, "<Button-1>", self._drag_start)
        self.canvas.tag_bind(self.rect, "<B1-Motion>", self._drag_move)
        self.canvas.tag_bind(self.rect, "<ButtonRelease-1>", self._drag_end)
        for item in (self.title, self.state_text, self.big):
            self.canvas.tag_bind(item, "<Button-1>", self._drag_start)
            self.canvas.tag_bind(item, "<B1-Motion>", self._drag_move)
            self.canvas.tag_bind(item, "<ButtonRelease-1>", self._drag_end)
        self.canvas.tag_bind(self.rect, "<Button-3>", self._menu)

        # 상단바 더블클릭 -> 동그라미로 축소
        self.canvas.tag_bind(self.rect, "<Double-Button-1>", self._dbl)
        for item in (self.title, self.state_text, self.big):
            self.canvas.tag_bind(item, "<Double-Button-1>", self._dbl)

        self._restore_pos()

        self.fullscreen = None
        self.settings = None
        self._circle = None
        self._last_warn = False
        self._last_state_key = None

        # 포스트잇 메모 (자동 저장 · 시작 시 복원)
        self.notes = NoteManager(self.root, os.path.join(CONFIG_DIR, "notes.json"))
        self.notes.timer_state = lambda: self._circle is not None
        self.notes.show_timer = self.restore
        self.notes.restore()
        self.apply_layer()

    # -- 캔버스 유틸 -------------------------------------------------------
    def _rounded_rect(self, x1, y1, x2, y2, r, **kw):
        pts = [x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r,
               x2, y2 - r, x2, y2, x2 - r, y2, x1 + r, y2,
               x1, y2, x1, y2 - r, x1, y1 + r, x1, y1]
        return self.canvas.create_polygon(pts, smooth=True, **kw)

    def _btn(self, key, label, cmd, x):
        t = self.canvas.create_text(x, 24, text=label, fill=C_MUTED,
                                    font=("Segoe UI", 11), activefill=C_TEXT)
        self.canvas.tag_bind(t, "<Button-1>", lambda e, c=cmd: c())
        self.canvas.tag_bind(t, "<Enter>", lambda e, i=t: self.canvas.itemconfig(i, fill=C_TEXT))
        self.canvas.tag_bind(t, "<Leave>", lambda e, i=t: self.canvas.itemconfig(i, fill=C_MUTED))
        self.buttons[key] = t

    # -- 창 이동 -----------------------------------------------------------
    def _drag_start(self, e):
        self._dx, self._dy = e.x, e.y

    def _drag_move(self, e):
        x = e.x_root - self._dx
        y = e.y_root - self._dy
        self.root.geometry(f"+{x}+{y}")

    def _drag_end(self, e):
        self.cfg["pos"] = [e.x_root - self._dx, e.y_root - self._dy]
        save_config(self.cfg)

    def _restore_pos(self):
        pos = self.cfg.get("pos")
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        if pos and isinstance(pos, list) and len(pos) == 2:
            x, y = int(pos[0]), int(pos[1])
        else:
            x, y = sw - WIDGET_W - 40, 80
        x = max(0, min(x, sw - WIDGET_W))
        y = max(0, min(y, sh - WIDGET_H))
        self.root.geometry(f"{WIDGET_W}x{WIDGET_H}+{x}+{y}")

    # -- 우클릭 메뉴 -------------------------------------------------------
    def _menu(self, e):
        menu = tk.Menu(self.root, tearoff=0, bg="#2a2d38", fg=C_TEXT,
                       activebackground=C_ACCENT, activeforeground="#20222c",
                       bd=0, font=("Segoe UI", 10))
        menu.add_command(label="메모 추가", command=self.new_note)
        menu.add_command(label="닫은 메모 열기", command=self.notes.open_closed)
        menu.add_command(label="시간표 수정", command=self.open_settings)
        menu.add_command(label="전체 화면", command=self.open_fullscreen)
        menu.add_checkbutton(label="알림음",
                             command=self.toggle_sound,
                             variable=tk.BooleanVar(value=self.cfg.get("sound", False)))
        menu.add_separator()
        menu.add_command(label="종료", command=self.quit_app)
        menu.tk_popup(e.x_root, e.y_root)

    def toggle_sound(self):
        self.cfg["sound"] = not self.cfg.get("sound", False)
        save_config(self.cfg)

    # -- 창 열기 -----------------------------------------------------------
    def new_note(self):
        self.notes.new_note()

    # -- 동그라미로 축소 / 복원 -------------------------------------------
    def _dbl(self, e):
        if e.y <= 36:               # 상단바 영역만 더블클릭 반응
            self.toggle_collapse()

    def toggle_collapse(self):
        if self._circle is not None:
            self.restore()
        else:
            self.collapse()

    def collapse(self):
        self.root.withdraw()
        self._circle = CollapseCircle(self.root, "timer", self.restore)
        self.apply_layer()

    def restore(self):
        if self._circle is not None:
            self._circle.destroy()
            self._circle = None
        self.root.deiconify()
        self.root.lift()

    # -- 창 표시 방식 (항상 맨 위 / 항상 맨 아래) --------------------------
    def apply_layer(self):
        top = self.cfg.get("layer", "top") != "bottom"
        self.root.wm_attributes("-topmost", top)
        self.notes.apply_layer("top" if top else "bottom")
        for c in CIRCLES:
            try:
                c.wm_attributes("-topmost", top)
            except tk.TclError:
                pass

    def _lower_all(self):
        for win in [self.root] + list(self.notes.windows) + list(CIRCLES):
            try:
                win.lower()
            except tk.TclError:
                pass

    def open_settings(self):
        if self.settings is not None and self.settings.winfo_exists():
            self.settings.lift()
            self.settings.focus_force()
            return
        self.settings = SettingsWindow(self.root, self)

    def open_fullscreen(self):
        if self.fullscreen is not None and self.fullscreen.winfo_exists():
            return
        self.fullscreen = Fullscreen(self.root, self)

    def quit_app(self):
        self.root.destroy()

    # -- 업데이트 ---------------------------------------------------------
    def tick(self):
        now = datetime.now()
        group = group_for_today(self.cfg.get("groups", []), now.weekday())
        try:
            blocks = sorted_blocks(group["blocks"]) if group and group.get("blocks") else []
        except Exception:
            blocks = []
        st = compute_status(blocks, now.hour * 60 + now.minute, now.second, group is not None)

        # 색상 (정리 알림: 끝나기 N분 전 노랑, 1분 전 빨강)
        bg = C_BG
        warn = False
        urgent = False
        if st["state"] == "in" and st["countdown"] is not None:
            urgent = st["countdown"] <= 60
            warn = st["countdown"] <= int(self.cfg.get("warn_minutes", 5)) * 60
            if urgent:
                bg = C_BG_URGENT
            elif warn:
                bg = C_BG_WARN
        self.canvas.itemconfig(self.rect, fill=bg)

        # 알림음 (상태 전환 시 1회)
        if (warn or urgent) and not self._last_warn and self.cfg.get("sound"):
            self._beep(660, 160)
        self._last_warn = warn or urgent

        self.canvas.itemconfig(self.state_text, text=st["title"])
        self.canvas.itemconfig(self.big,
                               text=fmt_countdown(st["countdown"]) if st["countdown"] is not None else "--:--",
                               fill="#ffffff" if (warn or urgent) else C_ACCENT)
        mode = "urgent" if urgent else ("warn" if warn else "normal")
        cache_key = (tuple(st["spans"]), mode)
        if cache_key != self._line_cache:
            self._line_cache = cache_key
            self._render_line(st["spans"], mode)

        if st["progress"] is not None:
            p = max(0.0, min(1.0, st["progress"]))
            self.canvas.coords(self.pbar, 20, 132, 20 + (WIDGET_W - 40) * p, 138)
        else:
            self.canvas.coords(self.pbar, 20, 132, 20, 132)

        if self.fullscreen is not None and self.fullscreen.winfo_exists():
            self.fullscreen.update(st)

        # 항상 맨 아래 모드: 주기적으로 z-순서 맨 아래로 유지
        if self.cfg.get("layer", "top") == "bottom":
            self._lower_cnt = getattr(self, "_lower_cnt", 0) + 1
            if self._lower_cnt % 4 == 0:
                self._lower_all()

        self.root.after(250, self.tick)

    def _render_line(self, spans, mode):
        """줄글 + 시각 강조색으로 하단 줄 렌더링."""
        for i in self._line_items:
            self.canvas.delete(i)
        self._line_items = []
        time_col = "#ffffff" if mode != "normal" else C_TIME
        text_col = C_MUTED if mode == "normal" else (C_TEXT_WARN if mode == "warn" else C_TEXT_URGENT)
        x = 20
        for text, kind in spans:
            col = time_col if kind == "time" else text_col
            item = self.canvas.create_text(x, 156, text=text, anchor="w",
                                           fill=col, font=self.line_font)
            self._line_items.append(item)
            x += self.line_font.measure(text)

    def _beep(self, freq, ms):
        if winsound is None:
            return
        try:
            winsound.Beep(freq, ms)
        except Exception:
            pass


# ---------------------------------------------------------------------------
# 전체 화면 모드
# ---------------------------------------------------------------------------

class Fullscreen(tk.Toplevel):
    def __init__(self, parent, widget):
        super().__init__(parent)
        self.widget = widget
        self.overrideredirect(True)
        self.wm_attributes("-topmost", True)
        self.configure(bg="#12131a")
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        self.geometry(f"{sw}x{sh}+0+0")

        self.title_lbl = tk.Label(self, text="", fg=C_MUTED, bg="#12131a",
                                  font=("Segoe UI", 24, "bold"))
        self.title_lbl.pack(pady=(sh // 6, 10))
        self.big_lbl = tk.Label(self, text="--:--", fg=C_ACCENT, bg="#12131a",
                                font=("Segoe UI", 150, "bold"))
        self.big_lbl.pack()
        self.line_font = tkfont.Font(family="Segoe UI", size=18)
        self._line_items = []
        self._line_cache = None
        self.line_canvas = tk.Canvas(self, height=44, bg="#12131a", highlightthickness=0)
        self.line_canvas.pack(fill="x")
        hint = tk.Label(self, text="아무 곳이나 누르거나 Esc 를 누르면 닫혀요", fg="#565b6b",
                        bg="#12131a", font=("Segoe UI", 11))
        hint.pack(side="bottom", pady=30)

        self.bind("<Escape>", lambda e: self.destroy())
        self.bind("<Button-1>", lambda e: self.destroy())
        self.focus_force()

    def update(self, st):  # noqa: A003 - tk 시그니처와 충돌 피하기 위한 이름 유지
        self.title_lbl.config(text=st["title"])
        self.big_lbl.config(text=fmt_countdown(st["countdown"]) if st["countdown"] is not None else "--:--")
        bg, mode = "#12131a", "normal"
        if st["state"] == "in" and st["countdown"] is not None:
            if st["countdown"] <= 60:
                bg, mode = C_BG_URGENT, "urgent"
            elif st["countdown"] <= int(self.widget.cfg.get("warn_minutes", 5)) * 60:
                bg, mode = C_BG_WARN, "warn"
        self.configure(bg=bg)
        for w in (self.title_lbl, self.big_lbl, self.line_canvas):
            w.config(bg=bg)
        cache_key = (tuple(st["spans"]), mode)
        if cache_key != self._line_cache:
            self._line_cache = cache_key
            self._render_line(st["spans"], mode)

    def _render_line(self, spans, mode):
        for i in self._line_items:
            self.line_canvas.delete(i)
        self._line_items = []
        time_col = "#ffffff" if mode != "normal" else C_TIME
        text_col = C_MUTED if mode == "normal" else (C_TEXT_WARN if mode == "warn" else C_TEXT_URGENT)
        widths = [self.line_font.measure(t) for t, _ in spans]
        x = max(0, (self.winfo_screenwidth() - sum(widths)) / 2)
        for (text, kind), w in zip(spans, widths):
            self._line_items.append(
                self.line_canvas.create_text(x, 12, text=text, anchor="w",
                                             fill=time_col if kind == "time" else text_col,
                                             font=self.line_font))
            x += w


# ---------------------------------------------------------------------------
# 설정 창 (시간표 입력)
# ---------------------------------------------------------------------------

class SettingsWindow(tk.Toplevel):
    def __init__(self, parent, widget):
        super().__init__(parent)
        self.widget = widget
        self.title(f"{APP_NAME} 설정")
        self.configure(bg="#f4f5f8")
        self.wm_attributes("-topmost", True)
        self.geometry("620x720")
        self.resizable(False, False)
        try:
            self.iconbitmap(widget.root.wm_iconbitmap())  # 부모 아이콘 상속 시도
        except Exception:
            pass

        self.row_entries = []
        # 편집 중인 요일별 시간표 그룹 (저장 전까지는 사본만 다룸)
        self.groups = json.loads(json.dumps(self.widget.cfg.get("groups", [])))
        if not self.groups:
            self.groups = default_groups()
        self.group_idx = 0

        nb = ttk.Notebook(self)
        nb.pack(fill="both", expand=True, padx=10, pady=10)

        self.tab_table = ttk.Frame(nb)
        self.tab_gen = ttk.Frame(nb)
        self.tab_opts = ttk.Frame(nb)
        nb.add(self.tab_table, text="  시간표  ")
        nb.add(self.tab_gen, text="  하루 자동 생성  ")
        nb.add(self.tab_opts, text="  설정  ")

        self._build_table_tab()
        self._build_gen_tab()
        self._build_opts_tab()

        # 오늘 요일의 시간표를 먼저 보여줌
        tg = group_for_today(self.groups, datetime.now().weekday())
        self._load_group(self.groups.index(tg) if tg else 0)

        bar = tk.Frame(self, bg="#f4f5f8")
        bar.pack(fill="x", padx=10, pady=(0, 12))
        tk.Button(bar, text="저장", command=self.save, bg=C_ACCENT, fg="#20222c",
                  font=("Segoe UI", 10, "bold"), width=12, bd=0, padx=10, pady=6).pack(side="right")
        tk.Button(bar, text="취소", command=self.destroy,
                  font=("Segoe UI", 10), width=12, bd=0, padx=10, pady=6).pack(side="right", padx=6)

    # -- 시간표 탭 ---------------------------------------------------------
    def _build_table_tab(self):
        f = self.tab_table

        # -- 요일별 시간표 그룹 선택 --
        grow = tk.Frame(f)
        grow.pack(fill="x", padx=10, pady=(10, 2))
        tk.Label(grow, text="요일별 시간표", font=("Segoe UI", 10, "bold")).pack(side="left")
        self.group_combo = ttk.Combobox(grow, state="readonly", width=16, font=("Segoe UI", 10))
        self.group_combo.pack(side="left", padx=8)
        self.group_combo.bind("<<ComboboxSelected>>",
                              lambda e: self._load_group(self.group_combo.current()))
        tk.Button(grow, text="＋ 새 그룹", command=self.add_group, bd=0).pack(side="left", padx=2)
        tk.Button(grow, text="이름 바꾸기", command=self.rename_group, bd=0).pack(side="left", padx=2)
        tk.Button(grow, text="그룹 삭제", command=self.del_group, bd=0, fg="#b03a3a").pack(side="left", padx=2)
        self._refresh_combo()

        # -- 이 시간표가 쓰이는 요일 --
        drow = tk.Frame(f)
        drow.pack(fill="x", padx=10, pady=(6, 2))
        tk.Label(drow, text="사용 요일", font=("Segoe UI", 9, "bold")).pack(side="left")
        self.day_vars = []
        for i, d in enumerate(DAYS_KR):
            var = tk.BooleanVar(value=False)
            tk.Checkbutton(drow, text=d, variable=var,
                           command=lambda idx=i: self._toggle_day(idx)).pack(side="left")
            self.day_vars.append(var)
        tk.Label(drow, text="※ 같은 요일은 한 시간표에만 속해요", fg="#8a8f9e",
                 font=("Segoe UI", 8)).pack(side="right")

        head = tk.Frame(f)
        head.pack(fill="x", padx=10, pady=(10, 4))
        for label, w in (("이름", 22), ("시작", 8), ("종료", 8)):
            tk.Label(head, text=label, width=w, font=("Segoe UI", 9, "bold"),
                     anchor="w").pack(side="left", padx=4)

        self.rows_frame = tk.Frame(f)
        self.rows_frame.pack(fill="x", padx=10)

        btns = tk.Frame(f)
        btns.pack(fill="x", padx=10, pady=8)
        tk.Button(btns, text="＋ 일정 추가", command=self.add_row).pack(side="left")
        tk.Button(btns, text="📋 목록 붙여넣기", command=self.open_paste).pack(side="left", padx=8)
        tk.Label(btns, text="※ 교시 사이 쉬는 시간은 자동으로 계산돼요",
                 fg="#8a8f9e", font=("Segoe UI", 8)).pack(side="right")

        self.scroll = tk.Frame(f)
        self.scroll.pack(fill="both", expand=True)
        self._rebuild_rows()

    # -- 그룹 / 행 편집 도우미 ----------------------------------------------
    def _refresh_combo(self):
        self.group_combo["values"] = [g.get("name", "") for g in self.groups]
        self.group_combo.current(self.group_idx)

    def _collect_rows(self):
        rows = []
        for _, e_name, e_start, e_end in self.row_entries:
            name = e_name.get().strip()
            s = e_start.get().strip()
            e = e_end.get().strip()
            if not name and not s and not e:
                continue
            if not s and not e:
                continue
            rows.append({"name": name or "일정", "start": s, "end": e})
        return rows

    def _load_group(self, idx):
        if not self.groups:
            return
        if self.row_entries and 0 <= self.group_idx < len(self.groups):
            self.groups[self.group_idx]["blocks"] = self._collect_rows()
        self.group_idx = max(0, min(idx, len(self.groups) - 1))
        g = self.groups[self.group_idx]
        self._refresh_combo()
        for i, var in enumerate(self.day_vars):
            var.set(i in g.get("days", []))
        self._rebuild_rows()

    def _toggle_day(self, idx):
        on = self.day_vars[idx].get()
        for gi, g in enumerate(self.groups):
            days = set(g.get("days", []))
            if gi == self.group_idx:
                (days.add if on else days.discard)(idx)
            elif on:
                days.discard(idx)   # 요일은 한 그룹에만 속하게
            g["days"] = sorted(days)

    def add_group(self):
        src = self.groups[self.group_idx] if self.groups else {"blocks": [], "days": []}
        self.groups.append({"name": f"새 시간표 {len(self.groups) + 1}", "days": [],
                            "blocks": json.loads(json.dumps(src.get("blocks", [])))})
        self._load_group(len(self.groups) - 1)

    def rename_group(self):
        name = simpledialog.askstring("이름 바꾸기", "시간표 이름:",
                                      initialvalue=self.groups[self.group_idx].get("name", ""),
                                      parent=self)
        if name and name.strip():
            self.groups[self.group_idx]["name"] = name.strip()
            self._refresh_combo()

    def del_group(self):
        if len(self.groups) <= 1:
            messagebox.showerror("삭제 불가", "시간표 그룹은 최소 1개가 있어야 해요", parent=self)
            return
        g = self.groups[self.group_idx]
        if not messagebox.askyesno("그룹 삭제", f"'{g.get('name', '')}' 시간표를 삭제할까요?", parent=self):
            return
        self.groups.pop(self.group_idx)
        self._load_group(min(self.group_idx, len(self.groups) - 1))

    def _rebuild_rows(self):
        for child in self.rows_frame.winfo_children():
            child.destroy()
        self.row_entries = []
        for b in self.groups[self.group_idx]["blocks"]:
            self._make_row(b.get("name", ""), b.get("start", ""), b.get("end", ""))

    def _make_row(self, name, start, end):
        row = tk.Frame(self.rows_frame)
        row.pack(fill="x", pady=2)
        e_name = tk.Entry(row, width=24, font=("Segoe UI", 10))
        e_name.insert(0, name)
        e_name.pack(side="left", padx=4)
        e_start = tk.Entry(row, width=10, font=("Segoe UI", 10))
        e_start.insert(0, start)
        e_start.pack(side="left", padx=4)
        e_end = tk.Entry(row, width=10, font=("Segoe UI", 10))
        e_end.insert(0, end)
        e_end.pack(side="left", padx=4)
        tk.Button(row, text="삭제", command=lambda: self._del_row(row),
                  fg="#b03a3a", bd=0).pack(side="left", padx=6)
        self.row_entries.append((row, e_name, e_start, e_end))

    def add_row(self):
        self._make_row("", "09:00", "09:50")

    def _del_row(self, row):
        for i, (r, *_ ) in enumerate(self.row_entries):
            if r is row:
                self.row_entries.pop(i)
                break
        row.destroy()

    def open_paste(self):
        dlg = tk.Toplevel(self)
        dlg.title("목록 붙여넣기")
        dlg.geometry("520x360")
        dlg.wm_attributes("-topmost", True)
        tk.Label(dlg, text="시간표를 한 줄에 하나씩 붙여넣으세요. 시작·종료 시각을 자동으로 찾아요.\n"
                           "예) 1교시 09:00 09:50  /  09:00~09:50 수학  /  오전 9:00 - 오전 9:50",
                 justify="left", anchor="w", font=("Segoe UI", 9)).pack(fill="x", padx=10, pady=8)
        txt = tk.Text(dlg, width=60, height=14, font=("Segoe UI", 10))
        txt.pack(fill="both", expand=True, padx=10)

        def apply_paste():
            blocks = parse_pasted(txt.get("1.0", "end"))
            if not blocks:
                messagebox.showerror("오류", "인식된 시각이 없어요", parent=dlg)
                return
            for b in blocks:
                self._make_row(b["name"], b["start"], b["end"])
            dlg.destroy()

        tk.Button(dlg, text="추가", command=apply_paste, bg=C_ACCENT, bd=0,
                  font=("Segoe UI", 10, "bold"), width=12).pack(pady=8)

    # -- 하루 자동 생성 탭 --------------------------------------------------
    def _build_gen_tab(self):
        f = self.tab_gen
        tk.Label(f, text="1교시 시작 시각과 규칙만 정하면 하루 전체가 한 번에 만들어져요.",
                 font=("Segoe UI", 9), fg="#5a5f6e").pack(anchor="w", padx=14, pady=(14, 10))

        grid = tk.Frame(f)
        grid.pack(padx=14, anchor="w")
        self.gen_vars = {}
        fields = [
            ("start", "1교시 시작", "09:00"),
            ("count", "교시 수", "7"),
            ("cls", "수업 시간(분)", "45"),
            ("brk", "쉬는 시간(분)", "10"),
            ("lunch_after", "점심 시작 교시(0=없음)", "4"),
            ("lunch_start", "점심 시작 시각", "12:30"),
            ("lunch_len", "점심 길이(분)", "65"),
        ]
        for i, (key, label, default) in enumerate(fields):
            tk.Label(grid, text=label, width=22, anchor="w",
                     font=("Segoe UI", 10)).grid(row=i, column=0, pady=3, sticky="w")
            var = tk.StringVar(value=default)
            tk.Entry(grid, textvariable=var, width=10,
                     font=("Segoe UI", 10)).grid(row=i, column=1, pady=3)
            self.gen_vars[key] = var

        tk.Button(f, text="시간표 만들기", command=self.generate,
                  bg=C_ACCENT, fg="#20222c", bd=0, font=("Segoe UI", 10, "bold"),
                  padx=14, pady=6).pack(anchor="w", padx=14, pady=16)

    def generate(self):
        try:
            v = {k: var.get().strip() for k, var in self.gen_vars.items()}
            start = hm_to_min(v["start"])
            count = int(v["count"])
            cls, brk = int(v["cls"]), int(v["brk"])
            lunch_after = int(v["lunch_after"])
            lunch_len = int(v["lunch_len"])
            lunch_start = hm_to_min(v["lunch_start"]) if lunch_len > 0 else 0
            if not (1 <= count <= 20) or cls <= 0 or brk < 0:
                raise ValueError("값을 다시 확인해 주세요")
        except Exception as ex:
            messagebox.showerror("오류", f"입력값을 확인해 주세요\n{ex}", parent=self)
            return

        blocks = []
        t = start
        for i in range(1, count + 1):
            blocks.append({"name": f"{i}교시", "start": min_to_hm(t), "end": min_to_hm(t + cls)})
            t += cls
            if lunch_len > 0 and i == lunch_after:
                ls = max(t + brk, lunch_start)
                blocks.append({"name": "점심시간", "start": min_to_hm(ls), "end": min_to_hm(ls + lunch_len)})
                t = ls + lunch_len
            if i < count:
                t += brk

        self.groups[self.group_idx]["blocks"] = blocks
        self._rebuild_rows()
        messagebox.showinfo("완료", f"{count}교시 시간표를 만들었어요. '저장'을 눌러 적용하세요.", parent=self)

    # -- 설정 탭 -----------------------------------------------------------
    def _build_opts_tab(self):
        f = self.tab_opts

        tk.Label(f, text="정리 알림", font=("Segoe UI", 11, "bold")).pack(anchor="w", padx=14, pady=(14, 4))
        row = tk.Frame(f)
        row.pack(anchor="w", padx=14)
        tk.Label(row, text="수업이 끝나기", font=("Segoe UI", 10)).pack(side="left")
        self.warn_var = tk.StringVar(value=str(self.widget.cfg.get("warn_minutes", 5)))
        tk.Spinbox(row, from_=1, to=15, textvariable=self.warn_var, width=4,
                   font=("Segoe UI", 10)).pack(side="left", padx=6)
        tk.Label(row, text="분 전에 화면이 노란색으로 바뀌고, 1분 전에는 빨간색으로 바뀌어요",
                 font=("Segoe UI", 9), fg="#5a5f6e").pack(side="left")

        self.sound_var = tk.BooleanVar(value=self.widget.cfg.get("sound", False))
        tk.Checkbutton(f, text="알림음 켜기 (정리 시간에 부드러운 삑 소리)",
                       variable=self.sound_var, font=("Segoe UI", 10)).pack(anchor="w", padx=14, pady=6)

        tk.Label(f, text="위젯 투명도", font=("Segoe UI", 11, "bold")).pack(anchor="w", padx=14, pady=(16, 4))
        self.alpha_var = tk.DoubleVar(value=float(self.widget.cfg.get("opacity", 0.97)))
        scale = tk.Scale(f, from_=0.5, to=1.0, resolution=0.01, orient="horizontal",
                         variable=self.alpha_var, length=360)
        scale.pack(anchor="w", padx=14)

        tk.Label(f, text="창 표시 방식", font=("Segoe UI", 11, "bold")).pack(anchor="w", padx=14, pady=(16, 4))
        layer_row = tk.Frame(f)
        layer_row.pack(anchor="w", padx=14)
        self.layer_var = tk.StringVar(value=self.widget.cfg.get("layer", "top"))
        tk.Radiobutton(layer_row, text="항상 가장 맨 위", variable=self.layer_var,
                       value="top", font=("Segoe UI", 10)).pack(side="left")
        tk.Radiobutton(layer_row, text="항상 가장 맨 아래", variable=self.layer_var,
                       value="bottom", font=("Segoe UI", 10)).pack(side="left", padx=12)

        tk.Label(f, text="위젯을 끌어서 바탕화면 원하는 위치에 놓을 수 있어요.\n"
                         "오른쪽 클릭 메뉴에서 빠르게 설정할 수 있어요.",
                 font=("Segoe UI", 9), fg="#8a8f9e", justify="left").pack(anchor="w", padx=14, pady=16)

    # -- 저장 --------------------------------------------------------------
    def save(self):
        try:
            if 0 <= self.group_idx < len(self.groups):
                self.groups[self.group_idx]["blocks"] = self._collect_rows()
            for g in self.groups:
                try:
                    g["blocks"] = [{"name": b["name"], "start": min_to_hm(b["start"]), "end": min_to_hm(b["end"])}
                                   for b in sorted_blocks(g.get("blocks", []))]
                except Exception as ex:
                    raise ValueError(f"'{g.get('name', '')}' 시간표: {ex}")
            if not any(g.get("days") for g in self.groups):
                raise ValueError("요일을 하나 이상 선택해 주세요")
            warn = int(self.warn_var.get())
            if not (1 <= warn <= 15):
                raise ValueError("정리 알림 시간은 1~15분 사이여야 해요")
            alpha = float(self.alpha_var.get())
        except Exception as ex:
            messagebox.showerror("오류", f"입력을 확인해 주세요\n{ex}", parent=self)
            return

        self.widget.cfg["groups"] = self.groups
        self.widget.cfg.pop("blocks", None)
        self.widget.cfg.pop("days", None)
        self.widget.cfg["warn_minutes"] = warn
        self.widget.cfg["sound"] = bool(self.sound_var.get())
        self.widget.cfg["days"] = days
        self.widget.cfg["opacity"] = alpha
        self.widget.cfg["layer"] = self.layer_var.get()
        self.widget.cfg["first_run"] = False
        save_config(self.widget.cfg)
        self.widget.root.wm_attributes("-alpha", alpha)
        self.widget.apply_layer()
        self.destroy()


# ---------------------------------------------------------------------------
# 메인
# ---------------------------------------------------------------------------

def main():
    cfg = load_config()
    root = tk.Tk()
    root.title(APP_NAME)
    try:
        root.iconbitmap(default=os.path.join(getattr(sys, "_MEIPASS", os.path.dirname(__file__)),
                                             "assets", "icon.ico"))
    except Exception:
        pass
    w = Widget(root, cfg)

    if cfg.get("first_run"):
        root.after(400, w.open_settings)

    w.tick()
    root.mainloop()


if __name__ == "__main__":
    main()
