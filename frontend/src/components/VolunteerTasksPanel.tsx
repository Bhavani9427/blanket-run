import {
  ArrowRight,
  CheckCircle2,
  ClipboardCheck,
  Hand,
  ImagePlus,
  Loader2,
  MapPin,
  PackageOpen,
  RefreshCw,
  Truck,
} from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import {
  ApiError,
  claimTask,
  deliverTask,
  listTasks,
  pickupTask,
  requestProofUploadUrl,
  unclaimTask,
  uploadProofToS3,
} from "../api/client";
import type { AuthUser } from "../auth/AuthContext";
import type { DeliveryTaskItem } from "../types/domain";
import { StatusBadge } from "./StatusBadge";

export type VolunteerSectionId = "home" | "available" | "assigned";

interface VolunteerTasksPanelProps {
  user?: AuthUser | null;
  activeSection?: VolunteerSectionId;
  onSelectSection?: (section: VolunteerSectionId) => void;
}

function taskTone(status: DeliveryTaskItem["task_status"]) {
  if (status === "DELIVERED") return "success";
  if (status === "IN_TRANSIT") return "info";
  if (status === "CLAIMED") return "warning";
  if (status === "CANCELLED") return "danger";
  return "neutral";
}

function formatDate(raw?: string): string {
  if (!raw) return "—";
  const parsed = new Date(raw);
  if (Number.isNaN(parsed.getTime())) return raw;
  return parsed.toLocaleDateString(undefined, {
    month: "short",
    day: "numeric",
    year: "numeric",
  });
}

function DeliveryProgress({
  status,
}: {
  status: DeliveryTaskItem["task_status"];
}) {
  const steps = ["CLAIMED", "IN_TRANSIT", "DELIVERED"] as const;
  const activeIdx = steps.indexOf(status as (typeof steps)[number]);
  if (activeIdx === -1) return null;

  return (
    <div className="grid grid-cols-3 gap-1.5 text-[11px]">
      {steps.map((step, idx) => {
        const done = idx <= activeIdx;
        return (
          <div
            key={step}
            className={`rounded-lg border px-2 py-1.5 text-center font-medium ${
              done
                ? "border-[#B7DFCE] bg-[#DCEFE8] text-[#073B2A]"
                : "border-[#E6E2D8] bg-white text-[#68766E]"
            }`}
          >
            {idx + 1}.{" "}
            {step === "IN_TRANSIT"
              ? "In Transit"
              : step === "CLAIMED"
                ? "Claimed"
                : "Delivered"}
          </div>
        );
      })}
    </div>
  );
}

