import {
  ChevronDown,
  ChevronRight,
  FileSearch,
  Loader2,
  RotateCcw,
  Search,
} from "lucide-react";
import { useMemo, useState, type FormEvent } from "react";
import { queryAuditEvents } from "../api/client";
import type { AuditEventItem } from "../types/domain";
import { StatusBadge } from "./StatusBadge";

type FilterMode = "event_type" | "entity_key" | "actor_id";

const PRESET_EVENT_TYPES = [
  "ALLOCATION_CREATED",
  "TASK_CLAIMED",
  "TASK_DELIVERED",
  "DONATION_RECEIVED",
  "CENTRE_UPDATED",
  "AUTH_FORBIDDEN",
];

function auditEventTone(
  eventType: string
): "success" | "info" | "warning" | "danger" | "neutral" {
  if (eventType.includes("FORBIDDEN") || eventType.includes("FAILED")) {
    return "danger";
  }
  if (
    eventType.includes("DELIVERED") ||
    eventType.includes("RECEIVED") ||
    eventType.includes("FULFILLED")
  ) {
    return "success";
  }
  if (
    eventType.includes("ALLOCATION") ||
    eventType.includes("TASK") ||
    eventType.includes("SHELTER")
  ) {
    return "info";
  }
  if (eventType.includes("CANCEL") || eventType.includes("REDUCE")) {
    return "warning";
  }
  return "neutral";
}

