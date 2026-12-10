"""사이트별 목록 파서.

각 파서는 parse_xxx(source, opts) -> list[dict] 형태이며, dict는 아래 키를 가진다.
  nid      : 사이트 안에서의 글 번호 (중복 판별용, 필수)
  title    : 제목 (필수)
  url      : 상세 주소 (필수)
  date     : 게시일 YYYY-MM-DD (모르면 None)
  period   : 접수기간 문자열 (있으면)
  state    : 접수중/마감 같은 상태 (있으면)
  dept     : 담당부서·기관 (있으면)
  noticeNo : 공고번호 (있으면)
  summary  : 요약 (있으면, 짧게)
  pinned   : 상단 고정 공지 여부
  detail   : 상세 본문을 읽을 때 쓸 정보 (선택)

사이트 구조가 바뀌어 목록이 0건이 되면 ParseError를 내서 '수집 현황'에 실패로 드러나게 한다.
(0건인데 성공으로 보이면 아무도 모른 채 수집이 멈추기 때문)
"""
from __future__ import annotations

import html as htmllib
import os
import re
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, unquote, urlencode, urljoin, urlparse

import feedparser
from bs4 import BeautifulSoup

from .net import FetchError, fetch

KST = timezone(timedelta(hours=9))


class ParseError(Exception):
    pass


class ApiError(ParseError):
    """공공 API가 돌려준 오류 (인증키·활용신청 문제 등). 메시지를 그대로 보여 준다."""


class NeedsKey(Exception):
    """인증키가 없어 수집할 수 없음 (오류가 아니라 설정 필요 상태)."""


# ───────────────────────── 공통 도우미 ─────────────────────────

def clean(s) -> str:
    if s is None:
        return ""
    if not isinstance(s, str):
        s = s.get_text(" ", strip=True)
    s = htmllib.unescape(htmllib.unescape(s))
    s = s.replace("\xa0", " ")
    return re.sub(r"\s+", " ", s).strip()


_DATE_RES = [
    re.compile(r"(20\d{2})\s*[.\-/년]\s*(\d{1,2})\s*[.\-/월]\s*(\d{1,2})"),
    re.compile(r"(?<!\d)(\d{2})\.(\d{2})\.(\d{2})(?!\d)"),  # 25.09.23
]


def norm_date(s) -> str | None:
    s = clean(s)
    if not s:
        return None
    for i, rx in enumerate(_DATE_RES):
        m = rx.search(s)
        if m:
            y, mo, d = m.groups()
            y = int(y) + (2000 if i == 1 else 0)
            try:
                return datetime(int(y), int(mo), int(d)).strftime("%Y-%m-%d")
            except ValueError:
                return None
    return None


def soup_of(resp) -> BeautifulSoup:
    return BeautifulSoup(resp.content, "lxml")


def strip_jsession(url: str) -> str:
    return re.sub(r";jsessionid=[^?#]*", "", url)


def qs(url: str, key: str) -> str | None:
    v = parse_qs(urlparse(url).query).get(key)
    return v[0] if v else None


def js_args(s: str | None) -> list[str]:
    """onclick="fn('a','b')" 에서 ['a','b']를 꺼낸다."""
    if not s:
        return []
    m = re.search(r"\(([^)]*)\)", s)
    if not m:
        return []
    return [a.strip().strip("'\"") for a in m.group(1).split(",")]


def pages(source, default=1) -> int:
    return int(source.get("params", {}).get("pages") or os.environ.get("COLLECT_PAGES_OVERRIDE") or default)


def require(items: list, source) -> list:
    if not items:
        raise ParseError("목록에서 글을 하나도 찾지 못함 (사이트 구조가 바뀌었거나 접속이 막힘)")
    return items


def _dedupe(items: list[dict]) -> list[dict]:
    seen, out = set(), []
    for it in items:
        if it["nid"] in seen:
            continue
        seen.add(it["nid"])
        out.append(it)
    return out


# ───────────────────────── 파서 ─────────────────────────

def nia_bbs(source, opts):
    """NIA 공지사항·입찰공고(List.do)와 인공지능정부본부(ListBusiness.do)."""
    p = source["params"]
    base = "https://www.nia.or.kr/site/nia_kor/ex/bbs/"
    items = []
    n_pages = 1 if p.get("business") else pages(source, opts.get("pages", 2))
    for page in range(1, n_pages + 1):
        if p.get("business"):
            url = f"{base}ListBusiness.do?businessMnCd={p['business']}"
        else:
            url = f"{base}List.do?cbIdx={p['cbIdx']}&pageIndex={page}"
        s = soup_of(fetch(url))
        for li in s.select("li"):
            a = li.find("a", onclick=re.compile(r"doBbsFView"), recursive=False)
            if not a:
                continue
            args = js_args(a.get("onclick"))
            if len(args) < 2:
                continue
            cb, bc = args[0], args[1]
            parent = args[3] if len(args) > 3 and args[3] else bc
            subj = li.select_one("span.subject")
            title = clean(subj) if subj else clean(a.get("title", ""))
            title = re.sub(r"\s*(첨부파일 (있음|없음)|new)\s*$", "", title)
            title = re.sub(r"\s*첨부파일 (있음|없음)\s*", " ", title).replace(" new", "").strip()
            src = li.select_one("span.src")
            writer = li.select_one("span.writer")
            ems = writer.find_all("em") if writer else []
            items.append({
                "nid": f"{cb}-{bc}",
                "title": title,
                "url": f"{base}View.do?cbIdx={cb}&bcIdx={bc}&parentSeq={parent}",
                "date": norm_date(src) if src else norm_date(li),
                "dept": clean(ems[-1]) if ems else None,
                "pinned": "nia_noti" in (li.get("class") or []),
                "detail": {"selector": "div.detail_type01 div.con_area"},
            })
    return require(_dedupe(items), source)


