"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import { ToolResult } from "@/components/results";
import { Button } from "@/components/ui/button";
import {
  api, errorText, gamePath, type ChatResponse, type Game, type Progress, type Result,
} from "@/lib/velvet";

const tools = [
  { id: "fuse", label: "Calculate fusion", field: "Ingredient Personas", placeholder: "Name | Name" },
  { id: "reverse", label: "Find fusion recipes", field: "Result Persona", placeholder: "Persona name" },
  { id: "personas", label: "Search Personas", field: "Persona name", placeholder: "Full or partial name" },
  { id: "affinities", label: "Check weaknesses", field: "Persona or enemy name", placeholder: "Exact name" },
  { id: "item", label: "Find an item", field: "Item name", placeholder: "Exact item name" },
  { id: "social_link", label: "Find a Social Link", field: "Social Link or Confidant", placeholder: "Exact name" },
  { id: "lore", label: "Search lore", field: "Topic", placeholder: "Search the selected game's lore" },
] as const;

interface Turn {
  id: number;
  prompt: string;
  answer: ChatResponse;
}

export function Assistant({ game, progress, token }: { game: Game; progress: Progress; token?: string }) {
  const [mode, setMode] = useState<"chat" | "tools">("chat");
  const [toolId, setToolId] = useState<Result["kind"]>("fuse");
  const [subject, setSubject] = useState("persona");
  const [draft, setDraft] = useState("");
  const [query, setQuery] = useState("");
  const [turns, setTurns] = useState<Turn[]>([]);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  const call = useRef<AbortController | null>(null);
  const turnId = useRef(0);
  const latest = useRef<HTMLDivElement | null>(null);
  const tool = tools.find(({ id }) => id === toolId) ?? tools[0];

  useEffect(() => () => call.current?.abort(), []);

  useEffect(() => {
    if (turns.length && latest.current) latest.current.scrollIntoView({ block: "nearest" });
  }, [turns]);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const text = (mode === "chat" ? draft : query).trim();
    if (!text || call.current || !game.has_pack) return;
    const controller = new AbortController();
    const prompt = mode === "chat" ? text : `${tool.label} · ${text}`;
    const requestTurn = ++turnId.current;
    call.current = controller;
    setPending(true);
    setError("");
    try {
      let answer: ChatResponse;
      if (mode === "chat") {
        answer = await api<ChatResponse>(gamePath(game.game_id, "chat"), {
          signal: controller.signal, token, body: { message: text, ...progress },
        });
        setDraft("");
      } else {
        let args: object = { query: text };
        if (tool.id === "fuse") {
          const ingredients = text.split("|").map((part) => part.trim()).filter(Boolean).map((part) => {
            const match = /^(.*?)\s*@\s*(\d+)$/.exec(part);
            return match ? { persona: match[1], level: Number(match[2]) } : { persona: part };
          });
          if (ingredients.length < 2) throw new Error("Enter at least two Persona names separated by |.");
          args = { ingredients };
        } else if (tool.id === "affinities") {
          args = { query: text, subject_type: subject };
        }
        const result = await api<Result>(gamePath(game.game_id, "tools"), {
          signal: controller.signal, body: { tool: tool.id, arguments: args, ...progress },
        });
        answer = { message: "", results: [result] };
      }
      if (!controller.signal.aborted) {
        setTurns((previous) => [...previous.slice(-19), { id: requestTurn, prompt, answer }]);
      }
    } catch (cause) {
      if (!controller.signal.aborted) setError(errorText(cause));
    } finally {
      if (call.current === controller) call.current = null;
      if (!controller.signal.aborted) setPending(false);
    }
  }

  function chooseTool(id: Result["kind"]) {
    setMode("tools");
    setToolId(id);
    setError("");
  }

  return (
    <>
      <section className="composer" aria-label="Compendium tools">
        <div className="composer-tabs" aria-label="Lookup mode">
          <Button variant="quiet" className="mode" aria-pressed={mode === "chat"} disabled={pending}
            onClick={() => { setMode("chat"); setError(""); }}>Ask Velvet</Button>
          <Button variant="quiet" className="mode" aria-pressed={mode === "tools"} disabled={pending}
            onClick={() => chooseTool(toolId)}>Quick tools</Button>
        </div>
        {!game.has_pack ? (
          <p className="system-status">This game’s data pack isn’t installed yet.</p>
        ) : (
          <form onSubmit={submit}>
            {mode === "chat" ? (
              <>
                <label htmlFor="question">Your question</label>
                <textarea id="question" rows={3} maxLength={1000} required value={draft}
                  placeholder="Ask how to fuse a Persona or where to find an item…"
                  onChange={(event) => setDraft(event.target.value)} />
              </>
            ) : (
              <div className="tool-form">
                <div>
                  <label htmlFor="tool">Tool</label>
                  <select id="tool" value={toolId} onChange={(event) => chooseTool(event.target.value as Result["kind"])}>
                    {tools.map((option) => <option key={option.id} value={option.id}>{option.label}</option>)}
                  </select>
                </div>
                {tool.id === "affinities" && (
                  <div>
                    <label htmlFor="subject">Subject type</label>
                    <select id="subject" value={subject} onChange={(event) => setSubject(event.target.value)}>
                      <option value="persona">Persona</option><option value="enemy">Enemy</option>
                    </select>
                  </div>
                )}
                <div>
                  <label htmlFor="lookup">{tool.field}</label>
                  <input id="lookup" required maxLength={tool.id === "fuse" ? 1000 : 250}
                    value={query} onChange={(event) => setQuery(event.target.value)}
                    placeholder={tool.placeholder}
                    aria-describedby={tool.id === "fuse" ? "fusion-level-hint" : undefined} />
                  {tool.id === "fuse" && <small id="fusion-level-hint" className="muted">Use | between names. Add @ level when current level matters.</small>}
                </div>
              </div>
            )}
            <div className="composer-actions">
              {mode === "chat" && (
                <div className="shortcuts" aria-label="Popular lookups">
                  <Button variant="quiet" disabled={pending} onClick={() => chooseTool("fuse")}>Fusion</Button>
                  <Button variant="quiet" disabled={pending} onClick={() => chooseTool("affinities")}>Weaknesses</Button>
                  <Button variant="quiet" disabled={pending} onClick={() => chooseTool("social_link")}>Social Links</Button>
                </div>
              )}
              <Button type="submit" variant="primary" disabled={pending || !(mode === "chat" ? draft : query).trim()}>
                {pending ? "Looking up…" : mode === "chat" ? "Ask Velvet" : "Run lookup"}
              </Button>
            </div>
          </form>
        )}
        {error && <p role="alert" className="error">{error}</p>}
      </section>
      <div className="transcript" aria-live="polite" aria-relevant="additions text" aria-busy={pending} ref={latest}>
        {turns.map(({ id, prompt, answer }) => (
          <section className="turn" key={id}>
            <div className="turn-prompt"><span>You</span><p>{prompt}</p></div>
            <div className="turn-result">
              {answer.message && <p className={answer.results.length ? "muted" : ""}>{answer.message}</p>}
              {answer.results.map((result, index) => <ToolResult key={`${result.kind}-${index}`} value={result} />)}
            </div>
          </section>
        ))}
      </div>
    </>
  );
}
