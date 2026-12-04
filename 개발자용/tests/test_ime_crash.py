# 한글 입력 강제종료 재현 테스트 (v2.12.1~v2.12.3 에서 즉사, v2.12.4 에서 통과)
# Windows 에서 창 프로시저는 Tk 이벤트 루프 안(DispatchMessage)에서 불린다.
# 여기서는 Tcl 타이머 콜백(ctypes)으로 같은 상황을 만든다.
# 실행: xvfb-run -a python3 개발자용/tests/test_ime_crash.py
import ctypes as c
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
import winstub  # noqa: F401
import tkinter as tk
import ime_fix

root = tk.Tk()
top = tk.Toplevel(root)
t = tk.Text(top, undo=True)
t.pack()
mods = []
t.bind("<<Modified>>", lambda e: (mods.append(1), t.edit_modified(False)))
ime_fix.install(t)
top.update()
t.focus_force()
top.update()
t.insert("1.0", "대한민국")
t.mark_set("insert", "1.2")
hw = int(top.winfo_id())
hook = ime_fix._HOOKS[hw]
comp = t._ime_composer
seq = [(ime_fix.WM_IME_STARTCOMPOSITION, 0, None)]
seq += [(ime_fix.WM_IME_COMPOSITION, ime_fix.GCS_COMPSTR, ("", x)) for x in ("ㅎ", "하", "한")]
seq += [(ime_fix.WM_IME_COMPOSITION, ime_fix.GCS_RESULTSTR, ("한", "")),
        (ime_fix.WM_IME_ENDCOMPOSITION, 0, None)]
N = len(seq) * 20
n = [0]
tcl = c.CDLL("libtcl8.6.so")
tcl.Tcl_CreateTimerHandler.argtypes = (c.c_int, c.c_void_p, c.c_void_p)


def wndproc(_):
    msg, flags, data = seq[n[0] % len(seq)]
    if data is not None:
        comp._read = lambda k, d=data: d[0] if k == ime_fix.GCS_RESULTSTR else d[1]
    hook._proc(hw, msg, 0, flags, 0, 0)
    hook._proc(hw, 0x0200, 0, 0, 0, 0)      # WM_MOUSEMOVE — 모든 메시지가 이 훅을 지난다
    n[0] += 1
    if n[0] < N:
        tcl.Tcl_CreateTimerHandler(1, CB, None)


CB = c.CFUNCTYPE(None, c.c_void_p)(wndproc)
tcl.Tcl_CreateTimerHandler(1, CB, None)


def tick():
    if n[0] >= N:
        root.after(100, root.quit)
    else:
        root.after(1, tick)


tick()
root.mainloop()
txt = t.get("1.0", "end-1c")
ok = txt == "대한" + "한" * 20 + "민국"
print("살아남음 — 한글 조합 %d회, 결과 %s, <<Modified>> %d회" % (n[0], "정상" if ok else repr(txt[:12]), len(mods)))
sys.stdout.flush()
os._exit(0 if ok else 1)
