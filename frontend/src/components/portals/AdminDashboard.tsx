import {
  ArrowRight,
  Building2,
  ClipboardList,
  Compass,
  FileSearch,
  PackageCheck,
  RefreshCw,
  ShieldCheck,
  Truck,
  Users,
} from "lucide-react";
import { useCallback, useEffect, useState, type FormEvent } from "react";
import { listShelterRequests, listTasks } from "../../api/client";
import type { AuthUser } from "../../auth/AuthContext";
import type {
  AdminCentreSummary,
  DeliveryTaskItem,
  ShelterRequestItem,
} from "../../types/domain";
import { AllocationsPanel } from "../AllocationsPanel";
import { AuditEventsPanel } from "../AuditEventsPanel";
import { SheltersMatchingPanel } from "../SheltersMatchingPanel";
import { StatusBadge } from "../StatusBadge";

export type AdminSectionId = "overview" | "centres" | "logistics" | "audit";

interface AdminDashboardProps {
  user?: AuthUser | null;
  activeSection?: AdminSectionId;
  onSelectSection?: (section: AdminSectionId) => void;
  adminCentres: AdminCentreSummary[];
  latestRunId: string;
  onAllocationCreated: (runId: string) => void;
  onCreateCentre: (payload: {
    centre_name: string;
    zone: string;
    address: string;
    lat: number;
    lng: number;
    assigned_manager_ids: string[];
  }) => Promise<boolean>;
  onToggleCentreStatus: (centre: AdminCentreSummary) => Promise<void>;
  onSaveCentreEdit: (
    centre: AdminCentreSummary,
    payload: { lat: number; lng: number; assigned_manager_ids: string[] }
  ) => Promise<boolean>;
}

