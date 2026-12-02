import { useQuery, useQueryClient } from "@tanstack/react-query"
import { fetchNotifications, NOTIFICATIONS_QUERY_KEY } from "@/lib/notifications"
import { useLiveEvents } from "./use-live-events"

export function useNotifications() {
  const queryClient = useQueryClient()
  const query = useQuery({
    queryKey: NOTIFICATIONS_QUERY_KEY,
    queryFn: fetchNotifications,
  })

  const reload = () => {
    void queryClient.invalidateQueries({ queryKey: NOTIFICATIONS_QUERY_KEY })
  }

  useLiveEvents((event) => {
    if (event.type === "notification") reload()
  }, reload)

  return query
}
