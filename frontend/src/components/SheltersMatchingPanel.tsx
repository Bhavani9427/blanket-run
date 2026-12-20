import { Compass, Loader2, RefreshCw, Sparkles } from "lucide-react";
import { useCallback, useEffect, useState, type FormEvent } from "react";
import {
  ApiError,
  createAllocationRun,
  createShelterRequest,
  listShelterRequests,
  recommendMatches,
  reduceShelterRequest,
  updateShelterRequest,
} from "../api/client";
import type {
  AllocationStepInput,
  BlanketType,
  MatchRecommendResponse,
  ShelterRequestItem,
  ShelterRequestStatus,
  UrgencyLevel,
} from "../types/domain";
import { StatusBadge } from "./StatusBadge";

const BLANKET_TYPES: BlanketType[] = [
  "HEAVY_WOOL",
  "THERMAL_FLEECE",
  "QUILT",
  "KIDS_BLANKET",
];

const URGENCIES: UrgencyLevel[] = ["CRITICAL", "HIGH", "MEDIUM", "LOW"];

function urgencyTone(urgency: UrgencyLevel) {
  if (urgency === "CRITICAL") return "danger";
  if (urgency === "HIGH") return "warning";
  if (urgency === "MEDIUM") return "info";
  return "neutral";
}

interface SheltersMatchingPanelProps {
  canManage: boolean;
  onAllocationCreated: (runId: string) => void;
}

