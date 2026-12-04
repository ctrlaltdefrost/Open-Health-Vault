import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import { applyDocumentTheme } from "@modelcontextprotocol/ext-apps";
import { useApp, useHostStyles } from "@modelcontextprotocol/ext-apps/react";
import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  Line,
  LineChart,
  ReferenceLine,
  XAxis,
  YAxis,
} from "recharts";
import {
  Activity,
  AlertTriangle,
  Calendar,
  CheckCircle2,
  ClipboardList,
  FileText,
  HeartPulse,
  Pill,
  Plus,
  RefreshCw,
  Scale,
  Search,
  Sparkles,
  Target,
  TrendingDown,
} from "lucide-react";

import { Badge } from "./components/ui/badge";
import { Button } from "./components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "./components/ui/card";
import {
  ChartConfig,
  ChartContainer,
  ChartLegend,
  ChartLegendContent,
  ChartTooltip,
  ChartTooltipContent,
} from "./components/ui/chart";
import { Input } from "./components/ui/input";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "./components/ui/table";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "./components/ui/tabs";

const glycemicConfig = {
  glucose: { label: "Serum / Fasting Glucose (mg/dL)", color: "var(--chart-1)" },
  eag: { label: "90-Day eAG (mg/dL)", color: "var(--chart-6)" },
} satisfies ChartConfig;

const lipidConfig = {
  current: { label: "Current", color: "var(--chart-5)" },
  phase1: { label: "Phase 1 Target", color: "var(--chart-3)" },
  optimal: { label: "Optimal Goal", color: "var(--chart-2)" },
} satisfies ChartConfig;

const weightConfig = {
  weight: { label: "Weight (lbs)", color: "var(--chart-4)" },
} satisfies ChartConfig;

const bpConfig = {
  systolic: { label: "Systolic (mmHg)", color: "var(--chart-1)" },
  diastolic: { label: "Diastolic (mmHg)", color: "var(--chart-2)" },
} satisfies ChartConfig;

const cgmAgpConfig = {
  p90_30d: { label: "30d 90th %ile", color: "var(--chart-3)" },
  median30d: { label: "30-Day Median", color: "var(--chart-1)" },
  median7d: { label: "Last 7-Day Median", color: "var(--chart-2)" },
} satisfies ChartConfig;

const cgmWeeklyConfig = {
  mean: { label: "Weekly Mean Glucose (mg/dL)", color: "var(--chart-6)" },
  tir180: { label: "Time-in-Range 70–180 (%)", color: "var(--chart-2)" },
} satisfies ChartConfig;

function extractStructuredContent(result: any): any {
  if (!result || typeof result !== "object") return null;
  if (result.structuredContent && typeof result.structuredContent === "object") {
    return result.structuredContent;
  }
  if (result.structured_content && typeof result.structured_content === "object") {
    return result.structured_content;
  }
  return null;
}

function computeGoalProgress(g: any): {
  pct: number;
  atPhase1: boolean;
  atOptimal: boolean;
  gapText: string;
} {
  const cur = g?.current_num;
  const base = g?.baseline_num;
  const p1 = g?.phase1_target ?? 0;
  const opt = g?.optimal_target ?? 0;
  const unit = g?.unit ?? "";
  if (cur === null || cur === undefined) {
    return { pct: 8, atPhase1: false, atOptimal: false, gapText: "Pending lab/vital reading" };
  }
  if (g?.direction === "lower_is_better") {
    const atP1 = cur <= p1;
    const atOpt = cur <= opt;
    const start = base && base > cur ? base : Math.max(cur * 1.18, opt * 1.35);
    const denom = Math.max(start - opt, 1);
    const rawPct = ((start - cur) / denom) * 100;
    const pct = atOpt ? 100 : Math.max(10, Math.min(96, Math.round(rawPct)));
    const diffP1 = +(cur - p1).toFixed(1);
    const diffOpt = +(cur - opt).toFixed(1);
    const gapText = atOpt
      ? `Optimal goal met (${cur} ${unit})`
      : atP1
      ? `Phase 1 met! -${diffOpt} ${unit} to optimal (${opt})`
      : `-${diffP1} ${unit} to Phase 1 (${p1} ${unit})`;
    return { pct, atPhase1: atP1, atOptimal: atOpt, gapText };
  } else {
    const atP1 = cur >= p1;
    const atOpt = cur >= opt;
    const start = base && base < cur ? base : Math.min(cur * 0.85, opt * 0.65);
    const denom = Math.max(opt - start, 1);
    const rawPct = ((cur - start) / denom) * 100;
    const pct = atOpt ? 100 : Math.max(12, Math.min(96, Math.round(rawPct)));
    const diffP1 = +(p1 - cur).toFixed(1);
    const diffOpt = +(opt - cur).toFixed(1);
    const gapText = atOpt
      ? `Optimal goal met (${cur} ${unit})`
      : atP1
      ? `Phase 1 met! +${diffOpt} ${unit} to optimal (${opt})`
      : `+${diffP1} ${unit} to Phase 1 (${p1} ${unit})`;
    return { pct, atPhase1: atP1, atOptimal: atOpt, gapText };
  }
}

class AppErrorBoundary extends React.Component<
  { children: React.ReactNode },
  { error: Error | null }
> {
  constructor(props: { children: React.ReactNode }) {
    super(props);
    this.state = { error: null };
  }
  static getDerivedStateFromError(error: Error) {
    return { error };
  }
  render() {
    if (this.state.error) {
      return (
        <div className="p-6 space-y-2 bg-background text-foreground">
          <div className="flex items-center gap-2 text-rose-400 font-semibold text-sm">
            <AlertTriangle className="w-4 h-4" />
            HealthVault UI Render Error
          </div>
          <pre className="text-xs font-mono whitespace-pre-wrap text-muted-foreground">
            {this.state.error.message}
          </pre>
        </div>
      );
    }
    return this.props.children;
  }
}

