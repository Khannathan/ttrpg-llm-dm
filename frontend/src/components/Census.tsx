import { useEffect, useState } from "react";
import { api, type CensusData } from "../api";

/** What each continent holds against what its size calls for (backend app/worldgen/census.py). */
export function CensusTable({ data }: { data: CensusData }) {
  return (
    <div className="census">
      {data.continents.map((c) => (
        <div key={c.index} className="census-continent">
          {data.continents.length > 1 && (
            <h4>
              {c.name || `Continent ${c.index + 1}`}
              {c.levels && (
                <span className="hint">
                  {" "}
                  levels {c.levels[0]}-{c.levels[1]}
                  {c.endgame ? " (Endgame)" : ""}
                </span>
              )}
            </h4>
          )}
          <table className="census-totals">
            <tbody>
              {c.rows.map((r) => (
                <tr key={r.kind} className={r.have < r.want ? "census-short" : ""}>
                  <td>{r.label}</td>
                  <td className="num">
                    {r.have} of {r.want}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          {c.short.length > 0 && (
            <ul className="small census-notes">
              {c.short.map((s, i) => (
                <li key={i}>{s}</li>
              ))}
            </ul>
          )}
          <details>
            <summary className="small">By region</summary>
            <table className="census-regions small">
              <thead>
                <tr>
                  <th>Region</th>
                  <th className="num">Towns</th>
                  <th className="num">Places</th>
                  <th className="num">Plants</th>
                  <th className="num">Animals</th>
                  <th className="num">Foes</th>
                </tr>
              </thead>
              <tbody>
                {c.regions.map((r) => (
                  <tr key={r.name}>
                    <td>
                      {r.name}
                      {r.ruler ? <span className="muted"> ({r.ruler})</span> : null}
                    </td>
                    <td className="num">{r.settlements}</td>
                    <td className="num">{r.points}</td>
                    <td className="num">{r.plants}</td>
                    <td className="num">{r.animals}</td>
                    <td className="num">{r.foes}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </details>
        </div>
      ))}
    </div>
  );
}

/** The census of a finished world, folded away (it names places the player hasn't found). */
export function WorldCensus({ worldId }: { worldId: string }) {
  const [data, setData] = useState<CensusData | null>(null);
  const [open, setOpen] = useState(false);
  useEffect(() => {
    if (open && !data) api.census(worldId).then(setData).catch(() => {});
  }, [open, worldId, data]);
  return (
    <details className="panel" onToggle={(e) => setOpen((e.target as HTMLDetailsElement).open)}>
      <summary>
        <strong>World census</strong> <span className="muted small">(spoilers: names every region)</span>
      </summary>
      {data ? <CensusTable data={data} /> : <p className="muted small">Counting…</p>}
    </details>
  );
}
