// The interface is written in Traditional Chinese and that text is the lookup key:
// t("待審批") returns the Simplified or English string for the current language, or the key itself.
// English lives in en.json; Simplified is generated (scripts/i18n.py).
import { useSyncExternalStore } from "react";
import en from "./en.json";
import hans from "./zh-hans.json";

export type Lang = "zh-Hant" | "zh-Hans" | "en";
export const LANGS: [Lang, string][] = [["zh-Hant", "繁體中文"], ["zh-Hans", "简体中文"], ["en", "English"]];

const ROLE_WORDS: Record<string, [string, string]> = { admin: ["管理員", "管理员"], operator: ["操作員", "操作员"], viewer: ["只讀", "只读"] };
const TABLES: Record<Lang, Record<string, string>> = { "zh-Hant": {}, "zh-Hans": hans as Record<string, string>, en: en as Record<string, string> };

function initial(): Lang {
  const saved = localStorage.getItem("wm.lang") as Lang | null;
  if (saved && TABLES[saved]) return saved;
  const n = navigator.language.toLowerCase();
  if (n.startsWith("zh")) return /cn|sg|hans/.test(n) ? "zh-Hans" : "zh-Hant";
  return "en";
}

let lang: Lang = initial();
const subs = new Set<() => void>();

export function setLang(l: Lang) {
  lang = l;
  localStorage.setItem("wm.lang", l);
  subs.forEach((f) => f());
}

/** Subscribe a component to language changes; returns the current language. */
export function useLang(): Lang {
  return useSyncExternalStore((f) => { subs.add(f); return () => subs.delete(f); }, () => lang);
}

export function t(key: string): string {
  if (!key) return key;
  if (ROLE_WORDS[key]) return lang === "en" ? key : ROLE_WORDS[key][lang === "zh-Hant" ? 0 : 1];
  if (lang === "zh-Hant") return key;
  return TABLES[lang][key] ?? key;
}
