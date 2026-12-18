"""벡터 검색. 로그인 사용자의 토큰으로 match_chunks를 부르므로 권한 밖 문서는 애초에 나오지 않는다 (RLS)."""

from __future__ import annotations

import re
from dataclasses import dataclass

from supabase import Client

from insure_copilot.config import settings
from insure_copilot.llm.gateway import embed_query

# 사용자 화면에 출처(출처 칩·인용 번호·참고 조문)로 보여 줄 수 있는 문서 종류.
# 2026-12-07 재홍 결정: 표시 출처는 공개 원문만 (약관, 법령, 분쟁조정 사례).
# 영업 가이드·FAQ·준법 체크리스트 같은 사내 문서(internal)는
# 답을 만들 때 '참고'만 하고, 출처로는 절대 보여 주지 않는다. 회의록은 아래 EXCLUDED_DOC_TYPES로 아예 뺀다.
DISPLAY_SOURCE_TYPES = ("terms", "law", "case")

# 답변 근거(출처·참고)로 아예 쓰지 않는 문서 종류.
# 2026-12-18 재홍 결정: 회의록 기능 제거에 맞춰 회의록은 답변 참고에서도 뺀다.
# 데이터(meetings 테이블·문서·청크)는 지우지 않고 검색 결과에서만 거른다.
EXCLUDED_DOC_TYPES = ("meeting",)


@dataclass
class Hit:
    """검색된 청크 하나 + 출처 표시에 필요한 문서 정보."""

    id: str
    document_id: str
    chunk_key: str
    heading: str
    part: str
    page: int | None
    text: str
    title: str
    doc_type: str
    version_label: str | None
    version_group_id: str
    effective_from: str | None
    effective_to: str | None
    doc_status: str
    similarity: float

    @property
    def is_expired(self) -> bool:
        """이 검색 결과가 만료된(이전 판) 약관인지 알려, 답변에서 현행 약관과 구분하게 한다."""
        return self.doc_status == "expired"

    @property
    def is_displayable(self) -> bool:
        """이 근거를 사용자에게 출처로 보여 줄 수 있는지 본다 (공개 원문만 출처, 사내 문서는 참고용)."""
        return self.doc_type in DISPLAY_SOURCE_TYPES

    @property
    def label(self) -> str:
        """문서명·조항·약관 버전을 한 줄로 이어 붙여, 답변의 출처 표시에 쓴다."""
        parts = [self.title, self.heading]
        if self.version_label:
            parts.append(self.version_label)
        return " · ".join(p for p in parts if p)


# 실험 ③ 상품 계열 규칙: 질문에 보이는 단어 → 약관 제목 패턴(SQL ILIKE).
# 계열 단위(실손·암·종신·연금)까지만 거른다. 같은 계열 안의 판·세대(Ⅲ·2107·Ⅴ)는 가입 시점 규칙이 고르므로 여기서 자르지 않는다
# (예: G16 "2016년 실손 가입자 vs 2107 가입자"는 실손Ⅲ 2016과 Ⅲ_2107 둘 다 필요).
PRODUCT_LINES: dict[str, tuple[re.Pattern[str], str]] = {
    # 2107 = 4세대 실손(실손Ⅲ_2107) 상품 코드. 라우터도 날짜가 아닌 상품 코드로 본다(실험 ①)
    "실손": (re.compile(r"실손|실비|(?<!\d)2107(?!\d)"), "%실손%"),
    "암": (re.compile(r"암\s*보험|통합암|암보장|암\s*진단"), "%암%"),
    "종신": (re.compile(r"종신"), "%종신%"),
    "연금": (re.compile(r"연금"), "%연금%"),
}


def product_title_patterns(question: str) -> list[str] | None:
    """TODO(재홍): 무엇을 왜 하는가 한 문장"""
    # 상품을 모르면 None = 필터 없이 전체 검색(지금과 같은 동작). 여러 계열이 보이면 모두 남긴다(비교 질문)
    found = [pat for rx, pat in PRODUCT_LINES.values() if rx.search(question)]
    return found or None


