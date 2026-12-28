import type { Target, TargetStatus } from "../api/types";

const STATUS_ORDER: Record<TargetStatus, number> = { down: 0, unknown: 1, up: 2 };

/** Kolejność na mapie: awarie pierwsze, potem cele bez wyniku, w grupie od największej wagi. */
export function sortForMap(targets: Target[]): Target[] {
  return targets
    .filter((target) => target.is_active)
    .sort(
      (a, b) =>
        STATUS_ORDER[a.status] - STATUS_ORDER[b.status] ||
        b.weight - a.weight ||
        a.name.localeCompare(b.name, "pl"),
    );
}

export function headline(targets: Target[]): string {
  const active = targets.filter((target) => target.is_active);
  if (active.length === 0) {
    return "Nie monitorujesz jeszcze żadnego celu";
  }
  const down = active.filter((target) => target.status === "down").length;
  if (down > 0) {
    return `${down} z ${active.length} ${active.length === 1 ? "celu" : "celów"} nie odpowiada`;
  }
  const waiting = active.filter((target) => target.status === "unknown").length;
  if (waiting === active.length) {
    return "Czekam na pierwsze wyniki";
  }
  return waiting > 0 ? "Sprawdzone cele odpowiadają" : "Wszystkie cele odpowiadają";
}

export type TileSize = "small" | "medium" | "large";

/** Pole kafelka rośnie z wagą celu, żeby ważne podmioty były widoczne od razu. */
export function tileSize(weight: number): TileSize {
  if (weight >= 8) {
    return "large";
  }
  return weight >= 4 ? "medium" : "small";
}
