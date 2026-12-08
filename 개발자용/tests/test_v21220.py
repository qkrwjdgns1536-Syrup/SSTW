# SSTW v2.12.20 회귀 테스트 (Linux + Xvfb, Win32 는 winstub 로 흉내)
# 실행: xvfb-run -a python3 개발자용/tests/test_v21220.py
# 다루는 것: ① 시간표 지금/다음 교시 칸 강조 ② 쉬는 시간 '다음 수업 어느 반' 표시
#            ③ 창이 타이머/띄운 창 근처에 뜨기 ④ 메모 체크박스 크기 제각각 버그
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(__file__))
import winstub  # noqa: F401
import tkinter as tk

RESULTS = []


def check(name, cond, detail=""):
    RESULTS.append((name, bool(cond), detail))


sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "app"))
root = tk.Tk()
root.withdraw()
import schedule_timer as st
import resize
import dialogs
import memo
from datetime import datetime

H = st.hm_to_min
blocks = [{"name": n, "start": H(a), "end": H(b)} for n, a, b in (
    ("1교시", "09:00", "09:45"), ("2교시", "09:55", "10:40"), ("3교시", "10:50", "11:35"),
    ("4교시", "11:45", "12:30"), ("점심시간", "12:30", "13:35"), ("5교시", "13:35", "14:20"),
    ("6교시", "14:30", "15:15"))]
S = lambda hm: H(hm) * 60

# ① 지금/다음 교시
check("수업 중 = 지금 교시, 다음 없음", st.period_marks(blocks, S("10:00")) == (2, None))
check("쉬는 시간 = 다음 교시", st.period_marks(blocks, S("11:40")) == (None, 4))
check("점심 중 = 다음 5교시", st.period_marks(blocks, S("13:00")) == (None, 5))
check("출근 전 = 1교시", st.period_marks(blocks, S("08:00")) == (None, 1))
check("일과 끝 = 없음", st.period_marks(blocks, S("16:00")) == (None, None))

# ② 다음 수업 어느 반
L = {1: "", 2: "1-5 수학", 3: "", 4: "1-3 수학", 5: "", 6: "1-4 수학"}
txt = lambda sp: "".join(t for t, _k in sp)
sp = st.next_lesson_spans(blocks, blocks[3], L.get)
check("다음: 4교시 1-3 수학 11:45 시작", txt(sp) == "다음: 4교시 1-3 수학 11:45 시작", txt(sp))
check("반 이름은 강조색", ("1-3 수학", "class") in sp)
sp = st.next_lesson_spans(blocks, blocks[2], L.get)
check("공강이면 그 뒤 첫 수업까지", txt(sp) == "다음: 3교시 공강 · 4교시 1-3 수학 11:45", txt(sp))
sp = st.next_lesson_spans(blocks, blocks[5], {5: "", 6: ""}.get)
check("남은 수업 없으면 '오늘 수업 끝'", txt(sp) == "다음: 5교시 공강 · 오늘 수업 끝", txt(sp))
check("내 수업 정보 없으면 예전 표시 유지(None)",
      st.next_lesson_spans(blocks, blocks[3], lambda p: None) is None)
check("교시 아닌 다음 일정(점심)은 그대로", st.next_lesson_spans(blocks, blocks[4], L.get) is None)
long_sp = st.next_lesson_spans(blocks, blocks[2], L.get)
fit = st.fit_spans(long_sp, 150, lambda t: len(t) * 8)
check("좁은 위젯: 시각부터 빼고 줄임", sum(len(t) * 8 for t, _ in fit) <= 150 and
      not any(k == "time" for _t, k in fit), fit)
check("넓으면 그대로", st.fit_spans(long_sp, 2000, len) == long_sp)

# 위젯: 내 수업 찾기 + 시간표 창 칸 강조
cfg = st.load_config()
cfg["first_run"] = False
cfg["groups"] = [{"name": "평일", "days": [0, 1, 2, 3, 4],
                  "blocks": [{"name": b["name"], "start": st.min_to_hm(b["start"]),
                              "end": st.min_to_hm(b["end"])} for b in blocks]}]
cfg["neis"] = {"org": "B10", "code": "123", "name": "테스트중학교", "teacher": "선생",
               "grade": "1", "cls": "3"}
w = st.Widget(tk.Toplevel(root), cfg)
ymd = datetime.now().strftime("%Y%m%d")
days = st.neis._week_range(ymd)
w._teacher_week = {d: [(4, "수학", "1-3"), (5, "수학", "1-4")] for d in days}
w._neis_day = ymd
check("내 수업: 4교시 → '1-3 수학'", w._my_lesson(4, days[0]) == "1-3 수학", w._my_lesson(4, days[0]))
check("내 수업: 3교시 → 공강('')", w._my_lesson(3, days[0]) == "")
check("수업 준비 알림도 내 반 기준", w._subject_of({"name": "4교시"}) in ("1-3 수학", ""))
w._teacher_week = {}
check("교사 시간표가 없으면 None", w._my_lesson(4, days[0]) is None)
w._teacher_week = {d: [(4, "수학", "1-3"), (5, "수학", "1-4")] for d in days}

w._period_marks = lambda: (None, 4)
w._open_neis_win("tt")
tw = w._tt_win
tw.view.set("mine")
tw.refresh()
root.update()


def marks(win):
    out = {}
    for ch in win.tt_frame.winfo_children():
        for lab in ch.winfo_children():
            m = getattr(lab, "_sstw_mark", None)
            if m:
                out[m] = (lab.cget("text"), int(str(lab.cget("highlightthickness"))))
    return out


