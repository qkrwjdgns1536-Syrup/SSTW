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
# -- [v2.12.2] 콜백 안전: Tk 작업 지연 실행 ---------------------------------
# 윈도 프로시저(콜백) 안에서 Tk 를 호출하면 Tk 가 이벤트를 처리하던 중첩 상태와
# GIL 이 충돌해 "PyEval_RestoreThread" 치명 오류로 프로세스가 죽는다 (사용자: 한글
# 입력하면 강제종료). 콜백은 순수 ctypes 만 쓰고 Tk 작업은 아래 큐로 넘긴다.
_PENDING = []
_PEND_ARMED = [False]

def _drain_pending(_ptr=None):
    _PEND_ARMED[0] = False
    items = list(_PENDING)
    del _PENDING[:len(items)]
    for comp, hwnd, msg, wp, lp, uid, ref, pre in items:
        try:
            comp._proc(hwnd, msg, wp, lp, uid, ref, _direct=True, _preread=pre)
        except Exception as ex:
            _dlog("defer-error", hwnd, repr(ex))
    return 0

_RUNNER_CB = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_void_p)(_drain_pending)

def _schedule_pending():
    if _PEND_ARMED[0]:
        return
    _PEND_ARMED[0] = True
    try:
        ctypes.pythonapi.Py_AddPendingCall(ctypes.cast(_RUNNER_CB, ctypes.c_void_p), None)
    except Exception:
        _PEND_ARMED[0] = False

# -- [v2.12.2] Tcl C 직접 호출 — 콜백 안에서 'focus' 를 안전하게 물어보기 위함 --
# Tkinter 의 tk.call 은 GIL 을 품다가 다시 잡는 과정에서 콜백과 충돌해 프로세스가
# 죽지만, Tcl C API 는 그냥 C 함수 호출이라 안전하다.
_TCL_DLL = None
_INTERP_ADDR = None

def _init_tcl(widget):
    global _TCL_DLL, _INTERP_ADDR
    try:
        _INTERP_ADDR = int(widget.tk.interpaddr())
    except Exception:
        _INTERP_ADDR = None
    if _TCL_DLL is None:
        k32 = ctypes.windll.kernel32
        for name in ("tcl90t.dll", "tcl90.dll", "tcl86t.dll", "tcl86.dll"):
            h = k32.GetModuleHandleW(name)
            if h:
                dll = ctypes.WinDLL(name)
                try:
                    dll.Tcl_EvalEx.argtypes = (ctypes.c_void_p, ctypes.c_char_p,
                                               ctypes.c_int, ctypes.c_int)
                    dll.Tcl_EvalEx.restype = ctypes.c_int
                    dll.Tcl_GetStringResult.argtypes = (ctypes.c_void_p,)
                    dll.Tcl_GetStringResult.restype = ctypes.c_char_p
                    _TCL_DLL = dll
                except Exception:
                    pass
                break

def _tcl(script):
    """Tcl 명령 실행 → 결과 문자열 (실패 시 ""). 콜백에서 안전."""
    if not (_TCL_DLL and _INTERP_ADDR):
        return ""
    try:
        ip = ctypes.c_void_p(_INTERP_ADDR)
        if _TCL_DLL.Tcl_EvalEx(ip, script.encode("utf-8"), -1, 0) != 0:
            return ""
        r = _TCL_DLL.Tcl_GetStringResult(ip)
        return r.decode("utf-8", "replace") if r else ""
    except Exception:
        return ""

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
_IME_MSGS = (WM_IME_STARTCOMPOSITION, WM_IME_COMPOSITION, WM_IME_ENDCOMPOSITION)


