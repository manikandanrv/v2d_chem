/**
 * V2D-MMI · MMI-H — Mobile scan + voice workbench.
 *
 * Three tabs sharing the same set of resolver + action hooks:
 *   1. Resolve — paste / scan / type a QR short code, see the
 *      resolved entity + context.
 *   2. Receive / Issue / Count — three action forms that drive
 *      the matching ``/scan/*`` endpoint. Each accepts both
 *      manual entry and a webcam camera scan (html5-qrcode).
 *   3. Voice — operator dictates / pastes a phrase, the regex
 *      parser proposes an action + parameters, operator
 *      confirms + dispatches.
 *
 * Designed for phone-shaped viewports: every input stacks
 * full-width on narrow screens.
 */

import { useEffect, useMemo, useRef, useState } from "react";
import { Html5Qrcode } from "html5-qrcode";

import { ApiError } from "@/api/client";
import {
  ScanResolveOut,
  useScanCount,
  useScanIssue,
  useScanReceive,
  useScanResolve,
  useVoiceExecute,
  useVoiceParse,
  VoiceProposedAction,
} from "@/api/queries";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { useToast } from "@/components/ui/toaster";


type Tab = "resolve" | "receive" | "issue" | "count" | "voice";

const TABS: { key: Tab; label: string }[] = [
  { key: "resolve", label: "Resolve" },
  { key: "receive", label: "Receive" },
  { key: "issue", label: "Issue" },
  { key: "count", label: "Count" },
  { key: "voice", label: "Voice" },
];


export function ScanPage() {
  const [tab, setTab] = useState<Tab>("resolve");
  return (
    <section className="space-y-4">
      <header>
        <h1 className="text-2xl font-semibold text-slate-900">Scan & voice</h1>
        <p className="text-sm text-slate-500">
          Floor-friendly workflows that drive the same backend
          endpoints as the desktop pages. Works on a phone via
          the camera scan button.
        </p>
      </header>

      <div className="flex flex-wrap gap-2">
        {TABS.map((t) => (
          <button
            key={t.key}
            onClick={() => setTab(t.key)}
            className={`rounded-full px-3 py-1 text-sm font-medium transition ${
              tab === t.key
                ? "bg-slate-900 text-white"
                : "bg-slate-100 text-slate-700 hover:bg-slate-200"
            }`}
          >
            {t.label}
          </button>
        ))}
      </div>

      <div className="rounded-lg border border-slate-200 bg-white p-4 shadow-sm">
        {tab === "resolve" && <ResolveTab />}
        {tab === "receive" && <ReceiveTab />}
        {tab === "issue" && <IssueTab />}
        {tab === "count" && <CountTab />}
        {tab === "voice" && <VoiceTab />}
      </div>
    </section>
  );
}


// ---------------------------------------------------------------------------
// Webcam scan helper — wraps html5-qrcode in a self-contained component.
// ---------------------------------------------------------------------------


function CameraScanButton({
  onScan,
  label = "Scan",
}: {
  onScan: (text: string) => void;
  label?: string;
}) {
  const [active, setActive] = useState(false);
  const elemId = useMemo(() => `qr-reader-${Math.random().toString(36).slice(2, 8)}`, []);
  const scannerRef = useRef<Html5Qrcode | null>(null);
  const toast = useToast();

  async function start() {
    setActive(true);
    setTimeout(async () => {
      try {
        const scanner = new Html5Qrcode(elemId);
        scannerRef.current = scanner;
        await scanner.start(
          { facingMode: "environment" },
          { fps: 10, qrbox: { width: 240, height: 240 } },
          (decoded) => {
            onScan(decoded);
            void stop();
          },
          () => undefined,
        );
      } catch (err) {
        toast.error("Camera not available — paste / type the code instead.");
        setActive(false);
      }
    }, 50);
  }

  async function stop() {
    try {
      if (scannerRef.current?.isScanning) {
        await scannerRef.current.stop();
      }
      scannerRef.current?.clear();
    } catch {
      /* no-op */
    } finally {
      scannerRef.current = null;
      setActive(false);
    }
  }

  useEffect(() => () => { void stop(); /* cleanup on unmount */ }, []);

  return (
    <div>
      {!active && (
        <Button variant="outline" size="sm" onClick={start}>
          📷 {label}
        </Button>
      )}
      {active && (
        <div className="space-y-2">
          <div id={elemId} className="overflow-hidden rounded border border-slate-300" style={{ width: "100%", maxWidth: 320 }} />
          <Button variant="ghost" size="sm" onClick={stop}>Stop scan</Button>
        </div>
      )}
    </div>
  );
}


