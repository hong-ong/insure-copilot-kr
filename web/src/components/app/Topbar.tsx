// 상단 바: 모바일 메뉴 버튼, 데모 배너(남은 질문·역할 바꾸기·새로 시작·가입), 역할 배지, 알림.
"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { Bell, Menu } from "lucide-react";
import { useApp } from "@/components/app/AppContext";
import { supabaseBrowser } from "@/lib/supabase/client";
import { DEMO_ROLES, startFreshDemo, switchDemoRole, type DemoRole } from "@/lib/demo";
import { ROLE_LABEL } from "@/lib/types";

interface Noti {
  id: string;
  body: string;
  link: string | null;
  read_at: string | null;
  created_at: string;
}

export function Topbar() {
  const router = useRouter();
  const { profile, demo, setSidebarOpen, refreshMe } = useApp();
  const [roleBusy, setRoleBusy] = useState<DemoRole | null>(null);
  const [notis, setNotis] = useState<Noti[]>([]);
  const [open, setOpen] = useState(false);
  const supabase = supabaseBrowser();

  useEffect(() => {
    if (!profile) return;
    supabase
      .from("notifications")
      .select("*")
      .eq("user_id", profile.id)
      .order("created_at", { ascending: false })
      .limit(20)
      .then(({ data }) => setNotis((data as Noti[]) || []));
  }, [profile, supabase]);

  const unread = notis.filter((n) => !n.read_at).length;

  async function signupFromDemo() {
    await supabase.auth.signOut();
    router.replace("/login?mode=signup");
  }

  async function changeDemoRole(role: DemoRole) {
    setRoleBusy(role);
    try {
      await switchDemoRole(role);
      await refreshMe();
      router.replace("/chat");
    } finally {
      setRoleBusy(null);
    }
  }

  async function restartDemo() {
    if (!profile) return;
    setRoleBusy(profile.role as DemoRole);
    try {
      await startFreshDemo(profile.role as DemoRole);
      window.location.href = "/chat"; // 새 계정으로 앱 상태(대화 목록 등)를 처음부터 다시 읽는다
    } catch {
      setRoleBusy(null);
    }
  }

  async function openNoti(n: Noti) {
    setOpen(false);
    if (!n.read_at) {
      await supabase.from("notifications").update({ read_at: new Date().toISOString() }).eq("id", n.id);
      setNotis((list) => list.map((x) => (x.id === n.id ? { ...x, read_at: new Date().toISOString() } : x)));
    }
    if (n.link) router.push(n.link);
  }

  return (
    <div className="shrink-0">
      {profile?.is_demo && (
        <div className="flex flex-wrap items-center justify-center gap-x-3 gap-y-1.5 bg-brand px-4 py-2 text-center text-xs text-white">
          <span>
            데모 체험 중
            {demo && (
              <b className={`ml-1 ${demo.limit - demo.used <= 3 ? "rounded bg-warning px-1.5 py-0.5" : ""}`}>
                오늘 남은 질문 {Math.max(demo.limit - demo.used, 0)}/{demo.limit}회
              </b>
            )}
          </span>
          <span className="inline-flex items-center gap-1">
            역할
            {DEMO_ROLES.map((d) => (
              <button
                key={d.role}
                onClick={() => changeDemoRole(d.role)}
                disabled={!!roleBusy || profile.role === d.role}
                className={`rounded-full px-2 py-0.5 ${
                  profile.role === d.role ? "bg-white font-semibold text-brand" : "bg-white/15 hover:bg-white/25"
                }`}
              >
                {d.short}
              </button>
            ))}
          </span>
          <button onClick={restartDemo} disabled={!!roleBusy} className="underline underline-offset-2 opacity-90 hover:opacity-100">
            기록 비우고 새로 시작
          </button>
          <button onClick={signupFromDemo} className="rounded-full bg-accent px-3 py-0.5 font-semibold text-white hover:brightness-105">
            가입하기 →
          </button>
        </div>
      )}
      <header className="flex h-12 items-center gap-2 border-b border-line px-3">
        <button className="rounded-md p-1.5 hover:bg-surface md:hidden" onClick={() => setSidebarOpen(true)} aria-label="메뉴 열기">
          <Menu className="h-5 w-5" />
        </button>
        <div className="flex-1" />
        {profile && (
          <span className="rounded-full bg-brand-soft px-2.5 py-1 text-xs font-semibold text-brand">
            {ROLE_LABEL[profile.role]}
            {profile.is_demo ? " · 데모" : ""}
          </span>
        )}
        <div className="relative">
          <button onClick={() => setOpen((v) => !v)} className="relative rounded-md p-1.5 hover:bg-surface" aria-label="알림">
            <Bell className="h-5 w-5 text-muted" />
            {unread > 0 && (
              <span className="absolute -right-0.5 -top-0.5 flex h-4 min-w-4 items-center justify-center rounded-full bg-danger px-1 text-[10px] font-bold text-white">
                {unread}
              </span>
            )}
          </button>
          {open && (
            <div className="absolute right-0 top-10 z-40 w-80 rounded-xl border border-line bg-bg p-2 shadow-xl">
              <p className="px-2 pb-1 text-xs font-semibold text-muted">알림</p>
              {notis.length === 0 && <p className="px-2 py-4 text-sm text-muted">새 알림이 없어요.</p>}
              {notis.map((n) => (
                <button
                  key={n.id}
                  onClick={() => openNoti(n)}
                  className={`block w-full rounded-lg px-2 py-2 text-left text-sm hover:bg-surface ${n.read_at ? "text-muted" : ""}`}
                >
                  {!n.read_at && <span className="mr-1.5 inline-block h-1.5 w-1.5 rounded-full bg-action align-middle" />}
                  {n.body}
                  <span className="mt-0.5 block text-[11px] text-muted">{new Date(n.created_at).toLocaleString("ko-KR")}</span>
                </button>
              ))}
              <Link href="/inquiries" onClick={() => setOpen(false)} className="mt-1 block rounded-lg px-2 py-1.5 text-xs text-action hover:bg-surface">
                내 판단 문의 보기
              </Link>
            </div>
          )}
        </div>
      </header>
    </div>
  );
}
