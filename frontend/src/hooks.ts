import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "./api";
import type { GoogleStatus, Page, Workspace } from "./types";

const pages = [
  "home",
  "overview",
  "reminders",
  "inbox",
  "calendar",
  "tasks",
  "calls",
  "connections",
  "settings",
];
export function usePage() {
  const current = () => {
    const raw = window.location.hash
      .replace(/^#\/?/, "")
      .split("?")[0]
      .replace(/\/+$/, "");
    if (!raw || raw === "home" || raw === "voice") return "home";
    return (pages.includes(raw) ? raw : "home") as Page;
  };
  const [page, setPage] = useState(current);
  useEffect(() => {
    const listener = () => {
      const next = current();
      if (next === "home" && window.location.hash !== "#/home") {
        window.history.replaceState(
          window.history.state,
          "",
          `${window.location.pathname}${window.location.search}#/home`,
        );
      }
      setPage(next);
    };
    listener();
    window.addEventListener("hashchange", listener);
    return () => window.removeEventListener("hashchange", listener);
  }, []);
  return page;
}
export const navigate = (page: Page) => {
  window.location.hash = `/${page === "voice" ? "home" : page}`;
};
export const useWorkspace = (enabled = true) =>
  useQuery({
    queryKey: ["workspace"],
    enabled,
    queryFn: () => api<Workspace>("/workspace"),
    refetchInterval: 5000,
  });
export const useGoogle = (enabled = true) =>
  useQuery({
    queryKey: ["google-status"],
    enabled,
    queryFn: () => api<GoogleStatus>("/google/status"),
    staleTime: 60000,
    refetchInterval: 60000,
  });
export function useDebounce<T>(value: T, delay = 300) {
  const [result, setResult] = useState(value);
  useEffect(() => {
    const timer = setTimeout(() => setResult(value), delay);
    return () => clearTimeout(timer);
  }, [value, delay]);
  return result;
}
