"""파일 형식별로 텍스트를 뽑는다 (PDF·HWP·HWPX·DOCX·TXT/MD).

여기서는 "글자를 꺼내는 일"만 한다. 꺼낸 글자가 제대로인지(한글 인식률)는 quality.py,
깨졌을 때 이미지로 다시 읽는 일은 ocr.py가 맡는다.
"""

from __future__ import annotations

import io
import re
import struct
import zipfile
import zlib
from dataclasses import dataclass, field
from xml.etree import ElementTree


class UnsupportedFormat(ValueError):
    """지원하지 않는 형식이거나 열 수 없는 파일."""


@dataclass
class Extracted:
    """추출 결과. pages는 페이지(또는 구역)별 텍스트로, 출처의 페이지 번호에 쓴다."""

    file_format: str
    pages: list[str]
    issues: list[str] = field(default_factory=list)
    is_scanned_like: bool = False

    @property
    def text(self) -> str:
        """페이지별로 뽑은 텍스트를 하나로 이어, 청킹·품질 검사에 문서 전체 본문으로 넘긴다."""
        return "\n\n".join(self.pages)


EXT_FORMATS = {
    ".pdf": "pdf",
    ".hwp": "hwp",
    ".hwpx": "hwpx",
    ".docx": "docx",
    ".txt": "txt",
    ".md": "md",
}


def detect_format(file_name: str, data: bytes) -> str:
    """확장자보다 파일 앞부분(매직 넘버)을 먼저 보고 형식을 판별해, 확장자가 틀린 파일도 맞는 파서로 보낸다."""
    # 확장자보다 파일 앞부분(매직 넘버)을 먼저 믿는다. 확장자는 사용자가 바꿀 수 있다.
    if data[:5] == b"%PDF-":
        return "pdf"
    if data[:8] == bytes.fromhex("D0CF11E0A1B11AE1"):
        return "hwp"  # OLE 복합 문서 (HWP 5.x)
    if data[:2] == b"PK":
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            names = z.namelist()
        if any(n.startswith("Contents/section") for n in names):
            return "hwpx"
        if "word/document.xml" in names:
            return "docx"
    ext = "." + file_name.rsplit(".", 1)[-1].lower() if "." in file_name else ""
    fmt = EXT_FORMATS.get(ext)
    if fmt in ("txt", "md"):
        return fmt
    raise UnsupportedFormat(f"지원하지 않는 형식입니다: {file_name}")


def extract(file_name: str, data: bytes) -> Extracted:
    """파일 형식을 판별해 맞는 추출기로 보내, 어떤 형식이든 같은 Extracted 결과로 받게 한다."""
    fmt = detect_format(file_name, data)
    return {
        "pdf": _extract_pdf,
        "hwp": _extract_hwp,
        "hwpx": _extract_hwpx,
        "docx": _extract_docx,
        "txt": _extract_text,
        "md": _extract_text,
    }[fmt](data, fmt)


# ───────────────────────── PDF ─────────────────────────


def _extract_pdf(data: bytes, fmt: str) -> Extracted:
    """PDF에서 페이지별 텍스트를 뽑고 스캔 이미지 위주인지 표시해, OCR이 필요한 문서를 가려낸다."""
    import pymupdf

    with pymupdf.open(stream=data, filetype="pdf") as doc:
        if doc.needs_pass:
            raise UnsupportedFormat("암호가 걸린 PDF는 열 수 없습니다.")
        pages = [_page_text_with_spacing(page) for page in doc]
        image_pages = sum(
            1 for page in doc if page.get_images() and len(page.get_text().strip()) < 30
        )
    result = Extracted(file_format=fmt, pages=pages)
    if pages and image_pages / len(pages) > 0.5:
        result.is_scanned_like = True
        result.issues.append(f"스캔 이미지로 보이는 페이지 {image_pages}/{len(pages)}")
    return result


# 글자 사이 간격이 글자 크기의 이 비율보다 크면 띄어쓰기로 본다.
# 일부 PDF(교보생명 최근 약관 등)는 공백 문자 없이 글자 위치만으로 띄어쓰기를 표현해서,
# 기본 추출(get_text("text"))로는 "이특약의약관은…"처럼 붙어 나온다.
_SPACE_GAP_RATIO = 0.25


def _page_text_with_spacing(page) -> str:
    """글자 사이 실제 간격을 보고 띄어쓰기를 되살려, 띄어쓰기가 사라진 PDF 텍스트도 읽을 수 있게 한다."""
    lines = []
    for block in page.get_text("rawdict")["blocks"]:
        for line in block.get("lines", []):
            out, prev_x1 = [], None
            for span in line["spans"]:
                gap = span["size"] * _SPACE_GAP_RATIO
                for ch in span["chars"]:
                    c = ch["c"]
                    if c.isspace():
                        if out and out[-1] != " ":
                            out.append(" ")
                    else:
                        if (
                            prev_x1 is not None
                            and ch["bbox"][0] - prev_x1 > gap
                            and out
                            and out[-1] != " "
                        ):
                            out.append(" ")
                        out.append(c)
                    prev_x1 = ch["bbox"][2]
            lines.append("".join(out))
    return "\n".join(lines) + "\n"


def render_pdf_pages(data: bytes, max_pages: int, dpi: int = 150) -> list[bytes]:
    """PDF 앞쪽 페이지를 PNG 이미지로 그려, 글자가 깨진 문서를 비전 OCR에 넘길 수 있게 한다."""
    import pymupdf

    images = []
    with pymupdf.open(stream=data, filetype="pdf") as doc:
        for i, page in enumerate(doc):
            if i >= max_pages:
                break
            images.append(page.get_pixmap(dpi=dpi).tobytes("png"))
    return images


