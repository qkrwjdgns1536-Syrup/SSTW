# -*- coding: utf-8 -*-
"""NEIS 나비스 공개 API 연동 — 학교 검색 / 오늘 시간표 / 오늘 급식.

용량·전력 원칙:
- HTTP 는 updater 의 WinINet 도우미를 재사용 (urllib/ssl 없음).
- 하루 최대 2회 호출(시간표+급식), 결과는 디스크 캐시로 재시작에도 재사용.
"""

import json
import os
import urllib.parse

from updater import _urlopen

BASE = "https://open.neis.go.kr/hub"
DATA_DIR = os.path.join(os.environ.get("APPDATA") or ".", "ScheduleTimerWidget")
CACHE_PATH = os.path.join(DATA_DIR, "neis_cache.json")

# 학교 종류 → 시간표 API 경로
_KIND_MAP = [("초등", "elsTimetable"), ("중학", "misTimetable"),
             ("고등", "hisTimetable"), ("특수", "speTimetable"),
             ("대안", "alsTimetable")]


def _get(path, params, key=None):
    """NEIS JSON GET — 실패 시 예외, 결과 dict."""
    q = urllib.parse.urlencode({k: v for k, v in params.items() if v})
    url = f"{BASE}/{path}?{q}&Type=json&pSize=300"
    if key:
        url += "&KEY=" + urllib.parse.quote(key)
    raw = _urlopen(url)
    return json.loads(raw.decode("utf-8", "replace"))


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


def fetch_meal(org, code, ymd, key=None):
    """하루 급식 → [(끼니명, 메뉴str), ...] (알레르기 번호 제거)."""
    if not (org and code):
        return []
    r = _get("mealServiceDietInfo", {"ATPT_OFCDC_SC_CODE": org,
                                     "SD_SCHUL_CODE": code, "MLSV_YMD": ymd}, key)
    rows = r.get("mealServiceDietInfo", [{}])
    rows = rows[1].get("row", []) if len(rows) > 1 else []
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
