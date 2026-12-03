# -*- coding: utf-8 -*-
"""NEIS 나비스 공개 API 연동 — 학교 검색 / 오늘 시간표 / 오늘 급식.

용량·전력 원칙:
- HTTP 는 updater 의 WinINet 도우미를 재사용 (urllib/ssl 없음).
- 하루 최대 2회 호출(시간표+급식), 결과는 디스크 캐시로 재시작에도 재사용.
"""

import json
import datetime
import os
import urllib.parse

from updater import _urlopen

BASE = "https://open.neis.go.kr/hub"
DATA_DIR = os.path.join(os.environ.get("APPDATA") or ".", "SSTW")
CACHE_PATH = os.path.join(DATA_DIR, "neis_cache.json")

# 학교 종류 → 시간표 API 경로
_KIND_MAP = [("초등", "elsTimetable"), ("중학", "misTimetable"),
             ("고등", "hisTimetable"), ("특수", "speTimetable"),
             ("대안", "alsTimetable")]


def _get(path, params, key=None, pIndex=1, pSize=100):
    """NEIS JSON GET — 실패 시 예외, 결과 dict."""
    q = urllib.parse.urlencode({k: v for k, v in params.items() if v})
    url = f"{BASE}/{path}?{q}&Type=json&pIndex={pIndex}&pSize={pSize}"
    if key:
        url += "&KEY=" + urllib.parse.quote(key)
    raw = _urlopen(url)
    return json.loads(raw.decode("utf-8", "replace"))


def _rows_of(r, path):
    if path not in r:
        return []
    body = r[path]
    if len(body) > 1 and isinstance(body[1], dict):
        return body[1].get("row", []) or []
    return []


def _get_paged(path, params, key=None, max_pages=40):
    """NEIS 는 페이지당 최대 수십 건으로 잘리므로 pIndex 를 돌며 전부 모은다.
    서버가 pSize 를 무시하고 몇 건씩 줘도 빠짐없이 읽는다 — 빈 페이지나
    전부 중복인 페이지에서만 종료 (예전엔 10건 미만이면 끊어 학급이 5개에서
    잘렸다)."""
    out, seen = [], set()
    for i in range(1, max_pages + 1):
        rows = _rows_of(_get(path, params, key, pIndex=i), path)
        if not rows:
            break
        fresh = 0
        for r in rows:
            sig = json.dumps(r, sort_keys=True, ensure_ascii=False)
            if sig not in seen:
                seen.add(sig)
                out.append(r)
                fresh += 1
        if fresh == 0:      # 전부 중복 = 같은 페이지 반복 → 종료
            break
    return out


def _region(x):
    """짧은 지역명 — 동명 학교 구분용 (예: "서울", "경기")."""
    loc = (x.get("LCTN_SC_NM") or "").strip()
    if loc:
        return loc
    org = x.get("ATPT_OFCDC_SC_NM") or ""
    for suf in ("특별시교육청", "특별자치시교육청", "특별자치도교육청",
                "광역시교육청", "도교육청", "교육청"):
        if org.endswith(suf):
            return org[: -len(suf)]
    return org


def school_search(name, key=None):
    """학교명 → [{org, code, name, kind, region}] (동명 학교는 지역으로 구분)."""
    r = _get("schoolInfo", {"SCHUL_NM": name}, key)
    rows = (r.get("schoolInfo") or [{}]) [1:] and r["schoolInfo"][1].get("row") or []
    out = []
    for x in rows:
        out.append({"org": x.get("ATPT_OFCDC_SC_CODE", ""),
                    "code": x.get("SD_SCHUL_CODE", ""),
                    "name": x.get("SCHUL_NM", ""),
                    "kind": x.get("SCHUL_KND_SC_NM", ""),
                    "region": _region(x)})
    return out


def _tt_path(kind_nm):
    for tag, path in _KIND_MAP:
        if tag in (kind_nm or ""):
            return path
    return "elsTimetable"


def fetch_timetable(org, code, kind, ymd, grade, cls, key=None):
    """하루 시간표 → {교시:int: 과목:str}. 학급 미지정이면 {}."""
    if not (org and code and grade and cls):
        return {}
    r = _get(_tt_path(kind), {"ATPT_OFCDC_SC_CODE": org, "SD_SCHUL_CODE": code,
                              "ALL_TI_YMD": ymd, "GRADE": grade, "CLASS_NM": cls}, key)
    rows = r.get(_tt_path(kind), [{}])
    rows = rows[1].get("row", []) if len(rows) > 1 else []
    out = {}
    for x in rows:
        try:
            p = int(x.get("PERIO", "0"))
        except (TypeError, ValueError):
            continue
        subj = (x.get("ITRT_CNTNT") or "").strip()
        if p and subj:
            out[p] = subj
    return out


