/**
 * Phase 3b — typed fetch wrapper for the Voice2Data API.
 *
 * The full OpenAPI-typed surface is generated into `./types.ts` by
 * `scripts/gen_ts_client.sh` (stub for the build step in CI). This
 * file is the runtime client every feature module calls into.
 *
 * Auth contract (matches Phase 3a):
 *   - Authorization: Bearer <session_jwt> on every authenticated call
 *   - X-Device-Token: <device_jwt>          on capture endpoints only
 *
 * Errors come back as `{ detail: { error_code, message } }` (per
 * `app/core/errors.py`). The wrapper unwraps them into a strongly
 * typed `ApiError` so feature code branches on `error_code` rather
 * than HTTP status alone.
 */

export type ErrorCode = string;

export class ApiError extends Error {
  constructor(
    public readonly status: number,
    public readonly errorCode: ErrorCode,
    message: string,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

const TOKEN_KEY = "v2d.session_token";
const DEVICE_TOKEN_KEY = "v2d.device_token";
const TENANT_KEY = "v2d.tenant_id";

export function getSessionToken(): string | null {
  return sessionStorage.getItem(TOKEN_KEY);
}

export function setSessionToken(token: string | null) {
  if (token) sessionStorage.setItem(TOKEN_KEY, token);
  else sessionStorage.removeItem(TOKEN_KEY);
}

/** Decode a JWT's ``exp`` (no signature check — the server is the source
 * of truth) to tell whether the stored session is still usable. */
function _isExpired(token: string): boolean {
  try {
    const payload = token.split(".")[1];
    const json = JSON.parse(atob(payload.replace(/-/g, "+").replace(/_/g, "/")));
    if (typeof json.exp !== "number") return true;
    // 15s skew so a request isn't sent with a just-expired token.
    return Date.now() / 1000 >= json.exp - 15;
  } catch {
    return true;
  }
}

/** A session is valid only if a token exists AND hasn't expired. The
 * route guard uses this so an expired (but still-stored) token doesn't
 * slip past as "authenticated". */
export function isSessionValid(): boolean {
  const tok = getSessionToken();
  return !!tok && !_isExpired(tok);
}

// Registered by the app shell so a 401 (expired session) can transition
// smoothly to /login — preserving where the user was, to return after
// re-login. Falls back to a hard redirect if nothing is registered.
type UnauthorizedHandler = (redirectTo: string) => void;
let _onUnauthorized: UnauthorizedHandler | null = null;
export function setUnauthorizedHandler(fn: UnauthorizedHandler | null) {
  _onUnauthorized = fn;
}

const _AUTH_EXPIRED_CODES = new Set([
  "auth.invalid_token",
  "auth.missing_token",
  "auth.token_kind_mismatch",
]);

function _handleSessionExpired() {
  setSessionToken(null);
  const here = window.location.pathname + window.location.search;
  if (window.location.pathname.startsWith("/login")) return; // already there
  if (_onUnauthorized) _onUnauthorized(here);
  else window.location.assign(`/login?redirect=${encodeURIComponent(here)}`);
}

export function getDeviceToken(): string | null {
  // The web app rarely needs a device token (admin runs on the
  // desktop, not a fleet-managed handheld). It's persisted under
  // the same store so an admin who pairs a desktop test device can
  // exercise capture flows from the console.
  return sessionStorage.getItem(DEVICE_TOKEN_KEY);
}

export function setDeviceToken(token: string | null) {
  if (token) sessionStorage.setItem(DEVICE_TOKEN_KEY, token);
  else sessionStorage.removeItem(DEVICE_TOKEN_KEY);
}

export function getTenantId(): string | null {
  return sessionStorage.getItem(TENANT_KEY);
}

export function setTenantId(id: string | null) {
  if (id) sessionStorage.setItem(TENANT_KEY, id);
  else sessionStorage.removeItem(TENANT_KEY);
}

// Phase MMI-BIZTYPE — the tenant's selected verticals, captured at
// login. Drives the default of the in-app ?domain= picker.
const BIZTYPES_KEY = "v2d.business_types";

export function getBusinessTypes(): string[] {
  try {
    const raw = sessionStorage.getItem(BIZTYPES_KEY);
    return raw ? (JSON.parse(raw) as string[]) : [];
  } catch {
    return [];
  }
}

export function setBusinessTypes(types: string[] | null) {
  if (types && types.length) {
    sessionStorage.setItem(BIZTYPES_KEY, JSON.stringify(types));
  } else {
    sessionStorage.removeItem(BIZTYPES_KEY);
  }
}

interface RequestOptions {
  method?: "GET" | "POST" | "PUT" | "PATCH" | "DELETE";
  body?: unknown;
  headers?: Record<string, string>;
  /** Set true for shop-floor capture endpoints. */
  withDeviceToken?: boolean;
  /** Skip the session JWT (login / enroll / public endpoints). */
  anonymous?: boolean;
}

const VITE_ENV = (import.meta as unknown as {
  env: { VITE_API_BASE?: string; VITE_PAIRING_API_BASE?: string; VITE_API_PORT?: string };
}).env;

const API_BASE = VITE_ENV.VITE_API_BASE ?? "/api/v1";
/** Optional explicit absolute base for the pairing QR (build-time). */
const PAIRING_API_BASE = VITE_ENV.VITE_PAIRING_API_BASE;
/** API server port used when deriving the pairing URL in dev. */
const API_PORT = VITE_ENV.VITE_API_PORT ?? "8000";
/** localStorage key for the admin's per-browser pairing-URL override. */
const PAIRING_OVERRIDE_KEY = "v2d.pairing_api_base";

const stripSlash = (u: string) => u.replace(/\/$/, "");

/**
 * Best guess at the absolute API base a *mobile handset* should use,
 * for embedding in a pairing QR. The handset can't use a same-origin
 * relative path ("/api/v1") nor reach the Vite dev proxy, so we must
 * hand it a real host:port that points at the **API server**.
 *
 * Resolution order:
 *   1. VITE_PAIRING_API_BASE — explicit deployment config (best).
 *   2. VITE_API_BASE if already absolute.
 *   3. Dev (console served on Vite's :5173): keep the host the admin
 *      is browsing from but swap to the API port (default 8000), since
 *      the proxy isn't reachable off-box. If the admin opened the
 *      console via the machine's LAN IP, that IP carries through and
 *      the URL is correct with no edit.
 *   4. Production (same-origin behind a reverse proxy): the API is
 *      reachable at the current origin, so use it.
 *
 * Still `localhost` in case 3 when the console itself was opened on
 * localhost — the browser can't discover the machine's LAN IP, so the
 * Devices page lets the admin override + remember the URL.
 */
export function defaultPairingApiBase(): string {
  if (PAIRING_API_BASE) return stripSlash(PAIRING_API_BASE);
  if (/^https?:\/\//i.test(API_BASE)) return stripSlash(API_BASE);
  if (typeof window === "undefined") return stripSlash(API_BASE);
  const { protocol, hostname, port, origin } = window.location;
  if (port === "5173") {
    return stripSlash(`${protocol}//${hostname}:${API_PORT}${API_BASE}`);
  }
  return stripSlash(`${origin}${API_BASE}`);
}

/** The pairing API base actually used: the admin's saved override if
 *  set for this browser, else {@link defaultPairingApiBase}. */
export function getPairingApiBase(): string {
  const saved = typeof localStorage !== "undefined"
    ? localStorage.getItem(PAIRING_OVERRIDE_KEY)
    : null;
  return saved && saved.trim() ? stripSlash(saved.trim()) : defaultPairingApiBase();
}

/** Persist (or, with an empty string, clear) the pairing-URL override. */
export function setPairingApiBase(url: string): void {
  if (typeof localStorage === "undefined") return;
  const v = stripSlash(url.trim());
  if (v) localStorage.setItem(PAIRING_OVERRIDE_KEY, v);
  else localStorage.removeItem(PAIRING_OVERRIDE_KEY);
}

/** True for a URL a phone on the LAN can't reach (loopback host). */
export function isLoopbackUrl(url: string): boolean {
  return /\/\/(localhost|127\.0\.0\.1|\[::1\])(?:[:/]|$)/i.test(url);
}

export async function apiFetch<T>(path: string, opts: RequestOptions = {}): Promise<T> {
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    ...(opts.headers ?? {}),
  };
  if (!opts.anonymous) {
    const tok = getSessionToken();
    if (tok) headers["Authorization"] = `Bearer ${tok}`;
  }
  if (opts.withDeviceToken) {
    const dev = getDeviceToken();
    if (dev) headers["X-Device-Token"] = dev;
  }

  const res = await fetch(`${API_BASE}${path}`, {
    method: opts.method ?? "GET",
    headers,
    body: opts.body !== undefined ? JSON.stringify(opts.body) : undefined,
  });

  if (!res.ok) {
    let errorCode: ErrorCode = "unknown.error";
    let message = `${res.status} ${res.statusText}`;
    try {
      const body = (await res.json()) as { detail?: { error_code?: string; message?: string } | string };
      const detail = typeof body.detail === "object" ? body.detail : null;
      if (detail?.error_code) errorCode = detail.error_code;
      if (detail?.message) message = detail.message;
      else if (typeof body.detail === "string") message = body.detail;
    } catch {
      // body wasn't JSON; keep defaults
    }
    // Session expired / invalid → drop to login (remembering this page).
    if (res.status === 401 && _AUTH_EXPIRED_CODES.has(errorCode) && !opts.anonymous) {
      _handleSessionExpired();
    }
    throw new ApiError(res.status, errorCode, message);
  }

  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}
