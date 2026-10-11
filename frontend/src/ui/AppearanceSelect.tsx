import { useId } from "react";

import {
  type Appearance,
  APPEARANCES,
  useAppearance,
} from "../design/appearance";
import { SelectInput } from "./Field";

/** The public header's compact System, Light or Dark choice (RM-109). */
export function AppearanceSelect() {
  const id = useId();
  const [appearance, setAppearance] = useAppearance();
  return (
    <span className="appearance-select">
      <label className="appearance-select__label" htmlFor={id}>
        Appearance
      </label>
      <SelectInput
        id={id}
        value={appearance}
        onChange={(event) => setAppearance(event.target.value as Appearance)}
      >
        {APPEARANCES.map((option) => (
          <option key={option.value} value={option.value}>
            {option.label}
          </option>
        ))}
      </SelectInput>
    </span>
  );
}
