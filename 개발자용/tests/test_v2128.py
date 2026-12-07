# SSTW v2.12.8 회귀 테스트 (Linux + Xvfb, Win32 는 winstub 로 흉내)
# 실행: xvfb-run -a python3 개발자용/tests/test_v2128.py
# 다루는 것: ① 컴시간알리미 .Gwa 읽기(학교망 차단 해소) ② 업데이트가 '완료'에 갇히던 버그
#            ③ 하루 자동 생성(점심 규칙·확인·되돌리기·출근/퇴근 유지) ④ [적용] 시 교사 정보 유지
import datetime
import os
import struct
import sys
import tempfile
import zipfile

sys.path.insert(0, os.path.dirname(__file__))
import winstub  # noqa: F401
import tkinter as tk

RESULTS = []


def check(name, cond, detail=""):
    RESULTS.append((name, bool(cond), detail))


root = tk.Tk()
root.withdraw()


# ---------------------------------------------------------------- ① 컴시간알리미 .Gwa
def _ole(d):
    return float((d - datetime.date(1899, 12, 30)).days)


def make_gwa(path, monday0, nweeks=3):
    """실측 형식 그대로의 가짜 .Gwa — 2개 학년 × 2개 반, 학년 간격 30 (기본) / 60 (주별)."""
    teachers = ["", "김수학", "이국어", "박과학"]
    subjects = ["", "수학^수학", "국어^국어", "과학^과학A"]
    stride = 30

    def cell(sub, t):
        return sub * 1000 + t

    base = [0] * (stride * 1 + 2) * 63        # 학년 2 · 반 2 → 마지막 칸 (1*30+1)
    def put(arr, ent, yo, p, v):
        arr[ent * 63 + p * 7 + yo] = v
    # 기본: 1-1 월1 수학(김), 1-2 월2 국어(이), 2-1 화3 과학(박), 2-2 금1 수학(김)
    put(base, 0, 1, 1, cell(1, 1))
    put(base, 1, 1, 2, cell(2, 2))
    put(base, stride + 0, 2, 3, cell(3, 3))
    put(base, stride + 1, 5, 1, cell(1, 1))
    per_week = (stride * 2 * 2) * 63              # 학년 2개 × 60칸
    day = [0] * (per_week * nweeks)
    for w in range(nweeks):
        for (g, c, yo, p, v) in ((1, 1, 1, 1, cell(1, 1)), (1, 2, 1, 2, cell(2, 2)),
                                 (2, 1, 2, 3, cell(3, 3)), (2, 2, 5, 1, cell(1, 1))):
            e = (g - 1) * stride * 2 + (c - 1) * 2
            day[w * per_week + e * 63 + p * 7 + yo] = v
            day[w * per_week + (e + 1) * 63 + p * 7 + yo] = 291 + 1000   # 홀수 칸(특별실) — 무시돼야 함
    # 2주차: 김수학 교체 — 1-1 월1 → 월3 으로 이동 (변경 표시 대상)
    e = 0
    day[1 * per_week + e * 63 + 1 * 7 + 1] = 0
    day[1 * per_week + e * 63 + 3 * 7 + 1] = cell(1, 1)
    wk = bytearray()
    for w in range(nweeks):
        rec = bytearray(1452)
        rec[0:2] = struct.pack("<H", w + 1)
        rec[2:10] = struct.pack("<d", _ole(monday0 + datetime.timedelta(days=7 * w)))
        wk += rec
    files = {
        "교사명.kim": "^".join(teachers).encode("cp949"),
        "과목명.kim": "$".join(subjects).encode("cp949"),
        "기본학급시간표.kim": struct.pack("<%di" % len(base), *base),
        "dayhour.kim": struct.pack("<%di" % len(day), *day),
        "주간일자.kim": bytes(wk),
        "cfg2.kim": "저장일=2026-12-04 14:40:35\r\n".encode("cp949"),
    }
    write_zip_cp949(path, files)


def write_zip_cp949(path, files):
    """실제 .Gwa 처럼 파일 이름을 CP949 바이트로 기록한 zip (UTF-8 플래그 없음)."""
    import zlib
    out, central = bytearray(), bytearray()
    for n, data in files.items():
        nb = n.encode("cp949")
        co = zlib.compressobj(6, zlib.DEFLATED, -15)
        comp = co.compress(data) + co.flush()
        crc = zlib.crc32(data) & 0xFFFFFFFF
        off = len(out)
        out += struct.pack("<4sHHHHHIIIHH", b"PK\x03\x04", 20, 0, 8, 0, 0, crc,
                           len(comp), len(data), len(nb), 0) + nb + comp
        central += struct.pack("<4sHHHHHHIIIHHHHHII", b"PK\x01\x02", 20, 20, 0, 8, 0, 0, crc,
                               len(comp), len(data), len(nb), 0, 0, 0, 0, 0, off) + nb
    cd_off = len(out)
    out += central + struct.pack("<4sHHHHIIH", b"PK\x05\x06", 0, 0, len(files), len(files),
                                 len(central), cd_off, 0)
    with open(path, "wb") as f:
        f.write(bytes(out))
    # 표준 zip 도구로도 열리는지 (형식 자체 검증)
    assert len(zipfile.ZipFile(path).namelist()) == len(files)


