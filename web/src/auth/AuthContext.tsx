/**
 * Phase 3b — auth context.
 *
 * The session JWT lives in `sessionStorage` (cleared on tab close;
 * matches the security posture of an admin/planner console). Tenant
 * id is mirrored alongside so the UI can show "you're in tenant X"
 * without round-tripping the API.
 *
 * Two flows live here:
 *   - tenant + email + password → POST /auth/token            (admin)
 *   - device-token + PIN        → POST /auth/operator-login   (rare,
 *     mainly for QA on the desktop; the mobile app is the real home)
 */

import { createContext, ReactNode, useCallback, useContext, useEffect, useMemo, useState } from "react";

import {
  apiFetch,
  getBusinessTypes,
  getSessionToken,
  getTenantId,
  isSessionValid,
  setBusinessTypes,
  setSessionToken,
  setTenantId,
} from "@/api/client";
import type { TokenResponse } from "@/api/queries";

interface AuthState {
  isAuthenticated: boolean;
  tenantId: string | null;
  userId: string | null;
  // Phase MMI-BIZTYPE — the tenant's selected verticals (empty =
  // open mode). Lets pages default the ?domain= filter.
  businessTypes: string[];
  signIn: (input: { tenantCode: string; email: string; password: string }) => Promise<void>;
  signOut: () => void;
}

const Ctx = createContext<AuthState | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [tenantId, setTid] = useState<string | null>(getTenantId());
  const [userId, setUid] = useState<string | null>(null);
  const [token, setTokenState] = useState<string | null>(getSessionToken());
  const [businessTypes, setBiz] = useState<string[]>(getBusinessTypes());

  useEffect(() => {
    setSessionToken(token);
  }, [token]);
  useEffect(() => {
    setTenantId(tenantId);
  }, [tenantId]);

  const signIn = useCallback(
    async ({ tenantCode, email, password }: { tenantCode: string; email: string; password: string }) => {
      const resp = await apiFetch<TokenResponse>("/auth/token", {
        method: "POST",
        anonymous: true,
        body: { tenant_code: tenantCode, email, password },
      });
      setTokenState(resp.access_token);
      setTid(resp.tenant_id);
      setUid(resp.user_id);
      const biz = resp.business_types ?? [];
      setBiz(biz);
      setBusinessTypes(biz);
    },
    [],
  );

  const signOut = useCallback(() => {
    setTokenState(null);
    setTid(null);
    setUid(null);
    setBiz([]);
    setBusinessTypes(null);
  }, []);

  const value = useMemo<AuthState>(
    () => ({
      // Expired-but-stored tokens don't count as authenticated.
      isAuthenticated: Boolean(token) && isSessionValid(),
      tenantId, userId, businessTypes, signIn, signOut,
    }),
    [token, tenantId, userId, businessTypes, signIn, signOut],
  );

  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useAuth(): AuthState {
  const v = useContext(Ctx);
  if (!v) throw new Error("useAuth() outside AuthProvider");
  return v;
}
