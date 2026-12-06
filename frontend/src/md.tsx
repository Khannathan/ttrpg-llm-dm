// A tiny markdown renderer for codex text: paragraphs, "- " lists, **bold**, *italic*,
// and hard line breaks. It builds React elements, never raw HTML, so model text can't
// inject markup.
import { Fragment, type ReactNode } from "react";

function inline(text: string): ReactNode[] {
  const out: ReactNode[] = [];
  const re = /\*\*(.+?)\*\*|\*(.+?)\*/g;
  let last = 0;
  let m: RegExpExecArray | null;
  let i = 0;
  while ((m = re.exec(text))) {
    if (m.index > last) out.push(text.slice(last, m.index));
    out.push(m[1] !== undefined ? <strong key={i++}>{m[1]}</strong> : <em key={i++}>{m[2]}</em>);
    last = m.index + m[0].length;
  }
  if (last < text.length) out.push(text.slice(last));
  return out;
}

function lines(text: string): ReactNode[] {
  return text.split(/ {2}\n|\n/).flatMap((line, i) => (i === 0 ? inline(line) : [<br key={`br${i}`} />, ...inline(line)]));
}

export function Markdown({ text }: { text: string }) {
  const blocks = text.trim().split(/\n{2,}/);
  return (
    <div className="md">
      {blocks.map((block, i) => {
        const rows = block.split("\n");
        if (rows.every((r) => r.startsWith("- "))) {
          return (
            <ul key={i}>
              {rows.map((r, j) => (
                <li key={j}>{inline(r.slice(2))}</li>
              ))}
            </ul>
          );
        }
        return <p key={i}>{lines(block)}</p>;
      })}
    </div>
  );
}

export function Paragraphs({ text }: { text: string }) {
  return (
    <>
      {text
        .split(/\n+/)
        .filter(Boolean)
        .map((p, i) => (
          <Fragment key={i}>
            <p>{inline(p)}</p>
          </Fragment>
        ))}
    </>
  );
}