import alrimi
import comci

tmp = tempfile.mkdtemp()
gdir = os.path.join(tmp, "알림이", "dat")
os.makedirs(gdir)
gpath = os.path.join(gdir, "2026_2_testschool.Gwa")
mon0 = datetime.date(2026, 11, 23)
make_gwa(gpath, mon0)

check("zipfile 없이 풀기 — 이름 CP949", set(alrimi._unzip(open(gpath, "rb").read())) >= {"교사명.kim", "dayhour.kim"})
d = alrimi.load(gpath, datetime.date(2026, 11, 25))
check("주 선택 — 수요일 → 그 주 월요일", d["OOR450"] == "2026-11-23", d["OOR450"])
check("학급 수 자동 파악", d["학급수"] == [0, 2, 2], d["학급수"])
check("저장일 표시", d["_saved"] == "2026-12-04 14:40", d["_saved"])
m, week, mine = comci.teacher_week(d, "김수학")
check("교사 이름으로 주간 시간표", m == ["김수학"] and sorted(week["20261123"]) == [(1, "수학", "1-1")]
      and week["20261127"] == [(1, "수학", "2-2")], week)
check("2학년 이상도 읽힘 (예전엔 1~3학년 고정)", ("2", "2", "수학") in mine, mine)
check("특별실 칸(홀수)은 무시", sum(len(r) for r in week.values()) == 2, week)
d2 = alrimi.load(gpath, datetime.date(2026, 11, 30))
_m, w2, _ = comci.teacher_week(d2, "김수학")
check("교체 수업 반영 (월3)", (3, "수학", "1-1") in w2.get("20261130", []), w2)
check("기본 시간표와 다른 교시 = 변경 표시", ("20261130", 3) in comci.changed_week(d2, "김수학"),
      comci.changed_week(d2, "김수학"))
d3 = alrimi.load(gpath, datetime.date(2026, 12, 13))     # 일요일 → 다음 주 (12/14 — 학기 밖)
check("일요일은 다음 주", d3["OOR450"] == "2026-12-14", d3["OOR450"])
check("학기 밖이면 기본 시간표 + in_range False", d3["_in_range"] is False and
      comci.teacher_week(d3, "김수학")[1].get("20261214") == [(1, "수학", "1-1")])
check("과목은 짧은 이름", "과학A" in d["SER497"], d["SER497"])

os.environ["ProgramFiles(x86)"] = tmp
os.environ["ProgramFiles"] = os.path.join(tmp, "none")
check("Program Files 아래 알림이\\dat 에서 자동으로 찾음", alrimi.find_files() == [gpath], alrimi.find_files())
check("fetch_best — 이 PC 자료 우선 (네트워크 안 씀)",
      comci.fetch_best(12345).get("_source") == "alrimi" and comci.LAST_SOURCE == "alrimi")
_net = []
_orig_ft = comci.fetch_timetable
comci.fetch_timetable = lambda code, week=1: _net.append(code) or {"AUD886": ["", "웹"]}
_orig_local = comci._local
comci._local = lambda: None
check("PC 자료가 없으면 웹으로", comci.fetch_best(777).get("AUD886") == ["", "웹"] and _net == [777])
try:
    comci.fetch_best("alrimi")
    check("알리미 코드인데 파일이 없으면 오류", False)
except RuntimeError:
    check("알리미 코드인데 파일이 없으면 오류", True)
comci._local = _orig_local
comci.fetch_timetable = _orig_ft

# 웹 요청은 브라우저 User-Agent 로
import updater
seen = {}
updater_urlopen = updater._urlopen
comci._urlopen = lambda url, **k: seen.update(k) or b""
try:
    comci._session(force=True)
except Exception:
    pass
check("컴시간 웹 요청 = 브라우저 User-Agent (첫 페이지 8초 — 막힌 학교망에서 오래 안 기다림)",
      "Mozilla/5.0" in (seen.get("agent") or "") and seen.get("timeout_ms") == 8000, seen)