def rss(source, opts):
    feed = source["params"]["feed"]
    r = fetch(feed)
    d = feedparser.parse(r.content)
    items = []
    for e in d.entries:
        link = (e.get("link") or "").replace("http://www.kisa.or.kr", "https://www.kisa.or.kr")
        nid = qs(link, "nttSeqNo") or qs(link, "postSeq") or link
        summary = clean(re.sub(r"<[^>]+>", " ", htmllib.unescape(e.get("summary", ""))))
        summary = re.sub(r"<!--.*?-->", " ", summary)
        summary = re.sub(r"\{\s*\"documentPr\".*", "", summary).strip()
        it = {
            "nid": str(nid),
            "title": clean(e.get("title")),
            "url": link,
            "date": norm_date(e.get("published", "")),
            "summary": summary[:400] or None,
            "body": summary[:6000] or None,
        }
        if "kisa.or.kr" in link:
            it["detail"] = {"selector": "div.board_detail_contents"}
        items.append(it)
    return require(items, source)


def mois_bbs(source, opts):
    p = source["params"]
    items = []
    for page in range(1, pages(source, opts.get("pages", 2)) + 1):
        url = ("https://www.mois.go.kr/frt/bbs/type010/commonSelectBoardList.do"
               f"?bbsId={p['bbsId']}&pageIndex={page}")
        s = soup_of(fetch(url))
        for tr in s.select("table tbody tr"):
            a = tr.find("a", href=re.compile(r"nttId="))
            if not a:
                continue
            href = strip_jsession(urljoin(url, a["href"]))
            tds = tr.find_all("td")
            items.append({
                "nid": qs(href, "nttId"),
                "title": clean(a),
                "url": href,
                "date": norm_date(tr),
                "dept": clean(tds[3]) if len(tds) > 3 else None,
                "detail": {"selector": "#print_area div.desc_pc, #print_area div.desc"},
            })
    return require(_dedupe(items), source)


def klid_bbs(source, opts):
    pid = source["params"]["pid"]
    url = f"https://www.klid.or.kr/open/bbs.do?PID={pid}"
    s = soup_of(fetch(url))
    items = []
    for tr in s.select("table tbody tr"):
        a = tr.find("a", onclick=re.compile(r"footerOnDetail"))
        if not a:
            continue
        args = js_args(a.get("onclick"))
        if len(args) < 2:
            continue
        items.append({
            "nid": args[1],
            "title": clean(a),
            "url": f"https://www.klid.or.kr/open/selectBoardDetail.do?PID={args[0]}&bbsSeq={args[1]}",
            "date": norm_date(tr),
        })
    return require(items, source)


def motir_bbs(source, opts):
    code = source["params"]["code"]
    items = []
    for page in range(1, pages(source, opts.get("pages", 2)) + 1):
        url = f"https://www.motir.go.kr/kor/article/{code}?pageIndex={page}"
        s = soup_of(fetch(url))
        for tr in s.select("table tbody tr"):
            a = tr.find("a", href=re.compile(r"/view"))
            if not a:
                continue
            m = re.search(r"/kor/article/([^/]+)/(\d+)/view", a["href"])
            if not m:
                continue
            tds = tr.find_all("td")
            items.append({
                "nid": m.group(2),
                "title": clean(a),
                "url": f"https://www.motir.go.kr/kor/article/{m.group(1)}/{m.group(2)}/view",
                "date": norm_date(tr),
                "noticeNo": clean(tds[0]) if tds else None,
                "dept": clean(tds[2]) if len(tds) > 2 else None,
                "detail": {"selector": "div.detail-cont"},
            })
    return require(_dedupe(items), source)


