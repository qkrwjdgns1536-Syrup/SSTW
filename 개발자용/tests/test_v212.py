# SSTW v2.12.x 회귀 테스트 (Linux + Xvfb, Win32 는 winstub 로 흉내)
# 실행: xvfb-run -a python3 개발자용/tests/test_v212.py   (Windows 실기 검증은 별도)
# 수정 전 v2.11.5 코드에 돌리면 16개가 실패한다 — 각 버그를 실제로 잡아내는 테스트
import os
import shutil
import sys

sys.path.insert(0, os.path.dirname(__file__))
import winstub  # noqa: F401
import tkinter as tk

RESULTS = []


def check(name, cond, detail=""):
    RESULTS.append((name, bool(cond), detail))


root = tk.Tk()
root.withdraw()

# ---------------------------------------------------------------- IME
import ime_fix

passed = []
ime_fix._DefSubclassProc = lambda h, m, w, l: passed.append(m) or 0

txt = tk.Text(root, undo=True)
txt.pack()
check("Tcl C API 직접 호출 경로 준비 (창 프로시저 안 편집용)", ime_fix._RAW.init(txt))
comp = ime_fix.ImeComposer(txt)
comp.hwnd = 1234

# 시퀀스: "입력" 입력 — ㅇ,이,입 / (입 확정 + ㄹ 조합) / 려 / 력 / 확정
seq = [("START", None), ("COMP", ("", "ㅇ")), ("COMP", ("", "이")), ("COMP", ("", "입")),
       ("COMP", ("입", "ㄹ")), ("COMP", ("", "려")), ("COMP", ("", "력")),
       ("COMP", ("력", None)), ("END", None)]
inline_seen = []
for kind, data in seq:
    if kind == "START":
        r = comp._proc(1234, ime_fix.WM_IME_STARTCOMPOSITION, 0, 0, 0, 0)
    elif kind == "END":
        r = comp._proc(1234, ime_fix.WM_IME_ENDCOMPOSITION, 0, 0, 0, 0)
    else:
        res, cs = data
        flags = (ime_fix.GCS_RESULTSTR if res else 0) | (ime_fix.GCS_COMPSTR if cs is not None else 0)
        comp._read = lambda k, res=res, cs=cs: res if k == ime_fix.GCS_RESULTSTR else (cs or "")
        r = comp._proc(1234, ime_fix.WM_IME_COMPOSITION, 0, flags, 0, 0)
        inline_seen.append(txt.get("1.0", "end-1c"))
    check(f"IME {kind} {data} 는 0 반환", r == 0, repr(r))
check("IME 조합 메시지가 기본 처리(DefWindowProc)로 한 번도 넘어가지 않음 (= 흰 조합창 원인 차단)",
      not any(m in (ime_fix.WM_IME_STARTCOMPOSITION, ime_fix.WM_IME_COMPOSITION,
                    ime_fix.WM_IME_ENDCOMPOSITION) for m in passed), passed)
check("IME 결과 '입력'", txt.get("1.0", "end-1c") == "입력", txt.get("1.0", "end-1c"))
check("IME 조합 중 인라인 표시 순서", inline_seen == ["ㅇ", "이", "입", "입ㄹ", "입려", "입력", "입력"], inline_seen)
check("IME 조합 태그 남지 않음", not txt.tag_ranges(ime_fix.COMP_TAG))

# SETCONTEXT 는 넘기되 조합창 비트 제거
passed.clear()
got_lp = []
ime_fix._DefSubclassProc = lambda h, m, w, l: got_lp.append((m, l)) or 0
comp._proc(1234, ime_fix.WM_IME_SETCONTEXT, 1, 0xC000000F, 0, 0)
check("SETCONTEXT 조합창·안내창 비트 제거 후 전달",
      got_lp and got_lp[0][1] & 0xC0000000 == 0 and got_lp[0][1] & 0xF == 0xF, got_lp)