# [v2.12.10] 학교코드(서버) 먼저 → 안 되면 PC 자료, 실패하면 10분간 바로 PC 자료
comci._WEB["down_until"] = 0
_net.clear()
comci.fetch_timetable = lambda code, week=1: _net.append(code) or {"AUD886": ["", "웹"]}
check("학교코드가 있으면 서버 먼저 (PC 자료가 있어도)",
      comci.fetch_best(38707).get("AUD886") == ["", "웹"] and comci.LAST_SOURCE == "web" and _net == [38707])
def _boom(code, week=1):
    _net.append(code)
    raise RuntimeError("blocked")
comci.fetch_timetable = _boom
_net.clear()
check("서버 실패 → PC 자료로", comci.fetch_best(38707).get("_source") == "alrimi" and comci.web_down())
comci.fetch_best(38707)
check("실패 후 10분 동안은 서버를 다시 기다리지 않음", _net == [38707], _net)
# [v2.12.16] 서버 '이번 주'가 화면 주와 다르면(토요일 등) 맞는 주를 다시 요청, 없으면 PC 자료
comci._WEB["down_until"] = 0
_today_mon = comci.target_monday()
_next_mon = (datetime.date.fromisoformat(_today_mon) + datetime.timedelta(days=7)).isoformat()
_wk_calls = []
def _weeks(code, week=1):
    _wk_calls.append(week)
    return {"AUD886": ["", "웹"], "OOR450": _next_mon if week == 1 else _today_mon}
comci.fetch_timetable = _weeks
_j, _ok = comci.fetch_week_matched(95021)
check("서버가 다음 주를 주면 다른 주 번호로 다시 요청해 이번 주를 받음",
      _ok and _j["OOR450"] == _today_mon and _wk_calls[:2] == [1, 0], (_ok, _wk_calls))
comci.fetch_timetable = lambda code, week=1: {"AUD886": ["", "웹"], "OOR450": _next_mon}
_orig_local2 = comci._local
comci._local = lambda: {"AUD886": ["", "PC"], "OOR450": _today_mon, "_source": "alrimi"}
check("서버에 이번 주가 없으면 이번 주가 있는 PC 자료로", comci.fetch_best(95021)["AUD886"] == ["", "PC"])
comci._local = _orig_local2
comci._WEB["down_until"] = 0
comci.fetch_timetable = _orig_ft
check("교체로 빠진 칸도 변경 (월1 → 월3 이동: 월1·월3 둘 다)",
      {("20261130", 1), ("20261130", 3)} <= comci.changed_week(d2, "김수학"), comci.changed_week(d2, "김수학"))


# ---------------------------------------------------------------- ② 업데이트
import schedule_timer as st

said = []
updater.latest_release = lambda token=None: {"version": "9.9.9", "tag": "v9.9.9", "asset_id": None, "body": ""}
updater.download_asset = lambda tag, dest, token=None: None
updater.LAST_ERROR = "다운로드 실패 — 테스트"
st.save_config = lambda c: None
cfg_u = {"updated_to": "9.9.9"}
st._update_cache.clear()
done = []
_orig_thread = st.threading.Thread


class _SyncThread:
    def __init__(self, target=None, daemon=None):
        self.t = target

    def start(self):
        self.t()


st.threading.Thread = _SyncThread
st.run_update_check(root, cfg_u, status_cb=said.append)
root.update()
check("옛 updated_to 만으로 '완료'라고 하지 않음 (다시 받으러 감)",
      said and "완료" not in said[-1] and "다운로드" in said[-1], said)
check("적용 안 된 updated_to 기록은 지움", "updated_to" not in cfg_u, cfg_u)
said.clear()
st._update_cache["applied"] = "9.9.9"
st.run_update_check(root, {}, status_cb=said.append)
root.update()
check("이번 실행에서 실제로 교체했으면 '재시작하면 적용'", said and "재시작하면 적용" in said[-1], said)
st._update_cache.clear()

# apply_now: 교체 실패면 updated_to 를 남기지 않는다
updater.download_asset = lambda tag, dest, token=None: "/tmp/x.exe"
_orig_apply = updater.apply_update
updater.apply_update = lambda p: False
cfg_f = {}
said.clear()
st.run_update_check(root, cfg_f, status_cb=said.append, prompt=False)
root.update()
check("교체 실패 → updated_to 저장 안 함 + 실패 안내", "updated_to" not in cfg_f and said and "실패" in said[-1],
      (cfg_f, said))
st.threading.Thread = _orig_thread
st._update_cache.clear()
updater.apply_update = _orig_apply

# 새 프로세스는 '--after-update' 로 시작
calls = []
_orig_popen = updater.subprocess.Popen
updater.subprocess.Popen = lambda args, **k: calls.append(args)
src = os.path.join(tmp, "new.exe")
with open(src, "wb") as f:
    f.write(b"MZ" + b"x" * 1_100_000)