def pps_bbs(source, opts):
    key = source["params"]["key"]
    items = []
    for page in range(1, pages(source, opts.get("pages", 1)) + 1):
        url = f"https://www.pps.go.kr/kor/bbs/list.do?key={key}&pageIndex={page}"
        s = soup_of(fetch(url))
        for tr in s.select("table tbody tr"):
            a = tr.find("a", onclick=re.compile(r"goView"))
            if not a:
                continue
            args = js_args(a.get("onclick"))
            if not args:
                continue
            tds = tr.find_all("td")
            items.append({
                "nid": args[0],
                "title": clean(a),
                "url": f"https://www.pps.go.kr/kor/bbs/view.do?key={key}&bbsSn={args[0]}",
                "date": norm_date(tr),
                "dept": clean(tds[3]) if len(tds) > 3 else None,
                "detail": {"selector": "#brdContent, div.pcont"},
            })
    return require(_dedupe(items), source)


def ulsan_bbs(source, opts):
    p = source["params"]
    items = []
    for page in range(1, pages(source, opts.get("pages", 3)) + 1):
        url = (f"https://www.ulsan.go.kr/u/rep/bbs/list.ulsan?bbsId={p['bbsId']}&mId={p['mId']}"
               f"&page={page}")
        s = soup_of(fetch(url))
        for tr in s.select("table tbody tr"):
            a = tr.find("a", href=re.compile(r"dataId="))
            if not a:
                continue
            data_id = qs(urljoin(url, a["href"]), "dataId")
            tds = tr.find_all("td")
            items.append({
                "nid": data_id,
                "title": clean(a),
                "url": (f"https://www.ulsan.go.kr/u/rep/bbs/view.ulsan?bbsId={p['bbsId']}"
                        f"&mId={p['mId']}&dataId={data_id}"),
                "date": norm_date(tr),
                "dept": clean(tds[2]) if len(tds) > 2 else None,
                "detail": {"selector": "#bbsAreaDiv table.tbl_bd_view, #bbsAreaDiv", "label": "내용"},
            })
    return require(_dedupe(items), source)


def nipa_bbs(source, opts):
    items = []
    for page in range(1, pages(source, opts.get("pages", 1)) + 1):
        url = "https://www.nipa.kr/home/2-2" + (f"?curPage={page}" if page > 1 else "")
        s = soup_of(fetch(url))
        for tr in s.select("table tbody tr"):
            a = tr.find("a", href=re.compile(r"/home/2-2/\d+"))
            if not a:
                continue
            tds = tr.find_all("td", recursive=False)
            biz = tr.select_one("span.box")
            period = tr.select_one("span.bco")
            items.append({
                "nid": a["href"].rstrip("/").split("/")[-1],
                "title": clean(a),
                "url": urljoin("https://www.nipa.kr", a["href"]),
                "date": norm_date(tds[-1]) if tds else None,
                "state": clean(tds[1]) if len(tds) > 1 else None,
                "period": clean(period).replace("신청기간 :", "").strip() if period else None,
                "summary": ("사업명: " + clean(biz)) if biz else None,
            })
    return require(_dedupe(items), source)


def iris(source, opts):
    p = source["params"]
    list_url = "https://www.iris.go.kr/contents/retrieveBsnsAncmBtinSituListView.do"
    page_html = fetch(list_url)
    s = soup_of(page_html)
    form = s.find("form", id="bsnsAncmBtinSituListForm")
    base = {i.get("name"): i.get("value", "") for i in form.find_all("input") if i.get("name")} if form else {}
    hdr = {"X-Requested-With": "XMLHttpRequest", "Referer": list_url}
    items = []
    label = {"ancmPre": "공고예고", "ancmIng": "접수중", "ancmEnd": "마감"}
    for tab in p.get("tabs", ["ancmIng"]):
        for page in range(1, int(p.get("pages", 1)) + 1):
            data = dict(base, ancmPrg=tab, pageIndex=str(page))
            r = fetch("https://www.iris.go.kr/contents/retrieveBsnsAncmBtinSituList.do",
                      method="POST", data=data, headers=hdr)
            j = r.json()
            rows = j.get("listBsnsAncmBtinSitu") or []
            for d in rows:
                period = None
                if d.get("rcveStrDe") or d.get("rcveEndDe"):
                    period = f"{d.get('rcveStrDe', '')} ~ {d.get('rcveEndDe', '')}".replace(".", "-")
                items.append({
                    "nid": d["ancmId"],
                    "title": clean(d.get("ancmTl")),
                    "url": (f"https://www.iris.go.kr/contents/retrieveBsnsAncmView.do"
                            f"?ancmId={d['ancmId']}&ancmPrg={tab}"),
                    "date": norm_date(d.get("ancmDe")),
                    "period": period,
                    "state": label.get(tab) or clean(d.get("rcveSttSeNmLst")),
                    "dept": " · ".join(x for x in [clean(d.get("blngGovdSeNm")), clean(d.get("sorgnNm"))] if x),
                    "noticeNo": clean(d.get("ancmNo")) or None,
                    "summary": ("공모유형: " + clean(d.get("pbofrTpSeNmLst"))) if d.get("pbofrTpSeNmLst") else None,
                })
            pi = j.get("paginationInfo") or {}
            if page >= int(pi.get("totalPageCount") or 1):
                break
    return require(_dedupe(items), source)


