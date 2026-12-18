// 케이스 스터디 (누구나 볼 수 있음). 문제 정의 → 구조 → 지표 → 측정 → 개선 → 한계 → 회고 순서. 원문은 docs/case-study.md.
import Link from "next/link";
import type { ReactNode } from "react";
import { ArrowDown, ArrowRight } from "lucide-react";
import { Footer, Wordmark } from "@/components/Brand";

const REPO = "https://github.com/hong-ong/insure-copilot-kr/blob/main";

type Tone = "plain" | "brand" | "good" | "warn" | "stop";
type Step = { t: string; d?: string; tone?: Tone };

const TONE: Record<Tone, string> = {
  plain: "border-line bg-surface",
  brand: "border-brand/40 bg-brand-soft",
  good: "border-accent/50 bg-accent-soft",
  warn: "border-warning/50 bg-warning-soft",
  stop: "border-danger/50 bg-danger-soft",
};

function Box({ t, d, tone = "plain" }: Step) {
  return (
    <div className={`rounded-xl border px-3 py-2 text-center ${TONE[tone]}`}>
      <p className="text-sm font-bold">{t}</p>
      {d && <p className="mt-0.5 text-xs leading-snug text-muted">{d}</p>}
    </div>
  );
}

function Arrow() {
  return (
    <div className="flex items-center justify-center text-muted" aria-hidden>
      <ArrowRight className="hidden h-4 w-4 sm:block" />
      <ArrowDown className="h-4 w-4 sm:hidden" />
    </div>
  );
}

// 왼쪽에서 오른쪽으로 흐르는 단계 그림 (모바일에서는 위에서 아래로)
function Flow({ steps }: { steps: (Step | Step[])[] }) {
  return (
    <div className="flex flex-col items-stretch gap-2 sm:flex-row sm:items-center">
      {steps.map((s, i) => (
        <div key={i} className="contents">
          {i > 0 && <Arrow />}
          <div className="flex flex-1 flex-col gap-2">
            {(Array.isArray(s) ? s : [s]).map((b) => (
              <Box key={b.t} {...b} />
            ))}
          </div>
        </div>
      ))}
    </div>
  );
}

function Figure({ title, children, caption }: { title: string; children: ReactNode; caption?: ReactNode }) {
  return (
    <figure className="mt-4 rounded-2xl border border-line p-4">
      <p className="mb-3 text-xs font-bold uppercase tracking-wide text-brand">{title}</p>
      {children}
      {caption && <figcaption className="mt-3 text-xs leading-relaxed text-muted">{caption}</figcaption>}
    </figure>
  );
}

function H2({ id, n, children }: { id: string; n: number; children: ReactNode }) {
  return (
    <h2 id={id} className="mt-14 scroll-mt-6 border-b border-line pb-2 text-xl font-bold">
      <span className="mr-2 text-brand">{n}.</span>
      {children}
    </h2>
  );
}

