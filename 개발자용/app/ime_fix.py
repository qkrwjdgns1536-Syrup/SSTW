# -*- coding: utf-8 -*-
"""IME 조합(흰 상자) 제거 — v2.9.4 인라인 조합 (쌤보드/크로미엄 방식).

[흰 상자의 정체]
메모는 레이어(둥근 모서리·투명) 창이라, 별도 창(Toplevel)으로 조합을
미리보기하면 항상 흰 사각형으로 튀어나온다. 쌤보드(크로미엄)가 흰 배경이
없는 이유는 조합 중인 글자를 '위젯 안에 직접' 그리기 때문이다.

[이 모듈이 하는 일 — 쌤보드와 동일 전략]
1) WM_IME_SETCONTEXT 에서 조합창·안내창 비트 제거 + 조합창 화면 밖 이동
   → OS 기본 흰 조합창 아예 안 뜸
2) 조합 중인 글자는 Text 위젯 안에 인라인으로 직접 삽입(밑줄 태그) —
   배경이 곧 메모 배경이라 흰 상자가 있을 수 없다
3) 확정(GCS_RESULTSTR) 직전 인라인 조합을 제거 → Tk 확정 삽입이 그 자리에
4) 후보창(선택 목록)은 커서 아래 유지 (ImmSetCandidateWindow, CFS_EXCLUDE)
Entry(제목·설정)는 태그가 없어 기존 팁 방식 폴백.

[중요] IME 메시지는 절대 소비하지 않는다 (DefSubclassProc 항상 통과).
전력: 조합 중에만 80ms 폴링, 평소에는 아무 동작 없음.
디버그: 환경변수 SCHEDULETIMER_IME_DEBUG=1 → TEMP 폴더의 ime_debug.txt
"""

import ctypes
import os
import time
from ctypes import wintypes

import tkinter as tk

# -- Win32 상수 -----------------------------------------------------------
# SDK imm.h 정본 (예전에 0x0004 라고 잘못 적어 흰 조합창이 계속 떴다!
# 0x0004 는 후보창 2번 비트라 제거해도 조합창과 무관했다)
ISC_SHOWUICANDIDATEWINDOW = 0x00000001
ISC_SHOWUIALLCANDIDATEWINDOW = 0x0000000F
ISC_SHOWUICOMPOSITIONWINDOW = 0x80000000   # ← 진짜 조합창 비트
ISC_SHOWUIGUIDELINE = 0x40000000           # 안내창(가이드라인)도 제거
GCS_COMPSTR = 0x0008
GCS_RESULTSTR = 0x0800
WM_IME_SETCONTEXT = 0x0281
WM_IME_STARTCOMPOSITION = 0x010D
WM_IME_COMPOSITION = 0x010F
WM_IME_ENDCOMPOSITION = 0x010E
CFS_POINT = 0x0002
CFS_EXCLUDE = 0x0080
POLL_MS = 80          # 조합 중 폴링 주기
EMPTY_STOP = 6        # 조합 문자열이 연속 N번 비면 폴링 종료

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32
imm32 = ctypes.windll.imm32
comctl32 = ctypes.windll.comctl32

WPARAM = wintypes.WPARAM
LPARAM = ctypes.c_ssize_t
LRESULT = ctypes.c_ssize_t   # wintypes 에는 LRESULT 가 없다

SUBCLASSPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, ctypes.c_uint,
                                  WPARAM, LPARAM, ctypes.c_uint, ctypes.c_size_t)
_SetWindowSubclass = comctl32.SetWindowSubclass
_SetWindowSubclass.argtypes = (wintypes.HWND, SUBCLASSPROC, ctypes.c_uint, ctypes.c_size_t)
_DefSubclassProc = comctl32.DefSubclassProc
_DefSubclassProc.argtypes = (wintypes.HWND, ctypes.c_uint, WPARAM, LPARAM)
_DefSubclassProc.restype = LRESULT


class _POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


class _COMPOSITIONFORM(ctypes.Structure):
    _fields_ = [("dwStyle", ctypes.c_uint), ("ptCurrentPos", _POINT),
                ("ptArea", _POINT), ("rcArea", wintypes.RECT)]


def _debug_on():
    return bool(os.environ.get("SCHEDULETIMER_IME_DEBUG"))


def _dlog(tag, hwnd=0, extra=""):
    """디버그: TEMP 폴더 ime_debug.txt (환경변수가 있을 때만 — 평소 비용 0)."""
    if not _debug_on():
        return
    try:
        path = os.path.join(os.environ.get("TEMP") or ".", "ime_debug.txt")
        with open(path, "a", encoding="utf-8") as f:
            f.write("%s %s hwnd=0x%X %s\n" % (time.strftime("%H:%M:%S"), tag,
                                              int(hwnd or 0), extra))
    except Exception:
        pass