def kicox_bbs(source, opts):
    board = source["params"]["board"]
    url = f"https://www.kicox.or.kr/boardList/{board}"
    s = soup_of(fetch(url))
    items = []
    for tr in s.select("table tbody tr"):
        a = tr.find("a", onclick=re.compile(r"bbsArticleDet"))
        if not a:
            continue
        args = js_args(a.get("onclick"))
        if not args:
            continue
        cont = tr.select_one("td.cont")
        items.append({
            "nid": args[0],
            "title": clean(cont or a),
            "url": f"https://www.kicox.or.kr/boardDetail/{board}?bbsSeq={args[0]}",
            "date": norm_date(tr.select_one("td.b_date") or tr),
            "detail": {"selector": "div.detPage div.tbody, div.detPage"},
        })
    return require(_dedupe(items), source)


def kiat(source, opts):
    board = source["params"]["board_id"]
    list_page = f"https://www.kiat.or.kr/front/board/boardContentsListPage.do?board_id={board}"
    s = soup_of(fetch(list_page))
    form = s.find("form", id="listFrm")
    data = {}
    if form:
        for i in form.find_all(["input", "select"]):
            if i.get("name"):
                data[i["name"]] = i.get("value", "")
    data.update({"board_id": board, "miv_pageNo": "1", "miv_pageSize": "20"})
    r = fetch("https://www.kiat.or.kr/front/board/boardContentsListAjax.do", method="POST", data=data,
              headers={"X-Requested-With": "XMLHttpRequest", "Referer": list_page})
    s2 = soup_of(r)
    items = []
    for tr in s2.select("tr"):
        a = tr.find("a", href=re.compile(r"contentsView"))
        if not a:
            continue
        cid = js_args(a["href"])[0]
        tds = [clean(td) for td in tr.find_all("td")]
        items.append({
            "nid": cid,
            "title": clean(a),
            "url": f"https://www.kiat.or.kr/front/board/boardContentsView.do?board_id={board}&contents_id={cid}",
            "date": norm_date(tds[2]) if len(tds) > 2 else None,
            "period": tds[3].replace("~", " ~ ") if len(tds) > 3 and tds[3] else None,
            "state": tds[4] if len(tds) > 4 and tds[4] else None,
            "detail": {"selector": "div.view_area div.viewTypeA_contents, div.view_area"},
        })
    return require(_dedupe(items), source)


UTP_STATE = {"1": "접수중", "2": "접수전", "3": "마감"}


def _utp_list(page, ref):
    """울산TP 공고 목록 JSON. GitHub 서버에서 쿠키 없이 처음 요청하면 목록 대신 true/false만 오는 경우가 있어,
    그때는 공고 화면을 열어 쿠키를 받은 뒤 한 번 더 요청한다."""
    text = ""
    for _ in range(2):
        r = fetch("https://www.utp.or.kr/proc/re_ancmt/list.php",
                  params={"task": "list", "page": page, "s_state": "", "sear": ""},
                  headers={"X-Requested-With": "XMLHttpRequest", "Referer": ref})
        text = r.text.strip()
        try:
            j = r.json()
        except ValueError:
            j = None
        if isinstance(j, dict):
            return j
        fetch(ref)
    raise ParseError(f"울산TP 목록 응답이 예상과 다름: {text[:80]!r}")


def utp_ancmt(source, opts):
    ref = "https://www.utp.or.kr/include/contents.php?mnuno=M0000018&menu_group=1&sno=0102"
    fetch(ref)  # 공고 화면을 먼저 열어 세션 쿠키를 받아 둔다
    items = []
    for page in range(1, pages(source, opts.get("pages", 2)) + 1):
        j = _utp_list(page, ref)
        if j.get("code") != "OK":
            raise ParseError(f"울산TP 목록 응답 오류: {j.get('msg')}")
        for d in j.get("data") or []:
            items.append({
                "nid": str(d["seq"]),
                "title": clean(d.get("title")),
                "url": f"{ref}&task=view&seq={d['seq']}",
                "date": norm_date(d.get("created_dt")),
                "period": f"{(d.get('apply_start_dt') or '')[:10]} ~ {(d.get('apply_end_dt') or '')[:10]}",
                "state": UTP_STATE.get(str(d.get("status"))),
                "pinned": d.get("is_gonggi") == "Y",
                "detail": {"utp_seq": str(d["seq"])},
            })
    return require(_dedupe(items), source)


