import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";

import { Icon } from "../../ui/Icon";
import { getNotifications, notificationKeys } from "./api";

export function NotificationBell() {
  const notifications = useQuery({
    queryKey: notificationKeys.list(false),
    queryFn: ({ signal }) => getNotifications(false, signal),
  });
  const unread = notifications.data?.unread_count ?? 0;
  const label =
    unread === 0 ? "Notifications" : `Notifications, ${unread} unread`;

  return (
    <Link className="notification-bell" to="/notifications" aria-label={label}>
      <Icon name="bell" size={20} />
      {unread > 0 ? (
        <span className="notification-bell__dot" aria-hidden="true" />
      ) : null}
    </Link>
  );
}
