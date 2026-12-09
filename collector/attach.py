"""상세 페이지의 첨부파일(HWP·HWPX·PDF)에서 글자를 뽑는다.

엑셀 '개발 유의사항': 산업부·KLID 등은 공고 본문이 HWP/HWPX 첨부인 경우가 많아,
'공공기관' 대상 여부는 첨부 텍스트를 추출해 판별해야 한다. 그래서 A 등급(공공기관 대상) 판정에만 쓰고 저장하지는 않는다.

- 파일 종류는 확장자가 아니라 파일 앞부분(매직 바이트)으로 판단한다 (다운로드 주소에 확장자가 없는 곳이 많음)
- 한 공고당 최대 2개, 파일당 15MB까지. 이미지·압축·엑셀 등은 읽지 않는다
"""
from __future__ import annotations

import io
import re
import struct
import zipfile
import zlib
from urllib.parse import urljoin

from .net import fetch

MAX_FILES = 2
MAX_BYTES = 15 * 1024 * 1024
MAX_CHARS = 30000

# 게시판마다 다른 다운로드 주소 모양 (href에 그대로 있는 경우)
_DOWNLOAD_HREF = re.compile(
    r"Download\.do|fileDown|FileDown|attach/down|fileidDownLoad|getFile|fileDownload|commonFileDownload", re.I)
_DOC_EXT = re.compile(r"\.(hwpx|hwp|pdf)(?![A-Za-z])", re.I)
_OTHER_EXT = re.compile(r"\.(png|jpe?g|gif|bmp|zip|7z|egg|alz|xlsx?|csv|pptx?|docx?|mp4|avi)(?![A-Za-z])", re.I)
_VIEWER = re.compile(r"바로보기|미리보기|viewer|본문 MD", re.I)
# 자바스크립트로 내려받는 게시판: (패턴, 주소 만들기)
_JS_DOWNLOADS = [
    # KISA: fnPostAttachDownload(401, '3815', 2, 'KO') → GET /post/fileDownload (99999999는 공공누리 표시 이미지)
    (re.compile(r"fnPostAttachDownload\(\s*(\d+)\s*,\s*'?(\d+)'?\s*,\s*(\d+)\s*,\s*'(\w+)'"),
     lambda m: None if m.group(1) == "99999999" else
     f"/post/fileDownload?menuSeq={m.group(1)}&postSeq={m.group(2)}&attachSeq={m.group(3)}&lang_type={m.group(4)}"),
    # 한국산업단지공단: fnFileDownload('148757', 'uuid') → /api/fnFile/commonFileDownload/148757/uuid
    (re.compile(r"fnFileDownload\(\s*'([^']+)'\s*,\s*'([^']+)'"),
     lambda m: f"/api/fnFile/commonFileDownload/{m.group(1)}/{m.group(2)}"),
]


def _text(el) -> str:
    return re.sub(r"\s+", " ", el.get_text(" ", strip=True)).strip()


def find_files(soup, base_url: str) -> list[tuple[str, str]]:
    """페이지에서 첨부파일 (이름, 주소) 목록. 공고문으로 보이는 것을 앞에 둔다."""
    out: list[tuple[str, str]] = []
    seen_url: set[str] = set()
    seen_stem: set[str] = set()
    for a in soup.find_all(["a", "button"]):
        name = _text(a)
        href = (a.get("href") or "").strip()
        onclick = a.get("onclick") or ""
        url = None
        if href and not href.lower().startswith(("javascript", "#")) and (_DOWNLOAD_HREF.search(href) or _DOC_EXT.search(href)):
            url = href
        else:
            for rx, make in _JS_DOWNLOADS:
                m = rx.search(onclick)
                if m:
                    url = make(m)
                    break
        if not url or _VIEWER.search(name) or _VIEWER.search(href) or _OTHER_EXT.search(name):
            continue
        full = urljoin(base_url, url)
        # 같은 공고문을 HWPX·PDF 두 형식으로 올린 경우 하나만
        stem = re.sub(r"\s*(-?다운로드|PDF 다운로드|\(.*?(KB|MB|Byte|byte).*?\)|\[.*?(KB|MB)\])\s*", "", name)
        stem = _DOC_EXT.sub("", stem).strip()
        if full in seen_url or (stem and len(stem) > 4 and stem in seen_stem):
            continue
        seen_url.add(full)
        if stem:
            seen_stem.add(stem)
        out.append((name, full))

    def score(x):
        n = x[0]
        return (0 if re.search(r"공고|안내|계획|모집|요강", n) else 1,
                1 if re.search(r"서식|양식|신청서|포스터|FAQ", n) else 0,
                0 if _DOC_EXT.search(n) else 1)
    out.sort(key=score)
    return out


# ───────────────────────── 글자 뽑기 ─────────────────────────

def _pdf_text(data: bytes) -> str:
    from pypdf import PdfReader
    r = PdfReader(io.BytesIO(data))
    parts = []
    for page in r.pages[:20]:
        try:
            parts.append(page.extract_text() or "")
        except Exception:  # noqa: BLE001 — 깨진 페이지는 건너뜀
            continue
        if sum(len(p) for p in parts) > MAX_CHARS:
            break
    return "\n".join(parts)


