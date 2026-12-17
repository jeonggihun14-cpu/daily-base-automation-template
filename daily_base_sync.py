#!/usr/bin/env python3
"""Daily Base (대학생용 · 직장인용) 클라우드 전용 Notion 자동화 스크립트.

설계 원칙:
- 로컬 PC 상주 금지: GitHub Actions 등 클라우드 환경에서만 실행.
- 외부 패키지 없음: Python 3 표준 라이브러리만 사용.
- 시간대 통일: 모든 날짜/시간 계산은 Asia/Seoul (UTC+9) 기준.
- 멱등성(중복 방지): 날짜·제목 기준 중복 체크 후 생성.
- 모바일 가독성: 생성 본문은 1열·토글·체크리스트 위주로 구성.

포함 기능:
  #4  인박스 접두어 자동 분류 ([과제], [시험], [퀴즈], [팀플], [업무], [개인], [긴급])
  #6  일간 습관·저널 페이지 자동 생성
  #8  미완료 할 일 자동 이월
  #9  완료 기반 반복 주기 갱신 (매일/매주/매월 + 완료 이력)
  #10 한국 주말·공휴일 예외 처리 ([평일] 반복 항목은 다음 평일로 이동)
  #12 마감 3일 이내 학업 항목 우선순위 자동 승격
  #13 텔레그램 / 디스코드 아침·저녁·주간 푸시 알림 (선택)
  #19 무료 날씨(Open-Meteo) + 오늘 할 일 모닝 브리핑 본문 자동 삽입
  #21 독서·영화 기록(Media Tracker) 책 제목 기반 저자·링크·표지 자동 채우기 (Google Books API)
  #22 [복습] 에빙하우스 간격 반복 (1→3→7→14→30일) 자동 예약
  #25 고정 지출·구독 결제일 도래 시 지출 내역 자동 등록 + 다음 결제일 갱신
  #26 완료 후 30일 지난 할 일 자동 아카이빙 (대시보드 속도 최적화)
  #27 매주 일요일 주간 회고 초안 자동 생성
  #28 전체 DB 16개 JSON 자동 백업 (Notion 무료 7일 기록 한도 보완)
  +   생활 행정 만료일(D-30/D-7) & 의료·검진 일정(D-3) 자동 할 일 생성
"""

from __future__ import annotations

import argparse
import calendar
import datetime as dt
import json
import os
import pathlib
import sys
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

KST = dt.timezone(dt.timedelta(hours=9))
NOTION_API_BASE = "https://api.notion.com/v1"
NOTION_VERSION = os.environ.get("NOTION_API_VERSION", "2022-06-28")

def load_planners() -> dict[str, dict[str, str]]:
    cfg_path = pathlib.Path(os.environ.get("DAILY_BASE_CONFIG", "config.json"))
    if not cfg_path.exists():
        raise FileNotFoundError(
            f"{cfg_path} 파일이 없습니다. config.example.json을 복사해 본인 Notion DB ID를 입력해 주세요."
        )
    data = json.loads(cfg_path.read_text(encoding="utf-8"))
    return data.get("planners", {})

PLANNERS: dict[str, dict[str, str]] = {}

ACADEMIC_TYPES = {"과제", "퀴즈", "중간고사", "기말고사", "팀플"}
EBBINGHAUS_DAYS = [1, 3, 7, 14, 30]
MEDICAL_ALERT_TYPES = {"병원 예약", "건강검진", "예방접종"}
HABIT_COLUMNS = [
    "Drink water",
    "Focus for 25 minutes",
    "Make your bed",
    "Review today's tasks",
    "독서 20분",
    "운동 30분",
    "하루 회고",
]

KR_FIXED_HOLIDAYS = {
    (1, 1), (3, 1), (5, 5), (6, 6), (8, 15), (10, 3), (10, 9), (12, 25),
}
KR_EXTRA_HOLIDAYS = {
    "2026-02-16", "2026-02-17", "2026-02-18", "2026-03-02",
    "2026-05-24", "2026-05-25", "2026-08-17", "2026-09-24",
    "2026-09-25", "2026-09-26", "2026-10-05",
    "2027-02-06", "2027-02-07", "2027-02-08", "2027-02-09",
    "2027-05-13", "2027-08-16", "2027-09-14", "2027-09-15",
    "2027-09-16", "2027-10-04", "2027-10-11",
}

WMO_WEATHER_KR = {
    0: "맑음 ☀️", 1: "대체로 맑음 🌤️", 2: "구름 조금 ⛅", 3: "흐림 ☁️",
    45: "안개 🌫️", 48: "짙은 안개 🌫️", 51: "가벼운 이슬비 🌦️", 53: "이슬비 🌦️",
    55: "강한 이슬비 🌧️", 61: "약한 비 🌧️", 63: "비 🌧️", 65: "강한 비 🌧️",
    71: "약한 눈 🌨️", 73: "눈 ❄️", 75: "많은 눈 ❄️", 80: "소나기 🌦️", 95: "뇌우 ⛈️",
}