def search(
    client: Client,
    query: str,
    k: int | None = None,
    include_expired: bool = False,
    title_patterns: list[str] | None = None,
) -> list[Hit]:
    """질문을 임베딩해 DB의 match_chunks로 가까운 조항 k개를 찾아, 사용자 권한 안에서 근거 후보를 가져온다."""
    vector = embed_query(query)
    want = k or settings.top_k
    # 중복 제거를 켜면 넉넉히 받아 온 뒤 같은 조항(상품·조항 키)의 다른 판을 빼고 want개로 자른다
    fetch = want * DEDUPE_OVERFETCH if settings.dedupe_clauses else want
    # 제외 문서(회의록)를 거른 뒤에도 want개가 남도록 더 받아 온다 (거른 뒤 순위는 그대로)
    fetch *= EXCLUDE_OVERFETCH
    rows = (
        client.rpc(
            "match_chunks",
            {
                "query_embedding": vector,
                "match_count": fetch,
                "include_expired": include_expired,
                # 약관(terms)만 제목으로 거르고 법령·사례·사내 문서는 그대로 둔다. 인자가 없으면 옛 함수와 같은 동작
                **({"title_patterns": title_patterns} if title_patterns else {}),
            },
        )
        .execute()
        .data
        or []
    )
    hits = [Hit(**{k_: r.get(k_) for k_ in Hit.__dataclass_fields__}) for r in rows]
    hits = [h for h in hits if h.doc_type not in EXCLUDED_DOC_TYPES]
    if settings.dedupe_clauses:
        hits = dedupe_clauses(hits)
    return hits[:want]


DEDUPE_OVERFETCH = 4
EXCLUDE_OVERFETCH = 2


def dedupe_clauses(hits: list[Hit]) -> list[Hit]:
    """TODO(재홍): 무엇을 왜 하는가 한 문장"""
    # 실측 2026-12-18 골든셋 v0: 판이 6개인 실손Ⅲ_2107에서 같은 조문 하나가 판마다 나와 상위 5개를 다 채움(G10·G16·G20).
    # 순위가 가장 높은 판 하나만 남긴다. 가입 시점에 맞는 판은 뒤 단계(versions_for_periods·previous_versions)가 조항 키로 다시 가져온다.
    seen: set[tuple[str, str]] = set()
    out = []
    for h in hits:
        key = (str(h.version_group_id), h.chunk_key)
        if key in seen:
            continue
        seen.add(key)
        out.append(h)
    return out


def rrf_merge(result_lists: list[list[Hit]]) -> list[Hit]:
    """여러 검색어의 결과를 RRF(순위 역수 합)로 합친다 (다조항 질문에서 조항마다 따로 찾은 결과를 한 목록으로)."""
    # RRF: 검색어마다 1/(60+순위)를 더한다. 여러 검색어에서 위에 나온 조각일수록 앞에 온다.
    scores: dict[str, float] = {}
    by_id: dict[str, Hit] = {}
    for hits in result_lists:
        for rank, h in enumerate(hits, 1):
            by_id.setdefault(h.id, h)
            scores[h.id] = scores.get(h.id, 0.0) + 1.0 / (60 + rank)
    return [by_id[i] for i in sorted(scores, key=lambda i: -scores[i])]


_DOC_FIELDS = (
    "id, title, version_label, version_group_id, effective_from, effective_to, status, doc_type"
)


