# -*- coding: utf-8 -*-
"""컴시간알리미(이 PC에 설치된 공식 앱)의 시간표 파일(.Gwa)을 직접 읽는다.

[왜 필요한가 — 2026-12-05 학교 노트북 실측]
학교망에서는 comci.net:4082 (컴시간 웹 서버) 연결이 막혀 "컴시간 서버가 응답하지
않아요"가 떴다. 그런데 같은 PC의 컴시간알리미는 학교 시간표를 잘 받아 와서
  C:\\Program Files (x86)\\알림이\\dat\\{연도}_{학기}_{학교ID}.Gwa
에 저장해 둔다(앱이 켜질 때마다 갱신). 이 파일을 읽으면 네트워크 없이, 학교망
차단과 상관없이, 교체 수업까지 반영된 '학교 공식 시간표'를 얻을 수 있다.

[파일 형식 — 실측 해독, 나이스 1학년 3반 11/30 주 5일치와 100% 일치 확인]
.Gwa = zip(deflate) 묶음. 안의 파일 이름은 CP949.
  교사명.kim         '^이름^이름…'  → 이름[i]  (i = 칸 값 % 1000)
  과목명.kim         '$긴이름^짧은이름$…' → 과목[j] (j = 칸 값 // 1000)
  기본학급시간표.kim  int32 × (학급칸 × 63)  — 기본(원래) 시간표
  dayhour.kim        int32 × (주 × 학급칸×2 × 63) — 주별 실제 시간표(교체 반영)
  주간일자.kim        주마다 1452바이트, 2바이트 뒤에 그 주 월요일(OLE 날짜, double)
  cfg2.kim           '저장일=YYYY-MM-DD hh:mm:ss' (CP949)
  칸 63개 = 교시(0~8) × 7 + 요일(1=월 … 5=금)
  학급칸 번호 = (학년-1)×학년간격 + (반-1)       (기본 파일)
               (학년-1)×학년간격×2 + (반-1)×2  (주별 파일 — 홀수 칸은 특별실 자료)

[안전] 읽기 전용. zipfile 은 빌드에서 빠져 있어(용량) zlib 으로 직접 푼다.
이름 명단은 화면에서만 쓰고 디스크에 저장하지 않는다(기존 원칙 그대로).
"""
import datetime
import os
import re
import struct
import zlib

_OLE0 = datetime.date(1899, 12, 30)
_CACHE = {"key": None, "data": None}


# -- 파일 찾기 -------------------------------------------------------------
def _roots():
    out = []
    for k in ("ProgramFiles(x86)", "ProgramFiles", "ProgramW6432"):
        v = os.environ.get(k)
        if v and v not in out:
            out.append(v)
    for v in (r"C:\Program Files (x86)", r"C:\Program Files"):
        if v not in out:
            out.append(v)
    return out


def find_files(extra_dirs=()):
    """이 PC의 .Gwa 파일 경로 목록 (최근 수정 순)."""
    dirs = list(extra_dirs or ())
    for r in _roots():
        dirs.append(os.path.join(r, "알림이", "dat"))
        try:
            for sub in os.listdir(r):           # 설치 폴더 이름이 다를 때 대비 (얕게 1단계만)
                d = os.path.join(r, sub, "dat")
                if d not in dirs:
                    dirs.append(d)
        except OSError:
            pass
    found = []
    for d in dirs:
        try:
            for fn in os.listdir(d):
                if fn.lower().endswith(".gwa"):
                    p = os.path.join(d, fn)
                    if p not in found:
                        found.append(p)
        except OSError:
            continue
    found.sort(key=lambda p: os.path.getmtime(p), reverse=True)
    return found


