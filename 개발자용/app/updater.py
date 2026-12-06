# -*- coding: utf-8 -*-
"""자동 업데이트 — GitHub 릴리스에서 새 앱 exe 를 내려받아 교체·재시작.

- 업데이트 서버: GitHub 릴리스 (qkrwjdgns1536-Syrup/ScheduleTimer)
- 인증: gh CLI 로그인이 있으면 그대로 사용, 없으면 설정의 GitHub 토큰 사용
- 설치를 다시 하지 않고 앱 exe 만 바꿔 끼운다 (실행 중인 exe 는 이름 바꾸기 후 교체)
"""
import json
import os
import re
def _cp(src, dst):
    """shutil 대용 — bz2/lzma 를 끌어오지 않아 용량 2MB 절약 (선서 1)"""
    with open(src, "rb") as f:
        d = f.read()
    with open(dst, "wb") as f:
        f.write(d)

import subprocess
import sys
import ctypes
from ctypes import wintypes

REPO = "qkrwjdgns1536-Syrup/SSTW"
ASSET_NAME = "SSTW.exe"
API_LATEST = f"https://api.github.com/repos/{REPO}/releases/latest"
CREATE_NO_WINDOW = 0x08000000

# ── HTTP: Windows 내장 WinINet 사용 ─────────────────────────────
# 파이썬의 urllib/ssl 은 libcrypto+libssl(약 7MB) DLL 을 함께 들고 온다.
# 가벼운 앱이 최우선이므로 HTTPS 는 Windows 자체 TLS(WinINet)에 맡기고
# 이 DLL 들을 번들에서 아예 뺄 수 있게 한다.
_wininet = ctypes.windll.wininet
_wininet.InternetOpenA.restype = wintypes.HANDLE
_wininet.InternetOpenA.argtypes = [wintypes.LPCSTR, wintypes.DWORD,
                                   wintypes.LPCSTR, wintypes.LPCSTR, wintypes.DWORD]
_wininet.InternetOpenUrlA.restype = wintypes.HANDLE
_wininet.InternetOpenUrlA.argtypes = [wintypes.HANDLE, wintypes.LPCSTR,
                                      wintypes.LPCSTR, wintypes.DWORD,
                                      wintypes.DWORD, wintypes.DWORD]
_wininet.InternetReadFile.argtypes = [wintypes.HANDLE, wintypes.LPVOID,
                                      wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)]
_wininet.InternetCloseHandle.argtypes = [wintypes.HANDLE]
# [v2.12] 나머지 WinINet 함수도 서명을 명시한다 — 예전엔 기본(int)으로 호출돼
# 64비트에서 핸들·포인터가 잘릴 수 있었다(드물게 원인 불명 강제종료의 후보)
_wininet.InternetConnectA.restype = wintypes.HANDLE
_wininet.InternetConnectA.argtypes = [wintypes.HANDLE, wintypes.LPCSTR, wintypes.WORD,
                                      wintypes.LPCSTR, wintypes.LPCSTR, wintypes.DWORD,
                                      wintypes.DWORD, ctypes.c_size_t]
_wininet.HttpOpenRequestA.restype = wintypes.HANDLE
_wininet.HttpOpenRequestA.argtypes = [wintypes.HANDLE, wintypes.LPCSTR, wintypes.LPCSTR,
                                      wintypes.LPCSTR, wintypes.LPCSTR, ctypes.c_void_p,
                                      wintypes.DWORD, ctypes.c_size_t]
_wininet.HttpSendRequestA.restype = wintypes.BOOL
_wininet.HttpSendRequestA.argtypes = [wintypes.HANDLE, wintypes.LPCSTR, wintypes.DWORD,
                                      ctypes.c_void_p, wintypes.DWORD]
_wininet.InternetSetOptionA.restype = wintypes.BOOL
_wininet.InternetSetOptionA.argtypes = [wintypes.HANDLE, wintypes.DWORD,
                                        ctypes.c_void_p, wintypes.DWORD]
_wininet.InternetQueryOptionA.restype = wintypes.BOOL
_wininet.InternetQueryOptionA.argtypes = [wintypes.HANDLE, wintypes.DWORD,
                                          ctypes.c_void_p, ctypes.POINTER(wintypes.DWORD)]
_wininet.InternetReadFile.restype = wintypes.BOOL
_wininet.HttpQueryInfoA.restype = wintypes.BOOL
_wininet.HttpQueryInfoA.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.c_void_p,
                                    ctypes.POINTER(wintypes.DWORD), ctypes.POINTER(wintypes.DWORD)]
