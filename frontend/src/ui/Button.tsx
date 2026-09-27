import { Slot } from "radix-ui";
import type { ButtonHTMLAttributes, Ref } from "react";

import { cx } from "./cx";

/** `advisory` is only for actions inside advisory evidence, such as "Run again". */
export type ButtonVariant =
  "primary" | "secondary" | "ghost" | "danger" | "advisory";

export interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: ButtonVariant;
  size?: "sm" | "md" | "lg";
  /** Style the single child (for example a router Link) as a button. */
  asChild?: boolean;
  ref?: Ref<HTMLButtonElement>;
}

export function Button({
  variant = "secondary",
  size = "md",
  asChild = false,
  className,
  type,
  ...props
}: ButtonProps) {
  const classes = cx(
    "button",
    `button--${variant}`,
    `button--${size}`,
    className,
  );
  if (asChild) {
    return <Slot.Root className={classes} {...props} />;
  }
  return <button type={type ?? "button"} className={classes} {...props} />;
}
