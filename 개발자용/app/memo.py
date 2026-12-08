# -*- coding: utf-8 -*-
"""포스트잇 메모 위젯.

- 타이핑하면 자동 저장 (사용자가 지우지 않는 한 계속 유지)
- ✕ 는 창만 닫음 (내용 유지). 내용을 완전히 지웠을 때만 메모가 삭제됨
- "이 메모 완전히 지우기"는 확인 후에만 삭제 (실수 방지)
- 크기 조절:창 가장자리 아무 곳이나 잡아끌기 (상하좌우 + 네 모서리 모두)
- 고정(📌): 상단바 📌 — 고정하면 항상 위, 해제하면 항상 아래 (메모마다 따로)
- 저장 강화: 1초마다 전체 자동 저장 + 원자적 저장 + 백업 — 컴퓨터를 껐다 켜도 그대로
- 축소: 상단바 더블클릭 또는 ○ 버튼 → 구석의 동그라미, 클릭하면 복원
- Ctrl+Z(실행 취소) / Ctrl+Y(다시 실행) / Ctrl+C·X·V / Ctrl+A 지원
- 구분선/스크롤바: 상단바 아래 가는 구분선 + 본문 오른쪽 세로 스크롤바
  (스크롤이 필요할 때만 자동으로 나타나고, 아니면 숨김)
- 메모 색: 상단바 🎨 — 메모마다 색 변경 (팔레트 6색, 저장은 선택키 "color")
- 앱을 다시 실행하면 저장된 메모가 그대로 복원됨
"""
import json
import os
def _cp(src, dst):
    """shutil 대용 — bz2/lzma 를 끌어오지 않아 용량 2MB 절약 (선서 1)"""
    with open(src, "rb") as f:
        d = f.read()
    with open(dst, "wb") as f:
        f.write(d)

import time
import tkinter as tk
import tkinter.font as tkfont
import dialogs as messagebox   # [v2.12.20] 메모 위에 뜨는 확인 창
import uuid

from collapse import CollapseCircle
from resize import EDGE, Resizer, add_note_strips, clamp_to_screen

NOTE_BG = "#fdf3a0"        # 포스트잇 노랑
NOTE_BORDER = "#d9c862"
NOTE_TEXT = "#3a3426"
NOTE_MUTE = "#93824d"
NOTE_SEL = "#e8d98a"       # 선택 영역 (하얀색 방지)
NOTE_W, NOTE_H = 320, 280
MIN_W, MIN_H = 200, 150
HIST_MAX = 200          # [v2.12.19] 되돌리기 최대 단계
HIST_GAP = 1.0          # 이 시간(초) 넘게 쉬면 입력을 새 되돌리기 단계로 나눈다
HIST_BURST = 5.0        # 쉬지 않고 계속 쳐도 이 시간마다 단계를 나눈다


def _undoable(fn):
    """[v2.12.19] 서식·체크 작업을 되돌리기 한 단계로 기록한다.
    Tk Text 의 기본 undo 는 글자 입력/삭제만 기억하고 태그(굵게·크기·색·형광펜)는
    기억하지 못해, 형광펜 뒤 Ctrl+Z 를 누르면 형광펜은 남고 마지막 글자가 지워졌다
    (사용자 실측). 그래서 메모 상태(글자+서식 범위+체크 모드)를 통째로 스냅숏한다."""
    def w(self, *a, **k):
        if getattr(self, "_hist_busy", False) or not hasattr(self, "_hist_cur"):
            return fn(self, *a, **k)
        self._hist_sync()
        before = self._hist_cur
        self._hist_busy = True
        try:
            return fn(self, *a, **k)
        finally:
            self._hist_busy = False
            self._hist_commit(before)
    w.__name__ = fn.__name__
    w.__doc__ = fn.__doc__
    return w
FONT = ("Malgun Gothic", 11)
CHK_FONT = ("Segoe UI Symbol", 12)   # 체크박스 ☐/☑ 글꼴

# 메모 색 팔레트 — (배경, 테두리), 첫 항목이 기본값 (기존 노랑 유지)
NOTE_PALETTE = (
    ("#fdf3a0", "#d9c862"),   # 노랑 (기본)
    ("#ffd1dc", "#e8a9bd"),   # 핑크
    ("#cfe8ff", "#a8c8e8"),   # 하늘
    ("#c9f0dc", "#9ed3b4"),   # 민트
    ("#ffe0b8", "#e0b884"),   # 주황
    ("#e3d4ff", "#bfa6e8"),   # 보라
)
SB_W = 10                   # 스크롤바 폭 (얇게)


# -- 색 보조 (팔레트 파생색 만들기) ----------------------------------------

def _rgb(color):
    c = color.lstrip("#")
    return tuple(int(c[i:i + 2], 16) for i in (0, 2, 4))


def _hex_of(rgb):
    return "#{:02x}{:02x}{:02x}".format(*(max(0, min(255, int(v))) for v in rgb))


def _mix(c1, c2, t):
    """두 색을 비율 t 로 섞는다 (t=0 → c1, t=1 → c2)."""
    a, b = _rgb(c1), _rgb(c2)
    return _hex_of(a[i] + (b[i] - a[i]) * t for i in range(3))


def _shade(c, f):
    """색을 f 배로 밝게/어둡게 한다 (f<1 어둡게, f>1 밝게)."""
    return _hex_of(v * f for v in _rgb(c))


def _popup_xy(win, anchor, pw, ph, sw, sh):
    """[v2.12.21] 작은 팝업을 anchor(버튼) 바로 아래 왼쪽 맞춤으로 — 아래가 모자라면 위로.
    win(메모)이 있는 모니터의 작업 영역 안으로 넣는다. (x, y, 성공여부)"""
    try:
        from resize import work_area, clamp_in
        ax, ay = anchor.winfo_rootx(), anchor.winfo_rooty()
        ah = anchor.winfo_height()
        l, t, r, b = work_area(win.winfo_rootx() + win.winfo_width() // 2,
                               win.winfo_rooty() + 10, sw, sh)
        x, y = ax - 4, ay + ah + 4
        if y + ph > b - 4:
            y = ay - ph - 4
        x, y = clamp_in(x, y, pw, ph, (l + 4, t + 4, r - 4, b - 4))
        return x, y, True
    except Exception:
        return 0, 0, False


def _palette_of(color):
    """저장된 색으로 팔레트 항목(배경, 테두리)을 찾는다 — 못 찾으면 기본 노랑."""
    for item in NOTE_PALETTE:
        if item[0] == color:
            return item
    return NOTE_PALETTE[0]


def _round_rect(canvas, x1, y1, x2, y2, r, **kw):
    """Canvas 에 둥근 사각형을 그린다 (다각형 + smooth)."""
    pts = (x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r,
           x2, y2 - r, x2, y2, x2 - r, y2, x1 + r, y2,
           x1, y2, x1, y2 - r, x1, y1 + r, x1, y1)
    return canvas.create_polygon(pts, smooth=True, **kw)


# ---------------------------------------------------------------------------
# 메모 저장소 (notes.json)
# ---------------------------------------------------------------------------

