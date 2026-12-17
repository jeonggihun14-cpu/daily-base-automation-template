/**
 * 구글 캘린더 → 노션 Time Blocks (일일·주간 일정) 단방향 자동 동기화 (Google Apps Script)
 *
 * [2분 세팅 방법]
 * 1. https://script.google.com 접속 → '새 프로젝트' 생성 → 이 코드 전체 붙여넣기
 * 2. 왼쪽 톱니바퀴(프로젝트 설정) → 스크립트 속성 추가:
 *    - NOTION_TOKEN : Notion API 통합 시크릿
 *    - TARGET_PLANNER : "student" (대학생용) 또는 "office" (직장인용) 또는 "all"
 * 3. 왼쪽 시계 아이콘(트리거) → '+ 트리거 추가':
 *    - 함수: syncGoogleCalendarToNotion
 *    - 이벤트 소스: 시간 기반 → 시간 타이머 → 매시간
 */

const NOTION_VERSION = "2022-06-28";
const TIME_BLOCKS_DB = {
  student: "YOUR_STUDENT_TIME_BLOCKS_DB_ID",
  office: "YOUR_OFFICE_TIME_BLOCKS_DB_ID",
};

function syncGoogleCalendarToNotion() {
  const props = PropertiesService.getScriptProperties();
  const token = props.getProperty("NOTION_TOKEN");
  const target = props.getProperty("TARGET_PLANNER") || "student";
  if (!token) throw new Error("스크립트 속성에 NOTION_TOKEN을 먼저 등록해 주세요.");

  const now = new Date();
  const start = new Date(now.getFullYear(), now.getMonth(), now.getDate(), 0, 0, 0);
  const end = new Date(start.getTime() + 7 * 24 * 60 * 60 * 1000);
  const events = CalendarApp.getDefaultCalendar().getEvents(start, end);

  const dbIds = target === "all"
    ? [TIME_BLOCKS_DB.student, TIME_BLOCKS_DB.office]
    : [TIME_BLOCKS_DB[target] || TIME_BLOCKS_DB.student];

  dbIds.forEach((dbId) => {
    const existingKeys = fetchExistingTimeBlockKeys_(token, dbId, start);
    events.forEach((ev) => {
      const title = ev.getTitle() || "(제목 없는 일정)";
      const isAllDay = ev.isAllDayEvent();
      const startIso = isAllDay
        ? Utilities.formatDate(ev.getAllDayStartDate(), "Asia/Seoul", "yyyy-MM-dd")
        : Utilities.formatDate(ev.getStartTime(), "Asia/Seoul", "yyyy-MM-dd'T'HH:mm:ss+09:00");
      const endIso = isAllDay
        ? null
        : Utilities.formatDate(ev.getEndTime(), "Asia/Seoul", "yyyy-MM-dd'T'HH:mm:ss+09:00");

      const dedupeKey = title + "|" + startIso.slice(0, 16);
      if (existingKeys.has(dedupeKey)) return;

      const dateObj = endIso ? { start: startIso, end: endIso } : { start: startIso };
      const payload = {
        parent: { database_id: dbId },
        properties: {
          "일정명": { title: [{ text: { content: title } }] },
          "시간": { date: dateObj },
        },
      };
      notionFetch_(token, "post", "/pages", payload);
      existingKeys.add(dedupeKey);
    });
  });
}

function fetchExistingTimeBlockKeys_(token, dbId, sinceDate) {
  const sinceStr = Utilities.formatDate(sinceDate, "Asia/Seoul", "yyyy-MM-dd");
  const resp = notionFetch_(token, "post", "/databases/" + dbId + "/query", {
    filter: { property: "시간", date: { on_or_after: sinceStr } },
    page_size: 100,
  });
  const keys = new Set();
  (resp.results || []).forEach((page) => {
    const tArr = (page.properties["일정명"] && page.properties["일정명"].title) || [];
    const title = tArr.map((t) => t.plain_text).join("").trim();
    const d = page.properties["시간"] && page.properties["시간"].date;
    if (title && d && d.start) {
      keys.add(title + "|" + d.start.slice(0, 16));
    }
  });
  return keys;
}

function notionFetch_(token, method, path, payload) {
  const res = UrlFetchApp.fetch("https://api.notion.com/v1" + path, {
    method: method,
    contentType: "application/json",
    headers: {
      Authorization: "Bearer " + token,
      "Notion-Version": NOTION_VERSION,
    },
    payload: JSON.stringify(payload),
    muteHttpExceptions: true,
  });
  const code = res.getResponseCode();
  if (code < 200 || code >= 300) {
    throw new Error("Notion API 오류 (" + code + "): " + res.getContentText());
  }
  return JSON.parse(res.getContentText());
}