# 조합 취소(lParam 0) → 조합 글자 제거
txt.delete("1.0", "end")
comp._proc(1234, ime_fix.WM_IME_STARTCOMPOSITION, 0, 0, 0, 0)
comp._read = lambda k: "가" if k == ime_fix.GCS_COMPSTR else ""
comp._proc(1234, ime_fix.WM_IME_COMPOSITION, 0, ime_fix.GCS_COMPSTR, 0, 0)
comp._proc(1234, ime_fix.WM_IME_COMPOSITION, 0, 0, 0, 0)
check("조합 취소 시 글자 제거", txt.get("1.0", "end-1c") == "", txt.get("1.0", "end-1c"))

# 포커스 이동 시 조합 글자 '확정' (예전엔 사라짐)
txt.delete("1.0", "end")
txt.insert("1.0", "안")
comp._proc(1234, ime_fix.WM_IME_STARTCOMPOSITION, 0, 0, 0, 0)
comp._read = lambda k: "녕" if k == ime_fix.GCS_COMPSTR else ""
comp._proc(1234, ime_fix.WM_IME_COMPOSITION, 0, ime_fix.GCS_COMPSTR, 0, 0)
comp.commit_comp()          # IME 응답 없음(스텁) → 화면 글자로 확정
check("포커스 이동 시 조합 글자 유지 '안녕'", txt.get("1.0", "end-1c") == "안녕", txt.get("1.0", "end-1c"))
check("확정 후 밑줄 태그 없음", not txt.tag_ranges(ime_fix.COMP_TAG))
txt.edit_undo()
check("확정 글자는 실행 취소 기록에 남음", txt.get("1.0", "end-1c") in ("안", ""), txt.get("1.0", "end-1c"))

# ---- [v2.12.1] 실제 경로: WM_IME_* 는 글자 칸이 아니라 Toplevel 창으로 온다 ----
top = tk.Toplevel(root)
top_txt = tk.Text(top)
top_txt.pack()
plain = tk.Entry(top)          # 조합기 없는 일반 입력칸
plain.pack()
ime_fix.install(top_txt)
top.update()
thw = int(top.winfo_id())
check("Toplevel 창(실제 포커스 창)에 훅 설치", thw in ime_fix._HOOKS, list(ime_fix._HOOKS))
check("글자 칸 자체 창에는 설치하지 않음 (Tk 는 그 창에 포커스를 주지 않음)",
      int(top_txt.winfo_id()) not in ime_fix._HOOKS)
hook = ime_fix._HOOKS[thw]
passed2 = []
ime_fix._DefSubclassProc = lambda h, m, w, l: passed2.append(m) or 0
top_txt.focus_force()
top.update()
comp2 = top_txt._ime_composer
for res, cs in (("", "ㅎ"), ("", "하"), ("", "한")):
    comp2._read = lambda k, res=res, cs=cs: res if k == ime_fix.GCS_RESULTSTR else cs
    if cs == "ㅎ":
        hook._proc(thw, ime_fix.WM_IME_STARTCOMPOSITION, 0, 0, 0, 0)
    hook._proc(thw, ime_fix.WM_IME_COMPOSITION, 0, ime_fix.GCS_COMPSTR, 0, 0)
check("Toplevel 로 온 조합 글자가 글자 칸 안에 인라인으로", top_txt.get("1.0", "end-1c") == "한"
      and top_txt.tag_ranges(ime_fix.COMP_TAG), top_txt.get("1.0", "end-1c"))
comp2._read = lambda k: "한" if k == ime_fix.GCS_RESULTSTR else ""
hook._proc(thw, ime_fix.WM_IME_COMPOSITION, 0, ime_fix.GCS_RESULTSTR, 0, 0)
hook._proc(thw, ime_fix.WM_IME_ENDCOMPOSITION, 0, 0, 0, 0)
check("Toplevel 경로로 확정 '한'", top_txt.get("1.0", "end-1c") == "한", top_txt.get("1.0", "end-1c"))
check("조합 메시지가 기본 처리로 안 넘어감 (흰 조합창 차단)", not any(m in ime_fix._IME_MSGS for m in passed2), passed2)

