# -*- coding: utf-8 -*-
"""한글 IME 인라인 조합 — v2.10 (흰 조합창 제거 + 글자 순서 버그 수정).

[문제의 원인 — v2.9.x]
Tk 는 WM_IME_COMPOSITION 에 '확정 문자열(GCS_RESULTSTR)' 이 오면 그 글자를
키 입력 이벤트로 **큐에 넣어 나중에** 삽입한다. 그런데 같은 메시지에 다음
조합 글자(GCS_COMPSTR, 예: "ㄱ")가 함께 오면, 예전 코드는 그 조합 글자를
**지금 당장** 메모에 끼워 넣었다. 결과: "한" 이 "ㄱ" 뒤에 들어가 "ㄱ한" 처럼
글자 순서가 뒤바뀌고, 글자가 사라지거나 두 번 들어가는 증상이 생겼다.

[이 모듈의 방식 — 메시지 하나로 모두 처리]
1) WM_IME_SETCONTEXT: 조합창·안내창 비트를 끄고 넘김 → OS 흰 조합창이 안 뜸
2) WM_IME_COMPOSITION:
   - GCS_RESULTSTR: 확정 글자를 **우리가 직접, 즉시** 위젯에 넣는다.
     (Tk 의 뒤늦은 삽입과 겹치지 않도록 이 메시지는 Tk 에 넘기지 않는다 —
      Tk 자신도 이 경우 DefWindowProc 을 부르지 않으므로 동작은 동일)
   - GCS_COMPSTR: 조합 중 글자를 위젯 안에 인라인(밑줄)으로 그린다.
     → 배경이 곧 메모 배경이라 흰 상자가 생길 수 없다
3) WM_IME_ENDCOMPOSITION: 남은 조합 글자 정리 (Esc 로 취소한 경우)
4) 후보창(한자 변환 목록)은 커서 아래에 — CANDIDATEFORM 올바른 구조체 사용

전력: 폴링 없음. 메시지가 올 때만 동작한다.
Text 는 밑줄 태그로, Entry 는 밑줄 없이 그냥 끼워 넣는다 (Entry 는 태그 없음).
Ctrl+Z: 조합 중 글자는 실행 취소 기록에 남기지 않는다 (확정 글자만 기록).
디버그: 환경변수 SCHEDULETIMER_IME_DEBUG=1 → TEMP 폴더의 ime_debug.txt
"""

import ctypes
import os
import time
from ctypes import wintypes

import tkinter as tk

# -- Win32 상수 (SDK imm.h) --------------------------------------------------
ISC_SHOWUICOMPOSITIONWINDOW = 0x80000000   # 조합창 (흰 상자)
ISC_SHOWUIGUIDELINE = 0x40000000           # 안내창
GCS_COMPSTR = 0x0008
GCS_RESULTSTR = 0x0800
WM_IME_SETCONTEXT = 0x0281
WM_IME_STARTCOMPOSITION = 0x010D
WM_IME_COMPOSITION = 0x010F
WM_IME_ENDCOMPOSITION = 0x010E
CFS_POINT = 0x0002
CFS_EXCLUDE = 0x0080

COMP_TAG = "ime_comp"       # Text 조합 중 글자 태그 (밑줄)
ANCHOR = "ime_anchor"       # Text 조합 시작 위치 마크

user32 = ctypes.windll.user32
imm32 = ctypes.windll.imm32
comctl32 = ctypes.windll.comctl32

WPARAM = wintypes.WPARAM
LPARAM = ctypes.c_ssize_t
LRESULT = ctypes.c_ssize_t   # wintypes 에는 LRESULT 가 없다
HIMC = ctypes.c_void_p

SUBCLASSPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, ctypes.c_uint,
                                  WPARAM, LPARAM, ctypes.c_uint, ctypes.c_size_t)