class _WindowHook:
    """Toplevel(또는 그 래퍼) 창 하나에 거는 서브클래스.
    WM_IME_* 가 오면 지금 Tk 포커스를 가진 글자 칸의 조합기로 넘긴다."""

    def __init__(self, hwnd, toplevel):
        self.hwnd = hwnd
        self.toplevel = toplevel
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

    def focused(self):
        """Tk 포커스를 가진 위젯의 조합기 (없으면 None).
        [v2.12.2] tk.call 대신 <<FocusIn>> 캐시를 쓴다 — 콜백에서 Tk 호출 금지."""
        path = _tcl("focus")
        if not path:
            # 폴백: Tcl C 호출이 못 쓰는 환경(테스트 스텁 등) — 실 콜백에선 _tcl 이 성공해
            # 여기 오지 않는다 (Tk 재진입 위험은 그때뿐)
            try:
                path = str(self.toplevel.tk.call("focus"))
            except Exception:
                path = None
        path = path or getattr(self, "_focus_path", None)
        comp = self.composers.get(path) if path else None
        if comp is not None and comp._alive():
            return comp
        if not path and len(self.composers) == 1:
            comp = next(iter(self.composers.values()))   # 포커스 확인 불가 시 안전 폴백
            return comp if comp._alive() else None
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
                # [v2.12.2] active 수명주기는 포커스 조회 성공과 무관하게 유지 —
                # END 에서 반드시 비워야 다음 조합이 새지 않는다 (테스트 발견)
                if msg == WM_IME_ENDCOMPOSITION:
                    self.active = None
                elif comp is not None:
                    self.active = comp
                if comp is not None:
                    # [v2.12.2] 여기서는 순수 ctypes 만 — 문자열을 '지금' 판독해 두고
                    # Tk 작업(글자 삽입 등)은 큐로 넘겨 루프 바깥에서 실행한다.
                    pre = None
                    if msg == WM_IME_COMPOSITION:
                        try:
                            pre = comp._preread_ime(hwnd, int(lp) & 0xFFFFFFFF)
                        except Exception:
                            pre = None
                    _PENDING.append((comp, hwnd, msg, wp, lp, uid, ref, pre))
                    _schedule_pending()
                    return 0      # 기본 처리(→ IME 흰 조합창)로 절대 넘기지 않는다
        except Exception as ex:
            _dlog("hook-error", hwnd, repr(ex))
            if msg in _IME_MSGS and self.active is not None:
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
    """위젯(Text 또는 Entry)마다 하나. 흰 조합창 없이 인라인으로 조합한다."""

    def __init__(self, widget, bg=None, fg=None, font=None):
        self.widget = widget
        self.is_text = isinstance(widget, tk.Text)
        self._comp_len = 0          # 지금 위젯 안에 들어 있는 조합 글자 수
        self._comp_start = 0        # Entry: 조합 시작 인덱스
        self._hooks = []
        try:
            self.top = widget.winfo_toplevel()
        except Exception:
            self.top = None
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
            # [v2.12] 포커스가 떠날 때 조합 중 글자를 '지우지' 않고 확정한다.
            widget.bind("<FocusOut>", lambda e: self.commit_comp(), add="+")
        except Exception:
            pass
        widget._ime_composer = self     # 위젯이 살아 있는 동안 참조 유지
        _LIVE.append(self)

    # -- 설치 / 해제 -------------------------------------------------------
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
        path = str(self.widget)
        for hwnd in self._target_hwnds():
            h = _hook_for(hwnd, self.top)
            if h is not None:
                h.composers[path] = self
                if h not in self._hooks:
                    self._hooks.append(h)
                # [v2.12.2] 포커스 추적 — 콜백에서 tk.call("focus") 를 쓰지 않기 위함
                try:
                    self.widget.bind("<<FocusIn>>",
                                     lambda e, p=path, hh=h: setattr(hh, "_focus_path", p)
                                     or setattr(hh, "_focus_seen", True), add="+")
                    self.widget.bind("<<FocusOut>>",
                                     lambda e, hh=h: setattr(hh, "_focus_path", None)
                                     or setattr(hh, "_focus_seen", True), add="+")
                except Exception:
                    pass

    def _on_destroy(self, e=None):
        if e is not None and getattr(e, "widget", self.widget) is not self.widget:
            return
        path = str(self.widget)
        for h in list(self._hooks):
            if h.composers.get(path) is self:
                del h.composers[path]
            if h.active is self:
                h.active = None
            if not h.composers:
                h.remove()
        self._hooks = []
        if self in _LIVE:
            _LIVE.remove(self)

    # -- 창 프로시저 (훅이 포커스 위젯에 맞춰 호출) -------------------------
    def _proc(self, hwnd, msg, wp, lp, uid=0, ref=0, _direct=False, _preread=None):
        """WM_IME_* 처리 — START/COMPOSITION/END 는 항상 0 (기본 처리로 넘기지 않음).

        Tk 8.6 TkWinChildProc 는 GCS_RESULTSTR 없는 WM_IME_COMPOSITION 을
        DefWindowProcW 로 넘기고, 그러면 IME 가 자체 흰 조합창을 그린다.
        여기서 전부 처리하고 0 을 돌려주므로 기본 IME 창은 조합 사실을 모른다.
        (후보창·한자 변환은 WM_IME_NOTIFY 경로라 그대로 동작한다.)
        """
        self._imm_hwnd = hwnd
        try:
            if msg == WM_IME_SETCONTEXT:
                # 조합창·안내창만 숨기고 후보창(한자 목록)은 남긴다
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
                _rd = None
                if _preread is not None:
                    _rd = lambda k: (_preread or {}).get(k, "")
                self.handle_composition(int(lp) & 0xFFFFFFFF, read=_rd)
                self._offscreen(hwnd)
                self._place_candidate(hwnd)
                return 0              # 조합 중이든 확정이든 기본 처리로 넘기지 않는다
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

    def _preread_ime(self, hwnd, flags):
        """GCS_RESULTSTR/GCS_COMPSTR 문자열을 '지금' 읽어 둔다 (순수 ctypes).
        확정 문자열은 메시지 처리가 끝나면 IME 가 정리하므로 사전 판독이 안전하다."""
        out = {}
        try:
            self._imm_hwnd = hwnd
            for flag in (GCS_RESULTSTR, GCS_COMPSTR):
                if flags & flag:
                    out[flag] = self._read(flag)   # 순수 ctypes (Tk 무관)
        except Exception:
            pass
        return out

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
            # (커서 이동 등 다른 플래그만 온 경우는 그대로 둔다)
            self._remove_comp()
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
        """커서 위치 (x, y, 높이) — Toplevel 창 기준 클라이언트 좌표."""
        try:
            bbox = self.widget.bbox("insert")
        except Exception:
            return None
        if not bbox:
            return None
        x, y, _w, h = bbox
        # bbox 는 글자 칸 기준 — IME 창 좌표는 메시지를 받는 Toplevel 창 기준이다
        try:
            x += self.widget.winfo_rootx() - self.top.winfo_rootx()
            y += self.widget.winfo_rooty() - self.top.winfo_rooty()
        except Exception:
            pass
        return int(x), int(y), int(h)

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

    def commit_comp(self):
        """조합 중 글자를 그대로 확정한다 (포커스 이동·창 닫기 직전 등).

        1) IME 에 '지금 확정' 을 요청 — 대부분 IME 는 즉시 GCS_RESULTSTR 를 보내고
           _proc 가 평소처럼 처리한다.
        2) 그래도 인라인 글자가 남아 있으면(IME 가 응답 안 함) 화면의 글자를
           확정 글자로 바꾸고, IME 쪽 조합은 취소해 나중에 중복 삽입되지 않게 한다.
        """
        if not self._comp_len or not self._alive():
            return
        self._notify(CPS_COMPLETE)
        if not self._comp_len:
            return
        w = self.widget
        try:
            if self.is_text:
                w.tag_remove(COMP_TAG, ANCHOR, f"{ANCHOR}+{self._comp_len}c")
                # 실행 취소 기록에 남도록 지웠다가 다시 넣는다
                s = w.get(ANCHOR, f"{ANCHOR}+{self._comp_len}c")
                prev = self._undo_off()
                try:
                    w.delete(ANCHOR, f"{ANCHOR}+{self._comp_len}c")
                finally:
                    self._undo_restore(prev)
                w.insert(ANCHOR, s)
            # Entry 는 이미 일반 글자로 들어가 있다
        except Exception as ex:
            _dlog("commit-comp-error", self.hwnd, repr(ex))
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
        _init_tcl(widget)
        return ImeComposer(widget, bg, fg, font)
    except Exception:
        _dlog("install-exception", 0)
        return None
