import {
  CheckCircle2,
  GitBranch,
  Play,
  RefreshCw,
  RotateCcw,
  Search,
} from "lucide-react";
import { useCallback, useEffect, useState, type FormEvent } from "react";
import {
  ApiError,
  cancelTask,
  createAllocationRun,
  getAllocation,
  getAllocationRun,
  getCentre,
  listCentres,
  listShelterRequests,
  releaseTask,
  retryAllocationRun,
  splitTask,
} from "../api/client";
import type {
  AllocationDetailResponse,
  AllocationRun,
  BlanketType,
  CentreInventoryRow,
  CentreSummary,
  ShelterRequestItem,
} from "../types/domain";
import { StatusBadge } from "./StatusBadge";

const BLANKET_TYPES: BlanketType[] = [
  "HEAVY_WOOL",
  "THERMAL_FLEECE",
  "QUILT",
  "KIDS_BLANKET",
];

interface AllocationsPanelProps {
  isAdmin: boolean;
  latestRunId: string;
}

export function AllocationsPanel({
  isAdmin,
  latestRunId,
}: AllocationsPanelProps) {
  const [busy, setBusy] = useState(false);
  const [statusMsg, setStatusMsg] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  // Guided real-data options
  const [openRequests, setOpenRequests] = useState<ShelterRequestItem[]>([]);
  const [activeCentres, setActiveCentres] = useState<CentreSummary[]>([]);
  const [centreInventory, setCentreInventory] = useState<CentreInventoryRow[]>(
    []
  );
  const [loadingOptions, setLoadingOptions] = useState(false);
  const [manualMode, setManualMode] = useState(false);

  // Guided / Manual AllocationRun builder
  const [selectedRequestKey, setSelectedRequestKey] = useState("");
  const [centreId, setCentreId] = useState("");
  const [shelterId, setShelterId] = useState("");
  const [requestId, setRequestId] = useState("");
  const [itemType, setItemType] = useState<BlanketType>("HEAVY_WOOL");
  const [quantity, setQuantity] = useState(1);
  const [reviewing, setReviewing] = useState(false);

  // Run inspection
  const [runLookupId, setRunLookupId] = useState(latestRunId);
  const [currentRun, setCurrentRun] = useState<AllocationRun | null>(null);

  // Allocation inspection + split/release/cancel
  const [allocLookupId, setAllocLookupId] = useState("");
  const [allocDetail, setAllocDetail] =
    useState<AllocationDetailResponse | null>(null);
  const [splitInputs, setSplitInputs] = useState<Record<string, string>>({});

  const loadAllocationOptions = useCallback(async () => {
    setLoadingOptions(true);
    try {
      const [reqs, ctrs] = await Promise.all([
        listShelterRequests({ status: "OPEN" }),
        listCentres(),
      ]);
      const eligible = reqs.filter((r) => r.remaining_qty > 0);
      setOpenRequests(eligible);
      setActiveCentres(ctrs);
    } catch {
      // Errors surfaced when user acts or refreshes
    } finally {
      setLoadingOptions(false);
    }
  }, []);

  useEffect(() => {
    void loadAllocationOptions();
  }, [loadAllocationOptions]);

  useEffect(() => {
    if (!centreId) {
      setCentreInventory([]);
      return;
    }
    void (async () => {
      try {
        const detail = await getCentre(centreId);
        setCentreInventory(detail.inventory);
      } catch {
        setCentreInventory([]);
      }
    })();
  }, [centreId]);

  useEffect(() => {
    if (latestRunId) {
      setRunLookupId(latestRunId);
      void (async () => {
        try {
          setCurrentRun(await getAllocationRun(latestRunId));
        } catch {
          // Ignore if not yet available
        }
      })();
    }
  }, [latestRunId]);

  const selectedRequest = openRequests.find(
    (r) => `${r.shelter_id}#${r.request_id}` === selectedRequestKey
  );
  const selectedCentre = activeCentres.find((c) => c.centre_id === centreId);
  const matchedInventoryRow = centreInventory.find(
    (row) => row.item_type === itemType
  );
  const availableQty = matchedInventoryRow?.available_qty ?? 0;
  const remainingReqQty = selectedRequest?.remaining_qty ?? null;

  function handleSelectRequest(key: string) {
    setSelectedRequestKey(key);
    setReviewing(false);
    setErrorMsg(null);
    const req = openRequests.find(
      (r) => `${r.shelter_id}#${r.request_id}` === key
    );
    if (req) {
      setShelterId(req.shelter_id);
      setRequestId(req.request_id);
      setItemType(req.item_type);
      setQuantity(Math.max(1, Math.min(req.remaining_qty, 10)));
    } else {
      setShelterId("");
      setRequestId("");
    }
  }

  function handleReviewSubmit(e: FormEvent) {
    e.preventDefault();
    setErrorMsg(null);
    if (!centreId.trim() || !shelterId.trim() || !requestId.trim()) {
      setErrorMsg("Select both a shelter request and a collection centre.");
      return;
    }
    const qty = Number(quantity);
    if (!Number.isInteger(qty) || qty < 1) {
      setErrorMsg("Allocation quantity must be a positive integer.");
      return;
    }
    if (!manualMode) {
      if (qty > availableQty) {
        setErrorMsg(
          `Cannot allocate ${qty} ${itemType}: only ${availableQty} available at ${centreId}.`
        );
        return;
      }
      if (remainingReqQty !== null && qty > remainingReqQty) {
        setErrorMsg(
          `Cannot allocate ${qty}: only ${remainingReqQty} remaining on request ${requestId}.`
        );
        return;
      }
    }
    setReviewing(true);
  }

  async function handleConfirmExecution() {
    if (busy) return;
    setBusy(true);
    setErrorMsg(null);
    setStatusMsg(null);
    try {
      const run = await createAllocationRun([
        {
          centre_id: centreId.trim(),
          shelter_id: shelterId.trim(),
          request_id: requestId.trim(),
          item_type: itemType,
          quantity: Number(quantity),
        },
      ]);
      setCurrentRun(run);
      setRunLookupId(run.run_id);
      setReviewing(false);
      setStatusMsg(`AllocationRun ${run.run_id}: ${run.status}`);
      await loadAllocationOptions();
      if (centreId) {
        const detail = await getCentre(centreId);
        setCentreInventory(detail.inventory);
      }
    } catch (err) {
      setErrorMsg(
        err instanceof Error ? err.message : "Failed to run allocation."
      );
    } finally {
      setBusy(false);
    }
  }

  async function handleLookupRun(e: FormEvent) {
    e.preventDefault();
    if (!runLookupId.trim() || busy) return;
    setBusy(true);
    setErrorMsg(null);
    try {
      setCurrentRun(await getAllocationRun(runLookupId.trim()));
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Run not found.");
    } finally {
      setBusy(false);
    }
  }

  async function handleRetryRun() {
    if (!currentRun || busy) return;
    setBusy(true);
    setErrorMsg(null);
    setStatusMsg(null);
    try {
      const updated = await retryAllocationRun(currentRun.run_id);
      setCurrentRun(updated);
      setStatusMsg(`Retried ${updated.run_id}: status ${updated.status}.`);
    } catch (err) {
      setErrorMsg(
        err instanceof ApiError && err.status === 409
          ? `Retry blocked (${err.errorCode}): ${err.message}`
          : err instanceof Error
            ? err.message
            : "Retry failed."
      );
    } finally {
      setBusy(false);
    }
  }

  async function loadAllocationDetail(aid: string) {
    if (!aid.trim()) return;
    setBusy(true);
    setErrorMsg(null);
    try {
      const detail = await getAllocation(aid.trim());
      setAllocDetail(detail);
      setAllocLookupId(aid.trim());
    } catch (err) {
      setErrorMsg(
        err instanceof Error ? err.message : "Failed to load allocation."
      );
    } finally {
      setBusy(false);
    }
  }

  async function handleSplit(aid: string, tid: string, expectedQty: number) {
    if (busy) return;
    const raw = (splitInputs[tid] || "").trim();
    const parts = raw
      .split(",")
      .map((s) => Number(s.trim()))
      .filter((n) => Number.isInteger(n) && n > 0);
    if (parts.length < 2 || parts.reduce((a, b) => a + b, 0) !== expectedQty) {
      setErrorMsg(
        `Enter 2-20 positive integers separated by commas summing to ${expectedQty}.`
      );
      return;
    }

    setBusy(true);
    setErrorMsg(null);
    setStatusMsg(null);
    try {
      const res = await splitTask(aid, tid, parts);
      setStatusMsg(`Split ${tid} into ${res.children.length} child tasks.`);
      await loadAllocationDetail(aid);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Task split failed.");
    } finally {
      setBusy(false);
    }
  }

  async function handleRelease(aid: string, tid: string) {
    if (busy) return;
    setBusy(true);
    setErrorMsg(null);
    setStatusMsg(null);
    try {
      await releaseTask(aid, tid, "Released by coordinator");
      setStatusMsg(`Task ${tid} released back to available inventory.`);
      await loadAllocationDetail(aid);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Release failed.");
    } finally {
      setBusy(false);
    }
  }

  async function handleCancel(aid: string, tid: string) {
    if (busy) return;
    setBusy(true);
    setErrorMsg(null);
    setStatusMsg(null);
    try {
      await cancelTask(aid, tid, "Cancelled by operator");
      setStatusMsg(`Task ${tid} cancelled.`);
      await loadAllocationDetail(aid);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Cancellation failed.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="br-card space-y-6 p-5 sm:p-6">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 className="text-base font-bold text-[#172820]">
            Allocation Management
          </h2>
          <p className="text-xs text-[#68766E]">
            Allocate verified centre inventory to eligible shelter requests with
            explicit confirmation.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            disabled={loadingOptions}
            onClick={() => void loadAllocationOptions()}
            className="br-btn-secondary px-3 py-1.5 text-xs"
          >
            <RefreshCw
              className={`h-3.5 w-3.5 ${loadingOptions ? "animate-spin" : ""}`}
            />{" "}
            Refresh Data
          </button>
          <button
            type="button"
            onClick={() => {
              setManualMode((prev) => !prev);
              setReviewing(false);
              setErrorMsg(null);
            }}
            className="br-btn-secondary px-3 py-1.5 text-xs"
          >
            {manualMode ? "Use Guided Dropdowns" : "Manual ID Entry"}
          </button>
        </div>
      </div>

      {statusMsg && <div className="br-alert-success">{statusMsg}</div>}
      {errorMsg && <div className="br-alert-error">{errorMsg}</div>}

      {/* Step-by-Step Guided Allocation Builder */}
      <form
        onSubmit={handleReviewSubmit}
        className="br-card-subtle space-y-4 p-4"
      >
        {!manualMode ? (
          <>
            <div className="grid gap-3 sm:grid-cols-2">
              <div>
                <label className="mb-1 block text-xs font-semibold text-[#172820]">
                  1. Select Eligible Shelter Request
                </label>
                <select
                  required
                  value={selectedRequestKey}
                  onChange={(e) => handleSelectRequest(e.target.value)}
                  className="br-input text-xs"
                >
                  <option value="">
                    {loadingOptions
                      ? "Loading open requests..."
                      : openRequests.length === 0
                        ? "No open requests available"
                        : "Choose an open request..."}
                  </option>
                  {openRequests.map((r) => (
                    <option
                      key={`${r.shelter_id}#${r.request_id}`}
                      value={`${r.shelter_id}#${r.request_id}`}
                    >
                      {r.shelter_name} ({r.zone}) · {r.remaining_qty} ×{" "}
                      {r.item_type} [{r.urgency}]
                    </option>
                  ))}
                </select>
              </div>

              <div>
                <label className="mb-1 block text-xs font-semibold text-[#172820]">
                  2. Select Collection Centre
                </label>
                <select
                  required
                  value={centreId}
                  onChange={(e) => {
                    setCentreId(e.target.value);
                    setReviewing(false);
                  }}
                  className="br-input text-xs"
                >
                  <option value="">
                    {activeCentres.length === 0
                      ? "No active centres available"
                      : "Choose a collection centre..."}
                  </option>
                  {activeCentres.map((c) => (
                    <option key={c.centre_id} value={c.centre_id}>
                      {c.centre_name} ({c.zone}) · {c.centre_id}
                    </option>
                  ))}
                </select>
              </div>
            </div>

            <div className="grid gap-3 sm:grid-cols-4">
              <div>
                <label className="mb-1 block text-xs font-semibold text-[#172820]">
                  3. Blanket Type
                </label>
                <select
                  value={itemType}
                  disabled={Boolean(selectedRequest)}
                  onChange={(e) => {
                    setItemType(e.target.value as BlanketType);
                    setReviewing(false);
                  }}
                  className="br-input text-xs"
                >
                  {BLANKET_TYPES.map((t) => (
                    <option key={t} value={t}>
                      {t}
                    </option>
                  ))}
                </select>
              </div>

              <div>
                <label className="mb-1 block text-xs font-semibold text-[#172820]">
                  4. Allocation Quantity
                </label>
                <input
                  type="number"
                  min={1}
                  max={100000}
                  required
                  value={quantity}
                  onChange={(e) => {
                    setQuantity(Number(e.target.value));
                    setReviewing(false);
                  }}
                  className="br-input text-xs"
                />
              </div>

              <div className="rounded-xl border border-[#E6E2D8] bg-white p-2.5 text-xs">
                <p className="text-[11px] text-[#68766E]">Available Stock</p>
                <p className="mt-0.5 text-base font-extrabold text-[#176B45]">
                  {centreId ? availableQty : "—"}
                </p>
              </div>

              <div className="rounded-xl border border-[#E6E2D8] bg-white p-2.5 text-xs">
                <p className="text-[11px] text-[#68766E]">
                  Remaining Requirement
                </p>
                <p className="mt-0.5 text-base font-extrabold text-[#172820]">
                  {remainingReqQty !== null ? remainingReqQty : "—"}
                </p>
              </div>
            </div>
          </>
        ) : (
          <div className="grid gap-3 sm:grid-cols-5">
            <input
              type="text"
              required
              value={centreId}
              onChange={(e) => {
                setCentreId(e.target.value);
                setReviewing(false);
              }}
              placeholder="Centre ID (CTR-...)"
              className="br-input text-xs"
            />
            <input
              type="text"
              required
              value={shelterId}
              onChange={(e) => {
                setShelterId(e.target.value);
                setReviewing(false);
              }}
              placeholder="Shelter ID (SHL-...)"
              className="br-input text-xs"
            />
            <input
              type="text"
              required
              value={requestId}
              onChange={(e) => {
                setRequestId(e.target.value);
                setReviewing(false);
              }}
              placeholder="Request ID (REQ-...)"
              className="br-input text-xs"
            />
            <select
              value={itemType}
              onChange={(e) => {
                setItemType(e.target.value as BlanketType);
                setReviewing(false);
              }}
              className="br-input text-xs"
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
              value={quantity}
              onChange={(e) => {
                setQuantity(Number(e.target.value));
                setReviewing(false);
              }}
              className="br-input text-xs"
            />
          </div>
        )}

        {!reviewing ? (
          <button
            type="submit"
            disabled={busy}
            className="br-btn-primary text-xs"
          >
            <Play className="h-3.5 w-3.5" /> Review Allocation
          </button>
        ) : (
          <div className="space-y-3 rounded-xl border border-[#B7DFCE] bg-[#DCEFE8] p-4 text-xs text-[#073B2A]">
            <p className="font-bold">Confirm Allocation Execution</p>
            <p>
              Allocate <strong>{quantity} × {itemType}</strong> from{" "}
              <strong>
                {selectedCentre
                  ? `${selectedCentre.centre_name} (${centreId})`
                  : centreId}
              </strong>{" "}
              to{" "}
              <strong>
                {selectedRequest
                  ? `${selectedRequest.shelter_name} (${requestId})`
                  : `${shelterId} / ${requestId}`}
              </strong>
              .
            </p>
            <div className="flex flex-wrap gap-2">
              <button
                type="button"
                disabled={busy}
                onClick={() => void handleConfirmExecution()}
                className="br-btn-primary px-4 py-2 text-xs"
              >
                <CheckCircle2 className="h-3.5 w-3.5" />{" "}
                {busy ? "Executing..." : "Confirm & Execute Allocation"}
              </button>
              <button
                type="button"
                disabled={busy}
                onClick={() => setReviewing(false)}
                className="br-btn-secondary px-4 py-2 text-xs"
              >
                Cancel Review
              </button>
            </div>
          </div>
        )}
      </form>

      {/* Run Lookup & Retry */}
      <div className="br-card-subtle space-y-3 p-4">
        <form
          onSubmit={handleLookupRun}
          className="flex flex-wrap items-center gap-2"
        >
          <input
            type="text"
            value={runLookupId}
            onChange={(e) => setRunLookupId(e.target.value)}
            placeholder="Inspect Run ID (RUN-...)"
            className="br-input flex-1 py-1.5 text-xs"
          />
          <button
            type="submit"
            disabled={busy}
            className="br-btn-secondary py-1.5 text-xs"
          >
            <Search className="h-3.5 w-3.5" /> Load Run
          </button>
          {currentRun && currentRun.failed_steps > 0 && (
            <button
              type="button"
              disabled={busy}
              onClick={() => void handleRetryRun()}
              className="inline-flex items-center gap-1 rounded-xl bg-amber-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-amber-700 disabled:opacity-50"
            >
              <RotateCcw className="h-3.5 w-3.5" /> Retry Retryable
            </button>
          )}
        </form>

        {currentRun && (
          <div className="space-y-2 text-xs">
            <div className="flex flex-wrap items-center gap-2">
              <span className="font-mono font-semibold text-[#172820]">
                {currentRun.run_id}
              </span>
              <StatusBadge
                label={currentRun.status}
                tone={
                  currentRun.status === "COMPLETED"
                    ? "success"
                    : currentRun.status === "PARTIAL"
                      ? "warning"
                      : "danger"
                }
              />
              <span className="text-[#68766E]">
                Committed: {currentRun.committed_steps}/{currentRun.total_steps}
              </span>
            </div>
            {currentRun.steps.map((s, idx) => (
              <div
                key={`${s.centre_id}-${s.request_id}-${idx}`}
                className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-[#E6E2D8] bg-white p-2.5"
              >
                <div>
                  <p className="font-medium text-[#172820]">
                    {s.centre_id} → {s.request_id} ({s.quantity} × {s.item_type})
                  </p>
                  {s.allocation_id && (
                    <button
                      type="button"
                      onClick={() =>
                        void loadAllocationDetail(s.allocation_id!)
                      }
                      className="font-mono font-semibold text-[#176B45] hover:underline"
                    >
                      Inspect {s.allocation_id}
                    </button>
                  )}
                  {s.error_code && (
                    <p className="text-rose-700">
                      {s.error_code} (retryable: {String(Boolean(s.retryable))})
                    </p>
                  )}
                </div>
                <StatusBadge
                  label={s.status}
                  tone={s.status === "COMMITTED" ? "success" : "danger"}
                />
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Allocation Detail & Task Splitting / Release / Cancellation */}
      <div className="br-card-subtle space-y-3 p-4">
        <div className="flex flex-wrap items-center gap-2">
          <input
            type="text"
            value={allocLookupId}
            onChange={(e) => setAllocLookupId(e.target.value)}
            placeholder="Allocation ID (ALLOC-...)"
            className="br-input flex-1 py-1.5 text-xs"
          />
          <button
            type="button"
            disabled={busy}
            onClick={() => void loadAllocationDetail(allocLookupId)}
            className="br-btn-secondary py-1.5 text-xs"
          >
            <Search className="h-3.5 w-3.5" /> Inspect Allocation
          </button>
        </div>

        {allocDetail && (
          <div className="space-y-3 text-xs">
            <div className="grid grid-cols-2 gap-2 sm:grid-cols-4 lg:grid-cols-7">
              <div className="rounded-xl border border-[#E6E2D8] bg-white p-2">
                <span className="text-[#68766E]">Allocated:</span>{" "}
                <strong className="text-[#172820]">
                  {allocDetail.allocation.allocated_qty}
                </strong>
              </div>
              <div className="rounded-xl border border-[#E6E2D8] bg-white p-2">
                <span className="text-[#68766E]">Open:</span>{" "}
                <strong className="text-[#073B2A]">
                  {allocDetail.allocation.open_task_qty}
                </strong>
              </div>
              <div className="rounded-xl border border-[#E6E2D8] bg-white p-2">
                <span className="text-[#68766E]">Claimed:</span>{" "}
                <strong className="text-amber-700">
                  {allocDetail.allocation.claimed_task_qty}
                </strong>
              </div>
              <div className="rounded-xl border border-[#E6E2D8] bg-white p-2">
                <span className="text-[#68766E]">Transit:</span>{" "}
                <strong className="text-[#172820]">
                  {allocDetail.allocation.in_transit_qty}
                </strong>
              </div>
              <div className="rounded-xl border border-[#E6E2D8] bg-white p-2">
                <span className="text-[#68766E]">Delivered:</span>{" "}
                <strong className="text-[#176B45]">
                  {allocDetail.allocation.delivered_qty}
                </strong>
              </div>
              <div className="rounded-xl border border-[#E6E2D8] bg-white p-2">
                <span className="text-[#68766E]">Released:</span>{" "}
                <strong className="text-[#37473F]">
                  {allocDetail.allocation.released_qty}
                </strong>
              </div>
              <div className="rounded-xl border border-[#E6E2D8] bg-white p-2">
                <span className="text-[#68766E]">Cancelled:</span>{" "}
                <strong className="text-rose-700">
                  {allocDetail.allocation.cancelled_qty}
                </strong>
              </div>
            </div>

            {allocDetail.tasks.map((t) => (
              <div
                key={t.task_id}
                className="space-y-2 rounded-xl border border-[#E6E2D8] bg-white p-3"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <p className="font-mono font-semibold text-[#172820]">
                      {t.task_id} · {t.quantity} × {t.item_type}
                    </p>
                    {t.parent_task_id && (
                      <p className="text-[#68766E]">
                        Parent: {t.parent_task_id}
                      </p>
                    )}
                    {t.volunteer_id && (
                      <p className="text-[#68766E]">
                        Volunteer: {t.volunteer_id}
                      </p>
                    )}
                  </div>
                  <StatusBadge
                    label={t.task_status}
                    tone={
                      t.task_status === "DELIVERED"
                        ? "success"
                        : t.task_status === "CANCELLED"
                          ? "danger"
                          : "info"
                    }
                  />
                </div>

                {t.task_status === "OPEN_FOR_CLAIM" && (
                  <div className="flex flex-wrap items-center gap-2 pt-1">
                    <input
                      type="text"
                      value={splitInputs[t.task_id] || ""}
                      onChange={(e) =>
                        setSplitInputs((prev) => ({
                          ...prev,
                          [t.task_id]: e.target.value,
                        }))
                      }
                      placeholder={`Split e.g. 5, ${Math.max(1, t.quantity - 5)}`}
                      className="br-input w-44 py-1 text-xs"
                    />
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() =>
                        void handleSplit(
                          t.allocation_id,
                          t.task_id,
                          t.quantity
                        )
                      }
                      className="br-btn-primary px-2.5 py-1 text-xs"
                    >
                      <GitBranch className="h-3 w-3" /> Split
                    </button>
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() =>
                        void handleRelease(t.allocation_id, t.task_id)
                      }
                      className="rounded-lg border border-amber-300 bg-amber-50 px-2.5 py-1 font-medium text-amber-900 hover:bg-amber-100"
                    >
                      Release
                    </button>
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() =>
                        void handleCancel(t.allocation_id, t.task_id)
                      }
                      className="rounded-lg border border-rose-200 bg-white px-2.5 py-1 font-medium text-rose-700 hover:bg-rose-50"
                    >
                      Cancel
                    </button>
                  </div>
                )}

                {t.task_status === "CLAIMED" && isAdmin && (
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() =>
                      void handleCancel(t.allocation_id, t.task_id)
                    }
                    className="rounded-lg border border-rose-200 bg-white px-2.5 py-1 font-medium text-rose-700 hover:bg-rose-50"
                  >
                    Admin Cancel Claimed Task
                  </button>
                )}
              </div>
            ))}
          </div>
        )}
      </div>
    </section>
  );
}