export function AuditEventsPanel() {
  const [filterMode, setFilterMode] = useState<FilterMode>("event_type");
  const [filterValue, setFilterValue] = useState("TASK_DELIVERED");
  const [searchQuery, setSearchQuery] = useState("");
  const [limit, setLimit] = useState(25);
  const [events, setEvents] = useState<AuditEventItem[]>([]);
  const [nextCursor, setNextCursor] = useState<string | null>(null);
  const [hasSearched, setHasSearched] = useState(false);
  const [loading, setLoading] = useState(false);
  const [loadingMore, setLoadingMore] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [expandedId, setExpandedId] = useState<string | null>(null);

  async function runQuery(append: boolean, cursor?: string | null) {
    const trimmed = filterValue.trim();
    if (!trimmed) {
      setErrorMsg("Enter a filter value to query audit events.");
      return;
    }
    setErrorMsg(null);
    if (append) {
      setLoadingMore(true);
    } else {
      setLoading(true);
      setHasSearched(true);
    }

    try {
      const resp = await queryAuditEvents({
        entityKey: filterMode === "entity_key" ? trimmed : undefined,
        actorId: filterMode === "actor_id" ? trimmed : undefined,
        eventType: filterMode === "event_type" ? trimmed : undefined,
        limit,
        cursor: append ? cursor : undefined,
      });
      setEvents((prev) => (append ? [...prev, ...resp.events] : resp.events));
      setNextCursor(resp.next_cursor);
    } catch (err) {
      setErrorMsg(
        err instanceof Error ? err.message : "Failed to load audit events."
      );
    } finally {
      setLoading(false);
      setLoadingMore(false);
    }
  }

  function handleSubmit(e: FormEvent) {
    e.preventDefault();
    if (loading || loadingMore) return;
    void runQuery(false);
  }

  function handleClearFilters() {
    setFilterMode("event_type");
    setFilterValue("TASK_DELIVERED");
    setSearchQuery("");
    setLimit(25);
    setEvents([]);
    setNextCursor(null);
    setHasSearched(false);
    setErrorMsg(null);
  }

  const visibleEvents = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    if (!q) return events;
    return events.filter((ev) =>
      [ev.event_id, ev.event_type, ev.entity_key, ev.actor_id, ev.reason]
        .filter(Boolean)
        .some((field) => String(field).toLowerCase().includes(q))
    );
  }, [events, searchQuery]);

  return (
    <section className="br-card space-y-5 p-5 sm:p-6">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2.5">
          <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-[#DCEFE8] text-[#073B2A]">
            <FileSearch className="h-5 w-5" />
          </div>
          <div>
            <h2 className="text-base font-bold text-[#172820]">
              Admin Audit Trail
            </h2>
            <p className="text-xs text-[#68766E]">
              Read-only, append-only AuditEvents log (newest first).
            </p>
          </div>
        </div>
        <button
          type="button"
          onClick={handleClearFilters}
          className="br-btn-secondary px-3 py-1.5 text-xs"
        >
          <RotateCcw className="h-3.5 w-3.5" /> Clear Filters
        </button>
      </div>

      <form onSubmit={handleSubmit} className="space-y-3">
        <div className="grid gap-2 sm:grid-cols-4">
          <select
            aria-label="Audit filter type"
            value={filterMode}
            onChange={(e) => {
              const next = e.target.value as FilterMode;
              setFilterMode(next);
              setFilterValue(
                next === "event_type"
                  ? "TASK_DELIVERED"
                  : next === "entity_key"
                    ? "CTR-"
                    : ""
              );
            }}
            className="br-input text-xs"
          >
            <option value="event_type">Event Type</option>
            <option value="entity_key">Entity Key</option>
            <option value="actor_id">Actor ID (sub)</option>
          </select>

          <input
            type="text"
            value={filterValue}
            onChange={(e) => setFilterValue(e.target.value)}
            placeholder={
              filterMode === "event_type"
                ? "e.g. TASK_DELIVERED"
                : filterMode === "entity_key"
                  ? "e.g. ALLOC#... or CTR-..."
                  : "Cognito user sub UUID"
            }
            className="br-input font-mono text-xs sm:col-span-2"
          />

          <div className="flex gap-2">
            <select
              aria-label="Page size"
              value={limit}
              onChange={(e) => setLimit(Number(e.target.value))}
              className="br-input w-20 px-2 text-xs"
            >
              <option value={10}>10</option>
              <option value={25}>25</option>
              <option value={50}>50</option>
            </select>
            <button
              type="submit"
              disabled={loading || loadingMore}
              className="br-btn-primary flex-1 px-3 py-2 text-xs"
            >
              {loading ? "Querying..." : "Query"}
            </button>
          </div>
        </div>

        <div className="relative">
          <Search className="pointer-events-none absolute left-3 top-2.5 h-3.5 w-3.5 text-[#68766E]" />
          <input
            type="text"
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            placeholder="Search loaded results by event ID, entity, actor, or reason..."
            className="br-input pl-8 text-xs"
          />
        </div>

        {filterMode === "event_type" && (
          <div className="flex flex-wrap gap-1.5">
            {PRESET_EVENT_TYPES.map((preset) => (
              <button
                key={preset}
                type="button"
                onClick={() => setFilterValue(preset)}
                className={`rounded-lg border px-2.5 py-1 font-mono text-[11px] transition-colors ${
                  filterValue === preset
                    ? "border-[#073B2A] bg-[#DCEFE8] font-semibold text-[#073B2A]"
                    : "border-[#D5CFC2] bg-[#F8F7F2] text-[#37473F] hover:bg-[#F2EFE8]"
                }`}
              >
                {preset}
              </button>
            ))}
          </div>
        )}
      </form>

      {errorMsg && <div className="br-alert-error">{errorMsg}</div>}

      {!hasSearched ? (
        <div className="br-card-subtle p-6 text-center text-xs text-[#68766E]">
          Select an Event Type, Entity Key, or Actor ID above and click{" "}
          <strong>Query</strong> to inspect audit events.
        </div>
      ) : loading ? (
        <div className="flex items-center gap-2 text-xs text-[#68766E]">
          <Loader2 className="h-4 w-4 animate-spin" /> Querying audit events...
        </div>
      ) : visibleEvents.length === 0 ? (
        <div className="br-card-subtle p-6 text-center text-xs text-[#68766E]">
          No audit events matched this query.
        </div>
      ) : (
        <div className="space-y-2.5">
          {visibleEvents.map((ev) => {
            const isExpanded = expandedId === ev.event_id;
            const hasPayload = Boolean(ev.before_state || ev.after_state);
            return (
              <div
                key={ev.event_id}
                className="br-card-subtle space-y-2 p-3.5 text-xs"
              >
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <div className="space-y-0.5">
                    <div className="flex flex-wrap items-center gap-2">
                      <StatusBadge
                        label={ev.event_type}
                        tone={auditEventTone(ev.event_type)}
                      />
                      <span className="font-mono text-[#172820]">
                        {ev.entity_key}
                      </span>
                    </div>
                    <p className="font-mono text-[11px] text-[#68766E]">
                      ID: {ev.event_id} · Actor: {ev.actor_id} ({ev.actor_role})
                    </p>
                    {ev.reason && (
                      <p className="text-[11px] text-[#37473F]">
                        Reason: {ev.reason}
                      </p>
                    )}
                  </div>

                  <div className="flex items-center gap-2">
                    <span className="font-mono text-[11px] text-[#68766E]">
                      {ev.created_at}
                    </span>
                    {hasPayload && (
                      <button
                        type="button"
                        onClick={() =>
                          setExpandedId(isExpanded ? null : ev.event_id)
                        }
                        className="br-btn-secondary px-2 py-1 text-[11px]"
                      >
                        {isExpanded ? (
                          <ChevronDown className="h-3.5 w-3.5" />
                        ) : (
                          <ChevronRight className="h-3.5 w-3.5" />
                        )}
                        Details
                      </button>
                    )}
                  </div>
                </div>

                {isExpanded && hasPayload && (
                  <div className="grid gap-2 border-t border-[#E6E2D8] pt-2 sm:grid-cols-2">
                    {ev.before_state && (
                      <div className="rounded-xl border border-[#E6E2D8] bg-white p-2.5">
                        <p className="mb-1 text-[10px] font-semibold uppercase text-[#68766E]">
                          Before State
                        </p>
                        <pre className="max-h-40 overflow-auto font-mono text-[10px] text-[#37473F]">
                          {JSON.stringify(ev.before_state, null, 2)}
                        </pre>
                      </div>
                    )}
                    {ev.after_state && (
                      <div className="rounded-xl border border-[#E6E2D8] bg-white p-2.5">
                        <p className="mb-1 text-[10px] font-semibold uppercase text-[#68766E]">
                          After State
                        </p>
                        <pre className="max-h-40 overflow-auto font-mono text-[10px] text-[#37473F]">
                          {JSON.stringify(ev.after_state, null, 2)}
                        </pre>
                      </div>
                    )}
                  </div>
                )}
              </div>
            );
          })}

          {nextCursor && (
            <button
              type="button"
              disabled={loadingMore}
              onClick={() => void runQuery(true, nextCursor)}
              className="br-btn-secondary w-full py-2 text-xs"
            >
              {loadingMore ? "Loading more..." : "Load More Events"}
            </button>
          )}
        </div>
      )}
    </section>
  );
}
