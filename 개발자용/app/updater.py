# -*- coding: utf-8 -*-
"""자동 업데이트 — GitHub 릴리스에서 새 앱 exe 를 내려받아 교체·재시작.

- 업데이트 서버: GitHub 릴리스 (qkrwjdgns1536-Syrup/ScheduleTimer)
- 인증: gh CLI 로그인이 있으면 그대로 사용, 없으면 설정의 GitHub 토큰 사용
- 설치를 다시 하지 않고 앱 exe 만 바꿔 끼운다 (실행 중인 exe 는 이름 바꾸기 후 교체)
"""
import json
import os
import re
import shutil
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
_INTERNET_OPEN_TYPE_PRECONFIG = 0
_INTERNET_FLAG_RELOAD = 0x80000000
_INTERNET_FLAG_NO_CACHE_WRITE = 0x04000000
_INTERNET_FLAG_NO_UI = 0x00000200


def _gh(args):
    """gh CLI 호출 — 실패하거나 없으면 None.
    (한글 출력이 깨지지 않도록 UTF-8 고정 — cp949 디코딩 오류로
    업데이트 확인이 실패하던 근본 원인 수정)"""
    try:
        r = subprocess.run(["gh"] + args, capture_output=True, text=True,
                           encoding="utf-8", errors="replace",
                           creationflags=CREATE_NO_WINDOW, timeout=90)
        return r.stdout if r.returncode == 0 else None
    except Exception:
        return None


def _urlopen_post(url, data, headers=None, timeout_ms=8000):
    """WinINet HTTP POST — data: bytes → 응답 bytes.
    (urllib 는 hashlib 이라 설치본에서 못 쓴다 — comci 도 이것만 사용)"""
    import urllib.parse as _up
    u = _up.urlparse(url)
    hdrs = "".join(f"{k}: {v}\r\n" for k, v in (headers or {}).items())
    inet = _wininet.InternetOpenA(b"SSTW", _INTERNET_OPEN_TYPE_PRECONFIG,
                                  None, None, 0)
    if not inet:
        raise RuntimeError("InternetOpen failed")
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
            # 타임아웃 — 차단된 네트워크(학교 등)에서 무한 대기로 앱이 멈추는 것 방지 (사용자 제보)
            tmo = ctypes.c_int(int(timeout_ms))
            for opt in (2, 5, 6):      # CONNECT/SEND/RECEIVE (ms)
                try:
                    _wininet.InternetSetOptionA(hreq, opt, ctypes.byref(tmo), 4)
                except Exception:
                    pass
            try:
                if not _wininet.HttpSendRequestA(
                        hreq, hdrs.encode(), len(hdrs.encode()), data, len(data)):
                    raise RuntimeError("send failed")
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


def _urlopen(url, token=None, accept=None, out_path=None, timeout_ms=8000):
    """WinINet HTTP GET — 성공 시 본문 bytes (out_path 지정 시 파일로 저장)."""
    headers = ""
    if accept:
        headers += f"Accept: {accept}\r\n"
    if token:
        headers += f"Authorization: Bearer {token}\r\n"
    inet = _wininet.InternetOpenA(b"ScheduleTimerWidget", _INTERNET_OPEN_TYPE_PRECONFIG,
                                  None, None, 0)
    if not inet:
        raise RuntimeError("InternetOpen failed")
    try:
        hreq = _wininet.InternetOpenUrlA(
            inet, url.encode(), headers.encode() or None, len(headers.encode()),
            _INTERNET_FLAG_RELOAD | _INTERNET_FLAG_NO_CACHE_WRITE
            | _INTERNET_FLAG_NO_UI, 0)
        if not hreq:
            raise RuntimeError("download failed: " + url)
        # 타임아웃 — 차단된 네트워크(학교 등)에서 무한 대기로 앱이 멈추는 것 방지 (사용자 제보)
        tmo = ctypes.c_int(int(timeout_ms))
        for opt in (2, 5, 6):          # CONNECT/SEND/RECEIVE (ms)
            try:
                _wininet.InternetSetOptionA(hreq, opt, ctypes.byref(tmo), 4)
            except Exception:
                pass
        try:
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
    try:
        hreq = _wininet.InternetOpenUrlA(
            inet, url.encode(), None, 0,
            _INTERNET_FLAG_RELOAD | _INTERNET_FLAG_NO_CACHE_WRITE
            | _INTERNET_FLAG_NO_UI, 0)
        if not hreq:
            return None
        try:
            tmo = ctypes.c_int(int(timeout_ms))
            for opt in (2, 5, 6):
                try:
                    _wininet.InternetSetOptionA(hreq, opt, ctypes.byref(tmo), 4)
                except Exception:
                    pass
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
                m2 = re.search(r"(\d+\.\d+\.\d+)", vt.decode("utf-8", "replace"))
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
        if os.path.exists(out) and os.path.getsize(out) > 1_000_000:  # 부분 다운로드 차단 (점검 발견)
            return out
    except Exception:
        pass
    # ② jsDelivr 미러 (github.com 차단 학교 대비 — 파일리 방식)
    try:
        _urlopen(f"{MIRROR_DL}/SSTW.bin", out_path=out, timeout_ms=30000)  # .bin = jsDelivr .exe 403 우회
        if os.path.exists(out) and os.path.getsize(out) > 1_000_000:
            return out
    except Exception:
        pass
    # ③ gh CLI
    if _gh(["release", "download", tag, "-R", REPO, "-p", ASSET_NAME,
            "-D", dest_dir, "--clobber"]) is not None and os.path.exists(out) \
            and os.path.getsize(out) > 1_000_000:  # 부분 다운로드 차단 (점검 발견)
        return out
    # ④ 토큰으로 GitHub API 에셋 직접 다운로드
    if token:
        try:
            rel = latest_release(token)
            if rel and rel.get("asset_id"):
                _urlopen(f"https://api.github.com/repos/{REPO}/releases/assets/{rel['asset_id']}",
                         token, accept="application/octet-stream", out_path=out,
                         timeout_ms=30000)
                if os.path.exists(out) and os.path.getsize(out) > 1_000_000:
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
        if not os.path.exists(new_exe) or os.path.getsize(new_exe) < 1_000_000:
            return False
        bak = cur + ".old"
        if os.path.exists(bak):
            os.remove(bak)
        # 원자적 교체 — 새 파일을 옆에 완성(fsync) 후 교체 (복사 중 전원 손상 시 구버전 유지)
        staged = cur + ".new"
        if os.path.exists(staged):
            os.remove(staged)
        shutil.copy2(new_exe, staged)
        with open(staged, "rb") as f:
            os.fsync(f.fileno())
        os.rename(cur, bak)
        os.replace(staged, cur)
        subprocess.Popen([cur], creationflags=CREATE_NO_WINDOW)
        return True
    except Exception:
        # 실패 시 되돌리기
        try:
            bak = cur + ".old"
            if os.path.exists(bak) and not os.path.exists(cur):
                os.rename(bak, cur)
        except Exception:
            pass
        return False


def cleanup_old():
    """이전 버전 exe 잔재(.old/.new) 정리."""
    try:
        for suffix in (".old", ".new"):
            bak = sys.executable + suffix
            if getattr(sys, "frozen", False) and os.path.exists(bak):
                os.remove(bak)
    except Exception:
        pass