# ───────────────────────── HWP 5.x ─────────────────────────
# HWP 5.x = OLE 복합 문서. 본문은 BodyText/Section0, Section1 ... 스트림에 "레코드" 단위로 들어 있다.
# 레코드 헤더(4바이트) = tag(10비트) | level(10비트) | size(12비트). 문단 글자는 tag 67(HWPTAG_PARA_TEXT).

_HWPTAG_PARA_TEXT = 67
# 8글자(16바이트)를 차지하는 확장/인라인 컨트롤 문자
_HWP_WIDE_CONTROLS = {1, 2, 3, 4, 5, 6, 7, 8, 9, 11, 12, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23}


def _extract_hwp(data: bytes, fmt: str) -> Extracted:
    """HWP 5.x 파일의 본문 구역을 풀어 텍스트를 뽑고, 암호·배포용 문서는 읽을 수 없다고 알려 준다."""
    import olefile

    ole = olefile.OleFileIO(io.BytesIO(data))
    try:
        header = ole.openstream("FileHeader").read()
        flags = struct.unpack("<I", header[36:40])[0]
        compressed = bool(flags & 0x01)
        if flags & 0x02:
            raise UnsupportedFormat("암호가 걸린 HWP는 열 수 없습니다.")
        if flags & 0x04:
            raise UnsupportedFormat("배포용 HWP(복사 방지)는 열 수 없습니다.")
        sections = sorted(
            (e for e in ole.listdir() if len(e) == 2 and e[0] == "BodyText"),
            key=lambda e: int(re.sub(r"\D", "", e[1]) or 0),
        )
        pages = []
        for entry in sections:
            raw = ole.openstream(entry).read()
            if compressed:
                raw = zlib.decompress(raw, -15)
            pages.append(_hwp_section_text(raw))
    finally:
        ole.close()
    if not pages:
        raise UnsupportedFormat("HWP 본문을 찾지 못했습니다.")
    return Extracted(file_format=fmt, pages=pages)


def _hwp_section_text(raw: bytes) -> str:
    """HWP 본문 구역의 레코드를 차례로 읽어 문단 텍스트 레코드만 모아, 구역 하나의 글을 만든다."""
    out: list[str] = []
    pos = 0
    while pos + 4 <= len(raw):
        header = struct.unpack("<I", raw[pos : pos + 4])[0]
        tag, size = header & 0x3FF, (header >> 20) & 0xFFF
        pos += 4
        if size == 0xFFF:
            size = struct.unpack("<I", raw[pos : pos + 4])[0]
            pos += 4
        if tag == _HWPTAG_PARA_TEXT:
            out.append(_hwp_para_text(raw[pos : pos + size]))
        pos += size
    return "\n".join(line for line in out if line.strip())


def _hwp_para_text(body: bytes) -> str:
    """HWP 문단 레코드의 UTF-16 글자를 읽으면서 표·그림 같은 제어 문자는 건너뛰어, 순수 텍스트만 남긴다."""
    chars: list[str] = []
    i = 0
    while i + 1 < len(body):
        code = struct.unpack("<H", body[i : i + 2])[0]
        if code in _HWP_WIDE_CONTROLS:
            i += 16
            continue
        if code < 32:
            if code in (10, 13):
                chars.append("\n")
            elif code == 9:
                chars.append("\t")
            i += 2
            continue
        chars.append(chr(code))
        i += 2
    return "".join(chars).strip()


# ───────────────────────── HWPX / DOCX ─────────────────────────


def _extract_hwpx(data: bytes, fmt: str) -> Extracted:
    """HWPX(XML) 파일의 구역별 문단 글자를 모으고 표 안 중복 문단을 지워, 본문 텍스트를 뽑는다."""
    pages = []
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        names = sorted(
            (n for n in z.namelist() if re.match(r"Contents/section\d+\.xml$", n)),
            key=lambda n: int(re.sub(r"\D", "", n)),
        )
        for name in names:
            root = ElementTree.fromstring(z.read(name))
            paragraphs = []
            for p in root.iter():
                if p.tag.endswith("}p"):
                    text = "".join(t.text or "" for t in p.iter() if t.tag.endswith("}t"))
                    if text.strip():
                        paragraphs.append(text.strip())
            pages.append("\n".join(dict.fromkeys(paragraphs)))  # 표 안 문단 중복 제거
    return Extracted(file_format=fmt, pages=pages)


def _extract_docx(data: bytes, fmt: str) -> Extracted:
    """Word 문서의 문단과 표 행을 텍스트로 뽑아, 사내 문서도 같은 흐름으로 적재하게 한다."""
    import docx

    document = docx.Document(io.BytesIO(data))
    lines = [p.text for p in document.paragraphs if p.text.strip()]
    for table in document.tables:
        for row in table.rows:
            lines.append(" | ".join(cell.text.strip() for cell in row.cells))
    return Extracted(file_format=fmt, pages=["\n".join(lines)])


def _extract_text(data: bytes, fmt: str) -> Extracted:
    """텍스트 파일을 UTF-8, 안 되면 CP949로 읽고, 둘 다 안 되면 깨진 글자를 표시해 품질 이슈로 남긴다."""
    for encoding in ("utf-8-sig", "cp949"):
        try:
            return Extracted(file_format=fmt, pages=[data.decode(encoding)])
        except UnicodeDecodeError:
            continue
    return Extracted(
        file_format=fmt,
        pages=[data.decode("utf-8", errors="replace")],
        issues=["문자 인코딩을 알 수 없어 일부 글자가 깨졌습니다."],
    )