_INTERNET_OPEN_TYPE_PRECONFIG = 0
_INTERNET_FLAG_RELOAD = 0x80000000
_INTERNET_FLAG_NO_CACHE_WRITE = 0x04000000
_INTERNET_FLAG_NO_UI = 0x00000200
_HTTP_QUERY_STATUS_CODE = 19
_HTTP_QUERY_FLAG_NUMBER = 0x20000000


def _set_timeouts(handle, timeout_ms):
    """연결·송신·수신 타임아웃 + 재시도 1회.

    [v2.12 버그 수정] 예전엔 InternetOpenUrlA '이후' 요청 핸들에 설정했는데,
    InternetOpenUrlA 가 이미 연결·요청·응답 헤더 수신까지 끝낸 뒤라 효과가 없었다.
    → 학교 방화벽이 패킷을 조용히 버리면 기본값(최대 수 분) 동안 멈췄다.
    이제 세션 핸들(InternetOpenA 직후)에 걸어 이후 모든 단계에 적용된다."""
    tmo = wintypes.DWORD(int(timeout_ms))
    for opt in (2, 5, 6):              # CONNECT / SEND / RECEIVE (ms)
        try:
            _wininet.InternetSetOptionA(handle, opt, ctypes.byref(tmo), 4)
        except Exception:
            pass
    one = wintypes.DWORD(1)
    try:
        _wininet.InternetSetOptionA(handle, 3, ctypes.byref(one), 4)   # CONNECT_RETRIES
    except Exception:
        pass


def _status(hreq):
    """HTTP 상태 코드 (알 수 없으면 0)."""
    code = wintypes.DWORD(0)
    ln = wintypes.DWORD(4)
    try:
        if _wininet.HttpQueryInfoA(hreq, _HTTP_QUERY_STATUS_CODE | _HTTP_QUERY_FLAG_NUMBER,
                                   ctypes.byref(code), ctypes.byref(ln), None):
            return int(code.value)
    except Exception:
        pass
    return 0


def _check_status(hreq, url):
    """[v2.12] 2xx 가 아니면 실패로 본다 — 학교 차단 안내 페이지(403/404 HTML)를
    정상 응답으로 오인해 버전 번호나 exe 로 쓰는 일을 막는다."""
    st = _status(hreq)
    if st and not (200 <= st < 300):
        raise RuntimeError(f"HTTP {st}: {url}")


def _gh(args):
    """gh CLI 호출 — 실패하거나 없으면 None.
    (한글 출력이 깨지지 않도록 UTF-8 고정 — cp949 디코딩 오류로
    업데이트 확인이 실패하던 근본 원인 수정)"""
    try:
        r = subprocess.run(["gh"] + args, capture_output=True, text=True,
                           stdin=subprocess.DEVNULL,       # 콘솔 없는 앱에서 Errno 9 방지
                           encoding="utf-8", errors="replace",
                           creationflags=CREATE_NO_WINDOW, timeout=90)
        return r.stdout if r.returncode == 0 else None
    except Exception:
        return None


def _urlopen_post(url, data, headers=None, timeout_ms=8000, agent=None):
    """WinINet HTTP POST — data: bytes → 응답 bytes.
    (urllib 는 hashlib 이라 설치본에서 못 쓴다 — comci 도 이것만 사용)
    agent: User-Agent (None 이면 'SSTW')."""
    import urllib.parse as _up
    u = _up.urlparse(url)
    hdrs = "".join(f"{k}: {v}\r\n" for k, v in (headers or {}).items())
    inet = _wininet.InternetOpenA((agent or "SSTW").encode("ascii", "replace"),
                                  _INTERNET_OPEN_TYPE_PRECONFIG, None, None, 0)
    if not inet:
        raise RuntimeError("InternetOpen failed")
    _set_timeouts(inet, timeout_ms)
    try:
        port = u.port or (443 if u.scheme == "https" else 80)
        hconn = _wininet.InternetConnectA(inet, u.hostname.encode(), port,
                                          None, None, 3, 0, 0)
        if not hconn:
            raise RuntimeError("connect failed: " + str(u.hostname))
        try:
            flags = (_INTERNET_FLAG_RELOAD | _INTERNET_FLAG_NO_CACHE_WRITE
                     | _INTERNET_FLAG_NO_UI)
            hreq = _wininet.HttpOpenRequestA(hconn, b"POST",
                                            (u.path or "/").encode(),
                                            None, None, None, flags, 0)
            if not hreq:
                raise RuntimeError("request failed")
            _set_timeouts(hreq, timeout_ms)
            try:
                hb = hdrs.encode()
                if not _wininet.HttpSendRequestA(
                        hreq, hb or None, len(hb), data, len(data)):
                    raise RuntimeError("send failed")
                # (POST 는 컴시간 전용 — 토큰 만료 등도 본문으로 판단하므로 상태 코드로 막지 않는다)
                buf = ctypes.create_string_buffer(65536)
                got = wintypes.DWORD()
                chunks = []
                while True:
                    ok = _wininet.InternetReadFile(hreq, buf, 65536,
                                                   ctypes.byref(got))
                    if not ok or got.value == 0:
                        break
                    chunks.append(buf.raw[:got.value])
                return b"".join(chunks)
            finally:
                _wininet.InternetCloseHandle(hreq)
        finally:
            _wininet.InternetCloseHandle(hconn)
    finally:
        _wininet.InternetCloseHandle(inet)