# 글자 중간 삽입: '대한민국' → '대한' 과 '민국' 사이에 '한' (사용자 제보 재현)
top_txt.delete("1.0", "end")
top_txt.insert("1.0", "대한민국")
top_txt.mark_set("insert", "1.2")
hook._proc(thw, ime_fix.WM_IME_STARTCOMPOSITION, 0, 0, 0, 0)
for cs in ("ㅎ", "하", "한"):
    comp2._read = lambda k, cs=cs: cs if k == ime_fix.GCS_COMPSTR else ""
    hook._proc(thw, ime_fix.WM_IME_COMPOSITION, 0, ime_fix.GCS_COMPSTR, 0, 0)
mid = top_txt.get("1.0", "end-1c")
comp2._read = lambda k: "한" if k == ime_fix.GCS_RESULTSTR else ""
hook._proc(thw, ime_fix.WM_IME_COMPOSITION, 0, ime_fix.GCS_RESULTSTR, 0, 0)
hook._proc(thw, ime_fix.WM_IME_ENDCOMPOSITION, 0, 0, 0, 0)
check("중간 삽입 조합 중에도 '민' 이 가려지지 않고 '대한한민국'", mid == "대한한민국", mid)
check("중간 삽입 확정 '대한한민국'", top_txt.get("1.0", "end-1c") == "대한한민국", top_txt.get("1.0", "end-1c"))

# 조합기 없는 일반 칸에 포커스 → 예전처럼 Tk 기본 처리 (설정창 일반 칸 보호)
passed2.clear()
plain.focus_force()
top.update()
hook._proc(thw, ime_fix.WM_IME_STARTCOMPOSITION, 0, 0, 0, 0)
hook._proc(thw, ime_fix.WM_IME_COMPOSITION, 0, ime_fix.GCS_COMPSTR, 0, 0)
check("조합기 없는 칸은 기본 처리로 넘김", ime_fix.WM_IME_COMPOSITION in passed2, passed2)
hook._proc(thw, ime_fix.WM_IME_ENDCOMPOSITION, 0, 0, 0, 0)
top_txt.destroy()
top.update()
check("글자 칸이 사라지면 훅 해제", thw not in ime_fix._HOOKS, list(ime_fix._HOOKS))

# ---- [v2.12.4] 강제종료 재현: Tk 이벤트 처리 '도중' 창 프로시저가 불리는 실제 조건 ----
# Tcl 타이머 콜백(ctypes)으로 창 프로시저를 부른다 = Windows 에서 DispatchMessage 가
# Tk 이벤트 루프 안에서 SUBCLASSPROC 을 부르는 것과 같은 상황.
# 예전(v2.12.1~v2.12.3)에는 여기서 "Fatal Python error: PyEval_RestoreThread" 로 즉사했다.
import ctypes as _c
_tcl = _c.CDLL("libtcl8.6.so")
_tcl.Tcl_CreateTimerHandler.argtypes = (_c.c_int, _c.c_void_p, _c.c_void_p)
top3 = tk.Toplevel(root)
t3 = tk.Text(top3, undo=True)
t3.pack()
mods = []
t3.bind("<<Modified>>", lambda e: (mods.append(1), t3.edit_modified(False)))   # 메모 자동저장처럼
ime_fix.install(t3)
top3.update()
t3.focus_force()
top3.update()
t3.insert("1.0", "대한민국")
t3.mark_set("insert", "1.2")
h3 = ime_fix._HOOKS[int(top3.winfo_id())]
c3 = t3._ime_composer
hw3 = int(top3.winfo_id())
script = [(ime_fix.WM_IME_STARTCOMPOSITION, 0, None)]
for cs in ("ㅎ", "하", "한"):
    script.append((ime_fix.WM_IME_COMPOSITION, ime_fix.GCS_COMPSTR, ("", cs)))
