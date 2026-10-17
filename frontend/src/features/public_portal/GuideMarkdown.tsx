import type { ReactNode } from "react";

/**
 * The user guide's small Markdown subset (RM-118), rendered as React elements: never as
 * HTML. Blocks are separated by blank lines: paragraphs, numbered lists ("1. "), bullet
 * lists ("- ") and callouts ("> "). Inline: **bold**, *italic* and `code`. Nothing else
 * is interpreted; any other markup stays as text.
 */
export function GuideMarkdown({
  markdown,
  values = {},
}: {
  markdown: string;
  /** Replacements for `{name}` placeholders, such as `mcp_endpoint`. */
  values?: Record<string, string>;
}) {
  const text = markdown.replace(/\{([a-z_]+)\}/g, (whole, name: string) =>
    name in values ? values[name] : whole,
  );
  return <>{blocks(text).map(renderBlock)}</>;
}

type Block =
  | { kind: "paragraph"; text: string }
  | { kind: "ordered" | "bullets"; items: string[] }
  | { kind: "callout"; text: string };

const ORDERED = /^\d+\.\s+/;
const BULLET = /^-\s+/;

function blocks(text: string): Block[] {
  const result: Block[] = [];
  for (const chunk of text.replace(/\r\n/g, "\n").split(/\n\s*\n/)) {
    const lines = chunk.split("\n").filter((line) => line.trim() !== "");
    if (lines.length === 0) continue;
    if (lines.every((line) => ORDERED.test(line))) {
      result.push({
        kind: "ordered",
        items: lines.map((line) => line.replace(ORDERED, "")),
      });
    } else if (lines.every((line) => BULLET.test(line))) {
      result.push({
        kind: "bullets",
        items: lines.map((line) => line.replace(BULLET, "")),
      });
    } else if (lines.every((line) => line.startsWith(">"))) {
      result.push({
        kind: "callout",
        text: lines.map((line) => line.replace(/^>\s?/, "")).join(" "),
      });
    } else {
      result.push({ kind: "paragraph", text: lines.join(" ") });
    }
  }
  return result;
}

function renderBlock(block: Block, index: number): ReactNode {
  switch (block.kind) {
    case "ordered":
      return (
        <ol key={index}>
          {block.items.map((item, at) => (
            <li key={at}>{inline(item)}</li>
          ))}
        </ol>
      );
    case "bullets":
      return (
        <ul key={index}>
          {block.items.map((item, at) => (
            <li key={at}>{inline(item)}</li>
          ))}
        </ul>
      );
    case "callout":
      return (
        <p key={index} className="reading__callout">
          {inline(block.text)}
        </p>
      );
    default:
      return <p key={index}>{inline(block.text)}</p>;
  }
}

const INLINE = /(\*\*[^*]+\*\*|`[^`]+`|\*[^*]+\*)/g;

/** **bold**, `code` and *italic*; everything else is plain text. */
function inline(text: string): ReactNode[] {
  return text
    .split(INLINE)
    .filter((part) => part !== "")
    .map((part, index) => {
      if (part.startsWith("**") && part.endsWith("**") && part.length > 4) {
        return <strong key={index}>{part.slice(2, -2)}</strong>;
      }
      if (part.startsWith("`") && part.endsWith("`") && part.length > 2) {
        return <code key={index}>{part.slice(1, -1)}</code>;
      }
      if (part.startsWith("*") && part.endsWith("*") && part.length > 2) {
        return <em key={index}>{part.slice(1, -1)}</em>;
      }
      return part;
    });
}