_SetWindowSubclass = comctl32.SetWindowSubclass
_SetWindowSubclass.argtypes = (wintypes.HWND, SUBCLASSPROC, ctypes.c_uint, ctypes.c_size_t)
_SetWindowSubclass.restype = wintypes.BOOL
_RemoveWindowSubclass = comctl32.RemoveWindowSubclass
_RemoveWindowSubclass.argtypes = (wintypes.HWND, SUBCLASSPROC, ctypes.c_uint)
_RemoveWindowSubclass.restype = wintypes.BOOL
_DefSubclassProc = comctl32.DefSubclassProc
_DefSubclassProc.argtypes = (wintypes.HWND, ctypes.c_uint, WPARAM, LPARAM)
_DefSubclassProc.restype = LRESULT


class _COMPOSITIONFORM(ctypes.Structure):
    _fields_ = [("dwStyle", wintypes.DWORD), ("ptCurrentPos", wintypes.POINT),
                ("rcArea", wintypes.RECT)]


class _CANDIDATEFORM(ctypes.Structure):
    # ※ 예전 코드는 COMPOSITIONFORM 모양으로 후보창을 지정해 값이 어긋났다
    _fields_ = [("dwIndex", wintypes.DWORD), ("dwStyle", wintypes.DWORD),
                ("ptCurrentPos", wintypes.POINT), ("rcArea", wintypes.RECT)]


# 64비트에서 핸들이 잘리지 않도록 서명을 명시한다
imm32.ImmGetContext.argtypes = (wintypes.HWND,)
imm32.ImmGetContext.restype = HIMC
imm32.ImmReleaseContext.argtypes = (wintypes.HWND, HIMC)
imm32.ImmReleaseContext.restype = wintypes.BOOL
imm32.ImmGetCompositionStringW.argtypes = (HIMC, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD)
imm32.ImmGetCompositionStringW.restype = ctypes.c_long
imm32.ImmSetCompositionWindow.argtypes = (HIMC, ctypes.POINTER(_COMPOSITIONFORM))
imm32.ImmSetCompositionWindow.restype = wintypes.BOOL
imm32.ImmSetCandidateWindow.argtypes = (HIMC, ctypes.POINTER(_CANDIDATEFORM))
imm32.ImmSetCandidateWindow.restype = wintypes.BOOL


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
_LIVE = []     # 살아 있는 조합기 — 콜백 객체가 GC 되어 크래시하는 일 방지