def _chunk_hits(client: Client, docs: list[dict], keys: list[str]) -> list[Hit]:
    """문서 목록과 조항 키로 같은 조항의 본문을 가져와 Hit로 만든다 (판이 달라도 chunk_key는 같다)."""
    if not docs or not keys:
        return []
    by_id = {d["id"]: d for d in docs}
    rows = (
        client.table("chunks")
        .select("id, document_id, chunk_key, heading, part, page, text")
        .in_("document_id", list(by_id))
        .in_("chunk_key", keys)
        .execute()
        .data
        or []
    )
    out = []
    for r in rows:
        d = by_id[r["document_id"]]
        out.append(
            Hit(
                id=r["id"],
                document_id=r["document_id"],
                chunk_key=r["chunk_key"],
                heading=r["heading"],
                part=r["part"],
                page=r["page"],
                text=r["text"],
                title=d["title"],
                doc_type=d["doc_type"],
                version_label=d["version_label"],
                version_group_id=d["version_group_id"],
                effective_from=d["effective_from"],
                effective_to=d["effective_to"],
                doc_status=d["status"],
                similarity=0.0,
            )
        )
    return out


# 항 단위 조각의 키: "제6조-3", "특약1-제6조-3#2" → 조 키 "제6조" / "특약1-제6조"
_PARAGRAPH_KEY = re.compile(r"^(.*제\d+조(?:의\d+)?)-\d+")


def article_key(chunk_key: str) -> str | None:
    """항 단위 조각 키에서 조 키를 뽑는다 (항이 아닌 조각이면 None)."""
    m = _PARAGRAPH_KEY.match(chunk_key or "")
    return m.group(1) if m else None


def expand_articles(client: Client, hits: list[Hit], max_articles: int = 6) -> list[Hit]:
    """검색된 항과 같은 조의 다른 항을 붙인다 (제6조③만 찾고 비율이 적힌 제6조②를 놓치는 일을 막으려고)."""
    # 실측 2026-12-07: "도수치료 자기부담금 몇 %야?"에 제6조③(최소 금액)만 잡히고 ②(30%·50%)가 빠져
    # 약관 근거로는 비율을 말할 수 없었다. 조항은 항 단위로 잘려 있으니, 찾은 항의 '형제 항'을 함께 넘긴다.
    out: list[Hit] = []
    seen = {h.id for h in hits}
    done: set[tuple[str, str]] = set()
    for h in hits:
        out.append(h)
        base = article_key(h.chunk_key)
        if not base or (h.document_id, base) in done or len(done) >= max_articles:
            continue
        done.add((h.document_id, base))
        rows = (
            client.table("chunks")
            .select("id, chunk_key")
            .eq("document_id", h.document_id)
            .like("chunk_key", f"{base}-%")
            .execute()
            .data
            or []
        )
        keys = [
            r["chunk_key"]
            for r in rows
            if r["id"] not in seen and article_key(r["chunk_key"]) == base
        ]
        if not keys:
            continue
        doc = {
            "id": h.document_id,
            "title": h.title,
            "version_label": h.version_label,
            "version_group_id": h.version_group_id,
            "effective_from": h.effective_from,
            "effective_to": h.effective_to,
            "status": h.doc_status,
            "doc_type": h.doc_type,
        }
        siblings = sorted(_chunk_hits(client, [doc], keys), key=lambda x: _para_order(x.chunk_key))
        for sib in siblings:
            seen.add(sib.id)
            out.append(sib)
    return out


def _para_order(chunk_key: str) -> tuple[int, str]:
    """같은 조 안에서 항 번호 순서로 정렬하기 위한 키."""
    m = re.search(r"-(\d+)", chunk_key[len(article_key(chunk_key) or "") :])
    return (int(m.group(1)) if m else 0, chunk_key)


@dataclass
class PeriodVersions:
    """가입 시점(기간) 하나에 적용되는 약관 판과 그 판의 조항 근거, 등록된 판이 없는 구간."""

    label: str
    start: str
    end: str
    hits: list[Hit]
    version_labels: list[str]
    gap: tuple[str, str] | None  # 이 기간 가운데 적용 판이 등록되지 않은 구간 (없으면 None)
    registered: list[
        str
    ]  # 같은 문서 묶음에 등록된 판 전체 ("2025.07 판(2025-07-01~)") — 안내 문구용


