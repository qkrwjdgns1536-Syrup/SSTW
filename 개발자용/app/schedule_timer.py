# -*- coding: utf-8 -*-
"""시간표 타이머 위젯 - 데스크톱에 고정되는 시간표 카운트다운 위젯."""
import ctypes
import json
import os
import re
def _cp(src, dst):
    """shutil 대용 — bz2/lzma 를 끌어오지 않아 용량 2MB 절약 (선서 1)"""
    with open(src, "rb") as f:
        d = f.read()
    with open(dst, "wb") as f:
        f.write(d)

import sys
def _tmpdir():
    """tempfile 대용 — tempfile 은 shutil 를 끌어와 bz2/lzma(2MB) 를 넣는다 (선서 1)"""
    return (os.environ.get("TEMP") or os.environ.get("TMP")
            or os.path.join(os.environ.get("LOCALAPPDATA", "."), "Temp"))

import threading
import tkinter as tk
import tkinter.font as tkfont
from ctypes import wintypes
from datetime import datetime
from tkinter import ttk
import dialogs as messagebox   # [v2.12.20] 띄운 창 위에 뜨는 확인 창
import dialogs as simpledialog

import updater
import ime_fix
import neis
from collapse import CollapseCircle, CIRCLES
from memo import NoteManager
from resize import Resizer, force_bottom, CURSORS, key_down, clamp_to_screen
try:
    from dday import DDayStore, DdayWindow, days_until, dday_text
except Exception:
    DDayStore = DdayWindow = None

try:
    import winsound
except Exception:  # pragma: no cover - non-Windows
    winsound = None

APP_NAME = "SSTW"   # School Schedule Timer Widget
CONFIG_DIR = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "SSTW")
OLD_CONFIG_DIR = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")),
                              "ScheduleTimerWidget")


def migrate_config_dir():
    """구 설정 폴더(ScheduleTimerWidget) → 새 폴더(SSTW) 1회 이전 (설정·메모·D-Day 보존)."""
    try:
        if os.path.isdir(OLD_CONFIG_DIR) and not os.path.isdir(CONFIG_DIR):
            os.replace(OLD_CONFIG_DIR, CONFIG_DIR)
    except Exception:
        pass
CONFIG_PATH = os.path.join(CONFIG_DIR, "config.json")

DAYS_KR = ["월", "화", "수", "목", "금", "토", "일"]

# 색상 테마 (색 조합 "scheme"에서 읽어 사용)
KEY_COLOR = "#010203"       # 투명 처리용 키 컬러

# 색 조합 4종 — bg 배경 / fg 본문 / accent 포인트 / warn 경고 / urgent 긴급 / muted 보조
SCHEMES = {
    "dark_amber": {      # ① 어두운 배경 + 앰버 (기본)
        "label": "다크 앰버",
        "bg": "#20222c", "fg": "#f2f4f8", "accent": "#f5c542",
        "warn": "#7a5f00", "urgent": "#7c1f2b", "muted": "#a7adc0",
        "track": "#3a3e4d", "time": "#ffd166",
        "text_warn": "#fff3d6", "text_urgent": "#ffd9dd", "fg_alert": "#ffffff",
        "fs_bg": "#12131a", "hint": "#565b6b", "menu_bg": "#2a2d38", "on_accent": "#20222c",
    },
    "light_navy": {      # ② 밝은 배경 + 네이비 + 파랑 포인트
        "label": "라이트 네이비",
        "bg": "#eef1f7", "fg": "#16233f", "accent": "#2563d6",
        "warn": "#b8791b", "urgent": "#b03024", "muted": "#5b6779",
        "track": "#c3ccdb", "time": "#1d4ed8",
        "text_warn": "#fff3d6", "text_urgent": "#ffd9dd", "fg_alert": "#ffffff",
        "fs_bg": "#e8ecf4", "hint": "#8b93a3", "menu_bg": "#dde3ee", "on_accent": "#ffffff",
    },
    "dark_green": {      # ③ 어두운 배경 + 민트 포인트
        "label": "다크 그린",
        "bg": "#17211f", "fg": "#e8f4ef", "accent": "#4fd1a5",
        "warn": "#7a5f00", "urgent": "#7c2030", "muted": "#9db8ae",
        "track": "#2c4038", "time": "#7fe7c4",
        "text_warn": "#fff3d6", "text_urgent": "#ffd9dd", "fg_alert": "#ffffff",
        "fs_bg": "#0e1714", "hint": "#5c7a6f", "menu_bg": "#20302a", "on_accent": "#0b1512",
    },
    "warm_light": {      # ④ 크림 배경 + 브라운 + 주황 포인트
        "label": "웜 라이트",
        "bg": "#f7efe3", "fg": "#4a3426", "accent": "#e07b39",
        "warn": "#a67c1f", "urgent": "#9c3b28", "muted": "#8a7565",
        "track": "#d8c8b4", "time": "#c2571f",
        "text_warn": "#ffe9c4", "text_urgent": "#ffd9c8", "fg_alert": "#ffffff",
        "fs_bg": "#f2e8d8", "hint": "#a99680", "menu_bg": "#efe3d0", "on_accent": "#ffffff",
    },
}


def get_scheme(name):
    """이름에 맞는 색 조합 dict (없으면 기본값)."""
    return SCHEMES.get(name) or SCHEMES["dark_amber"]


# ---------------------------------------------------------------------------
# Win32 창 투명도 (색키 + 전역 투명도를 한 번에)
# ---------------------------------------------------------------------------

LWA_COLORKEY = 0x00000001
LWA_ALPHA = 0x00000002
WS_EX_LAYERED = 0x00080000
GWL_EXSTYLE = -20


def apply_layered(win, colorkey=None, alpha=1.0):
    """SetLayeredWindowAttributes 를 색키·전역 투명도와 함께 한 번에 호출한다.

    Windows Tk 는 -transparentcolor 와 -alpha 를 각각 SetLayeredWindowAttributes
    로 따로 설정해 한쪽이 덮어써져 투명도가 무시될 수 있어, 최종 적용은 이 통합
    호출로 맞춘다. colorkey 가 없으면(전체 화면 등) 전역 투명도(LWA_ALPHA)만 적용.
    """
    if sys.platform != "win32":
        return
    try:
        hwnd = wintypes.HWND(int(win.wm_frame(), 16))
    except Exception:
        hwnd = wintypes.HWND(win.winfo_id())
    try:
        u = ctypes.windll.user32
        u.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
        u.GetWindowLongW.restype = ctypes.c_long
        u.SetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_long]
        u.SetWindowLongW.restype = ctypes.c_long
        u.SetLayeredWindowAttributes.argtypes = [wintypes.HWND, wintypes.COLORREF,
                                                 wintypes.BYTE, wintypes.DWORD]
        u.SetLayeredWindowAttributes.restype = wintypes.BOOL
        ex = u.GetWindowLongW(hwnd, GWL_EXSTYLE)
        if not ex & WS_EX_LAYERED:
            u.SetWindowLongW(hwnd, GWL_EXSTYLE, ex | WS_EX_LAYERED)
        flags, key = LWA_ALPHA, 0
        if colorkey:
            h = str(colorkey).lstrip("#")
            key = int(h[0:2], 16) | (int(h[2:4], 16) << 8) | (int(h[4:6], 16) << 16)
            flags |= LWA_COLORKEY
        u.SetLayeredWindowAttributes(
            hwnd, wintypes.COLORREF(key),
            wintypes.BYTE(max(0, min(255, int(round(float(alpha) * 255))))), flags)
    except Exception:
        pass

WIDGET_W, WIDGET_H = 336, 182
MIN_W, MIN_H = 260, 170
MAX_W, MAX_H = 820, 560
APP_VERSION = "2.12.21"
def _fmt_exc(et=None, ev=None, tb=None):
    """traceback 대용 (경량) — traceback 은 inspect(zipfile/shutil/bz2/lzma, +2MB)
    를 끌어오므로 쓰지 않는다 (선서 1)"""
    if et is None:
        et, ev, tb = __import__("sys").exc_info()
    out = ["Traceback (most recent call last):"]
    while tb is not None:
        fr, co = tb.tb_frame, tb.tb_frame.f_code
        out.append('  File "%s", line %d, in %s' % (co.co_filename, tb.tb_lineno, co.co_name))
        tb = tb.tb_next
    nm = getattr(et, "__name__", str(et))
    out.append("%s: %s" % (nm, ev))
    return "\n".join(out)



def _as_int(v, d=0):
    try:
        return int(v)
    except Exception:
        return d


def _merge_period(items):
    """한 교시에 여러 항목(분반·교체 등)이면 한 줄로 병합 — 두 과목이 뜨지 않도록 (사용자 요청).
    예: 1-9 사회+3-8 역사 → 사회 · 역사 / 3-1 역사A+3-8 역사 → 역사"""
    if not items:
        return ""
    if len(items) == 1:
        s, c = items[0]
        return f"{c} {s}"
    bases = []
    for s, _c in items:
        b = re.sub(r"[A-Z]$", "", str(s)).strip()   # 분반 접미사 제거: 역사A → 역사
        if b and b not in bases:
            bases.append(b)
    return " · ".join(bases) if bases else ""


def _period_no(block):
    """'3교시' 블록 → 3 (교시 블록이 아니면 None)."""
    if not block:
        return None
    m = re.match(r"\s*(\d+)\s*교시", str(block.get("name", "")))
    return int(m.group(1)) if m else None


def period_marks(blocks, sec_of_day):
    """[v2.12.20] (지금 교시, 다음 교시) — 수업 중이면 다음은 None (시간표 칸 강조용)."""
    cur = nxt = None
    for b in blocks or ():
        if b["start"] * 60 <= sec_of_day < b["end"] * 60:
            cur = _period_no(b)
            if cur is not None:
                return cur, None
    for b in blocks or ():
        if b["start"] * 60 > sec_of_day and _period_no(b) is not None:
            nxt = _period_no(b)
            break
    return None, nxt


def next_lesson_spans(blocks, nxt, lesson_of, hour12=False, with_start=True):
    """[v2.12.20] 쉬는 시간 '다음:' 줄 — 다음 수업이 어느 반인지 (사용자 요청).
    lesson_of(교시) → '1-3 수학' / '' (공강) / None (내 수업 정보 없음).
    반환 None = 내 수업 정보가 없어 예전 표시 그대로."""
    p = _period_no(nxt)
    if p is None:
        return None
    lesson = lesson_of(p)
    if lesson is None:
        return None
    if lesson:
        out = [("다음: ", "t"), (f"{p}교시 ", "t"), (lesson, "class"), (" ", "t"),
               (fmt_hm(nxt["start"], hour12), "time")]
        return out + ([(" 시작", "t")] if with_start else [])
    # 다음 교시가 공강 → 그 뒤 첫 수업을 미리 알려준다
    for b in blocks:
        q = _period_no(b)
        if b["start"] > nxt["start"] and q is not None:
            lq = lesson_of(q)
            if lq:
                return [("다음: ", "t"), (f"{p}교시 공강 · ", "t"), (f"{q}교시 ", "t"),
                        (lq, "class"), (" ", "t"), (fmt_hm(b["start"], hour12), "time")]
    return [("다음: ", "t"), (f"{p}교시 공강 · ", "t"), ("오늘 수업 끝", "class")]


def fit_spans(spans, max_px, measure):
    """줄글이 위젯 폭을 넘으면 ' 시작' → 시각 순으로 빼고, 그래도 넘으면 끝을 '…' 로."""
    out = list(spans)
    tot = lambda sp: sum(measure(t) for t, _k in sp)
    if tot(out) <= max_px:
        return out
    out = [x for x in out if x != (" 시작", "t")]
    if tot(out) > max_px:
        out = [x for x in out if x[1] != "time"]
        while out and out[-1] == (" ", "t"):
            out.pop()
    while out and tot(out) > max_px:
        t, k = out[-1]
        t = t.rstrip("…")
        if len(t) <= 1:
            out.pop()
            continue
        out[-1] = (t[:-1] + "…", k)
    return out


def tw_detect_changes(tweek, who=""):
    """교사 시간표 변경 감지 (학교 시간표 '데이터 변경' 만 강조).
    이전 스냅샷과 비교해 바뀐 칸 {(ymd, 교시)} 반환 — 내부에 스냅샷 저장.
    주의 (사용자 지적): '이름 바꿈·재검색·첫 조회' 로 달라진 시간표는 변경이 아님 —
    강조하지 않는다. 같은 대상의 실제 데이터가 바뀐 칸만 강조."""
    path = os.path.join(CONFIG_DIR, "teacher_snap.json")
    new = {d: sorted((_as_int(p), str(s), str(c)) for p, s, c in (tweek.get(d) or []))
           for d in (tweek or {})}
    _h = 0                                  # 이름 원문은 디스크에 남기지 않는다 (사용자 원칙)
    for ch in (who or ""):
        _h = (_h * 31 + ord(ch)) & 0xFFFFFFFF
    ident = "%08x|%s" % (_h, min(new) if new else "")
    old, prev_changed, prev_ident = {}, set(), None
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        old = {d: sorted((_as_int(p), str(s), str(c)) for p, s, c in v)
               for d, v in (data.get("snap") or {}).items()}   # 정규화(튜플)
        prev_changed = {(str(d), _as_int(p)) for d, p in data.get("changed") or []}
        prev_ident = data.get("ident")
    except Exception:
        pass
    delta = set()
    for d in set(new) | set(old):
        a = {(p, s, c) for p, s, c in (old.get(d) or [])}
        b = {(p, s, c) for p, s, c in (new.get(d) or [])}
        for p, _s, _c in (a ^ b):
            delta.add((d, p))
    if not old or prev_ident != ident:
        # 첫 조회/대상 교체/새 주 — 아무것도 강조 안 함
        # (사용자 지적: 이름 바꿔서 생긴 시간표 차이는 '변경'이 아님)
        changed = set()
    elif new != old:
        changed = {(str(d), _as_int(p)) for d, p in delta}   # 실제 데이터 변경 칸만
    else:
        changed = prev_changed
    try:
        os.makedirs(CONFIG_DIR, exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"ident": ident, "snap": new,
                       "changed": sorted(list(x) for x in changed)},
                      f, ensure_ascii=False)
    except Exception:
        pass
    return changed
TIME_RE = re.compile(r"^\s*(\d{1,2})[:.](\d{2})\s*$")

# ---------------------------------------------------------------------------
# 설정 / 시간표 데이터
# ---------------------------------------------------------------------------

def default_groups():
    """기본 시간표 — 월/수/금 6교시 · 화/목 7교시 (사용자 제공 실시간표, 앱 기본 탑재).

    - 출근 08:30~08:40 · 조회 08:40~08:50 · 1~4교시 09:00~12:30 (45분 수업 + 10분 쉬는시간)
    - 점심 12:30~13:35 · 5교시 13:35~14:20 · 6교시 14:30~15:15
    - 화/목만 7교시 15:25~16:10 · 퇴근 16:30
    """
    base = [
        {"name": "출근", "start": "08:30", "end": "08:40"},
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
        {"name": "월/수/금 시간표", "days": [0, 2, 4],
         "blocks": [dict(b) for b in base] + [
             {"name": "퇴근", "start": "15:15", "end": "16:30"}]},
        {"name": "화/목 시간표", "days": [1, 3],
         "blocks": [dict(b) for b in base] + [
             {"name": "7교시", "start": "15:25", "end": "16:10"},
             {"name": "퇴근", "start": "16:10", "end": "16:30"}]},
    ]

def default_config():
    return {
        "groups": default_groups(),
        "warn_minutes": 5,
        "sound": False,
        "opacity": 0.97,
        "hour12": False,
        "scheme": "dark_amber",
        "widget_pinned": True,
        "size": [WIDGET_W, WIDGET_H],
        "update_auto": True,
        "update_token": "",
        "pos": None,
        "first_run": True,
    }


def load_config():
    cfg = None
    for path in (CONFIG_PATH, CONFIG_PATH + ".bak"):
        try:
            with open(path, "r", encoding="utf-8") as f:
                cfg = json.load(f)
            if isinstance(cfg, dict):
                break
        except FileNotFoundError:
            continue
        except Exception:
            # [v2.12] 깨진 설정은 지우지 말고 보관 — 예전엔 기본값으로 시작한 뒤
            # 다음 저장이 덮어써 학교·시간표 설정이 영영 사라질 수 있었다
            try:
                _cp(path, path + ".broken-" + datetime.now().strftime("%Y%m%d-%H%M%S"))
            except Exception:
                pass
            continue
    if not isinstance(cfg, dict):
        cfg = default_config()
    d = default_config()
    for k, v in d.items():
        cfg.setdefault(k, v)
    # 구버전 단일 시간표 설정은 요일별 기본 시간표로 교체
    cfg.pop("blocks", None)
    cfg.pop("days", None)
    if not cfg.get("groups"):
        cfg["groups"] = default_groups()
    # 시간표 목록은 앞 요일 순(월→일)으로 정렬 — 월/수/금이 화/목보다 위
    try:
        cfg["groups"] = sorted(cfg["groups"],
                               key=lambda g: min(g.get("days") or [9]))
    except Exception:
        pass
    # 구버전 "layer" 설정 -> 고정(📌) 설정으로 변환
    if "widget_pinned" not in cfg:
        cfg["widget_pinned"] = cfg.get("layer", "top") != "bottom"
    cfg.pop("layer", None)
    # 구버전 설정에 출근 블록이 없으면 자동 추가 (하루 진행 막대 시작 시각용)
    for g in cfg.get("groups", []):
        blocks = g.setdefault("blocks", [])
        if not blocks or any(b.get("name") == "출근" for b in blocks):
            continue
        try:   # 기존 일정(08:40 이전 시작)과 겹치지 않을 때만 맨 앞에 넣음
            room = all(hm_to_min(b.get("start", "")) >= 8 * 60 + 40 for b in blocks)
        except Exception:
            room = False
        if room:
            blocks.insert(0, {"name": "출근", "start": "08:30", "end": "08:40"})
    return cfg


def save_config(cfg):
    os.makedirs(CONFIG_DIR, exist_ok=True)
    # 원자적 저장 + .bak 유지 — 파일 손상 시 설정 전체가 사라지는 일 방지 (점검 발견)
    payload = json.dumps(cfg, ensure_ascii=False, indent=2)
    for target in (CONFIG_PATH, CONFIG_PATH + ".bak"):
        tmp = target + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(payload)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, target)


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


def fmt_date(dt):
    """예: 2026년 11월 27일 (금)"""
    return f"{dt.year}년 {dt.month}월 {dt.day}일 ({DAYS_KR[dt.weekday()]})"


def fmt_time(h, m, s=None, hour12=False):
    """시각 표시 문자열. hour12 면 '오전 10:45:32' / '오후 10:45:32' 형식."""
    if hour12:
        ap = "오전" if h < 12 else "오후"
        hh = h % 12 or 12
        if s is None:
            return f"{ap} {hh}:{m:02d}"
        return f"{ap} {hh}:{m:02d}:{s:02d}"
    if s is None:
        return f"{h:02d}:{m:02d}"
    return f"{h:02d}:{m:02d}:{s:02d}"


