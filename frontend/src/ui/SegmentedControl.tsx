import { ToggleGroup } from "radix-ui";

export interface Segment<V extends string> {
  value: V;
  label: string;
  count?: number;
}

/** One choice from a short set, such as a list filter. Arrow keys move between options. */
export function SegmentedControl<V extends string>({
  label,
  value,
  options,
  onValueChange,
}: {
  label: string;
  value: V;
  options: readonly Segment<V>[];
  onValueChange: (value: V) => void;
}) {
  return (
    <ToggleGroup.Root
      type="single"
      className="segmented"
      aria-label={label}
      value={value}
      onValueChange={(next) => {
        // A single-choice group keeps one option selected.
        if (next) onValueChange(next as V);
      }}
    >
      {options.map((option) => (
        <ToggleGroup.Item
          key={option.value}
          value={option.value}
          className="segmented__item"
          data-empty={
            option.count === 0 && option.value !== value ? "" : undefined
          }
        >
          {option.label}
          {option.count === undefined ? null : (
            <>
              {" "}
              <span className="segmented__count num">{option.count}</span>
            </>
          )}
        </ToggleGroup.Item>
      ))}
    </ToggleGroup.Root>
  );
}