def _hwpx_text(data: bytes) -> str:
    z = zipfile.ZipFile(io.BytesIO(data))
    names = sorted((n for n in z.namelist() if re.match(r"Contents/section\d+\.xml$", n)),
                   key=lambda n: int(re.search(r"(\d+)", n.rsplit("/", 1)[1]).group(1)))
    if not names and "Preview/PrvText.txt" in z.namelist():
        return z.read("Preview/PrvText.txt").decode("utf-8", "ignore")
    parts = []
    for n in names:
        xml = z.read(n).decode("utf-8", "ignore")
        xml = re.sub(r"</hp:p>", "\n", xml)
        parts.append(re.sub(r"<[^>]+>", "", xml))
        if sum(len(p) for p in parts) > MAX_CHARS:
            break
    return "\n".join(parts)


# HWP 5.0 문단 글자(HWPTAG_PARA_TEXT=67) 안의 제어 문자: 1글자짜리와 8글자(16바이트)짜리
_HWP_CHAR_CTRL = {0, 10, 13, 24, 25, 26, 27, 28, 29, 30, 31}


def _hwp_para_text(rec: bytes) -> str:
    out = []
    i, n = 0, len(rec) // 2
    while i < n:
        c = struct.unpack_from("<H", rec, i * 2)[0]
        if c >= 32:
            out.append(chr(c))
            i += 1
        elif c in (10, 13):
            out.append("\n")
            i += 1
        elif c in _HWP_CHAR_CTRL:
            i += 1
        else:          # 인라인·확장 제어 문자: 8글자를 차지
            i += 8
    return "".join(out)


def _hwp_text(data: bytes) -> str:
    import olefile
    ole = olefile.OleFileIO(io.BytesIO(data))
    try:
        hdr = ole.openstream("FileHeader").read()
        flags = struct.unpack_from("<I", hdr, 36)[0]
        compressed, protected = bool(flags & 1), bool(flags & 0x6)   # 2=암호, 4=배포용
        sections = sorted((e for e in ole.listdir() if len(e) == 2 and e[0] == "BodyText"),
                          key=lambda e: int(re.sub(r"\D", "", e[1]) or 0))
        parts = []
        if not protected:
            for e in sections:
                raw = ole.openstream(e).read()
                if compressed:
                    raw = zlib.decompress(raw, -15)
                i = 0
                while i + 4 <= len(raw):
                    h = struct.unpack_from("<I", raw, i)[0]
                    tag, size = h & 0x3FF, (h >> 20) & 0xFFF
                    i += 4
                    if size == 0xFFF:
                        size = struct.unpack_from("<I", raw, i)[0]
                        i += 4
                    if tag == 67:
                        parts.append(_hwp_para_text(raw[i:i + size]))
                    i += size
                if sum(len(p) for p in parts) > MAX_CHARS:
                    break
        text = "\n".join(parts)
        # 배포용·암호 문서이거나 본문을 못 읽으면 미리보기 글자(첫 쪽 정도)라도 쓴다
        if len(text.strip()) < 50 and ole.exists("PrvText"):
            text = ole.openstream("PrvText").read().decode("utf-16-le", "ignore")
        return text
    finally:
        ole.close()


def extract_text(data: bytes) -> tuple[str, str]:
    """(종류, 글자). 모르는 형식이면 ('', '')."""
    if data[:4] == b"%PDF":
        return "pdf", _pdf_text(data)
    if data[:2] == b"PK":
        try:
            z = zipfile.ZipFile(io.BytesIO(data))
        except zipfile.BadZipFile:
            return "", ""
        if any(n.startswith("Contents/section") for n in z.namelist()):
            return "hwpx", _hwpx_text(data)
        return "", ""
    if data[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":
        return "hwp", _hwp_text(data)
    return "", ""


def read_files(soup, base_url: str, limit: int = MAX_FILES) -> tuple[str, list[str]]:
    """페이지의 첨부파일을 최대 limit개 내려받아 글자를 합친다. (글자, 읽은 파일 종류 목록)"""
    texts, kinds = [], []
    for name, url in find_files(soup, base_url):
        if len(kinds) >= limit:
            break
        try:
            r = fetch(url, retries=1, timeout=40, headers={"Referer": base_url})
        except Exception as e:  # noqa: BLE001 — 첨부를 못 받아도 공고 수집은 계속
            print(f"    · 첨부 받기 실패 {name[:40]}: {str(e)[:80]}")
            continue
        data = r.content
        if not data or len(data) > MAX_BYTES:
            continue
        try:
            kind, text = extract_text(data)
        except Exception as e:  # noqa: BLE001
            print(f"    · 첨부 읽기 실패 {name[:40]}: {type(e).__name__} {str(e)[:60]}")
            continue
        if kind and text.strip():
            kinds.append(kind)
            texts.append(re.sub(r"\s+", " ", text)[:MAX_CHARS])
    return " ".join(texts), kinds
