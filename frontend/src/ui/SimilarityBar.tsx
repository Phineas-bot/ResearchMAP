/**
 * Closeness of meaning from 0 to 1, as a bar and its value. There is no pass mark,
 * so the bar has no thresholds, colours or labels such as "high".
 */
export function SimilarityBar({ value }: { value: number }) {
  const clamped = Math.min(1, Math.max(0, value));
  return (
    <span className="similarity">
      <span className="similarity__track" aria-hidden="true">
        <span
          className="similarity__fill"
          style={{ width: `${Math.round(clamped * 100)}%` }}
        />
      </span>
      <span className="similarity__value num">
        <span className="visually-hidden">similarity </span>
        {clamped.toFixed(2)}
      </span>
    </span>
  );
}
