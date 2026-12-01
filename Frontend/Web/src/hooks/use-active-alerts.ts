import { useQuery, useQueryClient } from "@tanstack/react-query"
import { ACTIVE_ALERTS_QUERY_KEY, ALERTS_QUERY_KEY, fetchActiveAlerts } from "@/lib/alerts"
import { useLiveEvents } from "./use-live-events"

// Open and acknowledged alerts, reloaded on alert_created / alert_updated and after a reconnect.
// The navbar bell and the Alerts page share this query, so they always show the same numbers.
// Only admins and supervisors may read alerts (contract section 5), so pass enabled=false for others.
export function useActiveAlerts(enabled = true) {
  const queryClient = useQueryClient()
  const query = useQuery({
    queryKey: ACTIVE_ALERTS_QUERY_KEY,
    queryFn: fetchActiveAlerts,
    enabled,
  })

  // Reloads every alerts query (active and resolved), so an open Alerts page updates too.
  const reload = () => {
    if (enabled) void queryClient.invalidateQueries({ queryKey: ALERTS_QUERY_KEY })
  }

  useLiveEvents((event) => {
    if (event.type === "alert_created" || event.type === "alert_updated") reload()
  }, reload)

  return query
}