function HealthVaultApp() {
  const [payload, setPayload] = useState<any>(null);
  const [activeTab, setActiveTab] = useState<string>("overview");
  const [hostTheme, setHostTheme] = useState<"dark" | "light">("dark");
  const [statusMsg, setStatusMsg] = useState<string>("Connecting to HealthVault…");
  const [labQuery, setLabQuery] = useState<string>("");
  const [labCategory, setLabCategory] = useState<string>("All");
  const [showCheckIn, setShowCheckIn] = useState<boolean>(false);
  const [wInput, setWInput] = useState<string>("");
  const [glucInput, setGlucInput] = useState<string>("");
  const [sysInput, setSysInput] = useState<string>("");
  const [diaInput, setDiaInput] = useState<string>("");
  const [saving, setSaving] = useState<boolean>(false);
  const [editingGoal, setEditingGoal] = useState<string | null>(null);
  const [editP1, setEditP1] = useState<string>("");
  const [editOpt, setEditOpt] = useState<string>("");
  const [cgmOffsetStr, setCgmOffsetStr] = useState<string>("0");

  const toolInputSeenRef = useRef<boolean>(false);
  const toolResultSeenRef = useRef<boolean>(false);
  const fallbackAttemptedRef = useRef<boolean>(false);

  const fetchSnapshot = useCallback(async (instance: any, tab = "overview") => {
    try {
      setStatusMsg("Loading HealthVault SQLite records…");
      const res = await instance.callServerTool({
        name: "open_health_vault",
        arguments: { tab },
      });
      const sc = extractStructuredContent(res);
      if (sc) {
        setPayload(sc);
        if (sc.activeTab) setActiveTab(sc.activeTab);
        return;
      }
    } catch (err: any) {
      setStatusMsg(`Unable to reach HealthVault MCP server: ${err?.message || "check MCP server status"}`);
    }
  }, []);

  const { app, isConnected, error: connectError } = useApp({
    appInfo: { name: "HealthVault", version: "2.2.0" },
    capabilities: {},
    onAppCreated: (instance) => {
      instance.ontoolinput = ({ arguments: args }: any = {}) => {
        toolInputSeenRef.current = true;
        if (args?.tab) setActiveTab(args.tab);
        setStatusMsg("Reading HealthVault SQLite snapshot…");
      };
      instance.ontoolresult = (result: any) => {
        toolResultSeenRef.current = true;
        const sc = extractStructuredContent(result);
        if (sc && sc.snapshot) {
          setPayload(sc);
          if (sc.activeTab) setActiveTab(sc.activeTab);
        } else if (!fallbackAttemptedRef.current) {
          fallbackAttemptedRef.current = true;
          fetchSnapshot(instance, "overview");
        }
      };
      instance.addEventListener("hostcontextchanged", (ctx: any) => {
        if (ctx?.theme === "dark" || ctx?.theme === "light") {
          setHostTheme(ctx.theme);
        }
      });
    },
  });

  useHostStyles(app, app?.getHostContext());

  useEffect(() => {
    document.documentElement.classList.toggle("dark", hostTheme === "dark");
    applyDocumentTheme(hostTheme);
  }, [hostTheme]);

  useEffect(() => {
    const winSnap = (window as any).__HEALTH_VAULT_STANDALONE__;
    if (winSnap && !payload) {
      setPayload(winSnap);
      return;
    }
    if (connectError && winSnap) {
      setPayload(winSnap);
    }
  }, [connectError, payload]);

  useEffect(() => {
    if (!isConnected || !app) return;
    const ctx = app.getHostContext();
    if (ctx?.theme === "dark" || ctx?.theme === "light") {
      setHostTheme(ctx.theme);
    }
    const timer = setTimeout(() => {
      if (!toolInputSeenRef.current && !toolResultSeenRef.current && !fallbackAttemptedRef.current) {
        fallbackAttemptedRef.current = true;
        fetchSnapshot(app, "overview");
      }
    }, 850);
    return () => clearTimeout(timer);
  }, [isConnected, app, fetchSnapshot]);

  // Keep ALL hooks above conditional early returns
  const snap = payload?.snapshot || {};
  const allLabs: any[] = snap.allLabs || [];
  const insights: any[] = snap.insights || [];

  const categories = useMemo(
    () => ["All", ...Array.from(new Set(allLabs.map((r: any) => r.category)))],
    [allLabs]
  );

  const filteredLabs = useMemo(() => {
    const q = labQuery.toLowerCase().trim();
    return allLabs.filter(
      (r: any) =>
        (labCategory === "All" || r.category === labCategory) &&
        (!q ||
          (r.canonical_label || "").toLowerCase().includes(q) ||
          (r.notes || "").toLowerCase().includes(q) ||
          (r.panel_name || "").toLowerCase().includes(q))
    );
  }, [allLabs, labCategory, labQuery]);

  const openDoctorSheet = () => {
    setActiveTab((prev) => (prev === "doctor_sheet" ? "overview" : "doctor_sheet"));
  };

  const handleSaveCheckIn = async () => {
    setSaving(true);
    try {
      const args: Record<string, any> = { note: "Logged from HealthVault UI" };
      if (wInput.trim()) args.weight_lbs = parseFloat(wInput);
      if (glucInput.trim()) args.glucose_mgdl = parseFloat(glucInput);
      if (sysInput.trim()) args.systolic_mmhg = parseInt(sysInput, 10);
      if (diaInput.trim()) args.diastolic_mmhg = parseInt(diaInput, 10);

      if (isConnected && app) {
        const res: any = await app.callServerTool({ name: "log_quick_reading", arguments: args });
        const sc = extractStructuredContent(res);
        if (sc) setPayload(sc);
      } else if (typeof window !== "undefined" && window.location?.protocol.startsWith("http")) {
        const r = await fetch("/api/checkin", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(args),
        });
        const sc = await r.json();
        if (sc?.snapshot) setPayload(sc);
      }
      setShowCheckIn(false);
      setWInput("");
      setGlucInput("");
      setSysInput("");
      setDiaInput("");
    } finally {
      setSaving(false);
    }
  };

  const handleSaveGoal = async (code: string) => {
    setSaving(true);
    try {
      const args = {
        metric_code: code,
        phase1_target: parseFloat(editP1),
        optimal_target: parseFloat(editOpt),
      };
      if (isConnected && app) {
        const res: any = await app.callServerTool({ name: "update_health_goal", arguments: args });
        const sc = extractStructuredContent(res);
        if (sc) setPayload(sc);
      } else if (typeof window !== "undefined" && window.location?.protocol.startsWith("http")) {
        const r = await fetch("/api/goal", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(args),
        });
        const sc = await r.json();
        if (sc?.snapshot) setPayload(sc);
      }
      setEditingGoal(null);
    } finally {
      setSaving(false);
    }
  };

  if (!payload) {
    return (
      <div className="min-h-[200px] p-6 bg-background text-foreground flex items-center justify-between gap-4">
        <div className="flex items-center gap-2.5 text-sm text-muted-foreground">
          <HeartPulse className="w-4 h-4 animate-pulse text-emerald-400" />
          <span>{statusMsg}</span>
        </div>
        {app && (
          <Button size="sm" variant="outline" onClick={() => fetchSnapshot(app, "overview")} className="gap-1.5 text-xs">
            <RefreshCw className="w-3.5 h-3.5" />
            Reload
          </Button>
        )}
      </div>
    );
  }

  if (payload.mode === "query") {
    const cols: string[] = payload.columns || [];
    const rows: any[] = payload.rows || [];
    return (
      <div className="p-4 space-y-3 bg-background text-foreground">
        <Card>
          <CardHeader className="pb-2">
            <div className="flex items-center justify-between">
              <CardTitle className="text-base">{payload.title || "HealthVault SQL Query"}</CardTitle>
              <Badge variant="secondary">{rows.length} rows</Badge>
            </div>
            <CardDescription className="font-mono text-xs">{payload.sql}</CardDescription>
          </CardHeader>
          <CardContent>
            <Table>
              <TableHeader>
                <TableRow>
                  {cols.map((c) => (
                    <TableHead key={c}>{c}</TableHead>
                  ))}
                </TableRow>
              </TableHeader>
              <TableBody>
                {rows.map((r, idx) => (
                  <TableRow key={idx}>
                    {cols.map((c) => (
                      <TableCell key={c} className="font-mono text-xs">
                        {String(r[c] ?? "—")}
                      </TableCell>
                    ))}
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </CardContent>
        </Card>
      </div>
    );
  }

  const goals: any[] = snap.goals || [];
  const goalMap = Object.fromEntries(goals.map((g) => [g.metric_code, g]));
  const charts = snap.charts || {};
  const kpis = snap.kpis || {};
  const lv = kpis.latestVital || {};
  const cgm = snap.cgm || null;
  const prof = snap.profile || {};

  const calOffset = Number.isFinite(parseFloat(cgmOffsetStr)) ? parseFloat(cgmOffsetStr) : 0;
  const cgmMean7 = cgm?.stats7d?.mean ? +(Number(cgm.stats7d.mean) + calOffset).toFixed(1) : null;
  const cgmGmi7 = cgmMean7 !== null ? +(3.31 + 0.02392 * cgmMean7).toFixed(2) : cgm?.stats7d?.gmi;
  const cgmMean14 = cgm?.stats14d?.mean ? +(Number(cgm.stats14d.mean) + calOffset * 0.5).toFixed(1) : null;
  const cgmGmi14 = cgmMean14 !== null ? +(3.31 + 0.02392 * cgmMean14).toFixed(2) : cgm?.stats14d?.gmi;
  const agpDisplaySeries = (cgm?.agpSeries || []).map((pt: any) => ({
    ...pt,
    median7d: +(Number(pt.median7d || 0) + calOffset).toFixed(1),
  }));
  const weeklyDisplaySeries = (cgm?.weeklySeries || []).map((pt: any, idx: number, arr: any[]) => ({
    ...pt,
    mean: idx === arr.length - 1 ? +(Number(pt.mean || 0) + calOffset).toFixed(1) : pt.mean,
  }));

  const wGoal = goalMap["weight_lbs"] || { phase1_target: 185, optimal_target: 175 };
  const a1cProg = computeGoalProgress(goalMap["hba1c"] || { current_num: kpis.hba1c?.latest_num ?? null, phase1_target: 6.0, optimal_target: 5.6, direction: "lower_is_better", unit: "%" });
  const wProg = computeGoalProgress(wGoal);
  const ldlProg = computeGoalProgress(goalMap["ldl_c"] || { current_num: kpis.ldl_c?.latest_num ?? null, phase1_target: 115, optimal_target: 100, direction: "lower_is_better", unit: "mg/dL" });

  // Dynamic Y-axis bounds for weight & glucose
  const wVals = (charts.weightSeries || []).map((x: any) => Number(x.weight)).concat([wGoal.phase1_target, wGoal.optimal_target]).filter((n: number) => Number.isFinite(n) && n > 0);
  const wMin = wVals.length ? Math.floor(Math.min(...wVals) - 10) : 140;
  const wMax = wVals.length ? Math.ceil(Math.max(...wVals) + 10) : 260;

  const gVals = (charts.glycemicSeries || []).flatMap((x: any) => [Number(x.glucose), Number(x.eag)]).filter((n: number) => Number.isFinite(n) && n > 0);
  const gMax = gVals.length ? Math.max(160, Math.ceil(Math.max(...gVals) + 20)) : 220;

  // Dynamic 1-Page Doctor Sheet comparative columns (earliest major panel vs latest major panel)
  const dateCounts: Record<string, number> = {};
  for (const r of allLabs) {
    dateCounts[r.collected_date] = (dateCounts[r.collected_date] || 0) + 1;
  }
  const majorDates = Object.keys(dateCounts).filter((d) => dateCounts[d] >= 3).sort();
  const allSortedDates = Object.keys(dateCounts).sort();
  const latestPanelDt = majorDates[majorDates.length - 1] || allSortedDates[allSortedDates.length - 1] || "Latest";
  const priorPanelDt = majorDates.length >= 2 ? majorDates[majorDates.length - 2] : allSortedDates.length >= 2 ? allSortedDates[0] : null;

  const priorLabMap: Record<string, string> = {};
  const latestPanelMap: Record<string, string> = {};
  for (const r of allLabs) {
    if (priorPanelDt && r.collected_date === priorPanelDt && !priorLabMap[r.canonical_code]) {
      priorLabMap[r.canonical_code] = r.value_text;
    }
    if (r.collected_date === latestPanelDt && !latestPanelMap[r.canonical_code]) {
      latestPanelMap[r.canonical_code] = r.value_text;
    }
  }

  const sheetPriorityCodes = [
    "hba1c", "eag", "glucose", "chol_total", "ldl_c", "hdl_c", "triglycerides", "non_hdl_c",
    "apob", "lpa", "hs_crp", "creatinine", "egfr", "uacr", "bun", "tsh", "vitamin_d", "psa",
    "testosterone_total", "alt", "ast", "alk_phos", "hemoglobin", "wbc", "platelets",
  ];
  const latestByCode: Record<string, any> = {};
  for (const r of snap.latestLabs || []) {
    latestByCode[r.canonical_code] = r;
  }
  const sheetLabRows = sheetPriorityCodes
    .filter((c) => latestByCode[c])
    .map((c) => {
      const lr = latestByCode[c];
      return {
        code: c,
        label: lr.canonical_label || c,
        prior: priorPanelDt ? priorLabMap[c] || "—" : null,
        latest: latestPanelMap[c] || lr.latest_value_text || "—",
        range: lr.ref_range_text || "—",
        flag: lr.flag || "Normal",
      };
    });

  const nextAppt = (snap.appointments || [])[0] || null;
  const outOfRangeCount = (snap.latestLabs || []).filter((r: any) => r.flag !== "Normal").length;

  return (
    <div className="min-h-screen bg-background text-foreground p-4 md:p-5 space-y-4">
      {/* Top Header */}
      <div className="hv-no-print flex flex-wrap items-center justify-between gap-3 pb-3 border-b border-border">
        <div className="space-y-0.5">
          <div className="flex items-center gap-2">
            <HeartPulse className="w-5 h-5 text-emerald-400" />
            <h1 className="text-lg font-bold tracking-tight">
              HealthVault · Personal Biomarker &amp; CGM Command Deck
            </h1>
            <Badge variant="outline" className="border-emerald-500/40 text-emerald-400 text-[11px]">
              {prof.height_display ? `${prof.height_display} · ` : ""}Local SQLite
            </Badge>
          </div>
          <p className="text-xs text-muted-foreground">
            {prof.full_name || "Local Vault"}
            {prof.smoking_status ? ` · ${prof.smoking_status}` : ""}
            {` · ${allLabs.length} lab results`}
            {nextAppt ? ` · Next Visit: ${nextAppt.scheduled_date} (${nextAppt.facility})` : ""}
          </p>
        </div>
        <div className="flex items-center gap-2">
          <Button size="sm" variant="outline" onClick={() => setShowCheckIn((v) => !v)} className="gap-1.5 text-xs">
            <Plus className="w-3.5 h-3.5" />
            Log Weight / Glucose / BP
          </Button>
          <Button size="sm" onClick={openDoctorSheet} className="gap-1.5 text-xs bg-emerald-600 hover:bg-emerald-500 text-white">
            <FileText className="w-3.5 h-3.5" />
            {activeTab === "doctor_sheet" ? "Back to Dashboard" : "1-Page Doctor Sheet"}
          </Button>
        </div>
      </div>

      {/* Empty Vault Onboarding Hint */}
      {allLabs.length === 0 && (snap.vitals || []).length === 0 && (
        <Card className="hv-no-print border-emerald-500/40 bg-emerald-950/10">
          <CardHeader className="pb-2">
            <CardTitle className="text-sm text-emerald-400">Your Private HealthVault Is Ready</CardTitle>
            <CardDescription className="text-xs">
              Drop your bloodwork PDFs, portal screenshots, C-CDA XML, or CGM CSV into <code>inbox/</code> and ask your AI agent:{" "}
              <strong>&quot;Import my labs from inbox/ into HealthVault and explain what&apos;s going on and how to improve my numbers.&quot;</strong>
            </CardDescription>
          </CardHeader>
        </Card>
      )}

      {/* Quick Check-In Drawer */}
      {showCheckIn && (
        <Card className="hv-no-print border-emerald-500/40 bg-emerald-950/10">
          <CardHeader className="py-3">
            <CardTitle className="text-sm">Quick Check-In (Updates Charts &amp; Doctor Sheet Live)</CardTitle>
          </CardHeader>
          <CardContent className="pb-3">
            <div className="grid grid-cols-2 md:grid-cols-5 gap-2.5 items-end">
              <div>
                <label className="text-[11px] text-muted-foreground">Weight (lbs)</label>
                <Input placeholder="e.g. 195.0" value={wInput} onChange={(e) => setWInput(e.target.value)} />
              </div>
              <div>
                <label className="text-[11px] text-muted-foreground">Glucose (mg/dL)</label>
                <Input placeholder="e.g. 102" value={glucInput} onChange={(e) => setGlucInput(e.target.value)} />
              </div>
              <div>
                <label className="text-[11px] text-muted-foreground">Systolic BP</label>
                <Input placeholder="e.g. 118" value={sysInput} onChange={(e) => setSysInput(e.target.value)} />
              </div>
              <div>
                <label className="text-[11px] text-muted-foreground">Diastolic BP</label>
                <Input placeholder="e.g. 76" value={diaInput} onChange={(e) => setDiaInput(e.target.value)} />
              </div>
              <Button disabled={saving} onClick={handleSaveCheckIn} className="bg-emerald-600 hover:bg-emerald-500 text-white">
                {saving ? "Saving…" : "Save Reading"}
              </Button>
            </div>
          </CardContent>
        </Card>
      )}

      {/* Top KPI + Target Strip */}
      <div className="hv-no-print grid grid-cols-2 lg:grid-cols-4 gap-3">
        <Card className="py-3">
          <CardContent className="px-4 py-0 space-y-1.5">
            <div className="flex items-center justify-between text-xs text-muted-foreground">
              <span>HbA1c / Glucose</span>
              <Badge variant="outline" className="text-[10px] border-emerald-500/40 text-emerald-400">
                {kpis.hba1c?.latest_date || kpis.glucose?.latest_date || "Glycemic"}
              </Badge>
            </div>
            <div className="flex items-baseline gap-2">
              <span className="text-2xl font-extrabold font-mono text-emerald-400">
                {kpis.hba1c?.latest_value_text || kpis.glucose?.latest_value_text || "—"}
              </span>
              {kpis.eag?.latest_num && <span className="text-xs text-muted-foreground">eAG {Math.round(kpis.eag.latest_num)}</span>}
            </div>
            <div className="h-1.5 w-full rounded-full bg-secondary overflow-hidden">
              <div className="h-full bg-emerald-500 rounded-full" style={{ width: `${a1cProg.pct}%` }} />
            </div>
            <p className="text-[11px] text-muted-foreground">
              {cgm ? (
                <>
                  14d GMI: <strong>{cgmGmi14}%</strong> · 7d GMI: <strong className="text-emerald-400">{cgmGmi7}%</strong>
                </>
              ) : (
                a1cProg.gapText
              )}
            </p>
          </CardContent>
        </Card>

        <Card className="py-3">
          <CardContent className="px-4 py-0 space-y-1.5">
            <div className="flex items-center justify-between text-xs text-muted-foreground">
              <span>Weight {prof.height_display ? `(${prof.height_display})` : ""}</span>
              <Scale className="w-3.5 h-3.5 text-violet-400" />
            </div>
            <div className="flex items-baseline gap-2">
              <span className="text-2xl font-extrabold font-mono text-violet-400">
                {lv.weight_lbs ? `${Number(lv.weight_lbs).toFixed(1)}` : "—"}
              </span>
              <span className="text-xs text-muted-foreground">{lv.bmi ? `lbs (BMI ${lv.bmi})` : "lbs"}</span>
            </div>
            <div className="h-1.5 w-full rounded-full bg-secondary overflow-hidden">
              <div className="h-full bg-violet-500 rounded-full" style={{ width: `${wProg.pct}%` }} />
            </div>
            <p className="text-[11px] text-muted-foreground">
              Phase 1: <strong>{wGoal.phase1_target} lbs</strong> → Goal: <strong>{wGoal.optimal_target} lbs</strong>
            </p>
          </CardContent>
        </Card>

        <Card className="py-3">
          <CardContent className="px-4 py-0 space-y-1.5">
            <div className="flex items-center justify-between text-xs text-muted-foreground">
              <span>LDL / Non-HDL</span>
              <Target className="w-3.5 h-3.5 text-amber-400" />
            </div>
            <div className="flex items-baseline gap-2">
              <span className="text-2xl font-extrabold font-mono text-amber-400">
                {kpis.ldl_c?.latest_num !== undefined && kpis.ldl_c?.latest_num !== null
                  ? `${Math.round(kpis.ldl_c.latest_num)} / ${kpis.non_hdl_c?.latest_num ? Math.round(kpis.non_hdl_c.latest_num) : "—"}`
                  : "—"}
              </span>
              <span className="text-xs text-muted-foreground">mg/dL</span>
            </div>
            <div className="h-1.5 w-full rounded-full bg-secondary overflow-hidden">
              <div className="h-full bg-amber-500 rounded-full" style={{ width: `${ldlProg.pct}%` }} />
            </div>
            <p className="text-[11px] text-muted-foreground">{ldlProg.gapText}</p>
          </CardContent>
        </Card>

        <Card className="py-3">
          <CardContent className="px-4 py-0 space-y-1.5">
            <div className="flex items-center justify-between text-xs text-muted-foreground">
              <span>Blood Pressure</span>
              <Badge variant="outline" className="text-[10px] border-emerald-500/40 text-emerald-400">
                {outOfRangeCount} flagged labs
              </Badge>
            </div>
            <div className="flex items-baseline gap-2">
              <span className="text-2xl font-extrabold font-mono text-emerald-400">
                {lv.bp_display?.replace(" mmHg", "") || "—"}
              </span>
              <span className="text-xs text-muted-foreground">mmHg</span>
            </div>
            <div className="h-1.5 w-full rounded-full bg-secondary overflow-hidden">
              <div
                className="h-full bg-emerald-500 rounded-full"
                style={{ width: lv.systolic_mmhg && lv.systolic_mmhg <= 120 ? "100%" : "72%" }}
              />
            </div>
            <p className="text-[11px] text-muted-foreground">Target &lt; 120/80 mmHg</p>
          </CardContent>
        </Card>
      </div>

      {/* Main Tabs */}
      <Tabs value={activeTab} onValueChange={setActiveTab} className="space-y-3">
        <TabsList className="hv-no-print flex flex-wrap h-auto gap-1">
          <TabsTrigger value="overview">Charts &amp; Targets</TabsTrigger>
          <TabsTrigger value="insights">
            What&apos;s Going On &amp; Plan ({insights.length})
          </TabsTrigger>
          {cgm && (
            <TabsTrigger value="cgm">
              CGM ({(cgm.totalReadings / 1000).toFixed(1)}k)
            </TabsTrigger>
          )}
          <TabsTrigger value="goals">Goal Tracker ({goals.length})</TabsTrigger>
          <TabsTrigger value="labs">All Labs ({allLabs.length})</TabsTrigger>
          <TabsTrigger value="regimen">Daily Regimen</TabsTrigger>
          <TabsTrigger value="timeline">Visits &amp; Vitals</TabsTrigger>
          <TabsTrigger value="doctor_sheet">1-Page Doctor Sheet</TabsTrigger>
        </TabsList>

        {/* TAB 1: CHARTS & TARGETS */}
        <TabsContent value="overview" className="space-y-4">
          {insights.length > 0 && (
            <Card className="border-emerald-500/30 bg-emerald-950/10 py-3">
              <CardContent className="px-4 py-0 flex flex-wrap items-center justify-between gap-3">
                <div className="space-y-0.5 text-xs">
                  <div className="font-bold text-emerald-400 flex items-center gap-1.5">
                    <ClipboardList className="w-4 h-4" />
                    Plain-English Breakdown Ready: {insights[0].title}
                  </div>
                  <div className="text-muted-foreground line-clamp-2">{insights[0].what_is_happening}</div>
                </div>
                <Button size="sm" variant="outline" onClick={() => setActiveTab("insights")} className="text-xs h-7">
                  Open Action Plan ({insights.length})
                </Button>
              </CardContent>
            </Card>
          )}

          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            <Card>
              <CardHeader className="pb-2">
                <div className="flex items-center justify-between">
                  <CardTitle className="text-sm font-semibold flex items-center gap-1.5">
                    <TrendingDown className="w-4 h-4 text-cyan-400" />
                    Glucose &amp; 90-Day eAG Trajectory vs. Target
                  </CardTitle>
                  <Badge variant="secondary" className="font-mono text-[10px]">
                    Goal &lt; 115 mg/dL
                  </Badge>
                </div>
                <CardDescription className="text-xs">
                  Chronological serum glucose and A1c-derived average glucose vs. Phase 1 target
                </CardDescription>
              </CardHeader>
              <CardContent>
                <ChartContainer config={glycemicConfig} className="h-[220px] w-full">
                  <AreaChart data={charts.glycemicSeries || []} margin={{ top: 10, right: 14, left: 0, bottom: 0 }}>
                    <defs>
                      <linearGradient id="fillGluc" x1="0" y1="0" x2="0" y2="1">
                        <stop offset="5%" stopColor="var(--color-glucose)" stopOpacity={0.35} />
                        <stop offset="95%" stopColor="var(--color-glucose)" stopOpacity={0.02} />
                      </linearGradient>
                    </defs>
                    <CartesianGrid vertical={false} strokeDasharray="3 3" />
                    <XAxis dataKey="stage" tickLine={false} axisLine={false} tickMargin={8} />
                    <YAxis domain={[70, gMax]} tickLine={false} axisLine={false} width={36} />
                    <ChartTooltip content={<ChartTooltipContent />} />
                    <ReferenceLine y={115} stroke="#10b981" strokeDasharray="5 4" label={{ value: "Goal 115", position: "insideTopRight", fill: "#10b981", fontSize: 10 }} />
                    <Area type="monotone" dataKey="glucose" stroke="var(--color-glucose)" strokeWidth={2.5} fill="url(#fillGluc)" />
                    <Line type="monotone" dataKey="eag" stroke="var(--color-eag)" strokeWidth={2} dot={{ r: 4 }} />
                  </AreaChart>
                </ChartContainer>
              </CardContent>
            </Card>

            <Card>
              <CardHeader className="pb-2">
                <div className="flex items-center justify-between">
                  <CardTitle className="text-sm font-semibold flex items-center gap-1.5">
                    <Sparkles className="w-4 h-4 text-amber-400" />
                    Lipid Panel: Current vs. Phase 1 &amp; Optimal Targets
                  </CardTitle>
                  <Badge variant="secondary" className="font-mono text-[10px]">
                    mg/dL
                  </Badge>
                </div>
                <CardDescription className="text-xs">
                  Side-by-side comparison against Phase 1 and Optimal cardiovascular targets (HDL goal is higher ↑)
                </CardDescription>
              </CardHeader>
              <CardContent>
                <ChartContainer config={lipidConfig} className="h-[220px] w-full">
                  <BarChart data={charts.lipidSeries || []} margin={{ top: 10, right: 10, left: 0, bottom: 0 }}>
                    <CartesianGrid vertical={false} strokeDasharray="3 3" />
                    <XAxis dataKey="metric" tickLine={false} axisLine={false} tickMargin={8} />
                    <YAxis tickLine={false} axisLine={false} width={36} />
                    <ChartTooltip content={<ChartTooltipContent />} />
                    <ChartLegend content={<ChartLegendContent />} />
                    <Bar dataKey="current" fill="var(--color-current)" radius={[4, 4, 0, 0]} />
                    <Bar dataKey="phase1" fill="var(--color-phase1)" radius={[4, 4, 0, 0]} />
                    <Bar dataKey="optimal" fill="var(--color-optimal)" radius={[4, 4, 0, 0]} />
                  </BarChart>
                </ChartContainer>
              </CardContent>
            </Card>

            <Card>
              <CardHeader className="pb-2">
                <div className="flex items-center justify-between">
                  <CardTitle className="text-sm font-semibold flex items-center gap-1.5">
                    <Scale className="w-4 h-4 text-violet-400" />
                    Weight Progress &amp; Two-Stage Milestones
                  </CardTitle>
                  <Badge variant="secondary" className="font-mono text-[10px]">
                    {wGoal.phase1_target} → {wGoal.optimal_target} lbs
                  </Badge>
                </div>
                <CardDescription className="text-xs">
                  Longitudinal weight trend vs. Phase 1 (-10% metabolic milestone) and long-term goal
                </CardDescription>
              </CardHeader>
              <CardContent>
                <ChartContainer config={weightConfig} className="h-[220px] w-full">
                  <AreaChart data={charts.weightSeries || []} margin={{ top: 12, right: 14, left: 0, bottom: 0 }}>
                    <defs>
                      <linearGradient id="fillWeight" x1="0" y1="0" x2="0" y2="1">
                        <stop offset="5%" stopColor="var(--color-weight)" stopOpacity={0.32} />
                        <stop offset="95%" stopColor="var(--color-weight)" stopOpacity={0.02} />
                      </linearGradient>
                    </defs>
                    <CartesianGrid vertical={false} strokeDasharray="3 3" />
                    <XAxis dataKey="label" tickLine={false} axisLine={false} tickMargin={8} />
                    <YAxis domain={[wMin, wMax]} tickLine={false} axisLine={false} width={38} />
                    <ChartTooltip content={<ChartTooltipContent />} />
                    <ReferenceLine y={wGoal.phase1_target} stroke="#f59e0b" strokeDasharray="5 4" label={{ value: `Phase 1: ${wGoal.phase1_target}`, position: "insideTopRight", fill: "#f59e0b", fontSize: 10 }} />
                    <ReferenceLine y={wGoal.optimal_target} stroke="#10b981" strokeDasharray="5 4" label={{ value: `Goal: ${wGoal.optimal_target}`, position: "insideBottomRight", fill: "#10b981", fontSize: 10 }} />
                    <Area type="monotone" dataKey="weight" stroke="var(--color-weight)" strokeWidth={2.5} fill="url(#fillWeight)" dot={{ r: 4 }} />
                  </AreaChart>
                </ChartContainer>
              </CardContent>
            </Card>

            <Card>
              <CardHeader className="pb-2">
                <div className="flex items-center justify-between">
                  <CardTitle className="text-sm font-semibold flex items-center gap-1.5">
                    <Activity className="w-4 h-4 text-emerald-400" />
                    Blood Pressure Trend vs. &lt;120/80 Target
                  </CardTitle>
                  <Badge variant="outline" className="border-emerald-500/40 text-emerald-400 text-[10px]">
                    {lv.bp_display || "BP"}
                  </Badge>
                </div>
                <CardDescription className="text-xs">
                  Resting systolic and diastolic trend against ACC/AHA &lt;120/80 mmHg guideline
                </CardDescription>
              </CardHeader>
              <CardContent>
                <ChartContainer config={bpConfig} className="h-[220px] w-full">
                  <LineChart data={charts.bpSeries || []} margin={{ top: 12, right: 14, left: 0, bottom: 0 }}>
                    <CartesianGrid vertical={false} strokeDasharray="3 3" />
                    <XAxis dataKey="label" tickLine={false} axisLine={false} tickMargin={8} />
                    <YAxis domain={[60, 155]} tickLine={false} axisLine={false} width={36} />
                    <ChartTooltip content={<ChartTooltipContent />} />
                    <ReferenceLine y={120} stroke="#3b82f6" strokeDasharray="4 4" label={{ value: "Sys 120", position: "insideTopRight", fill: "#60a5fa", fontSize: 10 }} />
                    <ReferenceLine y={80} stroke="#10b981" strokeDasharray="4 4" label={{ value: "Dia 80", position: "insideBottomRight", fill: "#34d399", fontSize: 10 }} />
                    <Line type="monotone" dataKey="systolic" stroke="var(--color-systolic)" strokeWidth={2.5} dot={{ r: 4 }} />
                    <Line type="monotone" dataKey="diastolic" stroke="var(--color-diastolic)" strokeWidth={2.5} dot={{ r: 4 }} />
                  </LineChart>
                </ChartContainer>
              </CardContent>
            </Card>
          </div>

          {(snap.appointments || []).length > 0 && (
            <Card>
              <CardHeader className="pb-2">
                <CardTitle className="text-sm flex items-center gap-1.5">
                  <Calendar className="w-4 h-4 text-emerald-400" />
                  Upcoming Appointments &amp; Lab Checkpoints
                </CardTitle>
              </CardHeader>
              <CardContent className="grid grid-cols-1 md:grid-cols-3 gap-3">
                {(snap.appointments || []).map((a: any) => (
                  <div key={a.appt_id} className="rounded-lg border border-border bg-secondary/30 p-3 space-y-1">
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-mono text-xs font-bold text-emerald-400">{a.scheduled_date}</span>
                      <Badge variant="outline" className="text-[10px]">
                        {(a.status || "").replace("_", " ")}
                      </Badge>
                    </div>
                    <div className="text-xs font-semibold">{a.facility}</div>
                    <div className="text-xs text-muted-foreground">{a.visit_type}</div>
                    {a.prep_instructions && <div className="text-[11px] text-amber-300/90 pt-1">Prep: {a.prep_instructions}</div>}
                  </div>
                ))}
              </CardContent>
            </Card>
          )}
        </TabsContent>

        {/* TAB 2: PLAIN-ENGLISH "WHAT'S GOING ON & ACTION PLAN" */}
        <TabsContent value="insights" className="space-y-3">
          <div className="rounded-lg border border-border bg-secondary/30 px-3.5 py-2.5 text-xs text-muted-foreground">
            <strong>Educational Summary Only:</strong> Plain-English explanations and lifestyle habits below are for learning and preparing for your doctor visit—not medical diagnosis or prescription advice. Always confirm medication or supplement changes with your clinician.
          </div>

          {insights.length === 0 ? (
            <Card>
              <CardContent className="p-6 text-xs text-muted-foreground">
                No action-plan cards yet. Ask your AI agent to analyze your imported labs and save plain-English insights into HealthVault.
              </CardContent>
            </Card>
          ) : (
            <div className="grid grid-cols-1 gap-3">
              {insights.map((ins: any) => (
                <Card key={ins.insight_id} className="py-3">
                  <CardContent className="px-4 py-0 space-y-2.5">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div>
                        <div className="text-[11px] uppercase tracking-wider text-muted-foreground">{ins.category}</div>
                        <h3 className="text-sm font-bold">{ins.title}</h3>
                      </div>
                      <Badge
                        variant="outline"
                        className={
                          ins.severity === "action_needed"
                            ? "border-rose-500/40 text-rose-400 text-[10px]"
                            : ins.severity === "watch"
                            ? "border-amber-500/40 text-amber-400 text-[10px]"
                            : "border-emerald-500/40 text-emerald-400 text-[10px]"
                        }
                      >
                        {(ins.severity || "review").replace("_", " ")}
                      </Badge>
                    </div>

                    <div className="rounded-md bg-secondary/40 p-2.5 text-xs space-y-1">
                      <div className="font-semibold text-cyan-400">What&apos;s Going On</div>
                      <div className="text-foreground/90 whitespace-pre-line">{ins.what_is_happening}</div>
                    </div>

                    <div className="rounded-md bg-emerald-950/20 border border-emerald-500/20 p-2.5 text-xs space-y-1">
                      <div className="font-semibold text-emerald-400">Practical Steps to Improve It</div>
                      <div className="text-foreground/90 whitespace-pre-line">{ins.action_steps}</div>
                    </div>

                    {ins.doctor_questions && (
                      <div className="text-xs text-amber-300/90 pt-0.5">
                        <strong>Ask Your Doctor:</strong> {ins.doctor_questions}
                      </div>
                    )}
                  </CardContent>
                </Card>
              ))}
            </div>
          )}
        </TabsContent>

        {/* TAB 3: CGM ANALYTICS */}
        {cgm && (
          <TabsContent value="cgm" className="space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-border bg-secondary/30 px-3 py-2 text-xs">
              <div className="text-muted-foreground">
                <strong>CGM Calibration Offset (Optional):</strong> If your current OTC sensor reads consistently lower or higher than a steady-state fingerstick meter, enter the offset (e.g. <code>24</code> or <code>-20</code>) to preview fingerstick-adjusted curves.
              </div>
              <div className="flex items-center gap-2">
                <span className="text-[11px] text-muted-foreground">Offset (mg/dL):</span>
                <Input value={cgmOffsetStr} onChange={(e) => setCgmOffsetStr(e.target.value)} className="w-20 h-7 text-xs font-mono" />
              </div>
            </div>

            <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
              <Card className="py-3">
                <CardContent className="px-4 py-0 space-y-1">
                  <div className="text-xs text-muted-foreground">Last 7 Days GMI</div>
                  <div className="text-2xl font-extrabold font-mono text-emerald-400">{cgmGmi7}%</div>
                  <div className="text-[11px] text-muted-foreground">
                    Mean <strong>{cgmMean7} mg/dL</strong>
                  </div>
                </CardContent>
              </Card>
              <Card className="py-3">
                <CardContent className="px-4 py-0 space-y-1">
                  <div className="text-xs text-muted-foreground">Last 14 Days GMI &amp; Mean</div>
                  <div className="text-2xl font-extrabold font-mono text-cyan-400">{cgmGmi14}%</div>
                  <div className="text-[11px] text-muted-foreground">
                    Mean <strong>{cgmMean14} mg/dL</strong> · CV {cgm.stats14d?.cv}%
                  </div>
                </CardContent>
              </Card>
              <Card className="py-3">
                <CardContent className="px-4 py-0 space-y-1">
                  <div className="text-xs text-muted-foreground">14-Day Time-in-Range (70–180)</div>
                  <div className="text-2xl font-extrabold font-mono text-emerald-400">{cgm.stats14d?.tir180}%</div>
                  <div className="text-[11px] text-muted-foreground">ADA clinical target &gt;70%</div>
                </CardContent>
              </Card>
              <Card className="py-3">
                <CardContent className="px-4 py-0 space-y-1">
                  <div className="text-xs text-muted-foreground">7-Day Tight Range (70–140)</div>
                  <div className="text-2xl font-extrabold font-mono text-violet-400">{cgm.stats7d?.tir140}%</div>
                  <div className="text-[11px] text-muted-foreground">{cgm.totalReadings.toLocaleString()} total readings</div>
                </CardContent>
              </Card>
            </div>

            <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
              <Card>
                <CardHeader className="pb-2">
                  <CardTitle className="text-sm font-semibold">24-Hour Clock Profile (AGP): 30d vs. 7d</CardTitle>
                  <CardDescription className="text-xs">
                    Identifies post-meal spike windows and early-morning hepatic Dawn Phenomenon
                  </CardDescription>
                </CardHeader>
                <CardContent>
                  <ChartContainer config={cgmAgpConfig} className="h-[230px] w-full">
                    <LineChart data={agpDisplaySeries} margin={{ top: 12, right: 14, left: 0, bottom: 0 }}>
                      <CartesianGrid vertical={false} strokeDasharray="3 3" />
                      <XAxis dataKey="hour" tickLine={false} axisLine={false} tickMargin={8} />
                      <YAxis domain={[65, 220]} tickLine={false} axisLine={false} width={36} />
                      <ChartTooltip content={<ChartTooltipContent />} />
                      <ChartLegend content={<ChartLegendContent />} />
                      <ReferenceLine y={140} stroke="#10b981" strokeDasharray="5 4" label={{ value: "Tight 140", position: "insideTopRight", fill: "#10b981", fontSize: 10 }} />
                      <Line isAnimationActive={false} type="monotone" dataKey="p90_30d" stroke="var(--color-p90_30d)" strokeWidth={1.5} strokeDasharray="4 3" dot={false} />
                      <Line isAnimationActive={false} type="monotone" dataKey="median30d" stroke="var(--color-median30d)" strokeWidth={2} dot={{ r: 3 }} />
                      <Line isAnimationActive={false} type="monotone" dataKey="median7d" stroke="var(--color-median7d)" strokeWidth={2.75} dot={{ r: 4 }} />
                    </LineChart>
                  </ChartContainer>
                </CardContent>
              </Card>

              <Card>
                <CardHeader className="pb-2">
                  <CardTitle className="text-sm font-semibold">Week-by-Week Mean Glucose</CardTitle>
                  <CardDescription className="text-xs">
                    {cgm.activeDays} active sensor days ({cgm.firstDate} → {cgm.lastDate})
                  </CardDescription>
                </CardHeader>
                <CardContent>
                  <ChartContainer config={cgmWeeklyConfig} className="h-[230px] w-full">
                    <AreaChart data={weeklyDisplaySeries} margin={{ top: 12, right: 14, left: 0, bottom: 0 }}>
                      <defs>
                        <linearGradient id="fillCgmWk" x1="0" y1="0" x2="0" y2="1">
                          <stop offset="5%" stopColor="var(--color-mean)" stopOpacity={0.35} />
                          <stop offset="95%" stopColor="var(--color-mean)" stopOpacity={0.02} />
                        </linearGradient>
                      </defs>
                      <CartesianGrid vertical={false} strokeDasharray="3 3" />
                      <XAxis dataKey="week" tickLine={false} axisLine={false} tickMargin={8} />
                      <YAxis domain={[80, 190]} tickLine={false} axisLine={false} width={36} />
                      <ChartTooltip content={<ChartTooltipContent />} />
                      <ReferenceLine y={115} stroke="#10b981" strokeDasharray="5 4" label={{ value: "Goal 115", position: "insideBottomRight", fill: "#10b981", fontSize: 10 }} />
                      <Area isAnimationActive={false} type="monotone" dataKey="mean" stroke="var(--color-mean)" strokeWidth={2.5} fill="url(#fillCgmWk)" dot={{ r: 3.5 }} />
                    </AreaChart>
                  </ChartContainer>
                </CardContent>
              </Card>
            </div>
          </TabsContent>
        )}

        {/* TAB 4: GOAL TRACKER */}
        <TabsContent value="goals" className="space-y-3">
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
            {goals.map((g: any) => {
              const prog = computeGoalProgress(g);
              const isEditing = editingGoal === g.metric_code;
              return (
                <Card key={g.metric_code} className="py-3">
                  <CardContent className="px-4 py-0 space-y-2">
                    <div className="flex items-start justify-between gap-2">
                      <div>
                        <div className="text-xs text-muted-foreground">{g.category}</div>
                        <div className="text-sm font-bold flex items-center gap-1.5">
                          {g.label}
                          {prog.atPhase1 && <CheckCircle2 className="w-3.5 h-3.5 text-emerald-400" />}
                        </div>
                      </div>
                      <Button
                        size="sm"
                        variant="ghost"
                        className="h-6 px-2 text-[11px]"
                        onClick={() => {
                          if (isEditing) {
                            setEditingGoal(null);
                          } else {
                            setEditingGoal(g.metric_code);
                            setEditP1(String(g.phase1_target));
                            setEditOpt(String(g.optimal_target));
                          }
                        }}
                      >
                        {isEditing ? "Cancel" : "Edit Target"}
                      </Button>
                    </div>

                    <div className="grid grid-cols-3 gap-2 text-xs bg-secondary/40 rounded-md p-2 font-mono">
                      <div>
                        <div className="text-[10px] text-muted-foreground font-sans">Current</div>
                        <div className="font-bold text-sm">
                          {g.current_num !== null && g.current_num !== undefined ? `${g.current_num} ${g.unit}` : "Pending"}
                        </div>
                      </div>
                      <div>
                        <div className="text-[10px] text-muted-foreground font-sans">Phase 1 Goal</div>
                        <div className="font-semibold text-amber-400">
                          {g.direction === "higher_is_better" ? "≥ " : "< "}
                          {g.phase1_target} {g.unit}
                        </div>
                      </div>
                      <div>
                        <div className="text-[10px] text-muted-foreground font-sans">Optimal</div>
                        <div className="font-semibold text-emerald-400">
                          {g.direction === "higher_is_better" ? "≥ " : "< "}
                          {g.optimal_target} {g.unit}
                        </div>
                      </div>
                    </div>

                    {isEditing && (
                      <div className="flex items-end gap-2 pt-1">
                        <div className="flex-1">
                          <label className="text-[10px] text-muted-foreground">Phase 1 ({g.unit})</label>
                          <Input value={editP1} onChange={(e) => setEditP1(e.target.value)} className="h-8 text-xs" />
                        </div>
                        <div className="flex-1">
                          <label className="text-[10px] text-muted-foreground">Optimal ({g.unit})</label>
                          <Input value={editOpt} onChange={(e) => setEditOpt(e.target.value)} className="h-8 text-xs" />
                        </div>
                        <Button size="sm" disabled={saving} onClick={() => handleSaveGoal(g.metric_code)} className="h-8 bg-emerald-600 hover:bg-emerald-500 text-white text-xs">
                          Save
                        </Button>
                      </div>
                    )}

                    <div className="space-y-1">
                      <div className="flex justify-between text-[11px]">
                        <span className="text-muted-foreground">Baseline: {g.baseline_label}</span>
                        <span className="font-medium text-emerald-400">{prog.gapText}</span>
                      </div>
                      <div className="h-2 w-full rounded-full bg-secondary overflow-hidden">
                        <div
                          className={`h-full rounded-full ${prog.atOptimal ? "bg-emerald-500" : prog.atPhase1 ? "bg-cyan-500" : "bg-amber-500"}`}
                          style={{ width: `${prog.pct}%` }}
                        />
                      </div>
                    </div>
                    <p className="text-[11px] text-muted-foreground">{g.notes}</p>
                  </CardContent>
                </Card>
              );
            })}
          </div>
        </TabsContent>

        {/* TAB 5: ALL LABS */}
        <TabsContent value="labs" className="space-y-3">
          <Card>
            <CardHeader className="pb-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="relative flex-1 min-w-[220px]">
                  <Search className="w-3.5 h-3.5 absolute left-2.5 top-2.5 text-muted-foreground" />
                  <Input
                    placeholder="Search biomarkers (e.g. LDL, A1c, Vitamin D, PSA, ALT)..."
                    value={labQuery}
                    onChange={(e) => setLabQuery(e.target.value)}
                    className="pl-8 h-8 text-xs"
                  />
                </div>
                <div className="flex flex-wrap gap-1">
                  {categories.map((c) => (
                    <Button
                      key={c}
                      size="sm"
                      variant={labCategory === c ? "default" : "outline"}
                      onClick={() => setLabCategory(c)}
                      className="h-7 px-2.5 text-[11px]"
                    >
                      {c}
                    </Button>
                  ))}
                </div>
              </div>
            </CardHeader>
            <CardContent>
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>Date</TableHead>
                    <TableHead>Category</TableHead>
                    <TableHead>Biomarker</TableHead>
                    <TableHead>Result</TableHead>
                    <TableHead>Reference Range</TableHead>
                    <TableHead>Status</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {filteredLabs.map((r: any, idx: number) => (
                    <TableRow key={idx}>
                      <TableCell className="font-mono text-xs">{r.collected_date}</TableCell>
                      <TableCell className="text-xs text-muted-foreground">{r.category}</TableCell>
                      <TableCell>
                        <div className="text-xs font-semibold">{r.canonical_label}</div>
                        {r.notes && <div className="text-[11px] text-muted-foreground">{r.notes}</div>}
                      </TableCell>
                      <TableCell className="font-mono text-xs font-bold">{r.value_text}</TableCell>
                      <TableCell className="font-mono text-xs text-muted-foreground">{r.ref_range_text}</TableCell>
                      <TableCell>
                        <Badge
                          variant="outline"
                          className={
                            r.flag === "Normal"
                              ? "border-emerald-500/40 text-emerald-400 text-[10px]"
                              : r.flag === "High"
                              ? "border-rose-500/40 text-rose-400 text-[10px]"
                              : "border-amber-500/40 text-amber-400 text-[10px]"
                          }
                        >
                          {r.flag}
                        </Badge>
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </CardContent>
          </Card>
        </TabsContent>

        {/* TAB 6: REGIMEN */}
        <TabsContent value="regimen" className="space-y-3">
          <Card>
            <CardHeader className="pb-2">
              <CardTitle className="text-sm flex items-center gap-1.5">
                <Pill className="w-4 h-4 text-emerald-400" />
                Active &amp; Held Medications, Supplements &amp; Devices
              </CardTitle>
            </CardHeader>
            <CardContent className="space-y-2.5">
              {(snap.regimen || []).length === 0 ? (
                <div className="text-xs text-muted-foreground">No medications or supplements logged yet.</div>
              ) : (
                (snap.regimen || []).map((m: any) => (
                  <div key={m.med_id} className="rounded-lg border border-border p-3 space-y-1">
                    <div className="flex items-center justify-between">
                      <span className="text-xs font-bold">{m.name}</span>
                      <Badge variant={m.status === "active" ? "default" : "secondary"} className="text-[10px]">
                        {m.status}
                      </Badge>
                    </div>
                    <div className="text-xs text-foreground/90">
                      {m.dose} {m.timing_instructions ? `· ${m.timing_instructions}` : ""}
                    </div>
                    {m.spacing_rule && <div className="text-[11px] text-amber-300/90">Spacing: {m.spacing_rule}</div>}
                    {m.clinical_notes && <div className="text-[11px] text-muted-foreground">{m.clinical_notes}</div>}
                  </div>
                ))
              )}
            </CardContent>
          </Card>
        </TabsContent>

        {/* TAB 7: VISITS & VITALS */}
        <TabsContent value="timeline" className="space-y-3">
          <Card>
            <CardHeader className="pb-2">
              <CardTitle className="text-sm">Clinic &amp; Home Vitals Log</CardTitle>
            </CardHeader>
            <CardContent>
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>Date</TableHead>
                    <TableHead>Source</TableHead>
                    <TableHead>BP</TableHead>
                    <TableHead>Pulse</TableHead>
                    <TableHead>Weight</TableHead>
                    <TableHead>BMI</TableHead>
                    <TableHead>Notes</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {(snap.vitals || []).map((v: any, i: number) => (
                    <TableRow key={i}>
                      <TableCell className="font-mono text-xs">{v.recorded_at?.slice(0, 10)}</TableCell>
                      <TableCell className="text-xs">{v.facility}</TableCell>
                      <TableCell className="font-mono text-xs font-bold">{v.bp_display || "—"}</TableCell>
                      <TableCell className="font-mono text-xs">{v.pulse_bpm ? `${v.pulse_bpm} bpm` : "—"}</TableCell>
                      <TableCell className="font-mono text-xs">
                        {v.weight_note || (v.weight_lbs ? `${v.weight_lbs} lbs` : "—")}
                      </TableCell>
                      <TableCell className="font-mono text-xs">{v.bmi ?? "—"}</TableCell>
                      <TableCell className="text-xs text-muted-foreground">{v.notes}</TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </CardContent>
          </Card>

          {(snap.encounters || []).length > 0 && (
            <Card>
              <CardHeader className="pb-2">
                <CardTitle className="text-sm">Encounter History</CardTitle>
              </CardHeader>
              <CardContent className="space-y-2.5">
                {(snap.encounters || []).map((e: any, i: number) => (
                  <div key={i} className="rounded-lg border border-border p-3 space-y-1">
                    <div className="flex items-center justify-between text-xs">
                      <span className="font-bold">
                        {e.encounter_date} · {e.facility}
                      </span>
                      <span className="text-muted-foreground">{e.provider}</span>
                    </div>
                    <div className="text-xs text-emerald-400">{e.diagnoses}</div>
                    <div className="text-[11px] text-muted-foreground">{e.summary_notes}</div>
                  </div>
                ))}
              </CardContent>
            </Card>
          )}
        </TabsContent>

        {/* TAB 8: 1-PAGE PRINTABLE DOCTOR SHEET */}
        <TabsContent value="doctor_sheet" className="space-y-3">
          <div className="hv-no-print flex flex-wrap items-center justify-between gap-2 rounded-lg border border-emerald-500/40 bg-emerald-950/20 px-4 py-2.5">
            <div className="text-xs">
              <strong className="text-emerald-400">1-Page Printable Physician Handout</strong>
              {nextAppt ? ` · Prepared for ${nextAppt.facility} (${nextAppt.scheduled_date})` : ""}
            </div>
            <div className="flex items-center gap-2">
              {typeof window !== "undefined" && (window.location?.protocol === "file:" || window.location?.protocol.startsWith("http")) && (
                <Button
                  size="sm"
                  variant="outline"
                  onClick={() => window.open("./doctor_visit_sheet.html", "_blank")}
                  className="h-8 text-xs"
                >
                  Open Standalone Print Tab
                </Button>
              )}
              <Button size="sm" onClick={() => window.print()} className="h-8 text-xs bg-emerald-600 hover:bg-emerald-500 text-white">
                Print / Save as 1-Page PDF
              </Button>
            </div>
          </div>

          <div className="hv-print-sheet mx-auto max-w-[860px] rounded-xl bg-white text-slate-900 p-6 shadow-xl border border-slate-300 space-y-3 text-[12px] leading-snug">
            <div className="flex items-start justify-between border-b-2 border-slate-900 pb-2">
              <div>
                <h2 className="text-lg font-extrabold text-slate-900">
                  {prof.full_name || "Patient"} — Longitudinal Clinical &amp; Lab Summary
                </h2>
                <div className="text-[11px] text-slate-600">
                  {nextAppt ? `Prepared for ${nextAppt.facility} (${nextAppt.scheduled_date})` : `Generated ${snap.generatedAt || ""}`}
                </div>
              </div>
              <div className="text-right text-[11px]">
                <div className="font-bold">
                  DOB: {prof.dob || "—"} {prof.sex ? `(${prof.sex})` : ""}
                </div>
                <div className="text-slate-600">Allergies: {prof.allergies || "None reported"}</div>
              </div>
            </div>

            <div className="grid grid-cols-2 md:grid-cols-4 gap-2 rounded-md bg-slate-50 border border-slate-200 p-2 text-[11px]">
              <div>
                <span className="block text-[9.5px] uppercase text-slate-500">Latest HbA1c</span>
                <strong className="font-mono text-xs">{kpis.hba1c?.latest_value_text || "—"}</strong>
              </div>
              <div>
                <span className="block text-[9.5px] uppercase text-slate-500">Latest BP</span>
                <strong className="font-mono text-xs">{lv.bp_display || "—"}</strong>
              </div>
              <div>
                <span className="block text-[9.5px] uppercase text-slate-500">Weight / Height</span>
                <strong className="font-mono text-xs">
                  {lv.weight_lbs ? `${lv.weight_lbs} lbs` : "—"} {prof.height_display ? `/ ${prof.height_display}` : ""}
                </strong>
              </div>
              <div>
                <span className="block text-[9.5px] uppercase text-slate-500">Tobacco Status</span>
                <strong className="text-xs">{prof.smoking_status || "—"}</strong>
              </div>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-12 gap-4 items-start">
              <div className="md:col-span-7">
                <div className="text-[11px] font-bold uppercase tracking-wider text-teal-700 border-b border-slate-300 pb-0.5 mb-1.5">
                  Key Laboratory Biomarkers
                </div>
                <table className="w-full border-collapse text-[11px]">
                  <thead>
                    <tr className="bg-slate-100 text-slate-600 text-[10px] uppercase">
                      <th className="text-left py-1 px-1.5">Biomarker</th>
                      {priorPanelDt && <th className="text-left py-1 px-1.5">{priorPanelDt}</th>}
                      <th className="text-left py-1 px-1.5">{latestPanelDt}</th>
                      <th className="text-left py-1 px-1.5">Ref Range</th>
                      <th className="text-left py-1 px-1.5">Flag</th>
                    </tr>
                  </thead>
                  <tbody>
                    {sheetLabRows.map((r) => (
                      <tr key={r.code} className="border-b border-slate-200">
                        <td className="py-1 px-1.5 font-semibold">{r.label}</td>
                        {priorPanelDt && <td className="py-1 px-1.5 font-mono text-[10.5px] text-slate-600">{r.prior}</td>}
                        <td className="py-1 px-1.5 font-mono text-[10.5px] font-bold">{r.latest}</td>
                        <td className="py-1 px-1.5 text-[10px] text-slate-500">{r.range}</td>
                        <td className="py-1 px-1.5">
                          <span
                            className={`inline-block px-1.5 py-0.5 rounded text-[9.5px] font-bold ${
                              r.flag === "High"
                                ? "bg-red-50 text-red-700"
                                : r.flag === "Low"
                                ? "bg-amber-50 text-amber-700"
                                : "bg-emerald-50 text-emerald-700"
                            }`}
                          >
                            {r.flag}
                          </span>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>

              <div className="md:col-span-5 space-y-2.5">
                {cgm && (
                  <div>
                    <div className="text-[11px] font-bold uppercase tracking-wider text-teal-700 border-b border-slate-300 pb-0.5 mb-1">
                      Continuous Glucose (CGM) Summary
                    </div>
                    <div className="bg-slate-50 border-l-3 border-teal-700 p-2 text-[10.5px]">
                      <strong>{cgm.totalReadings.toLocaleString()} readings ({cgm.firstDate} → {cgm.lastDate}):</strong>{" "}
                      14d Mean <strong>{cgmMean14} mg/dL</strong> (GMI <strong>{cgmGmi14}%</strong>), 7d Mean{" "}
                      <strong>{cgmMean7} mg/dL</strong>, Time-in-Range (70–180) <strong>{cgm.stats14d?.tir180}%</strong>.
                    </div>
                  </div>
                )}

                {insights.length > 0 && (
                  <div>
                    <div className="text-[11px] font-bold uppercase tracking-wider text-teal-700 border-b border-slate-300 pb-0.5 mb-1">
                      Key Findings &amp; Questions for Physician
                    </div>
                    <div className="space-y-1.5">
                      {insights.slice(0, 3).map((ins: any) => (
                        <div key={ins.insight_id} className="bg-slate-50 border-l-3 border-teal-700 p-2 text-[10.5px]">
                          <strong>{ins.title}:</strong> {ins.what_is_happening}
                          {ins.doctor_questions && (
                            <div className="mt-1 text-slate-700">
                              <em>Question:</em> {ins.doctor_questions}
                            </div>
                          )}
                        </div>
                      ))}
                    </div>
                  </div>
                )}

                <div>
                  <div className="text-[11px] font-bold uppercase tracking-wider text-teal-700 border-b border-slate-300 pb-0.5 mb-1">
                    Active Medications &amp; Supplements
                  </div>
                  <div className="space-y-1 text-[10.5px]">
                    {(snap.regimen || [])
                      .filter((m: any) => m.status === "active")
                      .map((m: any) => (
                        <div key={m.med_id} className="border-b border-slate-100 pb-1">
                          <strong>{m.name}</strong> —{" "}
                          <span className="text-slate-600">
                            {m.dose} {m.timing_instructions ? `(${m.timing_instructions})` : ""}
                          </span>
                        </div>
                      ))}
                  </div>
                </div>
              </div>
            </div>
          </div>
        </TabsContent>
      </Tabs>
    </div>
  );
}

const rootEl = document.getElementById("root");
if (rootEl) {
  createRoot(rootEl).render(
    <AppErrorBoundary>
      <HealthVaultApp />
    </AppErrorBoundary>
  );
}