cur = os.path.join(tmp, "SSTW.exe")
with open(cur, "wb") as f:
    f.write(b"MZ" + b"old" * 400_000)
_old_exe, _old_frozen = sys.executable, getattr(sys, "frozen", None)
sys.executable, sys.frozen = cur, True
ok = updater.apply_update(src)
sys.executable = _old_exe
if _old_frozen is None:
    del sys.frozen
updater.subprocess.Popen = _orig_popen
check("교체 성공 + 새 버전은 --after-update 로 실행", ok and calls and calls[0][1:] == ["--after-update"], calls)
check("교체된 파일이 새 버전", open(cur, "rb").read() == open(src, "rb").read())


# [v2.12.9] 실행 중 exe 이름 바꾸기가 막힌 PC (보안 프로그램) → 꺼진 뒤 바꿔 끼우는 도우미
with open(cur, "wb") as f:
    f.write(b"MZ" + b"old" * 400_000)
calls.clear()
_orig_rename, _orig_sleep = updater.os.rename, __import__("time").sleep
def _deny(a, b):
    if a == cur:
        raise PermissionError("locked by AV")
    return _orig_rename(a, b)
updater.os.rename = _deny
__import__("time").sleep = lambda s: None
updater.subprocess.Popen = lambda args, **k: calls.append(args)
os.environ["TEMP"] = tmp
sys.executable, sys.frozen = cur, True
ok2 = updater.apply_update(src)
sys.executable = _old_exe
if _old_frozen is None:
    del sys.frozen
updater.os.rename, __import__("time").sleep = _orig_rename, _orig_sleep
updater.subprocess.Popen = _orig_popen
_script = os.path.join(tmp, "sstw_update", "sstw_swap.cmd")
_txt = open(_script, encoding="utf-8").read() if os.path.exists(_script) else ""
check("이름 바꾸기가 막혀도 도우미로 교체 예약 (True)", ok2 and calls and calls[0][:2] == ["cmd", "/c"], calls)
check("도우미: 옛 exe 를 비키고 새 exe 를 넣은 뒤 다시 실행", f'move /y "{cur}.new" "{cur}"' in _txt
      and f'start "" "{cur}"' in _txt and "chcp 65001" in _txt, _txt[:300])

_src_up = open(updater.__file__, encoding="utf-8").read()
check("fsync 는 쓰기로 연 파일에만 (읽기 전용 fsync = Windows Errno 9)",
      'open(staged, "rb") as f:\n            os.fsync' not in _src_up and "def stage_copy" in _src_up)

# [v2.12.18] 새 SSTW 실행 시 PyInstaller 환경 변수 제거 (옛 임시 폴더 빌려 쓰기 방지)
os.environ["_PYI_APPLICATION_HOME_DIR"] = r"C:\T\_MEI1"
os.environ["_MEIPASS2"] = r"C:\T\_MEI1"
_env = updater.clean_env()
check("새 SSTW 환경: _PYI_/_MEIPASS 제거 + PYINSTALLER_RESET_ENVIRONMENT",
      "_PYI_APPLICATION_HOME_DIR" not in _env and "_MEIPASS2" not in _env
      and _env.get("PYINSTALLER_RESET_ENVIRONMENT") == "1")
_kw = {}
updater.subprocess.Popen = lambda args, **k: _kw.update(k)
updater._spawn_hidden(["x.exe", "--after-update"])
updater.subprocess.Popen = _orig_popen
check("도우미·새 버전 실행에 깨끗한 환경 전달", "_PYI_APPLICATION_HOME_DIR" not in (_kw.get("env") or {"_PYI_APPLICATION_HOME_DIR": 1})
      and _kw.get("stdin") is not None, _kw.keys())
del os.environ["_PYI_APPLICATION_HOME_DIR"], os.environ["_MEIPASS2"]

# ---------------------------------------------------------------- ③ 하루 자동 생성
blocks = st.build_day_blocks(9 * 60, 7, 45, 10, 4, 65)
names = [b["name"] for b in blocks]
lunch = blocks[names.index("점심시간")]
check("점심 = 4교시 끝난 즉시 12:30", blocks[names.index("4교시")]["end"] == "12:30" and lunch["start"] == "12:30",
      blocks)
check("점심 65분 → 5교시 13:35 바로 시작", blocks[names.index("5교시")]["start"] == "13:35" == lunch["end"])
check("5교시 뒤는 쉬는 시간 10분 (6교시 14:30)", blocks[names.index("6교시")]["start"] == "14:30")
check("점심 없음(0)", "점심시간" not in [b["name"] for b in st.build_day_blocks(540, 6, 45, 10, 0, 65)])

