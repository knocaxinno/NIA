"""새 공고 메일 알림 (엑셀 키워드 시트: 'A는 즉시 메일, B·참고는 하루 1회 요약').

수집이 하루 한 번(13:00)이라 한 통에 A(맨 위) → B → 참고 순으로 담아 보낸다. 새 공고가 없으면 보내지 않는다.
GitHub Secrets에 아래 값이 있어야 동작하고, 없으면 아무것도 하지 않는다(수집에는 영향 없음).
  MAIL_USERNAME  보내는 계정 (예: Gmail 주소)
  MAIL_PASSWORD  그 계정의 앱 비밀번호 (Gmail은 2단계 인증 후 '앱 비밀번호'를 만들어야 함)
  MAIL_TO        받는 사람 (쉼표로 여러 명)
  MAIL_SMTP_HOST, MAIL_SMTP_PORT  (선택) 기본 smtp.gmail.com / 465
"""
from __future__ import annotations

import html
import os
import smtplib
import ssl
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.utils import formataddr

GRADE_TITLE = {"A": "A — 공공기관 신청 가능 공모", "B": "B — 공모 + 주제 일치", "참고": "참고 — 공모 착수·선정 보도 등"}


def configured() -> bool:
    return all(os.environ.get(k, "").strip() for k in ("MAIL_USERNAME", "MAIL_PASSWORD", "MAIL_TO"))


def build(items: list[dict], src_by_id: dict, site_url: str, day: str, grades: list[str]) -> tuple[str, str] | None:
    picked = {g: [it for it in items if it.get("grade") == g] for g in grades}
    total = sum(len(v) for v in picked.values())
    if not total:
        return None
    counts = " · ".join(f"{g} {len(v)}건" for g, v in picked.items() if v)
    subject = f"[AI 공모 모니터링] {day} 새 공고 {counts}"
    parts = [f"<div style='font-family:Malgun Gothic,Apple SD Gothic Neo,sans-serif;font-size:14px;color:#222'>",
             f"<p>{html.escape(day)} 수집에서 새로 올라온 공고입니다 (같은 공고가 여러 게시판에 있으면 한 번만).</p>"]
    for g, lst in picked.items():
        if not lst:
            continue
        color = {"A": "#c23b7c", "B": "#6b4fd8"}.get(g, "#555")
        parts.append(f"<h3 style='margin:18px 0 6px;color:{color}'>{html.escape(GRADE_TITLE.get(g, g))} ({len(lst)}건)</h3><ul style='padding-left:18px'>")
        for it in lst:
            s = src_by_id.get(it["src"], {})
            meta = " · ".join(x for x in (s.get("org"), it.get("date"), it.get("period") and f"기간 {it['period']}") if x)
            tgt = ", ".join((it.get("kw") or {}).get("target") or [])
            parts.append(
                f"<li style='margin:0 0 8px'><a href='{html.escape(it.get('url') or '')}'>{html.escape(it.get('title') or '')}</a>"
                f"<br><span style='color:#777;font-size:12px'>{html.escape(meta)}{(' · 대상: ' + html.escape(tgt)) if tgt else ''}</span></li>")
        parts.append("</ul>")
    parts.append(f"<p style='margin-top:20px'><a href='{html.escape(site_url)}'>전체 목록 보기</a> · 등급은 키워드로 거른 것이므로 원문을 꼭 확인하세요.</p></div>")
    return subject, "".join(parts)


def send(subject: str, body_html: str) -> str:
    """보내고 결과 문구를 돌려준다. 실패해도 예외를 밖으로 내지 않는다(수집은 성공으로 둔다)."""
    user = os.environ["MAIL_USERNAME"].strip()
    pw = os.environ["MAIL_PASSWORD"].strip()
    to = [x.strip() for x in os.environ["MAIL_TO"].split(",") if x.strip()]
    host = os.environ.get("MAIL_SMTP_HOST", "").strip() or "smtp.gmail.com"
    port = int(os.environ.get("MAIL_SMTP_PORT", "").strip() or 465)
    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = formataddr(("AI 공모 모니터링", user))
    msg["To"] = ", ".join(to)
    msg.attach(MIMEText(body_html, "html", "utf-8"))
    try:
        if port == 465:
            with smtplib.SMTP_SSL(host, port, context=ssl.create_default_context(), timeout=30) as s:
                s.login(user, pw)
                s.sendmail(user, to, msg.as_string())
        else:
            with smtplib.SMTP(host, port, timeout=30) as s:
                s.starttls(context=ssl.create_default_context())
                s.login(user, pw)
                s.sendmail(user, to, msg.as_string())
        return f"메일 보냄 ({len(to)}명)"
    except Exception as e:  # noqa: BLE001
        # 오류 문구에 비밀번호가 들어가지는 않지만, 혹시 몰라 계정·비밀번호 문자열을 가린다
        msg_txt = str(e).replace(pw, "***").replace(user, "***")
        return f"메일 보내기 실패: {type(e).__name__} {msg_txt[:150]}"