def utp_board(source, opts):
    bo = source["params"]["bo_table"]
    url = f"https://www.utp.or.kr/board/board.php?bo_table={bo}&menu_group=4&sno=0401"
    s = soup_of(fetch(url))
    items = []
    for tr in s.select("table tbody tr"):
        a = tr.find("a", href=re.compile(r"wr_id="))
        if not a:
            continue
        href = urljoin(url, a["href"])
        wr = qs(href, "wr_id")
        tds = tr.find_all("td")
        items.append({
            "nid": wr,
            "title": clean(a),
            "url": f"https://www.utp.or.kr/board/board.php?bo_table={bo}&wr_id={wr}",
            "date": norm_date(tr),
            "dept": clean(tds[2]) if len(tds) > 2 else None,
            "pinned": bool(tds and clean(tds[0]) == "공지"),
            "detail": {"selector": "#bo_v_con, #bo_v_atc, div.view_content"},
        })
    return require(_dedupe(items), source)


def uipa_bbs(source, opts):
    url = "https://uipa.or.kr/webuser/business/list.html"
    s = soup_of(fetch(url))
    items = []
    for tr in s.select("table tbody tr"):
        a = tr.find("a", href=re.compile(r"bd_id="))
        if not a:
            continue
        bd = qs(urljoin(url, a["href"]), "bd_id")
        tds = [clean(td) for td in tr.find_all("td")]
        items.append({
            "nid": bd,
            "title": clean(a),
            "url": f"https://uipa.or.kr/webuser/business/view.html?bd_id={bd}",
            "date": norm_date(tr),
            "dept": tds[1] if len(tds) > 1 else None,
            "state": tds[-1] if tds else None,
            "detail": {"selector": "div.total_cont_wrap, div.view_cont, div.board_view"},
        })
    return require(items, source)


def max_uipa(source, opts):
    url = "https://max.uipa.or.kr/community_06.html"
    s = soup_of(fetch(url))
    items = []
    # 표가 아니라 <li class="list_body"> 목록 구조
    for tr in s.select(".list_body"):
        a = tr.find("a", href=re.compile(r"bid="))
        if not a:
            continue
        bid = qs(urljoin(url, a["href"]), "bid")
        items.append({
            "nid": bid,
            "title": clean(a),
            "url": ("https://max.uipa.or.kr/community_06.html?query=view&page=1&table=LimBo"
                    f"&botype=LIS_B01_06&page_num=10&bid={bid}"),
            "date": norm_date(tr),
            "detail": {"selector": "#view_table"},
        })
    return require(_dedupe(items), source)


KEIT_BASE = "https://srome.keit.re.kr/srome/biz/perform/opnnPrpsl/"
# KEIT 산업기술 R&D 디지털 플랫폼(S-ROME) 게시판. 목록은 서버가 HTML로 그려 주고, 상세도 GET 주소로 바로 열린다.
KEIT_BOARDS = {
    # 과제공고: 기본 목록(접수상태 '전체')이 번호(등록 순) 내림차순
    "anncm": {"list": "retrieveTaskAnncmListView.do", "prgmId": "XPG201040000", "query": {},
              "view": "retrieveTaskAnncmInfoView.do", "keys": ("ancmId", "bsnsYy"), "date": "등록일"},
    # 수요조사: 목록 기본값이 '접수중'만 보여 주므로 rcveSe=01(최신순)로 전체를 받는다
    "dmnd": {"list": "retrieveDmndSrvyLstView.do", "prgmId": "XPG201010000", "query": {"rcveSe": "01"},
             "view": "retrieveRndPlnnDtlView.do", "keys": ("sbjtPlnnAncmId",), "date": "공고일"},
}


def keit_srome(source, opts):
    """KEIT S-ROME 과제공고·수요조사. 제목 링크가 f_detail('I25217', '2026') 같은 스크립트 호출이라
    그 값으로 상세 주소(GET)를 만든다. 첨부는 내려받기 전에 '자료 활용 안내' 동의 양식을 거쳐야 해서 읽지 않는다."""
    b = KEIT_BOARDS[source["params"]["board"]]
    items = []
    for page in range(1, pages(source, opts.get("pages", 2)) + 1):
        s = soup_of(fetch(KEIT_BASE + b["list"], params={"prgmId": b["prgmId"], **b["query"], "pageIndex": page}))
        for box in s.select("div.table_list div.table_box"):
            a = box.select_one("p.subject a")
            if a is None:
                continue
            args = js_args(a.get("data-onclick") or a.get("onclick") or a.get("data-href"))
            if not args or not args[0]:
                continue
            info = {}
            for row in box.select("div.info p"):
                lab, val = row.select_one("span.label"), row.select_one("span.value")
                if lab is not None and val is not None:
                    info[clean(lab)] = clean(val)
            badges = [clean(x) for x in box.select("p.banner span.badge")]
            query = urlencode({"prgmId": b["prgmId"], **dict(zip(b["keys"], args))})
            items.append({
                "nid": args[0],
                "title": clean(a.select_one("span.title") or a),
                "url": f"{KEIT_BASE}{b['view']}?{query}",
                "date": norm_date(info.get(b["date"])),
                "period": info.get("접수기간") or None,
                "state": next((x for x in badges if x.startswith("접수")), None),
                # IRIS 공고 중에는 상세에 본문 없이 'IRIS 온라인 접수' 바로가기만 있는 것이 있어, 그때만 이 문구를 요약으로 쓴다
                "detail": {"embedded": True,
                           "fallback": "IRIS 공고 — 온라인 접수는 IRIS" if "IRIS 공고" in badges else None},
            })
    return require(_dedupe(items), source)