# -- zip 풀기 (zipfile 없이) ------------------------------------------------
def _unzip(raw):
    """{이름(str): bytes} — 저장(0)·deflate(8) 방식만. 이름은 CP949 → str."""
    out = {}
    i = 0
    n = len(raw)
    while i + 30 <= n and raw[i:i + 4] == b"PK\x03\x04":
        (_v, flag, method, _t, _d, _crc, csize, usize,
         nlen, xlen) = struct.unpack("<HHHHHIIIHH", raw[i + 4:i + 30])
        name_b = raw[i + 30:i + 30 + nlen]
        start = i + 30 + nlen + xlen
        if flag & 0x08:
            raise ValueError("지원하지 않는 zip 형식(데이터 서술자)")
        body = raw[start:start + csize]
        if method == 0:
            data = body
        elif method == 8:
            data = zlib.decompressobj(-15).decompress(body)
        else:
            raise ValueError("지원하지 않는 압축 방식 %d" % method)
        if len(data) != usize:
            raise ValueError("압축 해제 크기 불일치")
        try:
            name = name_b.decode("utf-8") if flag & 0x800 else name_b.decode("cp949")
        except UnicodeDecodeError:
            name = name_b.decode("latin-1")
        out[name] = data
        i = start + csize
    return out


def _ints(b):
    return struct.unpack("<%di" % (len(b) // 4), b[:len(b) // 4 * 4])


# -- 해독 -------------------------------------------------------------------
def _week_mondays(wk):
    """주간일자.kim → [월요일 date …] (레코드 간격은 날짜 위치로 실측)."""
    hits = []
    for off in range(0, min(len(wk), 64) - 7):
        v = struct.unpack("<d", wk[off:off + 8])[0]
        if 40000 < v < 80000 and v == int(v):
            hits.append(off)
            break
    if not hits:
        return []
    off0 = hits[0]
    first = struct.unpack("<d", wk[off0:off0 + 8])[0]
    stride = None
    for st in range(8, len(wk) - off0 - 7):
        v = struct.unpack("<d", wk[off0 + st:off0 + st + 8])[0]
        if v == first + 7:
            stride = st
            break
    if stride is None:
        return [_OLE0 + datetime.timedelta(days=int(first))]
    out = []
    p = off0
    while p + 8 <= len(wk):
        v = struct.unpack("<d", wk[p:p + 8])[0]
        if not (40000 < v < 80000):
            break
        out.append(_OLE0 + datetime.timedelta(days=int(v)))
        p += stride
    return out


def _clusters(nonzero):
    """연속된 학급칸 묶음 [(시작, 끝)] — 학년 경계를 찾는 데 쓴다."""
    out = []
    for e in sorted(nonzero):
        if out and e == out[-1][1] + 1:
            out[-1][1] = e
        else:
            out.append([e, e])
    return out


def _layout(base):
    """기본학급시간표 → (학년 간격, {학년: 반 수})."""
    ents = len(base) // 63
    nz = [e for e in range(ents) if any(base[e * 63:(e + 1) * 63])]
    cl = _clusters(nz)
    if not cl:
        return 0, {}
    if len(cl) == 1:
        stride = max(cl[0][1] + 1, 1)
    else:
        stride = min(cl[i + 1][0] - cl[i][0] for i in range(len(cl) - 1))
    grades = {}
    for e in nz:
        g, c = e // stride + 1, e % stride + 1
        grades[g] = max(grades.get(g, 0), c)
    return stride, grades


def load(path, today=None):
    """.Gwa → comci.fetch_timetable() 과 같은 모양의 dict (실패 시 예외).
    today 가 속한 주(일요일이면 다음 주)를 고른다."""
    st = os.stat(path)
    key = (path, st.st_mtime, (today or datetime.date.today()).isoformat())
    if _CACHE["key"] == key:
        return _CACHE["data"]
    with open(path, "rb") as f:
        files = _unzip(f.read())

    def get(name):
        if name in files:
            return files[name]
        raise ValueError("컴시간알리미 파일에 %s 이(가) 없어요" % name)

    names = get("교사명.kim").decode("cp949", "replace").split("^")
    subs_raw = get("과목명.kim").decode("cp949", "replace").split("$")
    subjects = []
    for s in subs_raw:
        p = s.split("^")
        subjects.append((p[1] if len(p) > 1 and p[1] else p[0]).strip())
    base = _ints(get("기본학급시간표.kim"))
    day = _ints(get("dayhour.kim"))
    mondays = _week_mondays(get("주간일자.kim"))
    saved = ""
    try:
        m = re.search(r"=(\d{4}-\d{2}-\d{2} \d{2}:\d{2})",
                      files.get("cfg2.kim", b"").decode("cp949", "replace"))
        saved = m.group(1) if m else ""
    except Exception:
        pass

    stride, grades = _layout(base)
    if not grades or not mondays:
        raise ValueError("컴시간알리미 시간표 형식을 읽지 못했어요")
    nweeks = len(mondays)
    per_week = len(day) // nweeks if nweeks else 0
    if per_week <= 0 or per_week % 63:
        raise ValueError("컴시간알리미 주별 시간표 형식이 달라요")

    d = today or datetime.date.today()
    mon = d - datetime.timedelta(days=d.weekday())
    if d.weekday() == 6:                 # 일요일 → 다가올 주 (NEIS 와 같은 규칙)
        mon += datetime.timedelta(days=7)
    wk = None
    for i, m0 in enumerate(mondays):
        if m0 <= mon < m0 + datetime.timedelta(days=7):
            wk = i
            break
    in_range = wk is not None
    if wk is None:                       # 학기 밖 — 기본 시간표만 (주 날짜는 이번 주)
        wk = -1

    def cells_week(g, c):
        if wk < 0:
            return cells_base(g, c)
        e = (g - 1) * stride * 2 + (c - 1) * 2
        s = wk * per_week + e * 63
        return list(day[s:s + 63]) if s + 63 <= (wk + 1) * per_week else None

    def cells_base(g, c):
        e = (g - 1) * stride + (c - 1)
        return list(base[e * 63:(e + 1) * 63]) if (e + 1) * 63 <= len(base) else None

    def build(fn):
        ng = max(grades)
        grid = [ng]
        for g in range(1, ng + 1):
            ncls = grades.get(g, 0)
            gl = [ncls]
            for c in range(1, ncls + 1):
                cells = fn(g, c) or [0] * 63
                cl = [5]
                for yo in range(1, 6):
                    cl.append([8] + [int(cells[p * 7 + yo]) for p in range(1, 9)])
                gl.append(cl)
            grid.append(gl)
        return grid

    data = {
        "AUD886": names,
        "SER497": subjects,
        "FRA521": build(cells_week),
        "_grid_ref": build(cells_base),
        "_ref_full": in_range,            # 기본 시간표 전체가 있으므로 빈 칸→수업도 변경으로 본다
        "OOR450": mon.isoformat(),
        "학급수": [0] + [grades.get(g, 0) for g in range(1, max(grades) + 1)],
        "분리": 1000,
        "_raw": True,
        "_source": "alrimi",
        "_saved": saved,
        "_in_range": in_range,
        "_path": path,
    }
    _CACHE.update(key=key, data=data)
    return data


def load_best(today=None, extra_dirs=()):
    """이 PC의 컴시간알리미 시간표 — 오늘이 학기 안에 드는 파일을 우선. 없으면 None."""
    best = None
    for p in find_files(extra_dirs):
        try:
            dd = load(p, today)
        except Exception:
            continue
        if dd.get("_in_range"):
            return dd
        if best is None:
            best = dd
    return best


def school_entry(data):
    """설정 화면용 학교 항목 (컴시간 검색 결과와 같은 모양)."""
    saved = (data or {}).get("_saved") or ""
    return {"region": "이 PC", "name": "컴시간알리미 자료" + (f" ({saved[:10]} 저장)" if saved else ""),
            "code": "alrimi"}
