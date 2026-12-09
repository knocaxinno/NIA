"""수집 데이터 저장소.

data/
  meta.json          화면이 처음 읽는 요약 (달력 건수, 월 목록, 용량, 소스별 상태)
  runs.json          최근 수집 실행 기록 (수집 현황 페이지용)
  items/YYYY-MM.json 게시일 기준 월별 공고 목록 (한 줄에 한 건)
  pruned_ids.json    용량 정리로 지운 공고 ID (다시 '신규'로 들어오지 않게)

용량 관리: data 폴더 전체가 maxDataMB를 넘으면 게시일이 가장 오래된 날짜의 공고부터
하루 단위로 지워 maxDataMB × pruneToRatio 이하로 줄인다.
데이터는 GitHub의 'data' 브랜치에 커밋 하나만 남기는 방식(강제 push)으로 올리므로
지운 만큼 저장소 용량도 실제로 줄어든다 (main에 계속 커밋하면 지워도 이력에 남아 줄지 않음).
"""
from __future__ import annotations

import hashlib
import json
import os
from collections import Counter, defaultdict
from pathlib import Path

ITEM_KEYS = ("id", "src", "title", "url", "date", "period", "state", "dept", "noticeNo", "summary",
             "pinned", "first", "seen", "grade", "kw", "pub", "ul", "base", "needDetail", "dupOf", "att")


def dumps_items(items: list[dict]) -> str:
    """한 줄에 한 건씩 — 사람이 GitHub에서 열어봐도 읽히고, 변경 비교도 쉽다."""
    lines = [json.dumps(it, ensure_ascii=False, separators=(",", ":")) for it in items]
    return "[\n" + ",\n".join(lines) + "\n]\n"


def compact(it: dict) -> dict:
    out = {}
    for k in ITEM_KEYS:
        v = it.get(k)
        if v in (None, "", [], {}, False):
            continue
        if k == "kw":
            v = {kk: vv for kk, vv in v.items() if vv}
            if not v:
                continue
        out[k] = v
    return out


def month_of(it: dict) -> str:
    return (it.get("date") or it.get("first") or "0000-00")[:7]


def day_of(it: dict) -> str:
    return it.get("date") or it.get("first") or ""