_DATA_GO_KR_ERR = {
    "SERVICE_KEY_IS_NOT_REGISTERED_ERROR": "이 API에 등록되지 않은 인증키 — 활용신청 직후에는 1~2시간(길면 하루) 걸릴 수 있습니다. "
                                           "그래도 계속되면 공공데이터포털 마이페이지에서 '조달청_나라장터 입찰공고정보서비스' 활용신청이 승인됐는지, 키를 정확히 넣었는지 확인하세요",
    "SERVICE_KEY_IS_NULL": "인증키가 비어 있음 — GitHub Secrets 값을 확인하세요",
    "SERVICE_ACCESS_DENIED_ERROR": "이 API에 대한 활용신청(승인)이 없음 — 공공데이터포털에서 해당 API를 활용신청하세요",
    "LIMITED_NUMBER_OF_SERVICE_REQUESTS_EXCEEDS_ERROR": "하루 호출 한도 초과",
    "DEADLINE_HAS_EXPIRED_ERROR": "활용 기간 만료 — 공공데이터포털에서 연장 신청",
    "UNREGISTERED_IP_ERROR": "등록되지 않은 IP — 활용신청의 IP 제한을 해제하세요",
    "NO_OPENAPI_SERVICE_ERROR": "API 주소가 없거나 폐기됨 — collector/parsers.py의 주소를 새 버전으로 바꿔야 합니다",
}


def _api_fetch(name: str, url: str, params: dict):
    """공공 API 호출. 인증 문제(401/403 등)를 '해외 차단'으로 오인하지 않게, 응답에 담긴 오류 코드로 설명한다."""
    r = fetch(url, params=params, ok_status=(200, 400, 401, 403), retries=1)
    if r.status != 200:
        raise ApiError(_api_error_text(name, r.text, f"HTTP {r.status}"))
    return r


def _api_error_text(name: str, text: str, status: str = "") -> str:
    for code, why in _DATA_GO_KR_ERR.items():
        if code in text:
            return f"{name} 오류 {code}{f' ({status})' if status else ''}: {why}"
    if status:
        return f"{name} 인증 오류({status}) — 인증키가 맞는지, 활용신청이 승인됐는지 확인하세요: " + clean(re.sub(r"<[^>]+>", " ", text))[:120]
    return f"{name} 응답이 JSON이 아님: " + clean(re.sub(r"<[^>]+>", " ", text))[:160]


def bizinfo(source, opts):
    """기업마당 지원사업정보 API. https://www.bizinfo.go.kr/web/lay1/program/S1T175C174/apiDetail.do"""
    p = source["params"]
    key = os.environ.get(p.get("keyEnv", "BIZINFO_API_KEY"), "").strip()
    if not key:
        raise NeedsKey(f"인증키 미등록 — GitHub Secrets에 {p.get('keyEnv')}를 등록하면 수집됩니다")
    items = []
    count = int(p.get("count", 100))
    for tag in p.get("hashtags") or [""]:
        # 엑셀 명세: crtfcKey, dataType=json, pageIndex, pageUnit, hashtags(지역). searchCnt도 함께 보냄(문서 판본마다 이름이 다름)
        params = {"crtfcKey": key, "dataType": "json", "pageIndex": 1, "pageUnit": count, "searchCnt": count}
        if tag:
            params["hashtags"] = tag
        r = _api_fetch("기업마당", "https://www.bizinfo.go.kr/uss/rss/bizinfoApi.do", params)
        try:
            j = r.json()
        except ValueError:
            raise ApiError(_api_error_text("기업마당", r.text)) from None
        if isinstance(j, list):
            j = {"jsonArray": j}
        rows = j.get("jsonArray") or j.get("items") or []
        if isinstance(rows, dict):
            rows = rows.get("item") or []
        if not rows and j.get("reqErr"):
            raise ApiError("기업마당 오류: " + clean(j.get("reqErr")))
        got = len(rows)
        for d in rows[:2]:  # 응답 형태 확인용 (공개 정보만)
            print("    · 예:", clean(d.get("pblancNm"))[:40], "| 해시태그:", str(d.get("hashtags"))[:160])
        if tag and rows and any("hashtags" in d for d in rows):
            # 서버가 hashtags 조건을 무시하고 전국 공고를 줄 때가 있어, 각 공고의 해시태그로 한 번 더 거른다
            rows = [d for d in rows if tag in str(d.get("hashtags") or "")]
        dates = sorted(norm_date(d.get("creatPnttm")) or "" for d in rows)
        print(f"  · 기업마당 {('#' + tag) if tag else '전체'}: 받은 {got}건 → 해당 {len(rows)}건"
              + (f" (등록일 {dates[0]} ~ {dates[-1]})" if dates else ""))
        for d in rows:
            link = d.get("pblancUrl") or ""
            if link and link.startswith("/"):
                link = "https://www.bizinfo.go.kr" + link
            items.append({
                "nid": str(d.get("pblancId") or link or d.get("pblancNm")),
                "title": clean(d.get("pblancNm")),
                "url": link or source["url"],
                "date": norm_date(d.get("creatPnttm")),
                "period": clean(d.get("reqstBeginEndDe")) or None,
                "dept": " · ".join(x for x in [clean(d.get("jrsdInsttNm")), clean(d.get("excInsttNm"))] if x) or None,
                "summary": clean(re.sub(r"<[^>]+>", " ", d.get("bsnsSumryCn") or ""))[:400] or None,
                "body": clean(re.sub(r"<[^>]+>", " ", d.get("bsnsSumryCn") or ""))[:6000] or None,
            })
    # 해시태그로 거른 뒤 0건일 수 있음(울산 공고가 없는 날) → require를 쓰지 않음
    return _dedupe(items)


