"""키워드로 공고 등급(A/B/참고/일반/제외)과 표시용 태그를 정한다. 규칙은 config/keywords.json."""
from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


@lru_cache(maxsize=1)
def rules() -> dict:
    return json.loads((ROOT / "config" / "keywords.json").read_text(encoding="utf-8"))


@lru_cache(maxsize=512)
def _rx(kw: str) -> re.Pattern:
    esc = re.escape(kw).replace(r"\ ", r"\s*")
    if re.fullmatch(r"[A-Za-z0-9]+", kw):
        # 영문 약어는 다른 영어 단어의 일부일 때 제외 (예: 'AI'가 'MAIL'에 맞지 않게)
        flags = 0 if kw.isupper() else re.IGNORECASE
        return re.compile(rf"(?<![A-Za-z]){esc}(?![A-Za-z])", flags)
    return re.compile(esc)


def hits(text: str, words: list[str]) -> list[str]:
    out = []
    for w in words:
        if text and _rx(w).search(text):
            out.append(w)
    return out


_ELIGIBLE = re.compile(r"대상|자격|신청|참여|주관|수요|컨소시엄|실증|지원기관|가능")
_NEGATIVE = re.compile(r"제외|불가|할\s*수\s*없|배제|제한|해당하지\s*않|참여\s*못")


def context_hits(text: str, words: list[str], width: int = 60) -> list[str]:
    """첨부파일처럼 긴 글에서는 '공공기관'이 법령 이름·제외 조건 등으로도 나오므로,
    신청 자격·참여 대상 같은 말 근처에 있고 '제외·불가' 같은 말이 없을 때만 친다."""
    out = []
    if not text:
        return out
    for w in words:
        for m in _rx(w).finditer(text):
            win = text[max(0, m.start() - width): m.end() + width]
            if _ELIGIBLE.search(win) and not _NEGATIVE.search(win):
                out.append(w)
                break
    return out


def classify(item: dict, source: dict) -> dict:
    r = rules()
    title = item.get("title") or ""
    full = " ".join(x for x in (title, item.get("summary"), item.get("body")) if x)
    kind = source.get("kind", "notice")

    apply = hits(title, r["apply"])
    if kind != "bid":  # 입찰 게시판은 엑셀대로 [공모]·[사전공개]·사업공고 등 기본 목록만
        apply += [w for w in hits(title, r.get("applyExtra", [])) if w not in apply]
    topic = hits(title, r["topic"])
    target = hits(full, r["target"])
    for w in context_hits(item.get("files") or "", r["target"]):   # 첨부파일 글자 (엑셀: 첨부 포함 본문에서 대상 확인)
        if w not in target:
            target.append(w)
    ulsan = hits(full if source.get("group") != "울산" else title, r["ulsan"])
    excl = hits(title, r["exclude"])
    # 엑셀 '울산 — 주제 가점': 제목의 석유화학·비축·에너지·산업단지·협의체는 주제처럼 친다 ('울산' 자체는 제외)
    topic_like = topic or [w for w in hits(title, r["ulsan"]) if w != "울산"]

    # '공모전'·'선정결과'처럼 포함 키워드를 품은 제외 단어 때문에 생기는 중복 표시 정리
    if "공모전" in excl and apply == ["공모"]:
        apply = []

    grade = "일반"
    if excl:
        grade = "제외"
        for ov in r.get("referenceOverride", []):
            if ov.get("source") == source["id"] and all(_rx(w).search(title) for w in ov.get("all", [])):
                grade = "참고"
    elif kind == "press":
        if hits(title, r["pressStart"]) or apply:
            grade = "참고" if (topic_like or apply) else "일반"
    else:
        if apply and topic_like and target:
            grade = "A"
        elif apply and topic_like:
            grade = "B"
        elif apply:
            grade = "참고"

    return {
        "grade": grade,
        "kw": {
            "apply": apply,
            "topic": topic,
            "target": target,
            "ulsan": ulsan,
            "exclude": excl,
        },
        "forPublic": bool(target),
        "ulsan": bool(ulsan) or source.get("group") == "울산",
    }
