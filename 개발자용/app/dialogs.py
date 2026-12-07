"""SSTW 확인/안내 창 — tkinter.messagebox 대신 (v2.12.20).

Windows 기본 메시지 상자는 주인 창(타이머)이 있는 모니터에 떠서, 설정창은 주 모니터에
있는데 확인 창은 보조 모니터에 뜨는 일이 있었다 (사용자 요청: 모든 창은 연관된 창 근처에).
이 창은 '그 질문을 띄운 창' 바로 위 가운데에 뜬다. 외부 패키지 없음.

messagebox 와 같은 이름·인자: showinfo / showwarning / showerror / askyesno /
askokcancel / askyesnocancel (title, message, parent=...) + askstring.
"""
import tkinter as tk

from resize import center_over, win_rect

BG = "#ffffff"
FG = "#222222"
MUTE = "#666666"
ACCENT = "#f2b632"
FONT = ("Malgun Gothic", 10)
_ICON = {"info": ("ℹ", "#1e88e5"), "warning": ("⚠", "#fb8c00"),
         "error": ("✖", "#e53935"), "question": ("?", "#1e88e5")}


def _owner(parent):
    """부모가 없으면 지금 포커스가 있는 창 → 그것도 없으면 기본 루트."""
    if parent is not None:
        try:
            if parent.winfo_exists():
                return parent.winfo_toplevel()
        except Exception:
            pass
    root = tk._default_root
    try:
        f = root.focus_get() if root is not None else None
        if f is not None:
            return f.winfo_toplevel()
    except Exception:
        pass
    return root


def _visible(win):
    try:
        return bool(win.winfo_viewable()) and win.state() != "withdrawn"
    except Exception:
        return False


def _dialog(kind, title, message, buttons, default, cancel, parent=None, entry=None):
    """buttons: [(글자, 값)] — 고른 값을 돌려준다 (창 닫기/Esc = cancel)."""
    owner = _owner(parent)
    dlg = tk.Toplevel(owner)
    dlg.withdraw()
    dlg.title(title or "SSTW")
    dlg.configure(bg=BG)
    dlg.resizable(False, False)
    try:
        dlg.attributes("-topmost", True)      # 위젯 창들이 늘 위에 있어 그 위로
    except tk.TclError:
        pass
    result = {"v": cancel}

    body = tk.Frame(dlg, bg=BG)
    body.pack(fill="both", expand=True, padx=18, pady=(16, 8))
    ico, col = _ICON.get(kind, _ICON["info"])
    tk.Label(body, text=ico, bg=BG, fg=col, font=("Segoe UI Symbol", 18, "bold")
             ).pack(side="left", anchor="n", padx=(0, 12))
    tk.Label(body, text=str(message or ""), bg=BG, fg=FG, font=FONT,
             justify="left", anchor="w", wraplength=340).pack(side="left", fill="x")
    var = None
    if entry is not None:
        var = tk.StringVar(value=entry)
        ent = tk.Entry(dlg, textvariable=var, font=FONT, relief="solid", bd=1)
        ent.pack(fill="x", padx=18, pady=(0, 6))
        ent.select_range(0, "end")

    bar = tk.Frame(dlg, bg="#f4f4f4")
    bar.pack(fill="x", side="bottom")

    def pick(v):
        result["v"] = (var.get() if (var is not None and v is True) else v) \
            if entry is not None else v
        dlg.destroy()

    first = None
    for text, val in reversed(buttons):
        primary = val == default
        b = tk.Button(bar, text=text, font=FONT, width=8, relief="flat", bd=0,
                      bg=ACCENT if primary else "#e6e6e6", fg=FG,
                      activebackground="#e0a520" if primary else "#d6d6d6",
                      cursor="hand2", command=lambda v=val: pick(v))
        b.pack(side="right", padx=(0, 8), pady=10)
        if primary:
            first = b
    dlg.protocol("WM_DELETE_WINDOW", lambda: pick(cancel))
    dlg.bind("<Escape>", lambda e: pick(cancel))
    dlg.bind("<Return>", lambda e: pick(default))

    # 띄운 창 바로 위 가운데 — 그 창이 있는 모니터 안으로
    dlg.update_idletasks()
    w, h = max(300, dlg.winfo_reqwidth()), dlg.winfo_reqheight()
    sw, sh = dlg.winfo_screenwidth(), dlg.winfo_screenheight()
    try:
        if owner is not None and _visible(owner):
            x, y = center_over(win_rect(owner), w, h, sw, sh)
        else:
            x, y = (sw - w) // 2, (sh - h) // 2
    except Exception:
        x, y = (sw - w) // 2, (sh - h) // 2
    dlg.geometry(f"{w}x{h}+{x}+{y}")
    dlg.deiconify()
    dlg.lift()
    try:
        dlg.focus_force()
        if entry is not None:
            ent.focus_set()
        elif first is not None:
            first.focus_set()
        dlg.grab_set()
    except tk.TclError:
        pass
    dlg.wait_window()
    return result["v"]


def showinfo(title=None, message=None, parent=None, **_kw):
    return _dialog("info", title, message, [("확인", "ok")], "ok", "ok", parent)


def showwarning(title=None, message=None, parent=None, **_kw):
    return _dialog("warning", title, message, [("확인", "ok")], "ok", "ok", parent)


def showerror(title=None, message=None, parent=None, **_kw):
    return _dialog("error", title, message, [("확인", "ok")], "ok", "ok", parent)


def askyesno(title=None, message=None, parent=None, **_kw):
    return bool(_dialog("question", title, message, [("예", True), ("아니요", False)],
                        True, False, parent))


def askokcancel(title=None, message=None, parent=None, **_kw):
    return bool(_dialog("question", title, message, [("확인", True), ("취소", False)],
                        True, False, parent))


def askyesnocancel(title=None, message=None, parent=None, **_kw):
    return _dialog("question", title, message,
                   [("예", True), ("아니요", False), ("취소", None)], True, None, parent)


def askstring(title=None, prompt=None, parent=None, initialvalue="", **_kw):
    v = _dialog("question", title, prompt, [("확인", True), ("취소", None)], True, None,
                parent, entry=str(initialvalue or ""))
    return v if isinstance(v, str) else None