class ImeComposer:
    """위젯(Text 또는 Entry)마다 하나. 흰 조합창 없이 인라인으로 조합한다."""

    def __init__(self, widget, bg=None, fg=None, font=None):
        self.widget = widget
        self.is_text = isinstance(widget, tk.Text)
        self._comp_len = 0          # 지금 위젯 안에 들어 있는 조합 글자 수
        self._comp_start = 0        # Entry: 조합 시작 인덱스
        self._cb = None
        self._sid = 0
        try:
            self.hwnd = int(widget.winfo_id())
        except Exception:
            self.hwnd = 0
        if self.is_text:
            try:
                widget.tag_configure(COMP_TAG, underline=True)
            except Exception:
                pass
        self._install()
        try:
            widget.bind("<Destroy>", self._on_destroy, add="+")
            widget.bind("<FocusOut>", lambda e: self._remove_comp(), add="+")
        except Exception:
            pass
        widget._ime_composer = self     # 위젯이 살아 있는 동안 참조 유지
        _LIVE.append(self)

    # -- 설치 / 해제 -------------------------------------------------------
    def _install(self):
        if not self.hwnd:
            return
        try:
            self._cb = SUBCLASSPROC(self._proc)
            self._sid = _next_id[0]
            _next_id[0] += 1
            if not _SetWindowSubclass(self.hwnd, self._cb, self._sid, 0):
                self._cb = None
            _dlog("install", self.hwnd, "ok" if self._cb else "fail")
        except Exception:
            _dlog("install-fail", self.hwnd)
            self._cb = None

    def _on_destroy(self, _e=None):
        if self._cb is not None and self.hwnd:
            try:
                _RemoveWindowSubclass(self.hwnd, self._cb, self._sid)
            except Exception:
                pass
        if self in _LIVE:
            _LIVE.remove(self)

    # -- 창 프로시저 -------------------------------------------------------
    def _proc(self, hwnd, msg, wp, lp, uid, ref):
        try:
            if msg == WM_IME_SETCONTEXT:
                # 조합창·안내창만 숨기고 후보창(한자 목록)은 남긴다
                _dlog("SETCONTEXT", hwnd, hex(int(lp) & 0xFFFFFFFF))
                lp = int(lp) & ~(ISC_SHOWUICOMPOSITIONWINDOW | ISC_SHOWUIGUIDELINE)
            elif msg == WM_IME_STARTCOMPOSITION:
                _dlog("START", hwnd)
                self._comp_len = 0
                self._begin()
                self._offscreen(hwnd)
                self._place_candidate(hwnd)
            elif msg == WM_IME_COMPOSITION:
                self._offscreen(hwnd)
                self._place_candidate(hwnd)
                if self.handle_composition(int(lp) & 0xFFFFFFFF):
                    return 0          # 확정 글자는 우리가 넣었다 — Tk 중복 삽입 방지
            elif msg == WM_IME_ENDCOMPOSITION:
                _dlog("END", hwnd)
                self._remove_comp()
        except Exception as ex:
            _dlog("proc-error", hwnd, repr(ex))
        return _DefSubclassProc(hwnd, msg, wp, lp)

    def handle_composition(self, flags, read=None):
        """WM_IME_COMPOSITION 처리. 확정 글자를 직접 넣었으면 True.
        read(kind) 는 테스트용 주입 — 기본은 IME 에서 읽는다."""
        read = read or self._read
        handled = False
        if flags & GCS_RESULTSTR:
            result = read(GCS_RESULTSTR)
            self._remove_comp()
            if result:
                self._insert_result(result)
            handled = True
            _dlog("RESULT", self.hwnd, result)
        if flags & GCS_COMPSTR:
            self._show_comp(read(GCS_COMPSTR))
        return handled

    # -- IME 창 위치 -------------------------------------------------------
    def _offscreen(self, hwnd):
        """조합창을 화면 밖으로 (SETCONTEXT 비트가 무시되는 IME 대비)."""
        try:
            ctx = imm32.ImmGetContext(hwnd)
            if not ctx:
                return
            try:
                cf = _COMPOSITIONFORM()
                cf.dwStyle = CFS_POINT
                cf.ptCurrentPos = wintypes.POINT(-30000, -30000)
                imm32.ImmSetCompositionWindow(ctx, ctypes.byref(cf))
            finally:
                imm32.ImmReleaseContext(hwnd, ctx)
        except Exception:
            pass

    def _place_candidate(self, hwnd):
        """후보창(한자 변환 목록)은 커서 바로 아래에."""
        pos = self._caret()
        if pos is None:
            return
        x, y, h = pos
        try:
            ctx = imm32.ImmGetContext(hwnd)
            if not ctx:
                return
            try:
                cf = _CANDIDATEFORM()
                cf.dwIndex = 0
                cf.dwStyle = CFS_EXCLUDE
                cf.ptCurrentPos = wintypes.POINT(x, y + h)
                cf.rcArea = wintypes.RECT(x, y, x + 2, y + h)
                imm32.ImmSetCandidateWindow(ctx, ctypes.byref(cf))
            finally:
                imm32.ImmReleaseContext(hwnd, ctx)
        except Exception:
            pass

    def _caret(self):
        """커서의 화면 좌표 (x, y, 높이) — 창 기준 클라이언트 좌표."""
        try:
            bbox = self.widget.bbox("insert")
        except Exception:
            return None
        if not bbox:
            return None
        x, y, _w, h = bbox
        return int(x), int(y), int(h)

    def _read(self, kind):
        try:
            ctx = imm32.ImmGetContext(self.hwnd)
            if not ctx:
                return ""
            try:
                n = imm32.ImmGetCompositionStringW(ctx, kind, None, 0)
                if n <= 0:
                    return ""
                buf = ctypes.create_string_buffer(n + 2)
                imm32.ImmGetCompositionStringW(ctx, kind, buf, n)
                return buf.raw[:n].decode("utf-16-le", "ignore")
            finally:
                imm32.ImmReleaseContext(self.hwnd, ctx)
        except Exception:
            return ""

    # -- 위젯 편집 (Text / Entry 공통 인터페이스) --------------------------
    def _alive(self):
        try:
            return bool(self.widget.winfo_exists())
        except Exception:
            return False

    def _begin(self):
        """조합 시작 — 선택 영역이 있으면 지우고 그 자리에서 시작 (일반 타자와 동일)."""
        if not self._alive():
            return
        w = self.widget
        try:
            if self.is_text:
                w.delete("sel.first", "sel.last")
            elif w.selection_present():
                w.delete("sel.first", "sel.last")
        except tk.TclError:
            pass

    def _undo_off(self):
        """Text 실행 취소 기록을 잠시 끈다 — 조합 중 글자는 기록하지 않는다."""
        if not self.is_text:
            return None
        try:
            prev = self.widget.cget("undo")
            self.widget.configure(undo=False)
            return prev
        except tk.TclError:
            return None

    def _undo_restore(self, prev):
        if prev is None:
            return
        try:
            self.widget.configure(undo=prev)
        except tk.TclError:
            pass

    def _show_comp(self, s):
        """조합 중 글자를 위젯 안에 인라인으로 (빈 문자열이면 제거)."""
        if not self._alive():
            return
        if not s and not self._comp_len:
            return
        w = self.widget
        prev = self._undo_off()
        try:
            if self.is_text:
                if self._comp_len:
                    w.delete(ANCHOR, f"{ANCHOR}+{self._comp_len}c")
                else:
                    w.mark_set(ANCHOR, "insert")
                    w.mark_gravity(ANCHOR, "left")
                self._comp_len = 0
                if s:
                    w.insert(ANCHOR, s, (COMP_TAG,))
                    self._comp_len = len(s)
                    w.mark_set("insert", f"{ANCHOR}+{len(s)}c")
                else:
                    w.mark_set("insert", ANCHOR)
                w.see("insert")
            else:
                if self._comp_len:
                    w.delete(self._comp_start, self._comp_start + self._comp_len)
                else:
                    self._comp_start = int(w.index("insert"))
                self._comp_len = 0
                if s:
                    w.insert(self._comp_start, s)
                    self._comp_len = len(s)
                w.icursor(self._comp_start + self._comp_len)
        except Exception as ex:
            _dlog("show-comp-error", self.hwnd, repr(ex))
            self._comp_len = 0
        finally:
            self._undo_restore(prev)

    def _remove_comp(self):
        """인라인 조합 글자 제거 + 커서를 조합 시작점으로."""
        if not self._comp_len or not self._alive():
            self._comp_len = 0
            return
        w = self.widget
        prev = self._undo_off()
        try:
            if self.is_text:
                w.delete(ANCHOR, f"{ANCHOR}+{self._comp_len}c")
                w.mark_set("insert", ANCHOR)
            else:
                w.delete(self._comp_start, self._comp_start + self._comp_len)
                w.icursor(self._comp_start)
        except Exception as ex:
            _dlog("remove-comp-error", self.hwnd, repr(ex))
        finally:
            self._comp_len = 0
            self._undo_restore(prev)

    def _insert_result(self, s):
        """확정 글자 삽입 — 일반 타자와 똑같이 실행 취소 기록에 남는다."""
        if not self._alive():
            return
        w = self.widget
        try:
            w.insert("insert", s)
            if self.is_text:
                w.see("insert")
                # 메모 자동 저장 등 <<Modified>> 는 insert 로 자동 발생
        except Exception as ex:
            _dlog("insert-result-error", self.hwnd, repr(ex))


def install(widget, bg=None, fg=None, font=None):
    """위젯에 설치 — 흰 조합창 제거 + 인라인 조합. 실패해도 입력은 항상 안전."""
    try:
        return ImeComposer(widget, bg, fg, font)
    except Exception:
        _dlog("install-exception", 0)
        return None