export function VolunteerTasksPanel({
  user,
  activeSection,
  onSelectSection,
}: VolunteerTasksPanelProps) {
  const [internalSection, setInternalSection] =
    useState<VolunteerSectionId>("home");
  const currentSection = activeSection ?? internalSection;
  const selectSection = onSelectSection ?? setInternalSection;

  const [openTasks, setOpenTasks] = useState<DeliveryTaskItem[]>([]);
  const [myTasks, setMyTasks] = useState<DeliveryTaskItem[]>([]);
  const [loading, setLoading] = useState(false);
  const [busyTaskId, setBusyTaskId] = useState<string | null>(null);
  const [deliveryNotes, setDeliveryNotes] = useState<Record<string, string>>(
    {}
  );
  const [proofFiles, setProofFiles] = useState<Record<string, File | null>>({});
  const [statusMsg, setStatusMsg] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const loadAllTasks = useCallback(async () => {
    setLoading(true);
    setErrorMsg(null);
    try {
      const [openItems, mineItems] = await Promise.all([
        listTasks({ status: "OPEN_FOR_CLAIM" }),
        listTasks({ mine: true }),
      ]);
      setOpenTasks(openItems);
      setMyTasks(mineItems);
    } catch (err) {
      setErrorMsg(
        err instanceof Error ? err.message : "Failed to load delivery tasks."
      );
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadAllTasks();
  }, [loadAllTasks]);

  async function runTaskAction(taskId: string, fn: () => Promise<void>) {
    if (busyTaskId) return;
    setBusyTaskId(taskId);
    setStatusMsg(null);
    setErrorMsg(null);
    try {
      await fn();
      await loadAllTasks();
    } catch (err) {
      if (err instanceof ApiError && err.status === 409) {
        setErrorMsg(`Task state changed (${err.errorCode}): ${err.message}`);
        await loadAllTasks();
      } else {
        setErrorMsg(err instanceof Error ? err.message : "Action failed.");
      }
    } finally {
      setBusyTaskId(null);
    }
  }

  const displayName =
    user?.email?.split("@")[0] || user?.primaryRole || "Volunteer";
  const activeDeliveries = myTasks.filter(
    (t) => t.task_status === "CLAIMED" || t.task_status === "IN_TRANSIT"
  );
  const completedDeliveries = myTasks.filter(
    (t) => t.task_status === "DELIVERED"
  );

  function renderTaskCard(t: DeliveryTaskItem) {
    const isBusy = busyTaskId === t.task_id;
    return (
      <div
        key={t.task_id}
        className="br-card-subtle flex flex-col justify-between space-y-3 p-4 text-xs"
      >
        <div className="flex items-start justify-between gap-2">
          <div className="space-y-1">
            <p className="text-sm font-bold text-[#172820]">
              {t.quantity} × {t.item_type}
            </p>
            <p className="flex items-center gap-1.5 text-[#37473F]">
              <MapPin className="h-3.5 w-3.5 shrink-0 text-[#176B45]" />
              Centre {t.centre_id} → Shelter {t.shelter_id}
            </p>
            <p className="font-mono text-[11px] text-[#68766E]">
              Task {t.task_id} · Req {t.request_id}
            </p>
          </div>
          <StatusBadge label={t.task_status} tone={taskTone(t.task_status)} />
        </div>

        <DeliveryProgress status={t.task_status} />

        {t.task_status === "OPEN_FOR_CLAIM" && (
          <button
            type="button"
            disabled={Boolean(busyTaskId)}
            onClick={() =>
              void runTaskAction(t.task_id, async () => {
                await claimTask(t.allocation_id, t.task_id);
                setStatusMsg(`Claimed task ${t.task_id}.`);
                selectSection("assigned");
              })
            }
            className="br-btn-primary min-h-[42px] w-full text-xs"
          >
            <Hand className="h-4 w-4" />{" "}
            {isBusy ? "Claiming..." : "Claim Task"}
          </button>
        )}

        {t.task_status === "CLAIMED" && (
          <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
            <button
              type="button"
              disabled={Boolean(busyTaskId)}
              onClick={() =>
                void runTaskAction(t.task_id, async () => {
                  await pickupTask(t.allocation_id, t.task_id);
                  setStatusMsg(`Picked up task ${t.task_id} (IN_TRANSIT).`);
                })
              }
              className="br-btn-accent min-h-[42px] text-xs"
            >
              <Truck className="h-4 w-4" /> Confirm Pickup
            </button>
            <button
              type="button"
              disabled={Boolean(busyTaskId)}
              onClick={() =>
                void runTaskAction(t.task_id, async () => {
                  await unclaimTask(t.allocation_id, t.task_id);
                  setStatusMsg(`Unclaimed task ${t.task_id}.`);
                })
              }
              className="br-btn-secondary min-h-[42px] text-xs"
            >
              Unclaim
            </button>
          </div>
        )}

        {t.task_status === "IN_TRANSIT" && (
          <div className="space-y-2.5">
            <input
              type="text"
              maxLength={500}
              value={deliveryNotes[t.task_id] || ""}
              onChange={(e) =>
                setDeliveryNotes((prev) => ({
                  ...prev,
                  [t.task_id]: e.target.value,
                }))
              }
              placeholder="Optional delivery confirmation note"
              className="br-input text-xs"
            />
            <div className="rounded-xl border border-dashed border-[#D5CFC2] bg-white p-3">
              <label
                htmlFor={`proof-file-${t.task_id}`}
                className="mb-1.5 flex items-center gap-1.5 text-[11px] font-medium text-[#37473F]"
              >
                <ImagePlus className="h-3.5 w-3.5 text-[#176B45]" />
                Optional delivery proof photo (JPEG, PNG, WEBP, max 5 MB)
              </label>
              <input
                id={`proof-file-${t.task_id}`}
                type="file"
                accept="image/jpeg,image/png,image/webp"
                disabled={Boolean(busyTaskId)}
                onChange={(e) => {
                  const selected = e.target.files?.[0] ?? null;
                  if (selected) {
                    if (
                      !["image/jpeg", "image/png", "image/webp"].includes(
                        selected.type
                      )
                    ) {
                      setErrorMsg(
                        "Unsupported image type. Please choose a JPEG, PNG, or WEBP photo."
                      );
                      e.target.value = "";
                      return;
                    }
                    if (selected.size > 5 * 1024 * 1024) {
                      setErrorMsg("Proof photo must be 5 MB or smaller.");
                      e.target.value = "";
                      return;
                    }
                  }
                  setErrorMsg(null);
                  setProofFiles((prev) => ({
                    ...prev,
                    [t.task_id]: selected,
                  }));
                }}
                className="block w-full text-[11px] text-[#37473F] file:mr-2 file:rounded-lg file:border file:border-[#D5CFC2] file:bg-[#F8F7F2] file:px-2.5 file:py-1.5 file:text-[11px] file:font-medium file:text-[#172820] hover:file:bg-[#F2EFE8]"
              />
              {proofFiles[t.task_id] && (
                <p className="mt-1.5 text-[11px] font-medium text-[#176B45]">
                  Attached: {proofFiles[t.task_id]?.name}
                </p>
              )}
            </div>
            <button
              type="button"
              disabled={Boolean(busyTaskId)}
              onClick={() =>
                void runTaskAction(t.task_id, async () => {
                  const file = proofFiles[t.task_id];
                  let proofS3Key: string | undefined;
                  if (file) {
                    const presigned = await requestProofUploadUrl(
                      t.allocation_id,
                      t.task_id,
                      file.type,
                      file.size
                    );
                    await uploadProofToS3(presigned.upload_url, file);
                    proofS3Key = presigned.proof_s3_key;
                  }
                  await deliverTask(
                    t.allocation_id,
                    t.task_id,
                    deliveryNotes[t.task_id],
                    proofS3Key
                  );
                  setProofFiles((prev) => ({
                    ...prev,
                    [t.task_id]: null,
                  }));
                  setStatusMsg(
                    proofS3Key
                      ? `Confirmed delivery for ${t.task_id} with proof photo.`
                      : `Confirmed delivery for ${t.task_id}.`
                  );
                })
              }
              className="br-btn-accent min-h-[44px] w-full text-xs"
            >
              <CheckCircle2 className="h-4 w-4" />{" "}
              {isBusy ? "Uploading & Confirming..." : "Confirm Delivery"}
            </button>
          </div>
        )}

        {t.task_status === "DELIVERED" && (
          <div className="rounded-xl border border-[#B7DFCE] bg-[#DCEFE8] p-2.5 text-[11px] font-medium text-[#073B2A]">
            Delivered{t.delivered_at ? ` · ${formatDate(t.delivered_at)}` : ""}
            {t.proof_s3_key ? ` · Proof stored (${t.proof_s3_key})` : ""}
          </div>
        )}
      </div>
    );
  }

  return (
    <div className="space-y-6">
      {statusMsg && <div className="br-alert-success">{statusMsg}</div>}
      {errorMsg && <div className="br-alert-error">{errorMsg}</div>}

      {/* VOLUNTEER HOME */}
      {currentSection === "home" && (
        <>
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h1 className="text-2xl font-extrabold tracking-tight text-[#172820] sm:text-3xl">
                Welcome Back, {displayName}!
              </h1>
              <p className="mt-1 text-sm text-[#68766E]">
                Claim delivery tasks, pick up blankets from collection centres,
                and confirm verified shelter deliveries.
              </p>
            </div>
            <button
              type="button"
              disabled={loading}
              onClick={() => void loadAllTasks()}
              className="br-btn-secondary py-2 text-xs"
            >
              {loading ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <RefreshCw className="h-3.5 w-3.5" />
              )}
              Refresh
            </button>
          </div>

          {/* 3 Volunteer KPI Cards */}
          <div className="grid gap-4 sm:grid-cols-3">
            <div className="br-card flex items-center gap-4 p-5">
              <div className="flex h-12 w-12 shrink-0 items-center justify-center rounded-2xl bg-[#F4E2CE] text-[#073B2A]">
                <PackageOpen className="h-6 w-6" />
              </div>
              <div>
                <p className="text-2xl font-extrabold text-[#172820]">
                  {openTasks.length}
                </p>
                <p className="text-xs font-semibold text-[#172820]">
                  Available Tasks
                </p>
                <p className="text-[11px] text-[#68766E]">
                  Open for volunteer claim
                </p>
              </div>
            </div>

            <div className="br-card flex items-center gap-4 p-5">
              <div className="flex h-12 w-12 shrink-0 items-center justify-center rounded-2xl bg-[#DCEFE8] text-[#073B2A]">
                <Truck className="h-6 w-6" />
              </div>
              <div>
                <p className="text-2xl font-extrabold text-[#172820]">
                  {activeDeliveries.length}
                </p>
                <p className="text-xs font-semibold text-[#172820]">
                  Active Deliveries
                </p>
                <p className="text-[11px] text-[#68766E]">
                  Claimed or in transit
                </p>
              </div>
            </div>

            <div className="br-card flex items-center gap-4 p-5">
              <div className="flex h-12 w-12 shrink-0 items-center justify-center rounded-2xl bg-[#DCEFE8] text-[#176B45]">
                <ClipboardCheck className="h-6 w-6" />
              </div>
              <div>
                <p className="text-2xl font-extrabold text-[#172820]">
                  {completedDeliveries.length}
                </p>
                <p className="text-xs font-semibold text-[#172820]">
                  Completed Deliveries
                </p>
                <p className="text-[11px] text-[#68766E]">
                  Confirmed at shelter
                </p>
              </div>
            </div>
          </div>

          {/* Delivery Workflow Overview */}
          <section className="br-card space-y-4 p-5 sm:p-6">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <h2 className="text-base font-bold text-[#172820]">
                  Delivery Workflow Overview
                </h2>
                <p className="text-xs text-[#68766E]">
                  Follow these three verified steps for every blanket delivery.
                </p>
              </div>
              <div className="flex flex-wrap gap-2">
                <button
                  type="button"
                  onClick={() => selectSection("available")}
                  className="br-btn-primary px-4 py-2 text-xs"
                >
                  Available Tasks <ArrowRight className="h-3.5 w-3.5" />
                </button>
                <button
                  type="button"
                  onClick={() => selectSection("assigned")}
                  className="br-btn-secondary px-4 py-2 text-xs"
                >
                  My Assigned Tasks
                </button>
              </div>
            </div>

            <div className="grid gap-3 md:grid-cols-3">
              <div className="br-card-subtle space-y-1 p-4">
                <span className="inline-flex rounded-lg bg-[#F4E2CE] px-2 py-0.5 text-[11px] font-bold text-[#073B2A]">
                  Step 1
                </span>
                <p className="text-sm font-bold text-[#172820]">Claim Task</p>
                <p className="text-xs text-[#68766E]">
                  Reserve an open delivery task from Available Tasks.
                </p>
              </div>
              <div className="br-card-subtle space-y-1 p-4">
                <span className="inline-flex rounded-lg bg-[#DCEFE8] px-2 py-0.5 text-[11px] font-bold text-[#073B2A]">
                  Step 2
                </span>
                <p className="text-sm font-bold text-[#172820]">
                  Confirm Pickup
                </p>
                <p className="text-xs text-[#68766E]">
                  Collect blankets at the centre to mark the task IN_TRANSIT.
                </p>
              </div>
              <div className="br-card-subtle space-y-1 p-4">
                <span className="inline-flex rounded-lg bg-[#073B2A] px-2 py-0.5 text-[11px] font-bold text-white">
                  Step 3
                </span>
                <p className="text-sm font-bold text-[#172820]">
                  Proof &amp; Deliver
                </p>
                <p className="text-xs text-[#68766E]">
                  Optionally upload a delivery photo and confirm shelter
                  handoff.
                </p>
              </div>
            </div>
          </section>

          {/* Recent Delivery Activity */}
          <section className="br-card space-y-4 p-5 sm:p-6">
            <div className="flex items-center justify-between gap-2">
              <div>
                <h2 className="text-base font-bold text-[#172820]">
                  Recent Delivery Activity
                </h2>
                <p className="text-xs text-[#68766E]">
                  Your latest claimed, in-transit, and delivered tasks.
                </p>
              </div>
              <button
                type="button"
                onClick={() => selectSection("assigned")}
                className="inline-flex items-center gap-1 text-xs font-semibold text-[#176B45] hover:text-[#073B2A]"
              >
                View All <ArrowRight className="h-3.5 w-3.5" />
              </button>
            </div>

            {loading && myTasks.length === 0 ? (
              <p className="text-xs text-[#68766E]">
                Loading delivery activity...
              </p>
            ) : myTasks.length === 0 ? (
              <div className="br-card-subtle p-6 text-center text-xs text-[#68766E]">
                No assigned delivery activity yet.{" "}
                <button
                  type="button"
                  onClick={() => selectSection("available")}
                  className="font-semibold text-[#176B45] underline"
                >
                  Browse available tasks
                </button>
              </div>
            ) : (
              <div className="space-y-2.5">
                {myTasks.slice(0, 5).map((t) => (
                  <div
                    key={t.task_id}
                    className="br-card-subtle flex flex-wrap items-center justify-between gap-3 p-3.5 text-xs"
                  >
                    <div className="flex items-center gap-3">
                      <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-[#DCEFE8] text-[#073B2A]">
                        <Truck className="h-4 w-4" />
                      </div>
                      <div>
                        <p className="font-semibold text-[#172820]">
                          {t.quantity} × {t.item_type} · {t.task_id}
                        </p>
                        <p className="text-[#68766E]">
                          Centre {t.centre_id} → Shelter {t.shelter_id}
                        </p>
                      </div>
                    </div>
                    <div className="flex items-center gap-3">
                      <StatusBadge
                        label={t.task_status}
                        tone={taskTone(t.task_status)}
                      />
                      <span className="text-[11px] text-[#68766E]">
                        {formatDate(
                          t.delivered_at ||
                            t.picked_up_at ||
                            t.claimed_at ||
                            t.updated_at
                        )}
                      </span>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </section>
        </>
      )}

      {/* AVAILABLE TASKS */}
      {currentSection === "available" && (
        <section className="br-card space-y-4 p-5 sm:p-6">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h2 className="text-lg font-bold text-[#172820]">
                Available Delivery Tasks
              </h2>
              <p className="text-xs text-[#68766E]">
                Open tasks ready to be claimed by a volunteer.
              </p>
            </div>
            <button
              type="button"
              disabled={loading}
              onClick={() => void loadAllTasks()}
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

          {loading && openTasks.length === 0 ? (
            <p className="text-xs text-[#68766E]">Loading available tasks...</p>
          ) : openTasks.length === 0 ? (
            <div className="br-card-subtle p-6 text-center text-xs text-[#68766E]">
              No open delivery tasks available right now.
            </div>
          ) : (
            <div className="grid gap-3 md:grid-cols-2">
              {openTasks.map(renderTaskCard)}
            </div>
          )}
        </section>
      )}

      {/* MY ASSIGNED TASKS */}
      {currentSection === "assigned" && (
        <section className="br-card space-y-4 p-5 sm:p-6">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h2 className="text-lg font-bold text-[#172820]">
                My Assigned Tasks
              </h2>
              <p className="text-xs text-[#68766E]">
                Confirm centre pickup, upload optional delivery proof, and
                confirm shelter delivery.
              </p>
            </div>
            <button
              type="button"
              disabled={loading}
              onClick={() => void loadAllTasks()}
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

          {loading && myTasks.length === 0 ? (
            <p className="text-xs text-[#68766E]">
              Loading your assigned tasks...
            </p>
          ) : myTasks.length === 0 ? (
            <div className="br-card-subtle p-6 text-center text-xs text-[#68766E]">
              You have no assigned delivery tasks.{" "}
              <button
                type="button"
                onClick={() => selectSection("available")}
                className="font-semibold text-[#176B45] underline"
              >
                Browse Available Tasks
              </button>
            </div>
          ) : (
            <div className="grid gap-3 md:grid-cols-2">
              {myTasks.map(renderTaskCard)}
            </div>
          )}
        </section>
      )}
    </div>
  );
}