def fetch_classes(n):
    """학교의 전체 학급 목록 → [(학년, 반), ...] (classInfo — 학급 자동 스캔)."""
    out = set()
    try:
        rows = _get_paged("classInfo", {
            "ATPT_OFCDC_SC_CODE": n.get("org", ""), "SD_SCHUL_CODE": n.get("code", ""),
            "AY": str(datetime.date.today().year)}, n.get("key") or None)
        for x in rows:
            g = (x.get("GRADE") or "").strip()
            c = (x.get("CLASS_NM") or "").strip()
            if g and c:
                out.add((g, c))
    except Exception:
        pass
    if not out:      # 백업: 1~3학년 × 1~20반 (일반적인 학교 규모)
        for g in ("1", "2", "3"):
            for c in range(1, 21):
                out.add((g, str(c)))
    return sorted(out, key=lambda t: (int(t[0]) if t[0].isdigit() else 0,
                                      int(t[1]) if t[1].isdigit() else 0))



def test_connection(n):
    """학교 설정이 실제로 동작하는지 확인 — (성공여부, 안내문).
    오늘이 주말/방학이면 가까운 평일을 찾아 확인한다."""
    import datetime
    if not (n.get("org") and n.get("code")):
        return False, "학교를 먼저 검색해서 선택해 주세요"
    d = datetime.date.today()
    for _ in range(10):           # 주말/공휴일은 건너뛰고 평일로
        if d.weekday() < 5:
            ymd = d.strftime("%Y%m%d")
            try:
                tt = fetch_timetable(n.get("org", ""), n.get("code", ""), n.get("kind", ""),
                                     ymd, n.get("grade", ""), n.get("cls", ""), n.get("key") or None)
                meal = fetch_meal(n.get("org", ""), n.get("code", ""), ymd, n.get("key") or None)
            except Exception as ex:
                return False, f"연결 실패: {ex}"
            if tt or meal:
                warn = "" if n.get("key") else " — 인증키 없음! (6·7교시가 안 나올 수 있어요)"
                return True, (f"연결 정상! ({d.strftime('%m-%d')}) "
                              f"시간표 {len(tt)}개 · 급식 {'있음' if meal else '없음'}{warn}")
        d += datetime.timedelta(days=1)
    return True, "연결은 되지만 최근 평일에 데이터가 없어요 (방학?)"


def fetch_teacher_day(n, ymd, mine):
    """'내 수업' 교사 시간표 — mine=[(학년,반,과목), ...]

    NEIS 시간표 API 는 교사 이름을 제공하지 않으므로, 사용자가 가르치는
    (학급, 과목) 조합을 등록해 두면 학교 시간표에서 그 조합의 수업만 골라
    교시 순으로 정렬해 준다. → [(교시, 과목, "3-1"), ...]
    """
    if not mine:
        return []
    targets = sorted({(str(g), str(c)) for g, c, _s in mine})
    want = {(str(g), str(c), s.strip()) for g, c, s in mine}
    out = []
    for grade, cls in targets:
        try:
            rows = _get_paged(_tt_path(n.get("kind", "")),
                              {"ATPT_OFCDC_SC_CODE": n.get("org", ""),
                               "SD_SCHUL_CODE": n.get("code", ""),
                               "ALL_TI_YMD": ymd, "GRADE": grade, "CLASS_NM": cls},
                              n.get("key") or None)
        except Exception:
            continue
        for x in rows:
            subj = (x.get("ITRT_CNTNT") or "").strip()
            if not subj:
                continue
            if (grade, cls, subj) in want:
                try:
                    p = int(x.get("PERIO", "0"))
                except (TypeError, ValueError):
                    continue
                if p:
                    out.append((p, subj, f"{grade}-{cls}"))
    out.sort()
    return out


def holidays_month(n, yyyymm):
    """한 달 학교일정 → {ymd: 일정명} (달력의 공휴일/휴업일 표시용)."""
    if not (n.get("org") and n.get("code")):
        return {}
    params = {"ATPT_OFCDC_SC_CODE": n.get("org", ""), "SD_SCHUL_CODE": n.get("code", ""),
              "AA_FROM_YMD": yyyymm + "01", "AA_TO_YMD": yyyymm + "31"}
    out = {}
    try:
        for x in _get_paged("SchoolSchedule", params, n.get("key") or None):
            nm = (x.get("EVENT_NM") or "").strip()
            if nm:
                out[x.get("AA_YMD", "")] = nm
    except Exception:
        return {}
    return out


def fetch_meal(org, code, ymd, key=None):
    """하루 급식 → [(끼니명, 메뉴str), ...] (알레르기 번호 제거)."""
    if not (org and code):
        return []
    rows = _rows_of(_get("mealServiceDietInfo", {"ATPT_OFCDC_SC_CODE": org,
                                                 "SD_SCHUL_CODE": code, "MLSV_YMD": ymd}, key),
                    "mealServiceDietInfo")
    out = []
    for x in rows:
        menu = (x.get("DDISH_NM") or "").replace("<br/>", "\n").replace("<br/>", "\n")
        # 알레르기 표기 (1.2.3) 제거
        import re
        menu = re.sub(r"\([0-9.]+\)", "", menu)
        out.append((x.get("MMEAL_SC_NM", ""), menu.strip()))
    return out


