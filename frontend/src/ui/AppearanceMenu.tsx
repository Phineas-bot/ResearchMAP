import { DropdownMenu } from "radix-ui";

import {
  type Appearance,
  APPEARANCES,
  useAppearance,
} from "../design/appearance";
import { Icon } from "./Icon";

/**
 * The public pages' appearance button (RM-114, approved on #127): a round icon-only
 * button that opens System, Light and Dark, like the account menu's Appearance group.
 */
export function AppearanceMenu() {
  const [appearance, setAppearance] = useAppearance();
  const current =
    APPEARANCES.find((option) => option.value === appearance)?.label ??
    "System";
  return (
    <DropdownMenu.Root>
      <DropdownMenu.Trigger asChild>
        <button
          type="button"
          className="appearance-button"
          aria-label={`Appearance: ${current}`}
        >
          <Icon name="appearance" size={20} />
        </button>
      </DropdownMenu.Trigger>
      <DropdownMenu.Portal>
        <DropdownMenu.Content className="menu" align="end" sideOffset={6}>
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
        </DropdownMenu.Content>
      </DropdownMenu.Portal>
    </DropdownMenu.Root>
  );
}
