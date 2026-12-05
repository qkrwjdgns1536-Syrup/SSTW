# -*- coding: utf-8 -*-
"""컴시간(컴시간알리미 공개 시간표 서버) 연동 — 교사 시간표 자동 구성.

[왜 필요한가]
NEIS 공식 API 에는 교사 이름이 없다(개인정보) — 그래서 "내 시간표"를
학급+과목으로 일일이 골라야 했다. 컴시간 서버의 데이터에는 교시별
담당 교사가 있어, 이름만 넣으면 내 시간표가 자동으로 완성된다.
(기존 시간표 앱이 교사 시간표를 만든 방식 — 그쪽은 comci 스크래핑이
막혀 NEIS 로 전환했고, 우리는 2026-11 기준 프로토콜을 직접 복원했다.)

[프로토콜 — 개발자용/연동-분석.md 참고, 2026-11-29 검증]
1) GET  /st (EUC-KR)  → 평문 script 에서 __HourRequestToken 추출
2) 페이지 난독화(hour-obfuscated-v2/v1)를 실행 없이 XOR 복호화 →
   AES 키 조각(a[2]+a[1]+a[3]+a[0])과 w4lg XOR 키(String.fromCharCode) 추출
3) POST /439525  + X-Hour-Token 헤더
   - 학교 검색: encodeURIComponent(btoa('14183l' + quote(학교명) + '_5141'))
   - 시간표:    btoa('46548_' + 학교코드 + '_' + 수정일 + '_' + 주 + '_5141')
4) 응답 '5141:IV:암호문:HMAC' → AES-256-CBC 복호화(키는 2단계에서 추출)
5) JSON: AUD886=교사명, SER497=과목, FRA521[학년][반][요일][교시]=칸 값
   칸 값 V: 교사 = V % 1000, 과목 = (V // 1000) % 분리(기본 100)

[안전] 외부 라이브러리 없음(AES 는 Windows bcrypt/ctypes). 실패 시 예외를
던지고 UI 가 안내 — 컴시간이 방식을 바꾸면 "연결 실패"로 조용히 넘어간다.
"""
import base64
import datetime
import json
import re
import urllib.parse

from updater import _urlopen, _urlopen_post   # WinINet (설치본에 hashlib 없음 — urllib 금지)

BASE = "http://comci.net:4082"
_TIMEOUT = 15
_TIMEOUT_MS = 18000      # 학교망은 느릴 수 있다 (SchoolBoard 와 같은 18초)
# 브라우저처럼 보내기 — 학교 보안장비·웹필터가 낯선 프로그램 이름(User-Agent)을
# 막는 경우가 있다. SchoolBoard(학교망에서 동작 확인)와 같은 헤더를 쓴다.
_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
       "(KHTML, like Gecko) Chrome/134.0.0.0 Safari/537.36")
_HDRS = {"Accept": "*/*", "Accept-Language": "ko-KR,ko;q=0.9,en-US;q=0.8,en;q=0.7",
         "Cache-Control": "no-cache"}

# 모듈 캐시 (토큰·키 — /st 는 자주 안 바뀐다)
_CACHE = {"token": None, "aes": None, "xor": None}


