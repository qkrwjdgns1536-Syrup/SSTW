# -*- coding: utf-8 -*-
"""컴시간(컴시간알리미 공개 시간표 서버) 연동 — 교사 시간표 자동 구성.

[왜 필요한가]
NEIS 공식 API 에는 교사 이름이 없다(개인정보) — 그래서 "내 시간표"를
학급+과목으로 일일이 골라야 했다. 컴시간 서버의 데이터에는 교시별
담당 교사가 있어, 이름만 넣으면 내 시간표가 자동으로 완성된다.
(쌤보드·쌤핌이 교사 시간표를 만든 방식 — 쌤보드는 comci 스크래핑이
막혀 NEIS 로 전환했고, 우리는 2026-11 기준 프로토콜을 직접 복원했다.)

[프로토콜 — 개발자용/쌤보드-분석.md 참고, 2026-11-29 검증]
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
    raw = _urlopen(BASE + "/st")
    html = raw.decode("euc-kr", "replace")
    m = re.search(r"__HourRequestToken='([0-9A-Fa-f]+)'", html)
    if not m:
        raise RuntimeError("컴시간 페이지 형식이 바뀌었어요 (토큰 없음)")
    token = m.group(1)
    # 난독화 층 재귀 해제
    pat = re.compile(r"\}\)\((\[\[.*?\]\])\s*,\s*(\d+)\)", re.S)
    plain, src, seen = "", html, set()
    for _ in range(6):
        more = False
        for mm in pat.finditer(src):
            dec = _deob(mm.group(1), int(mm.group(2)))
            h = hash(dec[:100])
            if h in seen:
                continue
            seen.add(h)
            plain += chr(10) + dec
            if "hour-obfuscated" in dec or "hour-ajax" in dec:
                more = True
        if not more:
            break
    km = re.search(r"a\[2\]\+a\[1\]\+a\[3\]\+a\[0\];\}\)\((\[[^\]]+\])\)", plain)
    if not km:
        raise RuntimeError("컴시간 암호키를 찾지 못했어요 (방식 변경?)")
    parts = json.loads(km.group(1).replace("'", '"'))
    aes_hex = parts[2] + parts[1] + parts[3] + parts[0]
    xm = re.search(r"String\.fromCharCode\((48,[\d,]+)\)", plain)
    if not xm:
        raise RuntimeError("컴시간 디코딩키를 찾지 못했어요 (방식 변경?)")
    xor_key = "".join(chr(int(x)) for x in xm.group(1).split(","))
    _CACHE.update(token=token, aes=aes_hex, xor=xor_key)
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
    if not (data.startswith("enc1:") or data.startswith("5141:")):
        return data
    p = data.split(":")
    if len(p) != 4:
        raise RuntimeError("암호문 형식이 이상해요")
    dec = base64.b64decode if p[0] == "5141" else bytes.fromhex
    iv, ct = dec(p[1]), dec(p[2])
    pt = _aes_cbc_decrypt(ct, bytes.fromhex(aes_hex), iv)
    return pt.decode("utf-8", "replace").rstrip("\x00")


def _post(body_b64, token):
    raw = _urlopen_post(
        BASE + "/439525", body_b64.encode(),
        {"X-Hour-Token": token,
         "Content-Type": "text/plain; charset=UTF-8"})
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
    """_cmd + JSON 파싱 — 빈/이상 응답이면 세션 갱신 후 1회 재시도,
    그래도 실패하면 사람이 읽을 수 있는 오류 (사용자: 'Expecting value' 노출 금지)."""
    def _parse(out):
        return json.loads(out[:out.rfind("}") + 1])
    try:
        return _parse(_cmd(payload, token, aes, xor_key, uri_encode=uri_encode))
    except Exception:
        try:
            token, aes, xor_key = _session(force=True)
            return _parse(_cmd(payload, token, aes, xor_key, uri_encode=uri_encode))
        except Exception:
            raise RuntimeError("컴시간 서버가 응답하지 않아요 — 잠시 후 다시 시도해 주세요")


# -- 공개 API --------------------------------------------------------------
class _Dec:
    """w4lg — 문자열 필드 디코딩(base64+XOR+EUC-KR), 실패 시 원문."""

    def __init__(self, xor_key):
        self.kb = xor_key.encode()

    def __call__(self, data):
        if data is None or data == "":
            return ""
        if not isinstance(data, str):
            return str(data)
        try:
            a2 = base64.b64decode(data)
            return bytes(b ^ self.kb[i % len(self.kb)]
                         for i, b in enumerate(a2)).decode("euc-kr", "replace")
        except Exception:
            return str(data)


def school_search(name):
    """학교 검색 → [{"region","name","code"}]"""
    token, aes, xor_key = _session()
    j = _cmd_json("14183l" + urllib.parse.quote(name) + "_5141", token, aes, xor_key,
                  uri_encode=True)
    dec = _Dec(xor_key)
    res = []
    for row in j.get("학교검색", []):
        try:
            idx = int(row[0]) // 6436 + 2
            code = int(dec(row[idx]))
            res.append({"region": dec(row[1]), "name": dec(row[2]), "code": code})
        except Exception:
            continue
    return res


def fetch_timetable(code):
    """학교 시간표 원본(dict) — 문자열 필드는 디코딩됨."""
    token, aes, xor_key = _session()
    j = _cmd_json(f"46548_{int(code)}_0_1_5141", token, aes, xor_key)
    dec = _Dec(xor_key)
    for k in ("AUD886", "SER497", "IIN623", "OOR450", "학교명", "지역명"):
        v = j.get(k)
        if isinstance(v, list):
            j[k] = [dec(x) for x in v]
        elif isinstance(v, str):
            j[k] = dec(v)
    j["_raw"] = True
    return j


def _cell(v):
    """칸 값 → (교사idx, 과목idx) 또는 None."""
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
    return v % 1000, (v // 1000) % 100


def teacher_week(data, name):
    """교사 이름으로 주간 시간표 자동 구성.
    반환: (매칭된 이름들, week {ymd: [(교시,과목,"학년-반")]}, mine {(학년,반,과목)})
    실패 시 예외 대신 빈 결과."""
    names = data.get("AUD886") or []
    key = name.replace("*", "").strip()
    matches = [n for n in names if n and key and n.replace("*", "").strip() == key]
    if not matches:
        matches = [n for n in names if n and key and key in n.replace("*", "")]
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
    for yo in range(1, 6):            # 월~금
        for g in range(1, 4):
            for c in range(1, int(banch[g] or 0) + 1):
                for p in range(1, 9):
                    try:
                        cell = (data.get("FRA521") or {})[g][c][yo][p]
                    except (IndexError, KeyError, TypeError):
                        continue   # 학급마다 배열 길이가 다를 수 있음
                    got = _cell(cell)
                    if not got or got[0] not in target_idxs:
                        continue
                    subj = data.get("SER497", [])[got[1]] if got[1] < len(data.get("SER497") or []) else ""
                    subj = str(subj)
                    ymd = (mon + datetime.timedelta(days=yo - 1)).strftime("%Y%m%d") if mon else f"wd{yo}"
                    week.setdefault(ymd, []).append((p, subj, f"{g}-{c}"))
                    mine.add((str(g), str(c), subj))
    return matches, week, mine
