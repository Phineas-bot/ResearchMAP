import { Dialog, DropdownMenu } from "radix-ui";
import { useState } from "react";
import { Link, NavLink, Outlet } from "react-router-dom";

import {
  initialsOf,
  useSignOut,
  useSwitchRole,
} from "../features/identity/actions";
import type { Me } from "../features/identity/api";
import {
  type NavigationItem,
  navigationFor,
} from "../features/identity/navigation";
import { RoleSwitcher } from "../features/identity/RoleSwitcher";
import {
  type Appearance,
  APPEARANCES,
  useAppearance,
} from "../design/appearance";
import { Brand } from "../ui/Brand";
import { Icon } from "../ui/Icon";
import { ProblemNotice } from "../ui/States";
import { GlobalSearch } from "../features/search/DiscoverPage";
import { NotificationBell } from "../features/notifications/NotificationBell";
import { useAgentAccess } from "../features/agents/api";

function AccountMenu({
  me,
  pending,
  onSignOut,
}: {
  me: Me;
  pending: boolean;
  onSignOut: () => void;
}) {
  // RM-098: shown only where a deployment accepts agents.
  const agents = useAgentAccess();
  const [appearance, setAppearance] = useAppearance();
  return (
    <DropdownMenu.Root>
      <DropdownMenu.Trigger asChild>
        <button
          type="button"
          className="avatar-button"
          aria-label={`Account: ${me.user.display_name}`}
        >
          <span className="avatar" aria-hidden="true">
            {initialsOf(me.user.display_name)}
          </span>
        </button>
      </DropdownMenu.Trigger>
      <DropdownMenu.Portal>
        <DropdownMenu.Content className="menu" align="end" sideOffset={6}>
          <DropdownMenu.Label className="menu__label">
            <span className="menu__name">{me.user.display_name}</span>
            <span className="menu__email">{me.user.email}</span>
          </DropdownMenu.Label>
          <DropdownMenu.Separator className="menu__separator" />
          <DropdownMenu.Label className="menu__group-label">
            Appearance
          </DropdownMenu.Label>
          <DropdownMenu.RadioGroup
            value={appearance}
            onValueChange={(next) => setAppearance(next as Appearance)}
          >
            {APPEARANCES.map((option) => (
              <DropdownMenu.RadioItem
                key={option.value}
                value={option.value}
                className="menu__item menu__radio"
              >
                <span className="menu__radio-mark" aria-hidden="true" />
                {option.label}
              </DropdownMenu.RadioItem>
            ))}
          </DropdownMenu.RadioGroup>
          <DropdownMenu.Separator className="menu__separator" />
          {agents.isSuccess ? (
            <DropdownMenu.Item className="menu__item" asChild>
              <Link to="/connected-agents">
                <Icon name="lock" />
                Connected agents
              </Link>
            </DropdownMenu.Item>
          ) : null}
          <DropdownMenu.Item
            className="menu__item"
            disabled={pending}
            onSelect={onSignOut}
          >
            <Icon name="signOut" />
            Sign out
          </DropdownMenu.Item>
        </DropdownMenu.Content>
      </DropdownMenu.Portal>
    </DropdownMenu.Root>
  );
}

/** Phone navigation (design rule 8): one top bar whose menu holds nav and role. */
function PhoneMenu({
  me,
  items,
  switching,
  onSwitchRole,
}: {
  me: Me;
  items: NavigationItem[];
  switching: boolean;
  onSwitchRole: (assignmentId: string) => void;
}) {
  const [open, setOpen] = useState(false);
  return (
    <Dialog.Root open={open} onOpenChange={setOpen}>
      <Dialog.Trigger asChild>
        <button
          type="button"
          className="icon-button shell-header__menu"
          aria-label="Open menu"
        >
          <Icon name="menu" size={22} />
        </button>
      </Dialog.Trigger>
      <Dialog.Portal>
        <Dialog.Overlay className="sheet-overlay" />
        <Dialog.Content className="sheet" aria-describedby={undefined}>
          <div className="sheet__head">
            <Dialog.Title className="sheet__title">Menu</Dialog.Title>
            <Dialog.Close asChild>
              <button
                type="button"
                className="icon-button"
                aria-label="Close menu"
              >
                <Icon name="close" size={22} />
              </button>
            </Dialog.Close>
          </div>
          <RoleSwitcher
            me={me}
            pending={switching}
            onSwitch={(assignmentId) => {
              setOpen(false);
              onSwitchRole(assignmentId);
            }}
          />
          <ul className="sheet__nav">
            {items.map((item) => (
              <li key={item.to}>
                <NavLink
                  to={item.to}
                  end={item.to === "/workspace"}
                  onClick={() => setOpen(false)}
                >
                  {item.label}
                </NavLink>
              </li>
            ))}
          </ul>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}

export function AppShell({ me }: { me: Me }) {
  const signOut = useSignOut(me);
  const switchRole = useSwitchRole(me);
  const items = navigationFor(me.capabilities);

  return (
    <div className="shell">
      <a className="skip-link" href="#content">
        Skip to main content
      </a>
      <header className="shell-header">
        <div className="shell-header__bar">
          <div className="shell-header__start">
            <PhoneMenu
              me={me}
              items={items}
              switching={switchRole.isPending}
              onSwitchRole={(assignmentId) => switchRole.mutate(assignmentId)}
            />
            <Brand home="/workspace" />
          </div>
          <GlobalSearch />
          <div className="shell-header__tools">
            <RoleSwitcher
              me={me}
              pending={switchRole.isPending}
              onSwitch={(assignmentId) => switchRole.mutate(assignmentId)}
              className="shell-header__role"
            />
            <NotificationBell />
            <AccountMenu
              me={me}
              pending={signOut.isPending}
              onSignOut={() => signOut.mutate()}
            />
          </div>
        </div>
        <nav aria-label="Workspace" className="shell-nav">
          <ul>
            {items.map((item) => (
              <li key={item.to}>
                <NavLink to={item.to} end={item.to === "/workspace"}>
                  {item.label}
                </NavLink>
              </li>
            ))}
          </ul>
        </nav>
      </header>
      {signOut.error || switchRole.error ? (
        <div className="shell-alerts">
          <ProblemNotice
            error={signOut.error}
            fallback="Sign-out failed. Try again."
          />
          <ProblemNotice
            error={switchRole.error}
            fallback="The role could not be switched."
          />
        </div>
      ) : null}
      <main id="content" className="shell-main" tabIndex={-1}>
        <Outlet />
      </main>
    </div>
  );
}
