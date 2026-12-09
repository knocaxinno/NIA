"""같은 공고가 여러 게시판에 올라온 경우 묶기 (중복 제거).

판단 기준 (예시 저장소와 같은 방식: 원문 주소 · 제목 · 날짜)
  1) 원문 주소가 같으면 같은 공고
  2) 제목이 같고(띄어쓰기·괄호·기호 무시, 10자 이상) 게시일 차이가 window_days일 이내면 같은 공고
     예) 산업부 '공지사항'과 '사업공고', 전담기관(KIAT) 게시판에 함께 올라온 같은 공고

묶인 공고 중 하나만 대표로 남기고 나머지에는 dupOf=대표 ID 를 붙인다. 데이터는 지우지 않으며
화면에서 대표만 보여 주고 "다른 게시판 N곳"으로 표시한다.
대표 선택: 기관 게시판 > 통합 API(기업마당·나라장터), 먼저 수집된 것, 먼저 게시된 것, 엑셀 번호가 앞선 것.
매 수집마다 전체를 다시 계산하므로 규칙을 바꿔도 이전 데이터까지 일관되게 반영된다.
"""
from __future__ import annotations

import re
from collections import defaultdict
from datetime import date
from urllib.parse import urlsplit

AGGREGATOR_GROUP = "통합 API"
_TITLE_NOISE = re.compile(r"[\s\[\]\(\)<>{}「」『』《》〈〉【】\"'“”‘’`·•∙ㆍ,.:;!?~\-_/|+=*#※]")


def title_key(title: str | None) -> str | None:
    k = _TITLE_NOISE.sub("", (title or "").lower())
    return k if len(k) >= 10 else None   # '공지사항', '입찰공고' 같은 짧은 제목은 우연히 같을 수 있어 제외


def url_key(url: str | None) -> str | None:
    if not url:
        return None
    try:
        p = urlsplit(url.strip())
    except ValueError:
        return None
    host = p.netloc.lower()
    if host.startswith("www."):
        host = host[4:]
    if not host:
        return None
    query = "&".join(sorted(x for x in p.query.split("&") if x))
    return f"{host}{p.path.rstrip('/')}?{query}"


def _days_apart(a: str, b: str) -> int:
    try:
        return abs((date.fromisoformat(a) - date.fromisoformat(b)).days)
    except ValueError:
        return 9999


def mark_duplicates(items: dict, src_by_id: dict, window_days: int = 3) -> dict[str, list[str]]:
    """items(id → 공고)에 dupOf를 다시 매긴다. 반환: 공고 ID → 같은 묶음의 ID 목록."""
    ids = sorted(items)
    parent = {i: i for i in ids}

    def find(x: str) -> str:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: str, b: str) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    by_url: dict[str, list[str]] = defaultdict(list)
    by_title: dict[str, list[str]] = defaultdict(list)
    for i in ids:
        it = items[i]
        u = url_key(it.get("url"))
        if u:
            by_url[u].append(i)
        t = title_key(it.get("title"))
        if t and it.get("date"):
            by_title[t].append(i)
    for lst in by_url.values():
        for x in lst[1:]:
            union(lst[0], x)
    for lst in by_title.values():
        if len(lst) < 2:
            continue
        lst.sort(key=lambda i: items[i]["date"])
        for a, b in zip(lst, lst[1:]):
            if _days_apart(items[a]["date"], items[b]["date"]) <= window_days:
                union(a, b)

    groups: dict[str, list[str]] = defaultdict(list)
    for i in ids:
        groups[find(i)].append(i)

    def rank(i: str):
        it = items[i]
        s = src_by_id.get(it.get("src")) or {}
        return (1 if s.get("group") == AGGREGATOR_GROUP else 0, it.get("first") or "9999",
                it.get("date") or "9999", s.get("no", 99), i)

    group_of: dict[str, list[str]] = {}
    for members in groups.values():
        members.sort(key=rank)
        items[members[0]].pop("dupOf", None)
        for m in members[1:]:
            items[m]["dupOf"] = members[0]
        for m in members:
            group_of[m] = members
    return group_of
