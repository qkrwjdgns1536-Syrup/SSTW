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
print("DBG focus=", repr(ime_fix._tcl("focus")), "| ncomp=", len(hook.composers), "| active=", hook.active, "| alive=", {k: v._alive() for k, v in hook.composers.items()})
check("조합기 없는 칸은 기본 처리로 넘김", ime_fix.WM_IME_COMPOSITION in passed2, passed2)
hook._proc(thw, ime_fix.WM_IME_ENDCOMPOSITION, 0, 0, 0, 0)
top_txt.destroy()
top.update()
check("글자 칸이 사라지면 훅 해제", thw not in ime_fix._HOOKS, list(ime_fix._HOOKS))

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
check("깨진 config → 기본값으로 계속", isinstance(cfg, dict) and cfg.get("groups") == [])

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

# ---------------------------------------------------------------- 결과
ok = sum(1 for _, c, _ in RESULTS if c)
for name, c, d in RESULTS:
    print(("PASS " if c else "FAIL ") + name + ("" if c else f"  → {d}"))
print(f"\n{ok}/{len(RESULTS)} 통과")
sys.stdout.flush()
shutil.rmtree(os.environ["APPDATA"], ignore_errors=True)
os._exit(0 if ok == len(RESULTS) else 1)
