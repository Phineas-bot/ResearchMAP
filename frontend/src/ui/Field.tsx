import { Slot } from "radix-ui";
import {
  type InputHTMLAttributes,
  type ReactElement,
  type ReactNode,
  type Ref,
  type SelectHTMLAttributes,
  useState,
} from "react";

import { cx } from "./cx";
import { Icon } from "./Icon";

export interface FieldProps {
  /** The control's id; hint and error ids derive from it. */
  id: string;
  label: ReactNode;
  hint?: ReactNode;
  error?: string;
  /** Right-aligned note on the label row, such as a count. */
  aside?: ReactNode;
  /** One control. Field gives it the id, invalid state and descriptions. */
  children: ReactElement;
}

/** A labelled control with its hint and an inline error below it. */
export function Field({ id, label, hint, error, aside, children }: FieldProps) {
  const hintId = hint ? `${id}-hint` : undefined;
  const errorId = error ? `${id}-error` : undefined;
  const describedBy = [hintId, errorId].filter(Boolean).join(" ") || undefined;

  return (
    <div className={cx("field", error && "field--invalid")}>
      <div className="field__label-row">
        <label className="field__label" htmlFor={id}>
          {label}
        </label>
        {aside ? <span className="field__aside">{aside}</span> : null}
      </div>
      {hint ? (
        <p id={hintId} className="field__hint">
          {hint}
        </p>
      ) : null}
      <Slot.Root
        id={id}
        aria-invalid={error ? true : undefined}
        aria-describedby={describedBy}
      >
        {children}
      </Slot.Root>
      {error ? (
        <p id={errorId} className="field__error">
          <Icon name="alert" size={15} />
          <span>{error}</span>
        </p>
      ) : null}
    </div>
  );
}

type InputProps = InputHTMLAttributes<HTMLInputElement> & {
  ref?: Ref<HTMLInputElement>;
};

export function SelectInput({
  className,
  children,
  ...props
}: SelectHTMLAttributes<HTMLSelectElement> & {
  ref?: Ref<HTMLSelectElement>;
}) {
  return (
    <span className="select">
      <select className={cx("input", "select__control", className)} {...props}>
        {children}
      </select>
      <Icon name="chevronDown" className="select__chevron" />
    </span>
  );
}

/** Password input with a Show/Hide toggle, so people can check what they typed. */
export function PasswordInput({ className, ...props }: InputProps) {
  const [shown, setShown] = useState(false);
  return (
    <span className="password-input">
      <input
        {...props}
        type={shown ? "text" : "password"}
        className={cx("input", className)}
      />
      <button
        type="button"
        className="password-input__toggle"
        aria-label={shown ? "Hide password" : "Show password"}
        onClick={() => setShown((value) => !value)}
      >
        {shown ? "Hide" : "Show"}
      </button>
    </span>
  );
}