// ---------------------------------------------------------------------------
// Resolve tab
// ---------------------------------------------------------------------------


function ResolveTab() {
  const [code, setCode] = useState("");
  const resolve = useScanResolve();
  const [result, setResult] = useState<ScanResolveOut | null>(null);
  const toast = useToast();

  async function onResolve(c: string) {
    const trimmed = c.trim().toUpperCase();
    if (!trimmed) return;
    setCode(trimmed);
    try {
      const out = await resolve.mutateAsync({ code: trimmed });
      setResult(out);
    } catch (err) {
      setResult(null);
      if ((err as ApiError).status === 404) toast.error("Unknown code.");
      else toast.errorFromApi(err);
    }
  }

  return (
    <div className="space-y-3">
      <div className="flex flex-col gap-2 sm:flex-row sm:items-end">
        <Field label="QR / scan code">
          <Input
            value={code}
            onChange={(e) => setCode(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter") void onResolve(code);
            }}
            placeholder="ABC23456"
            className="uppercase"
          />
        </Field>
        <Button onClick={() => onResolve(code)} disabled={resolve.isPending || !code}>
          {resolve.isPending ? "Resolving…" : "Resolve"}
        </Button>
        <CameraScanButton onScan={(t) => void onResolve(t)} />
      </div>

      {result && (
        <div className="rounded border border-slate-200 bg-slate-50 p-3 text-sm">
          <div className="flex items-baseline justify-between">
            <strong>{result.label ?? result.code}</strong>
            <span className="rounded bg-slate-200 px-2 py-0.5 text-xs font-medium text-slate-700">
              {result.kind}
            </span>
          </div>
          <pre className="mt-2 overflow-x-auto rounded bg-white p-2 text-xs">
            {JSON.stringify(result.context, null, 2)}
          </pre>
        </div>
      )}
    </div>
  );
}


// ---------------------------------------------------------------------------
// Receive tab
// ---------------------------------------------------------------------------


function ReceiveTab() {
  const toast = useToast();
  const receive = useScanReceive();
  const [location, setLocation] = useState("");
  const [variant, setVariant] = useState("");
  const [qty, setQty] = useState("");
  const [uom, setUom] = useState("KG");
  const [cost, setCost] = useState("");
  const [lot, setLot] = useState("");

  async function onSubmit() {
    if (!location || !variant || !qty || !uom) {
      toast.error("Fill location, variant, qty, and UoM.");
      return;
    }
    try {
      await receive.mutateAsync({
        location_code: location, variant_code: variant,
        qty, primary_uom_code: uom,
        unit_cost: cost || undefined,
        lot_code: lot || undefined,
      });
      toast.success(`Received ${qty} ${uom} of ${variant} at ${location}.`);
      setQty(""); setCost(""); setLot("");
    } catch (err) {
      if ((err as ApiError).status === 400) toast.error((err as ApiError).message);
      else toast.errorFromApi(err);
    }
  }

  return (
    <div className="space-y-3">
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
        <CodeField label="Location code" value={location} onChange={setLocation} />
        <CodeField label="Variant code" value={variant} onChange={setVariant} />
        <Field label="Qty">
          <Input value={qty} onChange={(e) => setQty(e.target.value)} inputMode="decimal" />
        </Field>
        <Field label="UoM (e.g. KG, PCS)">
          <Input value={uom} onChange={(e) => setUom(e.target.value.toUpperCase())} />
        </Field>
        <Field label="Unit cost (optional)">
          <Input value={cost} onChange={(e) => setCost(e.target.value)} inputMode="decimal" />
        </Field>
        <CodeField label="Lot code (optional)" value={lot} onChange={setLot} />
      </div>
      <div className="flex justify-end">
        <Button onClick={onSubmit} disabled={receive.isPending}>
          {receive.isPending ? "Receiving…" : "Receive stock"}
        </Button>
      </div>
    </div>
  );
}