class NotionClient:
    def __init__(self, token: str, dry_run: bool = False) -> None:
        self.token = token
        self.dry_run = dry_run

    def _request(
        self, method: str, path: str, payload: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        url = f"{NOTION_API_BASE}{path}"
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        req = urllib.request.Request(
            url,
            data=data,
            method=method,
            headers={
                "Authorization": f"Bearer {self.token}",
                "Notion-Version": NOTION_VERSION,
                "Content-Type": "application/json",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"Notion API {method} {path} failed ({exc.code}): {body}") from exc

    def query_database(
        self, db_id: str, filter_obj: dict[str, Any] | None = None
    ) -> list[dict[str, Any]]:
        results: list[dict[str, Any]] = []
        cursor: str | None = None
        while True:
            body: dict[str, Any] = {"page_size": 100}
            if filter_obj:
                body["filter"] = filter_obj
            if cursor:
                body["start_cursor"] = cursor
            resp = self._request("POST", f"/databases/{db_id}/query", body)
            results.extend(resp.get("results", []))
            if not resp.get("has_more"):
                break
            cursor = resp.get("next_cursor")
        return results

    def create_page(
        self,
        db_id: str,
        properties: dict[str, Any],
        children: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        if self.dry_run:
            print(f"  [DRY-RUN] create_page({db_id}): {json.dumps(properties, ensure_ascii=False)}")
            return {"id": "dry-run"}
        payload: dict[str, Any] = {
            "parent": {"database_id": db_id},
            "properties": properties,
        }
        if children:
            payload["children"] = children
        return self._request("POST", "/pages", payload)

    def update_page(
        self,
        page_id: str,
        properties: dict[str, Any] | None = None,
        cover_url: str | None = None,
        archived: bool | None = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {}
        if properties is not None:
            payload["properties"] = properties
        if cover_url is not None:
            payload["cover"] = {"type": "external", "external": {"url": cover_url}}
        if archived is not None:
            payload["archived"] = archived
        if self.dry_run:
            print(f"  [DRY-RUN] update_page({page_id}): {json.dumps(payload, ensure_ascii=False)}")
            return {"id": page_id}
        return self._request("PATCH", f"/pages/{page_id}", payload)


# ---------- 속성 추출 & 날짜 유틸 ----------

def get_title(page: dict[str, Any], prop_name: str) -> str:
    prop = page.get("properties", {}).get(prop_name, {})
    return "".join(t.get("plain_text", "") for t in prop.get("title", [])).strip()


def get_rich_text(page: dict[str, Any], prop_name: str) -> str:
    prop = page.get("properties", {}).get(prop_name, {})
    return "".join(t.get("plain_text", "") for t in prop.get("rich_text", [])).strip()


def get_checkbox(page: dict[str, Any], prop_name: str) -> bool:
    return bool(page.get("properties", {}).get(prop_name, {}).get("checkbox", False))


def get_select(page: dict[str, Any], prop_name: str) -> str | None:
    sel = page.get("properties", {}).get(prop_name, {}).get("select")
    return sel.get("name") if isinstance(sel, dict) else None


def get_number(page: dict[str, Any], prop_name: str) -> float | None:
    val = page.get("properties", {}).get(prop_name, {}).get("number")
    return float(val) if val is not None else None


def get_url(page: dict[str, Any], prop_name: str) -> str:
    return str(page.get("properties", {}).get(prop_name, {}).get("url") or "").strip()


def get_date_start(page: dict[str, Any], prop_name: str) -> str | None:
    date_obj = page.get("properties", {}).get(prop_name, {}).get("date")
    if isinstance(date_obj, dict) and date_obj.get("start"):
        return str(date_obj["start"])[:10]
    return None


def parse_ymd(value: str | None) -> dt.date | None:
    if not value:
        return None
    try:
        return dt.date.fromisoformat(value[:10])
    except ValueError:
        return None


def is_kr_holiday_or_weekend(day: dt.date) -> bool:
    if day.weekday() >= 5:
        return True
    if (day.month, day.day) in KR_FIXED_HOLIDAYS:
        return True
    return day.isoformat() in KR_EXTRA_HOLIDAYS


def next_workday(day: dt.date) -> dt.date:
    cur = day
    while is_kr_holiday_or_weekend(cur):
        cur += dt.timedelta(days=1)
    return cur


def add_months(base: dt.date, months: int) -> dt.date:
    month_index = base.month - 1 + months
    year = base.year + month_index // 12
    month = month_index % 12 + 1
    day = min(base.day, calendar.monthrange(year, month)[1])
    return dt.date(year, month, day)


def next_recurring_date(current: dt.date, cycle: str, weekday_only: bool = False) -> dt.date | None:
    if cycle == "매일":
        nxt = current + dt.timedelta(days=1)
        return next_workday(nxt) if weekday_only else nxt
    if cycle == "매주":
        return current + dt.timedelta(days=7)
    if cycle == "매월":
        return add_months(current, 1)
    return None


# ---------- 모바일 1열·토글·체크리스트 블록 빌더 ----------

def blk_heading(text: str) -> dict[str, Any]:
    return {
        "object": "block",
        "type": "heading_3",
        "heading_3": {"rich_text": [{"type": "text", "text": {"content": text}}]},
    }


def blk_paragraph(text: str) -> dict[str, Any]:
    return {
        "object": "block",
        "type": "paragraph",
        "paragraph": {"rich_text": [{"type": "text", "text": {"content": text}}]},
    }


def blk_callout(text: str, emoji: str = "☀️") -> dict[str, Any]:
    return {
        "object": "block",
        "type": "callout",
        "callout": {
            "icon": {"type": "emoji", "emoji": emoji},
            "rich_text": [{"type": "text", "text": {"content": text}}],
        },
    }


def blk_todo(text: str, checked: bool = False) -> dict[str, Any]:
    return {
        "object": "block",
        "type": "to_do",
        "to_do": {
            "checked": checked,
            "rich_text": [{"type": "text", "text": {"content": text}}],
        },
    }


def blk_bullet(text: str) -> dict[str, Any]:
    return {
        "object": "block",
        "type": "bulleted_list_item",
        "bulleted_list_item": {"rich_text": [{"type": "text", "text": {"content": text}}]},
    }


def blk_toggle(title: str, children: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "object": "block",
        "type": "toggle",
        "toggle": {
            "rich_text": [{"type": "text", "text": {"content": title}}],
            "children": children,
        },
    }


# ---------- #19 무료 날씨 브리핑 (Open-Meteo) ----------

def fetch_morning_weather() -> str:
    lat = os.environ.get("WEATHER_LAT", "37.5665")
    lon = os.environ.get("WEATHER_LON", "126.9780")
    city = os.environ.get("WEATHER_CITY", "서울")
    url = (
        f"https://api.open-meteo.com/v1/forecast?latitude={lat}&longitude={lon}"
        "&daily=weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max"
        "&timezone=Asia%2FSeoul&forecast_days=1"
    )
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "DailyBaseSync/1.0"})
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        daily = data.get("daily", {})
        code = int(daily["weather_code"][0])
        tmin = daily["temperature_2m_min"][0]
        tmax = daily["temperature_2m_max"][0]
        rain = daily["precipitation_probability_max"][0]
        desc = WMO_WEATHER_KR.get(code, "보통")
        return f"{city} 오늘 날씨: {desc} · 최저 {tmin}°C / 최고 {tmax}°C (강수확률 {rain}%)"
    except Exception:
        return f"{city} 오늘 날씨 정보를 불러오지 못했습니다."


# ---------- #13 텔레그램 / 디스코드 푸시 알림 ----------

def send_push_notification(text: str, dry_run: bool = False) -> None:
    tg_token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    tg_chat = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    discord_url = os.environ.get("DISCORD_WEBHOOK_URL", "").strip()

    if not tg_token and not discord_url:
        return
    if dry_run:
        print(f"  [DRY-RUN] push notification:\n{text}")
        return

    if tg_token and tg_chat:
        try:
            body = urllib.parse.urlencode({"chat_id": tg_chat, "text": text}).encode("utf-8")
            req = urllib.request.Request(
                f"https://api.telegram.org/bot{tg_token}/sendMessage", data=body, method="POST"
            )
            with urllib.request.urlopen(req, timeout=15):
                pass
        except Exception as exc:
            print(f"  [WARN] Telegram 전송 실패: {exc}", file=sys.stderr)

    if discord_url:
        try:
            body = json.dumps({"content": text[:1900]}).encode("utf-8")
            req = urllib.request.Request(
                discord_url,
                data=body,
                method="POST",
                headers={"Content-Type": "application/json", "User-Agent": "DailyBaseSync/1.0"},
            )
            with urllib.request.urlopen(req, timeout=15):
                pass
        except Exception as exc:
            print(f"  [WARN] Discord 전송 실패: {exc}", file=sys.stderr)


# ---------- 핵심 자동화 루틴 ----------

def classify_inbox_prefix(
    planner_key: str, title: str, current_priority: str | None, page: dict[str, Any]
) -> dict[str, Any]:
    updates: dict[str, Any] = {}
    if "[긴급]" in title and current_priority != "긴급":
        updates["Priority"] = {"select": {"name": "긴급"}}

    if planner_key == "student":
        current_type = get_select(page, "학업 유형")
        if not current_type or current_type == "일반 할 일":
            prefix_map = {
                "[과제]": "과제", "[퀴즈]": "퀴즈", "[중간]": "중간고사",
                "[기말]": "기말고사", "[시험]": "중간고사", "[팀플]": "팀플",
            }
            for tag, val in prefix_map.items():
                if tag in title:
                    updates["학업 유형"] = {"select": {"name": val}}
                    break
    else:
        current_cat = get_select(page, "구분")
        if not current_cat:
            if any(k in title for k in ("[업무]", "[회의]", "[보고]")):
                updates["구분"] = {"select": {"name": "💼 업무"}}
            elif any(k in title for k in ("[개인]", "[약속]")):
                updates["구분"] = {"select": {"name": "🏠 개인"}}

    return updates


def sync_tasks_morning(
    client: NotionClient,
    planner_key: str,
    db_id: str,
    today: dt.date,
    reset_top3: bool,
) -> tuple[dict[str, int], list[str]]:
    stats = {
        "inbox_classified": 0, "synced_done": 0, "recurring_reset": 0,
        "ebbinghaus_scheduled": 0, "rolled_over": 0, "top3_reset": 0, "priority_bumped": 0,
    }
    today_str = today.isoformat()
    today_due_titles: list[str] = []
    pages = client.query_database(db_id)

    for page in pages:
        page_id = page["id"]
        title = get_title(page, "이름")
        done_checked = get_checkbox(page, "완료")
        status = get_select(page, "Status")
        top3 = get_checkbox(page, "오늘 핵심 (Top 3)")
        cycle = get_select(page, "반복 주기")
        due_date = parse_ymd(get_date_start(page, "Due Date"))
        history = get_rich_text(page, "완료 이력")
        priority = get_select(page, "Priority")

        updates: dict[str, Any] = {}
        is_completed = done_checked or status == "완료"

        if is_completed and "[복습]" in title:
            past_count = len([x for x in history.split(",") if x.strip()]) if history else 0
            if past_count < len(EBBINGHAUS_DAYS):
                days_ahead = EBBINGHAUS_DAYS[past_count]
                next_review = today + dt.timedelta(days=days_ahead)
                new_history = f"{history}, {today_str}({days_ahead}d)" if history else f"{today_str}({days_ahead}d)"
                updates["Due Date"] = {"date": {"start": next_review.isoformat()}}
                updates["완료"] = {"checkbox": False}
                updates["Status"] = {"select": {"name": "시작 전"}}
                updates["완료 이력"] = {"rich_text": [{"text": {"content": new_history[-1900:]}}]}
                if top3:
                    updates["오늘 핵심 (Top 3)"] = {"checkbox": False}
                client.update_page(page_id, updates)
                stats["ebbinghaus_scheduled"] += 1
                continue

        if is_completed and cycle in {"매일", "매주", "매월"}:
            base_date = due_date if (due_date and due_date >= today) else today
            next_date = next_recurring_date(base_date, cycle, weekday_only="[평일]" in title)
            if next_date:
                new_history = f"{history}, {today_str}" if history else today_str
                updates["Due Date"] = {"date": {"start": next_date.isoformat()}}
                updates["완료"] = {"checkbox": False}
                updates["Status"] = {"select": {"name": "시작 전"}}
                updates["완료 이력"] = {"rich_text": [{"text": {"content": new_history[-1900:]}}]}
                if top3:
                    updates["오늘 핵심 (Top 3)"] = {"checkbox": False}
                client.update_page(page_id, updates)
                stats["recurring_reset"] += 1
                continue

        if is_completed:
            if not done_checked:
                updates["완료"] = {"checkbox": True}
            if status != "완료":
                updates["Status"] = {"select": {"name": "완료"}}
            if top3:
                updates["오늘 핵심 (Top 3)"] = {"checkbox": False}
            if updates:
                client.update_page(page_id, updates)
                stats["synced_done"] += 1
            continue

        inbox_updates = classify_inbox_prefix(planner_key, title, priority, page)
        if inbox_updates:
            updates.update(inbox_updates)
            stats["inbox_classified"] += 1

        effective_due = due_date
        if due_date and due_date < today:
            target_day = next_workday(today) if "[평일]" in title else today
            updates["Due Date"] = {"date": {"start": target_day.isoformat()}}
            effective_due = target_day
            stats["rolled_over"] += 1

        if reset_top3 and top3:
            updates["오늘 핵심 (Top 3)"] = {"checkbox": False}
            stats["top3_reset"] += 1

        if planner_key == "student":
            academic_type = get_select(page, "학업 유형")
            if (
                academic_type in ACADEMIC_TYPES
                and effective_due
                and 0 <= (effective_due - today).days <= 3
                and priority not in {"긴급", "높음"}
            ):
                updates["Priority"] = {"select": {"name": "높음"}}
                stats["priority_bumped"] += 1

        if updates:
            client.update_page(page_id, updates)

        if effective_due == today:
            today_due_titles.append(title or "(제목 없음)")

    return stats, today_due_titles


def sync_subscriptions(
    client: NotionClient, subs_db: str, ledger_db: str, today: dt.date
) -> int:
    created_count = 0
    subs = client.query_database(
        subs_db, filter_obj={"property": "상태", "select": {"equals": "구독 중"}}
    )
    for sub in subs:
        name = get_title(sub, "서비스/항목명")
        amount = get_number(sub, "결제 금액")
        cycle = get_select(sub, "결제 주기") or "월간"
        pay_date = parse_ymd(get_date_start(sub, "다음 결제일"))
        if not name or not pay_date or pay_date > today:
            continue

        pay_str = pay_date.isoformat()
        ledger_title = f"[정기결제] {name}"
        existing = client.query_database(
            ledger_db,
            filter_obj={
                "and": [
                    {"property": "항목", "title": {"equals": ledger_title}},
                    {"property": "날짜", "date": {"equals": pay_str}},
                ]
            },
        )
        if not existing:
            props: dict[str, Any] = {
                "항목": {"title": [{"text": {"content": ledger_title}}]},
                "날짜": {"date": {"start": pay_str}},
                "구분": {"select": {"name": "지출"}},
                "카테고리": {"select": {"name": "구독/통신"}},
                "지출 규모": {"select": {"name": "정기/고정"}},
                "메모": {"rich_text": [{"text": {"content": f"{cycle} 자동 등록"}}]},
            }
            if amount is not None:
                props["금액"] = {"number": amount}
            client.create_page(ledger_db, props)
            created_count += 1

        next_pay = add_months(pay_date, 12 if cycle == "연간" else 1)
        while next_pay <= today:
            next_pay = add_months(next_pay, 12 if cycle == "연간" else 1)
        client.update_page(sub["id"], {"다음 결제일": {"date": {"start": next_pay.isoformat()}}})

    return created_count


def ensure_task_if_missing(
    client: NotionClient,
    tasks_db: str,
    planner_key: str,
    title: str,
    due_str: str,
    priority: str = "높음",
) -> bool:
    existing = client.query_database(
        tasks_db, filter_obj={"property": "이름", "title": {"equals": title}}
    )
    if existing:
        return False
    props: dict[str, Any] = {
        "이름": {"title": [{"text": {"content": title}}]},
        "Due Date": {"date": {"start": due_str}},
        "Priority": {"select": {"name": priority}},
        "Status": {"select": {"name": "시작 전"}},
    }
    if planner_key == "office":
        props["구분"] = {"select": {"name": "🏠 개인"}}
    client.create_page(tasks_db, props)
    return True


def sync_admin_and_medical_reminders(
    client: NotionClient, planner_key: str, cfg: dict[str, str], today: dt.date
) -> int:
    """생활 행정 만료일(D-30/D-7) & 의료·검진 일정(D-3) 자동 리마인더 할 일 생성."""
    created = 0
    # 1) 생활 행정 · 문서 만료일
    admin_rows = client.query_database(cfg["admin_db"])
    for row in admin_rows:
        status = get_select(row, "상태")
        if status == "만료/완료":
            continue
        name = get_title(row, "항목명")
        exp = parse_ymd(get_date_start(row, "만료 / 갱신일"))
        if not name or not exp:
            continue
        days_left = (exp - today).days
        if 0 <= days_left <= 30 and status != "갱신 임박":
            client.update_page(row["id"], {"상태": {"select": {"name": "갱신 임박"}}})
        if days_left in (30, 7):
            tag = f"D-{days_left}"
            task_title = f"[행정 갱신 {tag}] {name}"
            if ensure_task_if_missing(
                client, cfg["tasks_db"], planner_key, task_title, exp.isoformat(),
                priority="긴급" if days_left == 7 else "높음",
            ):
                created += 1

    # 2) 의료 · 건강 기록 (병원 예약 · 건강검진 · 예방접종 D-3 이내)
    med_rows = client.query_database(cfg["medical_db"])
    for row in med_rows:
        kind = get_select(row, "구분")
        if kind not in MEDICAL_ALERT_TYPES:
            continue
        name = get_title(row, "기록명 / 증상")
        hospital = get_rich_text(row, "병원 / 과목")
        med_date = parse_ymd(get_date_start(row, "날짜"))
        if not name or not med_date:
            continue
        days_left = (med_date - today).days
        if 0 <= days_left <= 3:
            suffix = f" ({hospital})" if hospital else ""
            task_title = f"[{kind}] {name}{suffix}"
            if ensure_task_if_missing(
                client, cfg["tasks_db"], planner_key, task_title, med_date.isoformat(),
                priority="높음",
            ):
                created += 1

    return created


def enrich_book_metadata(client: NotionClient, media_db: str) -> int:
    """#21 미디어 로그(책) 제목 기반 Google Books API 저자·링크·표지 자동 채우기."""
    enriched = 0
    rows = client.query_database(
        media_db, filter_obj={"property": "유형", "select": {"equals": "책"}}
    )
    for row in rows:
        title = get_title(row, "제목")
        author = get_rich_text(row, "작가/감독")
        link = get_url(row, "링크")
        has_cover = bool(row.get("cover"))
        if not title or (author and link and has_cover):
            continue

        q = urllib.parse.urlencode({"q": f"intitle:{title}", "maxResults": 1, "langRestrict": "ko"})
        url = f"https://www.googleapis.com/books/v1/volumes?{q}"
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "DailyBaseSync/1.0"})
            with urllib.request.urlopen(req, timeout=10) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            items = data.get("items") or []
            if not items:
                continue
            info = items[0].get("volumeInfo", {})
            props: dict[str, Any] = {}
            if not author and info.get("authors"):
                props["작가/감독"] = {
                    "rich_text": [{"text": {"content": ", ".join(info["authors"])[:200]}}]
                }
            if not link and info.get("infoLink"):
                props["링크"] = {"url": info["infoLink"]}
            cover_url = None
            if not has_cover:
                thumb = (info.get("imageLinks") or {}).get("thumbnail") or ""
                if thumb:
                    cover_url = thumb.replace("http://", "https://")
            if props or cover_url:
                client.update_page(row["id"], properties=props or None, cover_url=cover_url)
                enriched += 1
        except Exception as exc:
            print(f"  [WARN] 도서 검색 실패({title}): {exc}", file=sys.stderr)
    return enriched


