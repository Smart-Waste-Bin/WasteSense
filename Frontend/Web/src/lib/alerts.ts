import { BatteryLow, ChevronUp, TriangleAlert, WifiOff, type LucideIcon } from "lucide-react"
import { ApiError, apiGet, apiPost } from "./api"
import { STATUS_THEME } from "./theme"

// One alert from GET /api/alerts (contract section 6).
export type AlertType = "due" | "urgent" | "offline" | "battery"
export type AlertState = "open" | "acknowledged" | "resolved"

export type Alert = {
  id: number
  bin_id: string
  type: AlertType
  state: AlertState
  message: string | null
  created_at: string
  acknowledged_by: string | null
  acknowledged_at: string | null
  resolved_at: string | null
}

type AlertsPage = { items: Alert[]; total: number }

// Every alerts query starts with this key, so live events can reload all of them at once.
export const ALERTS_QUERY_KEY = ["alerts"] as const
export const ACTIVE_ALERTS_QUERY_KEY = [...ALERTS_QUERY_KEY, "active"] as const

// A 404 means the server has no alerts endpoint yet, so the page shows "no alerts"
// instead of an error. Any other failure is still an error.
async function getAlertsPage(path: string): Promise<AlertsPage> {
  try {
    return await apiGet<AlertsPage>(path)
  } catch (error) {
    if (error instanceof ApiError && error.status === 404) return { items: [], total: 0 }
    throw error
  }
}

// Open and acknowledged alerts. 100 is the largest page; with 10 to 20 bins and one active
// alert per bin and type, there are never more than about 80.
export async function fetchActiveAlerts() {
  const page = await getAlertsPage("/api/alerts?state=open,acknowledged&sort=-created_at&size=100")
  return page.items
}

// The most recent resolved alerts and how many there are in total.
export function fetchResolvedAlerts(size = 50) {
  return getAlertsPage(`/api/alerts?state=resolved&sort=-resolved_at&size=${size}`)
}

export function acknowledgeAlert(id: number) {
  return apiPost<Alert>(`/api/alerts/${id}/acknowledge`)
}

export function resolveAlert(id: number) {
  return apiPost<Alert>(`/api/alerts/${id}/resolve`)
}

type TypeTheme = {
  badge: string
  icon: LucideIcon
  color: string
}

const BATTERY_COLOR = STATUS_THEME.filling.color

export const TYPE_THEME: Record<AlertType, TypeTheme> = {
  urgent: { badge: "Full · Urgent", icon: TriangleAlert, color: STATUS_THEME.urgent.color },
  due: { badge: "Full · Due", icon: ChevronUp, color: STATUS_THEME.due.color },
  offline: { badge: "Offline", icon: WifiOff, color: STATUS_THEME.offline.color },
  battery: { badge: "Low battery", icon: BatteryLow, color: BATTERY_COLOR },
}