G2B_ENDPOINT = "https://apis.data.go.kr/1230000/ad/BidPublicInfoService02/getBidPblancListInfoServcPPSSrch02"


def _g2b_title_has(kw: str, title: str) -> bool:
    """나라장터 공고명 검색은 대소문자 무시·부분 일치라 'AI'로 REAIM, 'AX'로 InterMax도 걸린다.
    영문 키워드는 대소문자를 지키고 앞에 다른 영문자가 붙지 않은 경우만 인정한다 (AIDC·AI챗봇·Physical AI는 인정)."""
    if re.fullmatch(r"[A-Za-z]+", kw):
        return re.search(rf"(?<![A-Za-z]){re.escape(kw)}", title) is not None
    return kw in title


def g2b(source, opts):
    """조달청 나라장터 입찰공고정보서비스(공공데이터포털 15129394) — 용역 공고를 공고명 키워드로 검색."""
    p = source["params"]
    # 공공데이터포털은 인증키를 Encoding/Decoding 두 형태로 주는데, 어느 쪽을 넣어도 되도록 한 번 풀어서 쓴다
    key = unquote(os.environ.get(p.get("keyEnv", "DATA_GO_KR_SERVICE_KEY"), "").strip())
    if not key:
        raise NeedsKey(f"인증키 미등록 — GitHub Secrets에 {p.get('keyEnv')}를 등록하면 수집됩니다")
    now = datetime.now(KST)
    start = (now - timedelta(days=int(p.get("days", 3)))).strftime("%Y%m%d0000")
    end = now.strftime("%Y%m%d2359")
    items = []
    # 활용신청한 서비스의 주소여야 한다. 공공데이터포털 마이페이지 > 활용신청 상세의 End Point + 상세기능 이름
    # (예전 주소 BidPublicInfoService/…PPSSrch 는 같은 키로 부르면 SERVICE_KEY_IS_NOT_REGISTERED_ERROR)
    base = p.get("endpoint") or G2B_ENDPOINT
    # 엑셀 명세: 'AI·인공지능·NIA로 거르면' → 공고명 키워드 검색 + 공고기관(NIA 등) 검색
    queries = [("bidNtceNm", kw) for kw in (p.get("keywords") or ["인공지능"])]
    # NIA 입찰은 조달청이 대신 공고하고 NIA는 '수요기관'으로 들어가는 경우가 많아 공고기관·수요기관 둘 다 찾는다
    queries += [("ntceInsttNm", inst) for inst in (p.get("institutions") or [])]
    queries += [("dminsttNm", inst) for inst in (p.get("institutions") or [])]
    label = {"bidNtceNm": "", "ntceInsttNm": "공고기관 ", "dminsttNm": "수요기관 "}
    for field, kw in queries:
        params = {"serviceKey": key, "pageNo": 1, "numOfRows": 100, "inqryDiv": 1, "type": "json",
                  "inqryBgnDt": start, "inqryEndDt": end, field: kw}
        r = _api_fetch("나라장터", base, params)
        try:
            j = r.json()
        except ValueError:
            raise ApiError(_api_error_text("나라장터", r.text)) from None
        body = (j.get("response") or {}).get("body") or {}
        header = (j.get("response") or {}).get("header") or {}
        if header.get("resultCode") not in (None, "00", "0"):
            raise ApiError(f"나라장터 오류 {header.get('resultCode')}: {header.get('resultMsg')}")
        rows = body.get("items") or []
        if isinstance(rows, dict):
            rows = rows.get("item") or []
        if isinstance(rows, dict):
            rows = [rows]
        if field == "bidNtceNm":
            kept = [d for d in rows if _g2b_title_has(kw, clean(d.get("bidNtceNm")))]
        else:
            kept = rows
        drop = len(rows) - len(kept)
        print(f"  · 나라장터 {label[field]}'{kw}': {len(rows)}건 (전체 {body.get('totalCount', '?')}건, {start[:8]}~{end[:8]})"
              + (f" → 다른 단어의 일부로 걸린 {drop}건 제외" if drop else ""))
        for d in kept:
            no = f"{d.get('bidNtceNo', '')}-{d.get('bidNtceOrd', '')}"
            insts = list(dict.fromkeys(x for x in [clean(d.get("ntceInsttNm")), clean(d.get("dminsttNm"))] if x))
            items.append({
                "nid": no,
                "title": clean(d.get("bidNtceNm")),
                "url": d.get("bidNtceDtlUrl") or d.get("bidNtceUrl") or source["url"],
                "date": norm_date(d.get("bidNtceDt")),
                "period": (f"{clean(d.get('bidBeginDt'))} ~ {clean(d.get('bidClseDt'))}"
                           if d.get("bidClseDt") else None),
                "dept": " · ".join(insts) or None,
                "noticeNo": no,
                "summary": (f"추정가격 {d.get('presmptPrce')}원" if d.get("presmptPrce") else None),
            })
    # 0건일 수 있는 검색형 API라 require를 쓰지 않음
    return _dedupe(items)


