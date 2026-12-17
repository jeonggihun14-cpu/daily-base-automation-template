/**
 * Daily Base 클라우드 빠른 입력 서버 (Cloudflare Workers 무료 플랜)
 * - GET  /          : PC·모바일 공통 1열 다크모드 웹 빠른 입력 폼
 * - POST /api/add   : 웹 폼 → Notion 할 일 목록(인박스) 등록
 * - POST /telegram  : 텔레그램 봇 웹훅 → 자연어 날짜 해석 후 Notion 등록
 *
 * 필수 Cloudflare Worker Secrets:
 *   NOTION_TOKEN         : Notion API 통합 시크릿
 * 선택 Secrets:
 *   FORM_PIN             : 웹 폼 간단 비밀번호 (설정 시 입력 필요)
 *   TELEGRAM_BOT_TOKEN   : 텔레그램 봇 토큰 (봇 사용 시)
 *   TELEGRAM_ALLOWED_ID  : 허용할 본인 텔레그램 chat_id (보안용)
 */

const NOTION_VERSION = "2022-06-28";
const TASKS_DB = {
  student: "YOUR_STUDENT_TASKS_DB_ID",
  office: "YOUR_OFFICE_TASKS_DB_ID",
};

function kstToday(offsetDays = 0) {
  const now = new Date(Date.now() + 9 * 3600 * 1000 + offsetDays * 86400 * 1000);
  return now.toISOString().slice(0, 10);
}

function parseNaturalInput(rawText, defaultTarget = "student") {
  let text = (rawText || "").trim();
  let target = defaultTarget;

  if (text.startsWith("/직장 ") || text.startsWith("/업무 ")) {
    target = "office";
    text = text.replace(/^\/(직장|업무)\s+/, "");
  } else if (text.startsWith("/학생 ") || text.startsWith("/대학 ")) {
    target = "student";
    text = text.replace(/^\/(학생|대학)\s+/, "");
  }

  let dueDate = null;
  const isoMatch = text.match(/\b(\d{4}-\d{2}-\d{2})\b/);
  if (isoMatch) {
    dueDate = isoMatch[1];
    text = text.replace(isoMatch[0], "").trim();
  } else if (/모레(까지)?/.test(text)) {
    dueDate = kstToday(2);
    text = text.replace(/모레(까지)?/g, "").trim();
  } else if (/내일(까지)?/.test(text)) {
    dueDate = kstToday(1);
    text = text.replace(/내일(까지)?/g, "").trim();
  } else if (/오늘(까지)?/.test(text)) {
    dueDate = kstToday(0);
    text = text.replace(/오늘(까지)?/g, "").trim();
  }

  return { title: text || rawText.trim(), target, dueDate };
}

async function createNotionTask(env, { title, target, dueDate }) {
  const dbId = TASKS_DB[target] || TASKS_DB.student;
  const properties = {
    이름: { title: [{ text: { content: title } }] },
    Status: { select: { name: "시작 전" } },
  };
  if (dueDate) {
    properties["Due Date"] = { date: { start: dueDate } };
  }
  if (title.includes("[긴급]")) {
    properties["Priority"] = { select: { name: "긴급" } };
  }
  if (target === "student") {
    const map = { "[과제]": "과제", "[퀴즈]": "퀴즈", "[시험]": "중간고사", "[팀플]": "팀플" };
    for (const [tag, val] of Object.entries(map)) {
      if (title.includes(tag)) {
        properties["학업 유형"] = { select: { name: val } };
        break;
      }
    }
  } else {
    if (title.includes("[업무]") || title.includes("[회의]") || title.includes("[보고]")) {
      properties["구분"] = { select: { name: "💼 업무" } };
    } else if (title.includes("[개인]") || title.includes("[약속]")) {
      properties["구분"] = { select: { name: "🏠 개인" } };
    }
  }

  const resp = await fetch("https://api.notion.com/v1/pages", {
    method: "POST",
    headers: {
      Authorization: `Bearer ${env.NOTION_TOKEN}`,
      "Notion-Version": NOTION_VERSION,
      "Content-Type": "application/json",
    },
    body: JSON.stringify({ parent: { database_id: dbId }, properties }),
  });

  if (!resp.ok) {
    const err = await resp.text();
    throw new Error(`Notion error (${resp.status}): ${err}`);
  }
  return await resp.json();
}

