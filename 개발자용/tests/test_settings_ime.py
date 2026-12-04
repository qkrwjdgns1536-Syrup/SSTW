# 설정창 시나리오: 그룹 이름 칸(Entry)에 한글 입력 + 칸 삭제·재생성 반복 (v2.12.3 에서 즉사)
# 실행: xvfb-run -a python3 개발자용/tests/test_settings_ime.py
import ctypes as c
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
import winstub  # noqa: F401
import tkinter as tk
import ime_fix

root = tk.Tk()
win = tk.Toplevel(root)
hw = int(win.winfo_id())
state = {"entry": None, "n": 0, "rebuilt": 0, "typed": []}


def make_entry():
    if state["entry"] is not None:
        state["typed"].append(state["entry"].get())
        state["entry"].destroy()          # 설정창이 행을 다시 그릴 때처럼
        state["rebuilt"] += 1
    e = tk.Entry(win)
    e.pack()
    ime_fix.install(e)
    win.update()
    e.focus_force()
    win.update()
    state["entry"] = e


make_entry()
seq = [(ime_fix.WM_IME_STARTCOMPOSITION, 0, None)]
for res, cs in (("", "ㅇ"), ("", "워"), ("", "월"), ("월", "ㅅ"), ("", "수"), ("수", "ㄱ"), ("", "그"), ("", "금")):
    seq.append((ime_fix.WM_IME_COMPOSITION,
                (ime_fix.GCS_RESULTSTR if res else 0) | ime_fix.GCS_COMPSTR, (res, cs)))
seq += [(ime_fix.WM_IME_COMPOSITION, ime_fix.GCS_RESULTSTR, ("금", "")),
        (ime_fix.WM_IME_ENDCOMPOSITION, 0, None)]
ROUNDS = 15
tcl = c.CDLL("libtcl8.6.so")
tcl.Tcl_CreateTimerHandler.argtypes = (c.c_int, c.c_void_p, c.c_void_p)


def wndproc(_):
    i = state["n"] % len(seq)
    if i == 0 and state["n"] // len(seq) > state["rebuilt"] and state.get("waiting") is None:
        state["waiting"] = True           # 한 단어 끝 → 파이썬 쪽(after)에서 칸 재생성
        return
    msg, flags, data = seq[i]
    comp = getattr(state["entry"], "_ime_composer", None)
    if comp is not None and data is not None:
        comp._read = lambda k, d=data: d[0] if k == ime_fix.GCS_RESULTSTR else d[1]
    h = ime_fix._HOOKS.get(hw)
    if h is not None:
        h._proc(hw, msg, 0, flags, 0, 0)
        h._proc(hw, 0x0200, 0, 0, 0, 0)
    state["n"] += 1
    tcl.Tcl_CreateTimerHandler(1, CB, None)


CB = c.CFUNCTYPE(None, c.c_void_p)(wndproc)


def pump():
    if state.get("waiting"):
        state["waiting"] = None
        if state["rebuilt"] + 1 >= ROUNDS:
            state["typed"].append(state["entry"].get())
            root.after(50, root.quit)
            return
        make_entry()
        tcl.Tcl_CreateTimerHandler(1, CB, None)
    root.after(2, pump)


tcl.Tcl_CreateTimerHandler(1, CB, None)
pump()
root.mainloop()
ok = len(state["typed"]) == ROUNDS and all(t == "월수금" for t in state["typed"])
print("살아남음 — 칸 재생성 %d회, 입력 결과 %s" % (state["rebuilt"], "모두 '월수금'" if ok else state["typed"][:3]))
sys.stdout.flush()
os._exit(0 if ok else 1)
