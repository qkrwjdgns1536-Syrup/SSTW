# SSTW — AI 협업용 완전 브리프 (이 프롬프트를 다른 AI에게 그대로 전달하세요)

너는 Windows 데스크톱 앱 **SSTW(School Schedule Timer Widget, 시간표 타이머 위젯)**의 개발을 이어받는다. 아래 지식·상황·요구를 전부 반영해 **버그를 고치고 개선**하라. 한국어로 소통하라.

## 1. 프로젝트 개요
- **GitHub 저장소**: https://github.com/qkrwjdgns1536-Syrup/SSTW
- **사용자 설치**: `https://github.com/qkrwjdgns1536-Syrup/SSTW/releases/latest/download/SSTW-setup.exe` — 파일 1개만 받아 더블클릭 설치. 설치 후 설치 파일을 지워도 계속 동작. 제거는 "SSTW 삭제" 1개. (파일 1개 원칙)
- **소스 위치**: 저장소 루트의 `개발자용/app/` — Python 3.14, **Tkinter + ctypes만 사용**(외부 패키지 금지). 한국어 UI.
- **앱 성격**: Windows 바탕화면에 떠 있는 설치형 시간표 카운트다운 위젯(교사용). 학교 시간표·급식(NEIS)·교사 개인 시간표(컴시간) 연동.
- **파일 구성**: `schedule_timer.py`(메인·설정·시간표창), `memo.py`(포스트잇 메모), `dday.py`(D-Day), `neis.py`(NEIS API·캐시), `comci.py`(컴시간 역공학 프로토콜), `updater.py`(WinINet 업데이트), `ime_fix.py`(한글 IME), `collapse.py`(동그라미 축소), `resize.py`(크기조절). 빌드: `개발자용/gen_ver.py`(버전 자동 동기화) → PyInstaller(--onefile --windowed, --version-file) → Inno Setup 6(`installer.iss`). `mirror_push.py` = jsDelivr 미러 동기.

## 2. 기능 전체
1. **지금 교시 카운트다운** — "지금 · 3교시" + 남은 시간, 종료 5분 전 노랑/1분 전 빨강 + 알림음, 일정 끝나면 날짜("2026년 11월 27일 (금)")와 시각 표시
2. **요일별 시간표 그룹** — 예: 월수금(6교시)/화목(7교시), 그룹별 요일·교시 설정, 시간 자동 콜론(1212→12:12), 오전/오후 입력
3. **메모(포스트잇)** — 다중 메모, 자동 저장, Ctrl+Z/Y, 글자별 굵기·크기·글씨 색·형광펜, 구글 Keep식 체크박스(☐/☑), 크기 조절, 📌 고정, 더블클릭 동그라미 축소, 닫기 시 "닫기만/완전 삭제" 선택
4. **D-Day** — 캘린더 선택, 위젯 상단에 가장 가까운 D-Day 표시
5. **시간표 창** — 학급 시간표(NEIS) / 내 수업(교사) 시간표(컴시간) 전환, 월~금 격자, "🍚 점심시간" 막대, 1px 구분선, **지금 교시 칸 배경 강조**, **변경 교시는 다음 주로 바뀌기 전까지 계속 강조**(★ 변경 N곳)
6. **급식 창** — NEIS 급식 (이름은 `@` 앞부분만 표시)
7. **학교 설정** — 학교명 검색→학교코드 자동 입력, **학교코드 직접 입력으로도 조회 가능**, 교사 이름 입력→컴시간에서 자동 조회(과목 필터, 마스킹 이름(성만/일부) 매칭, 후보 드롭다운, "내 수업" 칩 필터), 학년·반=담임, NEIS 인증키(무료 발급, 없으면 5개 제한)
8. **UI/위젯** — 전체화면 모드, 투명도 슬라이더, 색 조합 4종(dark_amber/light_navy/dark_green/warm_light — 전체 창 동시 반영), 창 위치 기억(win_pos), 📌 고정=항상 위/해제=아래, Ctrl+Alt+P, 크기 조절(가장자리 드래그), 자동 시작
9. **자동 업데이트** — GitHub Releases + **jsDelivr 미러 4중 폴백**(① 공개 URL ② cdn.jsdelivr.net/…@release-mirror/SSTW.bin ③ gh CLI ④ 토큰 API), 무음 교체(실행 중 exe → .old rename 후 교체), 업데이트 실패 시 원인 상세 표시
10. **백업** — 내보내기/가져오기(파일 1개 JSON), 제거 시 데이터 보관/삭제 선택
11. **오프라인 대응** — 네트워크 실패 시 최근 캐시 표시("오프라인 · 날짜 기준 캐시"), 모든 네트워크=8~30초 타임아웃+백그라운드 스레드

