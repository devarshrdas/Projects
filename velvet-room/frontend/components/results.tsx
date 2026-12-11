import type { Fusion, Persona, Result } from "@/lib/velvet";

const kindName = {
  normal: "Normal fusion",
  triangle: "Triangle fusion",
  rank_shift: "Rank-shift fusion",
  special: "Special fusion",
};

function PersonaDetails({ persona }: { persona: Persona }) {
  return <><strong>{persona.name}</strong> <span className="muted">{persona.arcana} · Lv. {persona.base_level}</span></>;
}

function FusionCard({ fusion }: { fusion: Fusion }) {
  return (
    <article className="fusion-result">
      <div className="fusion-result-heading">
        <PersonaDetails persona={fusion.result} />
        <span className="tag">{kindName[fusion.kind]}</span>
      </div>
      <ul className="ingredient-list" aria-label="Ingredients">
        {fusion.ingredients.map((persona, index) => (
          <li key={`${persona.id}-${index}`}><PersonaDetails persona={persona} /></li>
        ))}
      </ul>
      {fusion.inheritable_skills.length > 0 && (
        <details>
          <summary>Inheritable skills</summary>
          <p>{fusion.inheritable_skills.map((skill) => skill.name).join(", ")}</p>
        </details>
      )}
    </article>
  );
}

function Empty() {
  return <p className="muted">No matching result in this game at your current spoiler limits.</p>;
}

export function ToolResult({ value }: { value: Result }) {
  switch (value.kind) {
    case "fuse":
      return value.data ? <FusionCard fusion={value.data} /> : <Empty />;
    case "reverse":
      return value.data.recipes.length ? (
        <div className="table-frame">
          <table>
            <caption className="sr-only">Fusion recipes for {value.data.persona?.name}</caption>
            <thead><tr><th scope="col">Ingredients</th><th scope="col">Method</th></tr></thead>
            <tbody>{value.data.recipes.map((fusion) => (
              <tr key={fusion.ingredients.map((persona) => persona.id).join("|")}>
                <td>{fusion.ingredients.map((persona) => persona.name).join(" + ")}</td>
                <td>{kindName[fusion.kind]}</td>
              </tr>
            ))}</tbody>
          </table>
          {value.data.truncated && <p className="muted">Showing the first 15 recipes.</p>}
        </div>
      ) : <Empty />;
    case "personas":
      return value.data.personas.length ? (
        <ul className="result-list">
          {value.data.personas.map((persona) => <li key={persona.id}><PersonaDetails persona={persona} /></li>)}
        </ul>
      ) : <Empty />;
    case "affinities": {
      const affinities = Object.entries(value.data.affinities);
      return value.data.subject && affinities.length ? (
        <div>
          <h3>{value.data.subject}</h3>
          <dl className="affinity-list">{affinities.map(([name, affinity]) => (
            <div key={name}><dt>{name}</dt><dd className={affinity === "weak" ? "weakness" : ""}>{affinity}</dd></div>
          ))}</dl>
        </div>
      ) : <Empty />;
    }
    case "item":
      return value.data?.locations.length ? (
        <div>
          <h3>{value.data.name}</h3>
          <ul className="result-list">{value.data.locations.map((entry, index) => (
            <li key={index}><strong>{entry.location}</strong> <span className="muted">{entry.method.replaceAll("_", " ")}</span>
              {entry.details && <p>{entry.details}</p>}
            </li>
          ))}</ul>
        </div>
      ) : <Empty />;
    case "social_link":
      return value.data?.entries.length ? (
        <div><h3>{value.data.name}</h3><ul className="result-list">{value.data.entries.map((entry, index) => (
          <li key={index}><strong>Rank {entry.rank}</strong><p>{entry.content}</p></li>
        ))}</ul></div>
      ) : <Empty />;
    case "lore":
      return value.data.length ? (
        <ul className="result-list">{value.data.map((entry, index) => (
          <li key={index}><p>{entry.content}</p><small className="muted">{entry.source}</small></li>
        ))}</ul>
      ) : <Empty />;
  }
}
