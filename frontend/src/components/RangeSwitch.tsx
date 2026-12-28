import type { TimeRange } from "../lib/chart";

interface Props {
  ranges: TimeRange[];
  value: TimeRange;
  onChange: (range: TimeRange) => void;
  label: string;
}

/** Wybór okresu: grupa przycisków, wciśnięty jest bieżący. */
export function RangeSwitch({ ranges, value, onChange, label }: Props) {
  return (
    <div className="range" role="group" aria-label={label}>
      {ranges.map((range) => (
        <button
          key={range.key}
          type="button"
          aria-pressed={range.key === value.key}
          onClick={() => onChange(range)}
        >
          {range.label}
        </button>
      ))}
    </div>
  );
}