function IssueTab() {
  const toast = useToast();
  const issue = useScanIssue();
  const [mr, setMr] = useState("");
  const [line, setLine] = useState("1");
  const [qty, setQty] = useState("");
  const [lot, setLot] = useState("");

  async function onSubmit() {
    if (!mr || !line || !qty) {
      toast.error("Fill request number, line, and qty.");
      return;
    }
    try {
      await issue.mutateAsync({
        material_request_number: mr,
        line_no: Number(line),
        qty,
        lot_code: lot || undefined,
      });
      toast.success(`Issued ${qty} against ${mr} line ${line}.`);
      setQty("");
      setLot("");
    } catch (err) {
      if ((err as ApiError).status === 400 || (err as ApiError).status === 409) {
        toast.error((err as ApiError).message);
      } else toast.errorFromApi(err);
    }
  }

  return (
    <div className="space-y-3">
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
        <CodeField label="Material request #" value={mr} onChange={setMr} />
        <Field label="Line #">
          <Input value={line} onChange={(e) => setLine(e.target.value)} inputMode="numeric" />
        </Field>
        <Field label="Qty">
          <Input value={qty} onChange={(e) => setQty(e.target.value)} inputMode="decimal" />
        </Field>
        <CodeField label="Lot code (optional)" value={lot} onChange={setLot} />
      </div>
      <div className="flex justify-end">
        <Button onClick={onSubmit} disabled={issue.isPending}>
          {issue.isPending ? "Issuing…" : "Issue stock"}
        </Button>
      </div>
    </div>
  );
}


function CountTab() {
  const toast = useToast();
  const count = useScanCount();
  const [sc, setSc] = useState("");
  const [location, setLocation] = useState("");
  const [variant, setVariant] = useState("");
  const [counted, setCounted] = useState("");
  const [uom, setUom] = useState("KG");
  const [lot, setLot] = useState("");

  async function onSubmit() {
    if (!sc || !location || !variant || !counted) {
      toast.error("Fill count #, location, variant, and counted qty.");
      return;
    }
    try {
      await count.mutateAsync({
        stock_count_number: sc,
        location_code: location,
        variant_code: variant,
        counted_qty: counted,
        primary_uom_code: uom,
        lot_code: lot || undefined,
      });
      toast.success(`Counted ${counted} ${uom} of ${variant}.`);
      setCounted("");
      setLot("");
    } catch (err) {
      if ((err as ApiError).status === 400) toast.error((err as ApiError).message);
      else toast.errorFromApi(err);
    }
  }

  return (
    <div className="space-y-3">
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
        <CodeField label="Stock count #" value={sc} onChange={setSc} />
        <CodeField label="Location code" value={location} onChange={setLocation} />
        <CodeField label="Variant code" value={variant} onChange={setVariant} />
        <Field label="Counted qty">
          <Input value={counted} onChange={(e) => setCounted(e.target.value)} inputMode="decimal" />
        </Field>
        <Field label="UoM">
          <Input value={uom} onChange={(e) => setUom(e.target.value.toUpperCase())} />
        </Field>
        <CodeField label="Lot code (optional)" value={lot} onChange={setLot} />
      </div>
      <div className="flex justify-end">
        <Button onClick={onSubmit} disabled={count.isPending}>
          {count.isPending ? "Saving…" : "Save count"}
        </Button>
      </div>
    </div>
  );
}


// ---------------------------------------------------------------------------
// Voice tab — parse → confirm → execute.
// ---------------------------------------------------------------------------


