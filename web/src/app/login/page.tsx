// 로그인 화면 = 간단 소개 + 데모 체험 3종(맨 위) + 켜진 간편로그인만 + 이메일 + 푸터.
"use client";

import { Suspense, useEffect, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { Loader2, Mail } from "lucide-react";
import { Footer, Wordmark } from "@/components/Brand";
import { supabaseBrowser } from "@/lib/supabase/client";
import { DemoButtons } from "@/components/DemoButtons";


function LoginInner() {
  const router = useRouter();
  const params = useSearchParams();
  const [mode, setMode] = useState<"login" | "signup">(params.get("mode") === "signup" ? "signup" : "login");
  const [showEmail, setShowEmail] = useState(params.get("mode") === "signup");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(params.get("error") ? "로그인에 실패했어요. 다시 시도해 주세요." : null);
  const [info, setInfo] = useState<string | null>(null);
  const supabase = supabaseBrowser();
  // Supabase에서 켜진 간편로그인만 누를 수 있게 한다 (꺼진 공급자를 부르면 400 오류가 난다)
  const [providers, setProviders] = useState<Record<OAuthProvider, boolean> | null>(null);

  useEffect(() => {
    fetch(`${process.env.NEXT_PUBLIC_SUPABASE_URL}/auth/v1/settings`, {
      headers: { apikey: process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY ?? "" },
    })
      .then((r) => r.json())
      .then((s) => setProviders({ google: !!s.external?.google, kakao: !!s.external?.kakao }))
      .catch(() => setProviders({ google: false, kakao: false }));
  }, []);

  // 간편로그인 창에서 뒤로 오면 브라우저가 떠나기 직전 화면(로딩 중)을 그대로 되살린다(bfcache) → 버튼을 다시 누를 수 있게 푼다
  useEffect(() => {
    function onPageShow(e: PageTransitionEvent) {
      if (e.persisted) setBusy(null);
    }
    window.addEventListener("pageshow", onPageShow);
    return () => window.removeEventListener("pageshow", onPageShow);
  }, []);

  async function oauth(provider: OAuthProvider) {
    if (providers && !providers[provider]) {
      setError("지금은 이메일 로그인 또는 데모 체험을 이용해 주세요.");
      return;
    }
    setBusy(provider);
    setError(null);
    if (provider === "google") {
      // 구글은 우리 도메인을 거치는 자체 흐름(/auth/google) — 구글 로그인 화면에 supabase.co 대신 우리 도메인이 보인다
      window.location.href = "/auth/google";
      return;
    }
    const { error } = await supabase.auth.signInWithOAuth({
      provider,
      options: { redirectTo: `${window.location.origin}/auth/callback` },
    });
    if (error) {
      setError("간편로그인을 시작하지 못했어요. 잠시 후 다시 시도해 주세요.");
      setBusy(null);
    }
  }

  async function emailSubmit(e: React.FormEvent) {
    e.preventDefault();
    setBusy("email");
    setError(null);
    setInfo(null);
    if (mode === "login") {
      const { error } = await supabase.auth.signInWithPassword({ email, password });
      if (error) setError("이메일 또는 비밀번호가 맞지 않아요.");
      else router.replace("/chat");
    } else {
      const { data, error } = await supabase.auth.signUp({
        email,
        password,
        options: { emailRedirectTo: `${window.location.origin}/auth/callback` },
      });
      if (error) setError(error.message);
      else if (data.session) router.replace("/onboarding");
      else setInfo("인증 메일을 보냈어요. 메일의 링크를 누르면 가입이 완료됩니다.");
    }
    setBusy(null);
  }

  return (
    <div className="rounded-2xl border border-line bg-bg p-5 shadow-sm">
      <p className="mb-2 text-sm font-bold">가입 없이 바로 체험</p>
      <DemoButtons layout="list" />
      <p className="mt-2 text-xs text-muted">
        데모는 하루 질문 횟수가 정해져 있고 일부 기능은 읽기 전용이에요. 가입하면 파일 업로드·검색 기록 저장까지 모두 사용할 수 있습니다.
      </p>

      <div className="my-5 flex items-center gap-3 text-xs text-muted">
        <span className="h-px flex-1 bg-line" />
        또는 로그인 · 가입
        <span className="h-px flex-1 bg-line" />
      </div>

      <div className="space-y-2">
        {providers?.google && (
        <button
          onClick={() => oauth("google")}
          disabled={!!busy}
          className="flex h-11 w-full items-center justify-center gap-2 rounded-lg border border-line bg-bg text-sm font-medium hover:bg-surface disabled:opacity-60"
        >
          {busy === "google" ? <Loader2 className="h-4 w-4 animate-spin" /> : <GoogleIcon />}
          Google로 계속
        </button>
        )}
        {providers?.kakao && (
        <button
          onClick={() => oauth("kakao")}
          disabled={!!busy}
          className="flex h-11 w-full items-center justify-center gap-2 rounded-lg bg-[#FEE500] text-sm font-medium text-[#191919] hover:brightness-95 disabled:opacity-60"
        >
          {busy === "kakao" ? <Loader2 className="h-4 w-4 animate-spin" /> : <KakaoIcon />}
          카카오로 계속
        </button>
        )}
        {!showEmail ? (
          <button
            onClick={() => setShowEmail(true)}
            className="flex h-11 w-full items-center justify-center gap-2 rounded-lg border border-line text-sm font-medium hover:bg-surface"
          >
            <Mail className="h-4 w-4" /> 이메일로 계속
          </button>
        ) : (
          <form onSubmit={emailSubmit} className="space-y-2 pt-1">
            <input
              type="email"
              required
              placeholder="이메일"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              className="h-11 w-full rounded-lg border border-line bg-bg px-3 text-sm outline-none focus:border-action"
            />
            <input
              type="password"
              required
              minLength={8}
              placeholder="비밀번호 (8자 이상)"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              className="h-11 w-full rounded-lg border border-line bg-bg px-3 text-sm outline-none focus:border-action"
            />
            <button
              type="submit"
              disabled={!!busy}
              className="flex h-11 w-full items-center justify-center gap-2 rounded-lg bg-brand text-sm font-semibold text-white hover:opacity-90 disabled:opacity-60"
            >
              {busy === "email" && <Loader2 className="h-4 w-4 animate-spin" />}
              {mode === "login" ? "로그인" : "가입하기"}
            </button>
            <p className="text-center text-xs text-muted">
              {mode === "login" ? "계정이 없나요? " : "이미 계정이 있나요? "}
              <button
                type="button"
                className="font-semibold text-action"
                onClick={() => setMode(mode === "login" ? "signup" : "login")}
              >
                {mode === "login" ? "가입하기" : "로그인"}
              </button>
            </p>
          </form>
        )}
      </div>

      {error && <p className="mt-3 rounded-lg bg-danger-soft px-3 py-2 text-sm text-danger">{error}</p>}
      {info && <p className="mt-3 rounded-lg bg-accent-soft px-3 py-2 text-sm text-success">{info}</p>}
    </div>
  );
}

// 소개 문구·푸터는 Suspense 밖에 두어 서버 HTML에 바로 담기게 한다 (로그인 카드만 브라우저에서 그려진다)
export default function LoginPage() {
  return (
    <div className="flex min-h-full flex-col">
      <main className="flex flex-1 items-center justify-center px-4 py-10">
        <div className="w-full max-w-md">
          <div className="mb-8 text-center">
            <Wordmark size="lg" href="/" />
            <h1 className="mt-5 text-xl font-bold">약관·규정을 출처와 함께 답하는 사내 AI 어시스턴트</h1>
            <p className="mt-2 text-sm text-muted">
              조항을 근거로 답하고, 보험금 지급 판단은 거절하고, 실적 지표는 정의된 대로 계산합니다.
            </p>
          </div>
          <Suspense fallback={<div className="h-96 rounded-2xl border border-line" />}>
            <LoginInner />
          </Suspense>
        </div>
      </main>
      <Footer />
    </div>
  );
}

type OAuthProvider = "google" | "kakao";


function GoogleIcon() {
  return (
    <svg viewBox="0 0 24 24" className="h-4 w-4" aria-hidden>
      <path fill="#4285F4" d="M23.5 12.3c0-.8-.1-1.6-.2-2.3H12v4.5h6.5a5.6 5.6 0 0 1-2.4 3.6v3h3.9c2.3-2.1 3.5-5.2 3.5-8.8z" />
      <path fill="#34A853" d="M12 24c3.2 0 6-1.1 8-2.9l-3.9-3c-1.1.7-2.5 1.2-4.1 1.2-3.1 0-5.8-2.1-6.7-5H1.3v3.1A12 12 0 0 0 12 24z" />
      <path fill="#FBBC05" d="M5.3 14.3a7.2 7.2 0 0 1 0-4.6V6.6h-4a12 12 0 0 0 0 10.8l4-3.1z" />
      <path fill="#EA4335" d="M12 4.8c1.8 0 3.3.6 4.6 1.8l3.4-3.4A12 12 0 0 0 1.3 6.6l4 3.1c.9-2.9 3.6-4.9 6.7-4.9z" />
    </svg>
  );
}

function KakaoIcon() {
  return (
    <svg viewBox="0 0 24 24" className="h-4 w-4" aria-hidden>
      <path fill="#191919" d="M12 3C6.5 3 2 6.5 2 10.8c0 2.8 1.9 5.2 4.7 6.6l-1 3.6c-.1.3.3.6.6.4l4.2-2.8c.5.1 1 .1 1.5.1 5.5 0 10-3.5 10-7.9S17.5 3 12 3z" />
    </svg>
  );
}
