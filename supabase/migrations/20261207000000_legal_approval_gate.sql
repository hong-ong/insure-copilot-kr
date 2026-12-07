-- 법무 승인 전 문서 차단 (3사 리뷰 B2)
-- 품질 판정(한글 인식률)을 통과한 문서는 바로 active가 되지 않고 pending_legal(법무 검토 대기)에 머문다.
-- match_chunks는 status가 active·expired인 문서만 보므로 pending_legal 문서의 조각은 검색 결과에 나오지 않는다.
-- RLS(can_read_document)도 active·expired가 아닌 문서는 올린 사람과 본사(법무·AX)만 보게 되어 있어 그대로 둔다.
-- 기존 데이터는 바꾸지 않는다 (상태 값 하나를 허용 목록에 더할 뿐).

alter table public.documents drop constraint if exists documents_status_check;
alter table public.documents add constraint documents_status_check
  check (status in ('parsing', 'held', 'pending_legal', 'rejected', 'active', 'expired'));

comment on column public.documents.status is
  'parsing → (인식률 판정) → held/rejected/pending_legal → (법무 승인) → active → (새 판 반영) → expired';
