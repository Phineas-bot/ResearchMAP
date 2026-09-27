import axe from "axe-core";

/**
 * Serious and critical axe violations in the rendered document, including content
 * portalled into document.body. jsdom has no layout or computed colours, so the
 * colour-contrast rule is off here; design.test.ts checks every token pairing.
 */
export async function seriousViolations(): Promise<string[]> {
  const results = await axe.run(document.body, {
    rules: { "color-contrast": { enabled: false } },
    resultTypes: ["violations"],
  });
  return results.violations
    .filter(
      (violation) =>
        violation.impact === "serious" || violation.impact === "critical",
    )
    .map(
      (violation) =>
        `${violation.id}: ${violation.help} (${violation.nodes
          .map((node) => node.target.join(" "))
          .join(", ")})`,
    );
}
