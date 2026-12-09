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


def classify(item: dict, source: dict) -> dict:
    r = rules()
    title = item.get("title") or ""
    full = " ".join(x for x in (title, item.get("summary"), item.get("body")) if x)
    kind = source.get("kind", "notice")

    apply = hits(title, r["apply"])
    topic = hits(title, r["topic"])
    target = hits(full, r["target"])
    ulsan = hits(full if source.get("group") != "울산" else title, r["ulsan"])
    excl = hits(title, r["exclude"])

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
            grade = "참고" if (topic or apply) else "일반"
    else:
        if apply and topic and target:
            grade = "A"
        elif apply and topic:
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
