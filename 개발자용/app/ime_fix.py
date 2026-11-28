# -*- coding: utf-8 -*-
"""한글 IME 조합 미리보기 — 흰 상자(OS 조합창) 대신 위젯 색상으로 그린다.

Tk 는 WM_IME_COMPOSITION 을 직접 처리하지 않아, 조합 중인 글자가
Windows 기본 조합창(흰 배경 + 검은 글씨)으로 떠 버린다. (한글 입력 시에만 보임)

특히 Windows 11 의 Microsoft 한글 IME 는 TSF 기반이라,
WM_IME_SETCONTEXT 에서 ISC_SHOWUICOMPOSITIONWINDOW 비트만 제거하는 것으로는
IME 가 자체 그리는 조합창/후보창을 막을 수 없다. (메시지 스월은 "보여 달라"는
요청만 줄일 뿐, IME 가 ShowWindow 로 띄우는 창까지 지우지 못함)

따라서 벨트와 멜빵으로 3중으로 막는다:
  1) IMM 기본 조합창 끄기        — WM_IME_SETCONTEXT 스월 (기존 유지)
  2) WM_IME_STARTCOMPOSITION 등  — EnumThreadWindows 로 현재 스레드의
     IME/MSCTFIME UI 클래스 창을 찾아 SW_HIDE 로 즉시 숨김
  3) 조합 활성 동안만 40ms 폴링  — IME 가 창을 다시 띄우면 즉시 재숨김.
     조합이 끝나면(WM_IME_ENDCOMPOSITION / 조합 문자열 소실) 즉시 폴링 중단 →
     유휴 전력 소모 없음 (가벼운 앱이 최우선 목표)

조합 미리보기는 앱 색상 topmost Toplevel 로 직접 그리고, 확정 문자열은
위젯(Text/Entry 공통 "insert" 인덱스)에 직접 넣는다. (중복 삽입 없음)

안전장치: 모든 처리는 try/except 로 감싸며, 예외 시 조용히 무시하고
DefSubclassProc(기본 동작)을 그대로 호출한다 — 절대 입력을 막지 않는다.
"""
import ctypes
from ctypes import wintypes
import tkinter as tk

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
imm32 = ctypes.WinDLL("imm32")
comctl32 = ctypes.WinDLL("comctl32", use_last_error=True)

WM_IME_STARTCOMPOSITION = 0x010D
WM_IME_ENDCOMPOSITION = 0x010E
WM_IME_COMPOSITION = 0x010F
WM_IME_SETCONTEXT = 0x0281
WM_IME_NOTIFY = 0x0282
GCS_COMPSTR = 0x0008
GCS_RESULTSTR = 0x0800
ISC_SHOWUICOMPOSITIONWINDOW = 0x00000080
SW_HIDE = 0
GW_OWNER = 4

# IME 가 띄우는 조합창/후보창의 클래스 이름 (대문자 비교용)
_IME_CLASSES = {"IME", "MSCTFIME UI"}

# 조합 중 폴링 간격(ms) — IME 가 창을 다시 띄우는 순간을 최소화하기 위해 40ms
_POLL_MS = 40
# 조합 문자열이 연속으로 비어 있으면 조합 종료로 보고 폴링 중단 (메시지 유실 대비)
_EMPTY_STOP = 3

LRESULT = ctypes.c_long
SUBCLASSPROC = ctypes.WINFUNCTYPE(
    LRESULT, wintypes.HWND, ctypes.c_uint,
    wintypes.WPARAM, wintypes.LPARAM,
    ctypes.c_size_t, ctypes.c_size_t)
ENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

comctl32.SetWindowSubclass.argtypes = [wintypes.HWND, SUBCLASSPROC,
                                       ctypes.c_size_t, ctypes.c_size_t]
comctl32.SetWindowSubclass.restype = wintypes.BOOL
comctl32.RemoveWindowSubclass.argtypes = [wintypes.HWND, SUBCLASSPROC, ctypes.c_size_t]
comctl32.DefSubclassProc.argtypes = [wintypes.HWND, ctypes.c_uint,
                                     wintypes.WPARAM, wintypes.LPARAM]
comctl32.DefSubclassProc.restype = LRESULT

