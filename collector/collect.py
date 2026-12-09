"""공고 수집 실행.

사용 예)
  python -m collector.collect                     # 전체 수집 (data/ 폴더에 저장)
  python -m collector.collect --only nia-notice,iris
  python -m collector.collect --no-detail         # 상세 본문 읽기 생략 (빠름)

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
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import net, parsers
from .classify import classify
from .net import FetchError
from .store import Store, compact, env_trigger, rules_hash, summarize_days

ROOT = Path(__file__).resolve().parent.parent
KST = timezone(timedelta(hours=9))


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
    """예외를 (상태, 사람이 읽을 메시지)로 바꾼다."""
    msg = str(exc)
    if isinstance(exc, parsers.NeedsKey):
        return "needs_key", msg
    if isinstance(exc, FetchError):
        low = msg.lower()
        if "403" in msg or "connecttimeout" in low or "timed out" in low or "connection refused" in low:
            return "blocked", "접속 거부/시간 초과 — GitHub 서버(해외)에서의 접속을 막는 것으로 보임: " + msg[:200]
        return "fail", "접속 실패: " + msg[:300]
    if isinstance(exc, parsers.ParseError):
        return "fail", "목록 해석 실패: " + msg[:300]
    return "fail", f"{type(exc).__name__}: {msg[:300]}"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", default=os.environ.get("COLLECT_ONLY", ""), help="쉼표로 구분한 소스 id")
    ap.add_argument("--data-dir", default=os.environ.get("DATA_DIR", str(ROOT / "data")))
    ap.add_argument("--no-detail", action="store_true")
    ap.add_argument("--pages", type=int, default=0, help="게시판별 읽을 페이지 수(기본: 소스별 설정)")
    args = ap.parse_args(argv)

    settings = load_json("config/settings.json")
    sources = [s for s in load_json("config/sources.json")["sources"] if s.get("enabled", True)]
    only = {x.strip() for x in args.only.split(",") if x.strip()}
    if only:
        unknown = only - {s["id"] for s in sources}
        if unknown:
            print("알 수 없는 소스 id:", ", ".join(sorted(unknown)))
            return 2
        sources = [s for s in sources if s["id"] in only]
    src_by_id = {s["id"]: s for s in load_json("config/sources.json")["sources"]}

    store = Store(Path(args.data_dir), settings)
    store.load()
    started = now_kst()
    today = started.strftime("%Y-%m-%d")
    pruned_set = set(store.pruned_ids)
    opts = {"pages": args.pages} if args.pages else {}
    fixed = repair_summaries(store.items)
    if fixed:
        print(f"🧽 저장된 요약 {fixed}건 정리 (머리글이 섞인 요약은 본문을 다시 읽음)")

    # 키워드 규칙이 바뀌었으면 기존 공고도 다시 분류
    rh = rules_hash(ROOT)
    if store.meta.get("rulesHash") != rh:
        for it in store.items.values():
            src = src_by_id.get(it["src"])
            if src:
                old_target = (it.get("kw") or {}).get("target", [])
                c = classify({**it, "body": " ".join(old_target)}, src)
                it.update(grade=c["grade"], kw=c["kw"], pub=c["forPublic"], ul=c["ulsan"])

    detail_budget = 0 if args.no_detail else int(settings.get("detailPerRun", 80))
    per_source_detail = int(settings.get("detailPerSource", 15))
    results = []

    for src in sources:
        t0 = time.time()
        res = {"id": src["id"], "no": src["no"], "status": "ok", "found": 0, "new": 0, "base": 0, "updated": 0,
               "error": None, "ms": 0}
        # GitHub 서버(해외)에서 막히는 것으로 확인된 게시판은 재시도 없이 빨리 포기 (sources.json의 fastFail)
        saved_net = (net.RETRIES, net.TIMEOUT, os.environ.get("FETCH_CURL_FALLBACK"))
        if src.get("fastFail"):
            net.RETRIES, net.TIMEOUT = 0, 15
            os.environ["FETCH_CURL_FALLBACK"] = "0"
        try:
            fn = parsers.PARSERS[src["parser"]]
            got = fn(src, opts)
            res["found"] = len(got)
            first_time = not any(it["src"] == src["id"] for it in store.items.values())
            used_detail = 0
            for raw in got:
                iid = f"{src['id']}:{raw['nid']}"
                if iid in pruned_set:
                    continue
                cur = store.items.get(iid)
                if cur is None:
                    body = raw.get("body")
                    need_detail = bool(raw.get("detail"))
                    if need_detail and detail_budget > 0 and used_detail < per_source_detail and not first_time:
                        try:
                            body = parsers.fetch_detail(raw) or body
                        except Exception as e:  # noqa: BLE001
                            print(f"  · 상세 읽기 실패 {iid}: {str(e)[:120]}")
                        detail_budget -= 1
                        used_detail += 1
                        need_detail = False
                    it = {k: raw.get(k) for k in ("title", "url", "date", "period", "state", "dept",
                                                    "noticeNo", "summary", "pinned")}
                    if not it.get("summary") and body:
                        it["summary"] = make_summary(it.get("title"), body)
                    it.update(id=iid, src=src["id"], first=today, seen=today,
                              base=1 if first_time else None, needDetail=need_detail or None)
                    c = classify({**it, "body": body}, src)
                    it.update(grade=c["grade"], kw=c["kw"], pub=c["forPublic"], ul=c["ulsan"])
                    store.items[iid] = it
                    # 게시판을 처음 수집할 때 이미 올라와 있던 글은 '신규'가 아니라 기준선으로 센다
                    res["base" if first_time else "new"] += 1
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
                        c = classify({**cur, "body": raw.get("body") or " ".join(old_target)}, src)
                        cur.update(grade=c["grade"], kw=c["kw"], pub=c["forPublic"], ul=c["ulsan"])
                        res["updated"] += 1
            # 지난번에 못 읽은 상세 본문 채우기
            for it in list(store.items.values()):
                if detail_budget <= 0 or used_detail >= per_source_detail:
                    break
                if it["src"] == src["id"] and it.get("needDetail"):
                    raw = next((r for r in got if f"{src['id']}:{r['nid']}" == it["id"]), None)
                    if raw is None or not raw.get("detail"):
                        it.pop("needDetail", None)
                        continue
                    try:
                        body = parsers.fetch_detail(raw)
                        if body:
                            if not it.get("summary"):
                                it["summary"] = make_summary(it.get("title"), body)
                            c = classify({**it, "body": body}, src)
                            it.update(grade=c["grade"], kw=c["kw"], pub=c["forPublic"], ul=c["ulsan"])
                    except Exception as e:  # noqa: BLE001
                        print(f"  · 상세 읽기 실패 {it['id']}: {str(e)[:120]}")
                    it.pop("needDetail", None)
                    detail_budget -= 1
                    used_detail += 1
        except Exception as e:  # noqa: BLE001
            res["status"], res["error"] = error_status(e)
            if res["status"] == "fail" and not isinstance(e, (FetchError, parsers.ParseError)):
                traceback.print_exc()
        finally:
            net.RETRIES, net.TIMEOUT = saved_net[0], saved_net[1]
            if saved_net[2] is None:
                os.environ.pop("FETCH_CURL_FALLBACK", None)
            else:
                os.environ["FETCH_CURL_FALLBACK"] = saved_net[2]
        res["ms"] = int((time.time() - t0) * 1000)
        results.append(res)
        mark = {"ok": "✅", "fail": "❌", "blocked": "🌐", "needs_key": "🔑"}[res["status"]]
        print(f"{mark} [{src['no']:>2}] {src['orgFull']} / {src['board']}: "
              f"{res['found']}건 (신규 {res['new']}, 기준선 {res['base']}, 변경 {res['updated']}) {res['ms']/1000:.1f}s"
              + (f"  ← {res['error']}" if res['error'] else ""), flush=True)

    # 이번에 수집하지 않은 소스는 직전 상태를 이어받아 표시
    prev_sources = (store.meta.get("sources") or {})
    finished = now_kst()
    run = {
        "id": os.environ.get("GITHUB_RUN_ID") or finished.strftime("local-%Y%m%d%H%M%S"),
        "num": os.environ.get("GITHUB_RUN_NUMBER"),
        "trigger": env_trigger(),
        "startedAt": started.isoformat(timespec="seconds"),
        "finishedAt": finished.isoformat(timespec="seconds"),
        "partial": bool(only),
        "sources": results,
        "new": sum(r["new"] for r in results),
        "base": sum(r["base"] for r in results),
        "ok": sum(1 for r in results if r["status"] == "ok"),
        "fail": sum(1 for r in results if r["status"] == "fail"),
        "blocked": sum(1 for r in results if r["status"] == "blocked"),
        "needsKey": sum(1 for r in results if r["status"] == "needs_key"),
    }

    pr = store.prune(store.extra_bytes_estimate())
    storage = dict(store.meta.get("storage") or {})
    storage["maxBytes"] = int(float(settings.get("maxDataMB", 300)) * 1024 * 1024)
    storage["pruneToRatio"] = settings.get("pruneToRatio", 0.85)
    if pr:
        storage["lastPrune"] = {**pr, "at": finished.isoformat(timespec="seconds")}
        storage["prunedTotal"] = int(storage.get("prunedTotal") or 0) + pr["removed"]
        run["pruned"] = pr["removed"]
        print(f"🧹 용량 정리: {pr['removed']}건 삭제 ({pr['fromDay']} ~ {pr['toDay']})")

    src_state = dict(prev_sources)
    counts = {}
    for it in store.items.values():
        counts[it["src"]] = counts.get(it["src"], 0) + 1
    for r in results:
        st = dict(src_state.get(r["id"]) or {})
        st.update(lastStatus=r["status"], lastRunAt=run["finishedAt"], lastError=r["error"],
                  lastFound=r["found"])
        if r["status"] == "ok":
            st["lastOkAt"] = run["finishedAt"]
        src_state[r["id"]] = st
    for sid in src_state:
        src_state[sid]["items"] = counts.get(sid, 0)

    days, first_days, grades = summarize_days(store.items)
    dates = sorted(d for d in days)
    meta = {
        "title": "AI 공모사업 모니터링",
        "repo": os.environ.get("GITHUB_REPOSITORY") or store.meta.get("repo"),
        "generatedAt": finished.isoformat(timespec="seconds"),
        "schedule": settings.get("schedule"),
        "rulesHash": rh,
        "lastRun": {k: run[k] for k in ("id", "num", "trigger", "startedAt", "finishedAt", "new", "base", "ok", "fail",
                                         "blocked", "needsKey", "partial")},
        "totals": {"items": len(store.items), "grades": dict(grades)},
        "range": {"from": dates[0] if dates else None, "to": dates[-1] if dates else None},
        "days": days,
        "firstSeen": first_days,
        "sources": src_state,
        "storage": storage,
        "months": [],
    }
    saved = store.save(meta, run)

    used_mb = saved["usedBytes"] / 1024 / 1024
    lines = [
        f"## 수집 결과 ({finished.strftime('%Y-%m-%d %H:%M')} KST, {run['trigger']})",
        f"- 신규 **{run['new']}건**" + (f" (처음 수집한 게시판의 기존 글 {run['base']}건은 기준선으로 저장)" if run['base'] else "") + f" · 성공 {run['ok']} · 실패 {run['fail']} · 해외 차단 {run['blocked']} · 키 필요 {run['needsKey']}",
        f"- 저장 공고 {len(store.items):,}건 · 데이터 {used_mb:.2f} MB / 한도 {settings.get('maxDataMB')} MB",
        "",
        "| No | 소스 | 결과 | 건수 | 신규 | 비고 |", "|---|---|---|---|---|---|",
    ]
    for r in results:
        s = src_by_id[r["id"]]
        mark = {"ok": "✅", "fail": "❌", "blocked": "🌐", "needs_key": "🔑"}[r["status"]]
        lines.append(f"| {s['no']} | {s['orgFull']} · {s['board']} | {mark} | {r['found']} | {r['new']} | "
                     f"{(r['error'] or '').replace('|', '/')[:120]} |")
    print("\n".join(lines))
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as f:
            threshold = int(settings.get("failAlertThreshold", 3))
            alert = "true" if run["fail"] >= threshold else "false"
            f.write(f"fail_count={run['fail']}\nnew_count={run['new']}\nalert={alert}\nthreshold={threshold}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
