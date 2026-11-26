# -*- coding: utf-8 -*-
"""포스트잇 메모 위젯.

- 타이핑하면 자동 저장 (사용자가 지우지 않는 한 계속 유지)
- ✕ 는 창만 닫음 (내용 유지). 내용을 완전히 지웠을 때만 메모가 삭제됨
- "이 메모 완전히 지우기"는 확인 후에만 삭제 (실수 방지)
- 크기 조절: 오른쪽 아래 모서리 손잡이(◢) 드래그
- 축소: 상단바 더블클릭 또는 ○ 버튼 → 구석의 동그라미, 클릭하면 복원
- Ctrl+Z(실행 취소) / Ctrl+Y(다시 실행) / Ctrl+C·X·V / Ctrl+A 지원
- 앱을 다시 실행하면 저장된 메모가 그대로 복원됨
"""
import json
import os
import tkinter as tk
from tkinter import messagebox
import uuid

from collapse import CollapseCircle

NOTE_BG = "#fdf3a0"        # 포스트잇 노랑
NOTE_BORDER = "#d9c862"
NOTE_TEXT = "#3a3426"
NOTE_MUTE = "#93824d"
NOTE_SEL = "#e8d98a"       # 선택 영역 (하얀색 방지)
NOTE_W, NOTE_H = 320, 280
MIN_W, MIN_H = 200, 150
FONT = ("Malgun Gothic", 11)


# ---------------------------------------------------------------------------
# 메모 저장소 (notes.json)
# ---------------------------------------------------------------------------

class NotesStore:
    def __init__(self, path):
        self.path = path
        self.notes = []
        self._load()

    def _load(self):
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                data = json.load(f)
            self.notes = [n for n in data.get("notes", [])
                          if isinstance(n, dict) and n.get("id")]
        except Exception:
            self.notes = []

    def save(self):
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            with open(self.path, "w", encoding="utf-8") as f:
                json.dump({"notes": self.notes}, f, ensure_ascii=False, indent=2)
        except Exception:
            pass

    def add(self, note):
        self.notes.append(note)
        self.save()

    def get(self, nid):
        return next((n for n in self.notes if n.get("id") == nid), None)

    def update(self, nid, **fields):
        n = self.get(nid)
        if n is not None:
            n.update(fields)
            self.save()

    def remove(self, nid):
        self.notes = [n for n in self.notes if n.get("id") != nid]
        self.save()


# ---------------------------------------------------------------------------
# 포스트잇 창
# ---------------------------------------------------------------------------

