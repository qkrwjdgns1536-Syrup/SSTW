# -*- coding: utf-8 -*-
"""한글 IME 조합 미리보기 — 흰 상자(OS 조합창) 대신 위젯 색상으로 그린다.

Tk 는 WM_IME_COMPOSITION 을 직접 처리하지 않아, 조합 중인 글자가
Windows 기본 조합창(흰 배경 + 검은 글씨)으로 떠 버린다. (한글 입력 시에만 보임)

특히 Windows 11 의 Microsoft 한글 IME 는 TSF 기반이라,
WM_IME_SETCONTEXT 에서 ISC_SHOWUICOMPOSITIONWINDOW 비트만 제거하는 것으로는
IME 가 자체 그리는 조합창/후보창을 막을 수 없다. 게다가 그 조합창은 우리
스레드가 아닌 IME/TSF UI 쪽(예: TextInputHost 프로세스)에 속해 있을 수 있어
EnumThreadWindows(현재 스레드)만으로는 절대 잡히지 않는 것이
이전 시도들의 실패 원인이었다.

따라서 벨트와 멜빵으로 막는다:
  0) TSF UIElement 가리기    — ITfUIElementSink 를 등록하고 BeginUIElement 에서
     *pbShow=FALSE 를 돌려주면, IME 가 조합/후보 UI 를 아예 그리지 않는다
     (Chrome 이 한글 조합창을 직접 그릴 때 쓰는 정석 API). 실패해도 안전.
  1) IMM 기본 조합창 끄기      — WM_IME_SETCONTEXT 스월 (기존 유지)
  2) 조합 시작 시 즉시 숨김    — 우리 스레드(EnumThreadWindows)는 물론
     전체 최상위 창(EnumWindows)까지 뒤져 IME 계열 창을 찾아 SW_HIDE.
     단, 다음 중 하나인 창만 건드린다:
       (a) 우리 프로세스의 창  (b) 소유자 체인이 우리 앱 톱레벨
       (c) 우리 위젯이 포그라운드일 때 "새로 나타난" IME 계열 창
     → 다른 앱의 IME 창은 절대 건드리지 않는다!
  3) z-order 백업              — 숨기기가 먹히지 않으면 HWND_BOTTOM 으로
     눌러 topmost 메모 창이 가리게 함 (SetWindowPos)
  4) 조합창 위치 조종          — ImmSetCompositionWindow(CFS_POINT / CFS_EXCLUDE)
     로 IME 기본 창 위치를 커서 주변으로 강제
  5) 조합 활성 동안만 40ms 폴링 — IME 가 창을 다시 띄우면 즉시 재숨김.
     조합이 끝나면 즉시 폴링 중단 → 유휴 전력 소모 없음 (가벼운 앱이 최우선)

디버그 로깅: 환경변수 SCHEDULETIMER_IME_DEBUG=1 일 때만 조합 시작/종료 시
주변 창 정보를 %TEMP%\\ime_debug.txt 에 기록한다. (환경변수 없으면 완전 꺼짐)

조합 미리보기는 앱 색상 topmost Toplevel 로 직접 그리고, 확정 문자열은
위젯(Text/Entry 공통 "insert" 인덱스)에 직접 넣는다. (중복 삽입 없음)

안전장치: 모든 처리는 try/except 로 감싸며, 예외 시 조용히 무시하고
DefSubclassProc(기본 동작)을 그대로 호출한다 — 절대 입력을 막지 않는다.
"""
import ctypes
import os
import time

# ---------------------------------------------------------------------------
# 0) TSF ITfUIElementSink — IME 가 조합/후보 UI 를 아예 그리지 않게 한다.
#    (Win11 MS 한글 IME 는 TSF 기반 — 이 방식이 근본 해결책)
#    GUID 출처: Windows SDK msctf.h / Wine msctf.idl (검증 완료)
# ---------------------------------------------------------------------------
CLSID_TF_ThreadManager = "{529A9E6B-6587-4F23-AB9E-9C7D683E3C50}"
IID_IUnknown = "{00000000-0000-0000-C000-000000000046}"
IID_ITfSource = "{4EA48A35-60AE-446F-8FD6-E6A8D82459F7}"
IID_ITfUIElementSink = "{EA1EA136-19DF-11D7-A6D2-00065B84435C}"
IID_ITfUIElementMgr = "{EA1EA135-19DF-11D7-A6D2-00065B84435C}"
E_NOINTERFACE = 0x80004002