def _urlopen(url, token=None, accept=None, out_path=None, timeout_ms=8000,
             agent=None, extra_headers=None):
    """WinINet HTTP GET — 성공 시 본문 bytes (out_path 지정 시 파일로 저장).
    agent: User-Agent (None 이면 'SSTW'), extra_headers: {이름: 값}."""
    headers = ""
    if accept:
        headers += f"Accept: {accept}\r\n"
    if token:
        headers += f"Authorization: Bearer {token}\r\n"
    for k, v in (extra_headers or {}).items():
        headers += f"{k}: {v}\r\n"
    inet = _wininet.InternetOpenA((agent or "SSTW").encode("ascii", "replace"),
                                  _INTERNET_OPEN_TYPE_PRECONFIG, None, None, 0)
    if not inet:
        raise RuntimeError("InternetOpen failed")
    _set_timeouts(inet, timeout_ms)
    try:
        hreq = _wininet.InternetOpenUrlA(
            inet, url.encode(), headers.encode() or None, len(headers.encode()),
            _INTERNET_FLAG_RELOAD | _INTERNET_FLAG_NO_CACHE_WRITE
            | _INTERNET_FLAG_NO_UI, 0)
        if not hreq:
            raise RuntimeError("download failed: " + url)
        try:
            _check_status(hreq, url)
            buf = ctypes.create_string_buffer(65536)
            got = wintypes.DWORD()
            chunks = []
            sink = open(out_path, "wb") if out_path else None
            try:
                while True:
                    ok = _wininet.InternetReadFile(hreq, buf, 65536, ctypes.byref(got))
                    if not ok or got.value == 0:
                        break
                    data = buf.raw[:got.value]
                    if sink is not None:
                        sink.write(data)
                    else:
                        chunks.append(data)
            finally:
                if sink is not None:
                    sink.close()
            return out_path if out_path else b"".join(chunks)
        finally:
            _wininet.InternetCloseHandle(hreq)
    finally:
        _wininet.InternetCloseHandle(inet)


def _resolve_final_url(url, timeout_ms=15000):
    """리다이렉트를 따라간 뒤 최종 URL 반환 (실패 시 None).
    토큰·gh 없이 버전을 확인하는 공개 경로용 — 학교 네트워크 해소."""
    inet = _wininet.InternetOpenA(b"SSTW", _INTERNET_OPEN_TYPE_PRECONFIG, None, None, 0)
    if not inet:
        return None
    _set_timeouts(inet, timeout_ms)
    try:
        hreq = _wininet.InternetOpenUrlA(
            inet, url.encode(), None, 0,
            _INTERNET_FLAG_RELOAD | _INTERNET_FLAG_NO_CACHE_WRITE
            | _INTERNET_FLAG_NO_UI, 0)
        if not hreq:
            return None
        try:
            if _status(hreq) not in (0, 200):
                return None
            buf = ctypes.create_string_buffer(2048)
            ln = wintypes.DWORD(2048)
            if _wininet.InternetQueryOptionA(hreq, 34, buf, ctypes.byref(ln)):  # INTERNET_OPTION_URL=34
                return buf.value.decode("utf-8", "replace")
            return None
        finally:
            _wininet.InternetCloseHandle(hreq)
    finally:
        _wininet.InternetCloseHandle(inet)