PARSERS = {name: fn for name, fn in globals().items()
           if callable(fn) and name in {
               "nia_bbs", "rss", "mois_bbs", "klid_bbs", "motir_bbs", "pps_bbs", "ulsan_bbs", "nipa_bbs",
               "iris", "kicox_bbs", "kiat", "utp_ancmt", "utp_board", "uipa_bbs", "max_uipa", "keit_srome",
               "bizinfo", "g2b"}}


# ───────────────────────── 상세 본문 ─────────────────────────

def fetch_detail(item: dict) -> str | None:
    """상세 페이지 본문 텍스트(최대 6000자). 실패하면 None."""
    return fetch_detail_ex(item)[0]


_EMBEDDED = re.compile(r"getTextContent\(\s*'(.*?)'\s*\)", re.S)


def embedded_text(soup) -> str:
    """KEIT S-ROME 상세: 공고문안이 HTML이 아니라 <script> 안의 getTextContent('…') 문자열(이스케이프된 HTML)로 들어 있다.
    스크립트를 지우기 전에 꺼내 글자만 남긴다."""
    out = []
    for sc in soup.find_all("script"):
        for m in _EMBEDDED.finditer(sc.string or ""):
            inner = BeautifulSoup(htmllib.unescape(m.group(1)), "lxml")
            for t in inner(["head", "title", "style", "script", "link", "meta"]):
                t.decompose()
            out.append(clean(inner).replace(chr(0xFEFF), "").strip())
    return " ".join(x for x in out if x)


def fetch_detail_ex(item: dict, want_files: bool = False) -> tuple[str | None, str, list[str]]:
    """(본문, 첨부파일 글자, 읽은 첨부 종류). want_files면 상세 페이지의 HWP·HWPX·PDF 첨부도 읽는다."""
    det = item.get("detail") or {}
    if det.get("utp_seq"):
        r = fetch("https://www.utp.or.kr/proc/re_ancmt/list.php",
                  params={"task": "getItem", "seq": det["utp_seq"]},
                  headers={"X-Requested-With": "XMLHttpRequest"})
        try:
            j = r.json()
        except ValueError:
            j = None
        d = (j.get("data") if isinstance(j, dict) else None) or {}
        if not isinstance(d, dict):
            return None, "", []
        parts = [d.get("outline"), d.get("supported_target"), d.get("content")]
        return clean(re.sub(r"<[^>]+>", " ", " ".join(x for x in parts if x)))[:6000] or None, "", []
    sel = det.get("selector")
    if not sel and not det.get("embedded") and not (want_files and item.get("url", "").startswith("http")):
        return None, "", []
    r = fetch(item["url"], retries=1)
    s = soup_of(r)
    emb = embedded_text(s) if det.get("embedded") else ""
    for t in s(["script", "style", "noscript"]):
        t.decompose()
    ftext, kinds = "", []
    if want_files:
        from .attach import read_files
        ftext, kinds = read_files(s, r.url or item["url"])
    if not sel:
        return (emb or det.get("fallback") or "")[:6000] or None, ftext, kinds
    # 쉼표로 여러 개를 주면 '앞에 적은 것부터' 찾는다 (문서 순서가 아니라 우선순위)
    el = None
    for one in sel.split(","):
        el = s.select_one(one.strip())
        if el is not None:
            break
    if el is None:
        return None, ftext, kinds
    # label: 표 형식 상세(제목·작성일·첨부·내용 …)에서 해당 칸(th) 옆의 값(td)만 본문으로 쓴다
    if det.get("label"):
        th = next((x for x in el.find_all("th") if clean(x) == det["label"]), None)
        td = th.find_next_sibling("td") if th else None
        if td is None:
            return None, ftext, kinds
        el = td
    return clean(el)[:6000] or None, ftext, kinds
