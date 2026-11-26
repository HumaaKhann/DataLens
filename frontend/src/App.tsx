interface FoundationCard {
  readonly title: string;
  readonly detail: string;
}

const FOUNDATION_CARDS: readonly FoundationCard[] = [
  {
    title: "Lens 1 — Transaction Analysis",
    detail:
      "Commercial line-item reporting retaining valid identified and unidentified transactions.",
  },
  {
    title: "Lens 2 — Identified-Customer Intelligence",
    detail: "Cohort retention, RFM segmentation, repeat purchasing, and 90-day inactivity risk.",
  },
  {
    title: "Phase 1 Foundation",
    detail:
      "FastAPI service, DuckDB shared configuration, and strict React + TypeScript workbench shell.",
  },
];

export function App() {
  return (
    <main className="shell">
      <header className="hero">
        <p className="eyebrow">DataLens Workbench · Phase 1 Foundation</p>
        <h1>Commercial &amp; Customer Intelligence</h1>
        <p className="subtitle">
          Starter frontend shell verified with React, Vite, and strict TypeScript. Analytical
          dashboards and API integrations will be implemented in subsequent phases.
        </p>
      </header>

      <section className="grid" aria-label="Architecture foundation overview">
        {FOUNDATION_CARDS.map((card) => (
          <article key={card.title} className="card">
            <h2>{card.title}</h2>
            <p>{card.detail}</p>
          </article>
        ))}
      </section>
    </main>
  );
}

export default App;