imm32.ImmGetContext.argtypes = [wintypes.HWND]
imm32.ImmGetContext.restype = ctypes.c_void_p
imm32.ImmReleaseContext.argtypes = [wintypes.HWND, ctypes.c_void_p]
imm32.ImmGetCompositionStringW.argtypes = [ctypes.c_void_p, ctypes.c_uint,
                                           ctypes.c_void_p, ctypes.c_uint]
imm32.ImmGetCompositionStringW.restype = ctypes.c_long

user32.EnumThreadWindows.argtypes = [wintypes.DWORD, ENUMPROC, wintypes.LPARAM]
user32.EnumThreadWindows.restype = wintypes.BOOL
user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetClassNameW.restype = ctypes.c_int
user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
user32.ShowWindow.restype = wintypes.BOOL
user32.IsWindowVisible.argtypes = [wintypes.HWND]
user32.IsWindowVisible.restype = wintypes.BOOL
user32.GetWindow.argtypes = [wintypes.HWND, ctypes.c_uint]
user32.GetWindow.restype = wintypes.HWND
kernel32.GetCurrentThreadId.restype = wintypes.DWORD

_REG = {}
_UID = 0x494D45          # 서브클래스 식별자 ('IME')


class ImeComposer:
    """위젯 하나에 대한 한글 조합 미리보기 처리기."""

    def __init__(self, widget, bg, fg, font):
        self.widget = widget
        self.bg, self.fg, self.font = bg, fg, font
        self.hwnd = widget.winfo_id()
        self._tip = None
        self._poll_id = None      # 조합 중에만 살아 있는 after 핸들
        self._empty = 0           # 조합 문자열 연속 결측 횟수
        self._proc = SUBCLASSPROC(self._subclass)   # GC 방지: 참조 유지
        if comctl32.SetWindowSubclass(self.hwnd, self._proc, _UID, 0):
            _REG[self.hwnd] = self

    # -- IMM 문자열 읽기 ---------------------------------------------------
    def _read(self, index):
        try:
            ctx = imm32.ImmGetContext(self.hwnd)
            if not ctx:
                return ""
            try:
                size = imm32.ImmGetCompositionStringW(ctx, index, None, 0)
                if size <= 0:
                    return ""
                buf = ctypes.create_unicode_buffer(size // 2 + 1)
                imm32.ImmGetCompositionStringW(ctx, index, buf, size)
                return buf.value
            finally:
                imm32.ImmReleaseContext(self.hwnd, ctx)
        except Exception:
            return ""

    # -- OS 조합창/후보창 숨기기 ------------------------------------------
    def _class_of(self, hwnd):
        buf = ctypes.create_unicode_buffer(256)
        if user32.GetClassNameW(hwnd, buf, 256):
            return buf.value
        return ""

    def _hide_ime_windows(self):
        """현재 스레드의 모든 최상위 창 중 IME 조합창/후보창을 찾아 숨긴다.

        IME 창은 보통 앱 창의 "소유 창(owned window)" 형태로 같은 스레드에
        만들어진다. 클래스 이름이 IME 계열이거나, 우리 창이 소유한 창 중
        Tk 창이 아닌 것(Tk 클래스명으로 판별)은 후보창으로 보고 숨긴다.
        """
        try:
            top = self.widget.winfo_toplevel().winfo_id()
        except Exception:
            top = 0

        def _cb(hwnd, _lparam):
            try:
                cls = self._class_of(hwnd)
                upper = cls.upper()
                hide = (upper in _IME_CLASSES
                        or "IME" in upper        # "IME", "IMM32.IME", "MSCTFIME UI" 등
                        or "CAND" in upper)      # 후보창(candidate) 계열
                if not hide and top:
                    # 우리 창이 소유한 비-Tk 창 → IME 후보창으로 간주
                    owner = user32.GetWindow(hwnd, GW_OWNER)
                    if owner == top and not upper.startswith("TK"):
                        hide = True
                if hide and user32.IsWindowVisible(hwnd):
                    user32.ShowWindow(hwnd, SW_HIDE)
            except Exception:
                pass
            return True   # 계속 열거

        try:
            cb = ENUMPROC(_cb)   # 콜백 GC 방지: 호출 동안 참조 유지
            user32.EnumThreadWindows(kernel32.GetCurrentThreadId(), cb, 0)
        except Exception:
            pass

    # -- 조합 중 폴링 (조합 중에만 가동, 유휴 전력 0) ----------------------
    def _start_poll(self):
        if self._poll_id is not None:
            return
        self._empty = 0
        self._poll()

    def _stop_poll(self):
        if self._poll_id is not None:
            try:
                self.widget.after_cancel(self._poll_id)
            except Exception:
                pass
            self._poll_id = None

    def _poll(self):
        self._poll_id = None
        try:
            if not self.widget.winfo_exists():
                return                       # 위젯 파괴 → 폴링 자연 종료
        except Exception:
            return
        self._hide_ime_windows()
        # 조합 문자열이 비어 있으면(예: WM_IME_ENDCOMPOSITION 유실) 자동 정지
        if self._read(GCS_COMPSTR):
            self._empty = 0
        else:
            self._empty += 1
            if self._empty >= _EMPTY_STOP:
                self._finish()
                return
        try:
            self._poll_id = self.widget.after(_POLL_MS, self._poll)
        except Exception:
            pass

    def _finish(self):
        """조합 종료: 폴링 중단 + 미리보기 제거."""
        self._stop_poll()
        self._empty = 0
        self._hide()

    # -- 창 프로시저 -------------------------------------------------------
    def _subclass(self, hwnd, msg, wp, lp, uid, ref):
        try:
            if msg == WM_IME_SETCONTEXT:
                # IMM 기본 조합창(흰 상자)을 끈다 — 미리보기는 우리가 그림
                lp &= ~ISC_SHOWUICOMPOSITIONWINDOW
                self._hide_ime_windows()
            elif msg == WM_IME_STARTCOMPOSITION:
                self._start_poll()
                self._hide_ime_windows()
                return 0                      # 기본 조합 UI 띄우지 않기
            elif msg == WM_IME_COMPOSITION:
                # lp == 0 은 "현재 상태를 직접 조회하라"는 뜻 → 두 값 모두 조회
                res = self._read(GCS_RESULTSTR) if (lp == 0 or lp & GCS_RESULTSTR) else ""
                comp = self._read(GCS_COMPSTR) if (lp == 0 or lp & GCS_COMPSTR) else ""
                self._hide_ime_windows()
                self._start_poll()
                self._safe_idle(lambda: self._apply(res, comp))
                return 0                      # 완전히 소비 — 중복 삽입/흰 상자 방지
            elif msg == WM_IME_ENDCOMPOSITION:
                self._safe_idle(self._finish)
            elif msg == WM_IME_NOTIFY:
                # IMN_OPENCANDIDATE 등 — 조합 중에 창이 뜨면 즉시 숨김
                if self._poll_id is not None:
                    self._hide_ime_windows()
        except Exception:
            pass
        return comctl32.DefSubclassProc(hwnd, msg, wp, lp)

    def _safe_idle(self, fn):
        try:
            self.widget.after_idle(fn)
        except Exception:
            pass

    def _apply(self, res, comp):
        if res:
            self._insert(res)
        if comp:
            self._show(comp)
        else:
            self._hide()

    def _insert(self, s):
        """확정 문자열 삽입 — Text/Entry 모두 'insert' 인덱스를 지원한다."""
        try:
            self.widget.insert("insert", s)
        except Exception:
            pass

    # -- 미리보기 창 ------------------------------------------------------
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

    def _show(self, s):
        pos = self._pos()
        if pos is None:
            return
        x, y, h = pos
        self._hide_ime_windows()     # OS 조합창이 커서 옆에 뜨지 않도록 재확인
        if self._tip is None or not self._tip.winfo_exists():
            self._tip = tk.Toplevel(self.widget)
            self._tip.overrideredirect(True)
            self._tip.wm_attributes("-topmost", True)
            self._lbl = tk.Label(self._tip, text="", bg=self.bg, fg=self.fg,
                                 font=self.font, padx=1, pady=0,
                                 borderwidth=1, relief="solid",
                                 highlightthickness=0)
            self._lbl.pack()
        self._lbl.config(text=s)
        self._tip.geometry(f"+{x}+{y - 1}")
        self._tip.lift()

    def _hide(self):
        if self._tip is not None:
            try:
                self._tip.destroy()
            except Exception:
                pass
            self._tip = None


def install(widget, bg, fg, font):
    """위젯에 한글 조합 미리보기 처리를 설치한다."""
    try:
        return ImeComposer(widget, bg, fg, font)
    except Exception:
        return None
