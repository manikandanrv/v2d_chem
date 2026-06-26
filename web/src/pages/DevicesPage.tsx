/**
 * Device fleet console — Phase 3a contract.
 *
 * Admin can:
 *   - list every device with live status + last_attestation_at
 *   - create a new device (returns a one-time enrollment payload
 *     rendered as a QR for the mobile to scan)
 *   - revoke a device (kills the JTI; future capture posts 401)
 *   - regenerate an enrollment payload (resets to PENDING + new QR)
 *   - re-show the pairing QR for a PENDING device (cached from this
 *     session, else reissued)
 *
 * The pairing QR encodes BOTH the server's API base URL and the
 * one-time enrollment secret (`v2dpair:<base64url(json)>`), so a single
 * scan points the handset at this backend AND enrolls it. The raw
 * enrollment payload is also shown for the manual-entry fallback.
 *
 * The enrollment payload is shown ONCE at create / regenerate time;
 * we never echo it back from the list endpoint, so we keep it on a
 * modal until the admin closes it.
 */

import { useState } from "react";
import { useTranslation } from "react-i18next";
import { QRCodeCanvas } from "qrcode.react";

import {
  getPairingApiBase,
  isLoopbackUrl,
  setPairingApiBase,
} from "@/api/client";
import {
  DeviceCreateOut,
  DeviceOut,
  useCreateDevice,
  useDevices,
  useRegenerateEnrollment,
  useRevokeDevice,
} from "@/api/queries";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { useToast } from "@/components/ui/toaster";

/**
 * Wrap the one-time enrollment payload together with the API server's
 * absolute base URL into the QR string the mobile app parses
 * (`PairingPayload.parse`). base64url, no padding. `apiBase` must point
 * at the API server (not the web frontend) and be reachable from the
 * handset (a LAN IP, not localhost).
 */