old = [{"name": "출근", "start": "08:30", "end": "08:40"},
       {"name": "조회시간", "start": "08:40", "end": "08:50"},
       {"name": "1교시", "start": "09:00", "end": "09:45"},
       {"name": "점심시간", "start": "12:30", "end": "13:35"},
       {"name": "방과후", "start": "14:00", "end": "15:00"},
       {"name": "퇴근", "start": "16:10", "end": "16:30"}]
merged, kept = st.merge_generated(old, blocks)
check("출근·조회·퇴근 유지, 교시/점심/겹치는 일정은 교체",
      [b["name"] for b in kept] == ["출근", "조회시간", "퇴근"] and merged[0]["name"] == "출근"
      and merged[-1]["name"] == "퇴근" and sum(1 for b in merged if b["name"] == "점심시간") == 1, merged)

# 설정창 실물로: 확인 → 만들기 → 되돌리기
cfg = st.load_config()
cfg["first_run"] = False
cfg["groups"] = [{"name": "월/수/금 시간표", "days": [0, 2, 4],
                  "blocks": [dict(b) for b in old]}]
w = st.Widget(tk.Toplevel(root), cfg)
sw = st.SettingsWindow(w.root, w)
root.update()
asked = []
st.messagebox.askyesno = lambda *a, **k: asked.append(a) or False
st.messagebox.showinfo = lambda *a, **k: None
errs = []
st.messagebox.showerror = lambda *a, **k: errs.append(a)
before = [dict(b) for b in sw.groups[sw.group_idx]["blocks"]]
sw.generate()
check("덮어쓰기 전에 확인 창 (아니오 → 그대로)", asked and sw.groups[sw.group_idx]["blocks"] == before,
      asked[-1] if asked else None)
check("확인 창에 그룹 이름과 남길 일정 안내", asked and "월/수/금 시간표" in asked[-1][1] and "출근" in asked[-1][1],
      asked[-1] if asked else None)
st.messagebox.askyesno = lambda *a, **k: True
sw.generate()
rows = sw._collect_rows()
check("만들기 후 출근·퇴근 그대로", rows[0]["name"] == "출근" and rows[-1]["name"] == "퇴근", rows)
check("되돌리기 버튼 켜짐", str(sw._gen_undo_btn.cget("state")) == "normal")
sw.undo_generate()
rows = sw._collect_rows()
check("되돌리기 → 원래 일정", [r["name"] for r in rows] == [b["name"] for b in old], rows)
check("되돌린 뒤 버튼 꺼짐", str(sw._gen_undo_btn.cget("state")) == "disabled")
sw.gen_vars["count"].set("abc")
sw.generate()
check("잘못된 값 → 어느 칸인지 안내 (내부 오류 문구 X)", errs and "교시 수" in errs[-1][1]
      and "invalid literal" not in errs[-1][1], errs[-1] if errs else None)
sw.gen_vars["count"].set("7")
check("'점심 시작 시각' 칸 없음", "lunch_start" not in sw.gen_vars)


# ---------------------------------------------------------------- ④ 학교 정보: 알리미 + [적용]
local = alrimi.load_best()
check("이 PC 자료 찾음", local is not None and local.get("_source") == "alrimi")
h, data = sw._comci_cached({"code": "7041263", "name": "테스트중학교", "org": "B10"})
check("학교를 골라도 네트워크 없이 PC 자료로 준비", h["code"] == "alrimi" and data.get("AUD886"), h)
check("학교코드 칸 표시 '알리미'", st._code_label("alrimi") == "알리미" and st._code_label(38707) == "38707")
sw.school_code_var.set("알리미")
check("코드 칸 '알리미' → PC 자료 항목", sw._picked_school()["code"] == "alrimi")

# [적용] 시 교사 정보 유지 (학교를 목록에서 고른 상태)
w.cfg["neis"] = {"name": "테스트중학교", "org": "B10", "code": "7041263", "kind": "중학교",
                 "teacher": "김수학", "teacher_raw": "김수학", "comci_school": "alrimi"}
sw._school_hits = [{"org": "B10", "code": "7041263", "kind": "중학교", "name": "테스트중학교",
                    "region": "서울"}]
sw.school_combo.config(values=["테스트중학교 - 서울"], state="readonly")
sw.school_combo.current(0)
sw._teacher_var.set("김수학")
sw.school_var.set("테스트중학교")
sw.save()
ne = w.cfg.get("neis") or {}
check("학교를 고른 채 [적용]해도 교사 이름·컴시간 정보 유지",
      ne.get("teacher") == "김수학" and ne.get("comci_school") == "alrimi", ne)

# [v2.12.10] 설정: 학교코드 먼저, 안 되면 알리미
sw._comci_cache = None
comci._WEB["down_until"] = 0
sw._comci_web = lambda school, known=None: ({"code": 38707, "name": "테스트중학교", "region": "서울"},
                                           {"AUD886": ["", "김수학"], "_source": "web"})