def fmt_hm(v, hour12=False):
    """'16:30' 또는 자정 기준 분값을 표시용 문자열로 변환."""
    mins = hm_to_min(v) if isinstance(v, str) else int(v)
    return fmt_time(mins // 60, mins % 60, hour12=hour12)


def fmt_hm_dur(sec):
    """초 단위 길이를 'H:MM' 형식으로 (예: 일한 5:12 · 남은 2:48)."""
    mins = max(0, int(sec)) // 60
    return f"{mins // 60}:{mins % 60:02d}"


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

def _to12(hhmm):
    """'HH:MM' → ('H:MM', '오전'|'오후') — 시간표 입력용 12시간 표시."""
    try:
        h, m = (int(x) for x in str(hhmm).split(":")[:2])
    except Exception:
        return str(hhmm), "오전"
    return f"{h % 12 or 12}:{m:02d}", ("오전" if h < 12 else "오후")


def _to24(val, ampm):
    """('4:30', '오후') → '16:30' — 저장용 24시간 표시."""
    try:
        digits = re.sub(r"\D", "", str(val))[:4]
        if len(digits) >= 3:
            h, m = int(digits[:-2]), int(digits[-2:])
        elif digits:
            h, m = int(digits), 0
        else:
            return ""
        if h > 12:      # 이미 24시간 값이면 오전/오후는 무시 (16:30 보호)
            return f"{h:02d}:{m:02d}"
        if ampm == "오후" and h != 12:
            h += 12
        if ampm == "오전" and h == 12:
            h = 0
        return f"{h:02d}:{m:02d}"
    except Exception:
        return str(val)


_font_cache = {}
_update_cache = {}   # 세션 동안 내려받은 업데이트 {"ver", "path"} — 버튼 → 즉시 설치


def _measure(text, font_tuple):
    """폰트 튜플로 텍스트 폭 측정 (Font 객체 재사용)."""
    f = _font_cache.get(font_tuple)
    if f is None:
        f = _font_cache[font_tuple] = tkfont.Font(font=font_tuple)
    return f.measure(text)


def compute_status(blocks, now_min, now_sec, today_active=True, hour12=False):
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
                spans = [("오늘 ", "t"), (fmt_hm(b["end"], hour12), "time"), (" 퇴근", "t")]
                title = "퇴근까지"
            else:
                spans = [(fmt_hm(b["end"], hour12), "time"), (" 종료", "t")]
                if nxt:
                    spans += [("  ·  다음: ", "t"), (nxt["name"], "t"), (" ", "t"),
                              (fmt_hm(nxt["start"], hour12), "time")]
                title = f"지금 · {b['name']}"
            return {"state": "in", "title": title, "block": b, "next_block": nxt,
                    "countdown": remain, "progress": 1 - remain / total, "spans": spans}

    # 일정 시작 전
    if sec_of_day < first["start"] * 60:
        remain = first["start"] * 60 - sec_of_day
        return {"state": "before", "title": f"{first['name']}까지", "next_block": first,
                "countdown": remain, "progress": None,
                "spans": [("오늘 일정 ", "t"), (fmt_hm(first["start"], hour12), "time"),
                          (" 시작  ·  ", "t"), (first["name"], "t")]}

    # 일정 종료 후
    if sec_of_day >= last["end"] * 60:
        return {"state": "after", "title": "오늘 일정 종료",
                "countdown": None, "progress": None,
                "spans": [("오늘 일정은 ", "t"), (fmt_hm(last["end"], hour12), "time"),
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
        spans = [("오늘 ", "t"), (fmt_hm(nxt["start"], hour12), "time"), (" 퇴근", "t")]
    else:
        spans = [("다음: ", "t"), (nxt["name"], "t"), (" ", "t"),
                 (fmt_hm(nxt["start"], hour12), "time"), (" 시작", "t")]
    return {"state": "gap", "title": "쉬는 시간", "next_block": nxt,
            "countdown": remain, "progress": 1 - remain / max(1, gap),
            "spans": spans}


def day_progress(blocks, sec_of_day):
    """하루 진행 막대 계산 — 출근 시작 ~ 퇴근 종료 기준 (없으면 첫/마지막 일정).

    반환: {"ratio": 채움 비율, "worked": 일한 초, "left": 남은 초} 또는 None.
    """
    if not blocks:
        return None
    start = next((b["start"] for b in blocks if b["name"] == "출근"), blocks[0]["start"])
    end = next((b["end"] for b in blocks if b["name"] == "퇴근"), blocks[-1]["end"])
    if end <= start:
        return None
    s, e = start * 60, end * 60
    worked = max(0, min(e - s, sec_of_day - s))
    left = max(0, e - sec_of_day)
    return {"ratio": worked / (e - s), "worked": worked, "left": left}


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


def build_day_blocks(start, count, cls, brk, lunch_after, lunch_len):
    """하루 자동 생성 — [{name,start,end}] (분 단위 입력).
    점심은 lunch_after 교시가 끝나는 즉시 시작, 끝나는 즉시 다음 교시 시작 (사용자 규칙)."""
    blocks = []
    t = start
    for i in range(1, count + 1):
        blocks.append({"name": f"{i}교시", "start": min_to_hm(t), "end": min_to_hm(t + cls)})
        t += cls
        if lunch_len > 0 and i == lunch_after and i < count:
            blocks.append({"name": "점심시간", "start": min_to_hm(t), "end": min_to_hm(t + lunch_len)})
            t += lunch_len
            continue
        if i < count:
            t += brk
    return blocks


_PERIOD_RX = re.compile(r"^\s*(\d+\s*교시|점심)")


def merge_generated(old, new):
    """새로 만든 교시 시간표 + 기존의 '교시가 아닌 일정'(출근·조회·퇴근 등) 중 겹치지 않는 것.
    반환: (합친 목록, 남긴 일정 목록)"""
    try:
        ns, ne = hm_to_min(new[0]["start"]), hm_to_min(new[-1]["end"])
    except Exception:
        return list(new), []
    kept = []
    for b in old or []:
        name = str(b.get("name") or "")
        if _PERIOD_RX.match(name):
            continue
        try:
            bs, be = hm_to_min(b["start"]), hm_to_min(b["end"])
        except Exception:
            continue
        if be <= ns or bs >= ne:          # 새 교시 구간과 겹치지 않을 때만
            kept.append({"name": name, "start": min_to_hm(bs), "end": min_to_hm(be)})
    merged = sorted(kept + list(new), key=lambda b: hm_to_min(b["start"]))
    return merged, kept


def _where(picked, school_name=""):
    """'(신길중학교 · 학교코드 95021)' / '(이 PC 컴시간알리미 자료 …)' 표시용."""
    code = (picked or {}).get("code")
    name = str((picked or {}).get("name") or "")
    if str(code).isdigit():
        nm = school_name or ("" if name.startswith("학교코드") else name)
        return " · ".join(x for x in (nm, f"학교코드 {code}") if x)
    return " ".join(x for x in (str((picked or {}).get("region") or ""), name) if x)


def _code_label(code):
    """학교코드 칸 표시 — 컴시간알리미(이 PC) 자료는 '알리미'로."""
    code = str(code or "")
    return "알리미" if code == "alrimi" else code


# ---------------------------------------------------------------------------
# 자동 업데이트
# ---------------------------------------------------------------------------

def run_update_check(root, cfg, status_cb=None, prompt=True):
    """새 버전을 확인한다 — 무음 방식: 먼저 백그라운드로 내려받아 두고,
    '준비 완료' 알림에서 [업데이트]를 누르면 즉시 설치·재시작.
    prompt=False면 확인 없이 바로 설치한다. 실패해도 조용히 넘어간다."""
    def work():
        def say(msg):
            if status_cb and msg:
                root.after(0, lambda m=msg: status_cb(m))
        try:
            rel = updater.latest_release(cfg.get("update_token") or None)
            if not rel:
                say(getattr(updater, "LAST_ERROR", "") or
                    "업데이트 확인 실패 — 인터넷이 안 되거나 학교·기관 네트워크에서 GitHub이 차단된 것일 수 있어요 (앱 기능은 그대로 동작해요)")
                return
            if updater.version_tuple(rel["version"]) <= updater.version_tuple(APP_VERSION):
                cfg.pop("update_available", None)
                say(f"최신 버전이에요 (v{APP_VERSION})")
                return
            # [v2.12.8 버그 수정] 예전엔 설치가 성공하기 '전'에 updated_to 를 저장했고,
            # 그 값만 보고 "업데이트 완료 — 재시작하면 적용"이라고 답했다. 교체가 실패하거나
            # 설치 프로그램으로 옛 버전을 다시 깔면 영원히 업데이트를 안 했다 (학교 노트북 실측:
            # 실행 파일 v2.11.4, 설정은 updated_to=2.12.3). 이제 '이번 실행에서 실제로 교체한
            # 버전'만 완료로 보고, 재시작 후에도 버전이 그대로면 기록을 지우고 다시 받는다.
            if _update_cache.get("applied") == rel["version"]:
                say(f"v{rel['version']} 업데이트 완료 — 재시작하면 적용돼요")
                return
            if cfg.get("updated_to"):
                cfg.pop("updated_to", None)      # 지난 시도가 적용되지 않았음 — 다시 시도
                save_config(cfg)
            ver = rel["version"]
            cfg["update_available"] = ver   # 메뉴/설정에 업데이트 버튼 표시용
            save_config(cfg)

            def apply_now(path):
                say(f"v{ver} 적용 — 재시작해요")
                if updater.apply_update(path):
                    _update_cache["applied"] = ver
                    cfg["updated_to"] = ver          # 기록용 (판단에는 쓰지 않음)
                    cfg.pop("update_available", None)
                    save_config(cfg)
                    root.after(800, os._exit, 0)
                else:
                    say("업데이트 적용에 실패했어요 — " + (getattr(updater, "LAST_ERROR", "")
                                                     or "SSTW 폴더에 쓰기 권한이 있는지 확인해 주세요"))

            def offer(path):
                _update_cache.update({"ver": ver, "path": path})
                if not prompt:      # 사용자가 버튼을 눌렀음 → 바로 설치
                    apply_now(path)
                    return
                if cfg.get("update_dismissed") == ver:
                    say(f"새 버전 v{ver} — 메뉴의 [⬆ 업데이트]로 설치할 수 있어요")
                    return

                def ask():
                    if messagebox.askyesno("새 버전 준비 완료",
                                           f"v{ver} 다운로드가 끝났어요!\n지금 설치할까요?\n\n"
                                           f"예 = 지금 설치 (재시작) · 아니오 = 나중에"):
                        apply_now(path)
                    else:
                        cfg["update_dismissed"] = ver   # 같은 버전은 다시 안 물음
                        save_config(cfg)
                root.after(0, ask)

            # 이미 받아둔 파일이 있으면 재사용 (버튼 → 즉시 설치)
            cached = _update_cache.get("path") if _update_cache.get("ver") == ver else None
            if cached and os.path.exists(cached):
                offer(cached)
                return
            say(f"새 버전 v{ver} 다운로드 중...")
            dest = os.path.join(_tmpdir(), "ScheduleTimerWidget-update")
            path = updater.download_asset(rel["tag"], dest, cfg.get("update_token") or None)
            if not path:
                say(getattr(updater, "LAST_ERROR", "") or "다운로드에 실패했어요")
                return
            offer(path)
        except Exception as ex:
            say(f"업데이트 확인 실패 — 인터넷 연결을 확인해 주세요 ({ex})")

    threading.Thread(target=work, daemon=True).start()


# ---------------------------------------------------------------------------
# 위젯 UI
# ---------------------------------------------------------------------------

class Widget:
    def __init__(self, root, cfg):
        self.root = root
        self.cfg = cfg
        try:
            w0, h0 = cfg.get("size", [WIDGET_W, WIDGET_H])
            self.w = max(MIN_W, min(int(w0), MAX_W))
            self.h = max(MIN_H, min(int(h0), MAX_H))
        except Exception:
            self.w, self.h = WIDGET_W, WIDGET_H
        self.scheme = get_scheme(cfg.get("scheme"))
        root.overrideredirect(True)
        self.apply_transparency()
        root.configure(bg=KEY_COLOR)

        self.canvas = tk.Canvas(root, width=self.w, height=self.h,
                                bg=KEY_COLOR, highlightthickness=0, bd=0)
        self.canvas.pack()

        c = self.scheme
        r = 18
        self.rect = self._rounded_rect(1, 1, self.w - 2, self.h - 2, r, fill=c["bg"], outline=c["track"], width=1)

        self.pin_btn = self.canvas.create_text(self.w - 124, 24, text="📌",
                                               font=("Segoe UI", 13), activefill=c["fg"])
        self.title = self.canvas.create_text(44, 24, text="⏰ SSTW", anchor="w",
                                             fill=c["muted"], font=("Segoe UI", 10, "bold"))
        self.state_text = self.canvas.create_text(20, 52, text="", anchor="w",
                                                  fill=c["fg"], font=("Segoe UI", 13, "bold"))
        self.big_font = tkfont.Font(family="Segoe UI", size=38, weight="bold")
        self.big = self.canvas.create_text(20, int(WIDGET_H * 0.50), text="--:--", anchor="center",
                                           fill=c["accent"], font=self.big_font)
        # 오전/오후 접두어는 큰 글씨보다 훨씬 작게 별도 표시한다
        self.pre_font = tkfont.Font(family="Segoe UI", size=14, weight="bold")
        self.big_prefix = self.canvas.create_text(0, int(WIDGET_H * 0.50), text="", anchor="center",
                                                  fill=c["accent"], font=self.pre_font)
        # 하루 진행 막대는 _render_line 에서 전용 행으로 그린다 (줄글과 안 겹침)
        self.line_font = tkfont.Font(family="Segoe UI", size=9)
        self._line_items = []
        self._line_cache = None

        self.buttons = {}
        # 상단바: 📌 ○ ⛶ ✕ 4개 (고정 표시는 오른쪽 위 — 메모처럼)
        self._btn("collapse", "○", self.toggle_collapse, self.w - 92)
        self._btn("full", "⛶", self.open_fullscreen, self.w - 60)
        self._btn("close", "✕", self.quit_app, self.w - 28)
        # 하단 버튼바: 메모 · D-Day · 시간표 · 급식
        self.bbuttons = {}
        self._bbtn("memo", "📝 메모", self.new_note)
        self._bbtn("dday", "📅 D-Day", self.open_dday)
        self._bbtn("tt", "🗓 시간표", self.open_timetable)
        self._bbtn("meal", "🍚 급식", self.open_meal)

        # 포인터: 잡아끌기(이동) / 가장자리(크기 조절) / 더블클릭(축소) / 우클릭(메뉴)
        self._resizer = Resizer(root, on_end=self._size_changed,
                                min_w=MIN_W, min_h=MIN_H, max_w=MAX_W, max_h=MAX_H,
                                keep_ratio=True)   # 모서리 드래그는 비율 유지
        self._dx = self._dy = 0
        self._moved = False
        self._hotkey_latched = False
        self.canvas.bind("<Button-1>", self._press)
        self.canvas.bind("<B1-Motion>", self._press_move)
        self.canvas.bind("<ButtonRelease-1>", self._release)
        self.canvas.bind("<Motion>", self._hover)
        self.canvas.bind("<Button-3>", self._menu)
        self.canvas.bind("<Double-Button-1>", self._dbl)
        self.canvas.tag_bind(self.pin_btn, "<Button-1>", lambda e: self.toggle_pin())
        root.bind("<Configure>", self._on_configure, add="+")

        # NEIS (시간표·급식) — 하루 2회 호출 + 디스크 캐시
        self._neis_day = None
        self._tt_subjects = {}
        self._meal_data = []
        self._tt_week = {}           # 이번 주 학급 시간표 {ymd: {교시: 과목}}
        self._teacher_week = {}      # 이번 주 교사 시간표 {ymd: [(교시, 과목, "3-1")]}
        self._tt_win = None
        self._meal_win = None
        self._neis_busy = False
        # 렌더 상태 필드는 _layout(→_render) 전에 초기화 — 경고 상태에서 시작 크래시 방지
        self._last_warn = False
        self._restore_pos()
        self._layout()

        self.fullscreen = None
        self.settings = None
        self._circle = None
        # 전력 절약용 그림 캐시 (변경된 것만 다시 그림)
        self._last_bg = None
        self._last_state = None
        self._last_big = None
        self._last_state_key = None

        # 포스트잇 메모 (자동 저장 · 시작 시 복원)
        self.notes = NoteManager(self.root, os.path.join(CONFIG_DIR, "notes.json"))
        self.dday_store = DDayStore() if DDayStore else None
        self.dday_win = None
        # [v2.12 버그 수정] 예전엔 D-Day 가 하나도 없으면 매번 '겨울방학' 기본 일정을 넣어,
        # 사용자가 전부 지워도 다음 실행 때 되살아났다 (README: 첫 설치는 완전 빈 상태)
        self.notes.timer_state = lambda: self._circle is not None
        self.notes.show_timer = self.restore
        self.notes.restore()
        self.apply_pin()

    # -- 캔버스 유틸 -------------------------------------------------------
    def _rounded_rect(self, x1, y1, x2, y2, r, **kw):
        pts = [x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r,
               x2, y2 - r, x2, y2, x2 - r, y2, x1 + r, y2,
               x1, y2, x1, y2 - r, x1, y1 + r, x1, y1]
        return self.canvas.create_polygon(pts, smooth=True, **kw)

    def _btn(self, key, label, cmd, x):
        t = self.canvas.create_text(x, 24, text=label, fill=self.scheme["muted"],
                                    font=("Segoe UI", 11), activefill=self.scheme["fg"])
        self.canvas.tag_bind(t, "<Button-1>", lambda e, c=cmd: c())
        self.canvas.tag_bind(t, "<Enter>", lambda e, i=t: self.canvas.itemconfig(i, fill=self.scheme["fg"]))
        self.canvas.tag_bind(t, "<Leave>", lambda e, i=t: self.canvas.itemconfig(i, fill=self._muted_now()))
        self.buttons[key] = t

    def _bbtn(self, key, label, cmd):
        """하단 버튼바 버튼 — 4개를 아래에 골고루 배치 (coords 는 _layout 이 잡음)."""
        t = self.canvas.create_text(0, 0, text=label, fill=self.scheme["muted"],
                                    font=("Segoe UI", 9), activefill=self.scheme["fg"])
        self.canvas.tag_bind(t, "<Button-1>", lambda e, c=cmd: c())
        self.canvas.tag_bind(t, "<Enter>", lambda e, i=t: self.canvas.itemconfig(i, fill=self.scheme["fg"]))
        self.canvas.tag_bind(t, "<Leave>", lambda e, i=t: self.canvas.itemconfig(i, fill=self._muted_now()))
        self.bbuttons[key] = t

    def _muted_now(self):
        """지금 배경(평소/경고/긴급)에서 읽히는 보조 글자색."""
        mode = getattr(self, "_chrome_mode", "normal")
        c = self.scheme
        return {"warn": c["text_warn"], "urgent": c["text_urgent"]}.get(mode, c["muted"])

    def _apply_chrome(self, mode):
        """[v2.12 디자인] 경고(노랑)·긴급(빨강) 배경에서도 상단 줄·버튼 글자가 보이게 색을 맞춘다.
        예전엔 항상 '보조색'이라 밝은 색 조합에서 경고 배경 위 글자가 거의 사라졌다.
        (하단 버튼바는 색 조합을 바꿔도 예전 색이 남던 문제도 함께 해결)"""
        self._chrome_mode = mode
        c = self.scheme
        muted = self._muted_now()
        for t in [self.title] + list(self.buttons.values()) + list(self.bbuttons.values()):
            self.canvas.itemconfig(t, fill=muted, activefill=c["fg"] if mode == "normal" else c["fg_alert"])
        self.canvas.itemconfig(self.state_text, fill=c["fg"] if mode == "normal" else c["fg_alert"])

    # -- 포인터(이동/크기 조절/고정) -------------------------------------
    def _zone_at(self, x, y):
        e = 9   # 가장자리 잡는 폭
        if x < 0 or y < 0 or x > self.w or y > self.h:
            return None
        z = ""
        if y < e:
            z += "n"
        elif y > self.h - e:
            z += "s"
        if x < e:
            z += "w"
        elif x > self.w - e:
            z += "e"
        return z or None

    def _press(self, e):
        zone = self._zone_at(e.x, e.y)
        if zone:
            self._resizer.start(zone, e)
            return
        self._dx, self._dy = e.x_root - self.root.winfo_x(), e.y_root - self.root.winfo_y()
        self._moved = False

    def _press_move(self, e):
        if self._resizer.active:
            return
        self._moved = True
        self.root.geometry(f"+{e.x_root - self._dx}+{e.y_root - self._dy}")

    def _release(self, e):
        if self._resizer.active:
            return
        if self._moved:
            self.cfg["pos"] = [e.x_root - self._dx, e.y_root - self._dy]
            save_config(self.cfg)
        self._moved = False

    def _hover(self, e):
        zone = self._zone_at(e.x, e.y)
        self.canvas.config(cursor=CURSORS.get(zone, ""))

    def _size_changed(self, w, h):
        self.cfg["size"] = [int(w), int(h)]
        save_config(self.cfg)

    def _on_configure(self, e):
        if e.widget is not self.root or (e.width, e.height) == (self.w, self.h):
            return
        self.w, self.h = e.width, e.height
        self._layout()

    def _layout(self):
        """창 크기에 맞춰 요소 배치·글꼴을 다시 잡는다."""
        w, h = self.w, self.h
        self.canvas.config(width=w, height=h)
        self.canvas.delete(self.rect)
        self.rect = self._rounded_rect(1, 1, w - 2, h - 2, 18,
                                      fill=getattr(self, "_cur_bg", self.scheme["bg"]),
                                      outline=self.scheme["track"], width=1)
        self.canvas.tag_lower(self.rect)   # 배경은 항상 맨 아래로 (다시 그려도 글씨를 덮지 않게)
        self.canvas.coords(self.pin_btn, 22, 24)   # 메모처럼 왼쪽 위
        self._last_hdr = None        # 상단 줄(날짜 · D-Day)은 _render 가 폭에 맞춰 다시 쓴다
        self.canvas.coords(self.title, 44, 24)
        self.canvas.coords(self.state_text, 20, 52)
        self.big_font.configure(size=max(26, min(100, int(h * 0.27))))
        self.canvas.coords(self.big, w // 2, int(h * 0.50))
        for idx, key in enumerate(("memo", "dday", "tt", "meal")):
            if key in self.bbuttons:
                self.canvas.coords(self.bbuttons[key],
                                   int(w * (0.14 + 0.24 * idx)), h - 16)
        self.line_font.configure(size=max(8, min(14, int(h / 20))))
        for key, x in (("collapse", w - 92), ("full", w - 60), ("close", w - 28)):
            if key in self.buttons:
                self.canvas.coords(self.buttons[key], x, 24)
        self._line_cache = None
        self._last_bg = None
        self._last_state = None
        self._last_big = None
        self._last_state_key = None
        # 줄 항목은 지우지 않고, 다음 렌더가 새 위치로 다시 그리게 한다
        # (크기 조절 중 글씨가 사라졌다 나타나는 현상 방지) — 즉시 재렌더
        self._render()

    def _restore_pos(self):
        pos = self.cfg.get("pos")
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        if pos and isinstance(pos, list) and len(pos) == 2:
            x, y = int(pos[0]), int(pos[1])
        else:
            x, y = sw - self.w - 40, 80
        x, y = clamp_to_screen(x, y, self.w, self.h, sw, sh)   # 듀얼 모니터 위치 유지
        self.root.geometry(f"{self.w}x{self.h}+{x}+{y}")

    # -- 우클릭 메뉴 -------------------------------------------------------
    def _menu(self, e):
        menu = tk.Menu(self.root, tearoff=0, bg=self.scheme["menu_bg"], fg=self.scheme["fg"],
                       activebackground=self.scheme["accent"], activeforeground=self.scheme["on_accent"],
                       bd=0, font=("Segoe UI", 10))
        # [v2.12.15] 이미 그 버전 이상이면 지난 알림 기록 정리 (v2.12.13 업데이트가 v2.12.14 에 남던 문제)
        _ua = self.cfg.get("update_available")
        if _ua and updater.version_tuple(_ua) <= updater.version_tuple(APP_VERSION):
            self.cfg.pop("update_available", None)
            _ua = None
        if _ua:
            menu.add_command(label=f"⬆ v{self.cfg['update_available']} 업데이트",
                             command=self.start_update)
            menu.add_separator()
        # 고정📌/메모/D-Day/전체화면은 버튼·칩으로, 알림음·시간표는 설정으로 — 메뉴는 최소만
        menu.add_command(label="닫은 메모 열기", command=self.notes.open_closed)
        menu.add_command(label="설정", command=self.open_settings)
        menu.add_separator()
        menu.add_command(label="종료", command=self.quit_app)
        menu.tk_popup(e.x_root, e.y_root)

    def toggle_sound(self):
        self.cfg["sound"] = not self.cfg.get("sound", False)
        save_config(self.cfg)

    # -- 창 열기 -----------------------------------------------------------
    def open_dday(self):
        """📅 D-Day 관리 창 — 한 번 누르면 열고, 한 번 더 누르면 닫힘(토글)."""
        if DdayWindow is None or self.dday_store is None:
            return
        if self.dday_win is not None and self.dday_win.winfo_exists():
            self.dday_win.destroy()
            self.dday_win = None
            return
        self.dday_win = DdayWindow(self.root, self.dday_store,
                                   confirm=messagebox.askyesno,
                                   widget_ref=self)

    def start_update(self):
        """알림/메뉴의 [업데이트] — 확인 후 자동 업데이트 (무음 교체 방식)."""
        ver = self.cfg.get("update_available") or ""
        if not messagebox.askyesno("업데이트",
                                   f"v{ver}으로 업데이트할까요?\n"
                                   f"(내려받은 뒤 자동으로 재시작돼요)",
                                   parent=self.root):
            return
        run_update_check(self.root, self.cfg, prompt=False,
                         status_cb=self._update_error)

    def _update_error(self, msg):
        if msg and "실패" in msg:
            messagebox.showerror("업데이트", msg, parent=self.root)

    def _fits_big(self, text, pre=""):
        """큰 글씨(+ 접두어)가 위젯 폭에 들어가는지 — 좁으면 초를 뺀다."""
        tw = self.big_font.measure(text)
        pw = (self.pre_font.measure(pre) + 12) if pre else 0
        return pw + tw <= self.w - 24

    def new_note(self):
        """새 메모 — 화면 가운데가 아니라 타이머 근처에서 띄운다."""
        self.notes.new_note(near=self.root)

    # -- NEIS 시간표 / 급식 -------------------------------------------------
    def _filter_real(self, items):
        """내 수업 칩(확인된 수업 목록)에 있는 학급-과목만 — 진짜 내 수업 (사용자 요청).
        분반·교체 등으로 섞여 들어온 항목(예: 칩엔 3-1 역사A인데 표엔 3-8 역사)은 제외된다."""
        mine = [tuple(x) for x in ((self.cfg.get("neis") or {}).get("mine") or [])]
        if not mine:
            return items
        allowed = {f"{str(it[0]).strip()}-{str(it[1]).strip()} {str(it[2]).strip()}"
                   for it in mine if len(it) >= 3}
        return [(s, c) for s, c in items if f"{str(c).strip()} {str(s).strip()}" in allowed]

    def _filter_week(self, week):
        """칩 기준 필터를 주 전체에 적용 — 주 전체에서 매치가 0이면(형식 불일치 등)
        필터를 생략해 빈 시간표가 되지 않도록 한다 (사용자 제보 반영)."""
        mine = [tuple(x) for x in ((self.cfg.get("neis") or {}).get("mine") or [])]
        if not mine or not week:
            return week
        allowed = {f"{str(it[0]).strip()}-{str(it[1]).strip()} {str(it[2]).strip()}"
                   for it in mine if len(it) >= 3}

        def ok(row):
            try:
                return f"{str(row[2]).strip()} {str(row[1]).strip()}" in allowed
            except Exception:
                return False
        if not any(ok(r) for rows in week.values() for r in (rows or [])):
            return week      # 매치 0 = 필터 기준과 데이터가 안 맞음 → 원본 표시
        return {d: [r for r in (rows or []) if ok(r)] for d, rows in week.items()}

    def _subject_of(self, block):
        """시간표 블록(예: 3교시)의 오늘 과목 — 수업 준비 알림은 내 수업(교사) 기준 (사용자 요청)."""
        if not block:
            return ""
        m = re.match(r"(\d+)\s*교시", block.get("name", ""))
        if not m:
            return ""
        p = int(m.group(1))
        # [v2.12.20] 예전엔 교사 시간표를 (날짜, 교시) 키로 찾아 늘 못 찾고 학급 과목만 나왔다
        mine = self._my_lesson(p)
        if mine is not None:
            return mine            # '' = 공강 → 준비 알림 없음
        return self._tt_subjects.get(p, "")

    def _my_lesson(self, p, ymd=None):
        """[v2.12.20] 오늘 p교시 내 수업 → '1-3 수학' / '' (공강) / None (내 수업 정보 없음)."""
        try:
            n = self.cfg.get("neis") or {}
            if not (n.get("mine") or n.get("teacher")):
                return None
            week = self._filter_week(self._teacher_week or {}) or {}
            if not any(week.values()):
                return None
            ymd = ymd or datetime.now().strftime("%Y%m%d")
            its = [(subj, cls) for pp, subj, cls in (week.get(ymd) or [])
                   if _as_int(pp) == p]
            return _merge_period(its)
        except Exception:
            return None

    def _period_marks(self):
        """(지금 교시, 다음 교시) — 시간표 창 칸 강조용."""
        now = datetime.now()
        group = group_for_today(self.cfg.get("groups", []), now.weekday())
        try:
            blocks = sorted_blocks(group["blocks"]) if group and group.get("blocks") else []
        except Exception:
            blocks = []
        return period_marks(blocks, now.hour * 3600 + now.minute * 60 + now.second)

    def _neis_refresh(self, force=False):
        """오늘 시간표+급식 백그라운드 가져오기 (학교 설정이 있을 때만)."""
        n = self.cfg.get("neis") or {}
        if not (n.get("org") and n.get("code")):
            return
        if self._neis_busy and not force:
            return
        ymd = datetime.now().strftime("%Y%m%d")
        self._neis_busy = True

        def _work():
            try:
                data = neis.get_day(n, ymd, force=force)
            except Exception:
                data = None
            note = ""
            if data is None:
                # ⑥ 오프라인 — 가장 최근 캐시를 보여주고 출처를 표시한다
                fb = neis.cached_fallback(ymd)
                if fb:
                    k, data = fb
                    note = f"오프라인 - {k[:4]}.{k[4:6]}.{k[6:]} 기준 캐시"
            self._neis_note = note
            try:
                week = neis.get_week(n, ymd, force=force)
            except Exception:
                week = None          # 실패 = None (기존 데이터 보존)
            tweek = None
            tchg = None
            tsrc = ""      # 데이터 소스 표식 — 소스가 바뀌면 변경 강조가 오표시되지 않도록
            if n.get("teacher"):
                # 컴시간 교사 시간표 — 교시별 담당 교사로 자동 구성(교체 수업 포함)
                try:
                    import comci
                    # [v2.12.8] 이 PC의 컴시간알리미 파일 우선 → 없으면 컴시간 웹 (학교망 차단 해소)
                    cd = comci.fetch_best(n.get("comci_school"))
                    _m, tweek, _mi = comci.teacher_week(cd, n["teacher"])
                    tchg = comci.changed_week(cd, n["teacher"])   # 변경 교시 (데이터 내장)
                    if tweek:
                        tsrc = "comci-" + (comci.LAST_SOURCE or "")   # 서버↔PC 자료 전환은 '변경' 아님
                    else:
                        tweek = None
                except Exception:
                    tweek = None
            if tweek is None and n.get("mine"):
                try:
                    tweek = neis.get_teacher_week(n, ymd, force=force)
                    if tweek:
                        tsrc = "neis"
                except Exception:
                    tweek = None
            try:
                self.root.after_idle(
                    lambda: self._neis_apply(ymd, data, week, tweek, tchg, tsrc))
            except Exception:
                pass
        threading.Thread(target=_work, daemon=True).start()

    def _neis_apply(self, ymd, data, week=None, tweek=None, tchg=None, tsrc=""):
        self._neis_busy = False
        # 빈 데이터라도 "가져오기 완료"로 처리 — 창이 '가져오는 중…'에 멈추지 않도록
        self._neis_day = ymd
        if week is not None:
            # 교시 정규화 — NEIS 는 문자열("1") 교시 → int 변환 필수 (크래시 방지)
            w2 = {}
            for d, day in (week or {}).items():
                row = {}
                for k, v in (day or {}).items():
                    try:
                        row[int(k)] = v
                    except Exception:
                        pass
                w2[d] = row
            self._tt_week = w2     # 빈 결과도 반영 (성공한 조회)
        if tweek is not None:
            tweek = {d: sorted((_as_int(p), str(s), str(c)) for p, s, c in (rows or []))
                     for d, rows in (tweek or {}).items()}
            self._teacher_week = tweek
            # 변경 강조 = 학교 시간표 '데이터 변경' 만 (데이터 변경만).
            # 이름 바꿈/재검색/첫 조회 로 인한 차이는 강조 X (사용자 지적)
            ne = self.cfg.get("neis") or {}
            # 소스 표식 포함 — 소스 전환(컴시간↔NEIS)은 변경이 아니라 다른 기준이므로 강조 X
            who = "%s|%s|%s" % (ne.get("teacher_raw") or "", ne.get("teacher") or "", tsrc)
            if tweek:
                # [v2.12.10] 데이터 변경 + 기존 시간표 대비 교체(그 주 동안) 모두 강조 (사용자 요청)
                self._tt_changed = tw_detect_changes(tweek, who) | set(tchg or ())
            # tweek 가 없어도 기존 강조를 유지한다 — 다음 주 시간표로 바뀌기 전까지 계속 (사용자 요청)
        if data:
            try:
                self._tt_subjects = {int(k): v for k, v in (data.get("subjects") or {}).items()}
            except Exception:
                self._tt_subjects = {}
            self._meal_data = data.get("meal") or []
        self._last_state = None   # 상태문 다시 그리기 (과목 표시)
        self._line_cache = None
        # 열려 있는 시간표/급식 창 즉시 갱신 (두 창 동시에 떠 있을 수 있음)
        for win in (self._tt_win, self._meal_win):
            try:
                if win is not None and win.winfo_exists():
                    win.refresh()
            except Exception:
                pass

    def open_timetable(self):
        self._open_neis_win("tt")

    def open_meal(self):
        self._open_neis_win("meal")

    def _open_neis_win(self, mode):
        n = self.cfg.get("neis") or {}
        ref = "_tt_win" if mode == "tt" else "_meal_win"
        win = getattr(self, ref, None)
        if win is not None and win.winfo_exists():
            win.destroy()          # 한 번 더 누르면 닫힘 (1+1 토글 — 사용자 요청)
            setattr(self, ref, None)
            return
        if not (n.get("org") and n.get("code")):
            # 메모리 cfg 가 낡은 경우(중복 인스턴스 등) — 디스크에서 다시 읽어 자가 치유
            try:
                fresh = load_config()
                if (fresh.get("neis") or {}).get("org"):
                    self.cfg = fresh
                    n = fresh.get("neis") or {}
            except Exception:
                pass
        if not (n.get("org") and n.get("code")):
            messagebox.showinfo("학교 정보 필요", "설정 → 학교 정보에서 학교를 검색해 저장해 주세요",
                                parent=self.root)
            self.open_settings()
            return
        try:
            win = NeisWindow(self.root, self, mode)
            setattr(self, ref, win)
            win.lift()
        except Exception as e:
            messagebox.showerror("시간표", f"창을 여는 중 오류가 생겼어요{chr(10)}{e}",
                                 parent=self.root)
            return
        if self._neis_day != datetime.now().strftime("%Y%m%d"):
            self._neis_refresh(force=True)

    def _teacher_refresh(self, force=False):
        """이제 주간 데이터에 포함된다 (_neis_refresh 가 get_teacher_week 사용)."""
        self._neis_refresh(force=force)

    # -- 동그라미로 축소 / 복원 -------------------------------------------
    def _dbl(self, e):
        if e.y <= 36:               # 상단바 영역만 더블클릭 반응
            self.toggle_collapse()

    def toggle_collapse(self):
        if self._circle is not None:
            self.restore()
        else:
            self.collapse()

    def bring_to_front(self):
        """바로가기를 다시 눌렀을 때 — 위젯·메모를 맨 앞으로.
        [v2.12.12 버그 수정] 이미 보이는 창에 deiconify(= Windows SW_SHOWNORMAL)를 부르면
        테두리 없는 투명 창이 화면에서 사라졌다 (v2.12.9 학교 노트북 실측 — 바깥에서 보내던
        SW_RESTORE 와 같은 현상). 이제 보이는 창은 올리기(lift)만 하고, 접힌 위젯은 펼친다.
        숨겨진 창에 대한 deiconify 는 하지 않는다(메모의 접힘은 사용자가 고른 상태)."""
        self._diag("show-request")
        if self._circle is not None:
            self.restore()
            return
        try:
            if self.root.state() == "iconic":      # 정말 최소화된 경우만 (거의 없음)
                self.root.deiconify()
                self.apply_transparency()
                self._restore_pos()
            self.root.lift()
            self.apply_pin()
        except tk.TclError:
            pass
        try:
            for n in list(getattr(self.notes, "windows", []) or []):
                if n.winfo_exists() and n.state() == "normal":
                    n.lift()
        except Exception:
            pass

    def _diag(self, tag, only_if_changed=False):
        """[v2.12.13] 위젯 창 상태를 crash.log 에 한 줄 — 위젯이 사라지는 원인 추적용
        (Tk 상태·보임·위치·확장 스타일·투명도). 변화가 있을 때만 쓰면 용량·전력 영향 없음."""
        try:
            info = {"tk": self.root.state(), "geo": self.root.winfo_geometry(),
                    "view": self.root.winfo_viewable(), "circle": self._circle is not None}
            if sys.platform == "win32":
                u = ctypes.windll.user32
                h = wintypes.HWND(int(self.root.wm_frame(), 16))
                r = wintypes.RECT()
                u.GetWindowRect(h, ctypes.byref(r))
                key, a, fl = wintypes.COLORREF(), wintypes.BYTE(), wintypes.DWORD()
                ok = u.GetLayeredWindowAttributes(h, ctypes.byref(key), ctypes.byref(a), ctypes.byref(fl))
                u.GetWindowLongW.restype = ctypes.c_long
                info.update(hwnd=hex(h.value or 0), vis=bool(u.IsWindowVisible(h)),
                            iconic=bool(u.IsIconic(h)),
                            rect=(r.left, r.top, r.right, r.bottom),
                            ex=hex(u.GetWindowLongW(h, GWL_EXSTYLE) & 0xFFFFFFFF),
                            layer=(hex(key.value), a.value, fl.value) if ok else None)
            sig = repr(sorted(info.items()))
            if only_if_changed and sig == getattr(self, "_diag_sig", None):
                return
            self._diag_sig = sig
            f = getattr(_install_crash_log, "file", None)
            if f is not None:
                f.write("[diag] %s %s %s\n" % (datetime.now().strftime("%H:%M:%S"), tag, sig))
        except Exception:
            pass

    def collapse(self):
        self.root.withdraw()
        self._circle = CollapseCircle(self.root, "timer", self.restore,
                                      target=(self.root.winfo_x(), self.root.winfo_y()),
                                      pinned=self.cfg.get("widget_pinned", True))
        self.apply_pin()

    def restore(self):
        if self._circle is not None:
            self._circle.destroy()
            self._circle = None
        self.root.deiconify()
        self.apply_pin()
        self.root.lift()

    # -- 고정(📌) / 창 표시 방식 -----------------------------------------
    def toggle_pin(self):
        self.cfg["widget_pinned"] = not self.cfg.get("widget_pinned", True)
        save_config(self.cfg)
        self.apply_pin()

    def apply_pin(self):
        pinned = self.cfg.get("widget_pinned", True)
        self._applied_pin = pinned
        try:
            # 고정 상태를 색으로도 알려준다 (📌=밝음 / 📍=흐림)
            self.canvas.itemconfig(self.pin_btn, text="📌" if pinned else "📍",
                                   fill=self.scheme["fg"] if pinned else self.scheme["muted"])
            self.root.wm_attributes("-topmost", pinned)
        except tk.TclError:
            pass
        if pinned:
            self.root.lift()
        self.notes.apply_pins()
        if self._circle is not None:
            self._circle.set_pinned(pinned)

    def apply_transparency(self):
        """색키 투명 + 전역 투명도를 Win32 로 한 번에 적용한다."""
        alpha = float(self.cfg.get("opacity", 0.97))
        self._applied_alpha = alpha
        try:
            self.root.wm_attributes("-transparentcolor", KEY_COLOR)
            self.root.wm_attributes("-alpha", alpha)
        except tk.TclError:
            pass
        apply_layered(self.root, KEY_COLOR, alpha)

    def apply_scheme(self, name):
        """색 조합을 바꿔 위젯 · 전체 화면에 즉시 반영한다 (저장은 호출부에서)."""
        self.scheme = get_scheme(name)
        self.cfg["scheme"] = name
        c = self.scheme
        self.canvas.itemconfig(self.title, fill=c["muted"])
        self.canvas.itemconfig(self.state_text, fill=c["fg"])
        self.canvas.itemconfig(self.big, fill=c["accent"])
        for t in self.buttons.values():
            self.canvas.itemconfig(t, fill=c["muted"])
        self._layout()   # 배경 다시 그리기 + 캐시 초기화
        if self.fullscreen is not None and self.fullscreen.winfo_exists():
            self.fullscreen.restyle()
        # 색 조합은 시간표·급식·D-Day 창에도 동시에 적용 (사용자 요청)
        for win in (self._tt_win, self._meal_win, getattr(self, "dday_win", None)):
            try:
                if win is not None and win.winfo_exists() and hasattr(win, "refresh"):
                    win.refresh()
            except Exception:
                pass

    def _enforce_z(self):
        """고정 해제 창은 항상 맨 아래로 (Win32 로 강제 — Tk 만으로는 안 되는 환경 보완)."""
        if not self.cfg.get("widget_pinned", True):
            force_bottom(self.root)
        for win in list(self.notes.windows):
            if not win.pinned:
                force_bottom(win)
        for c in list(CIRCLES):
            try:
                if not c.pinned:
                    force_bottom(c)
            except Exception:
                pass

    def open_settings(self):
        if self.settings is not None and self.settings.winfo_exists():
            self.settings.deiconify()   # 최소화(-) 상태였으면 복원
            self.settings.lift()
            self.settings.focus_force()
            return
        self.settings = SettingsWindow(self.root, self)

    def open_fullscreen(self):
        if self.fullscreen is not None and self.fullscreen.winfo_exists():
            return
        self.fullscreen = Fullscreen(self.root, self)

    def quit_app(self):
        self.notes.save_all()
        self.root.destroy()

    # -- 업데이트 ---------------------------------------------------------
    def _render(self):
        """1회 렌더 — 값이 안 바뀐 요소는 다시 그리지 않는다 (전력 절약)."""
        now = datetime.now()
        group = group_for_today(self.cfg.get("groups", []), now.weekday())
        try:
            blocks = sorted_blocks(group["blocks"]) if group and group.get("blocks") else []
        except Exception:
            blocks = []
        sec_of_day = now.hour * 3600 + now.minute * 60 + now.second
        hour12 = bool(self.cfg.get("hour12", False))
        st = compute_status(blocks, sec_of_day // 60, sec_of_day % 60, group is not None, hour12)

        # 색상 (정리 알림: 끝나기 N분 전 노랑, 1분 전 빨강)
        c = self.scheme
        bg = c["bg"]
        warn = False
        urgent = False
        if st["state"] == "in" and st["countdown"] is not None:
            urgent = st["countdown"] <= 60
            warn = st["countdown"] <= int(self.cfg.get("warn_minutes", 5)) * 60
            if urgent:
                bg = c["urgent"]
            elif warn:
                bg = c["warn"]
        if bg != self._last_bg:          # 전력 절약: 변하지 않으면 다시 그리지 않음
            self._last_bg = bg
            self._cur_bg = bg
            self.canvas.itemconfig(self.rect, fill=bg)
            self._apply_chrome("urgent" if urgent else ("warn" if warn else "normal"))

        # 알림음 (상태 전환 시 1회)
        if (warn or urgent) and not self._last_warn and self.cfg.get("sound"):
            self._beep(660, 160)
        self._last_warn = warn or urgent

        big_pre = ""
        # NEIS 오늘 데이터(시간표/급식) — 날짜가 바뀐 경우에만 백그라운드 1회
        ymd = now.strftime("%Y%m%d")
        if self._neis_day != ymd:
            self._neis_refresh()
        subjects = self._tt_subjects
        # [v2.12.20] 쉬는 시간: 다음 수업이 있는지·어느 반인지 (사용자 요청)
        nx = st.get("next_block")
        try:
            cur_b = st.get("block")
            if st["state"] == "gap" and nx is not None:
                sp = next_lesson_spans(blocks, nx, self._my_lesson, hour12)
                if sp:
                    st = dict(st, spans=sp)
            elif (st["state"] == "in" and nx is not None and _period_no(cur_b) is None
                  and cur_b.get("name") != "퇴근"):          # 점심·조회 중
                sp = next_lesson_spans(blocks, nx, self._my_lesson, hour12, with_start=False)
                if sp:
                    st = dict(st, spans=[(fmt_hm(cur_b["end"], hour12), "time"),
                                         (" 종료  ·  ", "t")] + sp)
            # 시간표 창: 교시가 바뀌면 칸 강조를 다시 칠한다
            marks = (ymd, period_marks(blocks, sec_of_day))
            if marks != getattr(self, "_last_marks", None):
                first = getattr(self, "_last_marks", None) is None
                self._last_marks = marks
                ttw = getattr(self, "_tt_win", None)
                if not first and ttw is not None and ttw.winfo_exists():
                    ttw.refresh()
        except Exception:
            pass
        # 수업 준비 알림: 다음 수업이 임박하면 과목을 알려준다
        if st["state"] in ("gap", "before") and st["countdown"] is not None \
                and st["countdown"] <= int(self.cfg.get("prep_minutes", 3)) * 60:
            subj = self._subject_of(nx)
            if subj:
                st = dict(st, title=f"⏰ {subj} 준비")
        if st["countdown"] is not None:
            # 일정 중에도 오늘 날짜를 함께 보여준다 (과목을 알면 함께 표시)
            ttl = st["title"]
            m = re.search(r"(\d+)\s*교시", ttl)
            mine = self._my_lesson(int(m.group(1))) if (m and st["state"] == "in") else None
            if mine is not None:                     # [v2.12.20] 수업 중: 지금 들어간 반
                ttl = f"{ttl} {mine or '공강'}"
            elif m and int(m.group(1)) in subjects:
                ttl = f"{ttl} {subjects[int(m.group(1))]}"
            # [v2.12 디자인] 예전엔 "2026년 12월 4일 (금) · 지금 · 3교시" 를 한 줄에 넣어
            # 기본 크기에서 정작 중요한 '3교시'가 말줄임(…)으로 잘렸다.
            # 날짜는 상단 줄(작게)로 옮기고 이 줄에는 지금 할 일만 크게 보여준다.
            state_str, state_font = ttl, ("Segoe UI", 13, "bold")
            cd = st["countdown"]
            full = fmt_countdown(cd)
            short = f"{cd // 3600}:{(cd % 3600) // 60:02d}" if cd >= 3600 else full
            big_str = full if self._fits_big(full) else short
            big_fill = c["fg_alert"] if (warn or urgent) else c["accent"]
        else:
            # 일정이 끝나면: 날짜(작게) + 현재 시각 (위젯이 좁으면 초를 뺀다)
            state_str, state_font = fmt_date(now), ("Segoe UI", 11, "bold")
            if hour12:
                big_pre = "오전" if now.hour < 12 else "오후"
                full = f"{now.hour % 12 or 12}:{now.minute:02d}:{now.second:02d}"
                short = f"{now.hour % 12 or 12}:{now.minute:02d}"
            else:
                full = f"{now.hour:02d}:{now.minute:02d}:{now.second:02d}"
                short = f"{now.hour:02d}:{now.minute:02d}"
            big_str = full if self._fits_big(full, big_pre) else short
            big_fill = c["accent"]
        hdr = self._header_text(now, st["countdown"] is not None)
        if hdr != getattr(self, "_last_hdr", None):
            self._last_hdr = hdr
            f = tkfont.Font(family="Segoe UI", size=10, weight="bold")
            max_px = max(40, self.w - 154)   # 핀은 왼쪽 위 — 오른쪽은 ○⛶✕ 만
            t = hdr
            if f.measure(t) > max_px:
                while t and f.measure(t + "…") > max_px:
                    t = t[:-1]
                t += "…"
            self.canvas.itemconfig(self.title, text=t)
        if (state_str, state_font) != self._last_state:
            self._last_state = (state_str, state_font)
            # 폭이 좁으면 말줄임표로 줄인다
            t = state_str
            max_px = self.w - 40
            if _measure(t, state_font) > max_px:
                while t and _measure(t + "…", state_font) > max_px:
                    t = t[:-1]
                t += "…"
            self.canvas.itemconfig(self.state_text, text=t, font=state_font)
        if (big_pre, big_str, big_fill) != self._last_big:
            self._last_big = (big_pre, big_str, big_fill)
            self.canvas.itemconfig(self.big, text=big_str, fill=big_fill)
            self._place_big(big_pre, big_fill)
        # 하루 진행 막대 (출근~퇴근) — 값이 안 바뀌면 다시 그리지 않음
        dp = day_progress(blocks, sec_of_day)
        day_label = f"일한 {fmt_hm_dur(dp['worked'])} · 남은 {fmt_hm_dur(dp['left'])}" if dp else ""
        frac = None
        if dp and (dp["worked"] + dp["left"]) > 0:
            frac = dp["worked"] / (dp["worked"] + dp["left"])
        mode = "urgent" if urgent else ("warn" if warn else "normal")
        cache_key = (tuple(st["spans"]), mode, day_label, round((frac or 0.0) * 100))
        if cache_key != self._line_cache:
            self._line_cache = cache_key
            self._render_line(st["spans"], mode, day_label, frac)

        if getattr(self, "fullscreen", None) is not None and self.fullscreen.winfo_exists():
            self.fullscreen.update(st)

        # 고정 해제 창은 항상 맨 아래에 유지 (4초마다 강제 — 자주 하면 전력 낭비)
        self._lower_cnt = getattr(self, "_lower_cnt", 0) + 1
        if self._lower_cnt % 4 == 0:
            self._enforce_z()

        # Ctrl+Alt+P: 위젯 고정/해제 (다른 창에 완전히 가려도 되살아나는 길)
        if key_down(0x11) and key_down(0x12) and key_down(0x50):
            if not self._hotkey_latched:
                self._hotkey_latched = True
                self.toggle_pin()
        else:
            self._hotkey_latched = False

        # 전력 절약: 평소 1초마다 갱신, 동그라미로 접혀 있으면 4초마다
    def tick(self):
        """1초 주기(축소 동그라미 4초) — 렌더 후 다음 틱을 예약한다.

        [v2.12 버그 수정] 예전엔 _render() 에서 예외가 한 번이라도 나면 다음 틱 예약까지
        건너뛰어 타이머가 그 자리에서 영원히 멈췄다. 이제 무슨 일이 있어도 다음 틱을 예약한다.
        또 '다음 초가 바뀌는 순간' 에 맞춰 예약해 초가 가끔 2칸씩 건너뛰던 현상을 없앴다."""
        try:
            self._render()
        except Exception:
            try:
                f = getattr(_install_crash_log, "file", None)
                if f is not None:
                    f.write("[render]\n")
                    f.write(_fmt_exc() + chr(10))
            except Exception:
                pass
            self._line_cache = self._last_state = self._last_big = None   # 다음 틱에 전부 다시 그림
        # [v2.12.13] 위젯 창 상태 변화 기록 (30초마다 확인, 바뀐 경우만 기록)
        try:
            _now = datetime.now().timestamp()
            if _now - getattr(self, "_diag_ts", 0.0) >= 30:
                self._diag_ts = _now
                self._diag("tick", only_if_changed=True)
        except Exception:
            pass
        # [v2.12.9] 바로가기를 다시 눌렀을 때 — 창을 스스로 제자리에 다시 띄운다
        try:
            ev = getattr(self, "_show_event", None)
            if ev and ev[0].WaitForSingleObject(ev[1], 0) == 0:     # WAIT_OBJECT_0
                self.bring_to_front()
        except Exception:
            pass
        # 무음 변경 감지 — 1시간 1회 조용히 재조회 (전력 영향 없음)
        try:
            if (self.cfg.get("neis") or {}).get("teacher") and \
                    datetime.now().timestamp() - getattr(self, "_tw_check_ts", 0.0) > 3600:
                self._tw_check_ts = datetime.now().timestamp()
                self._neis_refresh(force=True)
        except Exception:
            pass
        if getattr(self, "_circle", None) is not None:
            delay = 4000
        else:
            delay = 1000 - datetime.now().microsecond // 1000 + 15   # 다음 초 경계 직후
        self.root.after(delay, self.tick)

    def _nearest_dday(self, today):
        """가장 가까운(오늘 포함, 지나지 않은) D-Day → (제목, 남은 일수) 또는 None.
        [v2.12] README 의 '위젯 상단 D-Day 칩(📅D-40)' 이 코드에서 빠져 있던 것을 복구."""
        store = getattr(self, "dday_store", None)
        if store is None:
            return None
        best = None
        for it in list(getattr(store, "items", []) or []):
            try:
                n = days_until(str(it.get("date", "")), today)
            except Exception:
                continue
            if n >= 0 and (best is None or n < best[1]):
                best = (str(it.get("title") or "").strip(), n)
        return best

    def _header_text(self, now, counting):
        """상단 줄: 수업 중이면 '12월 4일 (금)', 아니면 'SSTW' + 가장 가까운 D-Day."""
        base = (f"{now.month}월 {now.day}일({DAYS_KR[now.weekday()]})"
                if counting else "⏰ SSTW")
        dd = self._nearest_dday(now.date())
        if dd:
            # 'D-34' 를 제목보다 앞에 — 폭이 좁아 잘려도 남은 일수는 보이게
            title, n = dd
            base += f" · {dday_text(n)}" + (f" {title}" if title else "")
        return base

    def _place_big(self, pre, fill):
        """큰 글씨와 오전/오후 접두어(작은 글씨)를 가운데 정렬로 배치한다."""
        y = int(self.h * 0.50)
        tw = self.big_font.measure(self.canvas.itemcget(self.big, "text"))
        if pre:
            self.pre_font.configure(size=max(10, int(int(self.big_font.cget("size")) * 0.38)))
            pw = self.pre_font.measure(pre)
            total = pw + 12 + tw
            x0 = (self.w - total) / 2
            self.canvas.itemconfig(self.big_prefix, text=pre, fill=fill)
            self.canvas.coords(self.big_prefix, x0 + pw / 2, y)
            self.canvas.coords(self.big, x0 + pw + 12 + tw / 2, y)
        else:
            self.canvas.itemconfig(self.big_prefix, text="")
            self.canvas.coords(self.big, self.w / 2, y)

    def _render_line(self, spans, mode, day_label="", frac=None):
        """하루 진행 막대(전용 행) + 줄글 + 시각 강조색 렌더링."""
        c = self.scheme
        for i in self._line_items:
            self.canvas.delete(i)
        self._line_items = []
        # 하루 진행 막대 — 진행 시간만큼 채워지는 바 (글자와 겹치지 않는 별도 행)
        if frac is not None:
            x0, x1 = 20, self.w - 20
            y = self.h - 52
            track = self.canvas.create_rectangle(x0, y - 3, x1, y + 3,
                                                 fill=c["track"], outline="")
            fill_w = max(0.0, min(1.0, frac)) * (x1 - x0)
            bar = self.canvas.create_rectangle(x0, y - 3, x0 + fill_w, y + 3,
                                               fill=c["accent"], outline="")
            self._line_items += [track, bar]
        time_col = c["fg_alert"] if mode != "normal" else c["time"]
        text_col = c["muted"] if mode == "normal" else (c["text_warn"] if mode == "warn" else c["text_urgent"])
        cls_col = c["accent"] if mode == "normal" else time_col
        spans = fit_spans(spans, self.w - 40, self.line_font.measure)
        widths = [self.line_font.measure(t) for t, _ in spans]
        # 하루 진행 글씨: 줄글과 겹치면 생략
        if day_label and sum(widths) + self.line_font.measure(day_label) + 16 <= self.w - 40:
            self._line_items.append(
                self.canvas.create_text(self.w - 20, self.h - 40, text=day_label, anchor="e",
                                        fill=text_col, font=self.line_font))
        x = 20
        for (text, kind), wd in zip(spans, widths):
            col = time_col if kind == "time" else (cls_col if kind == "class" else text_col)
            item = self.canvas.create_text(x, self.h - 40, text=text, anchor="w",
                                           fill=col, font=self.line_font)
            self._line_items.append(item)
            x += wd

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

class NeisWindow(tk.Toplevel):
    """오늘 시간표 / 오늘 급식 — 메모·D-Day 와 같은 위젯 스타일 창."""

    def __init__(self, parent, widget, mode):
        super().__init__(parent)
        self.widget = widget
        self.mode = mode
        self.overrideredirect(True)
        self.pinned = True
        c = widget.scheme
        self.configure(bg=c["bg"], highlightbackground=c["track"],
                       highlightthickness=1)
        try:
            self.attributes("-topmost", True)
        except Exception:
            pass
        win_w = 430 if mode == "tt" else 330
        self._win_w = win_w
        # 메모처럼 '타이머 바로 아래'에 뜨게 (사용자 요청) — 시간표·급식 모두
        try:
            wroot = self.widget.root
            px, py = wroot.winfo_x(), wroot.winfo_y()
            ph = wroot.winfo_height()
        except Exception:
            px, py, ph = 80, 200, 200
        wy = py + ph + 8                       # 타이머 바로 아래 (같은 왼쪽 정렬)
        if mode == "meal":
            # 급식도 타이머 아래 흐름 — 시간표가 떠 있으면 그 아래에 쌓기
            ttwin = getattr(self.widget, "_tt_win", None)
            try:
                if ttwin is not None and ttwin.winfo_exists() and ttwin.winfo_ismapped():
                    wy = ttwin.winfo_y() + ttwin.winfo_height() + 8
            except Exception:
                pass
        wx = px
        # 모니터는 위젯이 있는 모니터 기준 (듀얼 모니터 — 주 모니터로 끌려감 방지)
        mx, my, mw, mh = _monitor_rect_for(px + win_w // 2, py + 30)
        if wy + 300 > my + mh - 8:      # 아래가 화면 밖이면 타이머 위로
            wy = max(my + 8, py - 308)
        wx = max(mx + 8, min(wx, mx + mw - win_w - 8))
        # 창 위치 기억 — 사용자가 옮긴 곳에서 다시 열린다 (사용자 요청)
        # [v2.12.20] 단, 타이머와 같은 모니터일 때만 — 타이머를 옮겼으면 타이머 근처로 (사용자 요청)
        saved = ((self.widget.cfg.get("win_pos") or {}).get(mode) or [])
        if len(saved) == 2:
            sx, sy = int(saved[0]), int(saved[1])
            smx, smy, smw, smh = _monitor_rect_for(sx + win_w // 2, sy + 20)
            if smx <= sx <= smx + smw - 40 and smy <= sy <= smy + smh - 40 \
                    and (smx, smy, smw, smh) == (mx, my, mw, mh):
                wx, wy = sx, sy
        self._last_xy = None
        self._save_job = None
        self.geometry(f"{win_w}x300+{wx}+{wy}")
        self.bind("<Configure>", self._on_move)
        self.resizable(False, False)

        # -- 헤더 (📌 고정 / 드래그 이동 / ✕ 닫기) --
        self.header = tk.Frame(self, bg=c["track"], height=32)
        self.header.pack(fill="x")
        self.header.pack_propagate(False)
        self.pin_lbl = tk.Label(self.header, text="📌", bg=c["track"], fg=c["fg"],
                                font=("Segoe UI", 11), cursor="hand2", padx=4)
        self.pin_lbl.pack(side="left", fill="y")
        self.pin_lbl.bind("<Button-1>", self._toggle_pin)
        self.head_lbl = tk.Label(self.header, text="🗓 이번 주 시간표" if mode == "tt" else "🍚 오늘 급식",
                                 bg=c["track"], fg=c["fg"],
                                 font=("Segoe UI", 10, "bold"), padx=4)
        self.head_lbl.pack(side="left", fill="y")
        x_lbl = tk.Label(self.header, text="✕", bg=c["track"], fg=c["muted"],
                         font=("Segoe UI", 11), cursor="hand2", padx=10)
        x_lbl.pack(side="right", fill="y")
        x_lbl.bind("<Button-1>", lambda e: self.destroy())
        for w in (self.header, self.head_lbl):
            w.bind("<Button-1>", self._drag_start)
            w.bind("<B1-Motion>", self._drag_move)
        self._dx = self._dy = 0

        # 시간표 보기 전환: 내 학급 / 내 수업(교사) — 내 수업 등록이 있으면 기본은 교사 뷰
        self.view = tk.StringVar(
            value="mine" if (widget.cfg.get("neis") or {}).get("mine") else "class")
        self.seg = tk.Frame(self, bg=c["bg"])
        self.seg.pack(fill="x", padx=10, pady=(4, 0))
        for val, label in (("class", "내 학급"), ("mine", "내 수업")):
            b = tk.Button(self.seg, text=label, font=("Segoe UI", 9), bd=0,
                          relief="flat", padx=10,
                          command=lambda v=val: self._switch_view(v))
            b.pack(side="left", padx=(0, 6))

        self.tt_frame = tk.Frame(self, bg=c["bg"])
        self.body = tk.Label(self, text="가져오는 중…", justify="left", anchor="nw",
                             font=("Segoe UI", 11), bg=c["bg"], fg=c["fg"],
                             padx=12, pady=8)
        self.body.pack(fill="both", expand=True)
        self.hint = tk.Label(self, text="", font=("Segoe UI", 8), bg=c["bg"],
                             fg=c["muted"], padx=12)
        self.hint.pack(fill="x", pady=(0, 8))
        if mode != "tt":
            self.seg.pack_forget()
        self._style_seg()
        self.refresh()

    def _on_move(self, e):
        """창 위치를 기억 — 닫았다가 다시 열 때 같은 위치에서 (사용자 요청)."""
        if e.widget is not self:
            return
        xy = (self.winfo_x(), self.winfo_y())
        if xy == getattr(self, "_last_xy", None):
            return
        self._last_xy = xy
        try:
            self.widget.cfg.setdefault("win_pos", {})[self.mode] = [xy[0], xy[1]]
            if self._save_job:
                try:
                    self.after_cancel(self._save_job)
                except Exception:
                    pass
            self._save_job = self.after(600, lambda: save_config(self.widget.cfg))
        except Exception:
            pass

    def _toggle_pin(self, _e=None):
        self.pinned = not self.pinned
        try:
            self.attributes("-topmost", self.pinned)
        except Exception:
            pass
        self.pin_lbl.config(text="📌" if self.pinned else "📍")
        if self.pinned:
            self.lift()

    def _style_seg(self):
        c = self.widget.scheme
        for b in self.seg.winfo_children():
            on = b.cget("text") == ("내 학급" if self.view.get() == "class" else "내 수업")
            b.config(bg=c["accent"] if on else c["track"],
                     fg=c["on_accent"] if on else c["muted"])

    def _switch_view(self, v):
        self.view.set(v)
        self._style_seg()
        self.refresh()

    def _drag_start(self, e):
        self._dx, self._dy = e.x_root - self.winfo_x(), e.y_root - self.winfo_y()

    def _drag_move(self, e):
        self.geometry(f"+{e.x_root - self._dx}+{e.y_root - self._dy}")

    def refresh(self):
        # ⑥ 오프라인 캐시 표시 — 제목에 출처를 남긴다
        try:
            note = getattr(self.widget, "_neis_note", "")
            base = "급식/시간표"
            self.title(base + (f"  ·  {note}" if note else ""))
        except Exception:
            pass
        w = self.widget
        c = w.scheme
        try:   # 색 조합을 창 전체에 즉시 반영 (사용자 요청: 3창 동시 테마)
            self.config(bg=c["bg"])
            self.header.config(bg=c["track"])
            for ch in self.header.winfo_children():
                ch.config(bg=c["track"])
            self.body.config(bg=c["bg"], fg=c["fg"])
            self.hint.config(bg=c["bg"], fg=c["muted"])
        except Exception:
            pass
        if self.mode == "tt":
            self._render_week(c)
        else:
            if not self.body.winfo_ismapped():
                self.tt_frame.pack_forget()
                self.body.pack(fill="both", expand=True, before=self.hint)
            ymd = datetime.now().strftime("%Y%m%d")
            if w._neis_day != ymd:
                self.body.config(text="가져오는 중…")
                w._neis_refresh()
                return
            if not w._meal_data:
                self.body.config(text="오늘은 급식 정보가 없어요")
                return
            parts = []
            for name, menu in w._meal_data:
                nm = str(name).split("@")[0].strip()   # "중식@1" → "중식" (사용자 요청)
                parts.append(f"■ {nm}" + chr(10) + menu)
            self.body.config(text=chr(10) + chr(10).join(parts))
            n = w.cfg.get("neis") or {}
            self.hint.config(text=f"{n.get('name', '')} · 오늘 급식")

    def _cur_period_num(self):
        """지금 교시 번호 (사용자 시간표 기준) — 표에서 칸을 칠하려고 (사용자 요청)."""
        try:
            return self.widget._period_marks()[0]
        except Exception:
            pass
        try:
            import re as _re
            now = datetime.now()
            if now.weekday() > 4:
                return None
            hm = now.strftime("%H:%M")
            for g in self.widget.cfg.get("groups") or []:
                days = g.get("days") or []
                if now.weekday() not in days:
                    continue
                for blk in g.get("blocks") or []:
                    if str(blk.get("start", "")) <= hm <= str(blk.get("end", "")):
                        m = _re.search(r"(\d+)\s*교시", str(blk.get("name", "")))
                        if m:
                            return int(m.group(1))
        except Exception:
            pass
        return None

    def _render_week(self, c):
        """월~금 5일 시간표 격자 — 오늘 강조, 내 학급/내 수업 전환."""
        w = self.widget
        n = w.cfg.get("neis") or {}
        for ch in self.tt_frame.winfo_children():
            ch.destroy()
        if not self.tt_frame.winfo_ismapped():
            self.body.pack_forget()
            self.tt_frame.pack(fill="both", expand=True, before=self.hint)
        mine_mode = self.view.get() == "mine"
        msg = None
        if mine_mode and not (n.get("mine") or n.get("teacher")):
            msg = ("학교 정보 설정에서 교사 이름을 입력하고" + chr(10) +
                   "[🔍 시간표 자동 찾기]를 누르면 내 시간표로 볼 수 있어요")
        ymd = datetime.now().strftime("%Y%m%d")
        days = neis._week_range(ymd)
        week = w._teacher_week if mine_mode else w._tt_week
        if mine_mode:
            week = w._filter_week(week)   # 칩 기준 필터 — 매치 0이면 생략 (빈 표 방지)
        # 데이터가 이미 있으면(자동 찾기 직후 등) 바로 그린다 — '가져오는 중'에 멈추지 않도록
        if msg is None and w._neis_day != ymd and not any(week.get(d) for d in days):
            msg = "가져오는 중…"
        if msg is None and not any(week.get(d) for d in days):
            msg = ("이번 주 시간표가 아직 없어요" + chr(10) +
                   "(방학이거나 아직 등록 전일 수 있어요)")
        if msg is not None:
            tk.Label(self.tt_frame, text=msg, justify="left", anchor="w",
                     font=("Segoe UI", 10), bg=c["bg"], fg=c["fg"],
                     padx=8, pady=8).pack(fill="x")
            self.body.config(text=msg)   # 미러 (테스트/호환)
            if w._neis_day != ymd:
                w._neis_refresh()
            return
        maxp = 0
        for d in days:
            dd = week.get(d) or {}
            if mine_mode:
                maxp = max(maxp, max((_as_int(p) for p, _s, _c in dd), default=0))
            else:
                maxp = max(maxp, max((_as_int(k) for k in dd.keys()), default=0))
        lunch = maxp >= 5    # 4·5교시 사이 점심시간 (사용자 요청)
        # [v2.12.20] 지금 교시 = 칸 채움, 쉬는 시간이면 다음 교시 = 칸 테두리 (사용자 요청)
        try:
            cur_p, next_p = w._period_marks()
        except Exception:
            cur_p, next_p = self._cur_period_num(), None
        # 구분선: 프레임 배경(track)이 1px 틈으로 보이는 격자 (사용자 요청)
        grid = tk.Frame(self.tt_frame, bg=c["track"])
        grid.pack(fill="both", expand=True, padx=6, pady=(2, 6))
        for ci, lab in enumerate(["", "월", "화", "수", "목", "금"]):
            is_today = ci >= 1 and days[ci - 1] == ymd
            tk.Label(grid, text=lab, font=("Segoe UI", 9, "bold"),
                     bg=c["accent"] if is_today else c["bg"],
                     fg=c["on_accent"] if is_today else c["muted"],
                     padx=2, pady=2).grid(row=0, column=ci, sticky="nsew",
                                          padx=1, pady=1)
        for p in range(1, max(maxp, 1) + 1):
            row = p + 1 + (1 if lunch and p > 4 else 0)
            row_hi = p in (cur_p, next_p) and ymd in days
            tk.Label(grid, text=f"{p}교시",
                     font=("Segoe UI", 8, "bold") if row_hi else ("Segoe UI", 8),
                     bg=c["bg"], fg=c["accent"] if row_hi else c["muted"], width=5
                     ).grid(row=row, column=0, sticky="nsew", padx=1, pady=1)
            for ci, d in enumerate(days, start=1):
                dd = week.get(d) or {}
                chg = mine_mode and (d, p) in (getattr(w, "_tt_changed", None) or ())
                if mine_mode:
                    its = [(subj, cls) for pp, subj, cls in dd if _as_int(pp) == p]
                    txt = _merge_period(its)       # 남는 게 여럿이면 한 줄 병합
                    if chg and not txt:
                        txt = "(빠짐)"               # 교체로 내 수업이 빠진 칸
                else:
                    txt = dd.get(p, "") or dd.get(str(p), "")
                # 지금 교시 = 배경 강조 (사용자 요청: 목요일 3교시면 딱 그 칸)
                now_hi = (cur_p is not None and d == ymd and p == cur_p)
                next_hi = (next_p is not None and d == ymd and p == next_p)
                cell = tk.Label(grid, text=txt,
                         font=("Segoe UI", 8, "bold") if (chg or now_hi or next_hi) else ("Segoe UI", 8),
                         wraplength=80,
                         justify="center",
                         bg=c["accent"] if now_hi else (c["track"] if chg else c["bg"]),
                         fg=c["on_accent"] if now_hi else (c["accent"] if (chg or next_hi) else c["fg"]),
                         padx=1, pady=2)
                if next_hi:      # 테두리만 — 크기가 같도록 안쪽 여백을 그만큼 줄인다
                    cell.configure(highlightthickness=2, highlightbackground=c["accent"],
                                   highlightcolor=c["accent"], padx=0, pady=0)
                    cell._sstw_mark = "next"
                elif now_hi:
                    cell._sstw_mark = "now"
                cell.grid(row=row, column=ci, sticky="nsew", padx=1, pady=1)
        if lunch:    # 점심시간 막대 (4·5교시 사이 — 가로로 긴 막대, 사용자 요청)
            tk.Label(grid, text="🍚 점심시간", font=("Segoe UI", 8),
                     bg=c["track"], fg=c["muted"], pady=2
                     ).grid(row=6, column=0, columnspan=6, sticky="nsew",
                            padx=1, pady=1)
        for ci in range(6):
            grid.columnconfigure(ci, weight=1)
        # 텍스트 미러 (테스트/호환 — 격자가 진짜 UI)
        lines = []
        for d in days:
            dd = week.get(d) or {}
            if mine_mode:
                for pp, subj, cls in dd:
                    lines.append(f"{d[-4:]} {pp}교시 {subj} ({cls})")
            else:
                for pp in sorted(dd):
                    lines.append(f"{d[-4:]} {pp}교시 {dd[pp]}")
        self.body.config(text=chr(10).join(lines))
        # 세로 길이를 내용에 맞게 줄인다 (빈 공간 X — 사용자 요청)
        need = 32 + 34 + (maxp + 1) * 24 + 46 + (26 if lunch else 0)
        self.geometry(f"{self._win_w}x{max(240, min(340, need))}")
        extra = ""
        if mine_mode and getattr(w, "_tt_changed", None):
            extra = f" · ★ 변경·교체 {len(w._tt_changed)}곳"
        self.hint.config(text=f"{n.get('name', '')} · " +
                              ("내 수업" if mine_mode else
                               f"{n.get('grade', '')}학년 {n.get('cls', '')}반") + extra)

    def _reload(self):
        self.widget._neis_refresh(force=True)
        self.refresh()


class _MONINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
                ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]


def _monitor_rect_for(x, y):
    """(x, y) 점이 속한 모니터의 전체 영역 (left, top, w, h) — 듀얼 모니터 대응."""
    try:
        pt = wintypes.POINT(int(x), int(y))
        hmon = ctypes.windll.user32.MonitorFromPoint(pt, 2)  # DEFAULTTONEAREST
        mi = _MONINFO()
        mi.cbSize = ctypes.sizeof(_MONINFO)
        if not ctypes.windll.user32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
            raise OSError
        r = mi.rcMonitor
        return r.left, r.top, r.right - r.left, r.bottom - r.top
    except Exception:
        u32 = ctypes.windll.user32
        return 0, 0, u32.GetSystemMetrics(0), u32.GetSystemMetrics(1)


class Fullscreen(tk.Toplevel):
    def __init__(self, parent, widget):
        super().__init__(parent)
        self.widget = widget
        self.overrideredirect(True)
        self.wm_attributes("-topmost", True)
        c = widget.scheme
        bg = c["fs_bg"]
        self.configure(bg=bg)
        # 전체화면은 '위젯이 놓인 모니터' 에서! (듀얼 모니터 — 사용자 요청)
        wroot = widget.root
        px = wroot.winfo_x() + max(wroot.winfo_width(), 40) // 2
        py = wroot.winfo_y() + 30
        mx, my, sw, sh = _monitor_rect_for(px, py)
        self.geometry(f"{sw}x{sh}+{mx}+{my}")
        apply_layered(self, None, 1.0)   # 색키 없이 전역 투명도만 (Win32 통합 적용)

        self.title_lbl = tk.Label(self, text="", fg=c["muted"], bg=bg,
                                  font=("Segoe UI", 24, "bold"))
        self.title_lbl.pack(pady=(sh // 6, 10))
        big_row = tk.Frame(self, bg=bg)
        big_row.pack()
        self.pre_lbl = tk.Label(big_row, text="", fg=c["accent"], bg=bg,
                                font=("Segoe UI", 52, "bold"))
        self.pre_lbl.pack(side="left", padx=(0, 18))
        self.big_lbl = tk.Label(big_row, text="--:--", fg=c["accent"], bg=bg,
                                font=("Segoe UI", 150, "bold"))
        self.big_lbl.pack(side="left")
        self.line_font = tkfont.Font(family="Segoe UI", size=18)
        self._line_items = []
        self._line_cache = None
        self._last_mode = ()      # 전력 절약용 배경 캐시
        self.line_canvas = tk.Canvas(self, height=44, bg=bg, highlightthickness=0)
        self.line_canvas.pack(fill="x")
        self.hint_lbl = tk.Label(self, text="아무 곳이나 누르거나 Esc 를 누르면 닫혀요", fg=c["hint"],
                                 bg=bg, font=("Segoe UI", 11))
        self.hint_lbl.pack(side="bottom", pady=30)

        self.bind("<Escape>", lambda e: self.destroy())
        self.bind("<Button-1>", lambda e: self.destroy())
        self.focus_force()

    def update(self, st):  # noqa: A003 - tk 시그니처와 충돌 피하기 위한 이름 유지
        c = self.widget.scheme
        hour12 = bool(self.widget.cfg.get("hour12", False))
        if st["countdown"] is not None:
            self.title_lbl.config(text=st["title"], font=("Segoe UI", 24, "bold"))
            self.pre_lbl.config(text="")
            self.big_lbl.config(text=fmt_countdown(st["countdown"]))
        else:
            now = datetime.now()
            self.title_lbl.config(text=fmt_date(now), font=("Segoe UI", 20, "bold"))
            self.pre_lbl.config(text=("오전" if now.hour < 12 else "오후") if hour12 else "")
            h12 = (now.hour % 12 or 12) if hour12 else now.hour
            self.big_lbl.config(text=f"{h12}:{now.minute:02d}:{now.second:02d}")
        bg, mode = c["fs_bg"], "normal"
        if st["state"] == "in" and st["countdown"] is not None:
            if st["countdown"] <= 60:
                bg, mode = c["urgent"], "urgent"
            elif st["countdown"] <= int(self.widget.cfg.get("warn_minutes", 5)) * 60:
                bg, mode = c["warn"], "warn"
        if (bg, mode) != self._last_mode:   # 전력 절약: 변하지 않으면 다시 설정하지 않음
            self._last_mode = (bg, mode)
            self.configure(bg=bg)
            for w in (self.title_lbl, self.big_lbl, self.line_canvas, self.hint_lbl):
                w.config(bg=bg)
        cache_key = (tuple(st["spans"]), mode)
        if cache_key != self._line_cache:
            self._line_cache = cache_key
            self._render_line(st["spans"], mode)

    def restyle(self):
        """색 조합 변경을 전체 화면에 즉시 반영한다."""
        c = self.widget.scheme
        self.title_lbl.config(fg=c["muted"])
        self.big_lbl.config(fg=c["accent"])
        self.hint_lbl.config(fg=c["hint"])
        self._last_mode = ()
        self._line_cache = None

    def _render_line(self, spans, mode):
        c = self.widget.scheme
        for i in self._line_items:
            self.line_canvas.delete(i)
        self._line_items = []
        time_col = c["fg_alert"] if mode != "normal" else c["time"]
        text_col = c["muted"] if mode == "normal" else (c["text_warn"] if mode == "warn" else c["text_urgent"])
        widths = [self.line_font.measure(t) for t, _ in spans]
        fw = self.winfo_width() if self.winfo_width() > 1 else self.winfo_screenwidth()
        x = max(0, (fw - sum(widths)) / 2)   # [v2.12.21] 전체화면이 놓인 모니터 폭 기준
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
        # 일반 창처럼 동작 (항상 위 고정 아님 — 사용자 요청)
        # [v2.12.20] 타이머 옆(같은 모니터)에 연다 — 예전엔 위치를 정하지 않아 Windows 가
        # 주 모니터에 띄웠다 (타이머는 보조 모니터에 있는데 — 사용자 요청)
        try:
            from resize import place_beside, win_rect
            x, y = place_beside(win_rect(widget.root), 620, 640 + 40,
                                self.winfo_screenwidth(), self.winfo_screenheight())
            self.geometry(f"620x640+{x}+{y}")
        except Exception:
            self.geometry("620x640")   # 설정창 축소 (내용에 맞게 — 사용자 요청)
        self.resizable(False, False)
        try:
            self.iconbitmap(widget.root.wm_iconbitmap())  # 부모 아이콘 상속 시도
        except Exception:
            pass

        self.row_entries = []
        # 편집 중인 요일별 시간표 그룹 (저장 전까지는 사본만 다룸)
        self.groups = json.loads(json.dumps(self.widget.cfg.get("groups", [])))
        if not self.groups:
            # [v2.12.5 버그 수정] 첫 설치는 그룹이 0개 → '시간표 만들기'·이름 바꾸기 등이
            # groups[0] 에서 IndexError (crash.log 실측: generate line 2307).
            # 일정이 빈 그룹 하나(월~금)로 시작한다 — 내용은 여전히 공백.
            self.groups = [{"name": "기본 시간표", "days": [0, 1, 2, 3, 4], "blocks": []}]
        self.group_idx = 0

        nb = ttk.Notebook(self)

        self.tab_table = ttk.Frame(nb)
        self.tab_gen = ttk.Frame(nb)
        self.tab_opts = ttk.Frame(nb)
        self.tab_school = ttk.Frame(nb)
        self.tab_update = ttk.Frame(nb)
        nb.add(self.tab_table, text="  시간표  ")
        nb.add(self.tab_gen, text="  하루 자동 생성  ")
        nb.add(self.tab_opts, text="  설정  ")
        nb.add(self.tab_school, text="  학교 정보  ")
        nb.add(self.tab_update, text="  업데이트  ")

        self._build_table_tab()
        self._build_gen_tab()
        self._build_opts_tab()
        self._build_school_tab()
        self._build_update_tab()

        # 오늘 요일의 시간표를 먼저 보여줌
        tg = group_for_today(self.groups, datetime.now().weekday())
        self._load_group(self.groups.index(tg) if tg else 0)

        bar = tk.Frame(self, bg="#f4f5f8")
        # 취소/저장은 아래쪽 — pack 순서상 bar 를 먼저(side=bottom) 선언
        bar.pack(side="bottom", fill="x", padx=10, pady=(0, 12))
        tk.Button(bar, text="적용", command=self.save, bg=self.widget.scheme["accent"],
                  fg=self.widget.scheme["on_accent"],
                  font=("Segoe UI", 10, "bold"), width=12, bd=0, padx=10, pady=6).pack(side="right")
        tk.Button(bar, text="취소", command=self.destroy,
                  font=("Segoe UI", 10), width=12, bd=0, padx=10, pady=6).pack(side="right", padx=6)
        nb.pack(fill="both", expand=True, padx=10, pady=10)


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
        self._btn(grow, "＋ 새 그룹", self.add_group).pack(side="left", padx=2)
        self._btn(grow, "이름 바꾸기", self.rename_group).pack(side="left", padx=2)
        self._btn(grow, "그룹 삭제", self.del_group).pack(side="left", padx=2)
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
        tk.Button(btns, text="🗑 이 그룹 일정 삭제", command=self.clear_current_group,
                  relief="groove", bg="#f7e0e0", fg="#b23a48",
                  activebackground="#eecccc", font=("Segoe UI", 9, "bold")).pack(side="left")
        tk.Label(btns, text="※ 교시 사이 쉬는 시간은 자동으로 계산돼요",
                 fg="#8a8f9e", font=("Segoe UI", 8)).pack(side="right")

        self.scroll = tk.Frame(f)
        self.scroll.pack(fill="both", expand=True)
        self._rebuild_rows()

    # -- 그룹 / 행 편집 도우미 ----------------------------------------------
    def _refresh_combo(self):
        self.group_combo["values"] = [g.get("name", "") for g in self.groups]
        # 빈 시간표(첫 설치)에서도 안전 — 목록이 없으면 선택을 만들지 않는다 (점검 발견)
        if self.groups:
            self.group_combo.current(self.group_idx)

    def _collect_rows(self):
        rows = []
        hour12 = bool(self.widget.cfg.get("hour12", False))
        for ent in self.row_entries:
            _, e_name, e_start, e_end = ent[:4]
            ampm_s = ent[4] if len(ent) > 4 else None
            ampm_e = ent[5] if len(ent) > 5 else None
            name = e_name.get().strip()
            s = e_start.get().strip()
            e = e_end.get().strip()
            if not name and not s and not e:
                continue
            if not s and not e:
                continue
            # 오전/오후 콤보가 있으면 언제나 반영 (24시간 모드로 바뀌어도 유실 방지)
            if ampm_s is not None:
                s = _to24(s, ampm_s.get())
                e = _to24(e, ampm_e.get())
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
        # 화면에 남은 구 그룹의 행이 다음 그룹에 덮어쓰이는 치명적 버그 방지 —
        # collect 하기 전에 행 잔류를 없앤다
        self.row_entries = []
        self._load_group(min(self.group_idx, len(self.groups) - 1))

    def clear_current_group(self):
        """지금 펼쳐 있는 그룹의 일정(행)만 삭제 — 그룹·요일 설정은 남는다."""
        if not (0 <= self.group_idx < len(self.groups)):
            return
        g = self.groups[self.group_idx]
        n = len(g.get("blocks", []))
        if not n:
            messagebox.showinfo("이 그룹 일정 삭제", f"'{g.get('name', '')}'에는 일정이 없어요",
                                parent=self)
            return
        if not messagebox.askyesno("이 그룹 일정 삭제",
                                   f"'{g.get('name', '')}' 일정 {n}개를 삭제할까요? (그룹과 요일 설정은 남아있어요)",
                                   parent=self):
            return
        g["blocks"] = []
        self.row_entries = []   # UI 행을 먼저 비워야 _load_group 이 빈 값을 다시 저장하지 않는다
        self._load_group(self.group_idx)

    def _rebuild_rows(self):
        for child in self.rows_frame.winfo_children():
            child.destroy()
        self.row_entries = []
        # 빈 시간표(첫 설치) — 안전 가드 + 안내 (점검 발견)
        if not self.groups:
            tk.Label(self.rows_frame,
                     text="아직 시간표가 없어요 — 위 '＋ 새 그룹'으로 시작해 주세요",
                     fg="#8a8f9e", font=("Segoe UI", 9)).pack(anchor="w", pady=8)
            return
        for b in self.groups[self.group_idx]["blocks"]:
            self._make_row(b.get("name", ""), b.get("start", ""), b.get("end", ""))

    def _make_row(self, name, start, end):
        row = tk.Frame(self.rows_frame)
        row.pack(fill="x", pady=2)
        e_name = tk.Entry(row, width=24, font=("Segoe UI", 10))
        e_name.insert(0, name)
        e_name.pack(side="left", padx=4)
        try:
            import ime_fix
            ime_fix.install(e_name, "#ffffff", "#202124", ("Segoe UI", 10))
        except Exception:
            pass
        hour12 = bool(self.widget.cfg.get("hour12", False))
        v_s, a_s = _to12(start) if (hour12 and start) else (start, "오전")
        v_e, a_e = _to12(end) if (hour12 and end) else (end, "오전")
        e_start = tk.Entry(row, width=7, font=("Segoe UI", 10))
        e_start.insert(0, v_s)
        e_start.pack(side="left", padx=4)
        ampm_s = ampm_e = None
        if hour12:
            ampm_s = ttk.Combobox(row, values=["오전", "오후"], width=4, state="readonly",
                                  font=("Segoe UI", 9))
            ampm_s.set(a_s)
            ampm_s.pack(side="left", padx=(0, 4))
        e_end = tk.Entry(row, width=7, font=("Segoe UI", 10))
        e_end.insert(0, v_e)
        e_end.pack(side="left", padx=4)
        if hour12:
            ampm_e = ttk.Combobox(row, values=["오전", "오후"], width=4, state="readonly",
                                  font=("Segoe UI", 9))
            ampm_e.set(a_e)
            ampm_e.pack(side="left", padx=(0, 4))
        tk.Button(row, text="삭제", command=lambda: self._del_row(row),
                  fg="#b03a3a", bd=0).pack(side="left", padx=6)
        # 자동 콜론: "1212" → "12:12" (타이핑/붙여넣기/포커스 아웃 시)
        for e in (e_start, e_end):
            e.bind("<KeyRelease>", self._auto_colon)
            e.bind("<<Paste>>",
                   lambda ev, w=e: self.after(10, lambda: self._auto_colon(None, w)))
            e.bind("<FocusOut>", self._auto_colon)
        self.row_entries.append((row, e_name, e_start, e_end, ampm_s, ampm_e))

    def _auto_colon(self, e=None, widget=None):
        """시각 입력 자동 콜론 — '1212' → '12:12', '930' → '9:30'."""
        w = widget or getattr(e, "widget", None)
        if w is None:
            return
        digits = re.sub(r"\D", "", w.get())[:4]
        if not digits:
            return
        if len(digits) <= 2:
            s = digits
        elif len(digits) == 3:
            s = digits[0] + ":" + digits[1:]
        else:
            s = digits[:2] + ":" + digits[2:]
        if s != w.get():
            w.delete(0, "end")
            w.insert(0, s)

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
        try:      # [v2.12.20] 설정창 위 가운데
            from resize import center_over, win_rect
            x, y = center_over(win_rect(self), 520, 360,
                               self.winfo_screenwidth(), self.winfo_screenheight())
            dlg.geometry(f"520x360+{x}+{y}")
        except Exception:
            dlg.geometry("520x360")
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

        tk.Button(dlg, text="추가", command=apply_paste, bg=self.widget.scheme["accent"],
                  fg=self.widget.scheme["on_accent"], bd=0,
                  font=("Segoe UI", 10, "bold"), width=12).pack(pady=8)

    # -- 하루 자동 생성 탭 --------------------------------------------------
    def _build_gen_tab(self):
        f = self.tab_gen
        tk.Label(f, text="1교시 시작 시각과 규칙만 정하면 하루 전체가 한 번에 만들어져요.",
                 font=("Segoe UI", 9), fg="#5a5f6e").pack(anchor="w", padx=14, pady=(14, 10))

        grid = tk.Frame(f)
        grid.pack(padx=14, anchor="w")
        self.gen_vars = {}
        # [v2.12.8] '점심 시작 시각' 칸 삭제 — 점심은 '점심 앞 교시'가 끝나는 즉시 시작하고
        #   점심이 끝나는 즉시 다음 교시가 시작한다 (사용자 규칙: 4교시 12:30 종료 → 점심
        #   12:30~13:35 → 5교시 13:35). 시각 칸이 따로 있으면 두 값이 어긋날 수 있었다.
        fields = [
            ("start", "1교시 시작", "09:00"),
            ("count", "교시 수", "7"),
            ("cls", "수업 시간(분)", "45"),
            ("brk", "쉬는 시간(분)", "10"),
            ("lunch_after", "점심 앞 교시(0=점심 없음)", "4"),
            ("lunch_len", "점심 길이(분)", "65"),
        ]
        for i, (key, label, default) in enumerate(fields):
            tk.Label(grid, text=label, width=22, anchor="w",
                     font=("Segoe UI", 10)).grid(row=i, column=0, pady=3, sticky="w")
            var = tk.StringVar(value=default)
            tk.Entry(grid, textvariable=var, width=10,
                     font=("Segoe UI", 10)).grid(row=i, column=1, pady=3)
            self.gen_vars[key] = var
        tk.Label(f, text="※ 점심은 '점심 앞 교시'가 끝나자마자 시작하고, 끝나자마자 다음 교시가 시작돼요.\n"
                         "※ 출근·조회·퇴근처럼 교시가 아닌 일정은 겹치지 않으면 그대로 남겨 둬요.",
                 font=("Segoe UI", 9), fg="#5a5f6e", justify="left").pack(anchor="w", padx=14, pady=(8, 0))

        brow = tk.Frame(f)
        brow.pack(anchor="w", padx=14, pady=16)
        tk.Button(brow, text="시간표 만들기", command=self.generate,
                  bg=self.widget.scheme["accent"], fg=self.widget.scheme["on_accent"], bd=0,
                  font=("Segoe UI", 10, "bold"),
                  padx=14, pady=6).pack(side="left")
        self._gen_undo_btn = tk.Button(brow, text="↩ 되돌리기", command=self.undo_generate,
                                       font=("Segoe UI", 10), padx=10, pady=4, state="disabled")
        self._gen_undo_btn.pack(side="left", padx=10)
        self._gen_undo = None

    def generate(self):
        labels = {"start": "1교시 시작", "count": "교시 수", "cls": "수업 시간",
                  "brk": "쉬는 시간", "lunch_after": "점심 앞 교시", "lunch_len": "점심 길이"}
        v = {k: var.get().strip() for k, var in self.gen_vars.items()}
        try:
            cur = "start"
            start = hm_to_min(v["start"])
            nums = {}
            for cur in ("count", "cls", "brk", "lunch_after", "lunch_len"):
                nums[cur] = int(v[cur])
        except Exception:
            # [v2.12.8] 'invalid literal for int()…' 같은 내부 오류 문구 대신 어느 칸인지 알려 준다
            hint = "예: 09:00" if cur == "start" else "숫자만 입력해 주세요"
            messagebox.showerror("입력 확인", f"'{labels[cur]}' 칸을 확인해 주세요 ({hint})", parent=self)
            return
        count, cls, brk = nums["count"], nums["cls"], nums["brk"]
        lunch_after, lunch_len = nums["lunch_after"], nums["lunch_len"]
        bad = None
        if not (1 <= count <= 20):
            bad = "교시 수는 1~20 사이로 입력해 주세요"
        elif cls <= 0:
            bad = "수업 시간은 1분 이상이어야 해요"
        elif brk < 0 or lunch_len < 0:
            bad = "쉬는 시간·점심 길이는 0분 이상이어야 해요"
        elif not (0 <= lunch_after <= count):
            bad = f"점심 앞 교시는 0~{count} 사이로 입력해 주세요"
        if bad:
            messagebox.showerror("입력 확인", bad, parent=self)
            return

        total = count * cls + (count - 1) * brk + (lunch_len if 0 < lunch_after < count else 0)
        if start + total >= 24 * 60:
            messagebox.showerror("입력 확인", "하루가 자정을 넘어가요 — 값을 확인해 주세요", parent=self)
            return
        blocks = build_day_blocks(start, count, cls, brk, lunch_after, lunch_len)

        if not self.groups:
            self.groups = [{"name": "기본 시간표", "days": [0, 1, 2, 3, 4], "blocks": []}]
            self.group_idx = 0
        g = self.groups[self.group_idx]
        try:
            old = self._collect_rows() if self.row_entries else list(g.get("blocks", []))
        except Exception:
            old = list(g.get("blocks", []))
        merged, kept = merge_generated(old, blocks)
        # [v2.12.8] 덮어쓰기 전에 확인 (예전엔 묻지 않고 바로 바꿔 출근·조회·퇴근까지 사라졌다)
        if old:
            msg = (f"'{g.get('name', '이 그룹')}'의 일정 {len(old)}개를 새 {count}교시 시간표로 바꿀까요?\n\n"
                   + (f"교시가 아닌 일정 {len(kept)}개(" + ", ".join(b['name'] for b in kept[:4])
                      + ("…" if len(kept) > 4 else "") + ")는 그대로 남겨요.\n" if kept else "")
                   + "마음에 안 들면 [↩ 되돌리기]로 되돌릴 수 있어요.")
            if not messagebox.askyesno("시간표 만들기", msg, parent=self):
                return
        self._gen_undo = (self.group_idx, [dict(b) for b in old])
        g["blocks"] = merged
        self._rebuild_rows()
        try:
            self._gen_undo_btn.config(state="normal")
        except Exception:
            pass
        messagebox.showinfo("완료", f"'{g.get('name', '')}'에 {count}교시 시간표를 만들었어요.\n"
                                    f"아래 [적용]을 눌러야 위젯에 반영돼요.", parent=self)

    def undo_generate(self):
        """[v2.12.8] 직전 '시간표 만들기' 되돌리기 (사용자 요청)."""
        if not self._gen_undo:
            return
        idx, old = self._gen_undo
        if not (0 <= idx < len(self.groups)):
            self._gen_undo = None
            return
        if self.group_idx != idx:
            self._load_group(idx)
        self.groups[idx]["blocks"] = [dict(b) for b in old]
        self._rebuild_rows()
        self._gen_undo = None
        try:
            self._gen_undo_btn.config(state="disabled")
        except Exception:
            pass
        messagebox.showinfo("되돌리기", f"'{self.groups[idx].get('name', '')}'을(를) 만들기 전으로 되돌렸어요.",
                            parent=self)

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
                         variable=self.alpha_var, length=360,
                         command=self._alpha_live)
        scale.pack(anchor="w", padx=14)

        # -- 24시간제 ↔ 오전/오후 --
        tk.Label(f, text="시간 표시", font=("Segoe UI", 11, "bold")).pack(anchor="w", padx=14, pady=(16, 4))
        self.hour12_var = tk.BooleanVar(value=bool(self.widget.cfg.get("hour12", False)))
        hrow = tk.Frame(f)
        hrow.pack(anchor="w", padx=14)
        tk.Radiobutton(hrow, text="24시간 (16:30)", value=False, variable=self.hour12_var,
                       command=self._apply_hour12, font=("Segoe UI", 10)).pack(side="left")
        tk.Radiobutton(hrow, text="오전·오후 (오후 4:30)", value=True, variable=self.hour12_var,
                       command=self._apply_hour12, font=("Segoe UI", 10)).pack(side="left", padx=10)
        self.time_preview = tk.Label(f, font=("Segoe UI", 9), fg="#5a5f6e")
        self.time_preview.pack(anchor="w", padx=14)
        self._refresh_time_preview()

        # -- 색 조합 (선택 즉시 위젯 + 전면화면에 반영) --
        tk.Label(f, text="색 조합", font=("Segoe UI", 11, "bold")).pack(anchor="w", padx=14, pady=(16, 4))
        self._swatch_frames = {}
        srow = tk.Frame(f)
        srow.pack(anchor="w", padx=14)
        for key, sc in SCHEMES.items():
            cell = tk.Frame(srow, bd=0, padx=2, pady=2)
            cell.pack(side="left", padx=5)
            sw = tk.Canvas(cell, width=58, height=34, highlightthickness=1, bd=0)
            sw.pack()
            sw.create_rectangle(2, 2, 28, 32, fill=sc["bg"], outline=sc["track"])
            sw.create_rectangle(30, 2, 56, 32, fill=sc["accent"], outline=sc["track"])
            tk.Label(cell, text=sc["label"], font=("Segoe UI", 8)).pack()
            for wdg in (cell, *cell.winfo_children()):
                wdg.bind("<Button-1>", lambda e, k=key: self._pick_scheme(k))
            self._swatch_frames[key] = (cell, sw)
        self._mark_scheme(self.widget.cfg.get("scheme", "dark_amber"))


    def _btn(self, parent, text, cmd):
        """설정창 버튼 — 글씨가 아니라 버튼처럼 보이게 (사용자 UX 요청)."""
        return tk.Button(parent, text=text, command=cmd, font=("Segoe UI", 9),
                         relief="groove", bd=1, padx=8, pady=2,
                         bg="#e9edf4", activebackground="#d7dfe8",
                         cursor="hand2")

    def _build_school_tab(self):
        f = self.tab_school
        tk.Label(f, text="학교 정보 (시간표·급식 자동 가져오기)",
                 font=("Segoe UI", 11, "bold")).pack(anchor="w", padx=14, pady=(18, 4))
        n0 = self.widget.cfg.get("neis") or {}
        srow = tk.Frame(f)
        srow.pack(anchor="w", padx=14)
        tk.Label(srow, text="학교명", font=("Segoe UI", 10)).pack(side="left")
        self.school_var = tk.StringVar(value=n0.get("name", ""))
        self.school_var.trace_add("write", self._on_school_name_changed)
        self._school_entry = tk.Entry(srow, textvariable=self.school_var, width=18,
                                      font=("Segoe UI", 10))
        self._school_entry.pack(side="left", padx=6)
        # Enter = 검색 (사용자 요청)
        self._school_entry.bind("<Return>", lambda e: self._search_school())
        self._btn(srow, "검색", self._search_school).pack(side="left")
        # 학교코드 — 학교명 바로 옆 (사용자 디자인 요청), 검색하면 자동으로 새로 채워짐
        tk.Label(srow, text="학교코드", font=("Segoe UI", 10)).pack(side="left", padx=(14, 0))
        self.school_code_var = tk.StringVar(value=_code_label(n0.get("comci_school")))
        self.school_code_var.trace_add("write", self._update_mine_lock)
        self._school_code_entry = tk.Entry(srow, textvariable=self.school_code_var, width=8,
                                           font=("Segoe UI", 10))
        self._school_code_entry.pack(side="left", padx=6)
        self._school_code_entry.bind("<Return>", lambda e: self._on_school_picked())
        self.school_combo = ttk.Combobox(f, state="disabled", width=42, font=("Segoe UI", 9))
        self.school_combo.pack(anchor="w", padx=14, pady=(6, 2))
        self._school_hits = []
        self._last_comci_code = str(n0.get("comci_school") or "")   # 학교 변경 감지용
        # 학교를 고르면 조회용 데이터를 받아둔다 (이름은 실시간 조회)
        self.school_combo.bind("<<ComboboxSelected>>", self._on_school_picked)
        tk.Label(f, text="학교를 검색하면 학교코드가 자동으로 채워져요 (안 채워지면 직접 입력 — 예: 38707)",
                 font=("Segoe UI", 8), fg="#5a5f6e").pack(anchor="w", padx=14)
        # -- 내 수업 (교사용) — 이름을 고르거나 적으면 자동 구성 -------------
        tk.Label(f, text="내 수업 (교사용)", font=("Segoe UI", 11, "bold"),
                 ).pack(anchor="w", padx=14, pady=(14, 2))
        mf = tk.Frame(f, highlightthickness=1, highlightbackground="#c8ccd8",
                      padx=10, pady=8)          # 테두리 박스 — 구역 구분 (사용자 요청)
        mf.pack(anchor="w", padx=14, fill="x")
        tk.Label(mf, text="학교를 검색하면 이름 목록이 드롭다운에 뜨고, 고르거나 적으면 컴시간에서 실시간으로 찾아 시간표를 채워요 — 칩에 남긴 수업만 시간표에 표시돼요 (×로 빼면 그 수업은 안 뜹니다)",
                 font=("Segoe UI", 9), fg="#5a5f6e", wraplength=550,
                 justify="left").pack(anchor="w")
        self._mine_lock_lbl = tk.Label(mf, text="", font=("Segoe UI", 9, "bold"),
                                       fg="#b03a3a")
        self._mine_lock_lbl.pack(anchor="w", pady=(2, 0))
        # 과목 줄 (위) — 이름이 가려진 학교에서 찾기 쉽게 (사용자 요청)
        frow = tk.Frame(mf)
        frow.pack(anchor="w", pady=(6, 0))
        tk.Label(frow, text="과목", font=("Segoe UI", 10)).pack(side="left")
        self._subj_var = tk.StringVar(value="전체")
        self._subj_box = ttk.Combobox(frow, textvariable=self._subj_var, width=12,
                                      state="readonly", values=["전체"],
                                      font=("Segoe UI", 9))
        self._subj_box.pack(side="left", padx=6)
        tk.Label(frow, text="과목으로 좁힌 뒤 이름을 적으면 찾기 쉬워요",
                 font=("Segoe UI", 9), fg="#5a5f6e").pack(side="left", padx=4)
        # 이름 줄 (아래)
        mrow3 = tk.Frame(mf)
        mrow3.pack(anchor="w", pady=(4, 0))
        tk.Label(mrow3, text="교사 이름", font=("Segoe UI", 10)).pack(side="left")
        self._teacher_var = tk.StringVar(value=(n0.get("teacher") or ""))
        self._teacher_saved = (n0.get("teacher") or "").strip()
        self._teacher_var.trace_add("write", self._on_teacher_changed)
        self._teacher_entry = ttk.Combobox(mrow3, textvariable=self._teacher_var, width=12,
                 font=("Segoe UI", 10))
        self._teacher_entry.pack(side="left", padx=6)
        # Enter = 시간표 자동 찾기 / 목록 선택 = 바로 적용 (사용자 요청)
        self._teacher_entry.bind("<Return>", self._on_teacher_enter)
        self._teacher_entry.bind("<<ComboboxSelected>>", lambda e: self._comci_find())
        self._find_btn = self._btn(mrow3, "🔍 시간표 자동 찾기", self._comci_find)
        self._find_btn.pack(side="left")
        # 상태 메시지 — 잘리지 않게 별도 줄 + 큰 글씨 (사용자 요청)
        self.comci_status = tk.Label(mf, text="", font=("Segoe UI", 10, "bold"),
                                     wraplength=550, justify="left")
        self.comci_status.pack(anchor="w", pady=(4, 0))
        # 이름이 비어 있으면 파란 칩을 남기지 않는다 (사용자 요청)
        self._mine_items = [tuple(x) for x in (n0.get("mine") or [])] \
            if (n0.get("teacher") or "").strip() else []
        self._mine_chips = tk.Frame(mf)
        self._mine_chips.pack(anchor="w", pady=(4, 0))
        self._mine_refresh_chips()
        # 수업 준비 알림 — 내 수업 기준 (사용자 요청)
        prow = tk.Frame(mf)
        prow.pack(anchor="w", pady=(8, 0))
        tk.Label(prow, text="수업 준비 알림", font=("Segoe UI", 10)).pack(side="left")
        self.prep_var = tk.StringVar(value=str(self.widget.cfg.get("prep_minutes", 3)))
        tk.Spinbox(prow, from_=0, to=15, textvariable=self.prep_var, width=3,
                   font=("Segoe UI", 10)).pack(side="left", padx=4)
        tk.Label(prow, text="분 전에 다음 과목을 보여줘요 (내 수업 기준)", font=("Segoe UI", 9),
                 fg="#5a5f6e").pack(side="left")

        # -- 담임 시간표 (학급용) — 학년·반은 담임 학급 시간표용 (사용자 요청) --
        tk.Label(f, text="담임 시간표 (학급)", font=("Segoe UI", 11, "bold"),
                 ).pack(anchor="w", padx=14, pady=(14, 2))
        crow = tk.Frame(f)
        crow.pack(anchor="w", padx=14)
        tk.Label(crow, text="학년", font=("Segoe UI", 10)).pack(side="left")
        self.grade_var = tk.StringVar(value=str(n0.get("grade", "")))
        tk.Entry(crow, textvariable=self.grade_var, width=4, font=("Segoe UI", 10)).pack(side="left", padx=(4, 12))
        tk.Label(crow, text="반", font=("Segoe UI", 10)).pack(side="left")
        self.cls_var = tk.StringVar(value=str(n0.get("cls", "")))
        tk.Entry(crow, textvariable=self.cls_var, width=4, font=("Segoe UI", 10)).pack(side="left", padx=(4, 12))
        tk.Label(crow, text="담임이신 학급을 넣으면 학급 시간표가 채워져요",
                 font=("Segoe UI", 9), fg="#5a5f6e").pack(side="left", padx=4)

        # -- NEIS 인증키 (급식·학급 시간표용) --------------------------------
        krow = tk.Frame(f)
        krow.pack(anchor="w", padx=14, pady=(18, 0))
        tk.Label(krow, text="NEIS 인증키", font=("Segoe UI", 10, "bold")).pack(side="left")
        self.neiskey_var = tk.StringVar(value=n0.get("key", ""))
        self._key_entry = tk.Entry(krow, textvariable=self.neiskey_var, width=26, show="*",
                 font=("Segoe UI", 10))
        self._key_entry.pack(side="left", padx=6)
        # Enter = 인증 확인 (사용자 요청)
        self._key_entry.bind("<Return>", self._on_key_enter)
        self._btn(krow, "✓ 인증 확인", self._check_key).pack(side="left")
        self.key_status = tk.Label(krow, text="", font=("Segoe UI", 9))
        self.key_status.pack(side="left", padx=(8, 0))
        tk.Label(f, text="인증키를 넣으면 급식·학급 시간표가 매일 자동으로 채워져요 — 아침마다 따로 확인할 필요가 없어요.\n인증키는 학교와 상관없이 동작해요 — 다른 학교의 키로도 지정한 학교 데이터를 가져와요.\n발급은 open.neis.go.kr → [활용가이드 > 인증키 신청]에서 무료·즉시 가능해요",
                 font=("Segoe UI", 8), fg="#5a5f6e", justify="left",
                 wraplength=570).pack(anchor="w", padx=14, pady=(4, 0))

        try:
            import ime_fix
            ime_fix.install(self._school_entry, "#ffffff", "#202124", ("Segoe UI", 10))
        except Exception:
            pass
        self._update_mine_lock()   # 초기 상태 — 학교 확정 전이면 내 수업 입력 잠금

    # -- 내 수업 (교사용) 도우미 --------------------------------------------
    def _on_teacher_changed(self, *_):
        """이름이 바뀌면(지우거나 교체) 그 선생님 수업 칩도 함께 비운다.
        (사용자: 이름 지웠는데 과목이 남아 다른 이름과 중복 편성되던 문제 해결)"""
        cur = self._teacher_var.get().strip()
        if cur == self._teacher_saved:
            return
        self._teacher_saved = cur
        self._mine_items = []
        try:
            ne = self.widget.cfg.setdefault("neis", {})
            ne["mine"] = []
            if not cur:
                ne.pop("teacher", None)
            save_config(self.widget.cfg)
        except Exception:
            pass
        self._mine_refresh_chips()

    def _on_teacher_enter(self, _e=None):
        """교사 이름 입력창 Enter = 시간표 자동 찾기 (사용자 요청)."""
        self._comci_find()

    def _on_key_enter(self, _e=None):
        """NEIS 인증키 입력창 Enter = 인증 확인 (사용자 요청)."""
        self._check_key()

    def _comci_find(self):
        """교사 이름으로 시간표 자동 구성 (과목 필터 + 후보 드롭다운 — 사용자 요청).
        (NEIS 에는 교사명이 없어 불가능했던 것 — 기존 앱이 쓰던 방식의 재현)"""
        name = self._teacher_var.get().strip().replace("*", "")
        subj = (self._subj_var.get() or "전체").strip() if hasattr(self, "_subj_var") else "전체"
        if not name:
            self.comci_status.config(text="이름을 입력하세요 (예: 홍길동)", fg="#b03a3a")
            return
        self.comci_status.config(text="컴시간에서 찾는 중…", fg="#5a5f6e")

        def _ui(fn):
            try:
                self.after_idle(fn)
            except RuntimeError:
                pass

        # [v2.12] Tk 값은 화면 스레드에서 미리 읽는다 (스레드에서 Tk 직접 호출 금지)
        sel = self._picked_school()        # 학교코드/목록 선택 최우선 (오래된 학교 참조 버그 수정)
        school_typed = self.school_var.get().strip()

        def _work():
            try:
                import comci
                n = dict(self.widget.cfg.get("neis") or {})
                school = school_typed or n.get("name")
                if not (school or sel):
                    _ui(lambda: self.comci_status.config(
                        text="먼저 학교를 검색해 주세요", fg="#b03a3a"))
                    return
                try:
                    hit, data = self._comci_cached(sel or school)   # 캐시 — 반복 클릭 시 재조회 X
                except Exception:
                    _ui(lambda: self.comci_status.config(
                        text="컴시간 서버가 응답하지 않아요 — 잠시 후 다시 시도해 주세요",
                        fg="#b03a3a"))
                    return
                if not data:
                    _ui(lambda: self.comci_status.config(
                        text="이 학교는 컴시간에 아직 시간표가 없어요", fg="#b03a3a"))
                    return
                tsj = comci.teacher_subjects(data)
                subs = sorted({s for ss in tsj.values() for s in ss if s})
                all_names = comci.teacher_list(data)
                pool = all_names
                if subj and subj != "전체":
                    pool = [t for t in all_names if subj in tsj.get(t, ())]
                matches = comci._match_names(pool, name) if name else []
                picked, week, mine = None, {}, set()
                if len(matches) == 1:
                    m2, week, mine = comci.teacher_week(data, matches[0])
                    if m2:
                        picked, matches = hit, m2
                if not picked:
                    cands = sorted(set(matches))
                    if cands:   # 실시간 조회에서 겹친 이름 소수만 — 명단은 보여주지 않음 (사용자 원칙)
                        _ui(lambda: self._offer_candidates(cands, subj, subs))
                    else:
                        _ui(lambda: self.comci_status.config(
                            text=f"✗ '{name}' 선생님을 찾지 못했어요 — 성만(예: 최) 또는 이름 일부로도 찾아드려요",
                            fg="#b03a3a"))
                    return

                def _apply():
                    ne = self.widget.cfg.setdefault("neis", {})
                    ne["teacher"] = matches[0]
                    ne["teacher_raw"] = name or matches[0]   # 변경 강조 식별용 (마스킹 대비)
                    ne["comci_school"] = picked["code"]
                    # 새 검색 = 새 편성으로 교체 (중복 편성 방지 — 사용자 요청)
                    self._mine_items = [tuple(x) for x in sorted(mine)]
                    ne["mine"] = [list(x) for x in self._mine_items]
                    self._teacher_saved = self._teacher_var.get().strip()
                    self._mine_refresh_chips()
                    save_config(self.widget.cfg)
                    # 위젯 시간표에 즉시 반영 — 자동 구성 직후 시간표가 바로 뜨도록 (사용자 제보: 빈 시간표)
                    wk = {d: sorted((_as_int(p), str(s), str(c)) for p, s, c in (rows or []))
                          for d, rows in (week or {}).items()}
                    who = "%s|%s|comci-%s" % (ne.get("teacher_raw") or "", ne.get("teacher") or "",
                                              data.get("_source") or "web")
                    self.widget._teacher_week = wk
                    # [v2.12.10] 기존 시간표에서 바뀐(교체) 칸도 그 주 동안 강조 (사용자 요청)
                    try:
                        swap = set(comci.changed_week(data, matches[0]))
                    except Exception:
                        swap = set()
                    self.widget._tt_changed = tw_detect_changes(wk, who) | swap
                    self.widget._last_state = None
                    self.widget._line_cache = None
                    for win in (self.widget._tt_win, self.widget._meal_win):
                        try:
                            if win is not None and win.winfo_exists():
                                win.refresh()
                        except Exception:
                            pass
                    n_per = sum(len(v) for v in week.values())
                    extra = (f" (동명 {len(matches)}명 — '{matches[0]}' 적용)"
                             if len(matches) > 1 else "")
                    self.comci_status.config(
                        text=f"✓ {matches[0]} 선생님 — 주 {n_per}교시 자동 구성! "
                             f"({_where(picked, school_typed)}){extra}",
                        fg="#2c6e49")
                _ui(_apply)
            except Exception as e:
                _ui(lambda e=e: self.comci_status.config(
                    text=f"✗ 컴시간 연결 실패 — {e}", fg="#b03a3a"))
        threading.Thread(target=_work, daemon=True).start()

    def _comci_cached(self, school):
        """조회용 데이터 — 실행 중에만 임시 보관 (반복 클릭이 서버를 막는 문제 방지).
        종료되면 사라진다 — 이름·명단은 디스크에 저장하지 않음 (사용자 원칙).
        school: 학교명(str) 또는 검색 결과 항목(dict — NEIS 결과가 섞여도 컴시간 코드를 자동으로 다시 찾는다).

        [v2.12.10 사용자 요청] ① 컴시간 서버에서 학교코드를 찾아 그 코드로 (다른 학교·집에서도
        필요하므로 코드 우선) ② 안 되면 이 PC의 컴시간알리미 자료. 서버가 실패하면 10분 동안은
        바로 ②로 (학교망에서 매번 오래 기다리지 않게)."""
        import comci
        known = self._known_comci_code(school)
        if isinstance(school, dict):
            key = str(school.get("code") if school.get("code") not in (None, "alrimi")
                      else school.get("name") or "")
        else:
            key = str(school)
        cache = getattr(self, "_comci_cache", None)
        if cache and cache[0] == key:
            return cache[1], cache[2]
        last_err = None
        if not comci.web_down():
            try:
                h, data = self._comci_web(school, known)
                if data:
                    self._comci_cache = (key, h, data)
                    return h, data
            except Exception as e:
                last_err = e
                comci.mark_web_down()
        local = comci.local_available()
        if local and local.get("AUD886"):
            import alrimi
            h = alrimi.school_entry(local)
            if known:
                h = dict(h, code=int(known))      # 코드는 알고 있으면 그대로 — 저장·다른 PC용
            self._comci_cache = (key, h, local)
            return h, local
        if last_err:
            raise last_err
        if comci.web_down():
            raise RuntimeError("컴시간 서버에 연결하지 못했어요")
        return None, None

    def _known_comci_code(self, school=None):
        """이미 아는 컴시간 학교코드 (숫자) — 입력칸·검색 결과·저장된 설정 순."""
        ne = self.widget.cfg.get("neis") or {}
        sname = (school.get("name") if isinstance(school, dict) else str(school or "")) or ""
        same = not sname or sname == ne.get("name") or sname.startswith("학교코드")
        for v in ((school or {}).get("code") if isinstance(school, dict) and not
                  (school or {}).get("org") else None,
                  (self.school_code_var.get().strip() if hasattr(self, "school_code_var") else ""),
                  # 저장된 코드는 '같은 학교'일 때만 (다른 학교를 고르면 그 학교 코드를 새로 찾는다)
                  ne.get("comci_school") if same else None):
            if v is not None and str(v).strip().isdigit():
                return int(str(v).strip())
        return None

    def _comci_web(self, school, known=None):
        """컴시간 서버 — 학교코드로 바로, 없으면 이름으로 찾아 (NEIS 지역과 맞는 학교 우선)."""
        import comci
        if known:
            hits = [{"code": int(known), "name": (school.get("name") if isinstance(school, dict)
                                                  else str(school or "")) or f"학교코드 {known}",
                     "region": ""}]
        else:
            name = str(school.get("name") if isinstance(school, dict) else school or "")
            region = str(school.get("region") or "") if isinstance(school, dict) else ""
            hits = comci.school_search(name)[:6]
            # 동명 학교 — NEIS 지역(예: 서울특별시)과 앞 두 글자가 같은 학교를 먼저 (경기 신길중 오선택 방지)
            hits.sort(key=lambda h: (h.get("name") != name,
                                     not (region and str(h.get("region", ""))[:2] == region[:2])))
            hits = hits[:4]
        last_err = None
        for h in hits:
            try:
                data, ok = comci.fetch_week_matched(h["code"])   # 화면과 같은 주로 (토요일 문제)
            except Exception as e:
                last_err = e
                continue
            if data and data.get("AUD886"):
                data["_source"] = "web"
                if not ok:
                    local = comci.local_available()
                    if local and local.get("OOR450") == comci.target_monday():
                        return dict(h), local       # 코드는 서버에서, 이번 주 자료는 PC 에서
                return h, data
        if last_err:
            raise last_err
        return None, None

    def _offer_candidates(self, cands, subj, subs):
        """실시간 조회에서 겹친 이름만 잠깐 보여주고 고르게 — 명단은 저장·표시하지 않음 (사용자 원칙)."""
        try:
            if subs and hasattr(self, "_subj_box"):
                self._subj_box.configure(values=["전체"] + list(subs))
            self._teacher_entry.configure(values=list(cands[:20]))
            self.comci_status.config(
                text=f"실시간 조회 결과 {len(cands)}명이 겹쳐요 — 목록에서 골라 주세요",
                fg="#7a5f00")
            self._teacher_entry.event_generate("<Down>")   # 드롭다운 바로 열기
        except Exception:
            pass

    def _check_key(self):
        """입력한 인증키가 진짜인지 실제 API 호출로 확인 — 사용자의 궁금증 해소용."""
        key = self.neiskey_var.get().strip()
        n = {"key": key}
        if self._school_hits and 0 <= self.school_combo.current() < len(self._school_hits):
            h = self._school_hits[self.school_combo.current()]
            n.update({"org": h["org"], "code": h["code"]})
        else:
            for k in ("org", "code"):
                n[k] = (self.widget.cfg.get("neis") or {}).get(k, "")
        if not (n.get("org") and n.get("code")):
            self.key_status.config(text="먼저 학교를 검색해 저장해 주세요", fg="#b03a3a")
            return
        if not key:
            self.key_status.config(text="키가 비어 있어요 — 샘플키라 결과가 5개로 잘립니다",
                                   fg="#b03a3a")
            return
        self.key_status.config(text="확인 중… (최대 10초)", fg="#5a5f6e")

        def _ui(fn):
            try:
                self.after_idle(fn)
            except RuntimeError:
                pass

        def _work():
            # 백그라운드 확인 — 학교 네트워크가 느려도 앱이 멈추지 않는다 (사용자 제보)
            try:
                ok, msg = neis.test_connection(n)
            except Exception:
                ok, msg = False, "네트워크 오류 — 학교 네트워크라면 인터넷 연결을 확인해 주세요"

            def _done():
                try:
                    if ok:
                        self.key_status.config(text="✓ 인증 성공 — " + msg, fg="#2c6e49")
                        self._scan_classes()   # 키가 맞으면 학급 목록도 바로 새로
                    else:
                        self.key_status.config(text="✗ 인증 실패 — " + msg, fg="#b03a3a")
                except Exception:
                    pass   # 창이 닫혔거나 네트워크가 이상해도 앱이 죽지 않는다 (사용자 제보: 강제종료)
            _ui(_done)
        threading.Thread(target=_work, daemon=True).start()

    def _manual_class_add(self):
        """학급 직접 추가(폴백) — 콤보에 넣고 선택까지."""
        v = self._mine_class_add.get().strip()
        if not v:
            return
        vals = [str(x) for x in (self._mine_class.cget("values") or ())]
        if v not in vals:
            vals.append(v)
            self._mine_class.config(values=vals)
        self._mine_class.set(v)
        self._mine_class_add.delete(0, "end")
        self._load_class_subjects()

    def _scan_classes(self):
        """학급 목록 새로 불러오기 — 네트워크는 백그라운드, 결과는 인라인 표시.
        (모달 창 X — 스레드/자동 호출에서도 안전)"""
        def _ui(fn):
            try:
                self.after_idle(fn)
            except RuntimeError:
                pass   # 메인루프 미가동(테스트 등) — 조용히 무시

        # [v2.12] Tk 값은 화면 스레드에서 미리 읽는다 (스레드에서 Tk 직접 호출 금지 원칙)
        key = self.neiskey_var.get().strip()

        def _work():
            vals = None
            try:
                n = self.widget.cfg.get("neis") or {}
                if not (n.get("org") and n.get("code")):
                    _ui(lambda: self.key_status.config(
                        text="학교를 먼저 검색해 저장해 주세요", fg="#b03a3a"))
                    return
                cls = neis.fetch_classes(dict(n, key=key))
                vals = [f"{g}-{c}" for g, c in cls]
            except Exception:
                _ui(lambda: self.key_status.config(
                    text="✗ 네트워크 오류로 학급을 못 불러왔어요", fg="#b03a3a"))
                return
            def _apply():
                try:
                    if hasattr(self, "_mine_class"):      # 심플 UI 에서는 없을 수 있음
                        old = [str(x) for x in (self._mine_class.cget("values") or ())]
                        merged = sorted(set(vals) | set(old))
                        self._mine_class.config(values=merged)
                        if vals:
                            self._mine_class.set(vals[0])
                            self._load_class_subjects()
                    if len(vals) <= 5:
                        self.key_status.config(
                            text=f"⚠ 학급 {len(vals)}개뿐 — 인증키 미입력(샘플키5건)일 수 있어요. "
                                 "[✓ 인증 확인] 후 다시 불러오세요", fg="#b03a3a")
                    else:
                        self.key_status.config(
                            text=f"✓ 학급 {len(vals)}개 불러왔어요", fg="#2c6e49")
                except Exception:
                    pass
            _ui(_apply)
        threading.Thread(target=_work, daemon=True).start()

    def _load_class_subjects(self):
        """선택한 학급의 시간표에서 과목 목록을 뽑아 채운다 (없으면 직접 입력)."""
        gc = self._mine_class.get().split("-")     # 화면 스레드에서 미리 읽기
        if len(gc) != 2:
            return

        def _work():
            try:
                n = dict(self.widget.cfg.get("neis") or {})
                n["grade"], n["cls"] = gc[0], gc[1]
                week = neis.get_week(n, datetime.now().strftime("%Y%m%d"), force=True)
                subs = sorted({s for d in week.values() for s in d.values()})
                _post_ui(self, lambda: self._mine_subj.config(values=subs))
            except Exception:
                pass
        threading.Thread(target=_work, daemon=True).start()

    def _mine_add(self):
        gc = self._mine_class.get().split("-")
        subj = self._mine_subj.get().strip()
        if len(gc) != 2 or not subj:
            messagebox.showinfo("내 수업", "학급과 과목을 선택(입력)한 뒤 [＋ 추가]를 눌러 주세요",
                                parent=self)
            return
        item = (gc[0], gc[1], subj)
        if item not in self._mine_items:
            self._mine_items.append(item)
            self._mine_refresh_chips()

    def _mine_del(self, item):
        if item in self._mine_items:
            self._mine_items.remove(item)
            self._mine_refresh_chips()

    def _mine_refresh_chips(self):
        for c in self._mine_chips.winfo_children():
            c.destroy()
        if not self._mine_items:
            tk.Label(self._mine_chips, text="아직 없어요 — 교사 이름 입력 후 [🔍 시간표 자동 찾기]를 눌러 주세요",
                     font=("Segoe UI", 9), fg="#8a8f9e").pack(side="left")
            return
        for item in self._mine_items:
            cell = tk.Frame(self._mine_chips, bg="#e2ecf7", padx=6, pady=2)
            cell.pack(side="left", padx=(0, 6), pady=2)
            tk.Label(cell, text=f"{item[0]}-{item[1]} {item[2]}",
                     font=("Segoe UI", 9), bg="#e2ecf7", fg="#1c3d5a").pack(side="left")
            tk.Label(cell, text="✕", font=("Segoe UI", 8), bg="#e2ecf7", fg="#7a8699",
                     cursor="hand2").pack(side="left", padx=(4, 0))
            for w in cell.winfo_children():
                w.bind("<Button-1>", lambda e, it=item: self._mine_del(it))

    def _build_update_tab(self):
        f = self.tab_update
        tk.Label(f, text="자동 업데이트", font=("Segoe UI", 11, "bold")).pack(anchor="w", padx=14, pady=(18, 4))
        self.update_var = tk.BooleanVar(value=self.widget.cfg.get("update_auto", True))
        tk.Checkbutton(f, text="새 버전이 나오면 알림이 뜨고, 버튼 하나로 업데이트돼요",
                       variable=self.update_var, font=("Segoe UI", 10)).pack(anchor="w", padx=14)
        up_row = tk.Frame(f)
        up_row.pack(anchor="w", padx=14, pady=(6, 2))
        tk.Button(up_row, text="지금 업데이트 확인", command=self.check_update).pack(side="left")
        tk.Button(up_row, text="📁 백업 내보내기", command=self.export_backup).pack(side="left", padx=(10, 2))
        tk.Button(up_row, text="📁 백업 가져오기", command=self.import_backup).pack(side="left", padx=2)
        # [v2.12.8] 상태 문구가 길면 오른쪽이 잘렸다 — 버튼 아래 줄에 줄바꿈해서 표시
        self.update_status = tk.Label(f, text=f"현재 버전 v{APP_VERSION}", anchor="w", justify="left",
                                      font=("Segoe UI", 9), fg="#5a5f6e", wraplength=560)
        self.update_status.pack(anchor="w", padx=14, pady=(2, 2))
        tk.Label(f, text="※ 공개 GitHub 저장소에서 업데이트를 받아와요 — 토큰·계정 없이 그냥 돼요.\n"
                         "※ 새 버전이 나오면 알림이 뜨고, [업데이트]를 누르면 자동으로 설치돼요.",
                 justify="left", anchor="w", wraplength=560,
                 font=("Segoe UI", 9), fg="#5a6474", bg="#f4f5f8").pack(fill="x", padx=14, pady=(0, 8))


    def _test_connection(self):
        """학교 설정이 실제로 동작하는지 NEIS 로 확인."""
        n = {"grade": self.grade_var.get().strip(),
             "cls": self.cls_var.get().strip(),
             "key": self.neiskey_var.get().strip()}
        if self._school_hits and 0 <= self.school_combo.current() < len(self._school_hits):
            h = self._school_hits[self.school_combo.current()]
            n.update({"org": h["org"], "code": h["code"], "kind": h["kind"]})
        else:
            for k in ("org", "code", "kind"):
                n[k] = (self.widget.cfg.get("neis") or {}).get(k, "")
        # [v2.12] 네트워크는 백그라운드에서 — 예전엔 화면 스레드에서 기다려
        # 학교망처럼 응답이 없으면 앱 전체가 '응답 없음'으로 멈췄다 (강제종료의 원인)
        if getattr(self, "_conn_busy", False):
            return
        self._conn_busy = True

        def _work():
            try:
                ok, msg = neis.test_connection(n)
            except Exception:
                ok, msg = False, "네트워크 오류 — 학교 네트워크라면 인터넷 연결을 확인해 주세요"

            def _done():
                self._conn_busy = False
                try:
                    if self.winfo_exists():
                        (messagebox.showinfo if ok else messagebox.showerror)(
                            "연결 확인", msg, parent=self)
                except Exception:
                    pass
            _post_ui(self, _done)
        threading.Thread(target=_work, daemon=True).start()

    def _search_school(self):
        """NEIS 학교 검색 → 결과를 콤보박스로."""
        name = self.school_var.get().strip()
        if not name or getattr(self, "_search_busy", False):
            return
        # [v2.12] 검색도 백그라운드 — 화면 멈춤(응답 없음) 방지
        self._search_busy = True

        def _work():
            try:
                hits, err = neis.school_search(name), None
            except Exception as ex:
                hits, err = None, ex

            def _done():
                self._search_busy = False
                try:
                    if self.winfo_exists():
                        self._search_school_done(hits, err)
                except Exception:
                    pass
            _post_ui(self, _done)
        threading.Thread(target=_work, daemon=True).start()

    def _search_school_done(self, hits, err):
        if err is not None:
            messagebox.showerror("검색 실패", f"학교 검색이 실패했어요\n{err}", parent=self)
            return
        if not hits:
            messagebox.showinfo("검색 결과", "해당 이름의 학교가 없어요", parent=self)
            return
        self._school_hits = hits
        # 동명 학교는 지역으로 구분 (예: 신일중학교 - 서울 / 신일중학교 - 인천)
        self.school_combo.config(state="readonly",
                                 values=[f"{h['name']} - {h.get('region', '')} ({h['kind']})"
                                         for h in hits])
        self.school_code_var.set("")   # 새 학교 검색 = 옛 코드 폐기 → 항상 새로 자동 입력 (사용자 요청)
        self.school_combo.current(0)
        self._on_school_picked()      # 학교 확정 → 실시간 검색 준비 (사용자 요청 흐름)

    def _picked_school(self):
        """확정된 학교 — ① 학교코드 직접 입력 ② 목록에서 선택 ③ 없으면 None.
        (예전엔 저장된 학교가 먼저 참조돼 다른 학교 명단이 뜨던 버그 수정 — 사용자 제보)"""
        try:
            code = self.school_code_var.get().strip()
        except Exception:
            code = ""
        if code.isdigit():
            return {"code": int(code), "name": f"학교코드 {code}", "region": ""}
        if code in ("alrimi", "알리미"):
            return {"code": "alrimi", "name": "컴시간알리미 자료", "region": "이 PC"}
        try:
            idx = self.school_combo.current()
            if 0 <= idx < len(self._school_hits):
                return self._school_hits[idx]
        except Exception:
            pass
        return None

    def _clear_mine(self):
        """내 수업 전부 초기화 — 이름·칩·스냅샷 (사용자 요청)."""
        self._teacher_var.set("")           # 트레이스가 칩도 함께 정리
        self._teacher_saved = ""
        self._subj_var.set("전체")
        self._subj_box.configure(values=["전체"])
        self._teacher_entry.configure(values=[])
        self._mine_items = []
        self._mine_refresh_chips()
        self.widget._teacher_week = {}
        self.widget._tt_changed = set()
        tw_detect_changes({}, "")            # 스냅샷/변경 상태 초기화

    def _reset_mine_if_school_changed(self, code):
        """학교가 바뀌면 이전 학교의 내 수업을 모두 초기화. 같은 학교 재검색은 유지."""
        code = str(code or "")
        last = str(getattr(self, "_last_comci_code", ""))
        if not code or code == last:
            return
        self._last_comci_code = code
        if "alrimi" in (code, last):
            return     # 같은 학교를 서버/PC 자료로 번갈아 읽은 것 — 내 수업 유지
        try:
            self._clear_mine()
        except Exception:
            pass

    def _on_school_name_changed(self, *_):
        """학교명이 비면 학교코드·학교 목록·내 수업도 함께 비운다 (사용자 요청)."""
        if self.school_var.get().strip():
            self._update_mine_lock()
            return
        try:
            self.school_code_var.set("")
            self._school_hits = []
            self.school_combo.config(values=[], state="disabled")
            self._last_comci_code = ""
            self._clear_mine()
            self.comci_status.config(text="", fg="#5a5f6e")
        except Exception:
            pass
        self._update_mine_lock()

    def _update_mine_lock(self, *_):
        """학교코드가 생기기 전에는 내 수업 입력을 잠근다 (로딩 중 표시 — 사용자 요청)."""
        try:
            ready = bool(self.school_code_var.get().strip())
            self._subj_box.config(state="readonly" if ready else "disabled")
            self._teacher_entry.config(state="normal" if ready else "disabled")   # 직접 입력 가능 (사용자 요청)
            self._find_btn.config(state="normal" if ready else "disabled")
            self._mine_lock_lbl.config(
                text="" if ready else "학교를 검색하면 여기를 입력할 수 있어요 (학교코드 생성 대기 중…)",
                fg="#5a5f6e" if ready else "#b03a3a")
        except Exception:
            pass

    def _on_school_picked(self, _e=None):
        """학교를 고르면 — 이름 검색용 데이터만 미리 받아둔다.
        (사용자 요청 흐름: 학교 검색 → 이름 실시간 조회 → 시간표 / 명단은 저장하지 않음)"""
        if _e is not None:
            # 콤보에서 직접 고른 경우 — 옛 학교코드를 비우고 새 학교로 갱신 (항상 새로)
            try:
                self.school_code_var.set("")
            except Exception:
                pass
        hit = self._picked_school()
        if not hit:
            return
        self.comci_status.config(text="컴시간 서버에서 학교코드를 찾는 중… (안 되면 이 PC의 컴시간알리미 자료로)",
                                 fg="#5a5f6e")

        def _ui(fn):
            try:
                self.after_idle(fn)
            except RuntimeError:
                pass

        def _work():
            try:
                _h, data = self._comci_cached(hit)
            except Exception:
                _ui(lambda: self.comci_status.config(
                    text="컴시간 서버가 응답하지 않아요 — 잠시 후 다시 시도해 주세요",
                    fg="#b03a3a"))
                return
            if not data:
                _ui(lambda: self.comci_status.config(
                    text="이 학교는 컴시간에 아직 없어요 (NEIS 급식·시간표는 그대로 사용 가능)",
                    fg="#7a5f00"))
                return
            import comci
            tsj = comci.teacher_subjects(data)
            subs = sorted({s for ss in tsj.values() for s in ss if s})

            def _fill():
                try:
                    self._reset_mine_if_school_changed(_h.get("code"))   # 학교가 바뀌면 내 수업 초기화
                    self.school_code_var.set(_code_label(_h.get("code")))   # 자동으로 찾은 컴시간 코드 — 항상 새로 채움
                except Exception:
                    pass
                names = sorted(comci.teacher_list(data))   # 드롭다운용 (화면에만 — 저장하지 않음)
                if names:
                    self._teacher_entry.configure(values=names[:300])
                if subs and hasattr(self, "_subj_box"):
                    self._subj_box.configure(values=["전체"] + subs)
                if data.get("_source") == "alrimi":
                    src = (" · 컴시간 서버 연결 안 됨 → 이 PC의 컴시간알리미 자료"
                           + (f" ({data.get('_saved', '')[:10]} 저장)" if data.get("_saved") else ""))
                else:
                    src = f" · 컴시간 서버 (학교코드 {_h.get('code')})"
                self.comci_status.config(
                    text=f"✓ 준비 완료 — 이름 {len(names)}명 중에서 고르거나 입력해 주세요{src}",
                    fg="#2c6e49")
            _ui(_fill)
        threading.Thread(target=_work, daemon=True).start()

    def _refresh_time_preview(self):
        """선택한 시간 표시 방식의 예시를 보여준다 (주기 갱신 없음)."""
        now = datetime.now()
        self.time_preview.config(
            text=f"표시 예: {fmt_time(now.hour, now.minute, now.second, bool(self.hour12_var.get()))}")

    def _alpha_live(self, _v=None):
        """투명도 슬라이더 — 움직이는 즉시 실제 위젯에 반영한다 (색 조합과 동일)."""
        self.widget.cfg["opacity"] = float(self.alpha_var.get())
        self.widget.apply_transparency()

    def _apply_hour12(self):
        """시간 표시 방식 선택 → 저장하고 위젯 표시에 즉시 반영한다.
        (색 조합 선택과 동일하게 클릭 즉시 반영 — 렌더 캐시를 비워
        다음 틱(1초 이내)에 새 형식으로 다시 그리게 한다)"""
        self.widget.cfg["hour12"] = bool(self.hour12_var.get())
        save_config(self.widget.cfg)
        for attr in ("_last_state", "_last_state_key", "_last_big"):
            setattr(self.widget, attr, None)
        self._refresh_time_preview()
        # 편집 중인 시간표를 새 형식으로 다시 그린다 — 16:30 ↔ 4:30 오후 변환
        # (오전/오후 정보 유실로 16:30이 04:30이 되던 버그 방지)
        try:
            rows = self._collect_rows()          # 24시간으로 안전 확정
            self.groups[self.group_idx]["blocks"] = rows
            self._rebuild_rows()
        except Exception:
            pass

    def _mark_scheme(self, key):
        """선택된 색 조합에 테두리를 표시한다."""
        for k, (cell, sw) in self._swatch_frames.items():
            sel = (k == key)
            sw.config(highlightthickness=2 if sel else 1,
                      highlightbackground=SCHEMES[k]["accent"] if sel else "#c3ccdb")

    def _pick_scheme(self, key):
        """색 조합 선택 → 저장하고 위젯 + 전면화면에 즉시 반영."""
        self.widget.cfg["scheme"] = key
        save_config(self.widget.cfg)
        self.widget.apply_scheme(key)
        self._mark_scheme(key)

    def export_backup(self):
        """백업 내보내기 — 학교·시간표·메모·D-Day를 파일 1개로 저장 (새 PC 이전용)."""
        import json as _json
        from tkinter import filedialog
        files = {}
        for name in ("config.json", "notes.json", "ddays.json"):
            fp = os.path.join(CONFIG_DIR, name)
            try:
                with open(fp, "r", encoding="utf-8") as f:
                    files[name] = _json.load(f)
            except Exception:
                files[name] = None
        path = filedialog.asksaveasfilename(
            parent=self, title="백업 내보내기",
            defaultextension=".json",
            initialfile=f"SSTW-백업-{datetime.now().strftime('%Y%m%d')}.json",
            filetypes=[("SSTW 백업", "*.json")])
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8") as f:
                _json.dump({"app": "SSTW", "backup": 1, "exported":
                            datetime.now().isoformat(), "files": files}, f,
                           ensure_ascii=False, indent=1)
            messagebox.showinfo("백업 완료", f"백업을 저장했어요\n{path}", parent=self)
        except Exception as ex:
            messagebox.showerror("백업 실패", f"저장하지 못했어요\n{ex}", parent=self)

    def import_backup(self):
        """백업 가져오기 — 백업 파일을 적용하고 재시작한다."""
        import json as _json
        from tkinter import filedialog
        path = filedialog.askopenfilename(
            parent=self, title="백업 가져오기",
            filetypes=[("SSTW 백업", "*.json"), ("모든 파일", "*.*")])
        if not path:
            return
        try:
            with open(path, "r", encoding="utf-8") as f:
                bk = _json.load(f)
            files = bk.get("files") or {}
            if not isinstance(files, dict) or not any(files.values()):
                raise ValueError("백업 형식이 아니에요")
            if not messagebox.askyesno(
                    "백업 적용",
                    "지금의 학교·시간표·메모·D-Day를 백업 내용으로 바꿔요.\n계속할까요?", parent=self):
                return
            for name, content in files.items():
                if content is None or name not in ("config.json", "notes.json", "ddays.json"):
                    continue
                with open(os.path.join(CONFIG_DIR, name), "w", encoding="utf-8") as f:
                    _json.dump(content, f, ensure_ascii=False)
            if messagebox.askyesno("백업 적용 완료", "재시작하면 백업이 반영돼요.\n지금 재시작할까요?", parent=self):
                try:
                    os.startfile(sys.executable)
                except Exception:
                    pass
                sys.stdout.flush()
                os._exit(0)
        except Exception as ex:
            messagebox.showerror("백업 실패", f"가져오지 못했어요\n{ex}", parent=self)

    def check_update(self):
        self.update_status.config(text=f"현재 버전 v{APP_VERSION} · 업데이트 확인 중...")
        run_update_check(self.widget.root, self.widget.cfg,
                         status_cb=lambda s: self.update_status.config(
                             text=f"현재 버전 v{APP_VERSION} · {s}"))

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
            prep = int(self.prep_var.get())
            if not (0 <= prep <= 15):
                raise ValueError("수업 준비 알림은 0~15분 사이여야 해요")
            alpha = float(self.alpha_var.get())
        except Exception as ex:
            messagebox.showerror("오류", f"입력을 확인해 주세요\n{ex}", parent=self)
            return

        self.widget.cfg["groups"] = self.groups
        self.widget.cfg.pop("blocks", None)
        self.widget.cfg.pop("days", None)
        self.widget.cfg["warn_minutes"] = warn
        self.widget.cfg["sound"] = bool(self.sound_var.get())
        self.widget.cfg["opacity"] = alpha
        self.widget.cfg["hour12"] = bool(self.hour12_var.get())
        self.widget.cfg["update_auto"] = bool(self.update_var.get())
        self.widget.cfg["prep_minutes"] = prep
        # 학교 정보 (검색해서 콤보박스에서 선택한 학교 기준으로 저장)
        n_old = self.widget.cfg.get("neis") or {}
        mine = [list(x) for x in getattr(self, "_mine_items", [])]
        n_new = {"name": self.school_var.get().strip(),
                 "mine": mine,
                 "grade": self.grade_var.get().strip(),
                 "cls": self.cls_var.get().strip(),
                 "key": self.neiskey_var.get().strip()}
        if self._school_hits and 0 <= self.school_combo.current() < len(self._school_hits):
            h = self._school_hits[self.school_combo.current()]
            n_new.update({"org": h["org"], "code": h["code"], "kind": h["kind"],
                          "name": h["name"]})
            # [v2.12.8 버그 수정] 학교를 목록에서 고른 채 [적용]하면 방금 찾은 교사 이름·컴시간
            # 정보가 지워져 '내 수업'이 컴시간 대신 NEIS 로만 나오던 문제 — 이름 칸이 비어 있지
            # 않으면 그대로 이어 간다 (학교를 바꾸면 이름 칸이 비워지므로 함께 사라진다)
            if getattr(self, "_teacher_var", None) is not None and self._teacher_var.get().strip():
                for k in ("teacher", "teacher_raw", "comci_school"):
                    if k in n_old:
                        n_new[k] = n_old[k]
        else:
            # 검색 없이 저장한 경우 — 기존 학교 코드·컴시간 정보 유지
            for k in ("org", "code", "kind", "teacher", "comci_school"):
                if k in n_old:
                    n_new[k] = n_old[k]
        self.widget.cfg["neis"] = n_new
        self.widget.cfg["first_run"] = False
        save_config(self.widget.cfg)
        # [v2.12.13] 값이 바뀌었을 때만 위젯 창에 다시 적용 — 학교 정보만 저장해도 매번
        # 투명도·항상 위를 재적용하다 테두리 없는 위젯이 사라졌다 (학교 노트북 실측, 진단 중)
        if getattr(self.widget, "_applied_alpha", None) != alpha:
            self.widget.apply_transparency()
        if getattr(self.widget, "_applied_pin", None) != self.widget.cfg.get("widget_pinned", True):
            self.widget.apply_pin()
        self.widget._diag("save")
        # 학교 정보가 바뀌었으면 오늘 데이터 다시 가져오기
        self.widget._neis_day = None
        self._neis_prewarm()
        # [적용] = 창을 닫지 않고 유지 (사용자 요청) — [취소]가 닫기

    def _neis_prewarm(self):
        """저장 직후 오늘 데이터를 미리 가져온다 (조용히, 실패 무시)."""
        w = self.widget
        if (w.cfg.get("neis") or {}).get("org"):
            w._neis_day = None
            w._neis_refresh(force=True)


# ---------------------------------------------------------------------------
# 메인
# ---------------------------------------------------------------------------

def _wait_mutex_release(k32, ms):
    """이전 인스턴스가 뮤텍스를 놓을(프로세스가 끝날) 때까지 최대 ms 기다린다.
    뮤텍스는 소유자 없이 만들어지므로 '존재 여부'로 판정한다 — 우리 핸들을 닫고
    다시 만들어 보아 ERROR_ALREADY_EXISTS 가 사라지면 이전 프로세스가 끝난 것."""
    import time as _t
    try:
        k32.CreateMutexW.restype = wintypes.HANDLE
        k32.CloseHandle.argtypes = (wintypes.HANDLE,)
        h = _single_instance.handle
        deadline = _t.time() + ms / 1000.0
        while _t.time() < deadline:
            if h:
                k32.CloseHandle(h)
            _t.sleep(0.25)
            h = k32.CreateMutexW(None, False, _MUTEX_NAME)
            if ctypes.get_last_error() != 183:
                break
        _single_instance.handle = h     # 프로세스 수명 동안 열어 둔다
    except Exception:
        pass


_MUTEX_NAME = "ScheduleTimerWidget_Singleton_Mutex_v1"
_SHOW_EVENT = "SSTW_Show_Request_v1"     # 두 번째 실행 → 켜진 SSTW 에 '앞으로 나와' 신호


def _signal_show(k32):
    """켜져 있는 SSTW 에 '창을 보여 달라'는 신호 (이벤트) — 실패해도 조용히."""
    try:
        k32.OpenEventW.restype = wintypes.HANDLE
        k32.OpenEventW.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR)
        ev = k32.OpenEventW(0x0002, False, _SHOW_EVENT)      # EVENT_MODIFY_STATE
        if ev:
            k32.SetEvent(wintypes.HANDLE(ev))
            k32.CloseHandle(wintypes.HANDLE(ev))
    except Exception:
        pass


def _make_show_event():
    """'앞으로 나와' 신호를 받을 이벤트 (자동 리셋). 실패 시 None."""
    try:
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CreateEventW.restype = wintypes.HANDLE
        k32.CreateEventW.argtypes = (ctypes.c_void_p, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR)
        k32.WaitForSingleObject.restype = wintypes.DWORD
        k32.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
        h = k32.CreateEventW(None, False, False, _SHOW_EVENT)
        return (k32, h) if h else None
    except Exception:
        return None


def _post_ui(widget, fn):
    """백그라운드 스레드 → 화면 스레드로 작업 넘기기 (실패해도 앱이 죽지 않게)."""
    try:
        widget.after(0, fn)
    except Exception:
        pass


def _install_crash_log():
    """[v2.12] 원인 모를 강제종료를 다음엔 알아낼 수 있도록 기록을 남긴다 (용량·전력 영향 없음).
    - faulthandler: 네이티브 크래시(접근 위반 등) 순간의 파이썬 호출 위치
    - 처리 안 된 예외(메인·스레드·Tk 콜백)
    → %APPDATA%\\SSTW\\crash.log (64KB 넘으면 새로 시작)"""
    try:
        import faulthandler
        os.makedirs(CONFIG_DIR, exist_ok=True)
        path = os.path.join(CONFIG_DIR, "crash.log")
        try:
            if os.path.getsize(path) > 64 * 1024:
                os.remove(path)
        except OSError:
            pass
        f = open(path, "a", encoding="utf-8", buffering=1)
        f.write("\n=== start v%s %s ===\n" % (APP_VERSION, datetime.now().isoformat(timespec="seconds")))
        faulthandler.enable(file=f, all_threads=True)

        def _log(kind, et, ev, tb):
            try:
                f.write("[%s] %s\n" % (kind, datetime.now().isoformat(timespec="seconds")))
                f.write(_fmt_exc(et, ev, tb) + chr(10))
            except Exception:
                pass
        sys.excepthook = lambda et, ev, tb: _log("main", et, ev, tb)
        threading.excepthook = lambda a: _log("thread", a.exc_type, a.exc_value, a.exc_traceback)
        tk.Tk.report_callback_exception = lambda self, et, ev, tb: _log("tk", et, ev, tb)
        _install_crash_log.file = f
    except Exception:
        pass


def _single_instance():
    """이미 실행 중이면 기존 창을 앞으로 보내고 지금 인스턴스를 끝낸다 (중복 방지).
    ※ ctypes 기본 loader 는 GetLastError 가 깨질 수 있어 use_last_error 로 확실히 잡는다
    (2026-11-29: 싱글턴 실패로 2개 동시 실행 → 구 cfg 인스턴스가 알림 반복 버그)."""
    try:
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CreateMutexW.restype = wintypes.HANDLE
        k32.CreateMutexW.argtypes = (ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR)
        _single_instance.handle = k32.CreateMutexW(None, False, _MUTEX_NAME)
        if ctypes.get_last_error() == 183 and "--after-update" in sys.argv:
            # [v2.12.8] 업데이트 직후 — 옛 버전이 곧 끝나므로 앞으로 띄우지 말고 기다렸다 시작
            _wait_mutex_release(k32, 15000)
            return
        if ctypes.get_last_error() == 183:      # ERROR_ALREADY_EXISTS
            u32 = ctypes.windll.user32
            hwnd = u32.FindWindowW("TkTopLevel", APP_NAME)   # 탐색기의 'SSTW' 폴더 창 오인 방지
            # 기존 인스턴스가 죽어 멈춰 있으면(hung) 앞으로 띄우지 말고 새 인스턴스로 진행 —
            # 학교에서 강제종료된 뒤 앱이 다시 안 켜지던 문제의 원인 (사용자 제보)
            hung = bool(hwnd) and bool(u32.IsHungAppWindow(hwnd))
            if hwnd and not hung:
                # [v2.12.9 버그 수정] 예전엔 여기서 ShowWindow(SW_RESTORE)를 바깥에서 보냈는데,
                # 테두리 없는(overrideredirect) 위젯·메모 창에 보내면 창이 화면에서 사라졌다
                # (학교 노트북 실측: 바로가기를 여러 번 누를 때마다 타이머·메모가 하나씩 안 보임).
                # 이제 켜진 SSTW 에 '앞으로 나와' 신호만 보내고, 그쪽이 스스로 제자리에 띄운다.
                _signal_show(k32)
                try:
                    if u32.IsIconic(hwnd):
                        u32.ShowWindow(hwnd, 9)    # 정말 최소화된 경우에만 복원
                    u32.SetForegroundWindow(hwnd)
                except Exception:
                    pass
                sys.exit(0)
            if not hwnd:
                # [v2.12] 창은 없는데 뮤텍스만 남은 경우 = 이전 프로세스가 종료되는 중이거나
                # 창 없이 멈춘 상태. 예전엔 여기서 그냥 끝나 '다시 켜지지 않는' 증상이 됐다.
                # 최대 5초 기다려 이전 프로세스가 놓아주면 정상 시작, 그래도 남아 있으면
                # 화면에 아무것도 없는 상태이므로 새로 시작한다 (사용자가 앱을 못 쓰는 것보다 낫다).
                _wait_mutex_release(k32, 5000)
        if _single_instance.handle:
            return    # 뮤텍스 판정이 끝났다 — 아래 보강 검사는 하지 않는다
            # (예전엔 아래 보강 검사가 멈춘(hung) 창을 다시 찾아 종료해 hung 가드가 무력화됐다)
    except SystemExit:
        raise
    except Exception:
        pass
    # 보강: 뮤텍스 검사 자체가 실패한 경우에만 — 같은 이름의 창이 있으면 중복 실행 금지
    try:
        hwnd = ctypes.windll.user32.FindWindowW("TkTopLevel", APP_NAME)
        if hwnd:
            if ctypes.windll.user32.IsIconic(hwnd):
                ctypes.windll.user32.ShowWindow(hwnd, 9)
            ctypes.windll.user32.SetForegroundWindow(hwnd)
            sys.exit(0)
    except SystemExit:
        raise
    except Exception:
        pass


def _selftest_spawn():
    """빌드 점검용 (CI) — 콘솔 없는 exe 에서 도우미(.cmd)를 실제 업데이트와 같은 방식으로
    띄울 수 있는지. 성공하면 도우미가 %TEMP%\\sstw_spawn_ok.txt 를 만든다."""
    tmp = os.environ.get("TEMP") or "."
    out = os.path.join(tmp, "sstw_spawn_ok.txt")
    try:
        script = os.path.join(tmp, "sstw_selftest.cmd")
        with open(script, "w", encoding="utf-8") as f:
            f.write("@echo off\r\nchcp 65001 >nul\r\necho ok>" + '"' + out + '"' + "\r\n")
        updater._spawn_hidden(["cmd", "/c", script])
    except Exception as ex:
        with open(out + ".err", "w", encoding="utf-8") as f:
            f.write(repr(ex))


def _selftest_stage():
    """빌드 점검용 (CI) — 업데이트 교체 준비(복사+fsync)가 실제 Windows 에서 되는지.
    성공하면 %TEMP%\\sstw_stage_ok.txt, 실패하면 .err"""
    tmp = os.environ.get("TEMP") or "."
    out = os.path.join(tmp, "sstw_stage_ok.txt")
    try:
        dst = os.path.join(tmp, "sstw_stage_test.bin")
        updater.stage_copy(sys.executable, dst)
        ok = updater._valid_exe(dst) or not getattr(sys, "frozen", False)
        with open(out if ok else out + ".err", "w", encoding="utf-8") as f:
            f.write("ok" if ok else "invalid copy")
    except Exception as ex:
        with open(out + ".err", "w", encoding="utf-8") as f:
            f.write(repr(ex))


_MEI_MARK = "sstw_mei.marker"


def _respawn_clean_if_needed():
    """[v2.12.18] 업데이트 직후(--after-update) 옛 버전이 넘긴 환경으로 켜졌으면
    깨끗한 환경으로 한 번 다시 시작한다 — 옛 버전의 임시 폴더를 빌려 쓰다 그 폴더가
    지워져 한글 입력이 안 되던 문제 (v2.12.17 이하가 업데이트해 줄 때 대비)."""
    if not getattr(sys, "frozen", False) or "--after-update" not in sys.argv:
        return False
    if os.environ.get("SSTW_RESPAWNED"):
        return False
    try:
        env = updater.clean_env()
        env["SSTW_RESPAWNED"] = "1"
        import subprocess
        subprocess.Popen([sys.executable] + sys.argv[1:], env=env, close_fds=True,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, cwd=os.environ.get("TEMP") or None,
                         creationflags=0x08000000)
        return True
    except Exception:
        return False


def _cleanup_stale_mei():
    """[v2.12.18] 지난 실행들이 못 지운 SSTW 임시 폴더(_MEI…) 정리 — 표시 파일(sstw_mei.marker)이
    있는 폴더만 (다른 PyInstaller 앱 폴더는 건드리지 않음). 사용 중이면 조용히 건너뛴다."""
    me = getattr(sys, "_MEIPASS", None)
    if not me:
        return
    try:
        with open(os.path.join(me, _MEI_MARK), "w") as f:
            f.write("SSTW")
    except OSError:
        pass
    base = os.path.dirname(me)
    try:
        names = os.listdir(base)
    except OSError:
        return
    for n in names:
        d = os.path.join(base, n)
        if not n.startswith("_MEI") or os.path.normcase(d) == os.path.normcase(me):
            continue
        if not os.path.exists(os.path.join(d, _MEI_MARK)):
            continue                     # 표시가 없는 폴더는 다른 앱 것일 수 있어 건드리지 않음
        for root_dir, dirs, files in os.walk(d, topdown=False):
            for fn in files:
                try:
                    os.remove(os.path.join(root_dir, fn))
                except OSError:
                    pass
            for dn in dirs:
                try:
                    os.rmdir(os.path.join(root_dir, dn))
                except OSError:
                    pass
        try:
            os.rmdir(d)
        except OSError:
            pass


def main():
    if _respawn_clean_if_needed():
        return
    if "--selftest-spawn" in sys.argv:
        _selftest_spawn()
        return
    if "--selftest-stage" in sys.argv:
        _selftest_stage()
        return
    _install_crash_log()
    _single_instance()
    try:
        _cleanup_stale_mei()
    except Exception:
        pass
    migrate_config_dir()
    cfg = load_config()
    root = tk.Tk()
    root.title(APP_NAME)
    try:
        root.iconbitmap(default=os.path.join(getattr(sys, "_MEIPASS", os.path.dirname(__file__)),
                                             "assets", "icon.ico"))
    except Exception:
        pass
    w = Widget(root, cfg)
    w._show_event = _make_show_event()
    # [v2.12.6] 앱의 모든 입력칸(교사 이름 콤보박스 등)에 한글 인라인 조합 적용 —
    # 예전엔 메모·시간표 이름 등 일부 칸에만 있어, 나머지 칸은 Windows 기본 조합 상자가
    # 다른 글꼴로 떠 '한글이 커지는' 것처럼 보였다.
    ime_fix.install_all(root)

    if cfg.get("first_run"):
        root.after(400, w.open_settings)

    # 자동 업데이트 (설치본에서만 — 시작 후 10초, 이후 6시간마다)
    if getattr(sys, "frozen", False):
        updater.cleanup_old()
        if cfg.get("update_auto", True):
            def _sched_update():
                run_update_check(root, cfg)
                root.after(6 * 60 * 60 * 1000, _sched_update)
            root.after(10000, _sched_update)

    _ua = cfg.get("update_available")
    if _ua and updater.version_tuple(_ua) <= updater.version_tuple(APP_VERSION):
        cfg.pop("update_available", None)        # 이미 설치된 버전의 알림 기록 정리
    root.after(3000, lambda: w._diag("start"))
    w.tick()
    root.mainloop()


if __name__ == "__main__":
    main()
