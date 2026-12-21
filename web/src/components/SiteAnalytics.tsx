// 방문자 집계(Vercel Web Analytics). 주인 브라우저는 집계에서 뺀다.
// 끄기: 아무 주소 뒤에 ?notrack=1 을 붙여 한 번 접속 (이 브라우저에 표시가 남음). 다시 켜기: ?notrack=0
"use client";

import { Analytics, type BeforeSendEvent } from "@vercel/analytics/next";

const KEY = "gaon_notrack";

function isOwner(): boolean {
  try {
    const flag = new URLSearchParams(window.location.search).get("notrack");
    if (flag === "1") localStorage.setItem(KEY, "1");
    if (flag === "0") localStorage.removeItem(KEY);
    return localStorage.getItem(KEY) === "1";
  } catch {
    return false;
  }
}

function beforeSend(event: BeforeSendEvent): BeforeSendEvent | null {
  if (isOwner()) return null;
  // 주소의 notrack 표시는 집계에 남기지 않는다
  const url = new URL(event.url);
  url.searchParams.delete("notrack");
  return { ...event, url: url.toString() };
}

export function SiteAnalytics() {
  return <Analytics beforeSend={beforeSend} />;
}