h, data = sw._comci_cached({"code": "7041263", "name": "다른중학교", "org": "B10", "region": "서울특별시"})
check("설정: 서버에서 학교코드를 찾으면 그 코드로", h["code"] == 38707 and data["_source"] == "web", h)
sw._comci_cache = None
def _fail(*a, **k):
    raise RuntimeError("blocked")
sw._comci_web = _fail
w.cfg["neis"] = {"name": "테스트중학교", "comci_school": 38707}
h, data = sw._comci_cached({"code": "7041263", "name": "테스트중학교", "org": "B10"})
check("서버가 막히면 PC 자료 + 알고 있던 학교코드 유지", data.get("_source") == "alrimi" and h["code"] == 38707, h)
sw._comci_cache = None
comci._WEB["down_until"] = 0
h, data = sw._comci_cached({"code": "9999999", "name": "다른중학교", "org": "B10"})
check("다른 학교를 고르면 예전 학교코드를 쓰지 않음", h["code"] == "alrimi", h)
comci._WEB["down_until"] = 0
sw._last_comci_code = "alrimi"
sw._mine_items = [("1", "1", "수학")]
sw._reset_mine_if_school_changed(38707)
check("같은 학교를 PC 자료 ↔ 서버로 읽어도 내 수업 유지", sw._mine_items == [("1", "1", "수학")])
check("학교코드 칸: 숫자 코드 표시", st._code_label(38707) == "38707")

# ---------------------------------------------------------------- ⑤ v2.12.9 다시 실행 → 창이 사라지던 버그
_calls = []
_orig_deic = w.root.deiconify
w.root.deiconify = lambda: _calls.append("deiconify")
w.bring_to_front()
w.root.update()
w.root.deiconify = _orig_deic
check("이미 보이는 위젯엔 deiconify(=SW_SHOWNORMAL)를 보내지 않음 (사라짐 방지)",
      _calls == [] and w.root.winfo_viewable() == 1, _calls)
class _FakeCircle:                      # 동그라미 창은 Windows 전용 투명 기능을 써서 흉내
    def __init__(self, *a, **k): pass
    def destroy(self): pass
    def set_pinned(self, p): pass
st.CollapseCircle = _FakeCircle
w.collapse()
w.root.update()
w.bring_to_front()
w.root.update()
check("동그라미로 접혀 있어도 펼쳐서 보임", w._circle is None and w.root.winfo_viewable() == 1)
_src = open(st.__file__, encoding="utf-8").read()
_si = _src[_src.index("def _single_instance"):_src.index("def main()")]
check("중복 실행 시 바깥에서 무조건 SW_RESTORE 를 보내지 않음 (최소화일 때만)",
      "IsIconic" in _si and "_signal_show(k32)" in _si)

# [v2.12.13] [적용] 시 값이 그대로면 투명도·항상 위를 다시 적용하지 않음
_ap = []
_o1, _o2 = w.apply_transparency, w.apply_pin
w.apply_transparency = lambda: _ap.append("alpha")
w.apply_pin = lambda: _ap.append("pin")
w._applied_alpha = float(sw.alpha_var.get())
w._applied_pin = w.cfg.get("widget_pinned", True)
sw.save()
check("학교 정보만 저장 → 위젯 창 재적용 없음", _ap == [], _ap)
sw.alpha_var.set(0.8)
sw.save()
check("투명도를 바꿨으면 그때만 재적용", _ap == ["alpha"], _ap)
w.apply_transparency, w.apply_pin = _o1, _o2
check("결과 표시: 학교 · 학교코드", st._where({"code": 95021, "name": "학교코드 95021", "region": ""}, "신길중학교")
      == "신길중학교 · 학교코드 95021", st._where({"code": 95021, "name": "학교코드 95021"}, "신길중학교"))

# [v2.12.18] 업데이트 직후(--after-update)면 깨끗한 환경으로 한 번 다시 시작
_sp = []
_orig_sp = st.subprocess.Popen if hasattr(st, "subprocess") else None
import subprocess as _subp
_orig_subp_popen = _subp.Popen
_subp.Popen = lambda args, **k: _sp.append((args, k))
_argv = sys.argv
sys.argv = ["SSTW.exe", "--after-update"]
sys.frozen = True
r1 = st._respawn_clean_if_needed()
os.environ["SSTW_RESPAWNED"] = "1"
r2 = st._respawn_clean_if_needed()
del os.environ["SSTW_RESPAWNED"]
sys.argv = ["SSTW.exe"]
r3 = st._respawn_clean_if_needed()
del sys.frozen
sys.argv = _argv
_subp.Popen = _orig_subp_popen
check("업데이트 직후 → 깨끗한 환경으로 다시 시작 (한 번만)", r1 and not r2 and not r3 and len(_sp) == 1
      and _sp[0][1]["env"].get("SSTW_RESPAWNED") == "1", (r1, r2, r3, len(_sp)))