_tsf_state = {"cookie": None, "keep": []}   # COM 객체 GC 방지 보관함


class _TsfGuid(ctypes.Structure):
    _fields_ = [("Data1", ctypes.c_uint32), ("Data2", ctypes.c_uint16),
                ("Data3", ctypes.c_uint16), ("Data4", ctypes.c_ubyte * 8)]


def _tsf_guid(s):
    g = _TsfGuid()
    ctypes.windll.ole32.CLSIDFromString(s, ctypes.byref(g))
    return g


def _tsf_vfunc(ptr, idx, restype, *argtypes):
    """COM 객체 vtable 의 idx 번째 함수를 ctypes 콜러블로 만든다."""
    vptr = ctypes.cast(ptr, ctypes.POINTER(ctypes.c_void_p))
    vtbl = ctypes.cast(vptr[0], ctypes.POINTER(ctypes.c_void_p))
    proto = ctypes.WINFUNCTYPE(restype, ctypes.c_void_p, *argtypes)
    return proto(vtbl[idx])


def _tsf_install(log=None):
    """ITfUIElementSink 등록 — 실패해도 조용히 None (입력에 영향 없음)."""
    if _tsf_state["cookie"] is not None:
        return _tsf_state["cookie"]
    try:
        ole32 = ctypes.windll.ole32
        hr = ole32.CoInitializeEx(None, 0x2)      # COINIT_APARTMENTTHREADED
        if hr not in (0, 1):                      # S_OK / S_FALSE
            if log:
                log("tsf CoInitializeEx hr=%x" % (hr & 0xFFFFFFFF))
            return None

        # --- 싱크 COM 객체 (vtable 6개: QI/AddRef/Release/Begin/Update/End) ---
        GuidPtr = ctypes.POINTER(_TsfGuid)
        QI = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, GuidPtr,
                                ctypes.POINTER(ctypes.c_void_p))
        AREF = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)
        BEGIN = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.c_uint32,
                                   ctypes.POINTER(ctypes.c_int))
        UPD = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.c_uint32)
        END = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.c_uint32)

        iid_sink = _tsf_guid(IID_ITfUIElementSink)
        iid_unk = _tsf_guid(IID_IUnknown)
        refcnt = [1]

        def _qi(this, riid, ppv):
            try:
                if riid and (ctypes.string_at(riid, 16) == ctypes.string_at(
                        ctypes.byref(iid_unk), 16) or ctypes.string_at(riid, 16) ==
                        ctypes.string_at(ctypes.byref(iid_sink), 16)):
                    refcnt[0] += 1
                    ppv[0] = this
                    return 0
            except Exception:
                pass
            ppv[0] = None
            return E_NOINTERFACE

        def _addref(this):
            refcnt[0] += 1
            return refcnt[0]

        def _release(this):
            refcnt[0] -= 1
            return max(refcnt[0], 0)

        def _begin(this, uid, pshow):
            # *pbShow = FALSE → IME 가 이 UI 를 그리지 않는다 (흰 상자 제거 핵심)
            try:
                if pshow:
                    pshow[0] = 0
                if log:
                    log("tsf BeginUIElement id=%d show=0" % uid)
            except Exception:
                pass
            return 0

        def _upd(this, uid):
            return 0

        def _end(this, uid):
            return 0

        cbs = [QI(_qi), AREF(_addref), AREF(_release),
               BEGIN(_begin), UPD(_upd), END(_end)]
        vtbl = (ctypes.c_void_p * 6)()
        for i, cb in enumerate(cbs):
            vtbl[i] = ctypes.cast(cb, ctypes.c_void_p)

        class _SinkObj(ctypes.Structure):
            _fields_ = [("vtbl", ctypes.c_void_p)]

        sink = _SinkObj()
        sink.vtbl = ctypes.addressof(vtbl)

        # --- ThreadManager 생성 ---
        punk = ctypes.c_void_p()
        hr = ole32.CoCreateInstance(ctypes.byref(_tsf_guid(CLSID_TF_ThreadManager)),
                                    None, 1,                                  # CLSCTX_INPROC_SERVER
                                    ctypes.byref(_tsf_guid(IID_IUnknown)),
                                    ctypes.byref(punk))
        if hr != 0 or not punk.value:
            if log:
                log("tsf CoCreateInstance hr=%x" % (hr & 0xFFFFFFFF))
            return None

        # --- ITfSource 얻기: (1) ThreadMgr QI → (2) UIElementMgr QI 경유 ---
        src = ctypes.c_void_p()
        qi = _tsf_vfunc(punk, 0, ctypes.c_long, GuidPtr,
                        ctypes.POINTER(ctypes.c_void_p))
        hr = qi(punk, ctypes.byref(_tsf_guid(IID_ITfSource)), ctypes.byref(src))
        if hr != 0:
            mgr = ctypes.c_void_p()
            hr2 = qi(punk, ctypes.byref(_tsf_guid(IID_ITfUIElementMgr)), ctypes.byref(mgr))
            if hr2 == 0 and mgr.value:
                qi2 = _tsf_vfunc(mgr, 0, ctypes.c_long, GuidPtr,
                                 ctypes.POINTER(ctypes.c_void_p))
                hr = qi2(mgr, ctypes.byref(_tsf_guid(IID_ITfSource)), ctypes.byref(src))
                _tsf_state["keep"].append(mgr)
        if hr != 0 or not src.value:
            if log:
                log("tsf ITfSource QI hr=%x" % (hr & 0xFFFFFFFF))
            return None

        # --- AdviseSink (ITfSource vtable 3번) ---
        cookie = ctypes.c_uint32()
        advise = _tsf_vfunc(src, 3, ctypes.c_long, GuidPtr, ctypes.c_void_p,
                            ctypes.POINTER(ctypes.c_uint32))
        hr = advise(src, ctypes.byref(iid_sink), ctypes.byref(sink),
                    ctypes.byref(cookie))
        if hr != 0:
            if log:
                log("tsf AdviseSink hr=%x" % (hr & 0xFFFFFFFF))
            return None

        _tsf_state["cookie"] = cookie.value
        _tsf_state["keep"] += [vtbl, sink, cbs, punk, src, iid_sink, iid_unk]
        if log:
            log("tsf UIElementSink OK cookie=%d" % cookie.value)
        return cookie.value
    except Exception as ex:
        if log:
            log("tsf install fail: %r" % ex)
        return None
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
CFS_POINT = 0x0002
CFS_EXCLUDE = 0x0080
HWND_BOTTOM = 1
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOACTIVATE = 0x0010

