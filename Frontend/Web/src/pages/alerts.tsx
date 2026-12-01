import { useEffect, useState, type ReactNode } from "react";
import { useNavigate } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import {
  BatteryLow,
  BellOff,
  Check,
  ChevronUp,
  Clock,
  Route,
  TriangleAlert,
  WifiOff,
  type LucideIcon,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { useLiveBins } from "@/hooks/use-live-bins";
import { useLiveEvents } from "@/hooks/use-live-events";
import {
  acknowledgeAlert,
  ALERTS_QUERY_KEY,
  fetchActiveAlerts,
  fetchResolvedAlerts,
  resolveAlert,
  type Alert,
  type AlertType,
} from "@/lib/alerts";
import type { Bin } from "@/lib/bins";
import { formatRelativeTime } from "@/lib/relative-time";
import { STATUS_THEME } from "@/lib/theme";

type AlertsProps = {
  userId: string;
};

type Tab = "all" | "full" | "offline" | "battery" | "resolved";

// The backend defaults (Backend/app/status/engine.py). A bin can override them, but the live
// bin list does not carry per-bin thresholds, so the subtitle shows the defaults.
const DUE_THRESHOLD = 70;
const URGENT_THRESHOLD = 90;

// Most serious first. Within a type, newest first (the API already sorts by -created_at).
const TYPE_ORDER: Record<AlertType, number> = { urgent: 0, due: 1, offline: 2, battery: 3 };

type TypeTheme = {
  badge: string;
  icon: LucideIcon;
  color: string;
};

const BATTERY_COLOR = STATUS_THEME.filling.color;

const TYPE_THEME: Record<AlertType, TypeTheme> = {
  urgent: { badge: "Full · Urgent", icon: TriangleAlert, color: STATUS_THEME.urgent.color },
  due: { badge: "Full · Due", icon: ChevronUp, color: STATUS_THEME.due.color },
  offline: { badge: "Offline", icon: WifiOff, color: STATUS_THEME.offline.color },
  battery: { badge: "Low battery", icon: BatteryLow, color: BATTERY_COLOR },
};

const isFull = (alert: Alert) => alert.type === "due" || alert.type === "urgent";

// "2 hours", "15 minutes", "3 days" — how long a bin has been silent.
function formatDuration(iso: string | null, now: number) {
  if (!iso) return "a long time";
  const minutes = Math.max(0, Math.floor((now - new Date(iso).getTime()) / 60_000));
  const plural = (value: number, unit: string) => `${value} ${unit}${value === 1 ? "" : "s"}`;
  if (minutes < 60) return plural(minutes, "minute");
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return plural(hours, "hour");
  return plural(Math.floor(hours / 24), "day");
}

function describeAlert(alert: Alert, bin: Bin | undefined, now: number) {
  const name = bin?.name ?? alert.bin_id;
  const fill = bin?.last_fill;
  const battery = bin?.last_battery;
  const details: string[] = [alert.bin_id];
  let title: string;

  switch (alert.type) {
    case "urgent":
    case "due":
      title = fill != null ? `${name} is ${Math.round(fill)}% full` : `${name} needs collection`;
      details.push(
        alert.type === "urgent"
          ? `Above urgent level (${URGENT_THRESHOLD}%)`
          : `Above collection threshold (${DUE_THRESHOLD}%)`,
      );
      break;
    case "offline":
      title = `${name} stopped reporting`;
      details.push(`No data for ${formatDuration(bin?.last_seen_at ?? alert.created_at, now)}`);
      if (battery != null) details.push(`battery ${Math.round(battery)}%`);
      break;
    case "battery":
      title = battery != null ? `${name} battery at ${Math.round(battery)}%` : `${name} battery is low`;
      details.push("Replace or recharge soon");
      break;
  }

  return { title, subtitle: details.join(" · ") };
}

function TabButton({
  active,
  label,
  count,
  onClick,
}: {
  active: boolean;
  label: string;
  count: number;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      role="tab"
      aria-selected={active}
      onClick={onClick}
      className={`-mb-px flex shrink-0 items-center gap-2 border-b-2 px-3.5 pb-3 pt-1 text-sm transition-colors ${
        active
          ? "border-primary font-semibold text-slate-950"
          : "border-transparent text-slate-600 hover:text-slate-950"
      }`}
    >
      {label}
      <span
        className={`min-w-5 rounded-full px-1.5 py-0.5 text-center text-[11px] tabular-nums ${
          active ? "bg-slate-200 text-slate-800" : "bg-slate-100 text-slate-500"
        }`}
      >
        {count}
      </span>
    </button>
  );
}

function TypeBadge({ type }: { type: AlertType }) {
  const theme = TYPE_THEME[type];
  const Icon = theme.icon;
  return (
    <span
      className="inline-flex items-center gap-1.5 whitespace-nowrap rounded-full border px-2 py-0.5 text-xs font-medium text-slate-800"
      style={{
        borderColor: theme.color,
        backgroundColor: `color-mix(in srgb, ${theme.color} 8%, white)`,
      }}
    >
      <Icon className="size-3" style={{ color: theme.color }} />
      {theme.badge}
    </span>
  );
}

function AlertRow({
  alert,
  bin,
  now,
  userId,
  busy,
  onAcknowledge,
  onResolve,
}: {
  alert: Alert;
  bin: Bin | undefined;
  now: number;
  userId: string;
  busy: boolean;
  onAcknowledge: () => void;
  onResolve: () => void;
}) {
  const theme = TYPE_THEME[alert.type];
  const Icon = theme.icon;
  const { title, subtitle } = describeAlert(alert, bin, now);
  const isResolved = alert.state === "resolved";

  let actions: ReactNode;
  if (isResolved) {
    actions = (
      <span className="text-sm text-slate-500">
        Resolved {formatRelativeTime(alert.resolved_at, now)}
      </span>
    );
  } else {
    actions = (
      <>
        {alert.state === "acknowledged" ? (
          <span className="px-2 text-sm text-slate-500">
            {alert.acknowledged_by === userId ? "Acknowledged by you" : "Acknowledged"}
          </span>
        ) : (
          <Button variant="outline" className="rounded-lg font-semibold" disabled={busy} onClick={onAcknowledge}>
            Acknowledge
          </Button>
        )}
        <Button variant="outline" className="rounded-lg font-semibold" disabled={busy} onClick={onResolve}>
          <Check />
          Resolve
        </Button>
      </>
    );
  }

  return (
    <li className="grid grid-cols-[auto_1fr] items-center gap-x-4 gap-y-3 rounded-xl border border-slate-200 bg-white px-4 py-3.5 md:grid-cols-[auto_minmax(0,1fr)_9rem_8rem_auto]">
      <div
        className="flex size-10 items-center justify-center rounded-full"
        style={{
          color: theme.color,
          backgroundColor: `color-mix(in srgb, ${theme.color} 12%, white)`,
        }}
      >
        <Icon className="size-[18px]" />
      </div>
      <div className="min-w-0">
        <p className="truncate font-semibold text-slate-950">{title}</p>
        <p className="mt-0.5 truncate text-xs text-slate-500">{subtitle}</p>
      </div>
      <div className="col-start-2 flex flex-wrap items-center gap-x-4 gap-y-2 md:contents">
        <div>
          <TypeBadge type={alert.type} />
        </div>
        <span className="flex items-center gap-1.5 whitespace-nowrap text-sm text-slate-500">
          <Clock className="size-3.5" />
          <time dateTime={alert.created_at} title={new Date(alert.created_at).toLocaleString()}>
            {formatRelativeTime(alert.created_at, now)}
          </time>
        </span>
      </div>
      <div className="col-start-2 flex items-center gap-2 md:col-start-auto md:justify-end">{actions}</div>
    </li>
  );
}

const EMPTY_TEXT: Record<Tab, { title: string; body: string }> = {
  all: {
    title: "No alerts",
    body: "All bins are fine right now. New alerts show up here as soon as a bin needs attention.",
  },
  full: {
    title: "No full bins",
    body: `No bin is above the collection threshold (${DUE_THRESHOLD}%).`,
  },
  offline: {
    title: "No offline bins",
    body: "Every bin is reporting on schedule.",
  },
  battery: {
    title: "No low batteries",
    body: "No bin needs a battery change.",
  },
  resolved: {
    title: "No resolved alerts yet",
    body: "Alerts you resolve will be listed here.",
  },
};

function EmptyState({ tab }: { tab: Tab }) {
  const { title, body } = EMPTY_TEXT[tab];
  const Icon = tab === "resolved" ? Check : BellOff;
  return (
    <div className="flex flex-col items-center rounded-xl border border-dashed border-slate-200 bg-white px-4 py-14 text-center">
      <div className="flex size-12 items-center justify-center rounded-full bg-emerald-50 text-emerald-600">
        <Icon className="size-5" />
      </div>
      <p className="mt-4 font-semibold text-slate-950">{title}</p>
      <p className="mt-1 max-w-sm text-sm text-slate-500">{body}</p>
    </div>
  );
}

function Alerts({ userId }: AlertsProps) {
  const [tab, setTab] = useState<Tab>("all");
  const [now, setNow] = useState(() => Date.now());
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const { data: bins = [] } = useLiveBins();

  const activeQuery = useQuery({
    queryKey: [...ALERTS_QUERY_KEY, "active"],
    queryFn: fetchActiveAlerts,
  });
  const resolvedQuery = useQuery({
    queryKey: [...ALERTS_QUERY_KEY, "resolved"],
    queryFn: () => fetchResolvedAlerts(),
  });

  useEffect(() => {
    const intervalId = window.setInterval(() => setNow(Date.now()), 10_000);
    return () => window.clearInterval(intervalId);
  }, []);

  const reloadAlerts = () => void queryClient.invalidateQueries({ queryKey: ALERTS_QUERY_KEY });

  useLiveEvents((event) => {
    if (event.type === "alert_created" || event.type === "alert_updated") reloadAlerts();
  }, reloadAlerts);

  const action = useMutation({
    mutationFn: ({ alert, kind }: { alert: Alert; kind: "acknowledge" | "resolve" }) =>
      kind === "acknowledge" ? acknowledgeAlert(alert.id) : resolveAlert(alert.id),
    onSuccess: (_updated, { kind }) => {
      if (kind === "resolve") toast.success("Alert resolved");
    },
    onError: (error) => {
      toast.error(error instanceof Error ? error.message : "Unable to update this alert.");
    },
    onSettled: reloadAlerts,
  });

  const binsById = new Map(bins.map((bin) => [bin.id, bin]));
  const active = [...(activeQuery.data ?? [])].sort(
    (a, b) => TYPE_ORDER[a.type] - TYPE_ORDER[b.type],
  );
  const full = active.filter(isFull);
  const offline = active.filter((alert) => alert.type === "offline");
  const battery = active.filter((alert) => alert.type === "battery");
  const acknowledgedCount = active.filter((alert) => alert.state === "acknowledged").length;
  const resolved = resolvedQuery.data?.items ?? [];
  const resolvedTotal = resolvedQuery.data?.total ?? 0;

  const tabs: { id: Tab; label: string; items: Alert[]; count: number }[] = [
    { id: "all", label: "All", items: active, count: active.length },
    { id: "full", label: "Full", items: full, count: full.length },
    { id: "offline", label: "Offline", items: offline, count: offline.length },
    { id: "battery", label: "Low battery", items: battery, count: battery.length },
    { id: "resolved", label: "Resolved", items: resolved, count: resolvedTotal },
  ];
  const current = tabs.find((item) => item.id === tab) ?? tabs[0];
  const currentQuery = tab === "resolved" ? resolvedQuery : activeQuery;
  const busyId = action.isPending ? action.variables?.alert.id : undefined;

  return (
    <main className="mx-auto w-full max-w-[1440px] min-w-0 px-4 py-6 sm:px-6 sm:py-8 lg:px-8">
      <div className="mb-6 flex flex-col items-start justify-between gap-5 sm:flex-row sm:items-end">
        <div>
          <h1 className="text-3xl font-bold tracking-tight text-slate-950">Alerts</h1>
          <p className="mt-2 text-sm text-slate-500">
            {activeQuery.isPending
              ? "Loading alerts..."
              : `${active.length} active · ${acknowledgedCount} acknowledged`}
          </p>
        </div>
        <Button
          className="rounded-xl"
          disabled={full.length === 0}
          onClick={() => navigate("/routes")}
        >
          <Route />
          Plan route for full bins
        </Button>
      </div>

      <div role="tablist" aria-label="Alert type" className="mb-5 flex overflow-x-auto border-b border-slate-200">
        {tabs.map((item) => (
          <TabButton
            key={item.id}
            active={item.id === tab}
            label={item.label}
            count={item.count}
            onClick={() => setTab(item.id)}
          />
        ))}
      </div>

      {currentQuery.isPending ? (
        <div className="space-y-2" aria-busy="true">
          {Array.from({ length: 4 }, (_, index) => (
            <Skeleton key={index} className="h-[70px] rounded-xl" />
          ))}
        </div>
      ) : currentQuery.isError ? (
        <div className="rounded-xl border border-red-200 bg-red-50 px-4 py-6 text-center text-sm text-red-700">
          <p>{currentQuery.error.message || "Unable to load alerts."}</p>
          <Button variant="outline" className="mt-3 rounded-lg" onClick={() => void currentQuery.refetch()}>
            Try again
          </Button>
        </div>
      ) : current.items.length === 0 ? (
        <EmptyState tab={tab} />
      ) : (
        <ul className="space-y-2">
          {current.items.map((alert) => (
            <AlertRow
              key={alert.id}
              alert={alert}
              bin={binsById.get(alert.bin_id)}
              now={now}
              userId={userId}
              busy={busyId === alert.id}
              onAcknowledge={() => action.mutate({ alert, kind: "acknowledge" })}
              onResolve={() => action.mutate({ alert, kind: "resolve" })}
            />
          ))}
        </ul>
      )}
      {tab === "resolved" && resolvedTotal > resolved.length && (
        <p className="mt-4 text-center text-xs text-slate-500">
          Showing the {resolved.length} most recent of {resolvedTotal} resolved alerts.
        </p>
      )}
    </main>
  );
}

export { Alerts };