def versions_for_periods(
    client: Client, hits: list[Hit], periods: list[tuple[str, str, str]]
) -> list[PeriodVersions]:
    """찾은 조항마다 가입 시점에 유효했던 판의 같은 조항을 가져온다 (다른 시점의 판으로 답하지 않으려고)."""
    # periods: (화면용 이름, 시작일, 종료일). 판의 적용기간이 그 기간과 겹치면 적용 판으로 본다.
    terms = [h for h in hits if h.is_displayable]
    group_ids = list({h.version_group_id for h in terms})
    keys = list(dict.fromkeys(h.chunk_key for h in terms))
    docs = []
    if group_ids:
        docs = (
            client.table("documents")
            .select(_DOC_FIELDS)
            .in_("version_group_id", group_ids)
            .in_("status", ["active", "expired"])
            .execute()
            .data
            or []
        )
    registered = [
        f"{d.get('version_label') or d['title']}({d.get('effective_from') or '?'}~{d.get('effective_to') or ''})"
        for d in sorted(docs, key=lambda d: d.get("effective_from") or "")
    ]
    out = []
    for label, start, end in periods:
        picked = [
            d
            for d in docs
            if (d.get("effective_from") or "0000-00-00") <= end
            and (not d.get("effective_to") or d["effective_to"] >= start)
        ]
        gap = None
        first = min((d.get("effective_from") or "0000-00-00" for d in picked), default=None)
        if first is None:
            gap = (start, end)
        elif first > start:
            gap = (start, _day_before(first))
        picked.sort(key=lambda d: d.get("effective_from") or "")
        out.append(
            PeriodVersions(
                label=label,
                start=start,
                end=end,
                hits=_chunk_hits(client, picked, keys),
                version_labels=[d.get("version_label") or d["title"] for d in picked],
                gap=gap,
                registered=registered,
            )
        )
    return out


def _day_before(iso: str) -> str:
    """YYYY-MM-DD 하루 전 날짜를 돌려준다 (등록 안 된 구간의 끝을 적으려고)."""
    from datetime import date, timedelta

    return (date.fromisoformat(iso[:10]) - timedelta(days=1)).isoformat()


def previous_versions(client: Client, hits: list[Hit]) -> list[Hit]:
    """검색된 현행 조항과 같은 조항의 이전 판 본문을 찾아, "개정 전 가입자는 구 약관 적용" 같은 안내를 답변에 넣게 한다."""
    # 검색된 조항에 '이전 판'이 있으면 같은 조항 키의 구버전 본문을 함께 가져온다.
    # → "2026.04 이전 가입자는 구 약관 적용" 같은 안내를 답변에 넣기 위해.
    active = [h for h in hits if not h.is_expired]
    if not active:
        return []
    group_ids = list({h.version_group_id for h in active})
    docs = (
        client.table("documents")
        .select(
            "id, title, version_label, version_group_id, effective_from, effective_to, status, doc_type"
        )
        .in_("version_group_id", group_ids)
        .eq("status", "expired")
        .execute()
        .data
        or []
    )
    if not docs:
        return []
    by_id = {d["id"]: d for d in docs}
    keys = list({h.chunk_key for h in active})
    rows = (
        client.table("chunks")
        .select("id, document_id, chunk_key, heading, part, page, text")
        .in_("document_id", list(by_id))
        .in_("chunk_key", keys)
        .execute()
        .data
        or []
    )
    out = []
    for r in rows:
        d = by_id[r["document_id"]]
        out.append(
            Hit(
                id=r["id"],
                document_id=r["document_id"],
                chunk_key=r["chunk_key"],
                heading=r["heading"],
                part=r["part"],
                page=r["page"],
                text=r["text"],
                title=d["title"],
                doc_type=d["doc_type"],
                version_label=d["version_label"],
                version_group_id=d["version_group_id"],
                effective_from=d["effective_from"],
                effective_to=d["effective_to"],
                doc_status="expired",
                similarity=0.0,
            )
        )
    return out
