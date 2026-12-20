import type { components } from "../api";
import { access, cloud } from "./auth";
export type Job = components["schemas"]["Job"];
export type Evidence = components["schemas"]["Evidence"];
export type Result = components["schemas"]["Result"];
export type Change = components["schemas"]["Change"];
export const api = (process.env.NEXT_PUBLIC_API || "http://127.0.0.1:8000") + "/v1/invoices";
export async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetchApi(path, init);
  if (!res.ok) throw new Error((await res.json()).message || "Request failed. Try again.");
  return res.json();
}
export async function fetchApi(path: string, init?: RequestInit) {
  const headers = new Headers(init?.headers);
  if (cloud) {
    const token = access();
    if (!token) throw new Error("Session expired. Sign in again.");
    headers.set("Authorization", "Bearer " + token);
  }
  const res = await fetch(api + path, { ...init, headers, redirect: "error", cache: "no-store" });
  if (res.status === 401) throw new Error("Session expired. Sign in again.");
  return res;
}
export const label = (str: string) =>
  str
    .replaceAll("_", " ")
    .replaceAll(".", " · ")
    .toLowerCase()
    .replace(/^./, (x) => x.toUpperCase());
export const shortDate = (str: string) =>
  new Date(str).toLocaleString("en-GB", {
    day: "2-digit",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
  });
export function badgeText(s: string) {
  return s === "NEEDS_REVIEW" ? "Needs review" : label(s);
}
export function percentage(s: string) {
  const [a, b = ""] = s.split(".");
  return (
    (a + b.padEnd(2, "0").slice(0, 2)).replace(/^0+(?=\d)/, "") +
    (b.slice(2).replace(/0+$/, "") ? "." + b.slice(2).replace(/0+$/, "") : "") +
    "%"
  );
}
export function errorText(e: unknown) {
  return e instanceof Error ? e.message : "Service unavailable";
}