# [v2.12.18] 지난 SSTW 임시 폴더 정리 — 표시가 있는 폴더만
_tb = os.path.join(tmp, "meitest")
for n, mark in (("_MEIself", True), ("_MEIold", True), ("_MEIother", False)):
    os.makedirs(os.path.join(_tb, n, "_tcl_data"), exist_ok=True)
    open(os.path.join(_tb, n, "_tcl_data", "x.tcl"), "w").close()
    if mark:
        open(os.path.join(_tb, n, st._MEI_MARK), "w").close()
sys._MEIPASS = os.path.join(_tb, "_MEIself")
st._cleanup_stale_mei()
del sys._MEIPASS
check("SSTW 표시가 있는 지난 임시 폴더만 지움 (다른 앱 폴더·지금 폴더는 유지)",
      not os.path.exists(os.path.join(_tb, "_MEIold")) and os.path.exists(os.path.join(_tb, "_MEIother"))
      and os.path.exists(os.path.join(_tb, "_MEIself", st._MEI_MARK)))

# [v2.12.18] 메모: 누름 없이 놓기만 와도 오류 없음 (crash.log '_dx')
import memo as _memo
class _E: x_root = 10; y_root = 10
_n = _memo.StickyNote.__new__(_memo.StickyNote)
try:
    _memo.StickyNote._drag_end(_n, _E())
    _memo.StickyNote._drag_move(_n, _E())
    check("메모 끌기: _dx 없이 놓기/끌기 이벤트도 안전", True)
except AttributeError as ex:
    check("메모 끌기: _dx 없이 놓기/끌기 이벤트도 안전", False, ex)

# [v2.12.18] 메모: 새 글자가 앞 글자 서식을 이어받음 (9pt 줄에 입력하면 커지던 문제)
_nt = _memo.StickyNote.__new__(_memo.StickyNote)
_top = tk.Toplevel(root)
_nt.tk = _top.tk
_nt.text = tk.Text(_top)
_nt.text.pack()
for _t in ("f_n9", "f_b13", "chkbox", "ime_comp"):
    _nt.text.tag_configure(_t)
_nt.text.insert("1.0", "작은글씨\n")
_nt.text.tag_add("f_n9", "1.0", "1.4")
_nt._install_fmt_inherit()
_nt.text.insert("1.4", "가")
check("서식 줄 끝에 입력한 글자 = 앞 글자 크기 이어받음", "f_n9" in _nt.text.tag_names("1.4"), _nt.text.tag_names("1.4"))
_nt.text.insert("1.2", "나", "ime_comp")
check("한글 조합 중 글자(태그 지정)도 서식 이어받음 + 조합 태그 유지",
      {"f_n9", "ime_comp"} <= set(_nt.text.tag_names("1.2")), _nt.text.tag_names("1.2"))
_nt.text.tk.eval("%s insert 1.0 x" % str(_nt.text))      # Tk 내부 바인딩처럼 Tcl 로 직접
check("맨 앞 입력은 다음 글자 서식", "f_n9" in _nt.text.tag_names("1.0"))
_nt.text.insert("2.0", "☐ ")
check("체크박스 기호는 서식을 이어받지 않음", "f_n9" not in _nt.text.tag_names("2.0"))
check("다른 명령(get/delete 등)은 그대로", _nt.text.get("1.0", "1.3") == "x작은")
_top.destroy()

# ---------------------------------------------------------------- [v2.12.19] 메모 되돌리기 (서식 포함)
_mdir = tempfile.mkdtemp()
_mgr = _memo.NoteManager(root, os.path.join(_mdir, "notes.json"))
_w = _mgr.new_note()
_t = _w.text
_memo.HIST_GAP = -1.0                     # 테스트: 입력마다 한 단계
def _typed(txt, at="end-1c"):
    _t.insert(at, txt); _w._hist_sync()
def _state():
    return _t.get("1.0", "end-1c"), [x[2] for x in _w._collect_spans()]
_typed("하늘")
_typed("바다")
check("기본 Tk undo 끔 (서식과 엇갈리지 않게)", str(_t.cget("undo")) in ("0", "False"))
check("되돌릴 게 있으면 ↶ 진하게", str(_w.undo_btn.cget("fg")) == _memo.NOTE_MUTE, _w.undo_btn.cget("fg"))
check("다시 실행할 게 없으면 ↷ 흐리게", str(_w.redo_btn.cget("fg")) != _memo.NOTE_MUTE)
_t.tag_add("sel", "1.0", "1.2")
_w._set_hl("1.0", "1.2", "#fff176")
check("형광펜 칠해짐", "h_#fff176" in _t.tag_names("1.0"))
_w._undo()
check("형광펜 뒤 Ctrl+Z → 형광펜만 사라지고 글자는 그대로 (사용자 실측 버그)",
      _state() == ("하늘바다", []), _state())
