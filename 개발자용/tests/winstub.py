# Linux(+Xvfb) 에서 SSTW 를 띄우기 위한 Win32 흉내 — 테스트 전용 (앱 빌드에는 포함되지 않음)
# 실행: xvfb-run -a python3 개발자용/tests/test_v212.py
import ctypes
import os
import sys
import tempfile


class _Fn:
    def __init__(self, name):
        self.__name__ = name
        self.argtypes = None
        self.restype = None

    def __call__(self, *a, **k):
        if self.__name__ in ("SetWindowSubclass", "RemoveWindowSubclass"):
            return 1      # 서브클래스 설치는 성공한 것으로
        return 0


class _Dll:
    def __init__(self, *a, **k):
        pass

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        f = _Fn(name)
        setattr(self, name, f)
        return f


class _WinDll:
    def __getattr__(self, name):
        d = _Dll()
        setattr(self, name, d)
        return d


ctypes.windll = _WinDll()
ctypes.WinDLL = _Dll
ctypes.WINFUNCTYPE = ctypes.CFUNCTYPE
ctypes.get_last_error = lambda: 0

APPDATA = os.environ.get("SSTW_TEST_APPDATA") or tempfile.mkdtemp(prefix="sstw_")
os.environ["APPDATA"] = APPDATA
sys.path.insert(0, os.environ.get("SSTW_APP") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "app"))

# Windows 전용 커서 이름을 X11 이름으로 (화면 확인 전용)
import tkinter as _tk
_CUR = {"size_nw_se": "bottom_right_corner", "size_ne_sw": "bottom_left_corner",
        "size_we": "sb_h_double_arrow", "size_ns": "sb_v_double_arrow", "size": "fleur",
        "no": "X_cursor", "uparrow": "sb_up_arrow", "wait": "watch"}
_orig_opts = _tk.Misc._options


def _opts(self, cnf, kw=None):
    res = _orig_opts(self, cnf, kw)
    for i in range(0, len(res) - 1, 2):
        if res[i] == "-cursor" and res[i + 1] in _CUR:
            res = res[:i + 1] + (_CUR[res[i + 1]],) + res[i + 2:]
    return res


_tk.Misc._options = _opts
