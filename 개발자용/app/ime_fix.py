# -*- coding: utf-8 -*-
"""한글 IME 조합 미리보기 — 흰 상자(IMM 기본 조합창) 대신 위젯 색상으로 그린다.

Tk 는 WM_IME_COMPOSITION 을 직접 처리하지 않아, 조합 중인 글자가
Windows 기본 조합창(흰 배경 + 검은 글씨)으로 떠 버린다. (한글 입력 시에만 보임)

해결: 위젯 HWND 를 서브클래싱해서
  1) IMM 기본 조합창을 끄고 (WM_IME_SETCONTEXT)
  2) 조합 문자열을 직접 받아 커서 위치에 스타일링된 미리보기를 띄우며
  3) 확정 문자열은 위젯에 직접 넣는다 (중복 삽입 없음)
"""
import ctypes
from ctypes import wintypes
import tkinter as tk

imm32 = ctypes.WinDLL("imm32")
comctl32 = ctypes.WinDLL("comctl32", use_last_error=True)

WM_IME_STARTCOMPOSITION = 0x010D
WM_IME_ENDCOMPOSITION = 0x010E
WM_IME_COMPOSITION = 0x010F
WM_IME_SETCONTEXT = 0x0281
GCS_COMPSTR = 0x0008
GCS_RESULTSTR = 0x0800
ISC_SHOWUICOMPOSITIONWINDOW = 0x00000080

LRESULT = ctypes.c_long
SUBCLASSPROC = ctypes.WINFUNCTYPE(
    LRESULT, wintypes.HWND, ctypes.c_uint,
    wintypes.WPARAM, wintypes.LPARAM,
    ctypes.c_size_t, ctypes.c_size_t)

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

_REG = {}
_UID = 0x494D45          # 서브클래스 식별자 ('IME')


class ImeComposer:
    """위젯 하나에 대한 한글 조합 미리보기 처리기."""

    def __init__(self, widget, bg, fg, font):
        self.widget = widget
        self.bg, self.fg, self.font = bg, fg, font
        self.hwnd = widget.winfo_id()
        self._tip = None
        self._proc = SUBCLASSPROC(self._subclass)   # GC 방지: 참조 유지
        if comctl32.SetWindowSubclass(self.hwnd, self._proc, _UID, 0):
            _REG[self.hwnd] = self

    # -- IMM 문자열 읽기 ---------------------------------------------------
    def _read(self, index):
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

    # -- 창 프로시저 -------------------------------------------------------
    def _subclass(self, hwnd, msg, wp, lp, uid, ref):
        if msg == WM_IME_SETCONTEXT:
            # IMM 기본 조합창(흰 상자)을 끈다 — 미리보기는 우리가 그림
            lp &= ~ISC_SHOWUICOMPOSITIONWINDOW
        elif msg == WM_IME_STARTCOMPOSITION:
            return 0                      # 기본 조합 UI 띄우지 않기
        elif msg == WM_IME_COMPOSITION:
            res = self._read(GCS_RESULTSTR) if (lp & GCS_RESULTSTR) else ""
            comp = self._read(GCS_COMPSTR) if (lp & GCS_COMPSTR) else ""
            self.widget.after_idle(lambda: self._apply(res, comp))
            return 0                      # 완전히 소비 — 중복 삽입/흰 상자 방지
        elif msg == WM_IME_ENDCOMPOSITION:
            self.widget.after_idle(self._hide)
        return comctl32.DefSubclassProc(hwnd, msg, wp, lp)

    def _apply(self, res, comp):
        if res:
            try:
                self.widget.insert("insert", res)
            except Exception:
                pass
        if comp:
            self._show(comp)
        else:
            self._hide()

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
