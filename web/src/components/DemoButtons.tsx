// 로그인 없이 클릭 한 번으로 데모에 들어가는 역할 버튼 3개 (홈·로그인 화면 공용).
"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { ArrowRight, Briefcase, Loader2, Scale, ShieldCheck } from "lucide-react";
import { DEMO_ROLES, startFreshDemo, type DemoRole } from "@/lib/demo";
import { supabaseBrowser } from "@/lib/supabase/client";

const ICONS = { agent: Briefcase, legal: Scale, ax_admin: ShieldCheck } as const;

export function DemoButtons({ layout = "grid" }: { layout?: "grid" | "list" }) {
  const router = useRouter();
  const [busy, setBusy] = useState<DemoRole | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [hasDemo, setHasDemo] = useState(false);

  useEffect(() => {
    // 같은 브라우저에 진행 중인 데모가 있으면 "이어서 하기"를 따로 보여 준다 (새로 시작하면 기록은 비워짐)
    supabaseBrowser()
      .auth.getUser()
      .then(({ data }) => setHasDemo(!!data.user?.is_anonymous));
  }, []);

  async function start(role: DemoRole) {
    setBusy(role);
    setError(null);
    try {
      await startFreshDemo(role);
      router.replace("/chat");
    } catch (e) {
      setError(e instanceof Error ? e.message : "데모를 시작하지 못했어요.");
      setBusy(null);
    }
  }

  return (
    <div>
      <div className={layout === "grid" ? "grid gap-2 sm:grid-cols-3" : "grid gap-2"}>
        {DEMO_ROLES.map((d) => {
          const Icon = ICONS[d.role];
          return (
            <button
              key={d.role}
              onClick={() => start(d.role)}
              disabled={!!busy}
              className="flex items-center gap-3 rounded-xl border border-line bg-bg px-3 py-2.5 text-left hover:border-brand hover:bg-brand-soft disabled:opacity-60"
            >
              <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-brand-soft text-brand">
                {busy === d.role ? <Loader2 className="h-4 w-4 animate-spin" /> : <Icon className="h-4 w-4" />}
              </span>
              <span className="min-w-0">
                <span className="block text-sm font-semibold">{d.label}</span>
                <span className="block text-xs text-muted">{d.desc}</span>
              </span>
            </button>
          );
        })}
      </div>
      <p className="mt-2 text-xs text-muted">
        버튼을 누르면 가입 없이 바로 시작돼요. 체험할 때마다 새 데모 계정이 만들어져 다른 사람의 대화 기록이 보이지 않고, 안에서 역할을 바꿀 수 있어요.
      </p>
      {hasDemo && (
        <Link href="/chat" className="mt-2 inline-flex items-center gap-1 text-xs font-semibold text-action">
          진행 중인 데모 이어서 하기 <ArrowRight className="h-3 w-3" />
        </Link>
      )}
      {error && <p className="mt-2 rounded-lg bg-danger-soft px-3 py-2 text-sm text-danger">{error}</p>}
    </div>
  );
}