def archive_old_completed_tasks(
    client: NotionClient, tasks_db: str, today: dt.date, after_days: int
) -> int:
    """#26 완료 후 N일 지난 할 일 자동 아카이빙."""
    if after_days <= 0:
        return 0
    cutoff = today - dt.timedelta(days=after_days)
    archived_count = 0
    pages = client.query_database(tasks_db)
    for page in pages:
        done = get_checkbox(page, "완료") or get_select(page, "Status") == "완료"
        cycle = get_select(page, "반복 주기")
        due = parse_ymd(get_date_start(page, "Due Date"))
        if done and cycle not in {"매일", "매주", "매월"} and due and due < cutoff:
            client.update_page(page["id"], archived=True)
            archived_count += 1
    return archived_count


def ensure_today_habit(client: NotionClient, db_id: str, today_str: str) -> bool:
    existing = client.query_database(
        db_id, filter_obj={"property": "기록일", "date": {"equals": today_str}}
    )
    if existing:
        return False
    client.create_page(
        db_id,
        properties={
            "날짜": {"title": [{"text": {"content": today_str}}]},
            "기록일": {"date": {"start": today_str}},
        },
    )
    return True


def ensure_today_journal_with_briefing(
    client: NotionClient,
    db_id: str,
    today_str: str,
    weather_line: str,
    today_due_titles: list[str],
) -> bool:
    existing = client.query_database(
        db_id, filter_obj={"property": "날짜", "date": {"equals": today_str}}
    )
    if existing:
        return False

    todo_blocks = (
        [blk_todo(t) for t in today_due_titles[:10]]
        if today_due_titles
        else [blk_paragraph("오늘 마감 예정인 할 일이 없습니다. Top 3를 가볍게 정해 보세요.")]
    )
    children = [
        blk_callout(f"{today_str} 모닝 브리핑\n{weather_line}", emoji="☀️"),
        blk_toggle(f"📌 오늘 마감 · 이월 할 일 ({len(today_due_titles)}건)", todo_blocks),
        blk_heading("📝 오늘 한 줄 기록 & 회고"),
        blk_todo("오늘 가장 잘한 일 1가지 적기"),
        blk_todo("내일 꼭 챙길 것 1가지 적기"),
    ]
    client.create_page(
        db_id,
        properties={
            "제목": {"title": [{"text": {"content": f"{today_str} 일일 기록"}}]},
            "날짜": {"date": {"start": today_str}},
        },
        children=children,
    )
    return True