_next_id = [1]


class ImeComposer:
    """위젯(한글 입력)마다 하나. 메시지를 소비하지 않는 조합창 제거기."""

    def __init__(self, widget, bg, fg, font):
        self.widget = widget
        self.bg = bg
        self.fg = fg
        self.font = font
        self._tip = None
        self._lbl = None
        self._poll_id = None
        self._empty = 0
        self._cb = None
        self._comp_len = 0        # 인라인 조합 길이 (Text 전용)
        try:
            self.hwnd = int(widget.winfo_id())
        except Exception:
            self.hwnd = 0
        self._install()
        try:
            # 조합 중 표시 — 밑줄 (배경은 위젯 배경 그대로 = 흰 상자 불가)
            if hasattr(widget, "tag_configure"):
                widget.tag_configure("ime_comp", underline=True)
        except Exception:
            pass
        try:
            widget.bind("<Destroy>", self._on_destroy, add="+")
        except Exception:
            pass

    # -- 설치 -------------------------------------------------------------
    def _install(self):
        if not self.hwnd:
            return
        try:
            self._cb = SUBCLASSPROC(self._proc)
            sid = _next_id[0]
            _next_id[0] += 1
            _dlog("install", self.hwnd)
            if not _SetWindowSubclass(self.hwnd, self._cb, sid, 0):
                self._cb = None
        except Exception:
            _dlog("install-fail", self.hwnd)
            self._cb = None

    # -- 창 프로시저 (관찰/보정만 — 소비 금지) -----------------------------
    def _proc(self, hwnd, msg, wp, lp, uid, ref):
        try:
            if msg == WM_IME_SETCONTEXT:
                # 조합창(흰 상자)·안내창 비트만 제거하고 후보창(0xF — 한자/선택창)은
                # 꼭 남긴다. 나머지 비트는 그대로 통과.
                _dlog("SETCONTEXT", hwnd, hex(int(lp) & 0xFFFFFFFF))
                lp = LPARAM(int(lp) & ~0xC0000000)
            elif msg == WM_IME_STARTCOMPOSITION:
                _dlog("START", hwnd)
                self._offscreen(hwnd)
                self._place_candidate(hwnd)
                self._comp_len = 0
                self._start_poll()
            elif msg == WM_IME_COMPOSITION:
                self._offscreen(hwnd)
                self._place_candidate(hwnd)
                self._start_poll()
                try:
                    lpv = int(lp)
                    comp = self._read_comp() if (lpv & GCS_COMPSTR) else None
                    if lpv & GCS_RESULTSTR:
                        self._clear_comp()   # 확정 삽입 자리 비우기
                    if comp is not None:
                        self._set_comp(comp)
                except Exception:
                    pass
            elif msg == WM_IME_ENDCOMPOSITION:
                _dlog("END", hwnd)
                try:
                    self._clear_comp()
                    self._hide_tip()
                except Exception:
                    pass
        except Exception:
            pass
        return _DefSubclassProc(hwnd, msg, wp, lp)

    # -- 조합창을 화면 밖으로 ---------------------------------------------
    def _offscreen(self, hwnd):
        try:
            ctx = imm32.ImmGetContext(hwnd)
            if not ctx:
                return
            try:
                cf = _COMPOSITIONFORM()
                cf.dwStyle = CFS_POINT
                cf.ptCurrentPos = _POINT(-30000, -30000)
                imm32.ImmSetCompositionWindow(ctx, ctypes.byref(cf))
            finally:
                imm32.ImmReleaseContext(hwnd, ctx)
        except Exception:
            pass

    def _place_candidate(self, hwnd):
        """후보창(선택 목록)은 커서 아래 유지 — 조합창과 독립 위치 지정."""
        pos = self._pos()
        if pos is None:
            return
        x, y, h = pos
        try:
            ctx = imm32.ImmGetContext(hwnd)
            if not ctx:
                return
            try:
                cf = _COMPOSITIONFORM()      # CANDIDATEFORM 과 동일 레이아웃
                cf.dwStyle = CFS_EXCLUDE
                cf.ptCurrentPos = _POINT(x, y + h)
                cf.rcArea = wintypes.RECT(x, y, x + 2, y + h)
                imm32.ImmSetCandidateWindow(ctx, ctypes.byref(cf))
            finally:
                imm32.ImmReleaseContext(hwnd, ctx)
        except Exception:
            pass

    # -- 조합 중 폴링 (보정 유지 + 미리보기 갱신) --------------------------
    def _start_poll(self):
        if self._poll_id is not None:
            self._empty = 0
            return
        self._empty = 0
        self._poll()

    def _poll(self):
        self._poll_id = None
        try:
            if not self.widget.winfo_exists():
                return
        except Exception:
            return
        self._offscreen(self.hwnd)
        s = self._read_comp()
        if s:
            self._empty = 0
        else:
            self._empty += 1
            if self._empty >= EMPTY_STOP:
                self._set_comp("")
                self._hide_tip()
                return
        self._set_comp(s)
        try:
            self._poll_id = self.widget.after(POLL_MS, self._poll)
        except Exception:
            pass

    def _on_destroy(self, _e):
        if self._poll_id is not None:
            try:
                self.widget.after_cancel(self._poll_id)
            except Exception:
                pass
            self._poll_id = None
        self._hide_tip()

    # -- 인라인 조합 (쌤보드/크로미엄 방식 — 위젯 안에 직접 그림) -----------
    def _set_comp(self, s):
        """조합 문자열을 Text 위젯 안에 인라인으로 그린다.
        Text 가 아니면(Entry 등) 기존 팁 방식 폴백."""
        w = self.widget
        if not hasattr(w, "tag_configure"):
            if s:
                self._update_preview()
            else:
                self._hide_tip()
            return
        if not s and not self._comp_len:
            return
        try:
            if not w.winfo_exists():
                return
        except Exception:
            return
        try:
            if not self._comp_len:
                # 새 조합 시작점 고정 (왼쪽 중력 — 텍스트가 끼어들어도 고정)
                try:
                    w.mark_unset("ime_anchor")
                except Exception:
                    pass
                w.mark_set("ime_anchor", "insert")
                w.mark_gravity("ime_anchor", "left")
            else:
                w.delete("ime_anchor", "ime_anchor+%dc" % self._comp_len)
            self._comp_len = 0
            if s:
                w.insert("ime_anchor", s, "ime_comp")
                self._comp_len = len(s)
                w.mark_set("insert", "ime_anchor+%dc" % len(s))
            else:
                w.mark_set("insert", "ime_anchor")
        except Exception:
            pass

    def _clear_comp(self):
        """인라인 조합 제거 + 커서를 조합 시작점으로 (확정 삽입 준비)."""
        w = self.widget
        try:
            if self._comp_len:
                w.delete("ime_anchor", "ime_anchor+%dc" % self._comp_len)
            w.mark_set("insert", "ime_anchor")
        except Exception:
            pass
        self._comp_len = 0

    # -- 미리보기 ----------------------------------------------------------
    def _read_comp(self):
        try:
            ctx = imm32.ImmGetContext(self.hwnd)
            if not ctx:
                return ""
            try:
                n = imm32.ImmGetCompositionStringW(ctx, GCS_COMPSTR, None, 0)
                if n <= 0:
                    return ""
                buf = ctypes.create_string_buffer(n)
                imm32.ImmGetCompositionStringW(ctx, GCS_COMPSTR, buf, n)
                return buf.raw[:n].decode("utf-16-le", "ignore")
            finally:
                imm32.ImmReleaseContext(self.hwnd, ctx)
        except Exception:
            return ""

    def _pos(self):
        try:
            bbox = self.widget.bbox("insert")
        except Exception:
            return None
        if not bbox:
            return None
        x, y, _w, h = bbox
        return (self.widget.winfo_rootx() + x,
                self.widget.winfo_rooty() + y, h)

    def _update_preview(self):
        s = self._read_comp()
        if not s:
            self._hide_tip()
            return
        pos = self._pos()
        if pos is None:
            return
        x, y, h = pos
        try:
            if self._tip is None or not self._tip.winfo_exists():
                self._tip = tk.Toplevel(self.widget)
                self._tip.overrideredirect(True)
                # Toplevel 자체 배경·테두리까지 제거 — 흰 띠/회색 테두리 방지
                self._tip.configure(bg=self.bg, borderwidth=0,
                                    highlightthickness=0)
                try:
                    self._tip.wm_attributes("-topmost", True)
                except Exception:
                    pass
                # 테두리 없음 + 입력창과 같은 배경색 → 글자가 위젯에
                # 바로 쓰이는 것처럼 보인다 (흰 상자 느낌 제거)
                self._lbl = tk.Label(self._tip, text="", bg=self.bg, fg=self.fg,
                                     font=self.font, padx=0, pady=0,
                                     borderwidth=0, highlightthickness=0)
                self._lbl.pack()
            self._lbl.config(text=s)
            self._tip.geometry(f"+{x}+{y}")
            self._tip.lift()
        except Exception:
            pass

    def _hide_tip(self):
        if self._tip is not None:
            try:
                self._tip.destroy()
            except Exception:
                pass
            self._tip = None


def install(widget, bg, fg, font):
    """위젯에 설치 — 흰 조합창 제거 + 우리 색 미리보기. 실패해도 입력은 항상 안전."""
    try:
        return ImeComposer(widget, bg, fg, font)
    except Exception:
        _dlog("install-exception", 0)
        return None