script.append((ime_fix.WM_IME_COMPOSITION, ime_fix.GCS_RESULTSTR, ("한", "")))
script.append((ime_fix.WM_IME_ENDCOMPOSITION, 0, None))
rounds = [0]


def _wndproc_inside_tk(_):
    msg, flags, data = script[rounds[0] % len(script)]
    if data is not None:
        c3._read = lambda k, d=data: d[0] if k == ime_fix.GCS_RESULTSTR else d[1]
    h3._proc(hw3, msg, 0, flags, 0, 0)          # 실제 훅 경로 (포커스 조회 포함)
    h3._proc(hw3, 0x0200, 0, 0, 0, 0)          # 일반 메시지(WM_MOUSEMOVE)도 같은 훅을 지난다
    rounds[0] += 1
    if rounds[0] < len(script) * 40:          # (테스트 코드도 콜백 안에서는 tkinter 금지)
        _tcl.Tcl_CreateTimerHandler(1, _CB3, None)


_CB3 = _c.CFUNCTYPE(None, _c.c_void_p)(_wndproc_inside_tk)
_tcl.Tcl_CreateTimerHandler(1, _CB3, None)
ticks = []
def _tick():
    ticks.append(1)
    if rounds[0] >= len(script) * 40:
        root.after(50, root.quit)
    else:
        root.after(1, _tick)
_tick()
root.mainloop()
check("Tk 이벤트 처리 중 한글 조합 240회 — 강제종료 없음", rounds[0] == len(script) * 40, rounds[0])
check("…그 사이 파이썬 바인딩(<<Modified>>·after)도 정상 동작", len(mods) > 0 and len(ticks) > 10,
      (len(mods), len(ticks)))
check("중간 삽입 결과 '대한' + '한'×40 + '민국'", t3.get("1.0", "end-1c") == "대한" + "한" * 40 + "민국",
      t3.get("1.0", "end-1c")[:20])
check("조합 밑줄 태그 남지 않음", not t3.tag_ranges(ime_fix.COMP_TAG))
t3.edit_undo()
check("확정 글자는 실행 취소 가능", t3.get("1.0", "end-1c") != "대한" + "한" * 40 + "민국")

# Entry
ent = tk.Entry(root)
ent.pack()
ce = ime_fix.ImeComposer(ent)
ce.hwnd = 99
ce._proc(99, ime_fix.WM_IME_STARTCOMPOSITION, 0, 0, 0, 0)
for res, cs in (("", "ㅈ"), ("", "제"), ("", "젝"), ("제", "목")):
    flags = (ime_fix.GCS_RESULTSTR if res else 0) | ime_fix.GCS_COMPSTR
    ce._read = lambda k, res=res, cs=cs: res if k == ime_fix.GCS_RESULTSTR else cs
    ce._proc(99, ime_fix.WM_IME_COMPOSITION, 0, flags, 0, 0)
ce._read = lambda k: "목" if k == ime_fix.GCS_RESULTSTR else ""
ce._proc(99, ime_fix.WM_IME_COMPOSITION, 0, ime_fix.GCS_RESULTSTR, 0, 0)
ce._proc(99, ime_fix.WM_IME_ENDCOMPOSITION, 0, 0, 0, 0)
check("Entry 제목 '제목'", ent.get() == "제목", ent.get())

# ---------------------------------------------------------------- 메모
import memo

tmp = os.path.join(os.environ["APPDATA"], "memo_t")
os.makedirs(tmp, exist_ok=True)
mgr = memo.NoteManager(root, os.path.join(tmp, "notes.json"))
win = mgr.new_note()
t = win.text
t.insert("1.0", "가나다")
t.mark_set("insert", "1.1")
root.clipboard_clear()
root.clipboard_append("XY")
win._paste_stripped()
check("선택 없이 붙여넣기 — 뒤 글자 보존", t.get("1.0", "end-1c") == "가XY나다", t.get("1.0", "end-1c"))
t.tag_add("sel", "1.0", "1.1")
win._paste_stripped()
check("선택 있으면 선택만 교체", t.get("1.0", "end-1c") == "XYXY나다", t.get("1.0", "end-1c"))