const WEB_FORM_HTML = `<!doctype html>
<html lang="ko">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Daily Base 빠른 입력</title>
  <style>
    body { font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; background:#141414; color:#f1f1f1; margin:0; padding:24px 16px; display:flex; justify-content:center; }
    .card { width:100%; max-width:440px; background:#1f1f1f; border:1px solid #303030; border-radius:16px; padding:20px; }
    h1 { font-size:18px; margin:0 0 14px; }
    label { display:block; font-size:13px; color:#aaa; margin:12px 0 6px; }
    input, select, button { width:100%; box-sizing:border-box; padding:12px; border-radius:10px; border:1px solid #383838; background:#151515; color:#fff; font-size:15px; }
    button { margin-top:16px; background:#2ea043; border:none; font-weight:600; cursor:pointer; }
    button:disabled { opacity:0.6; }
    #msg { margin-top:12px; font-size:14px; min-height:20px; }
  </style>
</head>
<body>
  <div class="card">
    <h1>📥 Daily Base 1초 빠른 입력</h1>
    <form id="f">
      <label>대상 플래너</label>
      <select id="target">
        <option value="student">🌿 Daily Base · 대학생용</option>
        <option value="office">💼 Daily Base · 직장인용</option>
      </select>
      <label>할 일 (예: [과제] 레포트 내일까지 / [업무] 보고서 오늘)</label>
      <input id="text" placeholder="할 일을 한 줄로 입력하세요" required autofocus />
      <label>간편 PIN (설정된 경우만 입력)</label>
      <input id="pin" type="password" placeholder="선택 사항" />
      <button type="submit" id="btn">노션 인박스에 등록</button>
    </form>
    <div id="msg"></div>
  </div>
  <script>
    const f = document.getElementById('f'), msg = document.getElementById('msg'), btn = document.getElementById('btn');
    f.addEventListener('submit', async (e) => {
      e.preventDefault();
      btn.disabled = true; msg.textContent = '등록 중...';
      try {
        const res = await fetch('/api/add', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            target: document.getElementById('target').value,
            text: document.getElementById('text').value,
            pin: document.getElementById('pin').value,
          }),
        });
        const data = await res.json();
        if (!res.ok) throw new Error(data.error || '등록 실패');
        msg.textContent = '✅ 등록 완료: ' + data.title + (data.dueDate ? ' (' + data.dueDate + ')' : '');
        document.getElementById('text').value = '';
      } catch (err) {
        msg.textContent = '❌ ' + err.message;
      } finally { btn.disabled = false; }
    });
  </script>
</body>
</html>`;

export default {
  async fetch(request, env) {
    const url = new URL(request.url);

    if (request.method === "GET" && url.pathname === "/") {
      return new Response(WEB_FORM_HTML, {
        headers: { "Content-Type": "text/html; charset=utf-8" },
      });
    }

    if (request.method === "POST" && url.pathname === "/api/add") {
      try {
        if (!env.FORM_PIN) {
          return Response.json(
            { error: "보안을 위해 Cloudflare Secret에 FORM_PIN을 먼저 설정해 주세요." },
            { status: 503 }
          );
        }
        const body = await request.json();
        if (String(body.pin || "") !== String(env.FORM_PIN)) {
          return Response.json({ error: "PIN이 일치하지 않습니다." }, { status: 401 });
        }
        const parsed = parseNaturalInput(body.text, body.target || "student");
        await createNotionTask(env, parsed);
        return Response.json({ ok: true, ...parsed });
      } catch (err) {
        return Response.json({ error: err.message }, { status: 500 });
      }
    }

    if (request.method === "POST" && url.pathname === "/telegram") {
      try {
        if (!env.TELEGRAM_ALLOWED_ID) {
          return new Response("TELEGRAM_ALLOWED_ID not configured", { status: 503 });
        }
        if (env.TELEGRAM_WEBHOOK_SECRET) {
          const hdr = request.headers.get("X-Telegram-Bot-Api-Secret-Token") || "";
          if (hdr !== env.TELEGRAM_WEBHOOK_SECRET) {
            return new Response("unauthorized", { status: 401 });
          }
        }
        const update = await request.json();
        const message = update.message;
        if (!message || !message.text) return new Response("ok");
        const chatId = String(message.chat.id);
        if (chatId !== String(env.TELEGRAM_ALLOWED_ID)) {
          return new Response("forbidden", { status: 403 });
        }
        const parsed = parseNaturalInput(message.text, "student");
        await createNotionTask(env, parsed);
        if (env.TELEGRAM_BOT_TOKEN) {
          const reply = `✅ 노션 등록 완료 (${parsed.target === "office" ? "직장인용" : "대학생용"})\n• ${parsed.title}${parsed.dueDate ? `\n• 마감일: ${parsed.dueDate}` : ""}`;
          await fetch(`https://api.telegram.org/bot${env.TELEGRAM_BOT_TOKEN}/sendMessage`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ chat_id: chatId, text: reply }),
          });
        }
        return new Response("ok");
      } catch (err) {
        return new Response(err.message, { status: 500 });
      }
    }

    return new Response("Not Found", { status: 404 });
  },
};