# IME 가 띄우는 조합창/후보창의 클래스 이름 (대문자 비교용)
_IME_CLASSES = {"IME", "MSCTFIME UI", "COMPOSITION", "CANDIDATE"}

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


class COMPOSITIONFORM(ctypes.Structure):
    """ImmSetCompositionWindow 용 구조체 — 조합창 위치를 우리가 지정한다."""
    _fields_ = [("dwStyle", wintypes.DWORD),
                ("ptCurrentPos", wintypes.POINT),
                ("ptArea", wintypes.POINT)]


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
imm32.ImmSetCompositionWindow.argtypes = [ctypes.c_void_p,
                                          ctypes.POINTER(COMPOSITIONFORM)]
imm32.ImmSetCompositionWindow.restype = wintypes.BOOL

user32.EnumThreadWindows.argtypes = [wintypes.DWORD, ENUMPROC, wintypes.LPARAM]
user32.EnumThreadWindows.restype = wintypes.BOOL
user32.EnumWindows.argtypes = [ENUMPROC, wintypes.LPARAM]
user32.EnumWindows.restype = wintypes.BOOL
user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetClassNameW.restype = ctypes.c_int
user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
user32.ShowWindow.restype = wintypes.BOOL
user32.IsWindowVisible.argtypes = [wintypes.HWND]
user32.IsWindowVisible.restype = wintypes.BOOL
user32.IsWindow.argtypes = [wintypes.HWND]
user32.IsWindow.restype = wintypes.BOOL
user32.GetWindow.argtypes = [wintypes.HWND, ctypes.c_uint]
user32.GetWindow.restype = wintypes.HWND
user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND,
                                            ctypes.POINTER(wintypes.DWORD)]
user32.GetWindowThreadProcessId.restype = wintypes.DWORD
user32.GetForegroundWindow.restype = wintypes.HWND
user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int,
                                ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                ctypes.c_uint]
user32.SetWindowPos.restype = wintypes.BOOL
kernel32.GetCurrentThreadId.restype = wintypes.DWORD

_REG = {}
_UID = 0x494D45          # 서브클래스 식별자 ('IME')