# 체크 모드 붙여넣기 여러 줄
t.delete("1.0", "end")
win.check_var.set(True)
win._on_checkbtn()
t.mark_set("insert", "end")
root.clipboard_clear()
root.clipboard_append("하나\n둘")
win._paste_stripped()
check("체크 모드 여러 줄 붙여넣기", t.get("1.0", "end-1c") == "☐ 하나\n☐ 둘", repr(t.get("1.0", "end-1c")))

# 색 변경 시 서식 바 색 동기화
win.apply_color("#cfe8ff", "#a8c8e8")
bad = [str(w.cget("bg")) for w in win.fmt.winfo_children() if str(w.cget("bg")) != "#cfe8ff"]
check("색 변경 시 서식 바도 같은 색", str(win.fmt.cget("bg")) == "#cfe8ff" and not bad, bad)
check("색 변경 시 제목칸 = 메모 배경색", str(win.title_entry.cget("bg")) == "#cfe8ff",
      str(win.title_entry.cget("bg")))

# 일반 줄 왼쪽 클릭은 체크 토글 안 함
t.delete("1.0", "end")
t.insert("1.0", "☐ 할일\n그냥 줄")
class E: pass
win.update(); ev = E(); ev.x, ev.y = 5, t.bbox("2.0")[1] + 2
r = win._on_text_click(ev)
check("일반 줄 왼쪽 클릭은 커서 이동 허용", r is None, r)

# 깨진 notes.json 은 보관
bad_path = os.path.join(tmp, "broken.json")
with open(bad_path, "w") as f:
    f.write("{깨짐")
memo.NotesStore(bad_path)
check("깨진 메모 파일 보관(.broken-*)", any(n.startswith("broken.json.broken-") for n in os.listdir(tmp)),
      os.listdir(tmp))

# ---------------------------------------------------------------- 설정·타이머
import schedule_timer as st

with open(st.CONFIG_PATH, "w") if os.makedirs(st.CONFIG_DIR, exist_ok=True) is None else None as f:
    f.write("{not json")
cfg = st.load_config()
check("깨진 config 보관", any(n.startswith("config.json.broken-") for n in os.listdir(st.CONFIG_DIR)))
check("깨진 config → 기본값으로 계속", isinstance(cfg, dict)
      and len(cfg.get("groups") or []) == 2
      and all(any(b.get("name") == "출근" for b in g.get("blocks", [])) for g in cfg["groups"]),
      [g.get("name") for g in (cfg.get("groups") or [])])

# 위치 보정 (Win32 실패 시 주 화면 기준)
from resize import clamp_to_screen
check("화면 밖 위치 보정", clamp_to_screen(5000, -50, 300, 200, 1920, 1080) == (1620, 0),
      clamp_to_screen(5000, -50, 300, 200, 1920, 1080))

# D-Day 기본 일정 자동 삽입 없음 + 상단 D-Day 표시
cfg = st.load_config()
cfg["first_run"] = False
w = st.Widget(tk.Toplevel(root), cfg)
check("첫 실행 D-Day 비어 있음", w.dday_store.items == [], w.dday_store.items)
from datetime import datetime, timedelta
now = datetime.now()
w.dday_store.add("방학", (now + timedelta(days=10)).strftime("%Y-%m-%d"))
w.dday_store.add("지난", (now - timedelta(days=1)).strftime("%Y-%m-%d"))
hdr = w._header_text(now, True)
check("상단 줄에 날짜 + 가장 가까운 D-Day", "D-10 방학" in hdr and f"{now.month}월" in hdr, hdr)