def run_evening_reminder(
    client: NotionClient, cfg: dict[str, str], today_str: str
) -> str:
    """매일 저녁 9시 미완료 할 일 & 오늘 습관 체크 리마인드 요약 생성."""
    tasks = client.query_database(cfg["tasks_db"])
    remaining = []
    for p in tasks:
        done = get_checkbox(p, "완료") or get_select(p, "Status") == "완료"
        due = get_date_start(p, "Due Date")
        if not done and due and due <= today_str:
            remaining.append(get_title(p, "이름") or "(제목 없음)")

    habits = client.query_database(
        cfg["habits_db"], filter_obj={"property": "기록일", "date": {"equals": today_str}}
    )
    checked = 0
    if habits:
        checked = sum(1 for col in HABIT_COLUMNS if get_checkbox(habits[0], col))
    lines = [
        f"\n• {cfg['label']}: 남은 마감 할 일 {len(remaining)}건 · 습관 {checked}/{len(HABIT_COLUMNS)}"
    ]
    for t in remaining[:5]:
        lines.append(f"  - ☐ {t}")
    return "\n".join(lines)


def run_weekly_review(
    client: NotionClient, planner_key: str, cfg: dict[str, str], today: dt.date, archive_days: int
) -> dict[str, int]:
    today_str = today.isoformat()
    week_ago = today - dt.timedelta(days=6)
    next_monday = today + dt.timedelta(days=(7 - today.weekday()) % 7 or 7)
    next_monday_str = next_monday.isoformat()

    tasks = client.query_database(cfg["tasks_db"])
    completed_this_week: list[str] = []
    carry_over: list[str] = []
    brag_candidates: list[str] = []
    rolled_count = 0

    for page in tasks:
        title = get_title(page, "이름") or "(제목 없음)"
        done = get_checkbox(page, "완료") or get_select(page, "Status") == "완료"
        due = parse_ymd(get_date_start(page, "Due Date"))

        if done:
            if due and week_ago <= due <= today:
                completed_this_week.append(title)
                if planner_key == "office" and get_select(page, "구분") == "💼 업무":
                    brag_candidates.append(title)
        elif due and due <= today:
            carry_over.append(f"{title} (기존 마감: {due.isoformat()})")
            client.update_page(page["id"], {"Due Date": {"date": {"start": next_monday_str}}})
            rolled_count += 1

    archived_count = archive_old_completed_tasks(client, cfg["tasks_db"], today, archive_days)

    habits = client.query_database(
        cfg["habits_db"],
        filter_obj={"property": "기록일", "date": {"on_or_after": week_ago.isoformat()}},
    )
    habit_counts = {col: 0 for col in HABIT_COLUMNS}
    for row in habits:
        for col in HABIT_COLUMNS:
            if get_checkbox(row, col):
                habit_counts[col] += 1

    review_title = f"[주간 회고] {today_str} 주간 요약"
    existing_reviews = client.query_database(
        cfg["journal_db"],
        filter_obj={"property": "제목", "title": {"equals": review_title}},
    )
    created_review = 0
    if not existing_reviews:
        total_days = max(len(habits), 1)
        completed_blocks = (
            [blk_bullet(item) for item in completed_this_week[:20]]
            if completed_this_week
            else [blk_paragraph("이번 주 마감 기준으로 완료된 항목이 없습니다.")]
        )
        habit_blocks = [
            blk_bullet(f"{col}: {cnt}회 / 기록 {total_days}일")
            for col, cnt in habit_counts.items()
        ]
        carry_blocks = (
            [blk_todo(item) for item in carry_over[:20]]
            if carry_over
            else [blk_paragraph("이월된 미완료 항목이 없습니다. 깔끔합니다!")]
        )
        children: list[dict[str, Any]] = [
            blk_callout(
                f"주간 정산 ({week_ago.isoformat()} ~ {today_str})\n"
                f"완료 {len(completed_this_week)}건 · 이월 {rolled_count}건 · 아카이빙 {archived_count}건 · 습관 기록 {len(habits)}일",
                emoji="📊",
            ),
            blk_toggle(f"✅ 이번 주 완료한 작업 ({len(completed_this_week)}건)", completed_blocks),
            blk_toggle("🔁 이번 주 습관 달성 요약", habit_blocks),
            blk_toggle(f"📌 다음 주({next_monday_str})로 이월된 항목 ({len(carry_over)}건)", carry_blocks),
        ]
        if planner_key == "office":
            brag_blocks = (
                [blk_todo(item) for item in brag_candidates[:10]]
                if brag_candidates
                else [blk_paragraph("이번 주 업무 완료 항목을 정리해 보세요.")]
            )
            children.append(blk_toggle("💼 경력 · 성과(Brag) 후보", brag_blocks))

        client.create_page(
            cfg["journal_db"],
            properties={
                "제목": {"title": [{"text": {"content": review_title}}]},
                "날짜": {"date": {"start": today_str}},
            },
            children=children,
        )
        created_review = 1

    return {
        "completed_week": len(completed_this_week),
        "habits_days": len(habits),
        "rolled_to_monday": rolled_count,
        "archived_old": archived_count,
        "review_created": created_review,
    }


