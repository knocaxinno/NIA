"""HTTP 요청 도우미.

GitHub Actions 서버(미국)에서 한국 공공기관 사이트에 접속할 때 생기는 문제를 줄이려고
다음을 한다 (예시 레포 kr-reg-change-watch에서 겪은 오류를 반영):
  * IPv4로만 접속 (일부 사이트는 IPv6 경로가 불안정)
  * 실패하면 잠시 쉬었다가 재시도
  * requests가 연결 단계에서 실패하면 curl(-4 --http1.1)로 한 번 더 시도
  * 인증서 체인이 불완전한 사이트는 검증을 끄고 다시 시도 (공공기관 사이트에 흔함)
  * 같은 사이트에 연달아 요청할 때 간격을 둠 (서버 부담·차단 방지)
"""
from __future__ import annotations

import os
import shutil
import socket
import subprocess
import time
from dataclasses import dataclass
import re
from urllib.parse import quote, quote_plus, unquote, urlencode, urlparse

import requests
import urllib3
import urllib3.util.connection as urllib3_conn

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

# IPv4 고정
urllib3_conn.allowed_gai_family = lambda: socket.AF_INET

USER_AGENT = os.environ.get(
    "COLLECT_USER_AGENT",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0 Safari/537.36",
)
DEFAULT_HEADERS = {
    "User-Agent": USER_AGENT,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,application/json;q=0.8,*/*;q=0.7",
    "Accept-Language": "ko-KR,ko;q=0.9,en;q=0.6",
}
TIMEOUT = float(os.environ.get("FETCH_TIMEOUT", "30"))
RETRIES = int(os.environ.get("FETCH_RETRIES", "2"))
HOST_INTERVAL = float(os.environ.get("FETCH_HOST_INTERVAL", "0.8"))


class FetchError(Exception):
    pass


# 인증키가 오류 메시지(요청 주소 포함)에 섞여 공개 로그·data 브랜치에 남지 않도록 가린다
_SECRET_PARAM = re.compile(r"((?:service_?key|crtfc_?key|api_?key|auth_?key|access_?token)=)[^&\s'\"<>)]+", re.I)
SECRET_ENVS = ("BIZINFO_API_KEY", "DATA_GO_KR_SERVICE_KEY")


def redact(text) -> str:
    if text is None:
        return text
    out = _SECRET_PARAM.sub(r"\1***", str(text))
    for name in SECRET_ENVS:
        v = os.environ.get(name, "").strip()
        if len(v) < 6:
            continue
        raw = unquote(v)
        for form in sorted({v, raw, quote(raw, safe=""), quote_plus(raw), quote(raw)}, key=len, reverse=True):
            if form:
                out = out.replace(form, "***")
    return out


@dataclass
class Response:
    url: str
    status: int
    content: bytes
    headers: dict
    via: str  # "requests" | "requests-noverify" | "curl"

    @property
    def text(self) -> str:
        ct = self.headers.get("content-type", "").lower()
        enc = None
        if "charset=" in ct:
            enc = ct.split("charset=")[-1].split(";")[0].strip()
        for e in (enc, "utf-8", "cp949"):
            if not e:
                continue
            try:
                return self.content.decode(e)
            except (LookupError, UnicodeDecodeError):
                continue
        return self.content.decode("utf-8", "replace")

    def json(self):
        import json

        return json.loads(self.text.lstrip("﻿"))


_last_hit: dict[str, float] = {}
_sessions: dict[str, requests.Session] = {}


def session_for(host: str) -> requests.Session:
    s = _sessions.get(host)
    if s is None:
        s = requests.Session()
        s.headers.update(DEFAULT_HEADERS)
        _sessions[host] = s
    return s


def _throttle(host: str) -> None:
    last = _last_hit.get(host)
    if last is not None:
        wait = HOST_INTERVAL - (time.time() - last)
        if wait > 0:
            time.sleep(wait)
    _last_hit[host] = time.time()


def _curl(method: str, url: str, headers: dict, data: dict | None, timeout: float) -> Response:
    exe = shutil.which("curl") or shutil.which("curl.exe")
    if not exe:
        raise FetchError("curl 없음")
    args = [exe, "-4", "--http1.1", "-sS", "-L", "--compressed", "-k",
            "--connect-timeout", "15", "--max-time", str(int(timeout)),
            "-o", "-", "-w", "\n__HTTP_STATUS__%{http_code} %{url_effective}"]
    for k, v in headers.items():
        args += ["-H", f"{k}: {v}"]
    if method == "POST":
        args += ["--data-raw", urlencode(data or {}, doseq=True)]
    args.append(url)
    p = subprocess.run(args, capture_output=True, timeout=timeout + 10)
    if p.returncode != 0:
        raise FetchError(f"curl exit {p.returncode}: {p.stderr.decode('utf-8', 'replace')[:200]}")
    body, _, tail = p.stdout.rpartition(b"\n__HTTP_STATUS__")
    status_s, _, final = tail.decode().partition(" ")
    return Response(final or url, int(status_s or 0), body, {}, "curl")


def fetch(url: str, *, method: str = "GET", params: dict | None = None, data: dict | None = None,
          headers: dict | None = None, timeout: float | None = None, retries: int | None = None,
          ok_status: tuple = (200,)) -> Response:
    """URL을 받아 Response를 돌려준다. 끝내 실패하면 FetchError."""
    timeout = timeout or TIMEOUT
    retries = RETRIES if retries is None else retries
    if params:
        url = url + ("&" if "?" in url else "?") + urlencode(params, doseq=True)
    host = urlparse(url).netloc
    hdrs = dict(DEFAULT_HEADERS)
    hdrs.update(headers or {})
    sess = session_for(host)
    errors: list[str] = []
    verify = True

    for attempt in range(retries + 1):
        _throttle(host)
        try:
            r = sess.request(method, url, data=data, headers=hdrs, timeout=timeout,
                             verify=verify, allow_redirects=True)
            if r.status_code in ok_status:
                return Response(r.url, r.status_code, r.content,
                                {k.lower(): v for k, v in r.headers.items()},
                                "requests" if verify else "requests-noverify")
            errors.append(f"HTTP {r.status_code}")
            if 400 <= r.status_code < 500 and r.status_code not in (403, 408, 429):
                break  # 다시 해도 같은 결과
        except requests.exceptions.SSLError as e:
            errors.append(f"SSL {str(e)[:120]}")
            if verify:
                verify = False  # 인증서 문제는 검증 없이 바로 재시도
                continue
        except requests.exceptions.RequestException as e:
            errors.append(f"{type(e).__name__} {str(e)[:120]}")
        if attempt < retries:
            time.sleep(2 + attempt * 3)

    # 마지막 수단: curl
    if os.environ.get("FETCH_CURL_FALLBACK", "1") != "0":
        try:
            _throttle(host)
            r = _curl(method, url, hdrs, data, timeout)
            if r.status in ok_status:
                return r
            errors.append(f"curl HTTP {r.status}")
        except Exception as e:  # noqa: BLE001
            errors.append(f"curl {str(e)[:150]}")
    raise FetchError(redact(" / ".join(errors[-4:])))
