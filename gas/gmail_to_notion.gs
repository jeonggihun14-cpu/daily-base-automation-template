/**
 * Gmail → 노션 자동 등록 (Google Apps Script · 100% 클라우드 무료)
 *
 * [기능 1] Gmail에서 'Notion' 라벨을 붙인 메일 → 할 일 목록(인박스) 자동 등록
 *          (제목에 [업무]/[직장] 포함 시 직장인용, 그 외 TARGET_PLANNER 기본값)
 * [기능 2] Gmail에서 'Notion-Card' 라벨이 붙은 카드 승인 메일 → 지출·수입 내역 자동 등록
 *
 * [보안 & 중복 방지]
 * - 처리된 메일은 라벨을 제거하고 'Notion-Done' 라벨을 붙여 중복 등록을 원천 차단합니다.
 * - 메일 전문 전체 대신 발신자·제목·Gmail 바로가기 링크만 저장해 민감 정보 노출을 최소화합니다.
 *
 * [2분 세팅 방법]
 * 1. https://script.google.com 접속 → 새 프로젝트(또는 기존 GAS 프로젝트에 파일 추가)
 * 2. 프로젝트 설정 → 스크립트 속성 추가:
 *    - NOTION_TOKEN   : Notion API 통합 시크릿
 *    - TARGET_PLANNER : "student" (대학생용) 또는 "office" (직장인용)
 * 3. 트리거 추가: syncGmailToNotion → 시간 기반 → 분 타이머 → 15분마다
 */

const GMAIL_NOTION_VERSION = "2022-06-28";
const GMAIL_DBS = {
  student: {
    tasks: "YOUR_STUDENT_TASKS_DB_ID",
    ledger: "YOUR_STUDENT_LEDGER_DB_ID",
  },
  office: {
    tasks: "YOUR_OFFICE_TASKS_DB_ID",
    ledger: "YOUR_OFFICE_LEDGER_DB_ID",
  },
};

function syncGmailToNotion() {
  const props = PropertiesService.getScriptProperties();
  const token = props.getProperty("NOTION_TOKEN");
  const defaultTarget = props.getProperty("TARGET_PLANNER") || "student";
  if (!token) throw new Error("스크립트 속성에 NOTION_TOKEN을 먼저 등록해 주세요.");

  const doneLabel = getOrCreateLabel_("Notion-Done");
  processTaskEmails_(token, defaultTarget, doneLabel);
  processCardEmails_(token, defaultTarget, doneLabel);
}

function processTaskEmails_(token, defaultTarget, doneLabel) {
  const srcLabel = GmailApp.getUserLabelByName("Notion");
  if (!srcLabel) return;

  const threads = srcLabel.getThreads(0, 20);
  threads.forEach((thread) => {
    const msg = thread.getMessages()[thread.getMessageCount() - 1];
    const subject = (msg.getSubject() || "(제목 없는 메일)").trim();
    const sender = (msg.getFrom() || "").replace(/<[^>]+>/g, "").trim();
    const receivedDate = Utilities.formatDate(msg.getDate(), "Asia/Seoul", "yyyy-MM-dd");
    const mailUrl = "https://mail.google.com/mail/u/0/#inbox/" + thread.getId();

    const target = /\[(업무|직장|회의|보고)\]/.test(subject)
      ? "office"
      : /\[(과제|시험|퀴즈|팀플|대학)\]/.test(subject)
        ? "student"
        : defaultTarget;

    const dbId = (GMAIL_DBS[target] || GMAIL_DBS.student).tasks;
    const properties = {
      "이름": { title: [{ text: { content: "[메일] " + subject.slice(0, 120) } }] },
      "Status": { select: { name: "시작 전" } },
      "Due Date": { date: { start: receivedDate } },
    };
    if (target === "office") {
      properties["구분"] = { select: { name: "💼 업무" } };
    }

    const children = [
      {
        object: "block",
        type: "callout",
        callout: {
          icon: { type: "emoji", emoji: "📧" },
          rich_text: [
            {
              type: "text",
              text: { content: "발신자: " + sender + "\n수신일: " + receivedDate },
            },
          ],
        },
      },
      {
        object: "block",
        type: "paragraph",
        paragraph: {
          rich_text: [
            {
              type: "text",
              text: { content: "Gmail 원문 열기 →", link: { url: mailUrl } },
            },
          ],
        },
      },
    ];

    gmailNotionPost_(token, "/pages", {
      parent: { database_id: dbId },
      properties: properties,
      children: children,
    });

    thread.removeLabel(srcLabel);
    thread.addLabel(doneLabel);
  });
}

function processCardEmails_(token, defaultTarget, doneLabel) {
  const cardLabel = GmailApp.getUserLabelByName("Notion-Card");
  if (!cardLabel) return;

  const dbId = (GMAIL_DBS[defaultTarget] || GMAIL_DBS.student).ledger;
  const threads = cardLabel.getThreads(0, 20);
  threads.forEach((thread) => {
    const msg = thread.getMessages()[thread.getMessageCount() - 1];
    const subject = (msg.getSubject() || "카드 결제").trim();
    const plain = msg.getPlainBody() || "";
    const dateStr = Utilities.formatDate(msg.getDate(), "Asia/Seoul", "yyyy-MM-dd");

    // 금액 추출 (예: 12,500원 또는 12500원)
    const amtMatch = (subject + " " + plain).match(/([0-9]{1,3}(?:,[0-9]{3})+|[0-9]{3,})\s*원/);
    const amount = amtMatch ? Number(amtMatch[1].replace(/,/g, "")) : null;

    const properties = {
      "항목": { title: [{ text: { content: "[카드] " + subject.slice(0, 80) } }] },
      "날짜": { date: { start: dateStr } },
      "구분": { select: { name: "지출" } },
      "결제수단": { select: { name: "신용카드" } },
      "지출 규모": { select: { name: amount && amount >= 50000 ? "고액/핵심" : "소액/일상" } },
      "메모": { rich_text: [{ text: { content: "Gmail 자동 등록" } }] },
    };
    if (amount !== null && !isNaN(amount)) {
      properties["금액"] = { number: amount };
    }

    gmailNotionPost_(token, "/pages", {
      parent: { database_id: dbId },
      properties: properties,
    });

    thread.removeLabel(cardLabel);
    thread.addLabel(doneLabel);
  });
}

function getOrCreateLabel_(name) {
  return GmailApp.getUserLabelByName(name) || GmailApp.createLabel(name);
}

function gmailNotionPost_(token, path, payload) {
  const res = UrlFetchApp.fetch("https://api.notion.com/v1" + path, {
    method: "post",
    contentType: "application/json",
    headers: {
      Authorization: "Bearer " + token,
      "Notion-Version": GMAIL_NOTION_VERSION,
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

