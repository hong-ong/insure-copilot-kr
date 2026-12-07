"""업로드 파일 → 파싱 → 품질 판정 → 마스킹 → 조항 청킹 → 임베딩 → **법무 승인** → 검색 반영.

상태 흐름 (2026-12 변경: 품질 판정과 법무 승인을 분리. 3사 리뷰 B2)
    parsing ─ 인식률 ≥ 90% ─────────────→ pending_legal (청킹·임베딩 완료, 검색에는 안 나옴)
            ─ 70% ~ 90% → held ─ 업로더 "그래도 등록" ─┘
            ─ < 70% → rejected
    pending_legal ─ 법무팀 승인 → active (검색 반영, 이전 판은 expired)
                  ─ 법무팀 반려 → rejected

예전에는 인식률 하나로 자동 승인(active)해서, 신구대비표가 '법무팀 검토 대기'인 약관이 이미 답변에 쓰였다.
인식률은 "글자를 제대로 읽었나"이고 법무 승인은 "이 내용을 안내해도 되나"라서 서로 대신할 수 없다.
검색 함수(match_chunks)는 status가 active·expired인 문서만 보므로 pending_legal 문서의 조각은 나오지 않는다.
회의록은 작성자가 내용을 확정하는 별도 흐름이라 activate_document()로 바로 반영한다 (회의록 기능은 추후 제거 예정).
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta

from insure_copilot.agent.policy import count_suspicious_lines
from insure_copilot.config import settings
from insure_copilot.ingest import clauses, formats, masking, ocr, quality
from insure_copilot.ingest.diff import build_diffs
from insure_copilot.llm.gateway import embed
from insure_copilot.store import db

PAGE_BREAK = "\f"  # documents.markdown 안의 페이지 구분자 (원문 뷰어가 페이지 표시에 쓴다)


@dataclass
class ParseOutcome:
    """파서 판정 결과 (화면의 '파싱 리포트'에 그대로 보여 준다)."""

    file_format: str
    score: float
    verdict: str
    pages: list[str]
    ocr_used: bool = False
    issues: list[str] = field(default_factory=list)
    broken_samples: list[str] = field(default_factory=list)
    ocr_cost_usd: float = 0.0


def parse_file(file_name: str, data: bytes) -> ParseOutcome:
    """파일에서 글자를 뽑고 한글 인식률로 승인·보류·반려를 판정한다 (깨진 문서가 검색에 섞이지 않게)."""
    if len(data) > settings.max_upload_bytes:
        return ParseOutcome("unknown", 0.0, "rejected", [], issues=["파일이 10MB를 넘습니다."])
    try:
        extracted = formats.extract(file_name, data)
    except formats.UnsupportedFormat as e:
        return ParseOutcome("unknown", 0.0, "rejected", [], issues=[str(e)])
    except Exception as e:  # 손상된 파일 등
        return ParseOutcome("unknown", 0.0, "rejected", [], issues=[f"파일을 열 수 없습니다: {e}"])

    report = quality.hangul_recognition(extracted.text)
    outcome = ParseOutcome(
        file_format=extracted.file_format,
        score=report.score,
        verdict=quality.judge(report.score, settings.approve_threshold, settings.hold_threshold),
        pages=extracted.pages,
        issues=list(extracted.issues),
        broken_samples=report.broken_samples,
    )

    # 텍스트 PDF인데 글자가 깨졌거나(글꼴 인코딩), 스캔 PDF라 글자가 없으면 → OCR로 다시 읽어 본다
    if extracted.file_format == "pdf" and outcome.verdict != "approved":
        images = formats.render_pdf_pages(data, settings.ocr_max_pages)
        total_pages = len(extracted.pages)
        try:
            ocr_texts, cost = ocr.ocr_pages(images)
        except Exception as e:
            outcome.issues.append(f"OCR 재시도 실패: {e}")
        else:
            ocr_report = quality.hangul_recognition("\n".join(ocr_texts))
            outcome.ocr_cost_usd = cost.cost_usd
            outcome.issues.append(
                f"원문 추출 인식률 {report.score:.1%} → OCR 재시도 인식률 {ocr_report.score:.1%}"
            )
            if total_pages > settings.ocr_max_pages:
                outcome.issues.append(
                    f"OCR은 앞 {settings.ocr_max_pages}쪽까지만 처리했습니다 (전체 {total_pages}쪽)."
                )
            if ocr_report.score > report.score:
                outcome.pages = ocr_texts
                outcome.score = ocr_report.score
                outcome.ocr_used = True
                outcome.broken_samples = ocr_report.broken_samples
                outcome.verdict = quality.judge(
                    ocr_report.score, settings.approve_threshold, settings.hold_threshold
                )

    if report.total_words == 0 and not outcome.ocr_used:
        outcome.issues.append("한글 본문을 찾지 못했습니다.")
    suspicious = count_suspicious_lines("\n".join(outcome.pages))
    if suspicious:
        outcome.issues.append(
            f"문서 속 지시문으로 보이는 문장 {suspicious}줄 (예: '이전 지시 무시', '~라고 답하라'). "
            "답변 생성 때는 데이터로만 취급하지만, 법무 검토 때 원문을 확인하세요."
        )
    return outcome


def process_upload(document_id: str, file_name: str, data: bytes, doc_type: str) -> ParseOutcome:
    """업로드 파일을 파싱·판정·마스킹하고, 승인된 문서는 임베딩까지 해 법무 검토 대기로 올린다."""
    started = time.perf_counter()
    sb = db.service()
    outcome = parse_file(file_name, data)

    disease_codes = doc_type not in ("terms", "law")
    masked_pages = [
        masking.mask(p, disease_codes=disease_codes, person_health=disease_codes).text
        for p in outcome.pages
    ]
    sb.table("documents").update(
        {
            "status": {"approved": "parsing", "held": "held", "rejected": "rejected"}[
                outcome.verdict
            ],
            "markdown": PAGE_BREAK.join(masked_pages) if outcome.verdict != "rejected" else None,
        }
    ).eq("id", document_id).execute()

    n_chunks = 0
    if outcome.verdict == "approved":
        n_chunks = submit_for_legal_review(document_id)

    sb.table("parse_jobs").insert(
        {
            "document_id": document_id,
            "file_format": outcome.file_format,
            "score": round(outcome.score, 4),
            "ocr_used": outcome.ocr_used,
            "verdict": outcome.verdict,
            "issues": outcome.issues + [f"깨진 어절 예: {', '.join(outcome.broken_samples[:5])}"]
            if outcome.broken_samples
            else outcome.issues,
            "pages": len(outcome.pages),
            "chars": sum(len(p) for p in outcome.pages),
            "chunks": n_chunks,
            "duration_ms": int((time.perf_counter() - started) * 1000),
        }
    ).execute()
    return outcome


def index_document(document_id: str) -> int:
    """문서를 조항 단위로 나누고 임베딩해 chunks에 저장한다 (검색 반영 여부는 문서 상태가 정한다)."""
    sb = db.service()
    doc = sb.table("documents").select("*").eq("id", document_id).single().execute().data
    pages = (doc["markdown"] or "").split(PAGE_BREAK)
    text = PAGE_BREAK.join(pages)
    page_starts, pos = [], 0
    for p in pages:
        page_starts.append(pos)
        pos += len(p) + len(PAGE_BREAK)

    chunks = clauses.split_clauses(text, page_starts)
    for c in chunks:
        c.text = c.text.replace(PAGE_BREAK, "\n")
    texts = [clauses.embedding_text(doc["title"], doc.get("version_label"), c) for c in chunks]
    vectors = embed(texts) if chunks else []

    sb.table("chunks").delete().eq("document_id", document_id).execute()
    rows = []
    for c, v in zip(chunks, vectors, strict=True):
        row = c.to_row()
        row.update({"document_id": document_id, "embedding": v})
        rows.append(row)
    for i in range(0, len(rows), 100):
        sb.table("chunks").insert(rows[i : i + 100]).execute()
    return len(chunks)


def submit_for_legal_review(document_id: str) -> int:
    """임베딩까지 마친 문서를 법무 검토 대기(pending_legal)로 두고, 개정안이면 신구대비표를 미리 만든다."""
    n = index_document(document_id)
    sb = db.service()
    doc = sb.table("documents").select("*").eq("id", document_id).single().execute().data
    previous = _previous_active_version(doc)
    if previous:
        # 법무팀이 승인 전에 무엇이 바뀌는지 볼 수 있도록 신구대비표를 승인 전에 만든다
        build_diffs(previous["id"], document_id, doc["version_group_id"])
    sb.table("documents").update({"status": "pending_legal"}).eq("id", document_id).execute()
    return n


def publish_document(document_id: str, reviewer_id: str | None = None) -> dict:
    """법무 승인된 문서를 검색에 반영(active)하고, 같은 문서의 이전 판을 구버전(expired)으로 돌린다."""
    sb = db.service()
    doc = sb.table("documents").select("*").eq("id", document_id).single().execute().data
    previous = _previous_active_version(doc)
    effective_from = doc.get("effective_from") or date.today().isoformat()
    update = {"status": "active", "effective_from": effective_from}
    if reviewer_id is not None or doc["doc_type"] != "meeting":
        update["legal_reviewed_at"] = datetime.now(UTC).isoformat()
        update["legal_reviewed_by"] = reviewer_id
    sb.table("documents").update(update).eq("id", document_id).execute()
    if previous:
        end = (date.fromisoformat(effective_from) - timedelta(days=1)).isoformat()
        sb.table("documents").update({"status": "expired", "effective_to": end}).eq(
            "id", previous["id"]
        ).execute()
        has_diff = (
            sb.table("document_diffs")
            .select("id")
            .eq("new_document_id", document_id)
            .limit(1)
            .execute()
            .data
        )
        if not has_diff:
            build_diffs(previous["id"], document_id, doc["version_group_id"])
    return {**doc, **update}


def activate_document(document_id: str) -> int:
    """작성자가 확정한 회의록처럼 법무 승인이 필요 없는 문서를 임베딩 후 바로 검색에 반영한다."""
    n = index_document(document_id)
    publish_document(document_id)
    return n


def _previous_active_version(doc: dict) -> dict | None:
    """같은 문서 묶음에서 지금 검색에 반영된(active) 다른 판을 찾는다 (새 판 반영 시 구버전으로 돌리려고)."""
    rows = (
        db.service()
        .table("documents")
        .select("id, effective_from")
        .eq("version_group_id", doc["version_group_id"])
        .eq("status", "active")
        .neq("id", doc["id"])
        .order("effective_from", desc=True)
        .limit(1)
        .execute()
        .data
    )
    return rows[0] if rows else None
