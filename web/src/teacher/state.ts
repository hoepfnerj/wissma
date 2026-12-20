// Shared state of the teacher app: DOM roots, sign-in token and the API client.
import { $, api as rawApi, type ApiError } from "../common";
import type { Teacher } from "../types";

export const TOKEN_KEY = "wissma.teacher.token";
export const view = $("#view");
export const modal = $("#modal");

/** Mutable app state. `route` is set by teacher.js (avoids a circular import). */
export const app: {
  token: string | null;
  me: Teacher | null;
  cleanup: (() => void | Promise<void>) | null; // called when leaving the current view
  route: () => void | Promise<void>;
} = {
  token: localStorage.getItem(TOKEN_KEY),
  me: null,
  cleanup: null,
  route: () => {},
};

export const api = <T = any>(path: string, opts: Parameters<typeof rawApi>[1] = {}): Promise<T> =>
  rawApi<T>(path, { ...opts, token: app.token }).catch((e: ApiError) => {
    if (e.status === 401) { logout(); }
    throw e;
  });

export function logout(): void {
  localStorage.removeItem(TOKEN_KEY);
  app.token = null;
  app.me = null;
  app.route();
}