class Store:
    def __init__(self, data_dir: Path, settings: dict):
        self.dir = Path(data_dir)
        self.items_dir = self.dir / "items"
        self.settings = settings
        self.items: dict[str, dict] = {}
        self.meta: dict = {}
        self.runs: list = []
        self.pruned_ids: list[str] = []
        self._orig_files: dict[str, str] = {}

    # ── 읽기 ──
    def load(self) -> None:
        self.items_dir.mkdir(parents=True, exist_ok=True)
        for f in sorted(self.items_dir.glob("*.json")):
            txt = f.read_text(encoding="utf-8")
            self._orig_files[f.name] = txt
            for it in json.loads(txt):
                self.items[it["id"]] = it
        self.meta = self._read("meta.json", {})
        self.runs = self._read("runs.json", [])
        self.pruned_ids = self._read("pruned_ids.json", [])

    def _read(self, name: str, default):
        p = self.dir / name
        if p.exists():
            try:
                return json.loads(p.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                return default
        return default

    # ── 용량 ──
    def _serialize_months(self) -> dict[str, str]:
        by_month: dict[str, list] = defaultdict(list)
        for it in self.items.values():
            by_month[month_of(it)].append(compact(it))
        out = {}
        for m, lst in by_month.items():
            lst.sort(key=lambda x: (x.get("date") or x.get("first") or "", x["id"]), reverse=True)
            out[f"{m}.json"] = dumps_items(lst)
        return out

    @staticmethod
    def _bytes(s: str) -> int:
        return len(s.encode("utf-8"))

    def prune(self, extra_bytes: int) -> dict | None:
        """용량 초과 시 오래된 날짜부터 삭제. extra_bytes = meta·runs 등 나머지 파일 예상 크기."""
        max_b = int(float(self.settings.get("maxDataMB", 300)) * 1024 * 1024)
        target = int(max_b * float(self.settings.get("pruneToRatio", 0.85)))
        sizes = {id_: self._bytes(json.dumps(compact(it), ensure_ascii=False, separators=(",", ":"))) + 2
                 for id_, it in self.items.items()}
        total = sum(sizes.values()) + extra_bytes
        if total <= max_b:
            return None
        by_day: dict[str, list[str]] = defaultdict(list)
        for id_, it in self.items.items():
            by_day[day_of(it)].append(id_)
        removed, removed_days = 0, []
        for day in sorted(by_day):
            if total <= target:
                break
            for id_ in by_day[day]:
                total -= sizes[id_]
                del self.items[id_]
                self.pruned_ids.append(id_)
                removed += 1
            removed_days.append(day)
        keep = int(self.settings.get("prunedIdsKeep", 100000))
        self.pruned_ids = self.pruned_ids[-keep:]
        return {"removed": removed, "fromDay": removed_days[0] if removed_days else None,
                "toDay": removed_days[-1] if removed_days else None, "bytesAfter": total,
                "maxBytes": max_b}

    # ── 쓰기 ──
    def save(self, meta: dict, run: dict) -> dict:
        months = self._serialize_months()
        changed = []
        for name, txt in months.items():
            if self._orig_files.get(name) != txt:
                (self.items_dir / name).write_text(txt, encoding="utf-8")
                changed.append(name)
        for name in list(self._orig_files):
            if name not in months:
                (self.items_dir / name).unlink(missing_ok=True)
                changed.append(name + " (삭제)")

        self.runs.insert(0, run)
        self.runs = self.runs[: int(self.settings.get("runsKeep", 400))]
        runs_txt = json.dumps(self.runs, ensure_ascii=False, separators=(",", ":"))
        pruned_txt = json.dumps(self.pruned_ids, ensure_ascii=False, separators=(",", ":"))

        used = sum(self._bytes(t) for t in months.values()) + self._bytes(runs_txt) + self._bytes(pruned_txt)
        meta["storage"]["usedBytes"] = used + 20000  # meta.json 자체 대략치 포함
        meta["months"] = sorted(
            [{"month": n[:-5], "items": t.count("\n") - 1, "bytes": self._bytes(t)} for n, t in months.items()],
            key=lambda x: x["month"], reverse=True)
        (self.dir / "runs.json").write_text(runs_txt, encoding="utf-8")
        (self.dir / "pruned_ids.json").write_text(pruned_txt, encoding="utf-8")
        (self.dir / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
        return {"changedMonths": changed, "usedBytes": meta["storage"]["usedBytes"]}

    def extra_bytes_estimate(self) -> int:
        runs_b = len(json.dumps(self.runs[:400], ensure_ascii=False).encode("utf-8"))
        pruned_b = len(json.dumps(self.pruned_ids, ensure_ascii=False).encode("utf-8"))
        return runs_b + pruned_b + 60000


def rules_hash(root: Path) -> str:
    h = hashlib.sha1()
    h.update((root / "config" / "keywords.json").read_bytes())
    return h.hexdigest()[:12]


def summarize_days(items: dict) -> tuple[dict, dict, Counter]:
    days: dict[str, Counter] = defaultdict(Counter)
    first_days: Counter = Counter()
    grades: Counter = Counter()
    for it in items.values():
        d = day_of(it)
        g = it.get("grade", "일반")
        days[d]["n"] += 1
        days[d][g] += 1
        grades[g] += 1
        if not it.get("base"):
            first_days[it.get("first", "")] += 1
    return ({d: dict(c) for d, c in sorted(days.items()) if d},
            {d: n for d, n in sorted(first_days.items()) if d}, grades)


def env_trigger() -> str:
    ev = os.environ.get("GITHUB_EVENT_NAME", "")
    if ev == "schedule" and os.environ.get("SCHEDULE_BACKUP", "").lower() == "true":
        return "자동(보조 예약)"
    return {"schedule": "자동(예약)", "workflow_dispatch": "수동"}.get(ev, ev or "로컬")
