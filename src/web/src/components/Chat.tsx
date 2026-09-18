"use client";

import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { PaperPlaneRightIcon } from "@phosphor-icons/react";
import { api, ApiError } from "@/lib/api";
import { examplePrompts } from "@/lib/examples";
import { useRole } from "@/lib/role";
import type { SearchResponse } from "@/lib/types";
import { AssistantTurn, FailedTurn, PendingTurn, UserTurn } from "./ChatTurn";
import EmptyState from "./EmptyState";

type Turn =
  | { kind: "user"; id: string; text: string }
  | { kind: "assistant"; id: string; response: SearchResponse }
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

    try {
      const response = await api.search(role, trimmed);
      setTurns((previous) => [...previous, { kind: "assistant", id: `${id}-a`, response }]);
    } catch (error) {
      const message = error instanceof ApiError ? error.message : "the API is not reachable";
      setTurns((previous) => [...previous, { kind: "failed", id: `${id}-a`, message }]);
    } finally {
      setPending(false);
    }
  }

  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="min-h-0 flex-1 overflow-y-auto pb-6">
        {turns.length === 0 && !pending ? (
          <EmptyState
            title="ask for a product"
            body="One question in plain language. The backend does hybrid retrieval and returns the top K matches as cards."
          >
            <div className="flex flex-wrap justify-center gap-2">
              {examplePrompts.map((prompt) => (
                <button
                  key={prompt}
                  type="button"
                  onClick={() => send(prompt)}
                  className="card-lift px-3 py-1.5 text-xs text-muted-foreground hover:text-foreground"
                >
                  {prompt}
                </button>
              ))}
            </div>
          </EmptyState>
        ) : (
          <div className="flex flex-col gap-6">
            {turns.map((turn) =>
              turn.kind === "user" ? (
                <UserTurn key={turn.id} text={turn.text} />
              ) : turn.kind === "assistant" ? (
                <AssistantTurn key={turn.id} response={turn.response} />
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
        <div className="card-surface flex items-end gap-2 p-2">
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
            placeholder="best shoes for running joggers"
            aria-label="Search query"
            className="max-h-32 flex-1 resize-none bg-transparent px-2 py-1.5 text-sm placeholder:text-faint focus:outline-none"
          />
          <button
            type="button"
            onClick={() => void send(draft)}
            disabled={pending || draft.trim().length === 0}
            aria-label="Send"
            className="rounded-md bg-accent p-2 text-accent-foreground transition-opacity duration-200 disabled:opacity-30"
          >
            <PaperPlaneRightIcon size={14} weight="fill" />
          </button>
        </div>
      </div>
    </div>
  );
}