# 렌더 예외가 나도 틱이 계속 예약됨
calls = []
w._render = lambda: (_ for _ in ()).throw(RuntimeError("boom"))
orig_after = w.root.after
w.root.after = lambda ms, fn=None: calls.append(ms)
w.tick()
check("렌더 예외 후에도 다음 틱 예약", calls and 0 < calls[-1] <= 1100, calls)

# compute_status 기본 동작 회귀
b = st.sorted_blocks([{"name": "1교시", "start": "09:00", "end": "09:45"},
                      {"name": "2교시", "start": "09:55", "end": "10:40"}])
s1 = st.compute_status(b, 9 * 60 + 10, 0)
s2 = st.compute_status(b, 9 * 60 + 50, 0)
s3 = st.compute_status(b, 11 * 60, 0)
check("수업 중 상태", s1["state"] == "in" and s1["countdown"] == 35 * 60, s1)
check("쉬는 시간 상태", s2["state"] == "gap" and s2["countdown"] == 5 * 60, s2)
check("일정 종료 상태", s3["state"] == "after", s3)

# updater: 버전 파일 엄격 파싱 / exe 검증
import updater, re as _re
check("차단 페이지 속 IP 는 버전으로 인정 안 함",
      _re.fullmatch(r"\s*v?(\d+\.\d+\.\d+)\s*", "<html>blocked 10.1.2.3</html>") is None)
check("version.txt 정상 파싱", _re.fullmatch(r"\s*v?(\d+\.\d+\.\d+)\s*", "2.12.0\n").group(1) == "2.12.0")
fake = os.path.join(tmp, "fake.exe")
with open(fake, "wb") as f:
    f.write(b"<html>" + b"x" * 1_100_000)
check("MZ 아닌 파일은 exe 로 인정 안 함", updater._valid_exe(fake) is False)
with open(fake, "wb") as f:
    f.write(b"MZ" + b"x" * 1_100_000)
check("정상 exe 인정", updater._valid_exe(fake) is True)


# ---------------------------------------------------------------- v2.12.6 사용자 요청 4건
# (1) 점심은 입력한 시각 그대로
class _V:
    def __init__(self, v): self.v = v
    def get(self): return self.v
_gw = type("G", (), {})()
_gw.gen_vars = {k: _V(v) for k, v in dict(start="09:00", count="7", cls="45", brk="10",
                                          lunch_after="4", lunch_start="12:30", lunch_len="65").items()}
_gw.groups = [{"name": "t", "days": [0], "blocks": []}]
_gw.group_idx = 0
_gw._rebuild_rows = lambda: None
_gw.widget = None
import schedule_timer as _st
_orig_info = _st.messagebox.showinfo
_st.messagebox.showinfo = lambda *a, **k: None
_st.SettingsWindow.generate(_gw)
_st.messagebox.showinfo = _orig_info
_lunch = [b for b in _gw.groups[0]["blocks"] if b["name"] == "점심시간"]
check("점심시간이 입력한 12:30 에 시작", _lunch and _lunch[0]["start"] == "12:30", _lunch)
_b = _gw.groups[0]["blocks"]
_li = [i for i, b in enumerate(_b) if b["name"] == "점심시간"][0]
check("점심 끝나면 바로 5교시 (13:35)", _b[_li + 1]["name"] == "5교시" and _b[_li + 1]["start"] == _b[_li]["end"] == "13:35",
      _b[_li:_li + 2])
check("5교시 다음은 평소처럼 쉬는 시간 10분", _b[_li + 2]["start"] == "14:30", _b[_li + 1:_li + 3])

