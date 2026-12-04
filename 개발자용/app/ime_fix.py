# -*- coding: utf-8 -*-
"""한글 IME 인라인 조합 — v2.12.1 (흰 조합창 진짜 근본 해결: '메시지를 받는 창'에 설치).

[v2.12.1 진짜 근본 원인 — 이전 모든 버전이 실패한 이유]
Tk 는 Windows 키보드 포커스를 '글자 칸(Text/Entry)'에 주지 않는다.
  generic/tkFocus.c : TkpChangeFocus_(wrapperPtr)  → SetFocus(바깥 래퍼 창)
  win/tkWinWm.c WmProc : WM_SETFOCUS → SetFocus(child) = Toplevel 자신의 창
→ 한글 조합 메시지(WM_IME_*)는 항상 'Toplevel 창'으로 가고, 글자 칸 창에는 오지 않는다.
예전 코드는 글자 칸(winfo_id)에 서브클래스를 걸었기 때문에 **메시지를 한 번도 받지 못했다.**
그래서 안의 처리 로직을 아무리 고쳐도 효과가 없었고, Tk 기본 처리(DefWindowProc →
IME 의 흰 조합창, 위치는 Tk_SetCaretPos 가 커서 옆으로)가 그대로 보였다.
→ 이제 Toplevel 창(+ 래퍼 창)에 설치하고, 메시지가 오면 Tk 포커스를 가진 글자 칸의
  조합기로 전달한다. 조합기가 없는 칸(설정창 일반 입력칸 등)은 예전 그대로 동작.

(v2.12.4) 한글 입력 시 강제종료 해결 — 창 프로시저 안에서 tkinter 를 부르면 파이썬이
즉사한다. 편집은 Tcl C API 직접 호출로만 한다. 자세한 설명은 _RawTcl 위 주석 참고.

(이하 v2.12 기록)

[v2.12 근본 원인] Tk 8.6 TkWinChildProc 는 GCS_RESULTSTR 가 없는 WM_IME_COMPOSITION 을
DefWindowProcW 로 넘기고, 그러면 IME 가 자체 흰 조합창을 그린다. 예전 코드는 확정 글자가
섞인 메시지만 가로채서 "입"(확정+조합)은 인라인, "력"(조합만)은 흰 상자였다.
또 Text 가 다시 그려질 때마다 Tk_SetCaretPos 가 조합창 위치를 커서로 되돌려
'화면 밖 유배'가 무력화됐다. → START/COMPOSITION/END 를 전부 직접 처리하고 0 반환.
자세한 내용은 ImeComposer._proc 설명 참고.

(이하 v2.10 기록)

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
# -- [v2.12.4] 창 프로시저 안에서는 tkinter 를 절대 부르지 않는다 ---------------
# 창 프로시저(ctypes 콜백)는 Tk 가 이벤트를 처리하는 '도중'에 불린다. 이때 tkinter 를
# 부르면 _tkinter 의 ENTER_TCL/LEAVE_TCL 이 바깥 mainloop 가 기억해 둔 스레드 상태
# (tcl_tstate)를 지워 버리고, 바깥으로 돌아가는 순간
#   "Fatal Python error: PyEval_RestoreThread ... GIL is released"
# 로 프로세스가 즉사한다 (= 한글 입력하면 강제종료).
# v2.12.2 의 Py_AddPendingCall 지연은 해결이 아니다 — 지연 작업은 '다음 바이트코드'
# 에서 실행되는데, 메모 창의 모든 메시지가 이 파이썬 창 프로시저를 거치므로 거의 항상
# 다음 콜백 안에서 실행되어 똑같이 죽는다 (Linux 재현으로 확인).
# 해결: 글자 칸 편집은 미리 정의한 Tcl 프로시저를 Tcl C API(Tcl_EvalEx)로 직접 호출.
# tkinter 를 거치지 않으므로 파이썬 스레드 상태를 건드리지 않는다.
# 문자열은 Tcl 변수로 넘겨(Tcl_SetVar2) 인용·특수문자 문제도 없다.

_TCL_PROCS = r"""
namespace eval ::sstw_ime { variable a; array set a {} }
proc ::sstw_ime::alive {w} { winfo exists $w }
proc ::sstw_ime::focus {} { ::focus }   ;# 같은 이름 재귀 방지
proc ::sstw_ime::undo_off {w} {
    if {[winfo class $w] ne "Text"} { return "" }
    set u [$w cget -undo]; $w configure -undo 0; return $u
}
proc ::sstw_ime::undo_on {w u} { if {$u ne ""} { $w configure -undo $u } }
proc ::sstw_ime::begin {w} {
    if {[winfo class $w] eq "Text"} {
        catch {$w delete sel.first sel.last}
    } elseif {[$w selection present]} {
        $w delete sel.first sel.last
    }
    return ""
}
proc ::sstw_ime::show {w start n s} {
    set u [undo_off $w]
    set len [string length $s]
    if {[winfo class $w] eq "Text"} {
        if {$n > 0} {
            $w delete ime_anchor "ime_anchor + $n chars"
        } else {
            $w mark set ime_anchor insert
            $w mark gravity ime_anchor left
        }
        if {$len} {
            $w insert ime_anchor $s ime_comp
            $w mark set insert "ime_anchor + $len chars"
        } else {
            $w mark set insert ime_anchor
        }
        $w see insert
        set start 0
    } else {
        if {$n > 0} {
            $w delete $start [expr {$start + $n}]
        } else {
            set start [$w index insert]
        }
        if {$len} { $w insert $start $s }
        $w icursor [expr {$start + $len}]
    }
    undo_on $w $u
    return [list $start $len]
}
proc ::sstw_ime::remove {w start n} {
    if {$n <= 0} { return "" }
    set u [undo_off $w]
    if {[winfo class $w] eq "Text"} {
        $w delete ime_anchor "ime_anchor + $n chars"
        $w mark set insert ime_anchor
    } else {
        $w delete $start [expr {$start + $n}]
        $w icursor $start
    }
    undo_on $w $u
    return ""
}
proc ::sstw_ime::commit {w n} {
    if {$n <= 0 || [winfo class $w] ne "Text"} { return "" }
    set s [$w get ime_anchor "ime_anchor + $n chars"]
    set u [undo_off $w]
    $w delete ime_anchor "ime_anchor + $n chars"
    undo_on $w $u
    $w insert ime_anchor $s
    return ""
}
proc ::sstw_ime::insert {w s} {
    $w insert insert $s
    if {[winfo class $w] eq "Text"} { $w see insert }
    return ""
}
proc ::sstw_ime::caret {w top} {
    set b [$w bbox insert]
    if {$b eq ""} { return "" }
    lassign $b x y bw h
    list [expr {$x + [winfo rootx $w] - [winfo rootx $top]}] \
         [expr {$y + [winfo rooty $w] - [winfo rooty $top]}] $h
}
"""


class _RawTcl:
    """Tcl C API 직접 호출 (tkinter 를 거치지 않음 → 창 프로시저 안에서도 안전)."""

    TCL_GLOBAL_ONLY = 1
    TCL_EVAL_GLOBAL = 0x20000

    def __init__(self):
        self.dll = None
        self.interp = None

    def ok(self):
        return self.dll is not None and self.interp is not None

    @staticmethod
    def _find_dll():
        names = ("tcl86t.dll", "tcl86.dll", "tcl90.dll", "tcl90t.dll", "tcl9tcl90.dll")
        try:
            k32 = ctypes.windll.kernel32
            k32.GetModuleHandleW.restype = ctypes.c_void_p
            for n in names:
                if k32.GetModuleHandleW(n):
                    return ctypes.CDLL(n)          # Tcl API 는 cdecl
        except Exception:
            pass
        for n in ("libtcl8.6.so", "libtcl9.0.so", "libtcl8.6.dylib"):   # 테스트(Linux)용
            try:
                return ctypes.CDLL(n)
            except OSError:
                continue
        return None

    def init(self, widget):
        """설치 시(일반 파이썬 문맥) 한 번 — 이때는 tkinter 사용이 안전하다."""
        if self.ok():
            return True
        try:
            dll = self._find_dll()
            if dll is None:
                return False
            vp, cp = ctypes.c_void_p, ctypes.c_char_p
            dll.Tcl_EvalEx.argtypes = (vp, cp, ctypes.c_int, ctypes.c_int)
            dll.Tcl_EvalEx.restype = ctypes.c_int
            dll.Tcl_GetStringResult.argtypes = (vp,)
            dll.Tcl_GetStringResult.restype = cp
            dll.Tcl_SetVar2.argtypes = (vp, cp, cp, cp, ctypes.c_int)
            dll.Tcl_SetVar2.restype = cp
            dll.Tcl_SaveInterpState.argtypes = (vp, ctypes.c_int)
            dll.Tcl_SaveInterpState.restype = vp
            dll.Tcl_RestoreInterpState.argtypes = (vp, vp)
            dll.Tcl_RestoreInterpState.restype = ctypes.c_int
            widget.tk.eval(_TCL_PROCS)                     # 프로시저 정의 (설치 시 1회)
            self.interp = ctypes.c_void_p(int(widget.tk.interpaddr()))
            self.dll = dll
            # 자체 점검 — 직접 호출 경로가 실제로 동작해야만 훅을 건다
            if self.call("alive", str(widget)) != "1":
                self.dll = self.interp = None
                return False
            return True
        except Exception as ex:
            _dlog("rawtcl-init-fail", 0, repr(ex))
            self.dll = self.interp = None
            return False

    def call(self, proc, *args):
        """::sstw_ime::<proc> 실행 → 결과 문자열 (오류면 None).
        인자는 Tcl 배열 변수로 넘기고, 바깥 Tcl 명령의 결과 상태는 저장·복원한다."""
        if not self.ok():
            return None
        dll, ip = self.dll, self.interp
        state = dll.Tcl_SaveInterpState(ip, 0)
        try:
            refs = []
            for i, v in enumerate(args):
                dll.Tcl_SetVar2(ip, b"::sstw_ime::a", str(i).encode(),
                                str(v).encode("utf-8"), self.TCL_GLOBAL_ONLY)
                refs.append("$::sstw_ime::a(%d)" % i)
            script = ("::sstw_ime::%s %s" % (proc, " ".join(refs))).encode()
            code = dll.Tcl_EvalEx(ip, script, -1, self.TCL_EVAL_GLOBAL)
            r = dll.Tcl_GetStringResult(ip)
            res = r.decode("utf-8", "replace") if r is not None else ""
            if code != 0:
                _dlog("rawtcl-error", 0, "%s: %s" % (proc, res))
                return None
            return res
        except Exception as ex:
            _dlog("rawtcl-exc", 0, repr(ex))
            return None
        finally:
            try:
                dll.Tcl_RestoreInterpState(ip, state)
            except Exception:
                pass


_RAW = _RawTcl()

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
imm32.ImmNotifyIME.argtypes = (HIMC, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD)
imm32.ImmNotifyIME.restype = wintypes.BOOL
NI_COMPOSITIONSTR = 0x0015
CPS_COMPLETE = 0x0001
CPS_CANCEL = 0x0004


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
_HOOKS = {}    # HWND → _WindowHook (Toplevel 창·래퍼 창마다 하나)
_GRAVE = []    # 해제한 훅도 콜백 객체는 끝까지 보관 (remove() 설명 참고)
_IME_MSGS = (WM_IME_STARTCOMPOSITION, WM_IME_COMPOSITION, WM_IME_ENDCOMPOSITION)


class _WindowHook:
    """Toplevel(또는 그 래퍼) 창 하나에 거는 서브클래스.
    WM_IME_* 가 오면 지금 Tk 포커스를 가진 글자 칸의 조합기로 넘긴다.

    ※ 이 클래스의 _proc 와 그 아래에서 불리는 모든 코드는 tkinter 를 쓰지 않는다
      (순수 파이썬 + Win32 ctypes + _RAW Tcl C API 만). 이유는 _RawTcl 위 설명 참고."""

    def __init__(self, hwnd, toplevel):
        self.hwnd = hwnd
        self.composers = {}       # 위젯 경로 → ImeComposer
        self.active = None        # 조합 중인 조합기 (START~END 동안 고정)
        self._cb = SUBCLASSPROC(self._proc)
        self._sid = _next_id[0]
        _next_id[0] += 1
        self.ok = bool(_SetWindowSubclass(hwnd, self._cb, self._sid, 0))
        _dlog("hook", hwnd, "ok" if self.ok else "fail")

    def remove(self):
        try:
            _RemoveWindowSubclass(self.hwnd, self._cb, self._sid)
        except Exception:
            pass
        _HOOKS.pop(self.hwnd, None)
        # [v2.12.5] 콜백 객체는 절대 해제하지 않는다. 이 remove() 는 <Destroy> 바인딩에서
        # 불리는데, 그 바인딩 자체가 이 훅의 창 프로시저 실행 도중(Tk 가 메시지 처리 끝에
        # 이벤트 큐를 돌릴 때) 실행될 수 있다. 그때 콜백 코드가 해제되면 돌아갈 곳이
        # 사라져 프로세스가 죽는다. 훅 하나는 수백 바이트 — 보관 비용은 무시할 만하다.
        _GRAVE.append(self)

    def focused(self):
        """Tk 포커스를 가진 위젯의 조합기 (없으면 None) — Tcl C API 로 조회."""
        path = _RAW.call("focus")
        comp = self.composers.get(path) if path else None
        if comp is not None and comp._alive():
            return comp
        return None

    def _proc(self, hwnd, msg, wp, lp, uid, ref):
        try:
            if msg == WM_IME_SETCONTEXT:
                if self.focused() is not None:
                    # 조합창·안내창 표시 비트를 끈다 (후보창은 남김) — 보조 안전장치
                    lp = int(lp) & ~(ISC_SHOWUICOMPOSITIONWINDOW | ISC_SHOWUIGUIDELINE)
            elif msg in _IME_MSGS:
                comp = self.active if msg != WM_IME_STARTCOMPOSITION else None
                if comp is None or not comp._alive():
                    comp = self.focused()
                self.active = None if msg == WM_IME_ENDCOMPOSITION else comp
                if comp is not None:
                    comp._proc(hwnd, msg, wp, lp, uid, ref, _direct=True)
                    return 0      # 기본 처리(→ IME 흰 조합창)로 절대 넘기지 않는다
        except Exception as ex:
            _dlog("hook-error", hwnd, repr(ex))
            if msg in _IME_MSGS:
                return 0
        return _DefSubclassProc(hwnd, msg, wp, lp)


def _hook_for(hwnd, toplevel):
    if not hwnd:
        return None
    h = _HOOKS.get(hwnd)
    if h is None:
        try:
            h = _WindowHook(hwnd, toplevel)
        except Exception:
            _dlog("hook-exception", hwnd)
            return None
        if not h.ok:
            return None
        _HOOKS[hwnd] = h
    return h


class ImeComposer:
    """위젯(Text 또는 Entry)마다 하나. 흰 조합창 없이 인라인으로 조합한다.
    편집은 전부 _RAW(Tcl C API) 로 — 창 프로시저 안에서 불려도 안전."""

    def __init__(self, widget, bg=None, fg=None, font=None):
        self.widget = widget
        self.path = str(widget)
        self.is_text = isinstance(widget, tk.Text)
        self._comp_len = 0          # 지금 위젯 안에 들어 있는 조합 글자 수
        self._comp_start = 0        # Entry: 조합 시작 인덱스
        self._hooks = []
        try:
            self.top = widget.winfo_toplevel()
            self.top_path = str(self.top)
        except Exception:
            self.top, self.top_path = None, ""
        try:
            # IME 문맥을 읽고 쓸 창 = 실제로 포커스를 받는 Toplevel 창
            self.hwnd = int(self.top.winfo_id()) if self.top is not None else 0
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
            # 래퍼 창은 화면에 처음 뜰 때 만들어진다 — 포커스를 받을 때 확인해 설치
            widget.bind("<FocusIn>", lambda e: self._install(), add="+")
            # 포커스가 떠날 때 조합 중 글자를 '지우지' 않고 확정한다.
            widget.bind("<FocusOut>", lambda e: self.commit_comp(), add="+")
        except Exception:
            pass
        widget._ime_composer = self     # 위젯이 살아 있는 동안 참조 유지
        _LIVE.append(self)

    # -- 설치 / 해제 (일반 파이썬 문맥 — tkinter 사용 가능) -----------------
    def _target_hwnds(self):
        out = []
        if self.top is None:
            return out
        try:
            out.append(int(self.top.winfo_id()))          # Toplevel 창 (실제 포커스)
        except Exception:
            pass
        try:
            fr = int(self.top.wm_frame(), 16)              # 바깥 래퍼 창 (보험)
            if fr and fr not in out:
                out.append(fr)
        except Exception:
            pass
        return out

    def _install(self):
        if not _RAW.ok():
            return          # 안전한 편집 경로가 없으면 훅을 걸지 않는다 (기본 입력 유지)
        for hwnd in self._target_hwnds():
            h = _hook_for(hwnd, self.top)
            if h is not None:
                h.composers[self.path] = self
                if h not in self._hooks:
                    self._hooks.append(h)

    def _on_destroy(self, e=None):
        if e is not None and getattr(e, "widget", self.widget) is not self.widget:
            return
        for h in list(self._hooks):
            if h.composers.get(self.path) is self:
                del h.composers[self.path]
            if h.active is self:
                h.active = None
            if not h.composers:
                h.remove()
        self._hooks = []
        if self in _LIVE:
            _LIVE.remove(self)

    # -- 창 프로시저 처리 (여기부터 아래는 tkinter 금지) -------------------
    def _proc(self, hwnd, msg, wp, lp, uid=0, ref=0, _direct=False):
        """WM_IME_* 처리 — START/COMPOSITION/END 는 항상 0 (기본 처리로 넘기지 않음).

        Tk 8.6 TkWinChildProc 는 GCS_RESULTSTR 없는 WM_IME_COMPOSITION 을
        DefWindowProcW 로 넘기고, 그러면 IME 가 자체 흰 조합창을 그린다.
        여기서 전부 처리하고 0 을 돌려주므로 기본 IME 창은 조합 사실을 모른다.
        (후보창·한자 변환은 WM_IME_NOTIFY 경로라 그대로 동작한다.)
        """
        self._imm_hwnd = hwnd
        try:
            if msg == WM_IME_SETCONTEXT:
                _dlog("SETCONTEXT", hwnd, hex(int(lp) & 0xFFFFFFFF))
                lp = int(lp) & ~(ISC_SHOWUICOMPOSITIONWINDOW | ISC_SHOWUIGUIDELINE)
            elif msg == WM_IME_STARTCOMPOSITION:
                _dlog("START", hwnd)
                self._remove_comp()
                self._begin()
                self._offscreen(hwnd)
                self._place_candidate(hwnd)
                return 0
            elif msg == WM_IME_COMPOSITION:
                self.handle_composition(int(lp) & 0xFFFFFFFF)
                self._offscreen(hwnd)
                self._place_candidate(hwnd)
                return 0
            elif msg == WM_IME_ENDCOMPOSITION:
                _dlog("END", hwnd)
                self._remove_comp()
                return 0
        except Exception as ex:
            _dlog("proc-error", hwnd, repr(ex))
            if msg in _IME_MSGS:
                return 0
        if _direct:
            return 0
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
        elif flags == 0:
            # lParam 0 = 조합 취소(백스페이스로 마지막 자모 삭제 등) — 남은 조합 글자 정리
            self._remove_comp()
        return handled

    # -- IME 창 위치 (Win32 만) ---------------------------------------------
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
        """커서 위치 (x, y, 높이) — Toplevel 창 기준 클라이언트 좌표."""
        r = _RAW.call("caret", self.path, self.top_path)
        try:
            x, y, h = (int(float(v)) for v in r.split())
            return x, y, h
        except Exception:
            return None

    def _read(self, kind):
        try:
            hw = getattr(self, "_imm_hwnd", None) or self.hwnd
            ctx = imm32.ImmGetContext(hw)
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
                imm32.ImmReleaseContext(hw, ctx)
        except Exception:
            return ""

    # -- 위젯 편집 (전부 Tcl C API) -----------------------------------------
    def _alive(self):
        return _RAW.call("alive", self.path) == "1"

    def _begin(self):
        """조합 시작 — 선택 영역이 있으면 지우고 그 자리에서 시작 (일반 타자와 동일)."""
        if self._alive():
            _RAW.call("begin", self.path)

    def _show_comp(self, s):
        """조합 중 글자를 위젯 안에 인라인으로 (빈 문자열이면 제거)."""
        if not s and not self._comp_len:
            return
        if not self._alive():
            self._comp_len = 0
            return
        r = _RAW.call("show", self.path, self._comp_start, self._comp_len, s)
        try:
            start, ln = (int(v) for v in r.split())
            self._comp_start, self._comp_len = start, ln
        except Exception:
            _dlog("show-comp-error", self.hwnd, repr(r))
            self._comp_len = 0

    def _remove_comp(self):
        """인라인 조합 글자 제거 + 커서를 조합 시작점으로."""
        if self._comp_len and self._alive():
            _RAW.call("remove", self.path, self._comp_start, self._comp_len)
        self._comp_len = 0

    def commit_comp(self):
        """조합 중 글자를 그대로 확정한다 (포커스 이동·창 닫기 직전 등).

        1) IME 에 '지금 확정' 을 요청 — 대부분 IME 는 즉시 GCS_RESULTSTR 를 보내고
           창 프로시저가 평소처럼 처리한다.
        2) 그래도 인라인 글자가 남아 있으면(IME 가 응답 안 함) 화면의 글자를
           확정 글자로 바꾸고, IME 쪽 조합은 취소해 나중에 중복 삽입되지 않게 한다.
        """
        if not self._comp_len or not self._alive():
            self._comp_len = 0
            return
        self._notify(CPS_COMPLETE)
        if not self._comp_len:
            return
        _RAW.call("commit", self.path, self._comp_len)   # Entry 는 이미 일반 글자
        self._comp_len = 0
        self._notify(CPS_CANCEL)

    def _notify(self, action):
        try:
            hw = getattr(self, "_imm_hwnd", None) or self.hwnd
            ctx = imm32.ImmGetContext(hw)
            if not ctx:
                return
            try:
                imm32.ImmNotifyIME(ctx, NI_COMPOSITIONSTR, action, 0)
            finally:
                imm32.ImmReleaseContext(hw, ctx)
        except Exception:
            pass

    def _insert_result(self, s):
        """확정 글자 삽입 — 일반 타자와 똑같이 실행 취소 기록에 남는다.
        (메모 자동 저장 등 <<Modified>> 는 insert 로 자동 발생 — Tk 가 큐에 넣어
         나중에 안전한 문맥에서 파이썬 바인딩을 부른다)"""
        if self._alive():
            _RAW.call("insert", self.path, s)


def install(widget, bg=None, fg=None, font=None):
    """위젯에 설치 — 흰 조합창 제거 + 인라인 조합. 실패해도 입력은 항상 안전.
    Tcl 직접 호출 경로가 확인되지 않으면 훅을 걸지 않는다 (흰 상자는 남아도 강제종료는 없음)."""
    try:
        if not _RAW.init(widget):
            _dlog("install-skip-no-rawtcl", 0)
            return None
        return ImeComposer(widget, bg, fg, font)
    except Exception:
        _dlog("install-exception", 0)
        return None


_AUTO_CLASSES = ("Entry", "TEntry", "TCombobox")


def install_all(root):
    """[v2.12.6] 앱 전체의 한 줄 입력칸에 자동 설치 — 칸이 처음 포커스를 받을 때.
    (클래스 바인딩이라 앞으로 만들어지는 창의 칸에도 적용된다. 이미 설치된 칸은 건너뜀)"""
    try:
        if not _RAW.init(root):
            return False

        def _on_focus(e):
            w = e.widget
            if isinstance(w, str) or getattr(w, "_ime_composer", None) is not None:
                return
            try:
                if str(w.cget("state")) in ("readonly", "disabled"):
                    return
            except Exception:
                pass
            comp = install(w)
            if comp is not None:
                comp._install()
        for cls in _AUTO_CLASSES:
            root.bind_class(cls, "<FocusIn>", _on_focus, add="+")
        return True
    except Exception:
        _dlog("install-all-exception", 0)
        return False