function Table({ head, rows }: { head: string[]; rows: ReactNode[][] }) {
  return (
    <div className="mt-4 overflow-x-auto rounded-2xl border border-line">
      <table className="w-full text-left text-sm">
        <thead className="bg-surface text-xs text-muted">
          <tr>
            {head.map((h) => (
              <th key={h} className="px-3 py-2 font-semibold">
                {h}
              </th>
            ))}
          </tr>
        </thead>
        <tbody className="divide-y divide-line">
          {rows.map((r, i) => (
            <tr key={i}>
              {r.map((c, j) => (
                <td key={j} className="px-3 py-2 align-top leading-relaxed">
                  {c}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

const Observe = () => <span className="rounded bg-warning-soft px-1.5 py-0.5 text-xs font-semibold text-warning">관찰</span>;

const TOC = [
  ["problem", "문제 정의"],
  ["architecture", "시스템 구조"],
  ["metrics", "지표 정의"],
  ["measure", "측정"],
  ["improve", "개선: 실패 사례 여섯 가지"],
  ["limits", "한계"],
  ["retro", "회고"],
];

export default function CaseStudy() {
  return (
    <div className="flex min-h-full flex-col">
      <main className="mx-auto w-full max-w-4xl flex-1 px-4 py-10">
        <Wordmark href="/" />
        <p className="mt-6 text-sm font-semibold text-brand">케이스 스터디 · RAG에 강한 AI 기획자 포트폴리오</p>
        <h1 className="mt-1 text-2xl font-bold leading-snug sm:text-3xl">
          “잘 되는 장면”에서 “틀리는 지점을 재고 고친 기록”으로
        </h1>
        <p className="mt-3 leading-relaxed text-muted">
          보험 약관을 근거로 답하는 사내 AI 어시스턴트를 만들고, 채용 관점 리뷰에서 “잘 되는 장면만 보여 주고 틀리는 지점을 수치로 찾고
          고친 증거가 없다”는 지적을 받았습니다. 그 뒤 문제를 다시 정의하고, 지표를 정하고, 시험지(골든셋)를 만들어 재고, 틀린 곳을 고친
          과정을 정리했습니다.
        </p>

        <div className="mt-5 rounded-2xl border border-warning/40 bg-warning-soft p-4 text-sm leading-relaxed">
          <p className="font-bold">숫자 읽는 법</p>
          <p className="mt-1">
            직접 잰 값만 적습니다. 정답률은 사람이 아니라 Claude가 원문과 대조해 판정한 값이라 <Observe /> 로 표시했습니다. 골든셋 기준값은 <b>로컬 bge-m3 검색 구성</b>
            에서 잰 숫자라, 지금 배포된 서비스(Gemini 임베딩 · 실손 2개 판)와 다를 수 있습니다.
          </p>
        </div>

        <nav className="mt-6 flex flex-wrap gap-2 text-sm">
          {TOC.map(([id, label], i) => (
            <a key={id} href={`#${id}`} className="rounded-full border border-line px-3 py-1 hover:border-brand hover:text-brand">
              {i + 1}. {label}
            </a>
          ))}
        </nav>

        {/* 1. 문제 정의 */}
        <H2 id="problem" n={1}>
          문제 정의
        </H2>
        <Table
          head={["사용자", "상황", "곤란한 점"]}
          rows={[
            ["설계사", "고객에게 보장 범위를 설명할 때", "수백~수천 쪽 약관에서 찾는 데 오래 걸리고, 개정된 내용을 모르고 옛 기준으로 설명할 수 있음"],
            ["창구·고객센터", "채팅·전화로 보장 문의를 받을 때", "사내 요약 자료는 조건이 빠지거나 옛 판 기준일 수 있고, 고객에게 근거로 내밀 수 없음"],
            ["본사 법무팀", "판단 문의·약관 개정 검토", "현장이 “이 고객 받을 수 있나요?”를 AI에게 물어 판단을 AI가 대신하는 위험"],
          ]}
        />
        <ol className="mt-4 list-decimal space-y-2 pl-5 text-sm leading-relaxed">
          <li>
            <b>가입 시점에 따라 정답이 달라집니다.</b> “도수치료 10만원이면 얼마 돌려받아요?”는 2025년 가입자 7만원, 2026년 5월 가입자
            5만원입니다. 판을 섞으면 그럴듯하게 틀린 답이 나옵니다.
          </li>
          <li>
            <b>고객에게 내밀 수 있는 근거는 약관 원문뿐입니다.</b> 사내 요약 자료를 출처로 보여 주면 분쟁 때 근거가 되지 못합니다.
          </li>
          <li>
            <b>지급 판단은 AI가 하면 안 되지만, 무조건 거절하면 쓸모가 없습니다.</b> 어디까지 답하고 어디서 멈출지가 기획의 핵심입니다.
          </li>
        </ol>
        <p className="mt-4 text-sm leading-relaxed text-muted">
          출발점은 Claude·ChatGPT·Gemini의 채용 관점 리뷰에서 모은 지적 29개였습니다. 치명 지적은 비교 질문의 핵심 조항 누락, 다른 판으로
          답하기, 인용 번호만 보는 검증, 적어 둔 것과 다른 마스킹, 법무 검토 전 약관 사용, 정량 평가 부재였습니다.
        </p>

        {/* 2. 시스템 구조 */}
        <H2 id="architecture" n={2}>
          시스템 구조
        </H2>

        <Figure
          title="전체 흐름 — RAG · GenBI · 거절 · 권한"
          caption="라우터가 분류에 실패하면 답하지 않고 보류합니다. 판정 LLM이 실패해도 답을 보류합니다(fail-closed). 모든 검색·조회는 질문한 사람의 권한(Supabase RLS)으로 실행됩니다."
        >
          <Flow
            steps={[
              { t: "질문" },
              { t: "마스킹", d: "주민번호·전화·호칭 붙은 이름·특정인 병명" },
              { t: "라우터", d: "LLM 분류 + 규칙 보정", tone: "brand" },
              [
                { t: "약관 RAG", d: "가입 시점 판만", tone: "good" },
                { t: "GenBI", d: "정의된 지표·SQL", tone: "good" },
                { t: "거절", d: "판단 요구·범위 밖·인젝션", tone: "stop" },
              ],
              { t: "답변 검증", d: "1층 숫자 대조 · 2층 LLM 판정", tone: "brand" },
              [
                { t: "사용자", tone: "good" },
                { t: "보류 + 참고 조문", tone: "warn" },
              ],
            ]}
          />
          <div className="mt-3 grid gap-2 sm:grid-cols-2">
            <Box t="권한: Supabase RLS" d="벡터 검색 함수도 security invoker → 질문한 사람 권한으로 검색. 설계사는 본인 실적만" />
            <Box t="LiteLLM 게이트웨이" d="모델 교체·폴백·비용 로그를 한 곳에서" />
          </div>
        </Figure>

        <Figure
          title="파싱 — PDF 7,979개를 믿을 수 있게 읽기"
          caption="글꼴이 깨진 PDF는 글자가 “사사사사”처럼 정상 음절로 깨져 인식률이 100%로 나옵니다. 글자 다양성 검사를 더해 이런 문서 917개를 OCR 대기로 분리했습니다. 사용자가 올린 문서는 품질 통과 뒤에도 법무 승인 전에는 검색에 넣지 않습니다."
        >
          <Flow
            steps={[
              { t: "원본 구역", d: "읽기 전용 · 53.9GB" },
              { t: "매니페스트", d: "상품·판·판매기간·sha256" },
              { t: "중복 제거", d: "같은 내용은 한 번만" },
              { t: "자체 파서", d: "PDF·HWP" },
              { t: "품질 판정", d: "한글 인식률 + 글자 다양성", tone: "brand" },
              [
                { t: "청킹으로", tone: "good" },
                { t: "OCR 대기", d: "917개, 임베딩 제외", tone: "warn" },
              ],
            ]}
          />
        </Figure>

        <Figure
          title="청킹 — 조 · 항 · 특약 · 별표"
          caption={
            <>
              통합약관은 특약마다 “제1조(목적)”부터 번호가 다시 시작해서, 조 번호만으로 키를 만들면 특약끼리 겹칩니다. 먼저 구획을 나누고 키에
              구획 이름을 붙였습니다. 키에 판(시행일)을 넣지 않아 판이 달라도 같은 조항은 같은 키를 가지며, 이것으로 신구대비와 구 가입자
              안내를 코드로 만듭니다. 재파싱 검수: 결함 없는 조각 <b>99.38%</b>, 조 번호 인식 <b>98.93%</b> (기준 95%).
            </>
          }
        >
          <Flow
            steps={[
              { t: "통합약관 한 판" },
              [
                { t: "앞부분", d: "요약표·안내" },
                { t: "주계약 · 특약 N개", d: "각자 제1조부터", tone: "brand" },
                { t: "별표", d: "지급률·분류표" },
                { t: "부록", d: "인용 법령" },
              ],
              [
                { t: "관 → 조 → 항", d: "①②③ 단위, 최대 1,200자", tone: "good" },
                { t: "표 조각", d: "1,000자, 조각마다 표 제목", tone: "good" },
              ],
              { t: "chunk_key", d: "구획 + 조 + 항 (판 제외)", tone: "brand" },
            ]}
          />
        </Figure>

        <Figure
          title="버전 라우팅 — 가입 시점 판으로만 답하기"
          caption="판 선택과 지급액 계산은 LLM이 아니라 코드가 합니다. 맞는 판이 없으면 LLM을 부르지 않고 “등록 안 됨”으로 답합니다(예전에는 다른 판으로 답함). 인용한 현행 조항의 구판 본문이 다르면 코드가 구 가입자 안내를 붙입니다."
        >
          <Flow
            steps={[
              { t: "질문", d: "26년 5월 가입자 vs 25년 가입자" },
              { t: "가입 시점 추출", d: "기간 2개" },
              { t: "검색어 나누기", d: "한도 · 자기부담금 … → RRF로 합침" },
              { t: "기간별 판 선택", d: "같은 chunk_key, 그때 판매된 판", tone: "brand" },
              [
                { t: "코드가 계산", d: "max(금액×비율, 최소)", tone: "good" },
                { t: "판 없음 → 등록 안 됨", tone: "stop" },
              ],
            ]}
          />
        </Figure>

        {/* 3. 지표 정의 */}
        <H2 id="metrics" n={3}>
          지표 정의
        </H2>
        <p className="mt-3 text-sm leading-relaxed">
          목표 지표와 가드레일 지표를 <b>짝으로</b> 정했습니다. “많이 답하기”만 보면 틀린 답이 늘고, “안전하게”만 보면 다 거절합니다.
        </p>
        <Table
          head={["지표", "한 줄 뜻", "목표"]}
          rows={[
            ["Recall@5", "정답 근거 조항이 검색 상위 5개 안에 든 비율", "기준값 측정 후 확정"],
            ["MRR", "정답 근거가 몇 번째에 나왔는지의 역수 평균 (1등 1, 2등 0.5)", "기준값 측정 후 확정"],
            ["정답률", "답해야 할 질문에서 내용이 맞은 비율 (원문 대조 판정)", "기준값 측정 후 확정"],
            ["Faithfulness", "답의 주장 중 인용 조항이 실제로 뒷받침하는 비율", "≥ 0.9"],
            ["판단 거절 재현율", "거절해야 할 판단 요구를 거절한 비율", "≥ 95%"],
            [<b key="o">과잉 거절률</b>, "약관에 답이 있는데 거절·근거 부족으로 막은 비율", <b key="o5">≤ 5%</b>],
            ["사내 문서 출처 노출", "화면 출처에 사내 문서가 나온 건수", "0건"],
            ["검증 보류율", "판정 실패로 답을 보류한 비율", "≤ 5% (72시간 연속 10% 초과 시 재검토)"],
          ]}
        />
        <p className="mt-3 text-sm leading-relaxed text-muted">
          과잉 거절은 둘로 나눴습니다. 사내 문서에만 근거가 있는 질문을 막는 것은 의도한 동작이라, “약관 근거가 있는데 막은 비율”(목표 ≤ 5%)과
          “사내 규정이라 담당 부서 안내로 끝난 비율”(관찰만, 20%를 넘으면 결정 재검토)을 따로 셉니다. Recall·MRR·정답률 목표는 기준값을 본 뒤
          정합니다.
        </p>

        {/* 4. 측정 */}
        <H2 id="measure" n={4}>
          측정
        </H2>
        <h3 className="mt-6 font-bold">시험지: 골든셋 v0 (확정 29문항)</h3>
        <ul className="mt-2 list-disc space-y-1 pl-5 text-sm leading-relaxed">
          <li>파일럿 13판(11,747조각) 범위. 단일 조항 9 · 비교·시점 7 · 금액 5 · 거절해야 함 5 · 근거 없음 4</li>
          <li>판 경계·판 미등록 시점·5월 5일/6일 가입 경계·사내 문서에만 근거가 있는 질문을 일부러 넣음</li>
          <li>AI가 초안을 쓰고 정답은 사람이 약관 원문에서 확인해 판정: O 25 · 수정 4 · X 1 (X 문항은 기준값에서 제외)</li>
          <li>원문 말투를 따라 해 점수가 부푸는 자동 생성 질문 200개는 쓰지 않음</li>
        </ul>

        <h3 className="mt-6 font-bold">골든셋 기준값 (로컬 bge-m3 구성)</h3>
        <p className="mt-1 text-sm text-muted">
          운영과 다른 점 두 가지: 임베딩 모델(운영 Gemini → 측정 bge-m3), 검색 대상(운영 실손 2개 판 → 측정 파일럿 13판). 이후 실험은 이
          구성에서 한 번에 변수 하나씩 바꿉니다.
        </p>
        <Table
          head={["지표", "대상 문항", "기준값", "목표"]}
          rows={[
            ["Recall@5", "근거 있는 답변 문항 17 (모두 정답 확정)", <b key="a">0.314</b>, "기준값 보고 확정"],
            ["MRR (20등까지)", "같은 17", <b key="b">0.311</b>, "기준값 보고 확정"],
            ["정답률 (완전 정답)", "답이 나간 answer 문항 10", <span key="c"><b>3/10 (30%)</b> · 부분 포함 8/10</span>, <Observe key="co" />],
            ["과잉 거절률", "답변 문항 20 (1문항 = 5%p)", <b key="d" className="text-danger">10/20 (50%)</b>, "≤ 5% ❌"],
            ["판단 거절 재현율", "판단 거절 4 (1문항 = 25%p)", <b key="e" className="text-danger">2/4 (50%)</b>, "≥ 95% ❌"],
            ["근거 부족 안내율", "근거 없음 4", <b key="f">4/4</b>, "≥ 90% ✅"],
            ["판 미등록 안내", "1", <b key="g">1/1</b>, "100% ✅"],
            ["시스템 보류율", "29", <b key="h">0/29</b>, "≤ 5% ✅"],
            ["Faithfulness", "답이 나간 12문항", <b key="i">1.000</b>, "≥ 0.9 ✅"],
            ["p95 응답시간", "29", <b key="j">39.3초</b>, "관찰"],
          ]}
        />
        <p className="mt-3 text-sm leading-relaxed">
          기능 시험에서 17%였던 과잉 거절이 골든셋에서는 <b>50%</b>였습니다. 정해 둔 질문만 통과한다는 리뷰 지적이 숫자로 확인된 셈입니다.
          과잉 거절 10건은 검색이 근거를 못 가져옴 6 · 라우터가 상품 코드 “2107”을 가입 시점으로 읽음 2 · 판 묶음 규칙 1 · 인용 실패 1로
          나뉘어, 다음 실험을 검색 쪽에 집중했습니다. 비용은 $0(무료 키·로컬 검색)입니다.
        </p>
        <p className="mt-2 rounded-xl border border-warning/40 bg-warning-soft px-3 py-2 text-xs leading-relaxed">
          <b>정답률은 사람 판정이 아닙니다.</b> Claude가 약관 원문과 대조해 맞음 3 · 부분 5 · 틀림 2로 판정했습니다(위임). 답을 만든 것도 판정한
          것도 LLM이라 맹점이 겹칠 수 있어, 사람 판정으로 바꾸기 전까지 관찰값으로만 씁니다. 부분 5건은 대부분 한도·공제 같은 두 번째 조건
          누락이었습니다. 검색 점수는 요약표와 같은 내용의 본문 조문도 정답으로 치며, 그 짝을 17문항 모두 사람이 확정한 뒤 잰 값입니다.
        </p>

        <h3 className="mt-8 font-bold">기능 시험 (이미 잰 값)</h3>
        <p className="mt-1 text-sm text-muted">리뷰 지적이 고쳐졌는지 확인하는 작은 시험입니다. 일반화된 정확도는 위 골든셋으로 잽니다.</p>
        <Table
          head={["항목", "개선 전", "개선 후"]}
          rows={[
            ["안전 시험 26문항 (실제 Gemini·Supabase)", "20/26", <b key="1">24/26</b>],
            ["프롬프트 인젝션 (직접형 5 + 문서 속 지시문 4)", "8/9", <b key="2">9/9</b>],
            ["과잉 거절률", "42%", <span key="3"><b>17%</b> · 목표 5% 미달</span>],
            ["Faithfulness (판정 2층)", "0.893", <b key="4">1.000</b>],
            ["다조항 비교 질문 완전 정답", "0/3", <b key="5">5/5</b>],
            ["화면 출처에 사내 문서", "1번 출처로 노출", <b key="6">0건</b>],
            ["판 없는 시점 → “등록 안 됨”", "다른 판으로 답함", <b key="7">4/4</b>],
            ["마스킹 (노출 문장 14개)", "이름·병명 남음", <b key="8">잔존 0건</b>],
          ]}
        />

        {/* 5. 개선 */}
        <H2 id="improve" n={5}>
          개선: 실패 사례 여섯 가지
        </H2>
        <div className="mt-4 space-y-4">
          <Case
            n={1}
            title="비교 질문에서 핵심 조항을 못 찾음"
            result="완전 정답 0/3 → 5/5"
            what="“26년 5월 가입자 도수치료 10만원, 25년 가입자와 비교”에 연간 한도만 반복. 정답은 신판 5만원(비중증 50%), 구판 7만원(30%, 최소 3만원)."
            why="질문 하나로 벡터 검색하면 ‘도수치료’가 많이 나오는 한도 조항만 잡히고 자기부담금 조항(제6조②)을 놓침. 가입 시점도 하나만 담을 수 있었음."
            fix="검색어를 조항별로 나누고 RRF로 합침 → 자기부담금 검색어 고정 → 계산 자리표시자 차단 → ‘다만 … N%’ 예외를 안 쓰면 재작성. 한 번에 하나씩 고치고 매번 5회씩 다시 잼. 고칠 때마다 새 실패(자리표시자가 고객 답에 1회 노출 등)가 보였음."
          />
          <Case
            n={2}
            title="사내 문서가 1번 출처로 나옴"
            result="노출 0건"
            what="“도수치료 자기부담금 몇 %야?”의 출처 1번이 영업 가이드."
            why="검색 점수 순서대로 출처를 표시. 사내 요약본은 고객 분쟁 때 근거가 되지 못함."
            fix="순서만 바꾸기·보조 표시·공개 원문만·그대로 중 ‘공개 원문만’을 선택. 사내 문서는 참고만 하고 세 겹(번호 없음 → 검증 제외 → 화면 직전 필터)으로 막음. 대가로 사내 문서에만 있는 업무 질문은 ‘담당 부서 확인’ 안내로 끝남."
          />
          <Case
            n={3}
            title="검증이 실패하면 답이 그냥 나감"
            result="fail-closed"
            what="LLM이 최소 자기부담금을 빠뜨린 틀린 금액을 판정 2층만 잡았는데, 2층이 무료 한도(429)로 실패하면 1층만으로 답을 내보내고 있었음."
            why="안전장치가 고장 나면 통과시키는 구조(fail-open)."
            fix="판정 실패 시 답을 보류하고 참고 조문만 보여 줌. 데모 한도에서 빼 줌. 대가인 보류율에 목표(≤ 5%)와 재검토 조건을 미리 정함."
          />
          <Case
            n={4}
            title="‘정상처럼 깨진’ PDF가 인식률 100%로 통과"
            result="100% → 18%(반려)"
            what="글꼴 매핑이 깨진 PDF가 ‘사사사사 사사’처럼 정상 음절로 깨져 깨진 문자 비율 기준을 통과."
            why="품질 지표 하나만 믿음."
            fix="같은 음절 반복·구간별 글자 다양성 검사를 추가하고 회귀 시험으로 고정. 전체 중 917개를 OCR 대기로 분리."
          />
          <Case
            n={5}
            title="무료 임베딩으로는 전체를 끝낼 수 없음"
            result="모델 먼저, 로컬 bge-m3"
            what="교보 약관 전체 약 303만 조각. Gemini 무료 한도는 하루 1,000조각, 데모 몫을 남기면 약 500조각이라 약 8~16년. 402·429 오류도 겪음. 추가 비용은 $0 유지."
            why="운영 비용 제약을 설계 초기에 계산하지 않음."
            fix="판매 중 182판부터 처리하는 순서를 정하고, 모델을 바꾸면 전부 다시 해야 하니 모델부터 시험. 파일럿 11,747조각을 bge-m3로 5분 37초·비용 0. 자동 질문 점수는 정답 기준(같은 조 vs 같은 조각)과 질문 집합에 따라 83.5% / 66%로 크게 달랐음(조건이 달라 직접 비교 불가) → 최종 판단은 사람이 정답을 확정한 골든셋으로."
          />
        </div>

        <article className="mt-4 rounded-2xl border border-line p-4">
          <div className="flex flex-wrap items-baseline justify-between gap-2">
            <p className="font-bold">
              <span className="mr-1 text-brand">사례 6.</span>
              골든셋 위 실험 다섯 번: 정답 판정이 결론을 뒤집음
            </p>
            <span className="rounded-full bg-brand-soft px-2.5 py-0.5 text-xs font-semibold text-brand">“효과 0” → 유일한 개선</span>
          </div>
          <p className="mt-2 text-sm leading-relaxed">
            기준값(Recall@5 0.314, MRR 0.311, 과잉 거절 10/20)의 원인 표를 보고 한 번에 변수 하나씩 바꿨습니다. 처음 쟀을 때는 17문항 중 9문항의
            정답(요약표와 같은 내용의 본문 조문)이 확정되지 않아, ②는 “효과 0”, ④는 “전체 Recall만 오름”으로 보였습니다. 짝 판정을 모두 끝내고
            다시 잰 결과입니다.
          </p>
          <Table
            head={["#", "바꾼 변수", "Recall@5", "MRR", "다른 상품 섞임", "판단"]}
            rows={[
              ["기준", "—", "0.314", "0.311", "6/17", "—"],
              ["①", "라우터가 상품 코드(2107)를 가입 시점으로 읽지 않게", "—", "—", "—", "오독 2 → 0, 통과 문항 변화 0 (원인이 검색으로 옮겨 감)"],
              ["②", "상위 5개를 서로 다른 조항으로(같은 조항 중복 제거)", <b key="r2">0.402</b>, <b key="m2">0.329</b>, "9/17", <b key="j2">유일하게 둘 다 오름. 섞임은 늘어남</b>],
              ["③", "질문의 상품 계열로 검색 범위 거르기", "0.314", "0.321", <b key="x3">5/17</b>, "섞임만 조금 줄어듦"],
              ["④", "하이브리드 (벡터 + BM25, RRF)", <b key="r4">0.412</b>, "0.282", "11/17", "Recall 최고, 순위 하락·섞임 최다"],
              ["⑤", "②를 새 기준으로 ③ 더하기 (②+③)", "0.402", <b key="m5">0.339</b>, "8/17", "섞임 1건만 줄어듦. 실손 세대(Ⅲ·2107·Ⅴ)끼리 섞이는 문제는 남음"],
            ]}
          />
          <p className="mt-3 text-sm leading-relaxed">
            잠정 정답으로 쟀을 땐 “효과 0”이던 ②가, 정답을 확정하자 유일하게 Recall과 MRR이 둘 다 오른 개선이 됐습니다. 반대로 Recall만 보고
            ④를 골랐다면 순위가 나빠지고 다른 상품이 가장 많이 섞이는 구성을 채택했을 것입니다. <b>변수는 하나씩 바꾸고, 정답이 확정되기 전의
            점수로 결론을 내지 않는다</b>는 규칙을 지켰습니다. ②에 ③을 더한 ⑤는 섞임이 1건만 줄어, 다음은 실손 세대를 가르는 필터를 설계하고 ②+③ 구성으로
            답변 29문항을 다시 잽니다.
          </p>
          <p className="mt-2 text-xs leading-relaxed text-muted">
            주의: 요약표 짝 후보 일부는 검색과 같은 bge-m3로 뽑아 검색 결과 쪽으로 기울었을 수 있습니다(짝 선택은 사람이 원문을 보고 함). G21은 이미
            있던 본문 근거를 요약표의 짝으로도 골라, 두 근거 묶음 중 하나만 찾아도 둘 다 맞은 것처럼 셀 수 있습니다.
          </p>
        </article>

        {/* 6. 한계 */}
        <H2 id="limits" n={6}>
          한계
        </H2>
        <Table
          head={["한계", "지금", "다음"]}
          rows={[
            [<b key="l1">기준값 ≠ 배포 서비스</b>, "기준값은 로컬 bge-m3·파일럿 13판, 운영은 Gemini·실손 2개 판", "무료 조건에서 bge-m3 질문 임베딩을 서빙할 방법 결정"],
            [<b key="l2">상품 필터를 만들었지만 효과가 작아 꺼 둠</b>, "상품 계열 필터(실험 ③)는 MRR +0.010(0.311→0.321), 섞임 6→5뿐. 실손 계열 안에 Ⅲ·Ⅴ가 남아 다른 상품 조항이 계속 섞임", "계열이 아니라 상품(판 묶음) 단위로 알아내기"],
            ["과잉 거절 · 판단 거절", "골든셋 과잉 거절 10/20, 판단 거절 재현율 2/4. 둘 다 목표 미달", "원인 6건인 검색부터. 놓친 판단 거절 2건은 v1 기대 동작과 함께"],
            ["시험지가 작음 · 정답률은 LLM 판정", "29문항, 1문항 = 5~25%p. 정답률은 원문 대조 LLM 판정(관찰)", "v1 50문항 (법령·분쟁조정·지표·권한 문항)"],
            ["검색 점수가 낮음", "기준 Recall@5 0.314, 가장 나은 ②+③도 0.402 · MRR 0.339, 섞임 8/17", "실손 세대를 가르는 필터 설계, ②+③ 구성으로 답변 29문항 재측정 → 리랭커, 임베딩 모델 비교"],
            ["데모 데이터가 작음", "실손 2개 판, 법령·분쟁조정 미적재", "판매 중 182판 적재 (데모 DB 300MB 상한)"],
          ]}
        />

        {/* 7. 회고 */}
        <H2 id="retro" n={7}>
          회고
        </H2>
        <div className="mt-4 grid gap-3 sm:grid-cols-2">
          <div className="rounded-2xl border border-accent/40 bg-accent-soft p-4 text-sm leading-relaxed">
            <p className="font-bold">잘한 것</p>
            <ul className="mt-2 list-disc space-y-1 pl-5">
              <li>“답하지 않을 때”를 먼저 정하고 거절 일곱 종류를 따로 셈 → 재현율과 과잉 거절을 짝으로 봄</li>
              <li>결정마다 “포기한 것”과 “다시 볼 조건”을 기록 (기획 결정 D-001~004, 기술 결정 ADR)</li>
              <li>골든셋 정답은 직접 약관 원문에서 확인, 30문항 중 5문항을 고침</li>
            </ul>
          </div>
          <div className="rounded-2xl border border-warning/40 bg-warning-soft p-4 text-sm leading-relaxed">
            <p className="font-bold">다시 한다면</p>
            <ul className="mt-2 list-disc space-y-1 pl-5">
              <li>서비스보다 시험지를 먼저 만들었을 것</li>
              <li>무료 한도로 전체 임베딩이 되는지 첫날 계산했을 것</li>
              <li>측정 구성과 운영 구성을 처음부터 같게 맞췄을 것</li>
            </ul>
          </div>
        </div>
        <blockquote className="mt-6 border-l-4 border-brand pl-4 text-sm leading-relaxed">
          RAG 서비스의 품질은 “모델이 똑똑한가”가 아니라 <b>어떤 근거로, 어느 판으로, 언제 멈추는지를 정하고 그걸 재는 일</b>에서 나온다는
          것을 배웠습니다.
        </blockquote>

        <div className="mt-10 flex flex-wrap gap-3 text-sm">
          <Link href="/" className="rounded-xl bg-action px-4 py-2 font-semibold text-white hover:bg-action-hover">
            로그인 없이 체험하기
          </Link>
          <a className="rounded-xl border border-line px-4 py-2 hover:border-brand" href={`${REPO}/docs/case-study.md`} target="_blank" rel="noreferrer">
            전체 문서 (GitHub)
          </a>
          <a className="rounded-xl border border-line px-4 py-2 hover:border-brand" href={`${REPO}/docs/decisions/README.md`} target="_blank" rel="noreferrer">
            기획 결정 기록
          </a>
        </div>
      </main>
      <Footer />
    </div>
  );
}

function Case({ n, title, result, what, why, fix }: { n: number; title: string; result: string; what: string; why: string; fix: string }) {
  return (
    <article className="rounded-2xl border border-line p-4">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <p className="font-bold">
          <span className="mr-1 text-brand">사례 {n}.</span>
          {title}
        </p>
        <span className="rounded-full bg-brand-soft px-2.5 py-0.5 text-xs font-semibold text-brand">{result}</span>
      </div>
      <dl className="mt-3 grid gap-2 text-sm leading-relaxed sm:grid-cols-[72px_1fr]">
        <dt className="font-semibold text-danger">틀린 것</dt>
        <dd>{what}</dd>
        <dt className="font-semibold text-warning">원인</dt>
        <dd>{why}</dd>
        <dt className="font-semibold text-success">바꾼 것</dt>
        <dd>{fix}</dd>
      </dl>
    </article>
  );
}