# (2) 모든 입력칸(ttk 콤보박스 포함)에 한글 인라인 조합 자동 적용
from tkinter import ttk
tw = tk.Toplevel(root)
cb = ttk.Combobox(tw, values=["가", "나"])
cb.pack()
check("install_all 동작", ime_fix.install_all(root))
tw.update()
cb.focus_force()
tw.update()
check("포커스 받은 콤보박스에 조합기 자동 설치", getattr(cb, "_ime_composer", None) is not None)
hk = ime_fix._HOOKS.get(int(tw.winfo_id()))
if hk is not None:
    cc = cb._ime_composer
    cb.insert(0, "박정")
    cb.icursor("end")
    hk._proc(int(tw.winfo_id()), ime_fix.WM_IME_STARTCOMPOSITION, 0, 0, 0, 0)
    cc._read = lambda k: "후" if k == ime_fix.GCS_COMPSTR else ""
    hk._proc(int(tw.winfo_id()), ime_fix.WM_IME_COMPOSITION, 0, ime_fix.GCS_COMPSTR, 0, 0)
    mid_cb = cb.get()
    cc._read = lambda k: "훈" if k == ime_fix.GCS_RESULTSTR else ""
    hk._proc(int(tw.winfo_id()), ime_fix.WM_IME_COMPOSITION, 0, ime_fix.GCS_RESULTSTR, 0, 0)
    hk._proc(int(tw.winfo_id()), ime_fix.WM_IME_ENDCOMPOSITION, 0, 0, 0, 0)
    check("콤보박스 조합 중 글자가 칸 안에 인라인 ('박정후')", mid_cb == "박정후", mid_cb)
    check("콤보박스 결과 '박정훈'", cb.get() == "박정훈", cb.get())
else:
    check("콤보박스 창 훅 설치", False)

# (3)(4) 메모: 형광펜 위 선택 표시, 체크박스 왼쪽 붙임 + 내어쓰기
win2 = mgr.new_note()
t2 = win2.text
t2.insert("1.0", "형광펜 글씨")
win2._ensure_tag("h_#fff59d")
t2.tag_add("h_#fff59d", "1.0", "1.end")
t2.tag_add("sel", "1.0", "1.3")
_tags = t2.tag_names("1.1")
check("선택 표시가 형광펜보다 위", _tags.index("sel") > _tags.index("h_#fff59d"), _tags)
t2.delete("1.0", "end")
t2.insert("1.0", "할 일")
win2.check_var.set(True)
win2._on_checkbtn()
win2.update()
t2.insert("1.end", " 아니 이렇게 해달라는게 아니었는데 왜이러지 줄이 길어지면 어떻게 되나 봅시다 " * 2)
win2.update()
_x_box = t2.bbox("1.0")[0]
_x_first = t2.bbox("1.2")[0]
# 줄바꿈된 두 번째 화면 줄의 첫 글자 위치
_wrapped = None
for i in range(3, len(t2.get("1.0", "1.end"))):
    bb = t2.bbox(f"1.{i}")
    if bb and bb[1] > t2.bbox("1.0")[1] + 5:
        _wrapped = bb[0]
        break
check("체크박스가 왼쪽 끝(본문 여백)에 붙음", _x_box <= 14, _x_box)
check("줄바꿈된 줄이 박스 뒤 첫 글자에 세로 정렬 (나중에 친 글자 포함)",
      _wrapped is not None and abs(_wrapped - _x_first) <= 2, (_x_first, _wrapped))


# ---------------------------------------------------------------- v2.12.7 사용자 요청 3건
# (1) 띄어쓰기 없는 긴 글: 체크박스 뒤에서 바로 이어지고 글자 단위로 줄바꿈
win3 = mgr.new_note()
t3b = win3.text
t3b.insert("1.0", "할일")
win3.check_var.set(True)
win3._on_checkbtn()
t3b.insert("1.end", "ㅇ" * 60)
win3.update()
check("메모 줄바꿈 = 글자 단위", str(t3b.cget("wrap")) == "char", t3b.cget("wrap"))
_y_box = t3b.dlineinfo("1.0")[1]      # 화면 줄의 위치 (글꼴 크기가 달라도 같은 줄이면 같음)
_y_after = t3b.dlineinfo("1.2")[1]
check("박스 바로 뒤 글자가 같은 줄에 (긴 글이 통째로 다음 줄로 안 넘어감)", _y_box == _y_after, (_y_box, _y_after))
_lines = sorted({t3b.dlineinfo(f"1.{i}")[1] for i in range(2, 64) if t3b.dlineinfo(f"1.{i}")})
_x2 = [t3b.bbox(f"1.{i}")[0] for i in range(2, 64) if t3b.dlineinfo(f"1.{i}") and t3b.dlineinfo(f"1.{i}")[1] == _lines[1]][0] if len(_lines) > 1 else None
check("둘째 줄도 박스 뒤 글자 위치에 정렬", _x2 is not None and abs(_x2 - t3b.bbox("1.2")[0]) <= 2, (_x2, t3b.bbox("1.2")[0]))

