import { apiGet, apiPost } from "./api"

export type Notification = {
  id: number
  type: string | null
  title: string
  body: string | null
  data: { alert_id?: number; bin_id?: string; alert_type?: string } | null
  is_read: boolean
  created_at: string
}

type NotificationsPage = { items: Notification[]; total: number; unread: number }

export const NOTIFICATIONS_QUERY_KEY = ["notifications"] as const

export function fetchNotifications() {
  return apiGet<NotificationsPage>("/api/notifications?size=20")
}

export function markNotificationRead(id: number) {
  return apiPost<Notification>(`/api/notifications/${id}/read`)
}

export function markAllNotificationsRead() {
  return apiPost<{ updated: number }>("/api/notifications/read-all")
}
