import { Fragment, type ReactNode } from "react";

/**
 * Renders the small Markdown subset the copilot uses (**bold**, _italic_,
 * "- " and "1. " lists, paragraphs) as React elements. Model output is never
 * injected as HTML.
 */
export function RichText({ text }: { text: string }) {
  const blocks = text.trim().split(/\n{2,}/);
  return (
    <div className="space-y-3">
      {blocks.map((block, i) => {
        const lines = block.split("\n");
        if (lines.every((l) => /^\s*(-|\*|\d+\.)\s+/.test(l))) {
          const ordered = /^\s*\d+\./.test(lines[0]);
          const items = lines.map((l, j) => <li key={j}>{inline(l.replace(/^\s*(-|\*|\d+\.)\s+/, ""))}</li>);
          return ordered
            ? <ol key={i} className="list-decimal space-y-1 pl-5">{items}</ol>
            : <ul key={i} className="list-disc space-y-1 pl-5">{items}</ul>;
        }
        // A heading line followed by a list, as in "Here are...:\n1. ..."
        const listStart = lines.findIndex((l) => /^\s*(-|\*|\d+\.)\s+/.test(l));
        if (listStart > 0 && lines.slice(listStart).every((l) => /^\s*(-|\*|\d+\.)\s+/.test(l))) {
          return (
            <Fragment key={i}>
              <p>{inline(lines.slice(0, listStart).join(" "))}</p>
              <RichText text={lines.slice(listStart).join("\n")} />
            </Fragment>
          );
        }
        return <p key={i}>{lines.map((l, j) => <Fragment key={j}>{j > 0 && <br />}{inline(l)}</Fragment>)}</p>;
      })}
    </div>
  );
}

function inline(s: string): ReactNode[] {
  const out: ReactNode[] = [];
  const re = /\*\*(.+?)\*\*|(?<![\w])_(.+?)_(?![\w])/g;
  let last = 0;
  let m: RegExpExecArray | null;
  while ((m = re.exec(s))) {
    if (m.index > last) out.push(s.slice(last, m.index));
    out.push(m[1] !== undefined
      ? <strong key={m.index} className="font-semibold">{m[1]}</strong>
      : <em key={m.index} className="text-muted">{m[2]}</em>);
    last = m.index + m[0].length;
  }
  if (last < s.length) out.push(s.slice(last));
  return out;
}