function VoiceTab() {
  const toast = useToast();
  const parse = useVoiceParse();
  const exec = useVoiceExecute();
  const [transcript, setTranscript] = useState("");
  const [proposed, setProposed] = useState<VoiceProposedAction | null>(null);
  const [paramsJson, setParamsJson] = useState("");
  const [listening, setListening] = useState(false);

  // Optional browser Web Speech API for live mic input. Falls back
  // to typing / pasting the transcript when unsupported (Safari mobile).
  // SpeechRecognition isn't in lib.dom for every TS version, so we
  // structurally type the bits we use.
  type _SR = { lang: string; continuous: boolean; interimResults: boolean;
               onresult: ((ev: { results: { [i: number]: { [j: number]: { transcript: string } } } }) => void) | null;
               onerror: (() => void) | null;
               onend: (() => void) | null;
               start: () => void; stop: () => void };
  const recognitionRef = useRef<_SR | null>(null);

  async function onParse(text?: string) {
    const t = (text ?? transcript).trim();
    if (!t) return;
    try {
      const out = await parse.mutateAsync({ transcript: t });
      setProposed(out);
      setParamsJson(JSON.stringify(out.parameters, null, 2));
    } catch (err) {
      toast.errorFromApi(err);
    }
  }

  async function onExecute() {
    if (!proposed?.action) return;
    let parameters: Record<string, unknown>;
    try {
      parameters = JSON.parse(paramsJson);
    } catch {
      toast.error("Parameters JSON is malformed.");
      return;
    }
    try {
      await exec.mutateAsync({ action: proposed.action, parameters });
      toast.success(`${proposed.action} dispatched.`);
      setProposed(null);
      setTranscript("");
      setParamsJson("");
    } catch (err) {
      if ((err as ApiError).status === 400 || (err as ApiError).status === 409) {
        toast.error((err as ApiError).message);
      } else toast.errorFromApi(err);
    }
  }

  function toggleMic() {
    // eslint-disable-next-line @typescript-eslint/no-explicit-any
    const w = window as any;
    const SR: (new () => _SR) | undefined =
      w.SpeechRecognition || w.webkitSpeechRecognition;
    if (!SR) {
      toast.error("Live speech recognition not supported in this browser.");
      return;
    }
    if (listening) {
      recognitionRef.current?.stop();
      setListening(false);
      return;
    }
    const recog: _SR = new SR();
    recog.lang = "en-IN";
    recog.continuous = false;
    recog.interimResults = false;
    recog.onresult = (ev) => {
      const text = ev.results[0][0].transcript;
      setTranscript(text);
      void onParse(text);
    };
    recog.onerror = () => setListening(false);
    recog.onend = () => setListening(false);
    recog.start();
    recognitionRef.current = recog;
    setListening(true);
  }

  return (
    <div className="space-y-3">
      <Field label="Transcript">
        <textarea
          className="w-full rounded border border-slate-300 p-2 text-sm"
          rows={3}
          value={transcript}
          onChange={(e) => setTranscript(e.target.value)}
          placeholder="e.g. receive 30 KG of YRN-30s-V1 at BIN-A"
        />
      </Field>
      <div className="flex flex-wrap items-center gap-2">
        <Button onClick={() => void onParse()} disabled={!transcript || parse.isPending}>
          {parse.isPending ? "Parsing…" : "Parse"}
        </Button>
        <Button variant="outline" onClick={toggleMic}>
          🎤 {listening ? "Stop listening" : "Speak"}
        </Button>
        <span className="text-xs text-slate-500">
          Grammar: <code>receive / issue / count</code> + nouns. The
          parser is rule-based — say it cleanly!
        </span>
      </div>

      {proposed && (
        <div
          className={`rounded border p-3 text-sm ${
            proposed.action
              ? "border-emerald-200 bg-emerald-50"
              : "border-rose-200 bg-rose-50"
          }`}
        >
          <div className="mb-2 flex items-baseline justify-between">
            <div>
              Proposed action:{" "}
              <strong>{proposed.action ?? "—"}</strong>{" "}
              <span className="text-xs text-slate-500">
                (confidence {Math.round(proposed.confidence * 100)}%)
              </span>
            </div>
          </div>
          {proposed.error && <p className="text-xs text-rose-700">{proposed.error}</p>}
          {proposed.needs.length > 0 && (
            <p className="text-xs text-rose-700">
              Missing fields: {proposed.needs.join(", ")}
            </p>
          )}
          {proposed.action && (
            <>
              <Field label="Parameters (editable JSON)">
                <textarea
                  className="w-full rounded border border-slate-300 p-2 text-xs font-mono"
                  rows={6}
                  value={paramsJson}
                  onChange={(e) => setParamsJson(e.target.value)}
                />
              </Field>
              <div className="mt-2 flex justify-end gap-2">
                <Button variant="ghost" size="sm" onClick={() => { setProposed(null); setParamsJson(""); }}>
                  Discard
                </Button>
                <Button size="sm" onClick={onExecute} disabled={exec.isPending}>
                  {exec.isPending ? "Executing…" : "Confirm + execute"}
                </Button>
              </div>
            </>
          )}
        </div>
      )}
    </div>
  );
}


// ---------------------------------------------------------------------------
// Shared form bits
// ---------------------------------------------------------------------------


function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <label className="block text-sm">
      <span className="mb-1 block font-medium text-slate-700">{label}</span>
      {children}
    </label>
  );
}


function CodeField({
  label,
  value,
  onChange,
}: {
  label: string;
  value: string;
  onChange: (v: string) => void;
}) {
  return (
    <Field label={label}>
      <div className="flex gap-1">
        <Input
          value={value}
          onChange={(e) => onChange(e.target.value)}
          className="font-mono uppercase"
        />
        <CameraScanButton onScan={(t) => onChange(t.toUpperCase())} label="" />
      </div>
    </Field>
  );
}
