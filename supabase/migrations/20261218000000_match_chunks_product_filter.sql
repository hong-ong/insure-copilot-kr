-- 실험 ③ 상품 필터: match_chunks에 title_patterns(약관 제목 ILIKE 패턴 목록)를 선택 인자로 더한다.
-- 패턴이 없으면(null) 지금과 똑같이 전체 검색. 패턴이 있으면 약관(terms)만 제목으로 거르고 법령·사례·사내 문서는 그대로 둔다.
-- 인자 수가 다른 같은 이름 함수가 둘 있으면 PostgREST가 어느 것을 부를지 못 고르므로, 옛 함수를 지우고 새로 만든다.
-- 데이터는 바꾸지 않는다. 이 마이그레이션 전에는 PRODUCT_FILTER를 켜지 않는다 (코드는 패턴이 있을 때만 새 인자를 보냄).

drop function if exists public.match_chunks(extensions.vector, integer, boolean);

create or replace function public.match_chunks(
  query_embedding extensions.vector(768),
  match_count integer default 8,
  include_expired boolean default false,
  title_patterns text[] default null
)
returns table (
  id uuid,
  document_id uuid,
  chunk_key text,
  heading text,
  part text,
  page integer,
  text text,
  title text,
  doc_type text,
  version_label text,
  version_group_id uuid,
  effective_from date,
  effective_to date,
  doc_status text,
  similarity double precision
)
language sql stable security invoker set search_path = public, extensions as
$$
  select c.id, c.document_id, c.chunk_key, c.heading, c.part, c.page, c.text,
         d.title, d.doc_type, d.version_label, d.version_group_id, d.effective_from, d.effective_to, d.status,
         1 - (c.embedding <=> query_embedding) as similarity
  from public.chunks c
  join public.documents d on d.id = c.document_id
  where c.embedding is not null
    and (d.status = 'active' or (include_expired and d.status = 'expired'))
    and (title_patterns is null or d.doc_type <> 'terms' or d.title ilike any (title_patterns))
  order by c.embedding <=> query_embedding
  limit match_count
$$;