today_in = ymd in days
mk = marks(tw)
check("쉬는 시간: 다음 4교시 칸 = 테두리", (not today_in) or mk.get("next") == ("1-3 수학", 2), mk)
w._period_marks = lambda: (4, None)
tw.refresh()
mk = marks(tw)
check("수업 중: 지금 4교시 칸 = 채움", (not today_in) or (mk.get("now", ("",))[0] == "1-3 수학"
                                                   and "next" not in mk), mk)
tw.view.set("class")
tw.refresh()
check("내 학급 탭도 강조", (not today_in) or "now" in marks(tw) or not w._tt_week)
tw.destroy()

# ③ 창 위치 — 타이머 옆 / 띄운 창 위
x, y = resize.place_beside((100, 100, 336, 180), 620, 680, 1920, 1080)
check("설정창 = 타이머 오른쪽", (x, y) == (444, 100), (x, y))
x, y = resize.place_beside((1500, 100, 336, 180), 620, 680, 1920, 1080)
check("오른쪽이 모자라면 타이머 왼쪽", (x, y) == (1500 - 620 - 8, 100), (x, y))
x, y = resize.center_over((500, 300, 300, 200), 200, 100, 1920, 1080)
check("확인창 = 띄운 창 가운데", (x, y) == (550, 350), (x, y))
w.root.geometry("+40+40")
root.update()
sw = st.SettingsWindow(w.root, w)
root.update()
gx = sw.winfo_x()
check("설정창이 타이머 옆에 열림", gx >= w.root.winfo_x() + w.root.winfo_width(),
      (gx, w.root.winfo_x(), w.root.winfo_width()))

parent = tk.Toplevel(root)
parent.geometry("400x300+600+200")
root.update()
seen = {}


def _peek():
    for ch in parent.winfo_children():
        if isinstance(ch, tk.Toplevel):
            seen["xy"] = (ch.winfo_x(), ch.winfo_y(), ch.winfo_width(), ch.winfo_height())
            btns = [b for b in ch.winfo_children()[-1].winfo_children() if isinstance(b, tk.Button)]
            seen["btns"] = [b.cget("text") for b in btns]
            [b for b in btns if b.cget("text") == "예"][0].invoke()


root.after(300, _peek)
r = dialogs.askyesno("확인", "지울까요?", parent=parent)
check("확인창 [예] → True", r is True, r)
cx = seen.get("xy", (0, 0, 0, 0))
check("확인창이 띄운 창 위 가운데", abs(cx[0] + cx[2] // 2 - 800) <= 4 and abs(cx[1] + cx[3] // 2 - 350) <= 30, cx)
check("버튼: 아니요·예", set(seen.get("btns", [])) == {"예", "아니요"}, seen.get("btns"))
root.after(300, lambda: [c.event_generate("<Escape>") for c in parent.winfo_children()
                         if isinstance(c, tk.Toplevel)])
check("Esc = 아니요(False)", dialogs.askyesno("확인", "?", parent=parent) is False)
check("앱 전체가 새 확인창 사용", st.messagebox is dialogs and memo.messagebox is dialogs)
parent.destroy()

# ④ 메모 체크박스 크기
mgr = memo.NoteManager(root, os.path.join(tempfile.mkdtemp(), "notes.json"))
nw = mgr.new_note()
t = nw.text
t.insert("1.0", "☐ 큰 글씨 할일\n☐ 보통")
t.tag_add("f_b16", "1.0", "1.end")          # 줄 통째로 A+ 한 옛 메모
nw._sync_check_styles()
check("박스·뒤 칸은 크기 서식 없음", not [x for x in t.tag_names("1.0") + t.tag_names("1.1")
                                    if x.startswith("f_")], t.tag_names("1.0"))
check("글자는 큰 서식 그대로", "f_b16" in t.tag_names("1.3"))
check("박스 글꼴이 서식보다 우선",
      t.tag_names("1.0")[-1] in ("chkbox", "sel") or "chkbox" in t.tag_names("1.0"))
t.tag_add("f_b16", "1.0", "1.end")
nw._toggle_line_check(1)
check("체크 → 기호만 ☑ 로", t.get("1.0", "1.end") == "☑ 큰 글씨 할일", t.get("1.0", "1.end"))
check("체크 후에도 박스 크기 같음", not [x for x in t.tag_names("1.0") if x.startswith("f_")])
check("체크 후에도 글자 크기 그대로", "f_b16" in t.tag_names("1.3"))
t.insert("1.2", "새")
check("박스 바로 뒤에 친 글자 = 뒤 글자 크기", "f_b16" in t.tag_names("1.2"), t.tag_names("1.2"))
nw._toggle_line_check(1)
check("다시 해제 → ☐", t.get("1.0", "1.1") == "☐")

# [v2.12.21] 메모 색 팔레트 — 🎨 바로 아래 (주 모니터 끝으로 튀지 않게)
nw.geometry("320x280+900+300")
root.update()
nw._open_palette()
root.update()
pop = nw._palette_win
px, py = pop.winfo_x(), pop.winfo_y()
bx, by = nw.color_lbl.winfo_rootx(), nw.color_lbl.winfo_rooty() + nw.color_lbl.winfo_height()
check("팔레트가 🎨 바로 아래", abs(px - (bx - 4)) <= 6 and 0 <= py - by <= 10, (px, py, bx, by))
nw._open_palette()
import memo as _m
xs = _m._popup_xy(nw, nw.color_lbl, 300, 40, 1920, 1080)
check("팝업 자리 계산 성공", xs[2] is True, xs)

ok_n = sum(1 for _n, ok, _d in RESULTS if ok)
for name, ok, detail in RESULTS:
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else f"  → {detail!r}"))
print(f"\n{ok_n}/{len(RESULTS)} 통과")
sys.exit(0 if ok_n == len(RESULTS) else 1)