_w._redo()
check("Ctrl+Shift+Z → 형광펜 다시", "h_#fff176" in _t.tag_names("1.0") and _t.get("1.0", "end-1c") == "하늘바다")
_w._undo()
_t.tag_add("sel", "1.2", "1.4")
_w._toggle_bold()
check("굵게 적용", any(x.startswith("f_b") for x in _t.tag_names("1.2")))
check("새 작업 하면 다시 실행 목록 비움", not _w._redo_stack)
_w._bump_size(1)
_w._undo()
check("크기 되돌리기 → 굵게 상태로", any(x.startswith("f_b") for x in _t.tag_names("1.2")), _t.tag_names("1.2"))
_w._undo()
check("굵게 되돌리기", not any(x.startswith("f_b") for x in _t.tag_names("1.2")), _t.tag_names("1.2"))
_w._set_color("1.0", "1.4", "#e53935")
_w._undo()
check("글색 되돌리기", not any(x.startswith("c_") for x in _t.tag_names("1.0")))
_w._undo()
check("그다음 Ctrl+Z → 마지막 입력('바다') 취소", _t.get("1.0", "end-1c") == "하늘", _t.get("1.0", "end-1c"))
_w._undo(); _w._undo()
check("끝까지 되돌리면 빈 메모, 더 눌러도 안전", _t.get("1.0", "end-1c") == "" and not _w._undo_stack)
check("되돌릴 게 없으면 ↶ 흐리게", str(_w.undo_btn.cget("fg")) != _memo.NOTE_MUTE)
_w._redo(); _w._redo()
check("다시 실행 두 번 → '하늘바다'", _t.get("1.0", "end-1c") == "하늘바다", _t.get("1.0", "end-1c"))
# 입력 묶음: 1초 안에 친 글자는 한 단계
_memo.HIST_GAP = 1.0
_w._hist_reset()
for ch in "abc":
    _typed(ch)
_w._undo()
check("쉬지 않고 친 글자는 한 번에 되돌림", _t.get("1.0", "end-1c") == "하늘바다", _t.get("1.0", "end-1c"))
# 한글 조합 중엔 기록·되돌리기 안 함
_t.insert("end", "ㅎ", "ime_comp"); _w._hist_sync()
_n_before = len(_w._undo_stack) + len(_w._redo_stack)
_w._undo()
check("한글 조합 중 Ctrl+Z 는 무시 (조합 글자 보존)", _t.get("1.0", "end-1c").endswith("ㅎ"))
_t.delete("1.0", "end"); _t.tag_remove("ime_comp", "1.0", "end")
# 체크박스 모드 전환도 되돌리기
_w._hist_reset()
_typed("할일")
_w.check_var.set(True); _w._on_checkbtn()
check("체크 모드 켜짐", _t.get("1.0", "end-1c") == "☐ 할일")
_w._undo()
check("체크 모드 되돌리기 → 박스 사라지고 모드 꺼짐",
      _t.get("1.0", "end-1c") == "할일" and not _w.check_mode and not _w.check_var.get(),
      (_t.get("1.0", "end-1c"), _w.check_mode))
# 단축키 연결
_b = {k: _t.bind(k) for k in ("<Control-z>", "<Control-Shift-Z>", "<Control-y>", "<Control-Z>")}
check("Ctrl+Z / Ctrl+Shift+Z / Ctrl+Y 연결", all(_b.values()), _b)
_w._undo_stack[:] = [("x", (), False, 0)]; _w._hist_buttons()
_w.apply_color("#cfe8ff", "#a8c8e8")
check("메모 색 바꿔도 화살표 배경 같은 색", str(_w.undo_btn.cget("bg")) == "#cfe8ff")
_w._undo()
check("되돌린 뒤 저장 대상 표시(dirty)", _mgr.dirty is True)

# 업데이트 상태 글 — 줄바꿈 (잘림 방지)
check("업데이트 상태 글 줄바꿈", int(sw.update_status.cget("wraplength")) > 0)

ok_n = sum(1 for _n, ok, _d in RESULTS if ok)
for name, ok, detail in RESULTS:
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else f"  → {detail!r}"))
print(f"\n{ok_n}/{len(RESULTS)} 통과")
sys.exit(0 if ok_n == len(RESULTS) else 1)