# -- 공통 Win32 헬퍼 -------------------------------------------------------

def _class_name(hwnd):
    """윈도우 클래스 이름 조회 (실패 시 빈 문자열)."""
    try:
        buf = ctypes.create_unicode_buffer(256)
        if user32.GetClassNameW(hwnd, buf, 256):
            return buf.value
    except Exception:
        pass
    return ""


def _win_thread_pid(hwnd):
    """(threadid, processid) 조회 — 실패 시 (0, 0)."""
    try:
        pid = wintypes.DWORD(0)
        tid = user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        return int(tid), int(pid.value)
    except Exception:
        return 0, 0


def _is_ime_class(cls):
    """IME 계열 조합창/후보창 클래스인지 판별 (대소문자 무시)."""
    u = cls.upper()
    return (u in _IME_CLASSES
            or "IME" in u      # "IME", "IMM32.IME", "MSCTFIME UI" 등
            or "CAND" in u)    # 후보창(candidate) 계열


# -- 디버그 로깅 (환경변수 SCHEDULETIMER_IME_DEBUG=1 일 때만 완전 가동) -----

def _debug_on():
    try:
        return os.environ.get("SCHEDULETIMER_IME_DEBUG") == "1"
    except Exception:
        return False


def _debug_log(tag, self_hwnd=0):
    """조합 시작/종료 시점의 주변 창 정보를 %TEMP%\\ime_debug.txt 에 남긴다.

    (hwnd, class, visible, owner, threadid) + pid 를 기록 — 흰 상자 버그의
    원인 창이 어느 프로세스/스레드에 속하는지 실사용자 PC 에서 추적하기 위함.
    환경변수가 없으면 이 함수는 즉시 반환 — 전력/성능 영향 0.
    """
    if not _debug_on():
        return
    try:
        rows = []

        def _cb(hwnd, _lparam):
            try:
                cls = _class_name(hwnd)
                vis = 1 if user32.IsWindowVisible(hwnd) else 0
                owner = user32.GetWindow(hwnd, GW_OWNER)
                tid, pid = _win_thread_pid(hwnd)
                mark = " [IME]" if _is_ime_class(cls) else ""
                r = wintypes.RECT()
                user32.GetWindowRect(hwnd, ctypes.byref(r))
                rows.append(
                    "  hwnd=0x%08X class=%-24s visible=%d owner=0x%08X "
                    "tid=%d pid=%d rect=%dx%d@%d,%d%s" % (
                        int(hwnd or 0), '"%s"' % cls, vis,
                        int(owner or 0), tid, pid,
                        r.right - r.left, r.bottom - r.top, r.left, r.top, mark))
            except Exception:
                pass
            return True

        try:
            cb = ENUMPROC(_cb)
            user32.EnumWindows(cb, 0)
            rows.append("  -- children of self_hwnd --")
            if self_hwnd:
                cb2 = ENUMPROC(_cb)
                user32.EnumChildWindows(self_hwnd, cb2, 0)
        except Exception:
            pass
        fg = 0
        try:
            fg = int(user32.GetForegroundWindow() or 0)
        except Exception:
            pass
        path = os.path.join(os.environ.get("TEMP") or ".", "ime_debug.txt")
        with open(path, "a", encoding="utf-8") as f:
            f.write("=== %s %s self_hwnd=0x%08X pid=%d tid=%d fg=0x%08X ===\n"
                    % (time.strftime("%Y-%m-%d %H:%M:%S"), tag,
                       int(self_hwnd or 0), os.getpid(),
                       kernel32.GetCurrentThreadId(), fg))
            f.write("\n".join(rows) + "\n")
    except Exception:
        pass