## 3. 최우선 버그 — 반드시 포함·수정 (우선순위순)
### ① 메모 한글 IME 흰 배경 (★최우선★)
- **증상**: 메모 tk.Text(배경 #fdf3a0 노랑)에서 한글 조합 시 커서 옆 **흰 배경 사각형(파란 테두리)** 안에 조합 글자가 뜸. 기대는 메모 배경색 인라인 표시. "입"은 인라인/"력"은 흰 박스로 중첩 흔적. 제목 Entry에서도 동일.
- **핵심 파일**: `ime_fix.py` (WM_IME_SETCONTEXT에서 ISC_SHOWUICOMPOSITIONWINDOW/ISC_SHOWUIGUIDELINE 비트 제거 + ImmSetCompositionWindow 화면 밖 유배 + GCS_COMPSTR 인라인 삽입), `memo.py`의 `install()` 호출부.
- **가설**: WM_IME_COMPOSITION에서 GCS_RESULTSTR만 처리 후 return 0하고 **GCS_COMPSTR-only 메시지가 DefSubclassProc으로 넘어가 Tk/DefWindowProc 기본 조합 렌더링(흰 박스)을 유발**. 기타 후보: SetWindowSubclass 실패, Win11 TSF IME가 ISC_SHOWUICOMPOSITIONWINDOW 무시, Tk 자체 조합 렌더링 중첩.
- **재현**: SendInput이 차단된 환경이므로 실제 타이핑 불가 → WM_IME_STARTCOMPOSITION/WM_IME_COMPOSITION(GCS_COMPSTR) 합성 + ImmSetCompositionStringW(SCS_SETSTR) 후 PrintWindow 캡처 → 흰 픽셀 검사. 진단 스켈레톤: `C:/Users/qkrwj/AppData/Local/Temp/diag_ime_box.py`.
- **검증**: 인라인 배경 = 위젯 bg(#fdf3a0), #ffffff 배경 0곳, install() 2곳(text/title_entry) 유지, 조합 시작/진행/종료 라이프사이클, 합성 IMM 재현 흰 픽셀 0.
- **참고**: 이 버그는 많은 AI가 시도했으나 미해결. Win32 IMM 메시지 흐름 단위로 근본 원인을 규명하고 수정하라.

### ② 학교 인터넷 — NEIS 인증키 확인 시 강제종료 후 재실행 안 됨
인증키 입력 → [확인] → 앱이 강제종료되고 다시 켜지지 않음. 방어 코드와 싱글턴 hung 가드를 넣었으나 **학교 네트워크 실환경에서 재현·근본 해결 필요**. 추정: 백그라운드 스레드의 Tk 콜백 예외, WinINet 프록시 환경 크래시, 또는 죽은 프로세스의 뮤텍스 유지로 새 인스턴스가 자기 종료("다시 안 켜짐").

### ③ 학교코드 불러오기 안 됨 — ✅ 원인 규명·수정됨(v2.11.5)
진짜 원인은 ④의 내부 오류(NameError)와 동일 — 학교코드 직접 입력·조회 경로 자체는 정상(_picked_school: ① 코드 직접 입력 ② 목록 선택). 같은 회귀였음.
- 학교코드를 **직접 입력해서 시간표를 불러올 수 있게** 해야 함(입력창은 있으나 실패 경로 확인 필요).
- `_picked_school()`은 ① 코드 직접 입력 ② 목록 선택 순 — 실패 원인 추적.

### ④ 컴시간(comci) 무응답 — ✅ 원인 규명·수정됨(v2.11.5)
- **진짜 원인**: 서버 불량이 아니라 **자체 코드 버그** — `updater._urlopen_post`가 `timeout_ms` 미정의 NameError를 일으켜 모든 컴시간 POST가 실패 → 앱이 "컴시간 서버가 응답하지 않아요"로 표시. v2.11.5에서 수정·검증(신길중 95021 교사 59명 실측 성공).
- **서버 상태**: comci.net:4082 정상(`/st` 200, 프로토콜 상수 추출·암복호화 정상). comci.py는 역공학 프로토콜(X-Hour-Token + AES/XOR, path/tp/suf 상수 로테이션) 사용 — 요청 간격 2.5초 + 백오프(0/6/15초) 재시도 내장.
- **남은 관찰**: 서버 상수 로테이션 시 `_session()` 추출 재확인, 간헐 404/레잇리밋은 백오프로 대응 중.

## 4. 메모 — 완료된 개선 + 남은 요구
- ✅ 완료: 하단 서식 바 두께 축소, 글씨 색 변경, 형광펜(색 선택+토글 해제), Ctrl+B 굵게, 체크박스 복사 시 박스 미포함(버그 수정), 체크박스 긴 줄 wrap 시 들여쓰기(lmargin), 굵기 혼합 선택에서 크기 변경 시 굵기 유지(버그 수정)
- **남은 목표: 구글 Keep 메모 수준**. ⚠️ **중요 원칙: 새 기능은 반드시 사용자에게 "이런 기능 넣을까요?"라고 물어보고 허락("넣어봐")을 받은 뒤에만 추가할 것. 마음대로 추가 금지.**
- 타임라인 메모: 서식은 "선택한 글자에만" 적용(전체 아님) — 이 원칙 유지. 저장은 `note["spans"]`(오프셋 범위, f_/c_/h_ 태그).

## 5. 디자인 원칙
- 위젯답게(바탕화면 친화), **설정창은 일반 창**(위젯 스타일 금지), 격자는 1px 구분선, 변경 강조=실제 데이터 변경만(이름 바꿈·재검색·소스 전환은 강조 X), 모든 보조 창은 타이머 기준 배치 + 위치 기억, 색 조합 1개 선택 = 전체 창 동시 반영.

## 6. 학교 컴퓨터 문제 (매우 중요)
- **학교 네트워크에서 업데이트가 안 됨** → 근본 원인: 기존 updater가 gh CLI 또는 GitHub 토큰이 필수(학교 PC엔 둘 다 없음) + api.github.com 차단 가능성 + 8초 타임아웃. → **해결책(적용됨)**: 무인증 공개 다운로드 URL + jsDelivr 미러(.bin 우회 — jsDelivr은 .exe를 403 차단함) + 30초 타임아웃 + 버전 확인 리다이렉트/HTML 파싱 폴백.
- **참고 프로그램(분석 완료)**: 파일리(Filee, https://filee.sh/ko/ , https://github.com/KnifeLemon/Filee ) = 자체 CDN `dl.filee.sh` 사용 / 쌤보드(호똑쌤) = Electron + electron-updater(GitHub `esquire0-cell/deploy`) / 스쿨보드(황성재, schoolboard.cc) = GitHub Releases + Supabase. 이들은 학교에서 업데이트가 됨 — 서버 전략 차이를 벤치마크하라.
- **학교에서 실행 자체가 안 되는 가능성**: SmartScreen("Windows가 PC를 보호했습니다") — 코드 서명 없음. 설치·실행 UX 개선 여지.

## 7. 기술 제약 (엄수)
1. **가벼움 최우선**: 외부 패키지 금지(Python stdlib+Tkinter+ctypes), exe ~9.3MB 목표, 상시 폴링/타이머 금지(이벤트 기반), RAM ~40MB 유지
2. **네트워크**: 전부 WinINet(ctypes — urllib/ssl 미포함으로 가벼움 유지), 타임아웃 8초(확인)/30초(다운로드), 백그라운드 스레드 + `after_idle` UI 갱신, 스레드에서 Tk 직접 호출 금지
3. **저장**: 원자적(tmp+rename) + `.bak` 유지 + 손상 시 복구(config/memo/dday 공통)
4. **개인정보**: 선생님 이름·명단은 디스크에 절대 저장 금지(조회는 세션 메모리만, 스냅샷은 해시 식별자만)
5. **테스트**: APPDATA 리다이렉트 + rmtree 격리, messagebox 스텁, 마지막 `sys.stdout.flush()` + `os._exit(0)`, 콘솔 cp949 → `python t.py 2>&1 | iconv -f utf-8 -t utf-8 -c`, bash heredocs 금지(write 도구), Tk `cget` 값은 `str()` 감싸기
6. **빌드/릴리스**: `APP_VERSION` 단일 소스(`schedule_timer.py`) → `gen_ver.py`가 exe 파일정보·`installer.iss` 자동 동기화 → PyInstaller(`--version-file` 절대경로) → ISCC. **릴리스·태그는 항상 최신 1개만**(이전 전부 삭제). 릴리스 에셋: `SSTW-setup.exe` + `SSTW.exe`(업데이트용). 릴리스마다 `mirror_push.py <exe> <버전>`로 jsDelivr 미러 갱신 + README 버전 기록 갱신 + git push(선서 8).
7. **무음 업데이트 검증**: taskkill → `LOCALAPPDATA\Programs\SSTW\SSTW.exe` 교체 → md5 일치 → 재시작 → 프로세스 2개 확인

## 8. 산출물 요구
- 버그 수정·개선 구현 + **동반 테스트**(임시: `C:/Users/qkrwj/AppData/Local/Temp/`) + 회귀 통과 확인
- 커밋 메시지: 한국어 한 줄 요약
- 작업 보고: 근본 원인(코드 근거), 수정 내역(파일/함수별), 테스트 결과 원문, 남은 위험
- **메모 '한글 흰 배경' 버그(①)를 최우선으로** 다루고, 해결 시 근본 원인을 상세히 설명할 것

## 9. 현재 상태 (인계 시점)
- 최신 릴리스: v2.11.4 (학교 업데이트 근본 해결·백업·오프라인 캐시·config 복구 등 반영됨)
- 소스에 이미 반영됨: 메모 7종 수정, 시간표 지금 교시 색·변경 강조 지속, 크래시 방어(NEIS 키/싱글턴 hung) — 커밋 d00e8fa
- v2.11.5 릴리스됨: 컴시간 조회 복구(내부 NameError 회귀 수정), 메모 7종 개선, 시간표 지금 교시 강조·변경 강조 지속, 크래시 방어
- 미해결: ① IME 흰 배경(최우선), ② 학교 인터넷 키 확인 크래시 실환경 재현 — ③④는 원인 규명·수정 완료
- 선서 9개(저장소 PLEDGE.md) 준수 — 특히 가벼움(용량·전력 실측), 전부 테스트, 파일 1개 설치, 항상 최신만, GitHub 자동 push·글 갱신