import { useEffect, useState } from "react";
import { Menu } from "@base-ui/react/menu";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Bell } from "lucide-react";
import { Button } from "../ui/button";
import { useNotifications } from "@/hooks/use-notifications";
import {
  markAllNotificationsRead,
  markNotificationRead,
  NOTIFICATIONS_QUERY_KEY,
  type Notification,
} from "@/lib/notifications";
import { TYPE_THEME, type AlertType } from "@/lib/alerts";
import { formatRelativeTime } from "@/lib/relative-time";

type NotificationsMenuProps = {
  canSeeAlerts: boolean;
  isActive: boolean;
  onNavigate: (page: string) => void;
};

function NotificationIcon({ notification }: { notification: Notification }) {
  const alertType = notification.data?.alert_type as AlertType | undefined;
  const theme = alertType ? TYPE_THEME[alertType] : undefined;
  const Icon = theme?.icon ?? Bell;
  const color = theme?.color ?? "#64748b";

  return (
    <span
      className="flex size-8 shrink-0 items-center justify-center rounded-full"
      style={{ color, backgroundColor: `color-mix(in srgb, ${color} 12%, white)` }}
    >
      <Icon className="size-4" />
    </span>
  );
}

function NotificationsMenu({ canSeeAlerts, isActive, onNavigate }: NotificationsMenuProps) {
  const queryClient = useQueryClient();
  const { data, isLoading, isError } = useNotifications();
  const notifications = data?.items ?? [];
  const unread = data?.unread ?? 0;

  const reload = () => queryClient.invalidateQueries({ queryKey: NOTIFICATIONS_QUERY_KEY });
  const readOne = useMutation({ mutationFn: markNotificationRead, onSuccess: reload });
  const readAll = useMutation({ mutationFn: markAllNotificationsRead, onSuccess: reload });

  const openNotification = (notification: Notification) => {
    if (!notification.is_read) readOne.mutate(notification.id);
    if (notification.type === "alert" && canSeeAlerts) onNavigate("Alerts");
  };

  const [now, setNow] = useState(() => Date.now());

  useEffect(() => {
    const intervalId = window.setInterval(() => setNow(Date.now()), 30_000);
    return () => window.clearInterval(intervalId);
  }, []);

  return (
    <Menu.Root>
      <Menu.Trigger
        render={
          <Button
            variant="ghost"
            size="icon"
            className={`relative rounded-xl ${
              isActive ? "bg-slate-100 text-slate-700" : "text-slate-400"
            }`}
            aria-label={unread > 0 ? `Notifications, ${unread} unread` : "Notifications"}
          />
        }
      >
        <Bell size={20} />
        {unread > 0 && (
          <span className="absolute -right-0.5 -top-0.5 flex h-[18px] min-w-[18px] items-center justify-center rounded-full bg-red-500 px-1 text-[10px] font-bold leading-none text-white tabular-nums ring-2 ring-white">
            {unread > 99 ? "99+" : unread}
          </span>
        )}
      </Menu.Trigger>
      <Menu.Portal>
        <Menu.Positioner side="bottom" align="end" sideOffset={8} className="z-50">
          <Menu.Popup className="w-80 rounded-xl border border-slate-200 bg-white text-sm text-slate-700 shadow-lg outline-none data-ending-style:scale-95 data-ending-style:opacity-0 data-starting-style:scale-95 data-starting-style:opacity-0">
            <div className="flex items-center justify-between border-b border-slate-100 px-4 py-3">
              <span className="font-bold">Notifications</span>
              {unread > 0 && (
                <button
                  type="button"
                  className="text-xs font-semibold text-emerald-700 hover:underline"
                  onClick={() => readAll.mutate()}
                >
                  Mark all as read
                </button>
              )}
            </div>
            <div className="max-h-96 overflow-y-auto p-1.5">
              {isLoading && <p className="px-3 py-6 text-center text-slate-400">Loading...</p>}
              {isError && (
                <p className="px-3 py-6 text-center text-red-600">Could not load notifications</p>
              )}
              {!isLoading && !isError && notifications.length === 0 && (
                <p className="px-3 py-6 text-center text-slate-400">No notifications</p>
              )}
              {notifications.map((notification) => (
                <Menu.Item
                  key={notification.id}
                  onClick={() => openNotification(notification)}
                  className="flex cursor-default gap-3 rounded-lg px-3 py-2.5 outline-none data-highlighted:bg-emerald-50"
                >
                  <NotificationIcon notification={notification} />
                  <span className="min-w-0 flex-1">
                    <span
                      className={`block ${notification.is_read ? "text-slate-500" : "font-semibold"}`}
                    >
                      {notification.title}
                    </span>
                    {notification.body && (
                      <span className="block text-xs text-slate-500">{notification.body}</span>
                    )}
                    <span className="block text-xs text-slate-400">
                      {formatRelativeTime(notification.created_at, now)}
                    </span>
                  </span>
                  {!notification.is_read && (
                    <span className="mt-1.5 size-2 shrink-0 rounded-full bg-emerald-500" />
                  )}
                </Menu.Item>
              ))}
            </div>
            {canSeeAlerts && (
              <>
                <Menu.Separator className="h-px bg-slate-100" />
                <Menu.Item
                  onClick={() => onNavigate("Alerts")}
                  className="m-1.5 cursor-default rounded-lg px-3 py-2 text-center text-xs font-semibold text-emerald-700 outline-none data-highlighted:bg-emerald-50"
                >
                  View all alerts
                </Menu.Item>
              </>
            )}
          </Menu.Popup>
        </Menu.Positioner>
      </Menu.Portal>
    </Menu.Root>
  );
}

export { NotificationsMenu };
