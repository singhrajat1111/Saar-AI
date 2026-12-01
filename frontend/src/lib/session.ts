import { apiUrl } from "./api";

const KEY = "saar_session_token";

export async function getSessionToken(): Promise<string> {
  if (typeof window === "undefined") {
    throw new Error("Session token is only available in browser");
  }
  let t = localStorage.getItem(KEY);
  if (!t) {
    const r = await fetch(apiUrl("/api/session"), { method: "POST" });
    if (!r.ok) throw new Error("Could not start session");
    t = ((await r.json()).token as string) || "";
    if (!t) throw new Error("Empty session token");
    localStorage.setItem(KEY, t);
  }
  return t;
}

export async function authedFetch(path: string, init: RequestInit = {}) {
  const token = await getSessionToken();
  return fetch(apiUrl(path), {
    ...init,
    headers: { ...(init.headers || {}), "X-Session-Token": token },
  });
}

export async function downloadWithAuth(path: string, filename: string) {
  const res = await authedFetch(path);
  if (!res.ok) throw new Error("Download failed");
  const url = URL.createObjectURL(await res.blob());
  const a = Object.assign(document.createElement("a"), {
    href: url,
    download: filename,
  });
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  URL.revokeObjectURL(url);
}
