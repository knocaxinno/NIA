"""공고 수집 실행.

사용 예)
  python -m collector.collect                     # 전체 수집 (data/ 폴더에 저장)
  python -m collector.collect --only nia-notice,iris
  python -m collector.collect --retry-failed      # 오늘 실패한 게시판만 다시 수집 (없으면 아무것도 안 함)
  python -m collector.collect --no-detail         # 상세 본문 읽기 생략 (빠름)

수집 규칙
  - 기간: 수집 시점부터 windowHours(기본 24)시간 전까지 올라온 글만 새로 저장한다.
          게시판은 날짜만 주므로 '24시간 전 시각이 속한 날짜' 이후 글(=어제·오늘 날짜)을 받는다.
          이미 받은 글은 다시 '신규'가 되지 않는다(공고 ID로 구분).
          직전 수집이 실패해 마지막 성공이 24시간보다 오래됐으면 그때부터 받는다(최대 catchUpMaxDays일).
  - 중복: 여러 게시판에 같은 공고가 올라오면 하나만 대표로 보여준다(collector/dedup.py).
  - 재시도: 실패한 게시판(해외 차단·키 필요 제외)만 retryDelaySec초 뒤 다시 수집한다.
          그래도 실패하면 워크플로가 1시간 뒤 '--retry-failed'로 한 번 더 수집한다.

결과: data/ 아래 JSON 파일 갱신 + 콘솔/Actions 요약 출력.
수집이 일부 실패해도 나머지는 저장한다. 실패 내역은 data/runs.json → '수집 현황' 페이지에 표시된다.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import traceback
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import net, notify, parsers
from .classify import classify
from .dedup import mark_duplicates
from .net import FetchError
from .store import Store, env_trigger, rules_hash, summarize_days

ROOT = Path(__file__).resolve().parent.parent
KST = timezone(timedelta(hours=9))
MARK = {"ok": "✅", "fail": "❌", "blocked": "🌐", "needs_key": "🔑"}


def now_kst() -> datetime:
    return datetime.now(KST)


def load_json(rel: str) -> dict:
    return json.loads((ROOT / rel).read_text(encoding="utf-8"))


def make_summary(title: str, body: str | None) -> str | None:
    """본문 앞부분을 요약으로. 본문이 제목으로 시작하면 제목은 뺀다."""
    if not body:
        return None
    b = SEP_RUN.sub(" ", body).strip()          # '------', '======' 같은 구분선 제거
    b = re.sub(r"\s{2,}", " ", b)
    t = (title or "").strip()
    if t and b.startswith(t):
        b = b[len(t):].lstrip(" -:·")
    return b[:300] or None


SEP_RUN = re.compile(r"[-=_─━·*~]{4,}")
# 예전 선택자로 읽어 게시판 머리글(제목·작성일·조회수·첨부)이 요약에 섞인 경우. 찾으면 비우고 본문을 다시 읽는다.
NOISY_SUMMARY = {
    "ulsan-press": re.compile(r"^\[대표홈페이지\]|^보도자료 상세보기"),
    "kiat-biz": re.compile(r"게시글 내용입니다"),
    "kicox-notice": re.compile(r"^등록일 \d{4}-\d{2}-\d{2} 조회수"),
}


def repair_g2b(items: dict, sources: list[dict]) -> tuple[int, int]:
    """나라장터 저장분 정리: 같은 기관명 두 번 표시 → 한 번, 키워드가 다른 단어의 일부로만 걸린 공고 → 삭제.
    (2026-12-09 첫 수집분에 남은 것. 이후 수집은 parsers.g2b에서 거르므로 다시 생기지 않음)"""
    fixed = removed = 0
    for src in sources:
        if src.get("parser") != "g2b":
            continue
        p = src.get("params") or {}
        kws, insts = p.get("keywords") or [], p.get("institutions") or []
        for iid, it in list(items.items()):
            if it.get("src") != src["id"]:
                continue
            dept = it.get("dept") or ""
            uniq = " · ".join(dict.fromkeys(x for x in dept.split(" · ") if x))
            if uniq != dept:
                it["dept"] = uniq or None
                fixed += 1
            title = it.get("title") or ""
            if kws and not any(parsers._g2b_title_has(k, title) for k in kws) and not any(i in uniq for i in insts):
                del items[iid]
                removed += 1
    return fixed, removed


def repair_summaries(items: dict) -> int:
    """저장된 요약 정리: 구분선 제거, 머리글이 섞인 요약은 비우고 다음 수집 때 본문을 다시 읽도록 표시."""
    n = 0
    for it in items.values():
        s = it.get("summary")
        if not s:
            continue
        rx = NOISY_SUMMARY.get(it.get("src"))
        if rx and rx.search(s):
            it.pop("summary", None)
            it["needDetail"] = True
            n += 1
        elif SEP_RUN.search(s):
            it["summary"] = re.sub(r"\s{2,}", " ", SEP_RUN.sub(" ", s)).strip()[:300] or None
            n += 1
    return n


def error_status(exc: Exception) -> tuple[str, str]:
    """예외를 (상태, 사람이 읽을 메시지)로 바꾼다. 메시지에 인증키가 섞이지 않게 가린다."""
    msg = net.redact(str(exc))
    if isinstance(exc, parsers.NeedsKey):
        return "needs_key", msg
    if isinstance(exc, FetchError):
        low = msg.lower()
        if "403" in msg or "connecttimeout" in low or "timed out" in low or "connection refused" in low:
            return "blocked", "접속 거부/시간 초과 — GitHub 서버(해외)에서의 접속을 막는 것으로 보임: " + msg[:200]
        return "fail", "접속 실패: " + msg[:300]
    if isinstance(exc, parsers.ApiError):
        return "fail", msg[:300]
    if isinstance(exc, parsers.ParseError):
        return "fail", "목록 해석 실패: " + msg[:300]
    return "fail", f"{type(exc).__name__}: {msg[:300]}"


def window_start(src_id: str, started: datetime, meta_sources: dict, settings: dict) -> datetime:
    """이 게시판에서 '새 글'로 받을 시작 시각. 기본은 24시간 전, 직전 성공이 더 오래됐으면 그때부터."""
    base = started - timedelta(hours=float(settings.get("windowHours", 24)))
    last_ok = (meta_sources.get(src_id) or {}).get("lastOkAt")
    if last_ok:
        try:
            lo = datetime.fromisoformat(last_ok)
        except ValueError:
            lo = None
        if lo and lo < base:
            floor = started - timedelta(days=float(settings.get("catchUpMaxDays", 7)))
            return max(lo, floor)
    return base


def summarize_collected(items: dict, keep_days: int = 730) -> dict:
    """게시일(date)별 · 게시판별 건수. '수집 현황' 페이지의 날짜별 표에 쓴다. (수집한 날짜가 아니라 글이 올라온 날짜 기준)
    매일 수집은 '어제·오늘 날짜 글'을 받으므로 하루치 글은 두 번의 수집에 나뉘어 들어온다 → via에 어느 날 수집에서 몇 건 받았는지 남긴다.
    all = 그날 게시된 글 전체, n = 중복을 뺀 건수, dup = 다른 게시판과 겹친 글, via = {수집일: 건수}.
    게시일을 모르는 글(거의 없음)은 수집일로 센다."""
    daily: dict[str, dict] = defaultdict(lambda: {"n": 0, "all": 0, "dup": 0, "src": Counter(), "via": Counter()})
    for it in items.values():
        d = it.get("date") or it.get("first")
        if not d:
            continue
        x = daily[d]
        x["all"] += 1
        x["src"][it["src"]] += 1
        if it.get("first"):
            x["via"][it["first"]] += 1
        if it.get("dupOf"):
            x["dup"] += 1
        else:
            x["n"] += 1
    out = {}
    for d in sorted(daily)[-keep_days:]:
        x = daily[d]
        out[d] = {"n": x["n"], "all": x["all"], "dup": x["dup"], "src": dict(x["src"]), "via": dict(sorted(x["via"].items()))}
    return out


def first_run_at(store_meta: dict, runs: list, now: datetime) -> str:
    """정기 수집을 처음 시작한 시각 (meta에 한 번 남기면 계속 유지). 이 시각 24시간 전 날짜부터가 '빠짐없이 수집된' 게시일이다."""
    if store_meta.get("firstRunAt"):
        return store_meta["firstRunAt"]
    times = [r.get("startedAt") for r in runs if r.get("startedAt")]
    return min(times) if times else now.isoformat(timespec="seconds")


class Collector:
    def __init__(self, store: Store, settings: dict, src_by_id: dict, started: datetime, opts: dict,
                 detail_budget: int, backfill_days: int = 0):
        self.store = store
        self.settings = settings
        self.src_by_id = src_by_id
        self.started = started
        self.backfill_days = backfill_days    # 0이 아니면 이 일수만큼 지난 글까지 받음 (main의 days=N 설명 참고)
        self.today = started.strftime("%Y-%m-%d")
        self.opts = opts
        self.detail_budget = detail_budget
        self.per_source_detail = int(settings.get("detailPerSource", 30))
        # 첨부파일(HWP·HWPX·PDF)을 읽을 공고 수 한도. B 등급 후보(공모 유형+주제)만 읽어 A(공공기관 대상)인지 가린다
        self.att_budget = int(settings.get("attachPerRun", 40)) if detail_budget > 0 else 0
        self.pruned = set(store.pruned_ids)
        self.meta_sources = store.meta.get("sources") or {}

    def classify_into(self, it: dict, src: dict, body: str | None, files: str = "") -> None:
        c = classify({**it, "body": body, "files": files}, src)
        it.update(grade=c["grade"], kw=c["kw"], pub=c["forPublic"], ul=c["ulsan"])

    def read_detail(self, raw: dict, iid: str, want_files: bool = False) -> tuple[str | None, str, list[str] | None]:
        """(본문, 첨부 글자, 읽은 첨부 종류 — 첨부를 안 봤으면 None)."""
        want_files = want_files and self.att_budget > 0
        try:
            body, ftext, kinds = parsers.fetch_detail_ex(raw, want_files)
        except Exception as e:  # noqa: BLE001
            print(f"  · 상세 읽기 실패 {iid}: {net.redact(str(e))[:120]}")
            return None, "", None
        if want_files:
            self.att_budget -= 1
            if kinds:
                print(f"  · 첨부 {len(kinds)}개 읽음 ({', '.join(kinds)}) {iid}")
        return body, ftext, (kinds if want_files else None)

    @staticmethod
    def wants_files(src: dict, it: dict) -> bool:
        """첨부를 읽을 만한 공고: 게시판·입찰 공고이고 공모 유형+주제가 맞아(B 후보) 대상만 모르는 경우.
        sources.json에서 noAttach가 true인 게시판(첨부를 자동으로 내려받을 수 없는 곳)은 제외."""
        if src.get("kind") not in ("notice", "bid") or src.get("noAttach"):
            return False
        c = classify(it, src)
        return c["grade"] in ("A", "B") and not c["kw"]["target"]

    def run(self, src: dict) -> dict:
        """게시판 하나 수집. 반환값은 실행 기록(runs.json)에 들어가는 결과."""
        t0 = time.time()
        since = window_start(src["id"], self.started, self.meta_sources, self.settings)
        if self.backfill_days:
            since = min(since, self.started - timedelta(days=self.backfill_days))
        since_day = since.strftime("%Y-%m-%d")
        res = {"id": src["id"], "no": src["no"], "status": "ok", "since": since_day, "found": 0, "inWindow": 0,
               "new": 0, "dup": 0, "old": 0, "updated": 0, "error": None, "ms": 0, "attempts": 1,
               "_new_ids": []}
        # GitHub 서버(해외)에서 막히는 것으로 확인된 게시판은 재시도 없이 빨리 포기 (sources.json의 fastFail)
        saved_net = (net.RETRIES, net.TIMEOUT, os.environ.get("FETCH_CURL_FALLBACK"))
        if src.get("fastFail"):
            net.RETRIES, net.TIMEOUT = 0, 15
            os.environ["FETCH_CURL_FALLBACK"] = "0"
        try:
            self._collect(src, since_day, res)
        except Exception as e:  # noqa: BLE001
            res["status"], res["error"] = error_status(e)
            if res["status"] == "fail" and not isinstance(e, (FetchError, parsers.ParseError)):
                print(net.redact(traceback.format_exc()))
        finally:
            net.RETRIES, net.TIMEOUT = saved_net[0], saved_net[1]
            if saved_net[2] is None:
                os.environ.pop("FETCH_CURL_FALLBACK", None)
            else:
                os.environ["FETCH_CURL_FALLBACK"] = saved_net[2]
        res["ms"] = int((time.time() - t0) * 1000)
        print(f"{MARK[res['status']]} [{src['no']:>2}] {src['orgFull']} / {src['board']}: "
              f"목록 {res['found']}건 · {since_day} 이후 {res['inWindow']}건 (새 글 {len(res['_new_ids'])})"
              f" · 이전 글 {res['old']}건 건너뜀 {res['ms']/1000:.1f}s"
              + (f"  ← {res['error']}" if res["error"] else ""), flush=True)
        return res

    def _collect(self, src: dict, since_day: str, res: dict) -> None:
        store, today = self.store, self.today
        got = parsers.PARSERS[src["parser"]](src, self.opts)
        res["found"] = len(got)
        used_detail = 0
        seen_now: set[str] = set()
        for raw in got:
            iid = f"{src['id']}:{raw['nid']}"
            if iid in self.pruned or iid in seen_now:      # 상단 고정 글은 페이지마다 반복되므로 한 번만
                continue
            seen_now.add(iid)
            d = raw.get("date")
            in_window = not d or d >= since_day           # 날짜가 없는 글은 판단할 수 없어 받는다(이미 있으면 신규 아님)
            if in_window:
                res["inWindow"] += 1
            cur = store.items.get(iid)
            if cur is None:
                if not in_window:
                    res["old"] += 1
                    continue
                body = raw.get("body")
                it = {k: raw.get(k) for k in ("title", "url", "date", "period", "state", "dept",
                                                "noticeNo", "summary", "pinned")}
                need_detail = bool(raw.get("detail"))
                want_files = self.wants_files(src, {**it, "body": body})
                ftext, kinds = "", None
                if (need_detail or want_files) and self.detail_budget > 0 and used_detail < self.per_source_detail:
                    b, ftext, kinds = self.read_detail(raw, iid, want_files)
                    body = b or body
                    self.detail_budget -= 1
                    used_detail += 1
                    need_detail = False
                if not it.get("summary") and body:
                    it["summary"] = make_summary(it.get("title"), body)
                it.update(id=iid, src=src["id"], first=today, seen=today, needDetail=need_detail or None,
                          att=len(kinds) if kinds is not None else None)
                self.classify_into(it, src, body, ftext)
                store.items[iid] = it
                res["_new_ids"].append(iid)
            else:
                changed = False
                for k in ("title", "url", "period", "state", "dept", "noticeNo", "pinned"):
                    v = raw.get(k)
                    if v and cur.get(k) != v:
                        cur[k] = v
                        changed = True
                if raw.get("date") and not cur.get("date"):
                    cur["date"] = raw["date"]
                    changed = True
                cur["seen"] = today
                if changed:
                    old_target = (cur.get("kw") or {}).get("target", [])
                    self.classify_into(cur, src, raw.get("body") or " ".join(old_target))
                    res["updated"] += 1
        # 지난번에 못 읽은 상세 본문 채우기, 첨부를 아직 안 본 B 등급 공고의 첨부 읽기 (목록에 아직 보이는 글만)
        raw_by_id = {f"{src['id']}:{r['nid']}": r for r in got}
        for it in list(store.items.values()):
            if self.detail_budget <= 0 or used_detail >= self.per_source_detail:
                break
            if it["src"] != src["id"]:
                continue
            want_files = it.get("att") is None and self.att_budget > 0 and self.wants_files(src, it)
            if not (it.get("needDetail") or want_files):
                continue
            raw = raw_by_id.get(it["id"])
            if raw is None or not (raw.get("detail") or want_files):
                it.pop("needDetail", None)
                continue
            body, ftext, kinds = self.read_detail(raw, it["id"], want_files)
            if body and not it.get("summary"):
                it["summary"] = make_summary(it.get("title"), body)
            if kinds is not None:
                it["att"] = len(kinds)
            if body or ftext:
                old_target = " ".join((it.get("kw") or {}).get("target", []))
                self.classify_into(it, src, " ".join(x for x in (body, old_target) if x), ftext)
            it.pop("needDetail", None)
            self.detail_budget -= 1
            used_detail += 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", default=os.environ.get("COLLECT_ONLY", ""), help="쉼표로 구분한 소스 id")
    ap.add_argument("--retry-failed", action="store_true",
                    default=os.environ.get("RETRY_FAILED", "").lower() in ("1", "true", "yes"),
                    help="오늘 실패한 게시판만 다시 수집")
    ap.add_argument("--once-daily", action="store_true",
                    default=os.environ.get("ONCE_DAILY", "").lower() in ("1", "true", "yes"),
                    help="오늘 정기 수집 시각 이후 전체 수집을 이미 했으면 건너뜀 (예약 실행·보조 예약 실행용)")
    ap.add_argument("--data-dir", default=os.environ.get("DATA_DIR", str(ROOT / "data")))
    ap.add_argument("--no-detail", action="store_true")
    ap.add_argument("--no-retry", action="store_true", help="실패 시 같은 실행 안에서 다시 시도하지 않음")
    ap.add_argument("--pages", type=int, default=0, help="게시판별 읽을 페이지 수(기본: 소스별 설정)")
    args = ap.parse_args(argv)

    settings = load_json("config/settings.json")
    all_sources = load_json("config/sources.json")["sources"]
    src_by_id = {s["id"]: s for s in all_sources}
    sources = [s for s in all_sources if s.get("enabled", True)]
    only = {x.strip() for x in args.only.split(",") if x.strip()}
    # 지난 글 가져오기: only에 게시판 id와 함께 'days=N'을 적으면(예: keit-anncm,keit-dmnd,days=60) 그 게시판만
    # 평소(24시간)보다 넓게 N일 전 글부터 받는다. 새로 추가한 게시판의 기존 글을 한 번 채울 때 쓴다.
    # (워크플로의 수동 실행 입력이 'only' 하나뿐이라 그 칸에 함께 적는 방식. 목록에서 읽는 페이지 수는 그대로라 그 안의 글까지만)
    backfill_days = 0
    for tok in [x for x in only if x.lower().startswith("days=")]:
        only.discard(tok)
        val = tok[5:]
        if not val.isdigit() or not 1 <= int(val) <= 365:
            print(f"days 값이 잘못됐습니다: {tok} (1~365 사이 정수)")
            return 2
        backfill_days = int(val)
    if backfill_days and not only:
        print("days=N은 게시판 id와 함께 적어야 합니다 (예: keit-anncm,days=60). 전체 게시판에는 쓸 수 없습니다.")
        return 2
    if only:
        unknown = only - {s["id"] for s in sources}
        if unknown:
            print("알 수 없는 소스 id:", ", ".join(sorted(unknown)))
            return 2
        sources = [s for s in sources if s["id"] in only]

    store = Store(Path(args.data_dir), settings)
    store.load()
    started = now_kst()
    today = started.strftime("%Y-%m-%d")

    def output(**kv) -> None:
        if os.environ.get("GITHUB_OUTPUT"):
            with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as f:
                f.write("".join(f"{k}={v}\n" for k, v in kv.items()))

    # 예약 실행은 13:00(정기)과 13:41(보조) 두 번 걸려 있다. GitHub 예약이 늦거나 건너뛰는 경우를 대비한 것으로,
    # 둘 중 먼저 시작한 것만 수집하고 나머지는 건너뛴다 (그 사이 손으로 돌린 전체 수집도 같은 것으로 본다)
    if args.once_daily and not only and not args.retry_failed:
        after = str(settings.get("dailyRunFrom", "12:50"))
        done = next((r for r in store.runs
                     if not r.get("partial") and str(r.get("startedAt", ""))[:10] == today
                     and str(r.get("startedAt", ""))[11:16] >= after), None)
        if done:
            print(f"⏭️ 오늘 {str(done['startedAt'])[11:16]}에 시작한 전체 수집({done.get('trigger')})이 이미 있어 건너뜁니다.")
            output(skipped="true", fail_count=0, new_count=0, alert="false",
                   threshold=int(settings.get("failAlertThreshold", 3)))
            return 0

    # 실패 경로 재수집: 오늘 실행에서 '실패'로 끝난 게시판만 (해외 차단·키 필요는 다시 해도 같으므로 제외)
    if args.retry_failed:
        prev = store.meta.get("sources") or {}
        sources = [s for s in sources
                   if (prev.get(s["id"]) or {}).get("lastStatus") == "fail"
                   and str((prev.get(s["id"]) or {}).get("lastRunAt") or "")[:10] == today]
        if not sources:
            print(f"♻️ {today} 실패한 게시판이 없어 재수집하지 않습니다.")
            output(skipped="true", fail_count=0, new_count=0, alert="false",
                   threshold=int(settings.get("failAlertThreshold", 3)))
            return 0
        print("♻️ 실패 경로 재수집:", ", ".join(s["id"] for s in sources))

    fixed = repair_summaries(store.items)
    if fixed:
        print(f"🧽 저장된 요약 {fixed}건 정리 (머리글이 섞인 요약은 본문을 다시 읽음)")
    g_fixed, g_removed = repair_g2b(store.items, all_sources)
    if g_fixed or g_removed:
        print(f"🧽 나라장터 저장분 정리: 기관명 중복 {g_fixed}건, 단어 일부로만 걸린 공고 {g_removed}건 삭제")

    # 키워드 규칙이 바뀌었으면 기존 공고도 다시 분류
    rh = rules_hash(ROOT)
    if store.meta.get("rulesHash") != rh:
        for it in store.items.values():
            src = src_by_id.get(it["src"])
            if src:
                old_target = (it.get("kw") or {}).get("target", [])
                c = classify({**it, "body": " ".join(old_target)}, src)
                it.update(grade=c["grade"], kw=c["kw"], pub=c["forPublic"], ul=c["ulsan"])

    col = Collector(store, settings, src_by_id, started, {"pages": args.pages} if args.pages else {},
                    0 if args.no_detail else int(settings.get("detailPerRun", 150)), backfill_days)
    print(f"🗓️ 기준: {started.strftime('%Y-%m-%d %H:%M')} KST부터 {settings.get('windowHours', 24)}시간 전까지 올라온 글")
    if backfill_days:
        print(f"📥 지난 글 가져오기: {', '.join(sorted(only))} — {backfill_days}일 전"
              f"({(started - timedelta(days=backfill_days)).strftime('%Y-%m-%d')})부터 올라온 글 (이번 실행만)")
    results = {s["id"]: col.run(s) for s in sources}

    # 같은 실행 안에서 실패한 게시판만 잠시 뒤 다시 시도
    attempts = 0 if args.no_retry else int(settings.get("retryAttempts", 1))
    delay = int(settings.get("retryDelaySec", 120))
    for n in range(attempts):
        failed = [s for s in sources if results[s["id"]]["status"] == "fail"]
        if not failed:
            break
        print(f"⏳ 실패한 {len(failed)}곳({', '.join(s['id'] for s in failed)})만 {delay}초 뒤 다시 수집합니다 ({n + 1}/{attempts})",
              flush=True)
        time.sleep(delay)
        for s in failed:
            prev_res = results[s["id"]]
            res = col.run(s)
            res["attempts"] = prev_res["attempts"] + 1
            res["firstError"] = prev_res.get("firstError") or prev_res["error"]
            res["_new_ids"] = prev_res["_new_ids"] + res["_new_ids"]
            results[s["id"]] = res

    # 중복 표시 (전체를 다시 계산) → 이번에 받은 글을 '신규' / '중복'으로 나눈다
    group_of = mark_duplicates(store.items, src_by_id, int(settings.get("dupWindowDays", 3)))
    all_new = {i for r in results.values() for i in r["_new_ids"]}
    fresh_ids: list[str] = []          # 이번에 처음 보는 공고(중복 제외) → 메일 알림
    for r in results.values():
        for iid in r.pop("_new_ids"):
            members = group_of.get(iid, [iid])
            pre_existing = any(m not in all_new for m in members)
            if store.items[iid].get("dupOf") or pre_existing:
                r["dup"] += 1
            else:
                r["new"] += 1
                fresh_ids.append(iid)
    res_list = [results[s["id"]] for s in sources]

    prev_sources = (store.meta.get("sources") or {})
    finished = now_kst()
    run = {
        "id": os.environ.get("GITHUB_RUN_ID") or finished.strftime("local-%Y%m%d%H%M%S"),
        "num": os.environ.get("GITHUB_RUN_NUMBER"),
        "trigger": "실패 재수집" if args.retry_failed else env_trigger(),
        "startedAt": started.isoformat(timespec="seconds"),
        "finishedAt": finished.isoformat(timespec="seconds"),
        "partial": bool(only) or args.retry_failed,
        "sources": res_list,
        "new": sum(r["new"] for r in res_list),
        "dup": sum(r["dup"] for r in res_list),
        "base": 0,
        "ok": sum(1 for r in res_list if r["status"] == "ok"),
        "fail": sum(1 for r in res_list if r["status"] == "fail"),
        "blocked": sum(1 for r in res_list if r["status"] == "blocked"),
        "needsKey": sum(1 for r in res_list if r["status"] == "needs_key"),
        "retried": sum(1 for r in res_list if r["attempts"] > 1),
    }
    if backfill_days:
        run["backfillDays"] = backfill_days

    pr = store.prune(store.extra_bytes_estimate())
    storage = dict(store.meta.get("storage") or {})
    storage["maxBytes"] = int(float(settings.get("maxDataMB", 300)) * 1024 * 1024)
    storage["pruneToRatio"] = settings.get("pruneToRatio", 0.85)
    if pr:
        storage["lastPrune"] = {**pr, "at": finished.isoformat(timespec="seconds")}
        storage["prunedTotal"] = int(storage.get("prunedTotal") or 0) + pr["removed"]
        run["pruned"] = pr["removed"]
        print(f"🧹 용량 정리: {pr['removed']}건 삭제 ({pr['fromDay']} ~ {pr['toDay']})")
        mark_duplicates(store.items, src_by_id, int(settings.get("dupWindowDays", 3)))

    src_state = dict(prev_sources)
    counts = Counter(it["src"] for it in store.items.values())
    for r in res_list:
        st = dict(src_state.get(r["id"]) or {})
        st.update(lastStatus=r["status"], lastRunAt=run["finishedAt"], lastError=r["error"], lastFound=r["found"])
        if r["status"] == "ok":
            st["lastOkAt"] = run["finishedAt"]
        src_state[r["id"]] = st
    for sid in src_state:
        src_state[sid]["items"] = counts.get(sid, 0)

    days, first_days, grades = summarize_days(store.items)
    dates = sorted(days)
    fra = first_run_at(store.meta, store.runs + [run], started)
    window_h = float(settings.get("windowHours", 24))
    cover_from = (datetime.fromisoformat(fra).astimezone(KST) - timedelta(hours=window_h)).strftime("%Y-%m-%d")
    meta = {
        "title": "AI 공모사업 모니터링",
        "repo": os.environ.get("GITHUB_REPOSITORY") or store.meta.get("repo"),
        "generatedAt": finished.isoformat(timespec="seconds"),
        "schedule": settings.get("schedule"),
        "windowHours": settings.get("windowHours", 24),
        "rulesHash": rh,
        "lastRun": {k: run[k] for k in ("id", "num", "trigger", "startedAt", "finishedAt", "new", "dup", "base", "ok",
                                         "fail", "blocked", "needsKey", "partial", "retried")},
        "totals": {"items": len(store.items), "unique": sum(1 for it in store.items.values() if not it.get("dupOf")),
                   "grades": dict(grades)},
        "range": {"from": dates[0] if dates else None, "to": dates[-1] if dates else None},
        "days": days,
        "firstSeen": first_days,
        "collected": summarize_collected(store.items),
        "firstRunAt": fra,
        # 이 날짜부터의 게시글은 매일 수집으로 빠짐없이 받는다. 그 전 날짜는 첫 수집 때 게시판 1~3쪽에서 받은 과거 글(일부)
        "coverFrom": cover_from,
        "sources": src_state,
        "storage": storage,
        "months": [],
    }
    saved = store.save(meta, run)

    used_mb = saved["usedBytes"] / 1024 / 1024
    lines = [
        f"## 수집 결과 ({finished.strftime('%Y-%m-%d %H:%M')} KST, {run['trigger']})",
        f"- 새 공고 **{run['new']}건** (다른 게시판과 겹친 {run['dup']}건 제외) · 성공 {run['ok']} · 실패 {run['fail']}"
        f" · 해외 차단 {run['blocked']} · 키 필요 {run['needsKey']}" + (f" · 재시도 {run['retried']}곳" if run["retried"] else ""),
        f"- 저장 공고 {len(store.items):,}건 · 데이터 {used_mb:.2f} MB / 한도 {settings.get('maxDataMB')} MB",
        "",
        "| No | 소스 | 결과 | 기준일 이후 | 신규 | 중복 | 비고 |", "|---|---|---|---|---|---|---|",
    ]
    for r in res_list:
        s = src_by_id[r["id"]]
        note = (r["error"] or "") or (f"재시도 후 성공 (처음: {r['firstError'][:60]})" if r.get("firstError") else "")
        lines.append(f"| {s['no']} | {s['orgFull']} · {s['board']} | {MARK[r['status']]} | {r['inWindow']} | {r['new']} | "
                     f"{r['dup']} | {note.replace('|', '/')[:120]} |")
    print("\n".join(lines))
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
    # 새 공고 메일 (MAIL_* Secrets가 있을 때만)
    if notify.configured():
        repo = os.environ.get("GITHUB_REPOSITORY") or store.meta.get("repo") or ""
        owner, _, name = repo.partition("/")
        site = f"https://{owner}.github.io/{name}/" if owner and name else ""
        fresh = sorted((store.items[i] for i in fresh_ids if i in store.items),
                       key=lambda it: ({"A": 0, "B": 1}.get(it.get("grade"), 2), it.get("src", "")))
        mail = notify.build(fresh, src_by_id, site, finished.strftime("%Y-%m-%d"), settings.get("mailGrades", ["A", "B", "참고"]))
        print("✉️ " + (notify.send(*mail) if mail else "알릴 새 공고가 없어 메일을 보내지 않았습니다"))
    threshold = int(settings.get("failAlertThreshold", 3))
    output(skipped="false", fail_count=run["fail"], new_count=run["new"],
           alert="true" if run["fail"] >= threshold else "false", threshold=threshold)
    return 0


if __name__ == "__main__":
    sys.exit(main())
