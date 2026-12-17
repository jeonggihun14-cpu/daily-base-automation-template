# Daily Base — Notion Planner Cloud Automation Template (Public)

**Daily Base · 대학생용 / 직장인용** 노션 플래너를 PC가 꺼져 있어도 **24시간 무료 클라우드(GitHub Actions · Cloudflare Workers · Google Apps Script)**로 자동 운영하기 위한 공식 배포 템플릿입니다.

## 주요 기능
- **매일 오전 07:00 (KST)**: 오늘 습관·저널(서울 날씨 + 오늘 마감 체크리스트 모닝 브리핑) 자동 생성, 인박스 접두어 자동 분류, 미완료 이월, Top 3 리셋, 완료↔Status 동기화, 반복/공휴일 예외, `[복습]` 에빙하우스 간격 반복, 구독료 자동 가계부 등록, 행정·의료 만료 리마인더, 도서 저자·표지 자동 입력
- **매일 오후 09:00 (KST)**: 남은 마감 할 일·습관 체크 텔레그램/디스코드 저녁 리마인드 (선택)
- **매주 일요일 오후 09:00 (KST)**: 주간 회고 초안 생성, 미완료 월요일 정리, 30일 지난 완료 항목 자동 아카이빙, JSON 자동 백업

## 3분 시작하기 (구매자/사용자용)
1. 이 저장소 우측 상단 **`Use this template` → `Create a new repository`** 클릭 (**반드시 `Private` 선택!**)
2. `config.example.json`을 복사해 `config.json`을 만들고, 본인이 복제한 노션 템플릿의 DB ID들을 입력합니다. *(안 쓰는 DB는 빈 문자열 `""`로 두면 자동 건너뜁니다.)*
3. [Notion 개발자 연결](https://www.notion.so/profile/integrations)에서 API 토큰을 생성하고, 복제한 `Daily Base` 페이지에 **`콘텐츠 사용 권한`**을 부여합니다.
4. 본인 Private 저장소 **`Settings → Secrets and variables → Actions`**에 `NOTION_TOKEN`을 등록합니다.
5. **`Actions` 탭 → `Daily Base 매일 아침 자동 정리` → `Run workflow`**로 테스트!

## 보안 설계
- 모든 토큰은 GitHub Secrets / Cloudflare Secrets / GAS 스크립트 속성에만 저장합니다.
- 민감할 수 있는 의료·행정 DB는 기본 백업에서 제외(`INCLUDE_SENSITIVE_BACKUP=false`)됩니다.
- Cloudflare Worker 웹 폼·텔레그램 봇은 `FORM_PIN` / `TELEGRAM_ALLOWED_ID` 미설정 시 기본 차단(Fail-closed)됩니다.
