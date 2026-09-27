import type { CheckMatch, CheckSummary } from "./api";

function plural(count: number, one: string, many: string): string {
  return count === 1 ? one : many;
}

/** What the check compared with, from the reader's side: "your 2 other proposals". */
export function comparedWith(check: CheckSummary): string {
  const size = check.provenance?.corpus.size ?? 0;
  if (check.scope === "owner") {
    return size === 1
      ? "Compared with your other proposal."
      : `Compared with your ${size} other proposals.`;
  }
  const department = check.provenance?.corpus.department_name;
  const place = department ? ` in ${department}` : "";
  return `Compared with ${size} other submitted ${plural(size, "proposal", "proposals")}${place}.`;
}

export function nothingToCompare(check: CheckSummary): string {
  if (check.scope === "owner") {
    return "There was nothing to compare with. The check only uses proposals you can open, and you have no others yet.";
  }
  const department =
    check.provenance?.corpus.department_name ?? "this department";
  return `There was nothing to compare with. No other proposals have been submitted in ${department} yet.`;
}

function terms(list: readonly string[]): string {
  return list.length > 0 ? ` (${list.slice(0, 2).join(", ")})` : "";
}

/**
 * Where the closest match overlaps most, in words: "The closest overlap is in
 * topic (federated learning, patient records), less in method."
 */
export function closestOverlap(match: CheckMatch | undefined): string | null {
  if (!match) return null;
  const topic = match.topic.similarity ?? 0;
  const method = match.method.similarity;
  if (method === null) {
    return `The closest overlap is in topic${terms(match.topic.shared_terms)}.`;
  }
  return topic >= method
    ? `The closest overlap is in topic${terms(match.topic.shared_terms)}, less in method.`
    : `The closest overlap is in method${terms(match.method.shared_terms)}, less in topic.`;
}

export function summaryOf(
  check: CheckSummary,
  matches: readonly CheckMatch[],
): string {
  if ((check.provenance?.corpus.size ?? 0) === 0) {
    return nothingToCompare(check);
  }
  const closest = closestOverlap(matches[0]);
  return closest ? `${comparedWith(check)} ${closest}` : comparedWith(check);
}
