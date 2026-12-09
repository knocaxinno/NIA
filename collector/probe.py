"""접속 진단: 각 수집 대상 주소에 실제로 접속되는지 확인한다.

사용: python -m collector.probe
GitHub Actions의 '접속 진단' 워크플로에서 실행하면 결과표가 실행 요약(Summary)에 나온다.
수집이 계속 실패하는 사이트가 '서버 차단'인지 '사이트 구조 변경'인지 가를 때 쓴다.
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

from . import net

ROOT = Path(__file__).resolve().parent.parent


def main() -> int:
    sources = json.loads((ROOT / "config" / "sources.json").read_text(encoding="utf-8"))["sources"]
    rows = []
    for s in sources:
        url = s["params"].get("feed") or s["url"]
        if s["parser"] == "bizinfo":
            url = "https://www.bizinfo.go.kr/uss/rss/bizinfoApi.do"
        if s["parser"] == "g2b":
            url = s["params"].get("endpoint") or "https://apis.data.go.kr/1230000/ad/BidPublicInfoService02/getBidPblancListInfoServcPPSSrch02"
        t = time.time()
        try:
            r = net.fetch(url, retries=1, timeout=25, ok_status=(200, 401))
            res = f"OK {r.status} ({len(r.content):,} bytes, {r.via})"
            ok = True
        except Exception as e:  # noqa: BLE001
            res = f"실패: {e}"
            ok = False
        rows.append((s["no"], s["orgFull"], s["board"], ok, res, time.time() - t))
        print(f"[{s['no']:>2}] {'O' if ok else 'X'} {s['orgFull']} / {s['board']} :: {res} ({time.time()-t:.1f}s)", flush=True)

    ok_n = sum(1 for r in rows if r[3])
    lines = [f"## 접속 진단 결과: {ok_n}/{len(rows)} 접속 성공", "",
             "| No | 기관 | 게시판 | 결과 | 시간 |", "|---|---|---|---|---|"]
    for no, org, board, ok, res, dt in rows:
        lines.append(f"| {no} | {org} | {board} | {'✅' if ok else '❌'} {res} | {dt:.1f}s |")
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    sys.exit(main())