export function AdminDashboard({
  user,
  activeSection,
  onSelectSection,
  adminCentres,
  latestRunId,
  onAllocationCreated,
  onCreateCentre,
  onToggleCentreStatus,
  onSaveCentreEdit,
}: AdminDashboardProps) {
  const [internalSection, setInternalSection] =
    useState<AdminSectionId>("overview");
  const currentSection = activeSection ?? internalSection;
  const selectSection = onSelectSection ?? setInternalSection;

  // Live operational overview metrics
  const [openRequests, setOpenRequests] = useState<ShelterRequestItem[]>([]);
  const [activeTasksCount, setActiveTasksCount] = useState(0);
  const [deliveredTasksCount, setDeliveredTasksCount] = useState(0);
  const [loadingOverview, setLoadingOverview] = useState(false);

  // Create centre form (no hardcoded city defaults)
  const [newCentreName, setNewCentreName] = useState("");
  const [newCentreZone, setNewCentreZone] = useState("");
  const [newCentreAddress, setNewCentreAddress] = useState("");
  const [newCentreLat, setNewCentreLat] = useState("");
  const [newCentreLng, setNewCentreLng] = useState("");
  const [newCentreManagers, setNewCentreManagers] = useState("");
  const [createValidationError, setCreateValidationError] = useState<
    string | null
  >(null);
  const [creatingCentre, setCreatingCentre] = useState(false);

  // Edit centre coordinates & managers
  const [editingCentreId, setEditingCentreId] = useState<string | null>(null);
  const [editingLatInput, setEditingLatInput] = useState("");
  const [editingLngInput, setEditingLngInput] = useState("");
  const [editingManagersInput, setEditingManagersInput] = useState("");
  const [editValidationError, setEditValidationError] = useState<string | null>(
    null
  );
  const [isSavingCentreEdit, setIsSavingCentreEdit] = useState(false);
  const [togglingCentreId, setTogglingCentreId] = useState<string | null>(null);

  const loadOverviewMetrics = useCallback(async () => {
    setLoadingOverview(true);
    try {
      const [reqs, openTasks, claimedTasks, transitTasks, deliveredTasks] =
        await Promise.all([
          listShelterRequests({ status: "OPEN" }),
          listTasks({ status: "OPEN_FOR_CLAIM" }),
          listTasks({ status: "CLAIMED" }),
          listTasks({ status: "IN_TRANSIT" }),
          listTasks({ status: "DELIVERED" }),
        ]);
      setOpenRequests(reqs);
      const activeSet = new Set<string>(
        [...openTasks, ...claimedTasks, ...transitTasks].map(
          (t: DeliveryTaskItem) => t.task_id
        )
      );
      setActiveTasksCount(activeSet.size);
      setDeliveredTasksCount(deliveredTasks.length);
    } catch {
      // Non-fatal on overview load; individual panels surface detailed errors
    } finally {
      setLoadingOverview(false);
    }
  }, []);

  useEffect(() => {
    void loadOverviewMetrics();
  }, [loadOverviewMetrics]);

  const activeCentresCount = adminCentres.filter(
    (c) => c.status === "ACTIVE"
  ).length;
  const knownManagerSubs = Array.from(
    new Set(adminCentres.flatMap((c) => c.assigned_manager_ids))
  );
  const displayName = user?.email?.split("@")[0] || "Admin";

  function toggleManagerInList(currentRaw: string, sub: string): string {
    const existing = currentRaw
      .split(",")
      .map((s) => s.trim())
      .filter(Boolean);
    const exists = existing.includes(sub);
    const next = exists
      ? existing.filter((s) => s !== sub)
      : [...existing, sub];
    return next.join(", ");
  }

  async function handleCreateSubmit(e: FormEvent) {
    e.preventDefault();
    if (creatingCentre) return;
    setCreateValidationError(null);

    const parsedLat = Number(newCentreLat.trim());
    const parsedLng = Number(newCentreLng.trim());
    if (
      !newCentreLat.trim() ||
      !Number.isFinite(parsedLat) ||
      parsedLat < -90 ||
      parsedLat > 90
    ) {
      setCreateValidationError(
        "Latitude must be a valid number between -90 and 90."
      );
      return;
    }
    if (
      !newCentreLng.trim() ||
      !Number.isFinite(parsedLng) ||
      parsedLng < -180 ||
      parsedLng > 180
    ) {
      setCreateValidationError(
        "Longitude must be a valid number between -180 and 180."
      );
      return;
    }

    setCreatingCentre(true);
    try {
      const managers = Array.from(
        new Set(
          newCentreManagers
            .split(",")
            .map((s) => s.trim())
            .filter(Boolean)
        )
      );
      const ok = await onCreateCentre({
        centre_name: newCentreName.trim(),
        zone: newCentreZone.trim(),
        address: newCentreAddress.trim(),
        lat: parsedLat,
        lng: parsedLng,
        assigned_manager_ids: managers,
      });
      if (ok) {
        setNewCentreName("");
        setNewCentreZone("");
        setNewCentreAddress("");
        setNewCentreLat("");
        setNewCentreLng("");
        setNewCentreManagers("");
      }
    } finally {
      setCreatingCentre(false);
    }
  }

  function handleStartEditCentre(centre: AdminCentreSummary) {
    setEditValidationError(null);
    setEditingCentreId(centre.centre_id);
    setEditingLatInput(String(centre.lat));
    setEditingLngInput(String(centre.lng));
    setEditingManagersInput(centre.assigned_manager_ids.join(", "));
  }

  function handleCancelEditCentre() {
    setEditValidationError(null);
    setEditingCentreId(null);
    setEditingLatInput("");
    setEditingLngInput("");
    setEditingManagersInput("");
  }

  async function handleSaveEditSubmit(
    e: FormEvent,
    centre: AdminCentreSummary
  ) {
    e.preventDefault();
    if (isSavingCentreEdit) return;
    setEditValidationError(null);

    const latTrimmed = editingLatInput.trim();
    const lngTrimmed = editingLngInput.trim();
    const parsedLat = Number(latTrimmed);
    const parsedLng = Number(lngTrimmed);

    if (
      !latTrimmed ||
      !Number.isFinite(parsedLat) ||
      parsedLat < -90 ||
      parsedLat > 90
    ) {
      setEditValidationError(
        "Latitude must be a valid number between -90 and 90."
      );
      return;
    }
    if (
      !lngTrimmed ||
      !Number.isFinite(parsedLng) ||
      parsedLng < -180 ||
      parsedLng > 180
    ) {
      setEditValidationError(
        "Longitude must be a valid number between -180 and 180."
      );
      return;
    }

    const managerIds = Array.from(
      new Set(
        editingManagersInput
          .split(",")
          .map((item) => item.trim())
          .filter(Boolean)
      )
    );

    setIsSavingCentreEdit(true);
    try {
      const ok = await onSaveCentreEdit(centre, {
        lat: parsedLat,
        lng: parsedLng,
        assigned_manager_ids: managerIds,
      });
      if (ok) {
        setEditingCentreId(null);
        setEditingLatInput("");
        setEditingLngInput("");
        setEditingManagersInput("");
      }
    } finally {
      setIsSavingCentreEdit(false);
    }
  }

  async function handleToggleStatusWithConfirm(centre: AdminCentreSummary) {
    if (togglingCentreId) return;
    if (
      centre.status === "ACTIVE" &&
      !window.confirm(
        `Deactivate collection centre "${centre.centre_name}" (${centre.centre_id})? Donors will not be able to pledge to an inactive centre.`
      )
    ) {
      return;
    }
    setTogglingCentreId(centre.centre_id);
    try {
      await onToggleCentreStatus(centre);
    } finally {
      setTogglingCentreId(null);
    }
  }

  return (
    <div className="space-y-6">
      {/* ADMIN OVERVIEW */}
      {currentSection === "overview" && (
        <>
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h1 className="text-2xl font-extrabold tracking-tight text-[#172820] sm:text-3xl">
                Admin Command Centre
              </h1>
              <p className="mt-1 text-sm text-[#68766E]">
                Welcome back, {displayName}. Platform-wide centre governance,
                shelter allocations, and immutable audit oversight.
              </p>
            </div>
            <button
              type="button"
              disabled={loadingOverview}
              onClick={() => void loadOverviewMetrics()}
              className="br-btn-secondary py-2 text-xs"
            >
              <RefreshCw
                className={`h-3.5 w-3.5 ${loadingOverview ? "animate-spin" : ""}`}
              />{" "}
              Refresh Metrics
            </button>
          </div>

          {/* 6 Live KPI Cards */}
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
            <div className="br-card flex items-center gap-4 p-5">
              <div className="flex h-12 w-12 shrink-0 items-center justify-center rounded-2xl bg-[#DCEFE8] text-[#073B2A]">
                <Building2 className="h-6 w-6" />
              </div>
              <div>
                <p className="text-2xl font-extrabold text-[#172820]">
                  {adminCentres.length}
                </p>
                <p className="text-xs font-semibold text-[#172820]">
                  Registered Centres
                </p>
                <p className="text-[11px] text-[#68766E]">
                  {activeCentresCount} currently active
                </p>
              </div>
            </div>

            <div className="br-card flex items-center gap-4 p-5">
              <div className="flex h-12 w-12 shrink-0 items-center justify-center rounded-2xl bg-[#DCEFE8] text-[#176B45]">
                <PackageCheck className="h-6 w-6" />
              </div>
              <div>
                <p className="text-2xl font-extrabold text-[#172820]">
                  {activeCentresCount}
                </p>
                <p className="text-xs font-semibold text-[#172820]">
                  Active Centres
                </p>
                <p className="text-[11px] text-[#68766E]">
                  Open for pledges &amp; allocations
                </p>
              </div>
            </div>

            <div className="br-card flex items-center gap-4 p-5">
              <div className="flex h-12 w-12 shrink-0 items-center justify-center rounded-2xl bg-[#F4E2CE] text-[#073B2A]">
                <Users className="h-6 w-6" />
              </div>
              <div>
                <p className="text-2xl font-extrabold text-[#172820]">
                  {knownManagerSubs.length}
                </p>
                <p className="text-xs font-semibold text-[#172820]">
                  Assigned Centre Managers
                </p>
                <p className="text-[11px] text-[#68766E]">
                  Unique assigned manager subs
                </p>
              </div>
            </div>

            <div className="br-card flex items-center gap-4 p-5">
              <div className="flex h-12 w-12 shrink-0 items-center justify-center rounded-2xl bg-[#F4E2CE] text-[#073B2A]">
                <Compass className="h-6 w-6" />
              </div>
              <div>
                <p className="text-2xl font-extrabold text-[#172820]">
                  {openRequests.length}
                </p>
                <p className="text-xs font-semibold text-[#172820]">
                  Pending Shelter Requirements
                </p>
                <p className="text-[11px] text-[#68766E]">
                  Open requests awaiting fulfillment
                </p>
              </div>
            </div>

            <div className="br-card flex items-center gap-4 p-5">
              <div className="flex h-12 w-12 shrink-0 items-center justify-center rounded-2xl bg-[#DCEFE8] text-[#073B2A]">
                <ClipboardList className="h-6 w-6" />
              </div>
              <div>
                <p className="text-2xl font-extrabold text-[#172820]">
                  {activeTasksCount}
                </p>
                <p className="text-xs font-semibold text-[#172820]">
                  Active Allocations
                </p>
                <p className="text-[11px] text-[#68766E]">
                  Open, claimed, or in-transit tasks
                </p>
              </div>
            </div>

            <div className="br-card flex items-center gap-4 p-5">
              <div className="flex h-12 w-12 shrink-0 items-center justify-center rounded-2xl bg-[#DCEFE8] text-[#176B45]">
                <Truck className="h-6 w-6" />
              </div>
              <div>
                <p className="text-2xl font-extrabold text-[#172820]">
                  {deliveredTasksCount}
                </p>
                <p className="text-xs font-semibold text-[#172820]">
                  Delivery Operations
                </p>
                <p className="text-[11px] text-[#68766E]">
                  Confirmed shelter deliveries
                </p>
              </div>
            </div>
          </div>

          {/* Quick Operational Shortcuts */}
          <div className="grid gap-4 md:grid-cols-3">
            <div className="br-card flex flex-col justify-between space-y-4 p-5">
              <div className="space-y-1">
                <h2 className="text-base font-bold text-[#172820]">
                  Centre Management
                </h2>
                <p className="text-xs text-[#68766E]">
                  Register collection centres, update coordinates, assign
                  managers, or deactivate centres.
                </p>
              </div>
              <button
                type="button"
                onClick={() => selectSection("centres")}
                className="br-btn-primary w-full text-xs"
              >
                Open Centre Management <ArrowRight className="h-3.5 w-3.5" />
              </button>
            </div>

            <div className="br-card flex flex-col justify-between space-y-4 p-5">
              <div className="space-y-1">
                <h2 className="text-base font-bold text-[#172820]">
                  Shelters &amp; Allocations
                </h2>
                <p className="text-xs text-[#68766E]">
                  Register shelter requirements, inspect open requests, and run
                  guided inventory allocations.
                </p>
              </div>
              <button
                type="button"
                onClick={() => selectSection("logistics")}
                className="br-btn-accent w-full text-xs"
              >
                Open Shelters &amp; Allocations{" "}
                <ArrowRight className="h-3.5 w-3.5" />
              </button>
            </div>

            <div className="br-card flex flex-col justify-between space-y-4 p-5">
              <div className="space-y-1">
                <h2 className="text-base font-bold text-[#172820]">
                  Admin Audit Trail
                </h2>
                <p className="text-xs text-[#68766E]">
                  Inspect immutable append-only audit events by event type,
                  entity key, or actor ID.
                </p>
              </div>
              <button
                type="button"
                onClick={() => selectSection("audit")}
                className="br-btn-secondary w-full text-xs"
              >
                <FileSearch className="h-3.5 w-3.5" /> Open Audit Trail
              </button>
            </div>
          </div>
        </>
      )}

      {/* CENTRE MANAGEMENT */}
      {currentSection === "centres" && (
        <section className="br-card space-y-6 p-5 sm:p-6">
          <form onSubmit={handleCreateSubmit} className="space-y-4">
            <div className="flex items-center gap-2.5">
              <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-[#DCEFE8] text-[#073B2A]">
                <ShieldCheck className="h-5 w-5" />
              </div>
              <div>
                <h2 className="text-base font-bold text-[#172820]">
                  Create Collection Centre
                </h2>
                <p className="text-xs text-[#68766E]">
                  Enter verified coordinates and assign Centre Manager Cognito
                  subject UUIDs.
                </p>
              </div>
            </div>

            {createValidationError && (
              <div className="br-alert-error">{createValidationError}</div>
            )}

            <div className="grid gap-3 sm:grid-cols-2">
              <div>
                <label className="mb-1 block text-xs font-medium text-[#37473F]">
                  Centre Name
                </label>
                <input
                  type="text"
                  required
                  value={newCentreName}
                  onChange={(e) => setNewCentreName(e.target.value)}
                  placeholder="e.g. Avadi Relief Hub"
                  className="br-input"
                />
              </div>
              <div>
                <label className="mb-1 block text-xs font-medium text-[#37473F]">
                  Zone
                </label>
                <input
                  type="text"
                  required
                  value={newCentreZone}
                  onChange={(e) => setNewCentreZone(e.target.value)}
                  placeholder="e.g. CHENNAI"
                  className="br-input"
                />
              </div>
              <div className="sm:col-span-2">
                <label className="mb-1 block text-xs font-medium text-[#37473F]">
                  Street Address
                </label>
                <input
                  type="text"
                  required
                  value={newCentreAddress}
                  onChange={(e) => setNewCentreAddress(e.target.value)}
                  placeholder="Full street address"
                  className="br-input"
                />
              </div>
              <div>
                <label className="mb-1 block text-xs font-medium text-[#37473F]">
                  Latitude (-90 to 90)
                </label>
                <input
                  type="number"
                  step="any"
                  min={-90}
                  max={90}
                  required
                  value={newCentreLat}
                  onChange={(e) => setNewCentreLat(e.target.value)}
                  placeholder="e.g. 13.1143"
                  className="br-input font-mono text-xs"
                />
              </div>
              <div>
                <label className="mb-1 block text-xs font-medium text-[#37473F]">
                  Longitude (-180 to 180)
                </label>
                <input
                  type="number"
                  step="any"
                  min={-180}
                  max={180}
                  required
                  value={newCentreLng}
                  onChange={(e) => setNewCentreLng(e.target.value)}
                  placeholder="e.g. 80.0974"
                  className="br-input font-mono text-xs"
                />
              </div>
              <div className="sm:col-span-2 space-y-2">
                <label className="block text-xs font-medium text-[#37473F]">
                  Assigned Centre Managers (comma-separated Cognito sub UUIDs)
                </label>
                <input
                  type="text"
                  value={newCentreManagers}
                  onChange={(e) => setNewCentreManagers(e.target.value)}
                  placeholder="Paste Cognito user sub UUIDs (backend has no public user-directory endpoint)"
                  className="br-input font-mono text-xs"
                />
                {knownManagerSubs.length > 0 && (
                  <div className="flex flex-wrap items-center gap-1.5">
                    <span className="text-[11px] text-[#68766E]">
                      Existing assigned managers:
                    </span>
                    {knownManagerSubs.map((sub) => {
                      const active = newCentreManagers.includes(sub);
                      return (
                        <button
                          key={sub}
                          type="button"
                          onClick={() =>
                            setNewCentreManagers((prev) =>
                              toggleManagerInList(prev, sub)
                            )
                          }
                          className={`rounded-lg border px-2 py-0.5 font-mono text-[10px] transition-colors ${
                            active
                              ? "border-[#073B2A] bg-[#DCEFE8] font-semibold text-[#073B2A]"
                              : "border-[#D5CFC2] bg-[#F8F7F2] text-[#37473F] hover:bg-[#F2EFE8]"
                          }`}
                        >
                          {sub}
                        </button>
                      );
                    })}
                  </div>
                )}
              </div>
            </div>
            <button
              type="submit"
              disabled={creatingCentre}
              className="br-btn-primary"
            >
              {creatingCentre ? "Creating..." : "Create Centre"}
            </button>
          </form>

          <div className="space-y-3 border-t border-[#E6E2D8] pt-5">
            <h3 className="text-sm font-bold text-[#172820]">
              All Registered Centres ({adminCentres.length})
            </h3>
            {editValidationError && (
              <div className="br-alert-error">{editValidationError}</div>
            )}
            {adminCentres.length === 0 ? (
              <p className="text-xs text-[#68766E]">
                No collection centres registered yet.
              </p>
            ) : (
              adminCentres.map((c) => {
                const isEditing = editingCentreId === c.centre_id;
                const isToggling = togglingCentreId === c.centre_id;
                return (
                  <div
                    key={c.centre_id}
                    className="br-card-subtle space-y-3 p-4 text-xs"
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div>
                        <p className="font-semibold text-[#172820]">
                          {c.centre_name} ({c.zone})
                        </p>
                        <p className="font-mono text-[#68766E]">
                          {c.centre_id} · ({c.lat}, {c.lng}) · Managers:{" "}
                          {c.assigned_manager_ids.length > 0
                            ? c.assigned_manager_ids.join(", ")
                            : "None"}
                        </p>
                      </div>
                      <div className="flex items-center gap-2">
                        <StatusBadge
                          label={c.status}
                          tone={c.status === "ACTIVE" ? "success" : "warning"}
                        />
                        <button
                          type="button"
                          onClick={() =>
                            isEditing
                              ? handleCancelEditCentre()
                              : handleStartEditCentre(c)
                          }
                          className="br-btn-secondary px-2.5 py-1 text-xs"
                        >
                          {isEditing ? "Close" : "Edit"}
                        </button>
                        <button
                          type="button"
                          disabled={Boolean(togglingCentreId)}
                          onClick={() => void handleToggleStatusWithConfirm(c)}
                          className="br-btn-secondary px-2.5 py-1 text-xs"
                        >
                          {isToggling
                            ? "Updating..."
                            : c.status === "ACTIVE"
                              ? "Deactivate"
                              : "Activate"}
                        </button>
                      </div>
                    </div>

                    {isEditing && (
                      <form
                        onSubmit={(e) => void handleSaveEditSubmit(e, c)}
                        className="space-y-3 rounded-xl border border-[#D5CFC2] bg-white p-4"
                      >
                        <div className="flex flex-wrap items-center justify-between gap-2 text-[#37473F]">
                          <span>
                            Editing{" "}
                            <strong className="text-[#172820]">
                              {c.centre_name}
                            </strong>{" "}
                            ({c.zone}) ·{" "}
                            <span className="font-mono text-[#68766E]">
                              {c.centre_id}
                            </span>
                          </span>
                        </div>
                        <div className="grid gap-2 sm:grid-cols-2">
                          <div>
                            <label
                              htmlFor={`edit-lat-${c.centre_id}`}
                              className="mb-1 block text-[11px] font-medium text-[#37473F]"
                            >
                              Latitude (-90 to 90)
                            </label>
                            <input
                              id={`edit-lat-${c.centre_id}`}
                              type="number"
                              step="any"
                              min={-90}
                              max={90}
                              required
                              value={editingLatInput}
                              onChange={(e) =>
                                setEditingLatInput(e.target.value)
                              }
                              disabled={isSavingCentreEdit}
                              className="br-input font-mono text-xs"
                            />
                          </div>
                          <div>
                            <label
                              htmlFor={`edit-lng-${c.centre_id}`}
                              className="mb-1 block text-[11px] font-medium text-[#37473F]"
                            >
                              Longitude (-180 to 180)
                            </label>
                            <input
                              id={`edit-lng-${c.centre_id}`}
                              type="number"
                              step="any"
                              min={-180}
                              max={180}
                              required
                              value={editingLngInput}
                              onChange={(e) =>
                                setEditingLngInput(e.target.value)
                              }
                              disabled={isSavingCentreEdit}
                              className="br-input font-mono text-xs"
                            />
                          </div>
                        </div>
                        <div className="space-y-1.5">
                          <label
                            htmlFor={`edit-managers-${c.centre_id}`}
                            className="block text-[11px] font-medium text-[#37473F]"
                          >
                            Assigned Centre Manager Subs (comma-separated
                            Cognito sub UUIDs)
                          </label>
                          <input
                            id={`edit-managers-${c.centre_id}`}
                            type="text"
                            value={editingManagersInput}
                            onChange={(e) =>
                              setEditingManagersInput(e.target.value)
                            }
                            placeholder="Cognito user sub UUIDs"
                            disabled={isSavingCentreEdit}
                            className="br-input font-mono text-xs"
                          />
                        </div>
                        <div className="flex flex-wrap items-center gap-2">
                          <button
                            type="submit"
                            disabled={isSavingCentreEdit}
                            className="br-btn-primary px-3 py-1.5 text-xs"
                          >
                            {isSavingCentreEdit ? "Saving..." : "Save Changes"}
                          </button>
                          <button
                            type="button"
                            onClick={handleCancelEditCentre}
                            disabled={isSavingCentreEdit}
                            className="br-btn-secondary px-3 py-1.5 text-xs"
                          >
                            Cancel
                          </button>
                        </div>
                      </form>
                    )}
                  </div>
                );
              })
            )}
          </div>
        </section>
      )}

      {/* SHELTERS & ALLOCATIONS */}
      {currentSection === "logistics" && (
        <div className="space-y-6">
          <SheltersMatchingPanel
            canManage={true}
            onAllocationCreated={onAllocationCreated}
          />
          <AllocationsPanel isAdmin={true} latestRunId={latestRunId} />
        </div>
      )}

      {/* ADMIN AUDIT TRAIL */}
      {currentSection === "audit" && <AuditEventsPanel />}
    </div>
  );
}