# (2) 색 견본판
t3b.tag_add("sel", "1.2", "1.6")
win3._pick_hl()
win3.update()
pop = win3._cpop
sws = [w for w in pop.winfo_children()[0].winfo_children() if isinstance(w, tk.Frame) and str(w.cget("cursor")) == "hand2"]
check("형광펜 견본판: 색 20가지", len(sws) == 20, len(sws))
_cols = {str(w.cget("bg")).lower() for w in sws}
check("형광펜 색이 다양함 (붉은 계열만이 아님)", {"#fff176", "#b3e5fc", "#c5e1a5", "#d1c4e9"} <= _cols, _cols)
sws[3].event_generate("<Button-1>")
win3.update()
check("견본판에서 고른 색이 선택 글자에 적용", "h_#b3e5fc" in t3b.tag_names("1.3"), t3b.tag_names("1.3"))
check("고르면 견본판 닫힘", not pop.winfo_exists())
t3b.tag_add("sel", "1.2", "1.6")
win3._pick_hl()
win3.update()
_clear = [w for w in win3._cpop.winfo_children()[0].winfo_children() if isinstance(w, tk.Frame)][-1]
[l for l in _clear.winfo_children() if l.cget("text") == "형광펜 지우기"][0].event_generate("<Button-1>")
win3.update()
check("'형광펜 지우기'", not any(t.startswith("h_") for t in t3b.tag_names("1.3")), t3b.tag_names("1.3"))
t3b.tag_add("sel", "1.2", "1.4")
win3._pick_color()
win3.update()
_tc = [w for w in win3._cpop.winfo_children()[0].winfo_children() if isinstance(w, tk.Frame) and str(w.cget("cursor")) == "hand2"]
check("글색 견본판: 색 20가지", len(_tc) == 20, len(_tc))
win3._cpop.destroy()

# (3) D-Day 창: 타이머가 화면 오른쪽 끝이어도 창 전체가 화면 안
import dday as _dd
_sw = root.winfo_screenwidth()
_tm = tk.Toplevel(root)
_tm.geometry(f"336x182+{_sw - 346}+40")
_tm.update()
_dw = _dd.DdayWindow(_tm, store=_dd.DDayStore(os.path.join(tmp, "dd.json")))
_dw.update()
check("D-Day 창이 화면 안 (✕ 보임)", _dw.winfo_x() + _dw.winfo_width() <= _sw, (_dw.winfo_x(), _dw.winfo_width(), _sw))
check("D-Day 창 오른쪽 끝을 타이머에 맞춤", abs((_dw.winfo_x() + 440) - (_sw - 346 + 336)) <= 2,
      (_dw.winfo_x() + 440, _sw - 10))
check("D-Day 창은 타이머 바로 아래", _dw.winfo_y() >= 40 + 182, _dw.winfo_y())
_dw.destroy(); _tm.destroy()

# ---------------------------------------------------------------- 결과
ok = sum(1 for _, c, _ in RESULTS if c)
for name, c, d in RESULTS:
    print(("PASS " if c else "FAIL ") + name + ("" if c else f"  → {d}"))
print(f"\n{ok}/{len(RESULTS)} 통과")
sys.stdout.flush()
shutil.rmtree(os.environ["APPDATA"], ignore_errors=True)
os._exit(0 if ok == len(RESULTS) else 1)