export function SheltersMatchingPanel({
  canManage,
  onAllocationCreated,
}: SheltersMatchingPanelProps) {
  const [requests, setRequests] = useState<ShelterRequestItem[]>([]);
  const [statusFilter, setStatusFilter] = useState<ShelterRequestStatus>("OPEN");
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState(false);
  const [statusMsg, setStatusMsg] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  // Create form
  const [shelterName, setShelterName] = useState("");
  const [zone, setZone] = useState("");
  const [lat, setLat] = useState("");
  const [lng, setLng] = useState("");
  const [itemType, setItemType] = useState<BlanketType>("HEAVY_WOOL");
  const [requestedQty, setRequestedQty] = useState(25);
  const [urgency, setUrgency] = useState<UrgencyLevel>("HIGH");
  const [notes, setNotes] = useState("");

  // Active selection for matching / reduce / increase
  const [activeReq, setActiveReq] = useState<ShelterRequestItem | null>(null);
  const [matchResult, setMatchResult] = useState<MatchRecommendResponse | null>(null);
  const [reduceQty, setReduceQty] = useState<number>(0);
  const [reduceReason, setReduceReason] = useState("");
  const [increaseQty, setIncreaseQty] = useState<number>(0);

  const loadRequests = useCallback(async () => {
    setLoading(true);
    setErrorMsg(null);
    try {
      const items = await listShelterRequests({ status: statusFilter });
      setRequests(items);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to load shelter requests.");
    } finally {
      setLoading(false);
    }
  }, [statusFilter]);

  useEffect(() => {
    void loadRequests();
  }, [loadRequests]);

  async function handleCreate(e: FormEvent) {
    e.preventDefault();
    if (busy) return;
    setStatusMsg(null);
    setErrorMsg(null);

    const parsedLat = Number(lat.trim());
    const parsedLng = Number(lng.trim());
    if (
      !lat.trim() ||
      !Number.isFinite(parsedLat) ||
      parsedLat < -90 ||
      parsedLat > 90
    ) {
      setErrorMsg("Latitude must be a valid number between -90 and 90.");
      return;
    }
    if (
      !lng.trim() ||
      !Number.isFinite(parsedLng) ||
      parsedLng < -180 ||
      parsedLng > 180
    ) {
      setErrorMsg("Longitude must be a valid number between -180 and 180.");
      return;
    }

    setBusy(true);
    try {
      const created = await createShelterRequest({
        shelter_name: shelterName,
        zone,
        lat: parsedLat,
        lng: parsedLng,
        item_type: itemType,
        requested_qty: Number(requestedQty),
        urgency,
        notes: notes.trim() || undefined,
      });
      setStatusMsg(`Created shelter request ${created.request_id}.`);
      setShelterName("");
      setZone("");
      setLat("");
      setLng("");
      setNotes("");
      await loadRequests();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to create shelter request.");
    } finally {
      setBusy(false);
    }
  }

  async function handleRecommend(req: ShelterRequestItem) {
    if (busy) return;
    setBusy(true);
    setErrorMsg(null);
    setStatusMsg(null);
    setActiveReq(req);
    setReduceQty(req.requested_qty);
    setIncreaseQty(req.requested_qty);
    try {
      const res = await recommendMatches(req.shelter_id, req.request_id);
      setMatchResult(res);
    } catch (err) {
      setMatchResult(null);
      setErrorMsg(err instanceof Error ? err.message : "Failed to compute matches.");
    } finally {
      setBusy(false);
    }
  }

  async function handleAllocatePlan() {
    if (!activeReq || !matchResult || busy) return;
    const steps: AllocationStepInput[] = matchResult.recommendations
      .filter((r) => r.suggested_qty > 0)
      .map((r) => ({
        centre_id: r.centre_id,
        shelter_id: activeReq.shelter_id,
        request_id: activeReq.request_id,
        item_type: r.item_type,
        quantity: r.suggested_qty,
      }));
    if (steps.length === 0) return;

    setBusy(true);
    setErrorMsg(null);
    setStatusMsg(null);
    try {
      const run = await createAllocationRun(steps);
      setStatusMsg(`AllocationRun ${run.run_id} finished with status ${run.status}.`);
      await loadRequests();
      onAllocationCreated(run.run_id);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to execute allocation run.");
    } finally {
      setBusy(false);
    }
  }

  async function handleReduce(e: FormEvent) {
    e.preventDefault();
    if (!activeReq || busy) return;
    setBusy(true);
    setErrorMsg(null);
    setStatusMsg(null);
    try {
      const res = await reduceShelterRequest(
        activeReq.shelter_id,
        activeReq.request_id,
        Number(reduceQty),
        reduceReason
      );
      setStatusMsg(
        `Reduced ${activeReq.request_id} to ${res.request.requested_qty} (released ${res.released_qty} open units).`
      );
      setActiveReq(res.request);
      setReduceReason("");
      await loadRequests();
    } catch (err) {
      if (err instanceof ApiError && err.status === 409) {
        setErrorMsg(`Conflict (${err.errorCode}): ${err.message}`);
      } else {
        setErrorMsg(err instanceof Error ? err.message : "Failed to reduce requirement.");
      }
    } finally {
      setBusy(false);
    }
  }

  async function handleIncrease(e: FormEvent) {
    e.preventDefault();
    if (!activeReq || busy) return;
    setBusy(true);
    setErrorMsg(null);
    setStatusMsg(null);
    try {
      const updated = await updateShelterRequest(
        activeReq.shelter_id,
        activeReq.request_id,
        { requested_qty: Number(increaseQty) }
      );
      setStatusMsg(`Increased ${updated.request_id} to ${updated.requested_qty}.`);
      setActiveReq(updated);
      await loadRequests();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to update requirement.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="br-card space-y-6 p-4 sm:p-6">
      {statusMsg && <div className="br-alert-success">{statusMsg}</div>}
      {errorMsg && <div className="br-alert-error">{errorMsg}</div>}

      {canManage && (
        <form onSubmit={handleCreate} className="br-card-subtle space-y-3 p-4">
          <div>
            <h2 className="text-base font-semibold text-[#172820]">
              Register Shelter Requirement
            </h2>
            <p className="text-xs text-[#68766E]">
              Register a genuine blanket requirement received directly from a
              shelter or partner organisation.
            </p>
          </div>
          <div className="grid gap-3 sm:grid-cols-3">
            <input
              type="text"
              required
              value={shelterName}
              onChange={(e) => setShelterName(e.target.value)}
              placeholder="Shelter name"
              className="br-input"
            />
            <input
              type="text"
              required
              value={zone}
              onChange={(e) => setZone(e.target.value)}
              placeholder="Zone (e.g. CHENNAI)"
              className="br-input"
            />
            <select
              value={urgency}
              onChange={(e) => setUrgency(e.target.value as UrgencyLevel)}
              className="br-input"
            >
              {URGENCIES.map((u) => (
                <option key={u} value={u}>
                  {u}
                </option>
              ))}
            </select>
            <select
              value={itemType}
              onChange={(e) => setItemType(e.target.value as BlanketType)}
              className="br-input"
            >
              {BLANKET_TYPES.map((t) => (
                <option key={t} value={t}>
                  {t}
                </option>
              ))}
            </select>
            <input
              type="number"
              min={1}
              max={100000}
              required
              value={requestedQty}
              onChange={(e) => setRequestedQty(Number(e.target.value))}
              className="br-input"
            />
            <div className="grid grid-cols-2 gap-2">
              <input
                type="number"
                step="any"
                min={-90}
                max={90}
                required
                value={lat}
                onChange={(e) => setLat(e.target.value)}
                placeholder="Lat (e.g. 13.0827)"
                className="br-input font-mono text-xs"
              />
              <input
                type="number"
                step="any"
                min={-180}
                max={180}
                required
                value={lng}
                onChange={(e) => setLng(e.target.value)}
                placeholder="Lng (e.g. 80.2707)"
                className="br-input font-mono text-xs"
              />
            </div>
          </div>
          <input
            type="text"
            maxLength={500}
            value={notes}
            onChange={(e) => setNotes(e.target.value)}
            placeholder="Optional operational notes"
            className="br-input"
          />
          <button type="submit" disabled={busy} className="br-btn-primary">
            {busy ? "Submitting..." : "Register Requirement"}
          </button>
        </form>
      )}

      <div className="space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h3 className="text-base font-semibold text-[#102A43]">
            Shelter Requests
          </h3>
          <div className="flex items-center gap-2">
            <select
              value={statusFilter}
              onChange={(e) =>
                setStatusFilter(e.target.value as ShelterRequestStatus)
              }
              className="br-input w-auto py-1.5 text-xs"
            >
              <option value="OPEN">OPEN</option>
              <option value="FULFILLED">FULFILLED</option>
              <option value="CANCELLED">CANCELLED</option>
            </select>
            <button
              type="button"
              disabled={loading}
              onClick={() => void loadRequests()}
              className="br-btn-secondary py-1.5 text-xs"
            >
              {loading ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <RefreshCw className="h-3.5 w-3.5" />
              )}
              Refresh
            </button>
          </div>
        </div>

        {loading && requests.length === 0 ? (
          <p className="text-xs text-[#486581]">Loading shelter requests...</p>
        ) : requests.length === 0 ? (
          <p className="text-xs text-[#486581]">
            No {statusFilter} shelter requests found.
          </p>
        ) : (
          <div className="space-y-3">
            {requests.map((r) => (
              <div
                key={`${r.shelter_id}#${r.request_id}`}
                className="br-card-subtle p-4 text-xs"
              >
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <div>
                    <p className="text-sm font-semibold text-[#102A43]">
                      {r.shelter_name} ({r.zone}) · {r.item_type}
                    </p>
                    <p className="font-mono text-[#486581]">
                      {r.shelter_id} / {r.request_id}
                    </p>
                  </div>
                  <div className="flex flex-wrap items-center gap-2">
                    <StatusBadge label={r.urgency} tone={urgencyTone(r.urgency)} />
                    <StatusBadge
                      label={r.open_status}
                      tone={r.open_status === "FULFILLED" ? "success" : "info"}
                    />
                  </div>
                </div>

                <div className="mt-3 grid grid-cols-2 gap-2 sm:grid-cols-5">
                  <div className="rounded-lg border border-[#E5DFD6] bg-white p-2">
                    <span className="text-[#486581]">Requested:</span>{" "}
                    <span className="font-semibold text-[#102A43]">
                      {r.requested_qty}
                    </span>
                  </div>
                  <div className="rounded-lg border border-[#E5DFD6] bg-white p-2">
                    <span className="text-[#486581]">Remaining:</span>{" "}
                    <span className="font-semibold text-amber-700">
                      {r.remaining_qty}
                    </span>
                  </div>
                  <div className="rounded-lg border border-[#E5DFD6] bg-white p-2">
                    <span className="text-[#486581]">Allocated:</span>{" "}
                    <span className="font-semibold text-teal-700">
                      {r.allocated_qty}
                    </span>
                  </div>
                  <div className="rounded-lg border border-[#E5DFD6] bg-white p-2">
                    <span className="text-[#486581]">In Transit:</span>{" "}
                    <span className="font-semibold text-[#102A43]">
                      {r.in_transit_qty}
                    </span>
                  </div>
                  <div className="rounded-lg border border-[#E5DFD6] bg-white p-2">
                    <span className="text-[#486581]">Delivered:</span>{" "}
                    <span className="font-semibold text-emerald-700">
                      {r.delivered_qty}
                    </span>
                  </div>
                </div>

                {canManage && (
                  <div className="mt-3 flex flex-wrap gap-2">
                    {r.remaining_qty > 0 && (
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => void handleRecommend(r)}
                        className="br-btn-primary px-3 py-1.5 text-xs"
                      >
                        <Sparkles className="h-3.5 w-3.5" /> Match Centres
                      </button>
                    )}
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => {
                        setActiveReq(r);
                        setMatchResult(null);
                        setReduceQty(r.requested_qty);
                        setIncreaseQty(r.requested_qty);
                      }}
                      className="br-btn-secondary px-3 py-1.5 text-xs"
                    >
                      Adjust Requirement
                    </button>
                  </div>
                )}
              </div>
            ))}
          </div>
        )}
      </div>

      {canManage && activeReq && (
        <div className="space-y-4 rounded-xl border border-[#D4CCC0] bg-[#FAF8F5] p-4">
          <div className="flex items-center justify-between">
            <h3 className="text-sm font-semibold text-[#102A43]">
              Manage {activeReq.shelter_name} ({activeReq.request_id})
            </h3>
            <button
              type="button"
              onClick={() => {
                setActiveReq(null);
                setMatchResult(null);
              }}
              className="text-xs font-medium text-[#486581] hover:text-[#102A43]"
            >
              Close
            </button>
          </div>

          <div className="grid gap-4 sm:grid-cols-2">
            <form
              onSubmit={handleIncrease}
              className="space-y-2 rounded-lg border border-[#E5DFD6] bg-white p-3"
            >
              <p className="text-xs font-semibold text-[#102A43]">
                Increase Requirement
              </p>
              <div className="flex gap-2">
                <input
                  type="number"
                  min={activeReq.requested_qty}
                  max={100000}
                  value={increaseQty}
                  onChange={(e) => setIncreaseQty(Number(e.target.value))}
                  className="br-input w-28 py-1 text-xs"
                />
                <button
                  type="submit"
                  disabled={busy || increaseQty <= activeReq.requested_qty}
                  className="br-btn-primary px-3 py-1 text-xs"
                >
                  Increase
                </button>
              </div>
            </form>

            <form
              onSubmit={handleReduce}
              className="space-y-2 rounded-lg border border-[#E5DFD6] bg-white p-3"
            >
              <p className="text-xs font-semibold text-[#102A43]">
                Reduce Requirement (Claimed/Transit/Delivered Protected)
              </p>
              <div className="flex flex-wrap gap-2">
                <input
                  type="number"
                  min={0}
                  max={activeReq.requested_qty}
                  value={reduceQty}
                  onChange={(e) => setReduceQty(Number(e.target.value))}
                  className="br-input w-24 py-1 text-xs"
                />
                <input
                  type="text"
                  value={reduceReason}
                  onChange={(e) => setReduceReason(e.target.value)}
                  placeholder="Reason"
                  className="br-input flex-1 py-1 text-xs"
                />
                <button
                  type="submit"
                  disabled={busy || reduceQty >= activeReq.requested_qty}
                  className="rounded-lg bg-amber-600 px-3 py-1 text-xs font-medium text-white hover:bg-amber-700 disabled:opacity-50"
                >
                  Reduce
                </button>
              </div>
            </form>
          </div>

          {matchResult && (
            <div className="space-y-3 rounded-lg border border-teal-200 bg-teal-50/70 p-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2 text-xs text-teal-900">
                  <Compass className="h-4 w-4 text-teal-700" />
                  <span>
                    Covered: <strong>{matchResult.covered_qty}</strong> /{" "}
                    {matchResult.needed_qty} (Uncovered:{" "}
                    {matchResult.uncovered_qty})
                  </span>
                </div>
                {matchResult.covered_qty > 0 && (
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => void handleAllocatePlan()}
                    className="br-btn-accent px-3 py-1.5 text-xs"
                  >
                    Execute Recommended AllocationRun
                  </button>
                )}
              </div>

              {matchResult.recommendations.length === 0 ? (
                <p className="text-xs text-[#486581]">
                  No active centres have available {matchResult.item_type} stock.
                </p>
              ) : (
                <div className="space-y-2">
                  {matchResult.recommendations.map((rec) => (
                    <div
                      key={rec.centre_id}
                      className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-[#E5DFD6] bg-white p-2.5 text-xs"
                    >
                      <div>
                        <p className="font-semibold text-[#102A43]">
                          {rec.centre_name} ({rec.zone}) · {rec.distance_km} km
                        </p>
                        <p className="font-mono text-[#486581]">
                          Score {rec.score} = Urgency{" "}
                          {rec.score_breakdown.urgency_score} + Coverage{" "}
                          {rec.score_breakdown.coverage_score} - Distance{" "}
                          {rec.score_breakdown.distance_penalty}
                        </p>
                      </div>
                      <div className="text-right">
                        <p className="text-[#486581]">
                          Available: {rec.available_qty}
                        </p>
                        <p className="font-semibold text-emerald-700">
                          Suggested: {rec.suggested_qty}
                        </p>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}
        </div>
      )}
    </section>
  );
}