function buildPairingQr(enrollmentPayload: string, apiBase: string): string {
  const json = JSON.stringify({ api: apiBase, p: enrollmentPayload });
  const b64 = btoa(unescape(encodeURIComponent(json)))
    .replace(/\+/g, "-")
    .replace(/\//g, "_")
    .replace(/=+$/, "");
  return `v2dpair:${b64}`;
}

export function DevicesPage() {
  const { t } = useTranslation();
  const toast = useToast();
  const devices = useDevices();
  const create = useCreateDevice();
  const revoke = useRevokeDevice();
  const regenerate = useRegenerateEnrollment();

  const [code, setCode] = useState("");
  const [name, setName] = useState("");
  const [pairing, setPairing] = useState<DeviceCreateOut | null>(null);
  // Pairing payloads are never re-fetched from the list endpoint
  // (security), so cache them in-session keyed by device id — lets the
  // admin re-open the QR without reissuing a fresh secret.
  const [pairings, setPairings] = useState<Record<string, DeviceCreateOut>>({});
  // The API server URL baked into the pairing QR. Defaults to a best
  // guess (see getPairingApiBase) and is admin-editable + remembered
  // per browser, because the console can't reliably discover the API
  // server's LAN address on its own.
  const [pairingBase, setPairingBase] = useState(getPairingApiBase());

  function changePairingBase(url: string) {
    setPairingBase(url);
    setPairingApiBase(url);
  }

  function remember(dev: DeviceCreateOut) {
    setPairings((prev) => ({ ...prev, [dev.id]: dev }));
    setPairing(dev);
  }

  async function onCreate() {
    if (!code || !name) return;
    try {
      const dev = await create.mutateAsync({ code, name });
      remember(dev);
      setCode("");
      setName("");
      toast.success(t("masters.created"));
    } catch (err) {
      toast.errorFromApi(err);
    }
  }

  return (
    <section>
      <header className="flex items-end justify-between">
        <div>
          <h1 className="text-2xl font-semibold text-slate-900">{t("devices.title")}</h1>
          <p className="mt-1 text-sm text-slate-500">{t("devices.subtitle")}</p>
        </div>
      </header>

      <div className="mt-6 rounded-lg border border-slate-200 bg-white p-4 shadow-sm">
        <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
          <Input
            placeholder={t("devices.code")}
            value={code}
            onChange={(e) => setCode(e.target.value)}
          />
          <Input
            placeholder={t("devices.name")}
            value={name}
            onChange={(e) => setName(e.target.value)}
          />
          <Button onClick={onCreate} disabled={create.isPending}>
            {t("devices.create")}
          </Button>
        </div>
      </div>

      <div className="mt-6 overflow-hidden rounded-lg border border-slate-200 bg-white shadow-sm">
        <table className="min-w-full divide-y divide-slate-200 text-sm">
          <thead className="bg-slate-50">
            <tr>
              <Th>{t("devices.code")}</Th>
              <Th>{t("devices.name")}</Th>
              <Th>{t("devices.status")}</Th>
              <Th>{t("devices.enrolledAt")}</Th>
              <Th>{t("devices.lastSeen")}</Th>
              <Th>{""}</Th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {devices.data?.map((d) => (
              <DeviceRow
                key={d.id}
                device={d}
                onRevoke={async () => {
                  try {
                    await revoke.mutateAsync(d.id);
                    toast.success(t("masters.saved"));
                  } catch (err) {
                    toast.errorFromApi(err);
                  }
                }}
                onRegenerate={async () => {
                  try {
                    const r = await regenerate.mutateAsync(d.id);
                    remember(r);
                    toast.success(t("masters.saved"));
                  } catch (err) {
                    toast.errorFromApi(err);
                  }
                }}
                onShowQr={async () => {
                  // Re-open the cached QR if we minted one this session;
                  // otherwise reissue (the only way to recover a payload).
                  const cached = pairings[d.id];
                  if (cached) {
                    setPairing(cached);
                    return;
                  }
                  try {
                    const r = await regenerate.mutateAsync(d.id);
                    remember(r);
                  } catch (err) {
                    toast.errorFromApi(err);
                  }
                }}
              />
            ))}
            {devices.data?.length === 0 && (
              <tr>
                <td colSpan={6} className="px-4 py-6 text-center text-slate-500">
                  No devices yet.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>

      {pairing && (
        <PairingDialog
          device={pairing}
          apiBase={pairingBase}
          onApiBaseChange={changePairingBase}
          onClose={() => setPairing(null)}
        />
      )}
    </section>
  );
}

function DeviceRow({
  device,
  onRevoke,
  onRegenerate,
  onShowQr,
}: {
  device: DeviceOut;
  onRevoke: () => void;
  onRegenerate: () => void;
  onShowQr: () => void;
}) {
  const { t } = useTranslation();
  return (
    <tr>
      <Td className="font-medium text-slate-900">{device.code}</Td>
      <Td>{device.name}</Td>
      <Td>
        <Badge variant={device.status.toLowerCase() as "active" | "pending" | "revoked" | "lost"}>
          {t(`devices.statusValues.${device.status}`)}
        </Badge>
      </Td>
      <Td>{device.enrolled_at ? new Date(device.enrolled_at).toLocaleString() : "—"}</Td>
      <Td>
        {device.last_attestation_at ? new Date(device.last_attestation_at).toLocaleString() : "—"}
      </Td>
      <Td className="space-x-2 text-right">
        {device.status === "PENDING" && (
          <>
            <Button size="sm" onClick={onShowQr}>
              {t("devices.showQr")}
            </Button>
            <Button size="sm" variant="outline" onClick={onRegenerate}>
              {t("devices.regenerate")}
            </Button>
          </>
        )}
        {device.status === "ACTIVE" && (
          <>
            {/* Re-pair a handset that lost its local token (reinstall /
                cleared storage): regenerate resets the device to PENDING
                with a fresh QR so the same device can enroll again. */}
            <Button size="sm" variant="outline" onClick={onRegenerate}>
              {t("devices.repair")}
            </Button>
            <Button size="sm" variant="destructive" onClick={onRevoke}>
              {t("devices.revoke")}
            </Button>
          </>
        )}
      </Td>
    </tr>
  );
}

function PairingDialog({
  device,
  apiBase,
  onApiBaseChange,
  onClose,
}: {
  device: DeviceCreateOut;
  apiBase: string;
  onApiBaseChange: (url: string) => void;
  onClose: () => void;
}) {
  const { t } = useTranslation();
  const loopback = isLoopbackUrl(apiBase);
  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40"
      onClick={onClose}
    >
      <div
        className="w-full max-w-md rounded-xl bg-white p-6 shadow-xl"
        onClick={(e) => e.stopPropagation()}
      >
        <h2 className="text-lg font-semibold text-slate-900">
          {device.code} · {t("devices.statusValues.PENDING")}
        </h2>
        <p className="mt-1 text-sm text-slate-500">{t("devices.pendingHelp")}</p>
        <div className="mt-4 flex justify-center">
          <QRCodeCanvas value={buildPairingQr(device.enrollment_payload, apiBase)} size={240} includeMargin />
        </div>
        <label className="mt-4 block text-xs font-medium text-slate-500" htmlFor="pairing-api-base">
          {t("devices.server")}
        </label>
        <Input
          id="pairing-api-base"
          className="mt-1 font-mono text-xs"
          value={apiBase}
          spellCheck={false}
          onChange={(e) => onApiBaseChange(e.target.value)}
          placeholder="http://192.168.1.10:8000/api/v1"
        />
        <p className="mt-1 text-xs text-slate-400">{t("devices.serverHelp")}</p>
        {loopback && (
          <p className="mt-2 rounded-md bg-amber-50 px-3 py-2 text-xs text-amber-700">
            {t("devices.loopbackWarning")}
          </p>
        )}
        <p className="mt-3 text-xs text-slate-400">{t("devices.manualHelp")}</p>
        <pre className="mt-1 break-all rounded-md bg-slate-100 px-3 py-2 text-xs text-slate-600">
          {device.enrollment_payload}
        </pre>
        <div className="mt-4 flex justify-end">
          <Button onClick={onClose}>OK</Button>
        </div>
      </div>
    </div>
  );
}

function Th({ children }: { children: React.ReactNode }) {
  return (
    <th className="px-4 py-2 text-left text-xs font-medium uppercase tracking-wide text-slate-500">
      {children}
    </th>
  );
}

function Td({ children, className }: { children: React.ReactNode; className?: string }) {
  return <td className={`px-4 py-2 align-middle ${className ?? ""}`}>{children}</td>;
}

