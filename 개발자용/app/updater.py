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
import urllib.request

REPO = "qkrwjdgns1536-Syrup/ScheduleTimer"
ASSET_NAME = "ScheduleTimerWidget.exe"
API_LATEST = f"https://api.github.com/repos/{REPO}/releases/latest"
CREATE_NO_WINDOW = 0x08000000


def _gh(args):
    """gh CLI 호출 — 실패하거나 없으면 None."""
    try:
        r = subprocess.run(["gh"] + args, capture_output=True, text=True,
                           creationflags=CREATE_NO_WINDOW, timeout=90)
        return r.stdout if r.returncode == 0 else None
    except Exception:
        return None


def _urlopen(url, token=None, accept=None, out_path=None):
    req = urllib.request.Request(url)
    req.add_header("User-Agent", "ScheduleTimerWidget")
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    if accept:
        req.add_header("Accept", accept)
    resp = urllib.request.urlopen(req, timeout=120)
    try:
        if out_path:
            with open(out_path, "wb") as f:
                shutil.copyfileobj(resp, f)
            return out_path
        return resp.read()
    finally:
        resp.close()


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
    if data is None:
        if not token:
            return None
        try:
            data = json.loads(_urlopen(API_LATEST, token))
        except Exception:
            return None
    if not data or not data.get("tag_name"):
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
    # 1순위: gh CLI
    if _gh(["release", "download", tag, "-R", REPO, "-p", ASSET_NAME,
            "-D", dest_dir, "--clobber"]) is not None and os.path.exists(out):
        return out
    # 2순위: 토큰으로 GitHub API 에셋 직접 다운로드
    if token:
        try:
            rel = latest_release(token)
            if rel and rel.get("asset_id"):
                _urlopen(f"https://api.github.com/repos/{REPO}/releases/assets/{rel['asset_id']}",
                         token, accept="application/octet-stream", out_path=out)
                if os.path.exists(out) and os.path.getsize(out) > 1_000_000:
                    return out
        except Exception:
            pass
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
        os.rename(cur, bak)
        shutil.copy2(new_exe, cur)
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
    """이전 버전 exe 잔재(.old) 정리."""
    try:
        bak = sys.executable + ".old"
        if getattr(sys, "frozen", False) and os.path.exists(bak):
            os.remove(bak)
    except Exception:
        pass
