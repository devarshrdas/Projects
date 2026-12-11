"use client";

import { useEffect, useState, type CSSProperties } from "react";
import Link from "next/link";
import { Account, useSession } from "@/components/account";
import { Assistant } from "@/components/assistant";
import { Button } from "@/components/ui/button";
import { api, errorText, readableAccent, type Game, type Progress } from "@/lib/velvet";

const initialProgress: Progress = { spoiler_level: 0, in_game_month: 0 };

export function Workspace() {
  const [games, setGames] = useState<Game[]>([]);
  const [activeId, setActiveId] = useState("");
  const [progressByGame, setProgressByGame] = useState<Record<string, Progress>>({});
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const [attempt, setAttempt] = useState(0);
  const session = useSession();

  useEffect(() => {
    const controller = new AbortController();
    api<Game[]>("games", { signal: controller.signal }).then((entries) => {
      if (controller.signal.aborted) return;
      setGames(entries);
      setActiveId((id) => {
        const available = entries.filter((game) => game.is_active);
        return available.find((game) => game.game_id === id)?.game_id ??
          available.find((game) => game.has_pack)?.game_id ?? available[0]?.game_id ?? "";
      });
      setLoading(false);
    }).catch((cause) => {
      if (controller.signal.aborted) return;
      setError(errorText(cause));
      setLoading(false);
    });
    return () => controller.abort();
  }, [attempt]);

  const game = games.find((entry) => entry.game_id === activeId);
  const progress = progressByGame[activeId] ?? initialProgress;
  const accent = readableAccent(game?.theme.accent ?? "");
  const workspaceStyle = { "--game-accent": accent } as CSSProperties;

  function changeProgress(next: Partial<Progress>) {
    setProgressByGame((previous) => ({
      ...previous, [activeId]: { ...(previous[activeId] ?? initialProgress), ...next },
    }));
  }

  return (
    <div className="workspace" style={workspaceStyle}>
      <a className="skip-link" href="#main">Skip to assistant</a>
      <header className="topbar">
        <Link className="wordmark" href="/" aria-label="Velvet Room home">
          <span className="brand-mark" aria-hidden="true" />
          <span>Velvet Room</span>
        </Link>
        <Account key={`${session?.user.id ?? "guest"}:${game?.game_id ?? ""}`}
          session={session} gameId={game?.game_id} />
      </header>
      <div className="desk">
        <aside className="rail" aria-label="Game and spoiler controls">
          <section aria-labelledby="games-heading">
            <h2 id="games-heading">Games</h2>
            {loading ? <p className="muted" role="status">Loading games…</p> : (
              <ul className="game-list">
                {games.map((entry) => (
                  <li key={entry.game_id}>
                    {entry.is_active ? (
                      <button className="game-option" type="button" aria-pressed={entry.game_id === activeId}
                        onClick={() => setActiveId(entry.game_id)}>
                        <span className="game-dot" aria-hidden="true" />{entry.display_name}
                      </button>
                    ) : (
                      <div className="game-option game-option--inactive">
                        <span className="game-dot" aria-hidden="true" />
                        <div>{entry.display_name}<small className="status-tag">{entry.has_pack ? "Day-1 ready" : "Coming soon"}</small></div>
                      </div>
                    )}
                  </li>
                ))}
              </ul>
            )}
          </section>
          <section className="spoiler-settings" aria-labelledby="spoiler-heading">
            <h2 id="spoiler-heading">Spoiler filter</h2>
            <label htmlFor="spoiler-level">Spoiler level</label>
            <select id="spoiler-level" value={progress.spoiler_level} disabled={!game}
              onChange={(event) => changeProgress({ spoiler_level: Number(event.target.value) })}>
              <option value={0}>0 · Spoiler-free</option>
              <option value={1}>1 · Early spoilers</option>
              <option value={2}>2 · Mid-game spoilers</option>
              <option value={3}>3 · Late spoilers</option>
            </select>
            <label htmlFor="story-month">Story month</label>
            <input id="story-month" value={progress.in_game_month} type="number" min={0} max={32767}
              step={1} disabled={!game} aria-describedby="story-month-hint"
              onChange={(event) => {
                const value = event.target.valueAsNumber;
                changeProgress({ in_game_month: Number.isFinite(value) ? Math.max(0, Math.min(32767, Math.trunc(value))) : 0 });
              }} />
            <small id="story-month-hint" className="muted">0 before starting. Count from the game’s first month.</small>
          </section>
        </aside>
        <main id="main" className="main-column">
          <div className="main-header">
            <h1>Compendium assistant</h1>
            <p>Plan fusions, check weaknesses, and look up game guides within your spoiler limits.</p>
          </div>
          {error ? (
            <section className="system-status" aria-label="Catalog status">
              <p role="alert" className="error">{error}</p>
              <Button onClick={() => { setError(""); setLoading(true); setAttempt(attempt + 1); }}>Retry catalog</Button>
            </section>
          ) : game ? (
            <Assistant
              key={`${game.game_id}:${progress.spoiler_level}:${progress.in_game_month}:${session?.user.id ?? "guest"}`}
              game={game} progress={progress} token={session?.access_token}
            />
          ) : (
            <p className="system-status" role="status">{loading ? "Opening the compendium…" : "No games are available."}</p>
          )}
        </main>
      </div>
    </div>
  );
}