# 공개 다운로드 주소 — gh·토큰 없이 동작 (쌤보드/파일리와 동일한 무인증 공개 URL 방식)
PUBLIC_DL = f"https://github.com/{REPO}/releases/download"
PUBLIC_LATEST = f"https://github.com/{REPO}/releases/latest"
# ③ 2차 미러 — github.com 조차 막힌 학교 대비 (파일리의 자체 CDN 방식).
#    릴리스 시 release-mirror 브랜치에 exe+version.txt 를 올려 두고 jsDelivr 가 서빙한다.
MIRROR_DL = f"https://cdn.jsdelivr.net/gh/{REPO}@release-mirror"
# ④ 업데이트 실패 진단 — 마지막 실패 원인(사용자 표시용)
LAST_ERROR = ""

def version_tuple(v):
    nums = re.findall(r"\d+", str(v))
    return tuple(int(x) for x in (nums + ["0", "0", "0"])[:3])


def latest_release(token=None):
    """최신 릴리스 정보 dict 또는 None.
    {'version': '1.2.3', 'tag': 'v1.2.3', 'asset_id': int|None, 'body': str}
    """
    data = None
    raw = _gh(["api", f"repos/{REPO}/releases/latest"])
    if raw:
        try:
            data = json.loads(raw)
        except Exception:
            data = None
    if data is None and token:
        try:
            data = json.loads(_urlopen(API_LATEST, token))
        except Exception:
            data = None
    if not data or not data.get("tag_name"):
        # ③ 공개 리다이렉트 — /releases/latest 가 /releases/tag/vX.Y.Z 로 넘어간다
        #    학교 PC에서는 gh·토큰이 없어 이 경로가 유일하게 동작한다 (핵심 해소)
        try:
            final = _resolve_final_url(PUBLIC_LATEST)
            if final:
                m2 = re.search(r"/tag/v?(\d+\.\d+\.\d+)", final)
                if m2:
                    return {"version": m2.group(1), "tag": "v" + m2.group(1),
                            "asset_id": None, "body": ""}
            # 폴백: 릴리스 페이지 HTML 에서 태그 파싱 (리다이렉트 URL 을 못 얻어도 동작)
            html = _urlopen(PUBLIC_LATEST, timeout_ms=15000)
            if html:
                m2 = re.search(r"/releases/tag/v?(\d+\.\d+\.\d+)", html.decode("utf-8", "replace"))
                if m2:
                    return {"version": m2.group(1), "tag": "v" + m2.group(1),
                            "asset_id": None, "body": ""}
            # 폴백: jsDelivr 미러의 version.txt (github.com 완전 차단 학교 대비)
            vt = _urlopen(f"{MIRROR_DL}/version.txt", timeout_ms=15000)
            if vt:
                # 파일 전체가 버전 한 줄일 때만 인정 — 차단 안내 페이지 속 IP(10.1.2.3 등) 오인 방지
                m2 = re.fullmatch(r"\s*v?(\d+\.\d+\.\d+)\s*", vt.decode("utf-8", "replace"))
                if m2:
                    return {"version": m2.group(1), "tag": "v" + m2.group(1),
                            "asset_id": None, "body": ""}
        except Exception:
            pass
        global LAST_ERROR
        LAST_ERROR = "업데이트 확인 실패 — 공개 URL·미러 모두 연결 실패 (학교·기관 네트워크가 GitHub을 차단했을 수 있어요)"
        return None
    m = re.search(r"(\d+)\.(\d+)\.(\d+)", data["tag_name"])
    if not m:
        return None
    asset = next((a for a in data.get("assets", []) if a.get("name") == ASSET_NAME), None)
    return {
        "version": ".".join(m.groups()),
        "tag": data["tag_name"],
        "asset_id": (asset or {}).get("id"),
        "body": data.get("body", ""),
    }


def _valid_exe(path):
    """받은 파일이 진짜 실행 파일인지 — 크기 + 'MZ' 머리말 (차단 안내 페이지 오인 방지)."""
    try:
        if os.path.getsize(path) <= 1_000_000:
            return False
        with open(path, "rb") as f:
            return f.read(2) == b"MZ"
    except Exception:
        return False


