// 공개 홈페이지 (로그인 전 소개). 로그인한 사용자는 미들웨어가 /chat 으로 보낸다.
// 서버에서 그려 HTML에 앱 이름·설명·개인정보처리방침 링크가 바로 담기게 한다 (구글 OAuth 브랜드 인증 요건).
import Link from "next/link";
import { BarChart3, BookOpenCheck, ShieldX } from "lucide-react";
import { Footer, Wordmark } from "@/components/Brand";
import { DemoButtons } from "@/components/DemoButtons";

const FEATURES = [
  {
    icon: BookOpenCheck,
    title: "약관·규정을 출처와 함께",
    desc: "실손의료비 약관(2025.07·2026.04 판)에서 가입 시점에 맞는 근거 조항을 찾아 답하고, 약관명·조항·판을 함께 보여 줍니다.",
  },
  {
    icon: ShieldX,
    title: "판단은 거절",
    desc: "“이 고객 보험금 받을 수 있나요?” 같은 지급 판단은 하지 않고, 관련 조문과 담당 부서를 안내합니다.",
  },
  {
    icon: BarChart3,
    title: "지표는 정의된 대로",
    desc: "보수교육 이수율·13회차 유지율 등 미리 정의한 지표로 계산하고, 역할에 따라 볼 수 있는 범위를 제한합니다.",
  },
];

export default function Home() {
  return (
    <div className="flex min-h-full flex-col">
      <main className="mx-auto w-full max-w-3xl flex-1 px-4 py-12">
        <Wordmark size="lg" href="/" />
        <h1 className="mt-6 text-2xl font-bold leading-snug sm:text-3xl">
          가온생명 AX — 약관·규정을 출처와 함께 답하는 사내 AI 어시스턴트
        </h1>
        <p className="mt-3 text-muted">
          보험사 AX팀이 설계사·상담원·본사 법무팀을 위해 만든 업무 도우미입니다. 가온생명은 AI 기획자 포트폴리오용
          가상 보험사이며, 모든 문서와 데이터는 공개 자료와 가상 데이터입니다.
        </p>
        <section className="mt-8 rounded-2xl border border-brand/30 bg-brand-soft/40 p-4">
          <p className="text-sm font-bold">로그인 없이 바로 체험하기</p>
          <p className="mb-3 mt-0.5 text-xs text-muted">역할을 고르면 그 역할의 화면과 권한으로 바로 들어갑니다.</p>
          <DemoButtons />
        </section>
        <p className="mt-4 text-sm text-muted">
          계속 쓰실 건가요?{" "}
          <Link href="/login" className="font-semibold text-action underline">
            로그인 · 가입
          </Link>
        </p>

        <Link
          href="/about/case-study"
          className="mt-6 block rounded-2xl border border-line p-4 hover:border-brand"
        >
          <p className="text-sm font-bold">케이스 스터디 읽기 →</p>
          <p className="mt-0.5 text-xs text-muted">
            문제 정의 → 지표 → 측정 → 개선 → 한계. 파싱·청킹·버전 라우팅 구조와 실패 사례 다섯 가지를 정리했습니다.
          </p>
        </Link>

        <ul className="mt-10 grid gap-3 sm:grid-cols-3">
          {FEATURES.map((f) => (
            <li key={f.title} className="rounded-2xl border border-line p-4">
              <f.icon className="h-5 w-5 text-brand" />
              <p className="mt-2 text-sm font-bold">{f.title}</p>
              <p className="mt-1 text-sm leading-relaxed text-muted">{f.desc}</p>
            </li>
          ))}
        </ul>

        <p className="mt-10 text-sm text-muted">
          Google·카카오 로그인 시 이메일·이름·프로필 사진만 받으며, 자세한 내용은{" "}
          <Link href="/about/privacy" className="text-action underline">
            개인정보처리방침
          </Link>
          과{" "}
          <Link href="/about/ai" className="text-action underline">
            AI 사용 고지
          </Link>
          에서 확인할 수 있습니다.
        </p>
      </main>
      <Footer />
    </div>
  );
}
