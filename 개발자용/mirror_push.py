# -*- coding: utf-8 -*-
"""mirror_push.py — jsDelivr 2차 미러 동기 (릴리스마다 실행)

사용법: python mirror_push.py <exe 경로> <버전>
역할: release-mirror 브랜치를 "커밋 1개"로 강제 갱신(항상 최신만 유지 정책)하고
     jsDelivr 캐시를 비운다. 학교 네트워크에서 github.com 조차 막힐 때
     cdn.jsdelivr.net 으로 앱이 업데이트를 받을 수 있게 한다.
"""
import os, sys, shutil, subprocess, tempfile

REPO_URL = "https://github.com/qkrwjdgns1536-Syrup/SSTW.git"
GH_PATH = "qkrwjdgns1536-Syrup/SSTW"
PURGE = ("https://purge.jsdelivr.net/gh/" + GH_PATH + "@release-mirror/SSTW.bin",
         "https://purge.jsdelivr.net/gh/" + GH_PATH + "@release-mirror/version.txt")

def main():
    if len(sys.argv) < 3:
        print("usage: python mirror_push.py <exe> <version>")
        return 1
    exe, ver = sys.argv[1], sys.argv[2]
    if not os.path.exists(exe):
        print("exe not found:", exe)
        return 1
    tmp = tempfile.mkdtemp(prefix="sstw_mirror_")
    try:
        subprocess.run(["git", "init", "-q", tmp], check=True)
        subprocess.run(["git", "-C", tmp, "remote", "add", "origin", REPO_URL], check=True)
        subprocess.run(["git", "-C", tmp, "checkout", "--orphan", "release-mirror"], check=True)
        shutil.copy2(exe, os.path.join(tmp, "SSTW.bin"))  # .exe 는 jsDelivr 403 차단 — .bin 로 우회
        with open(os.path.join(tmp, "version.txt"), "w", encoding="utf-8") as f:
            f.write(ver + "\n")
        subprocess.run(["git", "-C", tmp, "add", "-f", "SSTW.bin", "version.txt"], check=True)
        subprocess.run(["git", "-C", tmp, "-c", "user.name=sstw-release",
                        "-c", "user.email=sstw@local", "commit", "-q",
                        "-m", "release mirror v" + ver], check=True)
        subprocess.run(["git", "-C", tmp, "push", "-f", "-q", "origin", "release-mirror"],
                       check=True)
        print("pushed release-mirror v" + ver)
        # jsDelivr 캐시 무효화 (실패해도 자동 갱신됨 — 12시간 내)
        try:
            import urllib.request
            for u in PURGE:
                urllib.request.urlopen(u, timeout=15).read()
            print("jsdelivr cache purged")
        except Exception as ex:
            print("purge skipped:", ex)
        return 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

if __name__ == "__main__":
    sys.exit(main())