def download_asset(tag, dest_dir, token=None):
    """ASSET_NAME 을 dest_dir 에 내려받고 경로를 반환 (실패 시 None)."""
    os.makedirs(dest_dir, exist_ok=True)
    out = os.path.join(dest_dir, ASSET_NAME)
    if os.path.exists(out):
        try:
            os.remove(out)
        except Exception:
            pass
    # ① 공개 URL 직접 다운로드 — gh·토큰 없이 동작 (학교 네트워크 해소 핵심)
    try:
        _urlopen(f"{PUBLIC_DL}/{tag}/{ASSET_NAME}", out_path=out, timeout_ms=30000)
        if _valid_exe(out):  # 부분 다운로드 차단 (점검 발견)
            return out
    except Exception:
        pass
    # ② jsDelivr 미러 (github.com 차단 학교 대비 — 파일리 방식)
    try:
        _urlopen(f"{MIRROR_DL}/SSTW.bin", out_path=out, timeout_ms=30000)  # .bin = jsDelivr .exe 403 우회
        if _valid_exe(out):
            return out
    except Exception:
        pass
    # ③ gh CLI
    if _gh(["release", "download", tag, "-R", REPO, "-p", ASSET_NAME,
            "-D", dest_dir, "--clobber"]) is not None and _valid_exe(out):
        return out
    # ④ 토큰으로 GitHub API 에셋 직접 다운로드
    if token:
        try:
            rel = latest_release(token)
            if rel and rel.get("asset_id"):
                _urlopen(f"https://api.github.com/repos/{REPO}/releases/assets/{rel['asset_id']}",
                         token, accept="application/octet-stream", out_path=out,
                         timeout_ms=30000)
                if _valid_exe(out):
                    return out
        except Exception:
            pass
    global LAST_ERROR
    LAST_ERROR = "다운로드 실패 — ①공개 URL ②미러 ③gh ④API 모두 실패 (네트워크가 GitHub/jsDelivr를 차단했을 수 있어요)"
    return None


def apply_update(new_exe):
    """실행 중인 exe 를 새 exe 로 교체하고 새 버전을 실행시킨다.

    실행 중인 파일은 지울 수 없지만 '이름 바꾸기'는 되므로,
    현재 exe -> .old 로 이름 변경 후 새 파일을 원래 자리에 복사한다.
    """
    cur = sys.executable
    if not getattr(sys, "frozen", False):
        return False
    try:
        if os.path.abspath(cur).lower() == os.path.abspath(new_exe).lower():
            return False
        if not _valid_exe(new_exe):
            return False
        bak = cur + ".old"
        if os.path.exists(bak):
            os.remove(bak)
        # 원자적 교체 — 새 파일을 옆에 완성(fsync) 후 교체 (복사 중 전원 손상 시 구버전 유지)
        staged = cur + ".new"
        if os.path.exists(staged):
            os.remove(staged)
        stage_copy(new_exe, staged)
        # [v2.12.9] 학교 PC 보안 프로그램(V3 등)이 실행 중인 exe 를 잡고 있으면 이름 바꾸기가
        # 거부된다 (학교 노트북 실측: SSTW.exe.new 까지 받고 '업데이트 적용에 실패').
        # 잠깐 다시 시도해 보고, 그래도 안 되면 앱이 꺼진 뒤 바꿔 끼우는 도우미에 맡긴다.
        import time as _t
        renamed = False
        for _i in range(6):
            try:
                os.rename(cur, bak)
                renamed = True
                break
            except OSError:
                _t.sleep(0.5)
        if not renamed:
            return _swap_after_exit(cur, staged)
        os.replace(staged, cur)
        # [v2.12.8] '--after-update' — 새 프로세스가 아직 살아 있는 옛 창을 '이미 실행 중'으로
        # 보고 스스로 꺼지던 경쟁 상태 방지 (옛 프로세스가 끝날 때까지 기다렸다 시작한다)
        _spawn_hidden([cur, "--after-update"])
        return True
    except Exception as ex:
        global LAST_ERROR
        LAST_ERROR = f"새 버전으로 바꾸지 못했어요 ({ex})"
        # 실패 시 되돌리기
        try:
            bak = cur + ".old"
            if os.path.exists(bak) and not os.path.exists(cur):
                os.rename(bak, cur)
        except Exception:
            pass
        return False