class NotesStore:
    def __init__(self, path):
        self.path = path
        self.notes = []
        self._load()

    def _load(self):
        data = None
        for path in (self.path, self.path + ".bak"):
            try:
                with open(path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                break
            except FileNotFoundError:
                continue
            except Exception:
                # [v2.12] 읽을 수 없는(깨진) 파일은 지우지 말고 옆에 보관한다 —
                # 예전엔 빈 상태로 시작한 뒤 다음 저장이 덮어써 메모가 영영 사라질 수 있었다
                try:
                    import time as _t
                    _cp(path, path + ".broken-" + _t.strftime("%Y%m%d-%H%M%S"))
                except Exception:
                    pass
                continue
        self.notes = [n for n in (data or {}).get("notes", [])
                      if isinstance(n, dict) and n.get("id")]
        # 불러오기에 성공하면 백업본을 남겨 둔다 (파일 손상에 대비)
        if data is not None:
            try:
                os.makedirs(os.path.dirname(self.path), exist_ok=True)
                with open(self.path + ".bak", "w", encoding="utf-8") as f:
                    json.dump(data, f, ensure_ascii=False, indent=2)
            except Exception:
                pass

    def save(self):
        """원자적 저장 — 저장 도중 전원이 나가도 파일이 깨지지 않는다.
        같은 내용을 .bak 에도 남겨 둬서 파일이 깨져도 복구할 수 있다."""
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            payload = json.dumps({"notes": self.notes}, ensure_ascii=False, indent=2)
            for target in (self.path, self.path + ".bak"):
                tmp = target + ".tmp"
                with open(tmp, "w", encoding="utf-8") as f:
                    f.write(payload)
                    f.flush()
                    os.fsync(f.fileno())
                os.replace(tmp, target)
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
        self._palette_win = None      # 색 팔레트 팝업 (한 번에 하나만)
        self._btns = []               # 상단바 오른쪽 버튼들 (색 변경 시 다시 칠함)
        # 메모 색 — store 의 선택 키 "color" (없으면 기본 노랑, 하위 호환)
        self.bg, self.border = _palette_of(note.get("color"))
        entry_bg = self.bg   # 흰 상자 방지 — 메모 배경(고유 색)과 동일

        self.overrideredirect(True)
        # ※ 투명 처리(transparentcolor)를 쓰지 않는다 — 한글 IME 입력이
        #    흰 상자로 뜨거나 어긋나는 버그의 원인임
        self.configure(bg=self.bg, highlightthickness=1,
                       highlightbackground=self.border)

        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        w = max(MIN_W, min(int(note.get("w", NOTE_W)), sw))
        h = max(MIN_H, min(int(note.get("h", NOTE_H)), sh))
        x, y = clamp_to_screen(int(note.get("x", (sw - w) // 2)),
                               int(note.get("y", (sh - h) // 2)), w, h, sw, sh)
        self.geometry(f"{w}x{h}+{x}+{y}")

        # 상단바 (드래그 이동 · 더블클릭 축소 · 제목 입력 · 버튼들)
        # — 빈 배경 = 끌어서 이동 / 칸(테두리) = 제목 입력 임을 구분되게 표시
        self.header = tk.Frame(self, bg=self.bg, cursor="fleur")
        self.header.pack(fill="x", padx=8, pady=(6, 2))
        self.pin_lbl = tk.Label(self.header, text="📌", bg=self.bg,
                                font=("Segoe UI", 13), cursor="hand2")
        self.pin_lbl.pack(side="left")
        # 🎨 메모 색 팔레트 (메모마다 따로 바꿈)
        self.color_lbl = tk.Label(self.header, text="🎨", bg=self.bg,
                                  font=("Segoe UI", 13), cursor="hand2")
        self.color_lbl.pack(side="left")
        self.color_lbl.bind("<Button-1>", self._open_palette)
        self.color_lbl.bind("<Enter>", lambda e: self.color_lbl.config(fg=NOTE_TEXT))
        self.color_lbl.bind("<Leave>", lambda e: self.color_lbl.config(fg=NOTE_MUTE))
        self.title_entry = tk.Entry(self.header, font=("Malgun Gothic", 9, "bold"),
                                    bg=entry_bg, fg=NOTE_TEXT, insertbackground=NOTE_TEXT,
                                    relief="flat", bd=0, width=14, cursor="xterm",
                                    highlightthickness=1, highlightbackground=self.border,
                                    highlightcolor=_shade(self.border, 0.8))
        self.title_entry.pack(side="left", padx=(4, 0))
        self.title_entry.insert(0, note.get("title", ""))
        self.title_entry.bind("<KeyRelease>", lambda e: self._save_title())
        self.title_entry.bind("<FocusOut>", lambda e: self._save_title())
        self.title_entry.bind("<Return>", lambda e: self.text.focus_set())
        self._btn(self.header, "✕", self.close)
        self._btn(self.header, "○", self.toggle_collapse)
        self._btn(self.header, "＋", lambda: self.manager.new_note(near=self))

        # 구분선: 상단바와 본문 사이 가는 선 (노트 테두리색, 색 변경 시 따라감)
        self.divider = tk.Frame(self, bg=self.border, height=1)
        self.divider.pack(fill="x", padx=8)

        # 메모 본문 + 세로 스크롤바
        # — 스크롤바는 가장자리 크기 조절 스트립(가로 폭 resize.EDGE, 불투명
        #   배경색)이 덮지 않도록 EDGE + 2 px 안쪽에 둔다 (잘려 보이는 문제 방지)
        self.body = tk.Frame(self, bg=self.bg)
        self.body.pack(fill="both", expand=True,
                       padx=(8, EDGE + 2), pady=(2, EDGE + 2))
        self.text = tk.Text(self.body, wrap="char", font=FONT, height=3,   # [v2.12.7] 글자 단위 줄바꿈 (띄어쓰기 없는 긴 글이 통째로 넘어가지 않게 — 사용자 요청)
                            bg=self.bg, fg=NOTE_TEXT, insertbackground=NOTE_TEXT,
                            selectbackground=_shade(self.bg, 0.88), selectforeground=NOTE_TEXT,
                            relief="flat", bd=0, highlightthickness=0,
                            padx=12, pady=8, undo=False)   # [v2.12.19] 되돌리기는 _hist_* 가 직접 (서식 포함)
        self.scrollbar = tk.Scrollbar(self.body, orient="vertical", bd=0,
                                      relief="flat", highlightthickness=0,
                                      command=self.text.yview)
        # 스크롤바를 먼저 pack 해야 한다 — 확장하는 Text 를 먼저 pack 하면
        # pack 공간 계산에서 스크롤바가 0px 로 밀려 표시되지 않는다
        self.scrollbar.pack(side="right", fill="y")
        self.text.pack(side="left", fill="both", expand=True, padx=(0, 2))
        # 마우스 휠 스크롤도 yview 를 거치므로 스크롤바와 자동 동기화됨
        self.text.configure(yscrollcommand=self.scrollbar.set)
        self._style_scrollbar()
        self.text.insert("1.0", note.get("text", ""))
        self.text.edit_modified(False)
        # 스크롤바 자동 표시/숨김 — 이벤트 시점에만 판정 (주기 타이머 없음)
        self._sb_shown = True
        self.text.bind("<Configure>", lambda e: self._update_scrollbar())
        self.text.bind("<KeyRelease>", lambda e: self._update_scrollbar())
        self.after_idle(self._update_scrollbar)

        # 한글 조합 미리보기: 흰 상자 대신 메모 색상으로 표시
        import ime_fix
        self._ime_text = ime_fix.install(self.text, NOTE_BG, NOTE_TEXT, FONT)
        self._ime_title = ime_fix.install(self.title_entry, entry_bg, NOTE_TEXT,
                                          ("Malgun Gothic", 9, "bold"))

        # 하단 서식 바 — 구글 Keep식: 선택한 글자에만 굵게·크기 적용
        # before=self.body 로 본문보다 먼저 배치 — 창이 아무리 짧아도 항상 보인다 (사용자 요청)
        self.check_mode = bool(note.get("check", False))
        self.fmt = tk.Frame(self, bg=self.bg, pady=0, highlightthickness=0, bd=0)
        # [v2.12 디자인] 아래 가장자리 크기 조절 띠(EDGE)에 서식 바 글자 아랫부분이
        # 가려 잘려 보였다 — 띠 높이만큼 띄운다. (본문 아래 여백은 서식 바가 대신함)
        self.fmt.pack(side="bottom", fill="x", padx=(EDGE, EDGE + 2), pady=(0, EDGE),
                      before=self.body)
        self.body.pack_configure(pady=(2, 2))
        # [v2.12.19] 되돌리기 ↶ / 다시 실행 ↷ — 서식 바 오른쪽 끝 (편집 도구끼리 한 줄에,
        # 오른쪽 아래 ◢ 손잡이와 겹치지 않게 띄움). 먼저 pack 해 창이 좁아도 남는다.
        self.redo_btn = self._hist_btn("↷", self._redo, padx=(0, 8))
        self.undo_btn = self._hist_btn("↶", self._undo, padx=(0, 0))
        self._fmt_btn("B", self._toggle_bold)
        self._fmt_btn("A−", lambda: self._bump_size(-1))
        self._fmt_btn("A+", lambda: self._bump_size(1))
        # 체크박스 = 진짜 체크박스 모양 (사용자 요청)
        self.check_var = tk.BooleanVar(value=self.check_mode)
        self.chk_btn = tk.Checkbutton(
            self.fmt, text="체크박스", variable=self.check_var,
            command=self._on_checkbtn, bg=self.bg, fg=NOTE_TEXT,
            activebackground=self.bg, activeforeground=NOTE_TEXT,
            selectcolor=self.bg, highlightthickness=0, bd=0, relief="flat",
            font=("Malgun Gothic", 9), cursor="hand2", anchor="w", pady=0)
        self.chk_btn.pack(side="left", padx=(4, 0))
        # 글씨 색 / 형광펜 (사용자 요청)
        self._fmt_btn("글색", self._pick_color)
        self._fmt_btn("형광펜", self._pick_hl)
        self._init_fmt_tags()
        self._apply_spans(note)
        self._install_fmt_inherit()
        self._sync_check_styles()
        self._hist_reset()
        self.text.bind("<Button-1>", self._on_text_click, add="+")
        self.text.bind("<Return>", self._on_text_return, add="+")

        # 크기 조절: 가장자리 어디든 잡아끌기 (상하좌우 + 모서리)
        self.grip = tk.Label(self, text="◢", bg=self.bg, fg=NOTE_MUTE,
                             font=("Segoe UI", 8), cursor="size_nw_se")
        self.grip.place(relx=1.0, rely=1.0, anchor="se")
        # ◢ 손잡이가 SE 스트립을 덮으므로, 여기서 크기 조절을 시작해야 한다
        # (이 바인딩이 없어 우하단 대각선만 안 됐던 것 — Resizer의
        #  bind_all이 이동/종료를 전역 처리하므로 시작만 연결하면 됨)
        self.grip.bind("<Button-1>",
                       lambda e: self._resizer.start("se", e))
        self._resizer = Resizer(self, on_end=self._resize_end,
                                min_w=MIN_W, min_h=MIN_H,
                                max_w=max(900, sw), max_h=max(800, sh),
                                keep_ratio=False)   # 메모는 자유 크기 (위젯 창은 keep_ratio=True 사용 예정)
        self._strips = add_note_strips(self, self._resizer, self.bg)
        self.grip.lift()

        # 고정(📌) 상태
        self._pin_moved = False
        self.apply_pin()

        # 자동 저장
        self.text.bind("<<Modified>>", self._on_modified)
        self.bind("<FocusOut>", lambda e: self.save_now())

        # 편집 단축키 (Ctrl+Z / Y / C / X / V / A)
        # [v2.12.19] Caps Lock 이 켜져도 되게 대/소문자 모두, Ctrl+Shift+Z = 다시 실행
        self.text.bind("<Control-z>", self._undo)
        self.text.bind("<Control-Z>",      # Caps Lock: Shift 없으면 되돌리기
                       lambda e: self._redo() if (e.state & 1) else self._undo())
        self.text.bind("<Control-Shift-Z>", self._redo)
        self.text.bind("<Control-Shift-z>", self._redo)
        self.text.bind("<Control-y>", self._redo)
        self.text.bind("<Control-Y>", self._redo)
        self.text.bind("<Control-a>", self._select_all)
        self.text.bind("<Control-b>", lambda e: (self._toggle_bold(), "break")[1])
        self.text.bind("<Control-c>", self._copy_stripped)
        self.text.bind("<Control-x>", self._cut_stripped)
        self.text.bind("<Control-v>", self._paste_stripped)

        # 상단바: 드래그 이동 / 더블클릭 축소 / 우클릭 메뉴
        for item in (self.header,):
            item.bind("<Button-1>", self._drag_start)
            item.bind("<B1-Motion>", self._drag_move)
            item.bind("<ButtonRelease-1>", self._drag_end)
            item.bind("<Double-Button-1>", lambda e: self.toggle_collapse())
            item.bind("<Button-3>", self._menu)
        # 📌: 클릭 = 고정/해제, 끌기 = 이동, 더블클릭 = 축소
        self.pin_lbl.bind("<Button-1>", self._pin_press)
        self.pin_lbl.bind("<B1-Motion>", self._drag_move)
        self.pin_lbl.bind("<ButtonRelease-1>", self._pin_release)
        self.pin_lbl.bind("<Double-Button-1>", lambda e: self.toggle_collapse())
        self.pin_lbl.bind("<Button-3>", self._menu)

        self.after(50, self.text.focus_set)

    # -- 버튼 --------------------------------------------------------------
    def _btn(self, parent, label, cmd):
        lbl = tk.Label(parent, text=label, bg=self.bg, fg=NOTE_MUTE,
                       font=("Segoe UI", 11), cursor="hand2", padx=6)
        lbl.pack(side="right")
        self._btns.append(lbl)
        lbl.bind("<Button-1>", lambda e: cmd())
        lbl.bind("<Enter>", lambda e: lbl.config(fg=NOTE_TEXT))
        lbl.bind("<Leave>", lambda e: lbl.config(fg=NOTE_MUTE))

    # -- 서식: 굵게 · 크기 · 체크박스 (구글 Keep식) ------------------------
    def _fmt_btn(self, label, cmd):
        lbl = tk.Label(self.fmt, text=label, bg=self.bg, fg=NOTE_MUTE,
                       font=("Segoe UI", 9, "bold"), cursor="hand2", padx=5, pady=0)
        lbl.pack(side="left")
        lbl.bind("<Button-1>", lambda e: cmd())
        lbl.bind("<Enter>", lambda e: lbl.config(fg=NOTE_TEXT))
        lbl.bind("<Leave>", lambda e: lbl.config(
            fg=NOTE_TEXT if (label == "☑" and self.check_mode) else NOTE_MUTE))
        return lbl

    # -- 서식: 선택한 글자에만 굵게·크기 (사용자 요청: 전체가 아니라 부분 적용) --
    _SIZES = (9, 11, 13, 16)   # 작게 / 보통 / 크게 / 아주 크게

    def _ensure_tag(self, tag):
        """c_색 = 글씨 색, h_색 = 형광펜(배경) 태그 — 만들 때 속성 부여."""
        if tag.startswith("c_"):
            self.text.tag_configure(tag, foreground=tag[2:])
        elif tag.startswith("h_"):
            self.text.tag_configure(tag, background=tag[2:])
        self.text.tag_raise(tag)
        # [v2.12.6] 선택(드래그) 표시는 항상 맨 위 — 예전엔 형광펜 색이 덮어 선택이 안 보였다
        self.text.tag_raise("sel")

    @_undoable
    def _set_color(self, a, b, hexcol):
        for t in list(self.text.tag_names()):
            if t.startswith("c_"):
                self.text.tag_remove(t, a, b)
        if hexcol:
            tag = "c_" + hexcol
            self._ensure_tag(tag)
            self.text.tag_add(tag, a, b)
        self.text.edit_modified(True)

    @_undoable
    def _set_hl(self, a, b, hexcol):
        for t in list(self.text.tag_names()):
            if t.startswith("h_"):
                self.text.tag_remove(t, a, b)
        if hexcol:
            tag = "h_" + hexcol
            self._ensure_tag(tag)
            self.text.tag_add(tag, a, b)
        self.text.edit_modified(True)

    # [v2.12.7] 색 견본판 — Word·한글처럼 버튼을 누르면 바로 고를 수 있는 기본 색.
    # (Windows 색 대화상자의 '사용자 지정 색' 16칸은 Tk 가 붉은 계열로 채워 바꿀 수 없어,
    #  견본판을 먼저 보여주고 '다른 색…' 으로만 대화상자를 연다 — 사용자 요청)
    TEXT_COLORS = (
        ("#000000", "검정"), ("#e53935", "빨강"), ("#fb8c00", "주황"), ("#c79100", "겨자"),
        ("#43a047", "초록"), ("#00acc1", "청록"), ("#1e88e5", "파랑"), ("#3949ab", "남색"),
        ("#8e24aa", "보라"), ("#d81b60", "분홍"),
        ("#595959", "진회색"), ("#b71c1c", "진빨강"), ("#e65100", "진주황"), ("#795548", "갈색"),
        ("#1b5e20", "진초록"), ("#006064", "진청록"), ("#0d47a1", "진파랑"), ("#1a237e", "진남색"),
        ("#4a148c", "진보라"), ("#880e4f", "진분홍"),
    )
    HL_COLORS = (
        ("#fff176", "노랑"), ("#c5e1a5", "연두"), ("#a5d6a7", "초록"), ("#b3e5fc", "하늘"),
        ("#90caf9", "파랑"), ("#d1c4e9", "연보라"), ("#ce93d8", "보라"), ("#f8bbd0", "분홍"),
        ("#ffab91", "살구"), ("#ffcc80", "주황"),
        ("#ffff00", "형광 노랑"), ("#76ff03", "형광 연두"), ("#00e5ff", "형광 하늘"),
        ("#ff80ab", "형광 분홍"), ("#ff9100", "형광 주황"), ("#ea80fc", "형광 보라"),
        ("#eeeeee", "연회색"), ("#bdbdbd", "회색"), ("#ef9a9a", "연빨강"), ("#80cbc4", "민트"),
    )

    def _pick_color(self):
        a, b = self._fmt_range()
        self._color_popup("글씨 색", self.TEXT_COLORS,
                          lambda col: self._set_color(a, b, col), clear=None)

    def _pick_hl(self):
        a, b = self._fmt_range()
        self._color_popup("형광펜", self.HL_COLORS,
                          lambda col: self._set_hl(a, b, col),
                          clear=lambda: self._set_hl(a, b, None))

    def _color_popup(self, title, colors, on_pick, clear=None):
        """서식 바 위에 뜨는 색 견본판 (10×2) + '다른 색…' (+ 형광펜은 '지우기')."""
        old = getattr(self, "_cpop", None)
        if old is not None and old.winfo_exists():
            old.destroy()
        pop = tk.Toplevel(self)
        self._cpop = pop
        pop.overrideredirect(True)
        try:
            pop.attributes("-topmost", True)
        except tk.TclError:
            pass
        frame = tk.Frame(pop, bg="#ffffff", highlightbackground="#c8c8c8",
                         highlightthickness=1, padx=8, pady=6)
        frame.pack()
        tk.Label(frame, text=title, bg="#ffffff", fg="#5a5f6e",
                 font=("Malgun Gothic", 9, "bold")).grid(row=0, column=0, columnspan=10,
                                                          sticky="w", pady=(0, 4))

        def choose(col):
            pop.destroy()
            on_pick(col)

        for i, (col, name) in enumerate(colors):
            sw = tk.Frame(frame, bg=col, width=20, height=20, cursor="hand2",
                          highlightbackground="#d0d0d0", highlightthickness=1)
            sw.grid(row=1 + i // 10, column=i % 10, padx=2, pady=2)
            sw.bind("<Button-1>", lambda e, c=col: choose(c))
            sw.bind("<Enter>", lambda e, w=sw: w.config(highlightbackground="#333333"))
            sw.bind("<Leave>", lambda e, w=sw: w.config(highlightbackground="#d0d0d0"))
        bar = tk.Frame(frame, bg="#ffffff")
        bar.grid(row=3, column=0, columnspan=10, sticky="we", pady=(6, 0))

        def more():
            pop.destroy()
            from tkinter import colorchooser
            _rgb, hexcol = colorchooser.askcolor(parent=self, title=title + " — 다른 색")
            if hexcol:
                on_pick(str(hexcol))

        def link(text, cmd, side):
            l = tk.Label(bar, text=text, bg="#ffffff", fg="#1e66d0", cursor="hand2",
                         font=("Malgun Gothic", 9))
            l.pack(side=side)
            l.bind("<Button-1>", lambda e: cmd())
        link("다른 색…", more, "left")
        if clear is not None:
            link("형광펜 지우기", lambda: (pop.destroy(), clear()), "right")
        # 서식 바 바로 위에 (화면 밖이면 안쪽으로)
        pop.update_idletasks()
        pw, ph = pop.winfo_reqwidth(), pop.winfo_reqheight()
        x = self.fmt.winfo_rootx()
        y = self.fmt.winfo_rooty() - ph - 4
        try:
            x, y = clamp_to_screen(x, y, pw, ph, self.winfo_screenwidth(),
                                   self.winfo_screenheight())
        except Exception:
            pass
        pop.geometry(f"+{x}+{y}")
        pop.bind("<Escape>", lambda e: pop.destroy())
        def _maybe_close():
            # 견본판 밖(메모 본문·다른 창)으로 포커스가 가면 닫는다
            if not pop.winfo_exists():
                return
            try:
                f = pop.focus_get()
            except Exception:
                f = None
            if f is None or not str(f).startswith(str(pop)):
                pop.destroy()
        pop.bind("<FocusOut>", lambda e: pop.after(150, _maybe_close))
        pop.focus_force()

    _FMT_PROXY_TCL = r"""
namespace eval ::sstw_fmt {}
proc ::sstw_fmt::proxy {orig args} {
    if {[lindex $args 0] eq "insert" && [llength $args] >= 3 && [llength $args] <= 4} {
        set s [lindex $args 2]
        if {![regexp {[\u2610\u2611]} $s]} {
            set idx [$orig index [lindex $args 1]]
            set src $idx
            if {[$orig compare $idx > 1.0]} { set src [$orig index "$idx -1c"] }
            if {"chkbox" in [$orig tag names $src]} { set src $idx }
            set inh {}
            foreach t [$orig tag names $src] {
                if {[string match {[fch]_*} $t]} { lappend inh $t }
            }
            if {[llength $inh]} {
                if {[llength $args] == 3} { return [$orig insert $idx $s $inh] }
                return [$orig insert $idx $s [concat [lindex $args 3] $inh]]
            }
        }
    }
    return [uplevel 1 [list $orig {*}$args]]
}
"""

    def _install_fmt_inherit(self):
        """[v2.12.18] 새로 입력한 글자가 앞 글자의 서식(크기·굵기·색·형광펜)을 이어받게 한다.
        Tk 텍스트는 서식 있는 줄 안에 입력해도 새 글자에 태그를 붙이지 않아, 9pt 줄에
        입력하면 새 글자(한글은 조합 중 글자부터)만 기본 11pt 로 커져 보였다 (사용자 실측).
        영문 입력·붙여넣기·한글 조합(ime_fix 의 Tcl insert) 모두 이 경로를 지난다.
        체크박스 기호(☐☑) 삽입은 그대로 둔다."""
        try:
            w = str(self.text)
            orig = w + "__sstw_orig"
            self.tk.eval(self._FMT_PROXY_TCL)
            self.tk.call("rename", w, orig)
            self.tk.eval("proc %s {args} {::sstw_fmt::proxy %s {*}$args}" % (w, orig))
            self.text.bind("<Destroy>", lambda e, w=w: self._drop_fmt_proxy(w), add="+")
        except tk.TclError:
            pass

    def _drop_fmt_proxy(self, w):
        try:
            if self.tk.call("info", "procs", w):
                self.tk.call("rename", w, "")
        except tk.TclError:
            pass

    def _init_fmt_tags(self):
        """굵기×크기 조합 태그 8개 (f_굵기크기) — 글자마다 다른 서식 가능."""
        for w in ("n", "b"):
            for s in self._SIZES:
                self.text.tag_configure(
                    f"f_{w}{s}",
                    font=("Malgun Gothic", s,
                          "bold" if w == "b" else "normal"))

    def _fmt_range(self):
        """대상 범위 — 선택한 글자가 있으면 그것만, 없으면 커서 위치 한 글자."""
        try:
            if self.text.tag_ranges("sel"):
                return (str(self.text.index("sel.first")),
                        str(self.text.index("sel.last")))
        except Exception:
            pass
        return ("insert", "insert+1c")

    def _fmt_state_at(self, idx):
        """해당 위치의 현재 (굵기, 크기) — 없으면 기본(보통)."""
        for t in self.text.tag_names(idx):
            if t.startswith("f_"):
                try:
                    return t[2], int(t[3:])
                except Exception:
                    pass
        return "n", 11

    def _set_fmt(self, weight, size, a, b):
        for t in list(self.text.tag_names()):
            if t.startswith("f_"):
                self.text.tag_remove(t, a, b)
        self.text.tag_add(f"f_{weight}{size}", a, b)
        self.text.edit_modified(True)   # 자동 저장 트리거

    @_undoable
    def _toggle_bold(self):
        """선택한 글자만 굵게/해제 (전체 아님 — 사용자 요청)."""
        a, b = self._fmt_range()
        w, s = self._fmt_state_at(a)
        self._set_fmt("b" if w == "n" else "n", s, a, b)

    @_undoable
    def _bump_size(self, d):
        """선택한 글자의 크기만 단계 조절 (전체 아님).
        [버그 수정] 굵은 줄+안 굵은 줄을 같이 선택해 크기를 바꾸면 전부 굵어지던 문제 —
        글자별로 굵기는 그대로 두고 크기만 바꾼다."""
        a, b = self._fmt_range()
        sizes = list(self._SIZES)
        def _cnt(i1, i2):
            r = self.text.count(i1, i2, "chars")
            return int(r[0]) if isinstance(r, tuple) else int(r or 0)

        try:
            i0, n = _cnt("1.0", a), _cnt(a, b)
        except Exception:
            n = 0
        if n <= 0:
            return
        segs = []
        for k in range(n):
            idx = f"1.0+{i0 + k}c"
            w, sz = self._fmt_state_at(idx)
            i = min(range(len(sizes)), key=lambda x: abs(sizes[x] - sz))
            i = max(0, min(len(sizes) - 1, i + d))
            key = (w, sizes[i])
            if segs and segs[-1][0] == key:
                segs[-1][2] = idx + "+1c"
            else:
                segs.append([key, idx, idx + "+1c"])
        for (w, sz), sa, sb in segs:
            self._set_fmt(w, sz, sa, sb)
        self.text.edit_modified(True)

    def _apply_spans(self, note):
        """저장된 서식(글자 범위별) 복원 + 옛 전체 서식 하위 호환."""
        spans = note.get("spans") or []
        for span in spans:
            try:
                s, e, tag = int(span[0]), int(span[1]), str(span[2])
                if tag.startswith(("f_", "c_", "h_")) and e > s:
                    self._ensure_tag(tag)
                    self.text.tag_add(tag, f"1.0+{s}c", f"1.0+{e}c")
            except Exception:
                pass
        if not spans and (note.get("bold") or note.get("size")):
            w = "b" if note.get("bold") else "n"
            s = int(note.get("size") or 11)
            s = min(self._SIZES, key=lambda x: abs(x - s))
            self.text.tag_add(f"f_{w}{s}", "1.0", "end-1c")

    def _collect_spans(self):
        """글자 범위별 서식을 오프셋으로 저장 (재시작 후에도 유지)."""
        out = []

        def off(idx):
            n = self.text.count("1.0", idx, "chars")
            return int(n[0]) if isinstance(n, tuple) else int(n or 0)

        for t in sorted(self.text.tag_names()):
            if not t.startswith(("f_", "c_", "h_")):
                continue
            rngs = self.text.tag_ranges(t)
            for i in range(0, len(rngs) - 1, 2):
                s, e = off(rngs[i]), off(rngs[i + 1])
                if e > s:
                    out.append([s, e, t])
        out.sort()
        return out

    def _strip_boxes(self, txt):
        out = []
        for ln in txt.split("\n"):
            if ln.startswith(("☐ ", "☑ ")):
                ln = ln[2:]
            out.append(ln)
        return "\n".join(out)

    def _copy_stripped(self, _e=None):
        """복사 — 체크박스 기호는 복사하지 않는다 (버그 수정: 박스까지 복사되던 문제)."""
        try:
            if self.text.tag_ranges("sel"):
                txt = self.text.get("sel.first", "sel.last")
                self.clipboard_clear()
                self.clipboard_append(self._strip_boxes(txt))
        except Exception:
            pass
        return "break"

    @_undoable
    def _cut_stripped(self, _e=None):
        self._copy_stripped()
        try:
            if self.text.tag_ranges("sel"):
                self.text.delete("sel.first", "sel.last")
                self.text.edit_modified(True)
        except Exception:
            pass
        return "break"

    @_undoable
    def _paste_stripped(self, _e=None):
        """붙여넣기 — 체크 모드면 붙은 줄에 박스를 자동으로 붙인다."""
        try:
            txt = self.clipboard_get()
        except Exception:
            return "break"
        txt = self._strip_boxes(txt)
        # [v2.12 버그 수정] 예전엔 _fmt_range() 를 써서, 선택 없이 붙여넣으면
        # 'insert+1c' 까지 지워 커서 뒤 글자 하나가 사라졌다. 선택이 있을 때만 지운다.
        if self.text.tag_ranges("sel"):
            a = str(self.text.index("sel.first"))
            self.text.delete("sel.first", "sel.last")
        else:
            a = str(self.text.index("insert"))   # 절대 위치로 고정 (insert 는 움직인다)
        self.text.edit_separator()
        self.text.insert(a, txt)
        self.text.see("insert")
        if self.check_mode:
            end_idx = self.text.index(f"{a}+{len(txt)}c")
            # 붙여넣은 영역 각 줄에 ☐ 붙이기
            s_ln = int(self.text.index(a).split(".")[0])
            e_ln = int(self.text.index(end_idx).split(".")[0])
            for ln in range(s_ln, e_ln + 1):
                raw = self.text.get(f"{ln}.0", f"{ln}.end")
                if raw and not raw.startswith(("☐ ", "☑ ")):
                    self.text.insert(f"{ln}.0", "☐ ")
            self._sync_check_styles()
        self.text.edit_modified(True)
        return "break"

    @_undoable
    def _on_checkbtn(self):
        """체크박스 위젯에서 온 토글 — var 상태를 그대로 반영."""
        self.check_mode = bool(self.check_var.get())
        self._apply_check_mode()

    @_undoable
    def _toggle_check(self):
        """구글 Keep '체크박스 표시' — 모든 줄을 ☐/☑ 항목으로 바꾼다."""
        self.check_mode = not self.check_mode
        self._apply_check_mode()

    @_undoable
    def _apply_check_mode(self):
        n = int(self.text.index("end-1c").split(".")[0])
        for ln in range(1, n + 1):
            raw = self.text.get(f"{ln}.0", f"{ln}.end")
            if self.check_mode:
                if raw and not raw.startswith(("☐ ", "☑ ")):
                    self.text.insert(f"{ln}.0", "☐ ")
            elif raw.startswith(("☐ ", "☑ ")):
                self.text.delete(f"{ln}.0", f"{ln}.2")
        self.check_var.set(self.check_mode)
        self._sync_check_styles()
        self.note["check"] = self.check_mode
        self.manager.dirty = True
        self._save_title()

    def _sync_check_styles(self):
        self.text.tag_configure("done", foreground=NOTE_MUTE, overstrike=True)
        # ☐/☑ 글자는 심볼 폰트 — 진짜 체크박스처럼 보이게 (사용자 요청)
        self.text.tag_configure("chkbox", font=CHK_FONT)
        # [v2.12.6] 박스는 왼쪽 끝에 붙이고(일반 메모와 같은 위치), 두 줄 이상 넘어가면
        # 박스 바로 뒤 첫 글자 위치에 맞춰 이어진다 (한글 Shift+Tab 내어쓰기처럼 — 사용자 요청)
        self.text.tag_configure("chkline", lmargin1=0, lmargin2=self._chk_indent())
        n = int(self.text.index("end-1c").split(".")[0])
        for ln in range(1, n + 1):
            raw = self.text.get(f"{ln}.0", f"{ln}.end")
            if raw.startswith(("☐ ", "☑ ")):
                # [v2.12.20] 박스와 뒤 한 칸은 굵게·크기 서식을 받지 않는다 — 줄을 통째로
                # 선택해 A+/A− 를 하면 박스까지 커져 줄마다 박스 크기가 제각각이었다 (사용자 실측)
                for t in self.text.tag_names(f"{ln}.0") + self.text.tag_names(f"{ln}.1"):
                    if t.startswith("f_"):
                        self.text.tag_remove(t, f"{ln}.0", f"{ln}.2")
                self.text.tag_add("chkbox", f"{ln}.0", f"{ln}.2")
                # 줄 끝 줄바꿈까지 포함 — 그래야 나중에 이어 친 글자도 이 태그를 물려받아
                # 줄바꿈된 줄이 맨 왼쪽으로 튀어나오지 않는다 (예전 버그)
                self.text.tag_add("chkline", f"{ln}.0", f"{ln}.end+1c")
            else:
                self.text.tag_remove("chkline", f"{ln}.0", f"{ln}.end+1c")
            if raw.startswith("☑ "):
                self.text.tag_add("done", f"{ln}.0", f"{ln}.end")
            else:
                self.text.tag_remove("done", f"{ln}.0", f"{ln}.end")
        try:
            self.text.tag_raise("chkbox")      # 남은 서식이 있어도 박스 글꼴이 이긴다
            self.text.tag_raise("sel")
        except tk.TclError:
            pass

    def _chk_indent(self):
        """박스('☐ ') 폭 = 줄바꿈된 줄의 들여쓰기 위치."""
        try:
            return tkfont.Font(font=CHK_FONT).measure("☐ ")
        except Exception:
            return 22

    @_undoable
    def _toggle_line_check(self, line):
        raw = self.text.get(f"{line}.0", f"{line}.end")
        # [v2.12.20] 박스 기호 한 글자만 바꾼다 — 예전엔 '☐ ' 두 글자를 지우고 다시 넣어
        # 뒤 한 칸이 서식을 잃고, 그 뒤에 치는 글자 크기가 바뀌었다 (사용자 실측)
        if raw.startswith("☐ "):
            self.text.insert(f"{line}.1", "☑")
            self.text.delete(f"{line}.0", f"{line}.1")
        elif raw.startswith("☑ "):
            self.text.insert(f"{line}.1", "☐")
            self.text.delete(f"{line}.0", f"{line}.1")
        else:
            return
        self._sync_check_styles()
        self.manager.dirty = True
        self._save_title()

    def _on_text_click(self, e):
        # 체크박스 칸(왼쪽 좁은 영역) 클릭 = 토글, 그 외 = 평소 커서
        if self.check_mode and e.x < 12 + self._chk_indent():   # 12 = 본문 왼쪽 여백(padx)
            line = self.text.index(f"@{e.x},{e.y}").split(".")[0]
            # 박스가 있는 줄만 토글 — 일반 줄 왼쪽 클릭은 평소처럼 커서 이동
            if self.text.get(f"{line}.0", f"{line}.2") in ("☐ ", "☑ "):
                self._toggle_line_check(line)
                return "break"
        return None

    def _on_text_return(self, e):
        # 체크줄에서 Enter = 새 체크줄 자동 (구글 Keep식)
        if self.check_mode:
            line = self.text.index("insert linestart").split(".")[0]
            raw = self.text.get(f"{line}.0", f"{line}.end")
            if raw.startswith(("☐ ", "☑ ")):
                self.text.insert("insert", "\n☐ ")
                self.text.see("insert")
                self._sync_check_styles()
                self.manager.dirty = True
                self._save_title()
                return "break"
        return None

    # -- 메모 색 (🎨) ------------------------------------------------------
    def _style_scrollbar(self):
        """스크롤바를 메모 파생색으로 얇게 칠한다.
        width/arrowcolor 는 Tk 버전에 따라 없는 옵션이라 실패해도 무시한다."""
        trough = _mix(self.bg, self.border, 0.45)
        try:
            self.scrollbar.configure(width=SB_W)
        except tk.TclError:
            pass
        try:
            self.scrollbar.configure(
                troughcolor=trough, background=self.border,
                activebackground=_shade(self.border, 0.85),
                arrowcolor=_shade(self.border, 0.7))
        except tk.TclError:
            self.scrollbar.configure(
                troughcolor=trough, background=self.border,
                activebackground=_shade(self.border, 0.85))

    def _update_scrollbar(self):
        """스크롤이 필요할 때만 스크롤바를 보인다.

        yview() 의 보임 범위가 전체(0.0~1.0)면 숨기고, 조금이라도
        벗어나면 표시한다. 키 입력/<<Modified>>/크기 조절 같은 이벤트
        시점에만 호출된다 — 주기 타이머 없음(가벼운 앱이 최우선)."""
        try:
            if not (self.text.winfo_exists() and self.scrollbar.winfo_exists()):
                return
            first, last = self.text.yview()
            need = (first > 0.0) or (last < 1.0)   # 전체가 안 보이면 스크롤 필요
            if need == self._sb_shown:
                return
            self._sb_shown = need
            if need:
                # before 로 pack 순서 맨 앞에 되돌려야 오른쪽에 제대로 붙는다
                self.scrollbar.pack(side="right", fill="y", before=self.text)
            else:
                # 숨기면 본문(fill both)이 그 폭을 자연스럽게 차지함
                self.scrollbar.pack_forget()
            # 폭이 바뀌면 줄바꿈도 바뀐다 — 한 번만 재판정 (after_idle, 주기 아님)
            self.after_idle(self._update_scrollbar)
        except Exception:
            pass

    def _open_palette(self, _e=None):
        """🎨 — 메모 옆/아래에 색 팔레트 팝업을 띄운다 (클릭 즉시 적용 + 저장)."""
        pop = getattr(self, "_palette_win", None)
        if pop is not None and pop.winfo_exists():
            pop.destroy()             # 다시 누르면 닫힘
            self._palette_win = None
            return
        pop = tk.Toplevel(self)
        self._palette_win = pop
        pop.overrideredirect(True)
        pop.wm_attributes("-topmost", True)
        pop.configure(bg=self.border, highlightthickness=1,
                      highlightbackground=self.border)
        panel_bg = _mix(self.bg, "#ffffff", 0.72)
        row = tk.Frame(pop, bg=panel_bg)
        row.pack(padx=1, pady=1)
        for bg, border in NOTE_PALETTE:
            cv = tk.Canvas(row, width=42, height=30, bg=panel_bg,
                           highlightthickness=0, cursor="hand2")
            cv.pack(side="left", padx=3, pady=4)
            cur = (bg == self.bg)     # 지금 색은 테두리로 표시
            _round_rect(cv, 3, 3, 39, 27, 8, fill=bg,
                        outline=NOTE_TEXT if cur else border,
                        width=2 if cur else 1)
            cv.bind("<Button-1>", lambda e, b=bg, d=border: self.apply_color(b, d))
        pop.bind("<Escape>", lambda e: pop.destroy())

        def _focus_out(e):
            # 스와치 클릭 시의 포커스 이동으로 닫히지 않도록,
            # 팝업 자체가 포커스를 잃을 때만 닫는다
            if e.widget is pop:
                pop.destroy()

        pop.bind("<FocusOut>", _focus_out)
        # 위치: 🎨 바로 아래, 이 메모가 있는 모니터 안으로 — [v2.12.21] 예전엔 주 모니터
        # 크기로 잘라, 보조 모니터 메모의 팔레트가 엉뚱한 곳(주 모니터 끝)에 떴다 (사용자 실측)
        pop.update_idletasks()
        pw, ph = pop.winfo_reqwidth(), pop.winfo_reqheight()
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        x, y, ok = _popup_xy(self, self.color_lbl, pw, ph, sw, sh)
        if not ok:
            x = max(8, min(self.winfo_x() + 8, sw - pw - 8))
            y = max(8, min(self.winfo_y() + self.header.winfo_height() + 14,
                           sh - ph - 8))
        pop.geometry(f"{pw}x{ph}+{x}+{y}")
        pop.focus_set()

    def apply_color(self, bg, border):
        """이 메모의 색을 바꾸고 바로 저장한다 (다른 메모에는 영향 없음)."""
        self.bg, self.border = bg, border
        self.note["color"] = bg       # 선택 키 — 없는 메모는 기본 노랑 유지
        self.manager.store.save()
        self._apply_colors()
        pop = getattr(self, "_palette_win", None)
        if pop is not None and pop.winfo_exists():
            pop.destroy()
        self._palette_win = None

    def _apply_colors(self):
        """색이 바뀌면 상단바/본문/구분선/손잡이/스크롤바 색을 모두 다시 칠한다.
        (콜라프즈 동그라미 색은 바꾸지 않는다)"""
        # [v2.12] 제목칸은 처음 만들 때처럼 메모 배경과 같은 색 (예전엔 색을 바꾸면
        # 흰빛으로 바뀌어 한글 조합 '흰 상자' 처럼 보였다)
        entry_bg = self.bg
        self.configure(bg=self.bg, highlightbackground=self.border)
        for w in (self.header, self.pin_lbl, self.color_lbl,
                  self.body, self.text, self.grip):
            w.configure(bg=self.bg)
        self.text.configure(selectbackground=_shade(self.bg, 0.88))
        for w in self._btns:
            w.configure(bg=self.bg)
        # [v2.12 버그 수정] 하단 서식 바(B·A−·A+·체크박스·글색·형광펜)는 예전에
        # 다시 칠하지 않아 메모 색을 바꾸면 노란 띠가 남았다
        self.fmt.configure(bg=self.bg)
        for w in self.fmt.winfo_children():
            try:
                w.configure(bg=self.bg)
                if isinstance(w, tk.Checkbutton):
                    w.configure(activebackground=self.bg, selectcolor=self.bg)
            except tk.TclError:
                pass
        self._hist_buttons()          # 흐린 화살표 색은 배경색 기준
        self.divider.configure(bg=self.border)
        self.title_entry.configure(bg=entry_bg,
                                   highlightbackground=self.border,
                                   highlightcolor=_shade(self.border, 0.8))
        for f in self._strips:
            f.configure(bg=self.bg)
        self._style_scrollbar()
        # 한글 조합 미리보기 색도 따라간다
        if self._ime_title is not None:
            self._ime_title.bg = entry_bg

    def _menu(self, e):
        menu = tk.Menu(self, tearoff=0, bg="#fffbe0", fg=NOTE_TEXT,
                       activebackground=NOTE_BORDER, bd=0, font=("Segoe UI", 10))
        menu.add_command(label="새 메모", command=lambda: self.manager.new_note(near=self))
        menu.add_command(label="고정 해제 (항상 아래)" if self.pinned else "고정 (항상 위)",
                         command=self.toggle_pin)
        menu.add_command(label="이 메모 완전히 지우기", command=self.delete_permanently)
        menu.tk_popup(e.x_root, e.y_root)

    # -- 창 이동 / 📌 고정 -----------------------------------------------
    def _drag_start(self, e):
        self._dx, self._dy = e.x_root - self.winfo_x(), e.y_root - self.winfo_y()
        self._pin_moved = False

    def _drag_move(self, e):
        if getattr(self, "_resizer", None) is not None and self._resizer.active:
            return
        if not hasattr(self, "_dx"):         # 누름 없이 놓기/끌기만 온 경우 (crash.log 실측)
            return
        if (abs(e.x_root - self.winfo_x() - self._dx) > 3 or
                abs(e.y_root - self.winfo_y() - self._dy) > 3):
            self._pin_moved = True
        self.geometry(f"+{e.x_root - self._dx}+{e.y_root - self._dy}")

    def _drag_end(self, e):
        if not hasattr(self, "_dx"):         # [v2.12.18] AttributeError '_dx' (crash.log 실측)
            return
        self.note["x"] = e.x_root - self._dx
        self.note["y"] = e.y_root - self._dy
        self.manager.store.update(self.note["id"], x=self.note["x"], y=self.note["y"])

    def _pin_press(self, e):
        self._drag_start(e)

    def _pin_release(self, e):
        if getattr(self, "_pin_moved", False):
            self._drag_end(e)
        else:
            self.toggle_pin()

    # -- 고정 (항상 위 / 항상 아래) ---------------------------------------
    @property
    def pinned(self):
        return bool(self.note.get("pinned", True))

    def toggle_pin(self):
        self.note["pinned"] = not self.pinned
        self.manager.store.save()
        self.apply_pin()

    def apply_pin(self):
        try:
            self.pin_lbl.config(text="📌" if self.pinned else "📍")
            self.wm_attributes("-topmost", self.pinned)
        except tk.TclError:
            pass
        if self.pinned:
            self.lift()

    def _on_destroy(self, e):
        if e.widget is self:
            try:
                self.collect()
                self.manager.store.save()
            except Exception:
                pass

    def _resize_end(self, w=None, h=None):
        self.note["w"] = w or self.winfo_width()
        self.note["h"] = h or self.winfo_height()
        self._update_scrollbar()       # 크기 변경 후 스크롤 필요 여부 재판정
        self.manager.store.save()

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
            self.manager.dirty = True
            self._update_scrollbar()   # 글자 수가 변하면 스크롤 필요 여부도 변함
            if self._save_job is not None:
                self.after_cancel(self._save_job)
            self._save_job = self.after(300, self.save_now)
        self._hist_sync()

    def collect(self):
        """화면의 내용을 메모 데이터에만 반영 (파일 저장은 하지 않음)."""
        self.note["text"] = self.text.get("1.0", "end-1c")
        self.note["spans"] = self._collect_spans()
        self.note["title"] = self.title_entry.get().strip()

    def save_now(self):
        if self._save_job is not None:
            self.after_cancel(self._save_job)
            self._save_job = None
        self.collect()
        self.manager.store.save()
        self.manager.dirty = False

    def _save_title(self):
        self.note["title"] = self.title_entry.get().strip()
        self.manager.dirty = True
        if self._save_job is not None:
            self.after_cancel(self._save_job)
        self._save_job = self.after(500, self.save_now)   # 타이핑 중에는 저장 미룸(전력 절약)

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
        try:      # [v2.12.20] 이 메모 위 가운데
            from resize import center_over, win_rect
            x, y = center_over(win_rect(self), 380, 190,
                               self.winfo_screenwidth(), self.winfo_screenheight())
            dlg.geometry(f"380x190+{x}+{y}")
        except Exception:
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
        # 위치: 메모의 ✕ 바로 위에 뜨게 (화면 밖이면 안쪽으로 보정)
        dlg.update_idletasks()
        dw, dh = 380, 190
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        x = self.winfo_x() + self.winfo_width() - dw      # 메모 오른쪽 끝(✕ 근처) 정렬
        y = self.winfo_y() - dh - 8                        # 바로 위
        try:      # [v2.12.21] 이 메모가 있는 모니터 기준 (주 모니터로 끌려가지 않게)
            from resize import work_area, clamp_in
            l, t, r, bt = work_area(self.winfo_x() + self.winfo_width() // 2,
                                    self.winfo_y() + 10, sw, sh)
            if y < t + 8:
                y = self.winfo_y() + 36
            x, y = clamp_in(x, y, dw, dh, (l + 8, t + 8, r - 8, bt - 8))
        except Exception:
            if y < 8:                                      # 위가 화면 밖이면 아래쪽에
                y = self.winfo_y() + 36
            x = max(8, min(x, sw - dw - 8))
            y = max(8, min(y, sh - dh - 8))
        dlg.geometry(f"{dw}x{dh}+{x}+{y}")
        dlg.grab_set()
        safe.focus_set()

    def delete_permanently(self):
        """확인 후 이 메모를 완전히 삭제."""
        if messagebox.askyesno("메모 삭제", "이 메모를 완전히 지울까요?\n(되돌릴 수 없어요)", parent=self):
            self.manager.delete_note(self)

    # -- 편집 단축키 -------------------------------------------------------
    # -- 되돌리기 / 다시 실행 (서식 포함) — [v2.12.19] --------------------
    def _hist_btn(self, label, cmd, padx):
        lbl = tk.Label(self.fmt, text=label, bg=self.bg, fg=NOTE_MUTE,
                       font=("Segoe UI Symbol", 11), cursor="hand2", padx=3, pady=0)
        lbl.pack(side="right", padx=padx)
        lbl._on = False
        lbl.bind("<Button-1>", lambda e: (cmd(), self.text.focus_set()))
        lbl.bind("<Enter>", lambda e: lbl.config(fg=NOTE_TEXT if lbl._on else lbl["fg"]))
        lbl.bind("<Leave>", lambda e: self._hist_buttons())
        return lbl

    def _hist_buttons(self):
        """할 일이 없을 땐 화살표를 흐리게 (눌러도 아무 일 없음)."""
        off = _shade(self.bg, 0.8)
        for btn, stack in ((getattr(self, "undo_btn", None), self._undo_stack),
                           (getattr(self, "redo_btn", None), self._redo_stack)):
            if btn is None:
                continue
            btn._on = bool(stack)
            try:
                btn.configure(fg=NOTE_MUTE if stack else off,
                              cursor="hand2" if stack else "arrow")
            except tk.TclError:
                pass

    def _hist_snap(self):
        """(글자, 서식 범위, 체크 모드, 커서) — 한글 조합 중이면 None (조합 끝나면 기록)."""
        if self.text.tag_ranges("ime_comp"):
            return None
        spans = tuple(tuple(x) for x in self._collect_spans())
        n = self.text.count("1.0", "insert", "chars")
        ins = int(n[0]) if isinstance(n, tuple) else int(n or 0)
        return (self.text.get("1.0", "end-1c"), spans, bool(self.check_mode), ins)

    @staticmethod
    def _same(a, b):
        return a is not None and b is not None and a[:3] == b[:3]

    def _hist_reset(self):
        self._undo_stack, self._redo_stack = [], []
        self._hist_busy = False
        self._hist_kind = None
        self._hist_t = self._hist_t0 = 0.0
        self._hist_cur = self._hist_snap()
        self._hist_buttons()

    def _hist_push(self, state):
        self._undo_stack.append(state)
        if len(self._undo_stack) > HIST_MAX:
            del self._undo_stack[0]
        self._redo_stack.clear()

    def _hist_sync(self):
        """화면이 기록과 다르면 = 입력이 있었다. 잠깐 쉬기 전까지의 입력은 한 단계로 묶는다."""
        if getattr(self, "_hist_busy", True) or not hasattr(self, "_hist_cur"):
            return
        now = self._hist_snap()
        if now is None or self._same(now, self._hist_cur):
            if now is not None and self._hist_cur is not None:
                self._hist_cur = now          # 커서 위치만 최신으로
            return
        t = time.monotonic()
        if (self._hist_kind != "type" or t - self._hist_t > HIST_GAP
                or t - self._hist_t0 > HIST_BURST):
            if self._hist_cur is not None:
                self._hist_push(self._hist_cur)
            self._hist_t0 = t
        self._hist_kind, self._hist_t = "type", t
        self._hist_cur = now
        self._hist_buttons()

    def _hist_commit(self, before):
        """서식 작업 하나 = 되돌리기 한 단계."""
        now = self._hist_snap()
        if now is None:
            return
        if before is not None and not self._same(now, before):
            self._hist_push(before)
            self._hist_kind = "fmt"
        self._hist_cur = now
        self._hist_buttons()

    def _hist_restore(self, st):
        text, spans, check, ins = st
        self._hist_busy = True
        try:
            self.text.delete("1.0", "end")
            self.text.insert("1.0", text)
            for t in self.text.tag_names():
                if t.startswith(("f_", "c_", "h_")) or t in ("done", "chkbox", "chkline"):
                    self.text.tag_remove(t, "1.0", "end")
            self._apply_spans({"spans": [list(x) for x in spans]})
            if bool(check) != bool(self.check_mode):
                self.check_mode = bool(check)
                self.check_var.set(self.check_mode)
                self.note["check"] = self.check_mode
                self._save_title()
            self._sync_check_styles()
            self.text.mark_set("insert", f"1.0+{ins}c")
            self.text.tag_remove("sel", "1.0", "end")
            self.text.see("insert")
            self.text.edit_modified(True)
            self.manager.dirty = True
        finally:
            self._hist_busy = False
        self._hist_cur = self._hist_snap() or st
        self._hist_kind = None
        self._update_scrollbar()
        self._hist_buttons()

    def _undo(self, _e=None):
        if self.text.tag_ranges("ime_comp"):
            return "break"            # 한글 조합 중엔 조합부터 끝내야 한다
        self._hist_sync()
        if self._undo_stack:
            self._redo_stack.append(self._hist_cur)
            self._hist_restore(self._undo_stack.pop())
        return "break"

    def _redo(self, _e=None):
        if self.text.tag_ranges("ime_comp"):
            return "break"
        self._hist_sync()
        if self._redo_stack:
            st = self._redo_stack.pop()
            self._undo_stack.append(self._hist_cur)
            self._hist_restore(st)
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
        self._circle_pinned = True
        self.dirty = False        # 변경이 있을 때만 파일 저장 (배터리 절약)
        self._periodic()

    def _periodic(self):
        """5초마다 검사 — 바뀐 게 있을 때만 저장한다 (idle 시 디스크 쓰기 0회)."""
        try:
            if self.dirty:
                self.save_all()
        except Exception:
            pass
        self.root.after(5000, self._periodic)

    def save_all(self):
        for win in list(self.windows):
            try:
                win.collect()
            except Exception:
                pass
        self.store.save()
        self.dirty = False

    def apply_pins(self):
        """메모마다 고정 상태를 반영하고, 공유 동그라미도 맞춘다."""
        for win in list(self.windows):
            try:
                win.apply_pin()
            except tk.TclError:
                pass
        if self._circle is not None:
            self._circle.set_pinned(self._circle_pinned)

    def restore(self):
        """저장된 메모를 모두 다시 띄운다."""
        for note in list(self.store.notes):
            self._open(note)

    def new_note(self, near=None):
        """새 포스트잇 — 기본은 타이머 바로 아래 (사용자 요청: 주모니터가 아닌 타이머 기준)."""
        if near is None:
            near = self.root
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        n = len(self.windows)
        if near is not None:
            try:
                # 타이머 바로 아래에 배치 — 타이머를 절대 가리지 않는다 (사용자 요청)
                x = near.winfo_x()
                y = near.winfo_y() + near.winfo_height() + 8
                y += (n % 4) * 24          # 여러 메모는 사각지지 않게 조금씩 어긋나게
            except Exception:
                x, y = (sw - NOTE_W) // 2, (sh - NOTE_H) // 2
        else:
            x, y = (sw - NOTE_W) // 2 + (n % 5) * 28, (sh - NOTE_H) // 2 + (n % 5) * 28
        # 화면 밖으로 나가지 않게 보정 — [v2.12.20] 주 모니터가 아니라 타이머가 있는 모니터 기준
        # (예전엔 주 화면 폭으로 잘라 보조 모니터 타이머의 메모가 주 모니터로 끌려갔다)
        try:
            from resize import work_area, clamp_in
            if near is not None:
                l, t, r, b = work_area(near.winfo_x() + near.winfo_width() // 2,
                                       near.winfo_y() + near.winfo_height() // 2, sw, sh)
            else:
                l, t, r, b = 0, 0, sw, sh
            if y + NOTE_H > b - 8 and near is not None:     # 아래가 모자라면 타이머 위로
                y = max(t + 8, near.winfo_y() - NOTE_H - 8)
            x, y = clamp_in(x, y, NOTE_W, NOTE_H, (l + 8, t + 8, r - 8, b - 8))
        except Exception:
            x = max(8, min(x, sw - NOTE_W - 8))
            y = max(8, min(y, sh - NOTE_H - 8))
        note = {
            "id": uuid.uuid4().hex[:12],
            "title": "",
            "text": "",
            "x": x,
            "y": y,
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

    def pin_all(self):
        """모든 메모를 항상 위로 고정한다 (가려져서 못 찾는 상황 복구용)."""
        for win in set(list(self.windows) + list(self.collapsed)):
            win.note["pinned"] = True
            win.apply_pin()
        self._circle_pinned = True
        if self._circle is not None:
            self._circle.set_pinned(True)
        self.store.save()

    def _sync_circle(self):
        if self.collapsed:
            last = self.collapsed[-1]   # 마지막에 접힌 메모의 화면을 따라감
            self._circle_pinned = last.pinned
            if self._circle is None:
                self._circle = CollapseCircle(self.root, "memo", self._circle_menu,
                                              badge=len(self.collapsed),
                                              target=(last.winfo_x(), last.winfo_y()),
                                              pinned=last.pinned)
            else:
                self._circle.set_badge(len(self.collapsed))
                self._circle.set_target(last.winfo_x(), last.winfo_y())
                self._circle.set_pinned(last.pinned)
        elif self._circle is not None:
            self._circle.destroy()
            self._circle = None

    def _circle_menu(self):
        """동그라미 클릭 -> 남은 메모 1개면 바로 펼치기, 2개 이상이면 선택 메뉴."""
        if self._circle is None:
            return
        timer_collapsed = bool(getattr(self, "timer_state", None) and self.timer_state())
        # 메모가 1개뿐이면 바로 펼친다 — 타이머 접힘 여부와 무관
        # (타이머/메모 동그라미는 각자 따로 있으므로 섞어서 세면 안 된다)
        if len(self.collapsed) == 1:
            self.collapsed[0].restore()
            return
        m = tk.Menu(self.root, tearoff=0, bg="#fffbe0", fg=NOTE_TEXT,
                    activebackground=NOTE_BORDER, bd=0, font=("Segoe UI", 10))
        # 타이머가 접혀 있으면 여기서도 다시 켤 수 있게 (찾기 쉬우라고)
        if timer_collapsed:
            m.add_command(label="⏰ 타이머 보이기", command=self.show_timer)
            m.add_separator()
        if any(not w.pinned for w in self.windows) or any(not w.pinned for w in self.collapsed):
            m.add_command(label="📌 모든 메모 위로 고정", command=self.pin_all)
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