# -- 난독화 복호화 (실행 없이 — eval 금지) --------------------------------
def _deob(arr_text, k):
    arr = json.loads(arr_text)
    s = ""
    for plain, b in arr:
        if plain:
            s += b
            continue
        for j in range(0, len(b), 4):
            s += chr(int(b[j:j + 4], 16) ^ ((k + (j // 4) * 13) & 255))
    return s


def _session(force=False):
    """토큰 + AES 키 + XOR 키 — 매번 페이지에서 추출(방식이 바뀌어도 적응)."""
    if not force and _CACHE["token"]:
        return _CACHE["token"], _CACHE["aes"], _CACHE["xor"]
    # 첫 페이지는 작다 — 막힌 학교망에서 오래 기다리지 않게 8초 (이후 요청은 18초)
    raw = _urlopen(BASE + "/st", timeout_ms=8000, agent=_UA, extra_headers=_HDRS)
    html = raw.decode("euc-kr", "replace")
    m = re.search(r"__HourRequestToken='([0-9A-Fa-f]+)'", html)
    if not m:
        raise RuntimeError("컴시간 페이지 형식이 바뀌었어요 (토큰 없음)")
    token = m.group(1)
    # 난독화 층 재귀 해제
    pat = re.compile(r"\}\)\((\[\[.*?\]\])\s*,\s*(\d+)\)", re.S)
    plain, seen = "", set()
    for _ in range(8):
        more = False
        for mm in pat.finditer(plain if plain else html):
            dec = _deob(mm.group(1), int(mm.group(2)))
            h = hash(dec[:100])
            if h in seen:
                continue
            seen.add(h)
            plain += chr(10) + dec
            if "obfuscated" in dec:
                more = True
        if not more:
            break
    km = re.search(r"a\[2\]\+a\[1\]\+a\[3\]\+a\[0\];\}\)\((\[[^\]]+\])\)", plain)
    if not km:
        raise RuntimeError("컴시간 암호키를 찾지 못했어요 (방식 변경?)")
    parts = json.loads(km.group(1).replace("'", '"'))
    aes_hex = parts[2] + parts[1] + parts[3] + parts[0]
    xm = re.search(r"String\.fromCharCode\((48,[\d,]+)\)", plain)
    if xm:
        xor_key = "".join(chr(int(x)) for x in xm.group(1).split(","))
    else:
        # 키 표현이 변형된 경우 — 긴 숫자열 후보 중 최대 (검증은 _Dec 실측)
        cands = re.findall(r"fromCharCode\(([\d,]{20,})\)", plain)
        if cands:
            xor_key = "".join(chr(int(x)) for x in max(cands, key=len).split(","))
        else:
            xor_key = ""   # 못 찾아도 OK — _Dec 가 실측으로 키 복원
    # 요청 상수도 매 배포 회전 — 페이지에서 동적 추출 (구버전 fallback)
    pr = {}
    for key_, pat_, dflt in (
            ("path", r"url:'\./(\d+)'", "826846"),
            ("sp", r"var s7='([\w]+)'\+encodeURIComponent", "20633l"),
            ("tp", r"\w+\('(\d+_)'(?:,|\))", "25711_"),
            ("suf", r"btoa\(s\d\+'_?(\d+)'\)", "3548"),
            ("div", r"var k=(\d+);var r=Math\.floor", "8383")):
        mm = re.search(pat_, plain)
        pr[key_] = (int(mm.group(1)) if key_ == "div" and mm
                    else (mm.group(1) if mm else dflt))
    _SAMPLES.clear()
    _CACHE.update(token=token, aes=aes_hex, xor=xor_key, proto=pr)
    return token, aes_hex, xor_key


# -- AES-256-CBC (Windows bcrypt — 라이브러리 없음) ----------------------
def _aes_cbc_decrypt(ct, key, iv):
    import ctypes
    bcd = ctypes.windll.bcrypt
    alg = ctypes.c_void_p()
    if bcd.BCryptOpenAlgorithmProvider(ctypes.byref(alg), "AES", None, 0) != 0:
        raise RuntimeError("AES 초기화 실패")
    try:
        prop = "ChainingModeCBC".encode("utf-16-le") + b"\x00\x00"
        name = "ChainingMode".encode("utf-16-le") + b"\x00\x00"
        bcd.BCryptSetProperty(alg, name, prop, len(prop), 0)
        hkey = ctypes.c_void_p()
        kb = ctypes.create_string_buffer(key)
        if bcd.BCryptGenerateSymmetricKey(alg, ctypes.byref(hkey), None, 0,
                                          kb, len(key), 0) != 0:
            raise RuntimeError("AES 키 생성 실패")
        try:
            out = ctypes.create_string_buffer(len(ct) + 32)
            outlen = ctypes.c_ulong()
            ivb = ctypes.create_string_buffer(iv)
            st = bcd.BCryptDecrypt(hkey, ct, len(ct), None, ivb, len(iv),
                                   out, len(out), ctypes.byref(outlen), 0)
            if st != 0:
                raise RuntimeError("AES 복호화 실패")
            return out.raw[:outlen.value]
        finally:
            bcd.BCryptDestroyKey(hkey)
    finally:
        bcd.BCryptCloseAlgorithmProvider(alg, 0)


def _decrypt_resp(data, aes_hex):
    data = data.rstrip("\x00").strip()
    p = data.split(":")
    if len(p) != 4 or not p[0].isalnum():
        return data                      # 암호문 아님 (오류 메시지 등)
    dec = bytes.fromhex if p[0] == "enc1" else base64.b64decode
    iv, ct = dec(p[1]), dec(p[2])
    pt = _aes_cbc_decrypt(ct, bytes.fromhex(aes_hex), iv)
    return pt.decode("utf-8", "replace").rstrip("\x00")


_last_req = [0.0]


def _post(body_b64, token):
    import time as _t
    wait = _last_req[0] + 2.5 - _t.time()      # 요청 간격 — 레이트리밋 우호적
    if wait > 0:
        _t.sleep(wait)
    _last_req[0] = _t.time()
    raw = _urlopen_post(
        BASE + "/" + ((_CACHE.get("proto") or {}).get("path") or "439525"), body_b64.encode(),
        dict(_HDRS, **{"X-Hour-Token": token,
                       "Content-Type": "text/plain; charset=UTF-8"}),
        timeout_ms=_TIMEOUT_MS, agent=_UA)
    return raw.decode("utf-8", "replace")


def _cmd(payload, token, aes, xor_key, uri_encode=False):
    body = base64.b64encode(payload.encode()).decode()
    if uri_encode:
        body = urllib.parse.quote(body)   # btoa 결과를 encodeURIComponent (원본과 동일)
    raw = _post(body, token)
    out = _decrypt_resp(raw, aes)
    if "HOUR_TOKEN" in out or "TOKEN_REQUIRED" in out:
        token, aes, xor_key = _session(force=True)   # 토큰 만료 — 1회 재시도
        raw = _post(body, token)
        out = _decrypt_resp(raw, aes)
    return out


def _cmd_json(payload, token, aes, xor_key, uri_encode=False):
    """_cmd + JSON 파싱 — 서버 간헐 404/빈 응답이면 백오프 재시도,
    그래도 실패하면 사람이 읽을 수 있는 오류 (사용자: 'Expecting value' 노출 금지)."""
    import time as _t

    def _parse(out):
        return json.loads(out[:out.rfind("}") + 1])
    for pause in (0, 6, 15):
        if pause:
            _t.sleep(pause)
        try:
            return _parse(_cmd(payload, token, aes, xor_key, uri_encode=uri_encode))
        except Exception:
            try:
                token, aes, xor_key = _session(force=True)
            except Exception:
                pass
    raise RuntimeError("컴시간 서버가 응답하지 않아요 — 잠시 후 다시 시도해 주세요")


# -- 공개 API --------------------------------------------------------------
_SAMPLES = []      # 디코딩 표본 공유 (키 실측 복원용)


class _Dec:
    """w4lg — 문자열 필드 디코딩(base64+XOR+EUC-KR).
    XOR 키는 표본 실측으로 복원 — 서버가 키 표현을 바꿔도 적응. 실패 시 원문."""

    def __init__(self, xor_key):
        self.kb = (xor_key or "").encode()

    def __call__(self, data):
        if data is None or data == "":
            return ""
        if not isinstance(data, str):
            return str(data)
        _SAMPLES.append(data)
        if len(_SAMPLES) > 120:
            del _SAMPLES[:60]
        kb = self.kb or self._crack()
        if not kb:
            return data
        try:
            enc = base64.b64decode(data)
            out = bytes(enc[i] ^ kb[i % len(kb)] for i in range(len(enc)))
            return out.decode("euc-kr")
        except Exception:
            return data

    def _crack(self):
        """표본의 바이트 분포로 XOR 키 실측 복원 — 위치별 스코어링."""
        raws = []
        for s in _SAMPLES:
            try:
                raws.append(base64.b64decode(s))
            except Exception:
                pass
        if len(raws) < 4:
            return b""
        keylen = 12          # 관측된 키 길이 (구/신 키 모두 12)
        cov = [0] * keylen
        for r in raws:
            for j in range(len(r)):
                cov[j % keylen] += 1
        if any(c == 0 for c in cov):
            return b""       # 미관측 위치 있으면 오검출 위험 — 보류
        key = bytearray(keylen)
        for i in range(keylen):
            hist = [0] * 256
            for r in raws:
                for j in range(i, len(r), keylen):
                    hist[r[j]] += 1
            best_k, best_score = 0, -1
            for k in range(256):
                sc = 0
                for b in range(256):
                    if not hist[b]:
                        continue
                    d = b ^ k
                    sc += hist[b] * (1 if (0x20 <= d < 0x7F or 0x81 <= d <= 0xFE) else -3)
                if sc > best_score:
                    best_score, best_k = sc, k
            key[i] = best_k
        return bytes(key)


def school_search(name):
    """학교 검색 → [{"region","name","code"}]"""
    token, aes, xor_key = _session()
    pr = _CACHE.get("proto") or {}
    j = _cmd_json(f"{pr.get('sp', '14183l')}" + urllib.parse.quote(name) +
                  f"_{pr.get('suf', '5141')}", token, aes, xor_key, uri_encode=True)
    dec = _Dec(xor_key)
    div = int(pr.get("div") or 6436)
    res = []
    for row in j.get("학교검색", []):
        try:
            idx = int(row[0]) // div + 2
            code = int(dec(row[idx]))
            res.append({"region": dec(row[1]), "name": dec(row[2]), "code": code})
        except Exception:
            continue
    return res


def _is_grid(v):
    """시간표 격자 판별 — [학급수, [반수, [요일수, [교시수, 값...]]]] 4중 구조."""
    try:
        return (isinstance(v, list) and isinstance(v[0], int)
                and isinstance(v[1], list) and isinstance(v[1][1], list)
                and isinstance(v[1][1][1], list)
                and isinstance(v[1][1][1][1], (int, str)))
    except (IndexError, TypeError):
        return False


def _grid_cells(g):
    """격자 → [((학년,반,요일,교시), 값)]"""
    out = []
    for gi in range(1, len(g)):
        gg = g[gi]
        if not isinstance(gg, list):
            continue
        for ci in range(1, len(gg)):
            cc = gg[ci]
            if not isinstance(cc, list):
                continue
            for di in range(1, len(cc)):
                dd = cc[di]
                if not isinstance(dd, list):
                    continue
                for pi in range(1, len(dd)):
                    out.append(((gi, ci, di, pi), dd[pi]))
    return out


def _split_fields(j):
    """필드명이 배포마다 회전 — 구조로 식별 (구조 기반 방식).
    반환: {names, subjects, grid, grid_ref, week_base} (못 찾으면 None)"""
    names = subjects = week_base = None
    grids = []
    for k, v in j.items():
        if k.startswith("_"):
            continue
        if isinstance(v, list) and v:
            if all(isinstance(x, str) for x in v):
                # ['', '이름', ...] = 교사명 배열
                if v[0] == "" and sum(1 for x in v[1:] if x) \
                        >= max(3, (len(v) - 1) // 2):
                    names = v
            elif isinstance(v[0], int) and all(isinstance(x, str) for x in v[1:]):
                subjects = v          # [과목수, '암호문', ...]
            elif _is_grid(v):
                cells = _grid_cells(v)
                if any(isinstance(x, str) and re.match(r"^\d+_", x) for _c, x in cells):
                    continue          # 강의실 격자 제외
                grids.append(v)
        elif isinstance(v, str) and re.match(r"^\d{4}-\d{2}-\d{2}$", v):
            week_base = v
    cur = ref = None
    marked = [g for g in grids
              if any(isinstance(x, str) and x.startswith(">")
                     for _c, x in _grid_cells(g))]
    if marked:                       # '>' 표시 = 변경 반영본 (원본 대비 방식)
        cur = marked[0]
        ref = next((g for g in grids if g is not cur), None)
    elif grids:
        cur = grids[0]
        ref = grids[1] if len(grids) > 1 else None
    return {"names": names, "subjects": subjects, "grid": cur,
            "grid_ref": ref, "week_base": week_base}


def fetch_timetable(code, week=1):
    """학교 시간표 (구조 기반 파싱 — 필드명 회전에 안 깨짐, 구조 기반 방식).
    week: 컴시간 주 선택 번호 (기본 1 = 서버 기준 이번 주)."""
    token, aes, xor_key = _session()
    pr = _CACHE.get("proto") or {}
    j = _cmd_json(f"{pr.get('tp', '46548_')}{int(code)}_0_{int(week)}_{pr.get('suf', '5141')}",
                  token, aes, xor_key)
    dec = _Dec(xor_key)
    # 문자열 필드 디코딩 (암호문 아니면 원문 유지)
    for k, v in list(j.items()):
        if k.startswith("_"):
            continue
        if isinstance(v, str):
            j[k] = dec(v)
        elif isinstance(v, list) and v:
            j[k] = [dec(x) if isinstance(x, str) else x for x in v]
    f = _split_fields(j)
    if f["names"]:
        j["AUD886"] = f["names"]        # 하위호환 별칭 (teacher_week 재사용)
    if f["subjects"]:
        j["SER497"] = f["subjects"]
    if f["grid"]:
        j["FRA521"] = f["grid"]
    if f["grid_ref"] is not None:
        j["_grid_ref"] = f["grid_ref"]
    if f["week_base"]:
        j["OOR450"] = f["week_base"]
    j["_raw"] = True
    return j


def _bunri(data):
    """과목 분리값 (JS: sb % 분리 — 기본 100)."""
    try:
        return int(data.get("분리") or 100)
    except Exception:
        return 100


def _cell(v, bunri=100):
    """칸 값 → (교사idx, 과목idx) 또는 None. (JS baSplit 규칙)"""
    if v is None or v == 0 or v == "0" or v == "":
        return None
    try:
        if isinstance(v, str):
            v = int(v.lstrip(">"))
        v = int(v)
    except Exception:
        return None
    if v <= 0:
        return None
    return v % 1000, (v // 1000) % bunri


def _match_names(names, name):
    """교사 이름 매칭 — 마스킹('조인*', '조0호') 대응 (일부 학교는 이름이 가려져 있음).
    정확 일치 → 마스킹 접두 → 마스킹 패턴 → 포함 일치 → 성만 입력 순."""
    key = (name or "").replace("*", "").strip()
    if not key:
        return []
    out = [n for n in names if n and n.replace("*", "").strip() == key]
    if out:
        return out
    # 마스킹 접두: '조인*' + 입력 '조인호' → 접두 일치로 찾음
    out = [n for n in names
           if n and "*" in n and n.split("*")[0].strip()
           and key.startswith(n.split("*")[0].strip())]
    if out:
        return out
    # 마스킹 패턴: 비한글 문자는 와일드카드 (조0호 ↔ 조소호, 최* ↔ 최소라)
    out = []
    for n in names:
        if not n:
            continue
        rx = "".join("." if not ("가" <= ch <= "힣") else re.escape(ch) for ch in n)
        if rx and re.fullmatch(rx, key):
            out.append(n)
    if out:
        return out[:8]
    # 포함 일치 (성+이름 첫 글자 등)
    if len(key) >= 2:
        out = [n for n in names if n and key in n.replace("*", "").strip()]
        if out:
            return out[:8]
    # 성만 입력 (예: 최) — 가려진 이름의 한글 접두사로 매칭
    out = [n for n in names if n and n.replace("*", "").strip().startswith(key)]
    return out[:8] if out else []


def teacher_list(data):
    """전체 교사 이름 목록 (마스킹 원문 포함)."""
    return [n for n in (data.get("AUD886") or []) if n]


def teacher_subjects(data):
    """{교사명: {과목명...}} — 그리드에서 교사-과목 관계 추출 (과목 필터용)."""
    names = data.get("AUD886") or []
    subs = data.get("SER497") or []
    bunri = _bunri(data)
    out = {}
    for (_g, _c, _d, _p), v in _grid_cells(data.get("FRA521") or []):
        got = _cell(v, bunri)
        if not got:
            continue
        t, s = got
        if 0 <= t < len(names) and names[t]:
            subj = str(subs[s]) if 0 <= s < len(subs) else ""
            out.setdefault(names[t], set()).add(subj)
    return out


def teacher_week(data, name):
    """교사 이름으로 주간 시간표 자동 구성.
    반환: (매칭된 이름들, week {ymd: [(교시,과목,"학년-반")]}, mine {(학년,반,과목)})
    실패 시 예외 대신 빈 결과."""
    names = data.get("AUD886") or []
    matches = _match_names(names, name)
    if not matches:
        return [], {}, set()
    target_idxs = {i for i, n in enumerate(names) if n in matches}
    banch = data.get("학급수") or [0, 0, 0, 0]
    bunri = int(data.get("분리") or 100)
    base = data.get("OOR450") or ""
    week, mine = {}, set()
    try:
        mon = datetime.datetime.strptime(base, "%Y-%m-%d").date()
    except Exception:
        mon = None
    bunri = _bunri(data)
    for yo in range(1, 6):            # 월~금
        for g in range(1, len(banch)):          # 초등학교(6학년)도 — 예전엔 1~3학년만
            for c in range(1, int(banch[g] or 0) + 1):
                for p in range(1, 9):
                    try:
                        cell = (data.get("FRA521") or {})[g][c][yo][p]
                    except (IndexError, KeyError, TypeError):
                        continue   # 학급마다 배열 길이가 다를 수 있음
                    got = _cell(cell, bunri)
                    if not got or got[0] not in target_idxs:
                        continue
                    subj = data.get("SER497", [])[got[1]] if got[1] < len(data.get("SER497") or []) else ""
                    subj = str(subj)
                    ymd = (mon + datetime.timedelta(days=yo - 1)).strftime("%Y%m%d") if mon else f"wd{yo}"
                    week.setdefault(ymd, []).append((p, subj, f"{g}-{c}"))
                    mine.add((str(g), str(c), subj))
    return matches, week, mine


def changed_week(data, name):
    """교사의 변경 교시 {(ymd, 교시)} — '>' 표시 + 구/신 그리드 차이.
    (컴시간알리미 시간표 변경 연동 + 변경 강조)"""
    names = data.get("AUD886") or []
    matches = _match_names(names, name)
    if not matches:
        return set()
    tidx = {i for i, n in enumerate(names) if n in matches}
    base = data.get("OOR450") or ""
    try:
        mon = datetime.datetime.strptime(base, "%Y-%m-%d").date()
    except Exception:
        return set()
    grid = data.get("FRA521") or []
    ref = data.get("_grid_ref") or []
    bunri = _bunri(data)
    out = set()
    for (g, c, d, p), v in _grid_cells(grid):
        got = _cell(v, bunri)
        if not got or got[0] not in tidx:
            continue
        marked = isinstance(v, str) and v.startswith(">")
        old = None
        try:
            old = _cell(ref[g][c][d][p], bunri)
        except (IndexError, KeyError, TypeError):
            pass
        # 컴시간알리미 자료(_ref_full)는 기본 시간표가 온전해서 '빈 칸에 새로 생긴 수업'도 변경이다
        if marked or (old is not None and old != got) or (old is None and data.get("_ref_full")):
            ymd = (mon + datetime.timedelta(days=d - 1)).strftime("%Y%m%d")
            out.add((ymd, p))
    # [v2.12.10] 원래 내 수업이었는데 교체로 빠진 칸도 변경 (그 칸에 '빠짐' 표시)
    for (g, c, d, p), v in _grid_cells(ref):
        old = _cell(v, bunri)
        if not old or old[0] not in tidx:
            continue
        try:
            now = _cell(grid[g][c][d][p], bunri)
        except (IndexError, KeyError, TypeError):
            now = None
        if now != old:
            ymd = (mon + datetime.timedelta(days=d - 1)).strftime("%Y%m%d")
            out.add((ymd, p))
    return out


# -- 학교코드(컴시간 서버) 먼저, 안 되면 이 PC의 컴시간알리미 자료 ----------------
# [v2.12.10 사용자 요청] 다른 학교·집에서도 쓰려면 결국 학교코드가 필요하므로
#   ① 컴시간 서버(학교코드)  ② 실패하면 이 PC의 컴시간알리미 파일(학교망 차단 대비).
#   서버가 한 번 실패하면 10분 동안은 바로 ②로 — 학교망에서 매번 오래 기다리지 않게.
import time as _time

LAST_SOURCE = ""      # "web" | "alrimi" — 화면 안내·변경 강조 구분용
_WEB = {"down_until": 0.0}


def web_down():
    return _time.time() < _WEB["down_until"]


def mark_web_down(sec=600):
    _WEB["down_until"] = _time.time() + sec


def _local():
    try:
        import alrimi
        return alrimi.load_best()
    except Exception:
        return None


def local_available():
    """이 PC에 컴시간알리미 시간표 파일이 있는지 (있으면 그 dict)."""
    return _local()


def target_monday(today=None):
    """화면에 보여 줄 학교 주의 월요일 'YYYY-MM-DD' (일요일이면 다음 주 — NEIS 와 같은 규칙)."""
    d = today or datetime.date.today()
    mon = d - datetime.timedelta(days=d.weekday())
    if d.weekday() == 6:
        mon += datetime.timedelta(days=7)
    return mon.isoformat()


def fetch_week_matched(code, today=None):
    """[v2.12.16] 서버의 '이번 주'가 화면의 주와 다를 수 있다 (토요일에 서버가 다음 주를 줌 —
    학교 노트북 실측: '이번 주 시간표가 아직 없어요'). 맞는 주를 찾을 때까지 다른 주 번호도
    시도한다. 반환: (data, 맞았는지)."""
    want = target_monday(today)
    first = None
    for wk in (1, 0, 2, 3):
        try:
            j = fetch_timetable(code, wk)
        except Exception:
            if first is None and wk == 1:
                raise
            continue
        if not j.get("AUD886"):
            continue
        if first is None:
            first = j
        if str(j.get("OOR450") or "") == want:
            return j, True
        if not j.get("OOR450"):
            return j, True          # 주 정보가 없는 형식 — 그대로 사용
    return first, False


def fetch_best(code=None):
    """교사 시간표 자료 — ① 학교코드로 컴시간 서버  ② 이 PC의 컴시간알리미 파일."""
    global LAST_SOURCE
    code = str(code or "").strip()
    err = None
    web = None
    if code.isdigit() and not web_down():
        try:
            j, ok = fetch_week_matched(int(code))
            if j and j.get("AUD886"):
                if ok:
                    LAST_SOURCE = "web"
                    return j
                web = j             # 다른 주 — PC 자료에 맞는 주가 있으면 그쪽을 쓴다
        except Exception as e:
            err = e
            mark_web_down()
    d = _local()
    if d and d.get("AUD886") and (web is None or d.get("OOR450") == target_monday()):
        LAST_SOURCE = "alrimi"
        return d
    if web is not None:
        LAST_SOURCE = "web"
        return web
    if code.isdigit() and err is None and web_down():
        # 최근 실패로 건너뛰었는데 PC 자료도 없다 — 한 번은 직접 시도
        j = fetch_timetable(int(code))
        LAST_SOURCE = "web"
        return j
    if err is not None:
        raise err
    raise RuntimeError("학교코드가 없고, 이 PC에서 컴시간알리미 시간표 파일도 찾지 못했어요")
