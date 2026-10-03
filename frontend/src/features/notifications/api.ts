import { requestJson } from "../../api/client";

export interface NotificationItem {
  id: string;
  type: string;
  title: string;
  summary: string;
  action_url: string;
  created_at: string;
  read_at: string | null;
}

export interface NotificationPage {
  items: NotificationItem[];
  page: number;
  page_size: number;
  total: number;
  unread_count: number;
}

export interface NotificationPreferences {
  in_app_enabled: boolean;
  email_available: boolean;
  email_enabled: boolean;
}

export const notificationKeys = {
  all: ["notifications"] as const,
  list: (unreadOnly: boolean) => ["notifications", "list", unreadOnly] as const,
  preferences: ["notifications", "preferences"] as const,
};

export function getNotifications(
  unreadOnly = false,
  signal?: AbortSignal,
): Promise<NotificationPage> {
  const params = new URLSearchParams({ page: "1", page_size: "50" });
  if (unreadOnly) params.set("unread_only", "true");
  return requestJson<NotificationPage>(`/api/v1/notifications?${params}`, {
    signal,
  });
}

export function markNotificationRead(
  id: string,
  csrfToken: string,
): Promise<NotificationItem> {
  return requestJson<NotificationItem>(`/api/v1/notifications/${id}/read`, {
    method: "POST",
    headers: { "X-CSRF-Token": csrfToken },
  });
}

export function markAllNotificationsRead(
  csrfToken: string,
): Promise<{ updated: number }> {
  return requestJson<{ updated: number }>("/api/v1/notifications/read-all", {
    method: "POST",
    headers: { "X-CSRF-Token": csrfToken },
  });
}

export function getNotificationPreferences(
  signal?: AbortSignal,
): Promise<NotificationPreferences> {
  return requestJson<NotificationPreferences>(
    "/api/v1/notification-preferences",
    { signal },
  );
}
