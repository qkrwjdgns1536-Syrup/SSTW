# -*- coding: utf-8 -*-
"""APP_VERSION → PyInstaller --version-file 생성.

버전 표시가 서로 어긋나던 문제(설치기에는 2.7.0 하드코딩)의 근본 해결 —
앱·exe 파일 정보·설치기가 모두 같은 버전을 보여준다.
"""
import re
import sys
import pathlib

src = pathlib.Path(__file__).parent / "app" / "schedule_timer.py"
v = re.search(r'APP_VERSION = "([^"]+)"', src.read_text(encoding="utf-8")).group(1)
nums = [int(x) for x in (re.findall(r"\d+", v) + ["0", "0", "0", "0"])[:4]]

out = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else "build/file_version.txt")
out.parent.mkdir(parents=True, exist_ok=True)
out.write_text(f"""VSVersionInfo(
  ffi=FixedFileInfo(filevers=({nums[0]}, {nums[1]}, {nums[2]}, {nums[3]}),
                   prodvers=({nums[0]}, {nums[1]}, {nums[2]}, {nums[3]})),
  kids=[StringFileInfo([StringTable('040904B0', [
    StringStruct('FileVersion', '{v}'),
    StringStruct('ProductVersion', '{v}'),
    StringStruct('ProductName', 'SSTW'),
    StringStruct('FileDescription', 'SSTW - School Schedule Timer Widget')])]),
  VarFileInfo([VarStruct('Translation', [1033, 1200])])]
)
""", encoding="utf-8")

# installer.iss 의 버전도 자동 동기화 — 하드코딩 회귀 방지 (사용자 제보: 2.7.0 표시)
iss = pathlib.Path(__file__).parent / "installer.iss"
text = iss.read_text(encoding="utf-8")
new = re.sub(r'#define MyAppVersion "[^"]+"',
             f'#define MyAppVersion "{v}"', text)
if new != text:
    iss.write_text(new, encoding="utf-8")
print(v)