// 데모 체험 시작: 매번 새 익명 계정으로 들어가 앞 사람의 대화 기록·질문 횟수가 섞이지 않게 한다.
import { api } from "@/lib/api";
import { supabaseBrowser } from "@/lib/supabase/client";

export type DemoRole = "agent" | "legal" | "ax_admin";

export const DEMO_ROLES: { role: DemoRole; label: string; short: string; desc: string }[] = [
  { role: "agent", label: "설계사로 체험", short: "설계사", desc: "약관 검색·출처 확인, 판단 요구 거절, 내 실적 지표" },
  { role: "legal", label: "본사 법무팀으로 체험", short: "법무팀", desc: "판단 문의함, 개정 영향 분석, 신구대비표, 피드백 검토" },
  { role: "ax_admin", label: "AX 관리자로 체험", short: "AX 관리자", desc: "평가 대시보드, 비용·토큰·로그, 설계사별 지표" },
];

/** 새 익명 세션을 만들고 데모 역할을 붙인다. 이미 로그인돼 있던 세션(앞 심사자의 데모 포함)은 먼저 끝낸다. */
export async function startFreshDemo(role: DemoRole): Promise<void> {
  const supabase = supabaseBrowser();
  await supabase.auth.signOut();
  const { error } = await supabase.auth.signInAnonymously();
  if (error) throw new Error("데모 계정을 만들지 못했어요. 잠시 후 다시 시도해 주세요.");
  try {
    await api("/demo/start", { method: "POST", json: { role } });
  } catch (e) {
    await supabase.auth.signOut();
    throw e;
  }
}

/** 지금 데모 세션은 그대로 두고 역할만 바꾼다 (대화 기록·질문 횟수 유지). */
export async function switchDemoRole(role: DemoRole): Promise<void> {
  await api("/demo/start", { method: "POST", json: { role } });
}
