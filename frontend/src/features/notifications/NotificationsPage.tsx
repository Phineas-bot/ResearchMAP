import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router-dom";

import { Badge } from "../../ui/Badge";
import { Button } from "../../ui/Button";
import { PageHeader } from "../../ui/PageHeader";
import { SegmentedControl } from "../../ui/SegmentedControl";
import { EmptyState, Notice, ProblemNotice, Skeleton } from "../../ui/States";
import { When } from "../../ui/When";
import type { Me } from "../identity/api";
import {
  getNotificationPreferences,
  getNotifications,
  markAllNotificationsRead,
  markNotificationRead,
  notificationKeys,
  type NotificationItem,
} from "./api";

type View = "all" | "unread";

function NotificationRow({
  item,
  pending,
  onRead,
}: {
  item: NotificationItem;
  pending: boolean;
  onRead: () => void;
}) {
  return (
    <li className="rows__row notification-row">
      <div className="notification-row__message">
        <div className="notification-row__title">
          <strong>{item.title}</strong>
          <Badge tone={item.read_at ? "neutral" : "info"}>
            {item.read_at ? "Read" : "Unread"}
          </Badge>
        </div>
        <p>{item.summary}</p>
      </div>
      <div className="muted">
        <When value={item.created_at} />
      </div>
      <div className="notification-row__actions">
        {!item.read_at ? (
          <Button size="sm" variant="ghost" disabled={pending} onClick={onRead}>
            Mark as read
          </Button>
        ) : null}
        <Button asChild size="sm">
          <Link to={item.action_url}>Open</Link>
        </Button>
      </div>
    </li>
  );
}

export function NotificationsPage({ me }: { me: Me }) {
  const [view, setView] = useState<View>("all");
  const queryClient = useQueryClient();
  const notifications = useQuery({
    queryKey: notificationKeys.list(view === "unread"),
    queryFn: ({ signal }) => getNotifications(view === "unread", signal),
  });
  const preferences = useQuery({
    queryKey: notificationKeys.preferences,
    queryFn: ({ signal }) => getNotificationPreferences(signal),
  });
  const refresh = () =>
    queryClient.invalidateQueries({ queryKey: notificationKeys.all });
  const readOne = useMutation({
    mutationFn: (id: string) => markNotificationRead(id, me.csrf_token),
    onSuccess: refresh,
  });
  const readAll = useMutation({
    mutationFn: () => markAllNotificationsRead(me.csrf_token),
    onSuccess: refresh,
  });

  return (
    <div className="page notification-page">
      <PageHeader
        title="Notifications"
        description="Required actions and recorded changes that your current role is still allowed to open."
        actions={
          <Button
            disabled={!notifications.data?.unread_count || readAll.isPending}
            onClick={() => readAll.mutate()}
          >
            Mark all as read
          </Button>
        }
      />
      <div className="list-toolbar">
        <SegmentedControl
          label="Notification view"
          value={view}
          onValueChange={(value) => setView(value as View)}
          options={[
            {
              value: "all",
              label: "All",
              count: notifications.data?.total ?? 0,
            },
            {
              value: "unread",
              label: "Unread",
              count: notifications.data?.unread_count ?? 0,
            },
          ]}
        />
      </div>
      {notifications.isPending ? (
        <Skeleton label="Loading notifications…" rows={4} />
      ) : notifications.isError ? (
        <ProblemNotice
          error={notifications.error}
          fallback="Notifications couldn't be loaded."
          onRetry={() => void notifications.refetch()}
        />
      ) : notifications.data.items.length === 0 ? (
        <EmptyState icon="check" title="You're up to date">
          <p>
            {view === "unread"
              ? "There are no unread notifications your current role can open."
              : "There are no notifications your current role can open."}
          </p>
        </EmptyState>
      ) : (
        <div className="rows notification-rows">
          <div className="rows__head" aria-hidden="true">
            <span>Notification</span>
            <span>When</span>
            <span>Actions</span>
          </div>
          <ul className="rows__list" aria-label="Notifications">
            {notifications.data.items.map((item) => (
              <NotificationRow
                key={item.id}
                item={item}
                pending={readOne.isPending && readOne.variables === item.id}
                onRead={() => readOne.mutate(item.id)}
              />
            ))}
          </ul>
        </div>
      )}
      {readOne.error || readAll.error ? (
        <ProblemNotice
          error={readOne.error ?? readAll.error}
          fallback="The notification state couldn't be updated."
        />
      ) : null}
      <section
        className="panel notification-preferences"
        aria-labelledby="notification-preferences-title"
      >
        <div className="panel__head">
          <h2 id="notification-preferences-title" className="panel__title">
            Delivery preferences
          </h2>
        </div>
        <div className="panel__body">
          {preferences.isPending ? (
            <Skeleton label="Loading notification preferences…" rows={2} />
          ) : preferences.isError ? (
            <ProblemNotice
              error={preferences.error}
              fallback="Notification preferences couldn't be loaded."
              onRetry={() => void preferences.refetch()}
            />
          ) : (
            <>
              <Notice tone="info" title="In-app notifications stay on">
                Required academic and governance events cannot be suppressed.
              </Notice>
              {!preferences.data.email_available ? (
                <p className="muted">Email notifications are not available</p>
              ) : null}
            </>
          )}
        </div>
      </section>
    </div>
  );
}
