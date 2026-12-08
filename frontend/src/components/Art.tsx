// Pictures for cards and foes: plain ASCII in one ink colour (see app/art/). The rarity
// border around the card is the only colour. A picture still being drawn shows a faint frame.

export function AsciiArt({ rows, big = false }: { rows: string[] | null | undefined; big?: boolean }) {
  if (rows === undefined) return null; // this view doesn't carry pictures
  if (!rows)
    return (
      <pre className={`ascii-art ascii-pending${big ? " ascii-big" : ""}`} aria-hidden="true">
        {"\n\n   being drawn…\n\n"}
      </pre>
    );
  return (
    <pre className={`ascii-art${big ? " ascii-big" : ""}`} aria-hidden="true">
      {rows.join("\n")}
    </pre>
  );
}