def run_backup(client: NotionClient, keys: list[str], today_str: str, out_dir: str) -> int:
    target_dir = pathlib.Path(out_dir) / today_str
    target_dir.mkdir(parents=True, exist_ok=True)
    total_rows = 0
    include_sensitive = os.environ.get("INCLUDE_SENSITIVE_BACKUP", "false").lower() == "true"
    db_keys: tuple[str, ...] = (
        "tasks_db", "habits_db", "journal_db", "subs_db", "ledger_db", "media_db",
    )
    if include_sensitive:
        db_keys = db_keys + ("admin_db", "medical_db")
    for key in keys:
        cfg = PLANNERS[key]
        snapshot: dict[str, Any] = {"planner": cfg["label"], "exported_at_kst": today_str, "dbs": {}}
        for db_name in db_keys:
            rows = client.query_database(cfg[db_name])
            snapshot["dbs"][db_name] = rows
            total_rows += len(rows)
        out_file = target_dir / f"{key}.json"
        out_file.write_text(json.dumps(snapshot, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"  백업 저장: {out_file}")
    return total_rows


def main() -> int:
    parser = argparse.ArgumentParser(description="Daily Base Cloud Notion Automation")
    parser.add_argument("--mode", choices=["morning", "evening", "weekly", "backup"], required=True)
    parser.add_argument(
        "--target",
        choices=["all", "student", "office"],
        default=os.environ.get("PLANNER_TARGET", "all"),
    )
    parser.add_argument("--backup-dir", default="backups")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    token = os.environ.get("NOTION_TOKEN", "").strip()
    if not token:
        print("ERROR: NOTION_TOKEN 환경 변수가 설정되어 있지 않습니다.", file=sys.stderr)
        return 1

    reset_top3 = os.environ.get("RESET_TOP3", "true").lower() != "false"
    archive_days = int(os.environ.get("ARCHIVE_AFTER_DAYS", "30"))
    today = dt.datetime.now(KST).date()
    today_str = today.isoformat()
    client = NotionClient(token=token, dry_run=args.dry_run)
    global PLANNERS
    PLANNERS = load_planners()
    keys = [k for k in (["student", "office"] if args.target == "all" else [args.target]) if k in PLANNERS]

    print(
        f"=== Daily Base Cloud Sync ({args.mode}) | KST {today_str} "
        f"| Notion-Version={NOTION_VERSION} | dry_run={args.dry_run} ==="
    )

    if args.mode == "backup":
        total = run_backup(client, keys, today_str, args.backup_dir)
        print(f"\n백업 완료: 총 {total}개 항목 저장")
        return 0

    if args.mode == "evening":
        msg = [f"🌙 Daily Base 저녁 리마인드 ({today_str})"]
        for key in keys:
            part = run_evening_reminder(client, PLANNERS[key], today_str)
            print(part)
            msg.append(part)
        send_push_notification("\n".join(msg), dry_run=args.dry_run)
        return 0

    weather_line = fetch_morning_weather() if args.mode == "morning" else ""
    summary_lines = [f"📅 Daily Base ({today_str})"]
    if weather_line:
        summary_lines.append(weather_line)

    for key in keys:
        cfg = PLANNERS[key]
        print(f"\n[{cfg['label']}]")
        if args.mode == "morning":
            task_stats, today_due = sync_tasks_morning(
                client, key, cfg["tasks_db"], today, reset_top3=reset_top3
            )
            subs_created = sync_subscriptions(client, cfg["subs_db"], cfg["ledger_db"], today)
            reminders_created = sync_admin_and_medical_reminders(client, key, cfg, today)
            books_enriched = enrich_book_metadata(client, cfg["media_db"])
            h_created = ensure_today_habit(client, cfg["habits_db"], today_str)
            j_created = ensure_today_journal_with_briefing(
                client, cfg["journal_db"], today_str, weather_line, today_due
            )
            print(
                f"  습관:{int(h_created)} 저널:{int(j_created)} 구독:{subs_created} "
                f"만료·의료알림:{reminders_created} 도서보강:{books_enriched} 작업:{task_stats}"
            )
            summary_lines.append(
                f"\n• {cfg['label']}: 오늘 마감 {len(today_due)}건 / 이월 {task_stats['rolled_over']}건 / "
                f"구독 {subs_created}건 / 만료·의료 {reminders_created}건"
            )
            for t in today_due[:5]:
                summary_lines.append(f"  - {t}")
        else:
            weekly_stats = run_weekly_review(client, key, cfg, today, archive_days=archive_days)
            print(f"  주간 요약: {weekly_stats}")
            summary_lines.append(
                f"\n• {cfg['label']}: 주간 완료 {weekly_stats['completed_week']}건 / "
                f"월요일 이월 {weekly_stats['rolled_to_monday']}건 / 아카이빙 {weekly_stats['archived_old']}건"
            )

    send_push_notification("\n".join(summary_lines), dry_run=args.dry_run)
    print("\n완료되었습니다.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