def clean_env():
    """[v2.12.18] 새 SSTW 를 띄울 때 쓸 환경 — PyInstaller 가 남긴 변수(_PYI_*, _MEIPASS2)를 지운다.
    이 변수가 넘어가면 새 버전이 '옛 버전의 임시 폴더(_MEI…)'를 빌려 쓰다가, 옛 버전이 끝나며
    그 폴더를 지워 버려 Tcl/Tk 파일이 사라진 채로 돌았다 → 한글 입력 불가·강제 종료·
    'Failed to remove temporary directory' 경고 (학교 노트북 실측 2026-12-07)."""
    env = {k: v for k, v in os.environ.items()
           if not (k.upper().startswith("_PYI") or k.upper().startswith("_MEIPASS"))}
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    return env


def _spawn_hidden(args):
    """창 없이 다른 프로그램 실행.
    [v2.12.11 버그 수정] 콘솔이 없는 앱(SSTW)에서 subprocess 를 표준 입출력 지정 없이 부르면
    Windows 에서 '[Errno 9] Bad file descriptor' 로 실패했다 (학교 노트북 실측) —
    입출력을 모두 DEVNULL 로 주고, 그래도 안 되면 ShellExecuteW(숨김)로 실행한다."""
    try:
        subprocess.Popen(args, creationflags=CREATE_NO_WINDOW, close_fds=True,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, env=clean_env(),
                         cwd=os.environ.get("TEMP") or None)
        return
    except OSError:
        pass
    exe, params = args[0], subprocess.list2cmdline(args[1:])
    sh = ctypes.windll.shell32
    sh.ShellExecuteW.restype = ctypes.c_void_p
    sh.ShellExecuteW.argtypes = [wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR,
                                 wintypes.LPCWSTR, wintypes.LPCWSTR, ctypes.c_int]
    saved = dict(os.environ)
    try:
        os.environ.clear()
        os.environ.update(clean_env())           # 자식에게 깨끗한 환경을 물려준다
        r = sh.ShellExecuteW(None, "open", exe, params, None, 0)      # SW_HIDE
    finally:
        os.environ.clear()
        os.environ.update(saved)
    if not r or int(r) <= 32:
        raise OSError(f"실행 실패 ({exe})")


def _swap_after_exit(cur, staged):
    """앱이 끝난 뒤 staged → cur 로 바꿔 끼우고 다시 실행하는 도우미(.cmd)를 띄운다.
    (실행 중인 exe 를 못 건드리는 PC 대비) 성공적으로 띄웠으면 True."""
    try:
        d = os.path.join(os.environ.get("TEMP") or os.path.dirname(cur), "sstw_update")
        os.makedirs(d, exist_ok=True)
        script = os.path.join(d, "sstw_swap.cmd")
        bak = cur + ".old"
        lines = [
            "@echo off",
            "chcp 65001 >nul",
            "set n=0",
            ":wait",
            "ping -n 2 127.0.0.1 >nul",
            f'move /y "{cur}" "{bak}" >nul 2>&1',
            "if not errorlevel 1 goto swap",
            "set /a n+=1",
            "if %n% lss 90 goto wait",
            f'start "" "{cur}"',            # 끝내 못 바꾸면 옛 버전이라도 다시 켠다
            "goto end",
            ":swap",
            f'move /y "{staged}" "{cur}" >nul 2>&1',
            f'if errorlevel 1 move /y "{bak}" "{cur}" >nul 2>&1',
            f'start "" "{cur}"',
            ":end",
            '(goto) 2>nul & del "%~f0"',
        ]
        with open(script, "w", encoding="utf-8") as f:
            f.write("\r\n".join(lines) + "\r\n")
        _spawn_hidden(["cmd", "/c", script])
        return True
    except Exception as ex:
        global LAST_ERROR
        LAST_ERROR = f"새 버전으로 바꾸지 못했어요 ({ex})"
        return False


def stage_copy(src, dst):
    """src → dst 복사 후 디스크에 확실히 기록 (fsync 는 '쓰기'로 연 파일에만).
    [v2.12.14 버그 수정] 예전엔 읽기 전용으로 다시 열어 fsync 해서 Windows 에서
    '[Errno 9] Bad file descriptor' 로 매번 실패 — v2.11.4 부터 학교 노트북 자동 업데이트가
    '적용에 실패'하던 진짜 원인 (리눅스에선 허용돼 테스트로 안 잡혔다)."""
    with open(src, "rb") as f:
        data = f.read()
    with open(dst, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())


def cleanup_old():
    """이전 버전 exe 잔재(.old/.new) 정리."""
    try:
        for suffix in (".old", ".new"):
            bak = sys.executable + suffix
            if getattr(sys, "frozen", False) and os.path.exists(bak):
                os.remove(bak)
    except Exception:
        pass