class StickyNote(tk.Toplevel):
    def __init__(self, manager, note):
        super().__init__(manager.root)
        self.manager = manager
        self.note = note
        self._save_job = None

        self.overrideredirect(True)
        # ※ 투명 처리(transparentcolor)를 쓰지 않는다 — 한글 IME 입력이
        #    흰 상자로 뜨거나 어긋나는 버그의 원인임
        self.configure(bg=NOTE_BG, highlightthickness=1,
                       highlightbackground=NOTE_BORDER)

        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        w = max(MIN_W, min(int(note.get("w", NOTE_W)), sw))
        h = max(MIN_H, min(int(note.get("h", NOTE_H)), sh))
        x = max(0, min(int(note.get("x", (sw - w) // 2)), sw - w))
        y = max(0, min(int(note.get("y", (sh - h) // 2)), sh - h))
        self.geometry(f"{w}x{h}+{x}+{y}")

        # 상단바 (드래그 이동 · 더블클릭 축소 · 제목 입력 · 버튼들)
        self.header = tk.Frame(self, bg=NOTE_BG)
        self.header.pack(fill="x", padx=8, pady=(6, 2))
        self.pin_lbl = tk.Label(self.header, text="📌", bg=NOTE_BG,
                                font=("Segoe UI", 9), cursor="fleur")
        self.pin_lbl.pack(side="left")
        self.title_entry = tk.Entry(self.header, font=("Malgun Gothic", 9, "bold"),
                                    bg=NOTE_BG, fg=NOTE_TEXT, insertbackground=NOTE_TEXT,
                                    relief="flat", bd=0, width=14, highlightthickness=0)
        self.title_entry.pack(side="left", padx=(4, 0))
        self.title_entry.insert(0, note.get("title", ""))
        self.title_entry.bind("<KeyRelease>", lambda e: self._save_title())
        self.title_entry.bind("<FocusOut>", lambda e: self._save_title())
        self.title_entry.bind("<Return>", lambda e: self.text.focus_set())
        self._btn(self.header, "✕", self.close)
        self._btn(self.header, "○", self.toggle_collapse)
        self._btn(self.header, "＋", self.manager.new_note)

        # 메모 본문
        self.text = tk.Text(self, wrap="word", font=FONT,
                            bg=NOTE_BG, fg=NOTE_TEXT, insertbackground=NOTE_TEXT,
                            selectbackground=NOTE_SEL, selectforeground=NOTE_TEXT,
                            relief="flat", bd=0, highlightthickness=0,
                            padx=12, pady=8, undo=True, maxundo=-1)
        self.text.pack(fill="both", expand=True, padx=8, pady=(2, 8))
        self.text.insert("1.0", note.get("text", ""))
        self.text.edit_modified(False)

        # 크기 조절 손잡이
        self.grip = tk.Label(self, text="◢", bg=NOTE_BG, fg=NOTE_MUTE,
                             cursor="sizing", font=("Segoe UI", 8))
        self.grip.place(relx=1.0, rely=1.0, anchor="se")
        self.grip.bind("<Button-1>", self._resize_start)
        self.grip.bind("<B1-Motion>", self._resize_move)
        self.grip.bind("<ButtonRelease-1>", self._resize_end)
        self.bind("<ButtonRelease-1>", self._resize_end)   # 놓침 방지 (창 전체)

        # 자동 저장
        self.text.bind("<<Modified>>", self._on_modified)
        self.bind("<FocusOut>", lambda e: self.save_now())

        # 편집 단축키 (Ctrl+Z / Y / C / X / V / A)
        self.text.bind("<Control-z>", self._undo)
        self.text.bind("<Control-y>", self._redo)
        self.text.bind("<Control-Shift-Z>", self._redo)
        self.text.bind("<Control-a>", self._select_all)
        self.text.bind("<Control-c>", self._copy)
        self.text.bind("<Control-x>", self._cut)
        self.text.bind("<Control-v>", self._paste)

        # 상단바: 드래그 이동 / 더블클릭 축소 / 우클릭 메뉴
        for item in (self.header, self.pin_lbl):
            item.bind("<Button-1>", self._drag_start)
            item.bind("<B1-Motion>", self._drag_move)
            item.bind("<ButtonRelease-1>", self._drag_end)
            item.bind("<Double-Button-1>", lambda e: self.toggle_collapse())
            item.bind("<Button-3>", self._menu)

        self.after(50, self.text.focus_set)

    # -- 버튼 --------------------------------------------------------------
    def _btn(self, parent, label, cmd):
        lbl = tk.Label(parent, text=label, bg=NOTE_BG, fg=NOTE_MUTE,
                       font=("Segoe UI", 11), cursor="hand2", padx=6)
        lbl.pack(side="right")
        lbl.bind("<Button-1>", lambda e: cmd())
        lbl.bind("<Enter>", lambda e: lbl.config(fg=NOTE_TEXT))
        lbl.bind("<Leave>", lambda e: lbl.config(fg=NOTE_MUTE))

    def _menu(self, e):
        menu = tk.Menu(self, tearoff=0, bg="#fffbe0", fg=NOTE_TEXT,
                       activebackground=NOTE_BORDER, bd=0, font=("Segoe UI", 10))
        menu.add_command(label="새 메모", command=self.manager.new_note)
        menu.add_command(label="이 메모 완전히 지우기", command=self.delete_permanently)
        menu.tk_popup(e.x_root, e.y_root)

    # -- 창 이동 -----------------------------------------------------------
    def _drag_start(self, e):
        self._dx, self._dy = e.x_root - self.winfo_x(), e.y_root - self.winfo_y()

    def _drag_move(self, e):
        self.geometry(f"+{e.x_root - self._dx}+{e.y_root - self._dy}")

    def _drag_end(self, e):
        self.note["x"] = e.x_root - self._dx
        self.note["y"] = e.y_root - self._dy
        self.manager.store.update(self.note["id"], x=self.note["x"], y=self.note["y"])

    # -- 크기 조절 ---------------------------------------------------------
    def _resize_start(self, e):
        self._rx, self._ry = e.x_root, e.y_root
        self._rw, self._rh = self.winfo_width(), self.winfo_height()

    def _resize_move(self, e):
        w = max(MIN_W, self._rw + (e.x_root - self._rx))
        h = max(MIN_H, self._rh + (e.y_root - self._ry))
        self.geometry(f"{w}x{h}")

    def _resize_end(self, e=None):
        self.note["w"], self.note["h"] = self.winfo_width(), self.winfo_height()
        self.manager.store.update(self.note["id"], w=self.note["w"], h=self.note["h"])

    # -- 축소 / 복원 -------------------------------------------------------
    def toggle_collapse(self):
        if self in self.manager.collapsed:
            self.restore()
        else:
            self.collapse()

    def collapse(self):
        self.save_now()
        self.withdraw()
        self.manager.note_collapsed(self)

    def restore(self):
        self.deiconify()
        self.lift()
        self.text.focus_set()
        self.manager.note_expanded(self)

    # -- 자동 저장 ---------------------------------------------------------
    def _on_modified(self, _event=None):
        if self.text.edit_modified():
            self.text.edit_modified(False)
            if self._save_job is not None:
                self.after_cancel(self._save_job)
            self._save_job = self.after(300, self.save_now)

    def save_now(self):
        if self._save_job is not None:
            self.after_cancel(self._save_job)
            self._save_job = None
        self.note["text"] = self.text.get("1.0", "end-1c")
        self.note["title"] = self.title_entry.get().strip()
        self.manager.store.update(self.note["id"], text=self.note["text"],
                                  title=self.note["title"])

    def _save_title(self):
        self.note["title"] = self.title_entry.get().strip()
        self.manager.store.update(self.note["id"], title=self.note["title"])

    def display_title(self):
        """제목이 없으면 첫 줄을 제목으로 쓴다."""
        t = (self.note.get("title") or "").strip()
        if t:
            return t
        first = (self.note.get("text") or "").strip().splitlines()
        return first[0][:12] if first else "제목 없는 메모"

    # -- 닫기 / 삭제 (✕ 는 실수 방지를 위해 선택지를 물어봄) ----------------
    def close(self):
        """✕ — 내용이 있으면 안전 선택 대화상자를 띄운다."""
        self.save_now()
        if not self.text.get("1.0", "end-1c").strip():
            # 빈 메모: 잃을 내용이 없으므로 바로 정리
            self.manager.delete_note(self)
            return
        self._ask_close()

    def _ask_close(self):
        """삭제 경고 — '닫기만(안전)' vs '완전 삭제'를 명시적으로 선택."""
        dlg = tk.Toplevel(self)
        dlg.title("메모 닫기")
        dlg.wm_attributes("-topmost", True)
        dlg.configure(bg="#fffbe0")
        dlg.geometry("380x190")
        dlg.resizable(False, False)
        tk.Label(dlg, text="⚠ 이 메모를 어떻게 할까요?",
                 font=("Malgun Gothic", 11, "bold"), bg="#fffbe0", fg=NOTE_TEXT
                 ).pack(pady=(18, 8))
        tk.Label(dlg, text="닫기만 하기 — 내용은 저장되어 있어요 (안전)\n"
                           "완전 삭제 — 메모가 사라져요 (되돌릴 수 없음)",
                 font=("Malgun Gothic", 9), bg="#fffbe0", fg=NOTE_MUTE,
                 justify="left").pack()
        btns = tk.Frame(dlg, bg="#fffbe0")
        btns.pack(pady=14)
        safe = tk.Button(btns, text="닫기만 하기 (권장)", width=16,
                         command=lambda: (dlg.destroy(), self.manager.close_note(self)),
                         font=("Malgun Gothic", 10))
        safe.pack(side="left", padx=6)
        tk.Button(btns, text="완전 삭제", width=12, fg="#b03a3a",
                  command=lambda: (dlg.destroy(), self.manager.delete_note(self)),
                  font=("Malgun Gothic", 10)).pack(side="left", padx=6)
        dlg.bind("<Escape>", lambda e: dlg.destroy())
        dlg.protocol("WM_DELETE_WINDOW", dlg.destroy)
        dlg.grab_set()
        safe.focus_set()

    def delete_permanently(self):
        """확인 후 이 메모를 완전히 삭제."""
        if messagebox.askyesno("메모 삭제", "이 메모를 완전히 지울까요?\n(되돌릴 수 없어요)"):
            self.manager.delete_note(self)

    # -- 편집 단축키 -------------------------------------------------------
    def _undo(self, _e=None):
        try:
            self.text.edit_undo()
        except tk.TclError:
            pass
        return "break"

    def _redo(self, _e=None):
        try:
            self.text.edit_redo()
        except tk.TclError:
            pass
        return "break"

    def _select_all(self, _e=None):
        self.text.tag_add("sel", "1.0", "end-1c")
        return "break"

    def _copy(self, _e=None):
        try:
            sel = self.text.get("sel.first", "sel.last")
            self.clipboard_clear()
            self.clipboard_append(sel)
        except tk.TclError:
            pass
        return "break"

    def _cut(self, _e=None):
        try:
            sel = self.text.get("sel.first", "sel.last")
            self.clipboard_clear()
            self.clipboard_append(sel)
            self.text.delete("sel.first", "sel.last")
        except tk.TclError:
            pass
        return "break"

    def _paste(self, _e=None):
        try:
            data = self.clipboard_get()
        except tk.TclError:
            data = ""
        if data:
            try:
                self.text.delete("sel.first", "sel.last")
            except tk.TclError:
                pass
            self.text.insert("insert", data)
        return "break"


# ---------------------------------------------------------------------------
# 메모 관리자
# ---------------------------------------------------------------------------

class NoteManager:
    def __init__(self, root, store_path):
        self.root = root
        self.store = NotesStore(store_path)
        self.windows = []
        self.layer = "top"
        self.collapsed = []      # 접혀 있는 메모들 (공유 동그라미로 모임)
        self._circle = None
        self.timer_state = None  # Widget이 연결: 타이머 접힘 여부
        self.show_timer = None   # Widget이 연결: 타이머 복원

    def apply_layer(self, layer):
        self.layer = layer
        top = layer != "bottom"
        for win in self.windows:
            try:
                win.wm_attributes("-topmost", top)
            except tk.TclError:
                pass

    def restore(self):
        """저장된 메모를 모두 다시 띄운다."""
        for note in list(self.store.notes):
            self._open(note)

    def new_note(self):
        """새 포스트잇을 만든다."""
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        n = len(self.windows)
        note = {
            "id": uuid.uuid4().hex[:12],
            "title": "",
            "text": "",
            "x": (sw - NOTE_W) // 2 + (n % 5) * 28,
            "y": (sh - NOTE_H) // 2 + (n % 5) * 28,
            "w": NOTE_W,
            "h": NOTE_H,
        }
        self.store.add(note)
        return self._open(note)

    def open_closed(self):
        """닫아 둔 메모를 다시 띄운다."""
        open_ids = {w.note.get("id") for w in self.windows}
        for note in list(self.store.notes):
            if note.get("id") not in open_ids:
                self._open(note)

    def _open(self, note):
        win = StickyNote(self, note)
        self.windows.append(win)
        return win

    # -- 접기 / 펼치기 (메모 공유 동그라미) --------------------------------
    def note_collapsed(self, win):
        if win not in self.collapsed:
            self.collapsed.append(win)
        self._sync_circle()

    def note_expanded(self, win):
        if win in self.collapsed:
            self.collapsed.remove(win)
        self._sync_circle()

    def expand_all(self):
        """접힌 메모를 전부 펼친다."""
        for win in list(self.collapsed):
            win.restore()

    def _sync_circle(self):
        if self.collapsed:
            if self._circle is None:
                self._circle = CollapseCircle(self.root, "memo", self._circle_menu,
                                              badge=len(self.collapsed))
                self._circle.wm_attributes("-topmost", self.layer != "bottom")
            else:
                self._circle.set_badge(len(self.collapsed))
        elif self._circle is not None:
            self._circle.destroy()
            self._circle = None

    def _circle_menu(self):
        """동그라미 클릭 -> 모두 펼치기 + 제목별로 원하는 메모만 펼치기."""
        if self._circle is None:
            return
        m = tk.Menu(self.root, tearoff=0, bg="#fffbe0", fg=NOTE_TEXT,
                    activebackground=NOTE_BORDER, bd=0, font=("Segoe UI", 10))
        # 타이머가 접혀 있으면 여기서도 다시 켤 수 있게 (찾기 쉬우라고)
        if getattr(self, "timer_state", None) and self.timer_state():
            m.add_command(label="⏰ 타이머 보이기", command=self.show_timer)
            m.add_separator()
        m.add_command(label=f"모두 펼치기 ({len(self.collapsed)}개)",
                      command=self.expand_all)
        m.add_separator()
        for win in list(self.collapsed):
            m.add_command(label="· " + win.display_title(), command=win.restore)
        x = max(8, self._circle.winfo_rootx() - 210)
        y = max(8, self._circle.winfo_rooty() - (len(self.collapsed) + 2) * 26 - 8)
        m.tk_popup(x, y)

    def close_note(self, win):
        """창만 닫는다 — 내용은 저장되어 유지됨."""
        if win in self.collapsed:
            self.collapsed.remove(win)
        if win in self.windows:
            self.windows.remove(win)
        win.destroy()
        self._sync_circle()

    def delete_note(self, win):
        """메모를 완전 삭제한다 (되돌릴 수 없음)."""
        self.store.remove(win.note.get("id"))
        if win in self.collapsed:
            self.collapsed.remove(win)
        if win in self.windows:
            self.windows.remove(win)
        win.destroy()
        self._sync_circle()
