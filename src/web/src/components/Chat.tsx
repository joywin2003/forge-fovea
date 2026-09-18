"use client";

import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { ArrowUpRightIcon, PaperPlaneRightIcon } from "@phosphor-icons/react";
import { api, ApiError } from "@/lib/api";
import { examplePrompts } from "@/lib/examples";
import { useRole } from "@/lib/role";
import type { AssistResponse, SearchResponse } from "@/lib/types";
import { AssistantTurn, FailedTurn, PendingTurn, UserTurn, type AssistState } from "./ChatTurn";
import EmptyState from "./EmptyState";

type Turn =
  | { kind: "user"; id: string; text: string }
  | {
      kind: "assistant";
      id: string;
      response: SearchResponse;
      // Filled in after the turn is already on screen.
      assist: AssistResponse | null;
      assistState: AssistState;
    }
  | { kind: "failed"; id: string; message: string };

// Only used to size the loading skeleton before the first response reveals the
// real K. Chat never sends K; the backend takes it from settings.
const SKELETON_K = 3;

export default function Chat() {
  const { role } = useRole();
  const [turns, setTurns] = useState<Turn[]>([]);
  const [draft, setDraft] = useState("");
  const [pending, setPending] = useState(false);
  const bottom = useRef<HTMLDivElement>(null);
  const composer = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    bottom.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [turns, pending]);

  // Grow the composer with the draft, up to the max height the class sets.
  useLayoutEffect(() => {
    const field = composer.current;
    if (!field) return;
    field.style.height = "auto";
    field.style.height = `${field.scrollHeight}px`;
  }, [draft]);

  async function send(query: string) {
    const trimmed = query.trim();
    if (!trimmed || pending) return;

    const id = `${Date.now()}`;
    setTurns((previous) => [...previous, { kind: "user", id, text: trimmed }]);
    setDraft("");
    setPending(true);

    const turnId = `${id}-a`;
    try {
      const response = await api.search(role, trimmed);
      setTurns((previous) => [
        ...previous,
        { kind: "assistant", id: turnId, response, assist: null, assistState: "loading" },
      ]);
      // Deliberately not awaited: the results are already rendered, and the
      // summary is a second, slower call that should not hold them up or block
      // the composer. Nothing after this point can fail the search.
      if (response.results.length > 0) void summarise(turnId, trimmed);
    } catch (error) {
      const message = error instanceof ApiError ? error.message : "the API is not reachable";
      setTurns((previous) => [...previous, { kind: "failed", id: turnId, message }]);
    } finally {
      setPending(false);
    }
  }

  /** Fetch the model's copy and fold it into an already-rendered turn.
   *
   *  This re-runs retrieval server-side, since /search/assist takes a query
   *  rather than a result set. That is the price of showing results before the
   *  summary; the query vector is cached by then, so the second pass is the
   *  cheaper one. */
  async function summarise(turnId: string, query: string) {
    const settle = (assist: AssistResponse | null, assistState: AssistState) =>
      setTurns((previous) =>
        previous.map((turn) =>
          turn.kind === "assistant" && turn.id === turnId ? { ...turn, assist, assistState } : turn
        )
      );
    try {
      settle(await api.assist(role, query), "ready");
    } catch {
      // A missing Bedrock key or a throttled model must not disturb a search
      // that already succeeded, so this degrades to no summary at all.
      settle(null, "failed");
    }
  }

  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="min-h-0 flex-1 overflow-y-auto pb-6">
        {turns.length === 0 && !pending ? (
          <EmptyState
            title="ask for a product"
            body="One question in plain language. Hybrid retrieval over 1.2M products, then Claude summarises what came back."
          >
            <div className="mx-auto flex max-w-[30rem] flex-col gap-2">
              {examplePrompts.map((prompt) => (
                <button
                  key={prompt}
                  type="button"
                  onClick={() => send(prompt)}
                  className="card-lift group flex items-center justify-between gap-3 px-3.5 py-2.5 text-left text-[0.8125rem] text-muted-foreground hover:text-foreground"
                >
                  {prompt}
                  <ArrowUpRightIcon
                    size={12}
                    weight="bold"
                    className="shrink-0 text-faint transition-colors duration-200 group-hover:text-foreground"
                  />
                </button>
              ))}
            </div>
          </EmptyState>
        ) : (
          <div className="flex flex-col gap-8">
            {turns.map((turn) =>
              turn.kind === "user" ? (
                <UserTurn key={turn.id} text={turn.text} />
              ) : turn.kind === "assistant" ? (
                <AssistantTurn
                  key={turn.id}
                  response={turn.response}
                  assist={turn.assist}
                  assistState={turn.assistState}
                />
              ) : (
                <FailedTurn key={turn.id} message={turn.message} />
              )
            )}
            {pending && <PendingTurn k={SKELETON_K} />}
          </div>
        )}
        <div ref={bottom} />
      </div>

      {/* Extra bottom room under md so the floating nav pill cannot cover it. */}
      <div className="bg-background/80 pb-24 pt-2 backdrop-blur md:pb-6">
        {/* Focus is carried on the wrapper rather than the textarea so the
            whole composer responds, which is what the eye reads as "active". */}
        <div className="card-surface flex items-end gap-2 p-2 transition-colors duration-200 focus-within:border-white/25">
          <textarea
            ref={composer}
            value={draft}
            onChange={(event) => setDraft(event.target.value)}
            onKeyDown={(event) => {
              // Enter sends; Shift+Enter is a newline, as in every chat.
              if (event.key === "Enter" && !event.shiftKey) {
                event.preventDefault();
                void send(draft);
              }
            }}
            rows={1}
            placeholder="Ask for a product…"
            aria-label="Search query"
            className="max-h-32 flex-1 resize-none bg-transparent px-2.5 py-2 text-sm leading-relaxed placeholder:text-faint focus:outline-none"
          />
          <button
            type="button"
            onClick={() => void send(draft)}
            disabled={pending || draft.trim().length === 0}
            aria-label="Send"
            className="rounded-md bg-accent p-2.5 text-accent-foreground transition-opacity duration-200 disabled:opacity-30"
          >
            <PaperPlaneRightIcon size={14} weight="fill" />
          </button>
        </div>
        <p className="meta mt-2 hidden justify-end gap-3 md:flex">
          <span>enter to send</span>
          <span>shift + enter for a newline</span>
        </p>
      </div>
    </div>
  );
}