def load_cache():
    try:
        with open(CACHE_PATH, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def save_cache(c):
    try:
        os.makedirs(DATA_DIR, exist_ok=True)
        tmp = CACHE_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(c, f, ensure_ascii=False)
        os.replace(tmp, CACHE_PATH)
    except Exception:
        pass


def _week_range(ymd):
    """보여줄 학교 주(월~금) ymd 5개 — 일요일이면 다가올 주를 보여준다."""
    d = datetime.date(int(ymd[:4]), int(ymd[4:6]), int(ymd[6:8]))
    mon = d - datetime.timedelta(days=d.weekday())
    if d.weekday() == 6:            # 일요일 → 다음 주 월~금 (학교 기준)
        mon += datetime.timedelta(days=7)
    return [(mon + datetime.timedelta(days=i)).strftime("%Y%m%d") for i in range(5)]


def fetch_week(org, code, kind, grade, cls, ymd, key=None):
    """학급의 이번 주(월~금) 시간표 → {ymd: {교시:int: 과목:str}}.

    날짜별 조회(검증된 방식) 5회로 주간을 구성한다.
    """
    out = {}
    if not (org and code and grade and cls):
        return out
    for day in _week_range(ymd):
        t = fetch_timetable(org, code, kind, day, grade, cls, key)
        if t:
            out[day] = t
    return out


def _subj_match(got, want):
    """과목 일치 — '국어'/'국어A' 처럼 접미 차이는 같은 과목으로 본다."""
    got = str(got or "").strip()
    want = str(want or "").strip()
    if not got or not want:
        return False
    return got == want or got.startswith(want) or want.startswith(got)


def fetch_teacher_week(n, ymd, mine):
    """교사 주간 시간표(컴시간 알리미 스타일) → {ymd: [(교시, 과목, "3-1"), ...]}.

    mine=[(학년,반,과목)] 의 학급들에 대해 '내 과목' 수업만 모은다.
    (타과목 제외 — 국어 쌤이면 국어만! 사용자 핵심 요청)
    """
    out = {}
    seen = set()
    for g, c, subj_want in mine:
        gc = (str(g), str(c))
        if gc in seen:
            continue
        seen.add(gc)
        week = fetch_week(n.get("org", ""), n.get("code", ""), n.get("kind", ""),
                          gc[0], gc[1], ymd, n.get("key") or None)
        for day, subs in week.items():
            for p, subj in subs.items():
                if not _subj_match(subj, subj_want):
                    continue
                out.setdefault(day, []).append((p, subj, f"{gc[0]}-{gc[1]}"))
    for day in out:
        out[day].sort()
    return out


def get_week(cfg_neis, ymd, force=False, cache=None):
    """이번 주 학급 시간표 (디스크 캐시 — 하루 최신화 기준)."""
    if cache is None:
        cache = load_cache()
    mon = _week_range(ymd)[0]
    k = "w:{}:{}-{}".format(mon, cfg_neis.get("grade", ""), cfg_neis.get("cls", ""))
    if not force and k in cache:
        return cache[k]
    v = fetch_week(cfg_neis.get("org", ""), cfg_neis.get("code", ""),
                   cfg_neis.get("kind", ""), cfg_neis.get("grade", ""),
                   cfg_neis.get("cls", ""), ymd, cfg_neis.get("key") or None)
    cache[k] = v
    save_cache(cache)
    return v


def get_teacher_week(cfg_neis, ymd, force=False, cache=None):
    """이번 주 교사(내 수업) 시간표 (디스크 캐시)."""
    if cache is None:
        cache = load_cache()
    mon = _week_range(ymd)[0]
    sig = ",".join(f"{g}-{c}" for g, c, _ in (cfg_neis.get("mine") or []))
    k = f"tw:{mon}:{sig}"
    if not force and k in cache:
        return cache[k]
    v = fetch_teacher_week(cfg_neis, ymd, cfg_neis.get("mine") or [])
    cache[k] = v
    save_cache(cache)
    return v



def cached_fallback(ymd=None):
    """오프라인 대체 — 가장 최근 캐시 (key, data) 또는 None. ⑥ 캐시 표시용."""
    try:
        cache = load_cache()
    except Exception:
        return None
    if not cache:
        return None
    k = max(cache)
    return k, cache[k]

def get_day(cfg_neis, ymd, force=False, cache=None):
    """오늘 시간표+급식을 한 번에. 캐시가 있으면 호출 0회.

    반환: {"ymd":..., "subjects": {int:str}, "meal": [(name, menu)]}
    """
    if cache is None:
        cache = load_cache()
    if not force:
        day = cache.get(ymd)
        if day:
            return day
    n = cfg_neis or {}
    subjects = fetch_timetable(n.get("org", ""), n.get("code", ""), n.get("kind", ""),
                               ymd, n.get("grade", ""), n.get("cls", ""), n.get("key") or None)
    meal = fetch_meal(n.get("org", ""), n.get("code", ""), ymd, n.get("key") or None)
    data = {"ymd": ymd, "subjects": {str(k): v for k, v in subjects.items()},
            "meal": meal}
    cache[ymd] = data
    # 오래된 캐시 정리 (용량 절약 — 최근 40일만)
    if len(cache) > 40:
        for k in sorted(cache)[:len(cache) - 40]:
            cache.pop(k, None)
    save_cache(cache)
    return data