class ImeComposer:
    """위젯 하나에 대한 한글 조합 미리보기 처리기."""

    def __init__(self, widget, bg, fg, font):
        self.widget = widget
        self.bg, self.fg, self.font = bg, fg, font
        self.hwnd = widget.winfo_id()
        self._pid = os.getpid()
        self._tip = None
        self._poll_id = None      # 조합 중에만 살아 있는 after 핸들
        self._empty = 0           # 조합 문자열 연속 결측 횟수
        self._ime_seen = None     # 조합 시작 시점의 "보이는" IME 창 스냅샷
        self._ime_targets = set() # "새로 나타난 IME 창"으로 판정된 창 (영구 추적)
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

    # -- OS 조합창/후보창 판별 --------------------------------------------
    def _is_our_window(self, hwnd, top):
        """(a) 우리 프로세스의 창이거나 (b) 소유자 체인이 우리 앱 톱레벨인지."""
        try:
            _tid, pid = _win_thread_pid(hwnd)
            if pid and pid == self._pid:
                return True
        except Exception:
            pass
        try:
            w = hwnd
            for _ in range(8):        # 소유자 체인 최대 8단계 추적
                w = user32.GetWindow(w, GW_OWNER)
                if not w:
                    return False
                if top and w == top:
                    return True
                _t, p = _win_thread_pid(w)
                if p and p == self._pid:
                    return True
        except Exception:
            pass
        return False

    def _fg_is_ours(self, top):
        """우리 위젯(우리 스레드 창)이 포그라운드인지 판별."""
        try:
            fg = user32.GetForegroundWindow()
            if not fg:
                return False
            if top and fg == top:
                return True
            return user32.GetWindowThreadProcessId(fg, None) == \
                kernel32.GetCurrentThreadId()
        except Exception:
            return False

    def _snapshot_ime(self):
        """조합 시작 시점에 보이는 IME 계열 창을 기록한다.

        스냅샷에 있던 창 = "원래 있던 창"(다른 앱의 IME 창 포함) → 보호.
        스냅샷에 없는 창 = "조합 중 새로 나타난 창" → (c) 조건으로만 처리.
        """
        seen = set()
        try:
            def _cb(hwnd, _lparam):
                try:
                    if _is_ime_class(_class_name(hwnd)) and \
                            user32.IsWindowVisible(hwnd):
                        seen.add(hwnd)
                except Exception:
                    pass
                return True

            cb = ENUMPROC(_cb)
            user32.EnumWindows(cb, 0)
        except Exception:
            pass
        self._ime_seen = seen

    def _begin_session(self):
        """조합 세션 시작 — 스냅샷이 없으면 지금 시점으로 찍는다."""
        if self._ime_seen is None:
            self._snapshot_ime()

    # -- OS 조합창/후보창 숨기기 ------------------------------------------
    def _hide_ime_windows(self):
        """IME 조합창/후보창을 찾아 숨긴다 (우리 것만! — 벨트+멜빵).

        1) 우리 스레드(EnumThreadWindows) + 전체 최상위 창(EnumWindows) 열거
        2) 클래스가 IME 계열이고 보이는 창 중, (a)우리 프로세스 /
           (b)소유자 체인이 우리 앱 / (c)포그라운드+새로 나타난 창 만 처리
        3) ShowWindow(SW_HIDE) 후에도 보이면 z-order 를 HWND_BOTTOM 으로
           눌러 topmost 메모 창이 가리게 함
        """
        try:
            top = self.widget.winfo_toplevel().winfo_id()
        except Exception:
            top = 0
        self._begin_session()
        fg_ok = self._fg_is_ours(top)
        snap = self._ime_seen or frozenset()

        def _cb(hwnd, _lparam):
            try:
                if not hwnd or hwnd == self.hwnd or hwnd == top:
                    return True
                cls = _class_name(hwnd)
                ime_like = _is_ime_class(cls)
                if not user32.IsWindowVisible(hwnd):
                    return True
                ours = self._is_our_window(hwnd, top)
                if not ime_like:
                    # IME 계열이 아닌 창: "조합 중 새로 나타난 작은 외부 창"만
                    # (흰 상자가 IME 클래스가 아닐 수도 있어 — 벨트+멜빵)
                    if ours:
                        return True      # 우리 위젯 본체는 절대 안 건드림
                    r = wintypes.RECT()
                    user32.GetWindowRect(hwnd, ctypes.byref(r))
                    small = (r.right - r.left) < 520 and (r.bottom - r.top) < 260
                    new = fg_ok and hwnd not in snap and small
                    if not (hwnd in self._ime_targets or new):
                        return True
                    if new and len(self._ime_targets) < 128:
                        self._ime_targets.add(hwnd)
                else:
                    known = hwnd in self._ime_targets
                    new = fg_ok and hwnd not in snap
                    if not (ours or known or new):
                        return True       # 다른 앱의 IME 창 → 절대 건드리지 않음
                    if new and len(self._ime_targets) < 128:
                        self._ime_targets.add(hwnd)
                user32.ShowWindow(hwnd, SW_HIDE)
                # 백업: 숨기기가 먹히지 않으면 z-order 맨 아래로 눌러 가린다
                if user32.IsWindowVisible(hwnd):
                    user32.SetWindowPos(hwnd, HWND_BOTTOM, 0, 0, 0, 0,
                                        SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)
            except Exception:
                pass
            return True   # 계속 열거

        try:
            cb = ENUMPROC(_cb)   # 콜백 GC 방지: 호출 동안 참조 유지
            user32.EnumThreadWindows(kernel32.GetCurrentThreadId(), cb, 0)
            user32.EnumWindows(cb, 0)
            # 우리 창의 자식창까지 — 조합창이 자식으로 붙는 경우가 있다
            if top:
                cb2 = ENUMPROC(_cb)
                user32.EnumChildWindows(top, cb2, 0)
        except Exception:
            pass

    # -- 조합창 위치 조종 (IME 기본 창을 커서로 강제 이동) -----------------
    def _set_comp_pos(self):
        """ImmSetCompositionWindow — 조합창 위치를 커서로 지정하고,
        CFS_EXCLUDE 로 커서 줄(텍스트 영역)을 피해 배치한다."""
        try:
            bbox = self.widget.bbox("insert")
            if not bbox:
                return
            x, y, _w, h = bbox
            ctx = imm32.ImmGetContext(self.hwnd)
            if not ctx:
                return
            try:
                cf = COMPOSITIONFORM()
                cf.dwStyle = CFS_POINT
                cf.ptCurrentPos.x, cf.ptCurrentPos.y = int(x), int(y)
                imm32.ImmSetCompositionWindow(ctx, ctypes.byref(cf))
                # 필요시 CFS_EXCLUDE — 커서 줄을 피해 배치 (창 위치를 우리가 제어)
                cf.dwStyle = CFS_EXCLUDE
                cf.ptCurrentPos.x, cf.ptCurrentPos.y = int(x), int(y)
                cf.ptArea.x, cf.ptArea.y = int(x), int(y + h)
                imm32.ImmSetCompositionWindow(ctx, ctypes.byref(cf))
            finally:
                imm32.ImmReleaseContext(self.hwnd, ctx)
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
        """조합 종료: 폴링 중단 + 미리보기 제거 + 세션 정리."""
        self._stop_poll()
        self._empty = 0
        self._ime_seen = None     # 다음 조합은 새 스냅샷으로 시작
        self._hide()

    # -- 창 프로시저 -------------------------------------------------------
    def _subclass(self, hwnd, msg, wp, lp, uid, ref):
        try:
            if msg == WM_IME_SETCONTEXT:
                # IMM 기본 조합창(흰 상자)을 끄고, 새 조합 세션의 기준선을 찍는다
                lp &= ~ISC_SHOWUICOMPOSITIONWINDOW
                self._ime_seen = None
                self._begin_session()
                self._hide_ime_windows()
            elif msg == WM_IME_STARTCOMPOSITION:
                self._begin_session()
                _debug_log("START", self.hwnd)   # 디버그: 주변 창 스냅샷 기록
                self._set_comp_pos()             # IME 기본 창 위치를 커서로 강제
                self._start_poll()
                self._hide_ime_windows()
                return 0                      # 기본 조합 UI 띄우지 않기
            elif msg == WM_IME_COMPOSITION:
                # lp == 0 은 "현재 상태를 직접 조회하라"는 뜻 → 두 값 모두 조회
                res = self._read(GCS_RESULTSTR) if (lp == 0 or lp & GCS_RESULTSTR) else ""
                comp = self._read(GCS_COMPSTR) if (lp == 0 or lp & GCS_COMPSTR) else ""
                self._begin_session()
                self._set_comp_pos()
                self._hide_ime_windows()
                self._start_poll()
                self._safe_idle(lambda: self._apply(res, comp))
                return 0                      # 완전히 소비 — 중복 삽입/흰 상자 방지
            elif msg == WM_IME_ENDCOMPOSITION:
                _debug_log("END", self.hwnd)     # 디버그: 종료 시점 창 목록 기록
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
        log = (lambda m: _debug_log(m, 0)) if _debug_on() else None
        _tsf_install(log)          # TSF UIElement 가리기 (프로세스당 1회, 실패해도 안전)
        return ImeComposer(widget, bg, fg, font)
    except Exception:
        return None
