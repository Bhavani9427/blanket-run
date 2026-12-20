import {
  ArrowRight,
  Bell,
  Building2,
  ClipboardList,
  Heart,
  HeartHandshake,
  MapPin,
  Package,
  RefreshCw,
  ShieldAlert,
  Truck,
} from "lucide-react";
import { useEffect, useRef, useState, type FormEvent } from "react";
import type { AuthUser } from "../../auth/AuthContext";
import type {
  BlanketType,
  CentreInventoryRow,
  CentreSummary,
  CreateShelterRequestPayload,
  DonationItem,
  ShelterRequestItem,
  ShelterRequestStatus,
  UpdateShelterRequestPayload,
  UrgencyLevel,
} from "../../types/domain";
import { AuthPanel } from "../AuthPanel";
import { SheltersMatchingPanel } from "../SheltersMatchingPanel";
import { StatusBadge } from "../StatusBadge";

export type DonorSectionId =
  | "home"
  | "donate"
  | "centres"
  | "request"
  | "my_requests"
  | "my_donations"
  | "request_history"
  | "track_delivery";

type RecipientCategory = "Individual" | "Family" | "Shelter";

const BLANKET_TYPES: BlanketType[] = [
  "HEAVY_WOOL",
  "THERMAL_FLEECE",
  "QUILT",
  "KIDS_BLANKET",
];

const URGENCY_LEVELS: UrgencyLevel[] = ["CRITICAL", "HIGH", "MEDIUM", "LOW"];

interface DonorRequesterPortalProps {
  user: AuthUser | null;
  isLoadingAuth: boolean;
  isDonor: boolean;
  isRequester: boolean;
  isAdmin: boolean;
  isCentreManager: boolean;
  isVolunteer: boolean;
  activeSection: DonorSectionId;
  onSelectSection: (section: DonorSectionId) => void;
  centres: CentreSummary[];
  selectedCentreId: string;
  selectedInventory: CentreInventoryRow[];
  myDonations: DonationItem[];
  myRequests: ShelterRequestItem[];
  onRefreshDonations: () => Promise<void>;
  onRefreshMyRequests: () => Promise<void>;
  onFilterCentres: (zone?: string) => Promise<void>;
  onSelectCentreDetail: (centreId: string) => Promise<void>;
  onCreatePledge: (payload: {
    centre_id: string;
    item_type: BlanketType;
    quantity: number;
    notes?: string;
  }) => Promise<boolean>;
  onCancelDonation: (donationId: string) => Promise<void>;
  onCreateRequesterRequest: (
    payload: CreateShelterRequestPayload
  ) => Promise<boolean>;
  onUpdateRequesterRequest: (
    shelterId: string,
    requestId: string,
    payload: UpdateShelterRequestPayload
  ) => Promise<boolean>;
  onAllocationCreated?: (runId: string) => void;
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

function urgencyTone(urgency: UrgencyLevel): "danger" | "warning" | "info" | "neutral" {
  if (urgency === "CRITICAL") return "danger";
  if (urgency === "HIGH") return "warning";
  if (urgency === "MEDIUM") return "info";
  return "neutral";
}

function requestStatusTone(
  status: ShelterRequestStatus
): "success" | "info" | "warning" {
  if (status === "FULFILLED") return "success";
  if (status === "OPEN") return "info";
  return "warning";
}

export function DonorRequesterPortal({
  user,
  isLoadingAuth,
  isDonor,
  isRequester,
  isAdmin,
  isCentreManager,
  isVolunteer,
  activeSection,
  onSelectSection,
  centres,
  selectedCentreId,
  selectedInventory,
  myDonations,
  myRequests,
  onRefreshDonations,
  onRefreshMyRequests,
  onFilterCentres,
  onSelectCentreDetail,
  onCreatePledge,
  onCancelDonation,
  onCreateRequesterRequest,
  onUpdateRequesterRequest,
  onAllocationCreated,
}: DonorRequesterPortalProps) {
  const [zoneFilter, setZoneFilter] = useState("");
  const [pledgeCentreId, setPledgeCentreId] = useState(
    centres[0]?.centre_id ?? ""
  );
  const [pledgeType, setPledgeType] = useState<BlanketType>("HEAVY_WOOL");
  const [pledgeQty, setPledgeQty] = useState(10);
  const [pledgeNotes, setPledgeNotes] = useState("");
  const [submittingPledge, setSubmittingPledge] = useState(false);
  const [refreshing, setRefreshing] = useState(false);
  const [statusNotifications, setStatusNotifications] = useState<string[]>([]);
  const prevDonationStatusRef = useRef<Record<string, DonationItem["status"]>>(
    {}
  );

  // Requester form state (mapped strictly to CreateShelterRequestPayload)
  const [reqName, setReqName] = useState("");
  const [reqContact, setReqContact] = useState("");
  const [reqCategory, setReqCategory] = useState<RecipientCategory>("Shelter");
  const [reqItemType, setReqItemType] = useState<BlanketType>("HEAVY_WOOL");
  const [reqQty, setReqQty] = useState(10);
  const [reqUrgency, setReqUrgency] = useState<UrgencyLevel>("HIGH");
  const [reqZone, setReqZone] = useState("CHENNAI");
  const [reqAddress, setReqAddress] = useState("");
  const [reqLat, setReqLat] = useState("13.0827");
  const [reqLng, setReqLng] = useState("80.2707");
  const [reqAdditional, setReqAdditional] = useState("");
  const [submittingReq, setSubmittingReq] = useState(false);
  const [reqValidationErr, setReqValidationErr] = useState<string | null>(null);

  // Requester list filter & inline update
  const [historyFilter, setHistoryFilter] = useState<
    "ALL" | ShelterRequestStatus
  >("ALL");
  const [editingReqKey, setEditingReqKey] = useState<string | null>(null);
  const [editQty, setEditQty] = useState<number>(1);
  const [editUrgency, setEditUrgency] = useState<UrgencyLevel>("HIGH");
  const [savingEdit, setSavingEdit] = useState(false);

  useEffect(() => {
    const prevMap = prevDonationStatusRef.current;
    const transitions: string[] = [];
    const nextMap: Record<string, DonationItem["status"]> = {};
    for (const d of myDonations) {
      nextMap[d.donation_id] = d.status;
      const oldStatus = prevMap[d.donation_id];
      if (oldStatus && oldStatus !== d.status) {
        transitions.push(
          `Donation ${d.donation_id} (${d.quantity} × ${d.item_type}) updated: ${oldStatus} → ${d.status}.`
        );
      }
    }
    prevDonationStatusRef.current = nextMap;
    if (transitions.length > 0) {
      setStatusNotifications((prev) => [...transitions, ...prev].slice(0, 5));
    }
  }, [myDonations]);

  const effectiveCentreId = pledgeCentreId || centres[0]?.centre_id || "";
  const canDonate = isDonor || isAdmin;
  const canUseRequesterForm = isRequester || isAdmin;
  const canAccessOperatorShelters = isCentreManager || isAdmin || isVolunteer;
  const isPureRequester = isRequester && !isDonor && !isAdmin;

  const displayName =
    user?.email?.split("@")[0] || user?.primaryRole || "Member";

  // Donor metrics
  const pledgedCount = myDonations.filter((d) => d.status === "PLEDGED").length;
  const receivedCount = myDonations.filter(
    (d) => d.status === "RECEIVED"
  ).length;
  const activeBlanketsQty = myDonations
    .filter((d) => d.status !== "CANCELLED")
    .reduce((sum, d) => sum + d.quantity, 0);

  // Requester metrics
  const openRequestsCount = myRequests.filter(
    (r) => r.open_status === "OPEN"
  ).length;
  const fulfilledRequestsCount = myRequests.filter(
    (r) => r.open_status === "FULFILLED"
  ).length;
  const totalRequestedBlankets = myRequests
    .filter((r) => r.open_status !== "CANCELLED")
    .reduce((sum, r) => sum + r.requested_qty, 0);
  const totalAllocatedOrTransit = myRequests.reduce(
    (sum, r) => sum + r.allocated_qty + r.in_transit_qty,
    0
  );
  const totalDeliveredBlankets = myRequests.reduce(
    (sum, r) => sum + r.delivered_qty,
    0
  );

  async function handlePledgeSubmit(e: FormEvent) {
    e.preventDefault();
    if (submittingPledge || !effectiveCentreId) return;
    setSubmittingPledge(true);
    try {
      const ok = await onCreatePledge({
        centre_id: effectiveCentreId,
        item_type: pledgeType,
        quantity: Number(pledgeQty),
        notes: pledgeNotes.trim() || undefined,
      });
      if (ok) {
        setPledgeNotes("");
        setPledgeQty(10);
        onSelectSection("my_donations");
      }
    } finally {
      setSubmittingPledge(false);
    }
  }

  async function handleRequesterSubmit(e: FormEvent) {
    e.preventDefault();
    if (submittingReq) return;
    setReqValidationErr(null);

    const parsedLat = Number(reqLat);
    const parsedLng = Number(reqLng);
    if (!Number.isFinite(parsedLat) || parsedLat < -90 || parsedLat > 90) {
      setReqValidationErr("Latitude must be between -90 and 90.");
      return;
    }
    if (!Number.isFinite(parsedLng) || parsedLng < -180 || parsedLng > 180) {
      setReqValidationErr("Longitude must be between -180 and 180.");
      return;
    }

    const combinedName = `[${reqCategory}] ${reqName.trim()}`.slice(0, 120);
    const noteParts = [
      reqContact.trim() ? `Contact: ${reqContact.trim()}` : "",
      reqAddress.trim() ? `Address: ${reqAddress.trim()}` : "",
      reqAdditional.trim() ? `Notes: ${reqAdditional.trim()}` : "",
    ].filter(Boolean);
    const combinedNotes = noteParts.join(" | ").slice(0, 500) || undefined;

    setSubmittingReq(true);
    try {
      const ok = await onCreateRequesterRequest({
        shelter_name: combinedName,
        zone: reqZone.trim().toUpperCase(),
        lat: parsedLat,
        lng: parsedLng,
        item_type: reqItemType,
        requested_qty: Number(reqQty),
        urgency: reqUrgency,
        notes: combinedNotes,
      });
      if (ok) {
        setReqName("");
        setReqContact("");
        setReqAddress("");
        setReqAdditional("");
        onSelectSection("my_requests");
      }
    } finally {
      setSubmittingReq(false);
    }
  }

  async function handleSaveRequestEdit(req: ShelterRequestItem) {
    if (savingEdit) return;
    setSavingEdit(true);
    try {
      const ok = await onUpdateRequesterRequest(
        req.shelter_id,
        req.request_id,
        {
          requested_qty: Math.max(req.requested_qty, Number(editQty)),
          urgency: editUrgency,
        }
      );
      if (ok) {
        setEditingReqKey(null);
      }
    } finally {
      setSavingEdit(false);
    }
  }

  async function handleRefreshDonationsClick() {
    if (refreshing) return;
    setRefreshing(true);
    try {
      await onRefreshDonations();
    } finally {
      setRefreshing(false);
    }
  }

  async function handleRefreshRequestsClick() {
    if (refreshing) return;
    setRefreshing(true);
    try {
      await onRefreshMyRequests();
    } finally {
      setRefreshing(false);
    }
  }

  function renderDonationList(items: DonationItem[], showViewAll: boolean) {
    return (
      <section className="br-card space-y-4 p-5 sm:p-6">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h3 className="text-base font-bold text-[#172820]">
              {showViewAll ? "Recent Activity" : "My Donations"}
            </h3>
            <p className="text-xs text-[#68766E]">
              Live donation status tracked from pledge to centre intake (
              <span className="font-mono">PLEDGED</span>,{" "}
              <span className="font-mono">RECEIVED</span>,{" "}
              <span className="font-mono">CANCELLED</span>).
            </p>
          </div>
          <div className="flex items-center gap-2">
            <button
              type="button"
              disabled={refreshing}
              onClick={() => void handleRefreshDonationsClick()}
              className="br-btn-secondary px-3 py-1.5 text-xs"
            >
              <RefreshCw
                className={`h-3.5 w-3.5 ${refreshing ? "animate-spin" : ""}`}
              />{" "}
              Refresh
            </button>
            {showViewAll && (
              <button
                type="button"
                onClick={() => onSelectSection("my_donations")}
                className="inline-flex items-center gap-1 text-xs font-semibold text-[#176B45] hover:text-[#073B2A]"
              >
                View All <ArrowRight className="h-3.5 w-3.5" />
              </button>
            )}
          </div>
        </div>

        {statusNotifications.length > 0 && (
          <div className="br-alert-info space-y-1">
            <div className="flex items-center justify-between gap-2">
              <span className="inline-flex items-center gap-1.5 font-semibold">
                <Bell className="h-3.5 w-3.5" /> Status Updates
              </span>
              <button
                type="button"
                onClick={() => setStatusNotifications([])}
                className="text-[11px] underline"
              >
                Dismiss
              </button>
            </div>
            {statusNotifications.map((msg, i) => (
              <p key={`${msg}-${i}`}>{msg}</p>
            ))}
          </div>
        )}

        {items.length === 0 ? (
          <div className="br-card-subtle p-6 text-center text-xs text-[#68766E]">
            No donations pledged yet.{" "}
            {canDonate && (
              <button
                type="button"
                onClick={() => onSelectSection("donate")}
                className="font-semibold text-[#176B45] underline"
              >
                Pledge your first blanket
              </button>
            )}
          </div>
        ) : (
          <div className="space-y-2.5">
            {items.map((d) => (
              <div
                key={d.donation_id}
                className="br-card-subtle flex flex-wrap items-center justify-between gap-3 p-3.5 text-xs"
              >
                <div className="flex items-center gap-3">
                  <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-[#DCEFE8] text-[#073B2A]">
                    <Package className="h-4 w-4" />
                  </div>
                  <div>
                    <p className="font-semibold text-[#172820]">
                      Donation #{d.donation_id}
                    </p>
                    <p className="text-[#68766E]">
                      {d.quantity} × {d.item_type} · {d.centre_name}
                    </p>
                    {d.notes && (
                      <p className="mt-0.5 text-[11px] text-[#37473F]">
                        Note: {d.notes}
                      </p>
                    )}
                  </div>
                </div>

                <div className="flex flex-wrap items-center gap-3">
                  <StatusBadge
                    label={d.status}
                    tone={
                      d.status === "RECEIVED"
                        ? "success"
                        : d.status === "PLEDGED"
                          ? "info"
                          : "warning"
                    }
                  />
                  <span className="text-[11px] text-[#68766E]">
                    {formatDate(
                      d.received_at ||
                        d.cancelled_at ||
                        d.updated_at ||
                        d.created_at
                    )}
                  </span>
                  {d.status === "PLEDGED" && canDonate && (
                    <button
                      type="button"
                      onClick={() => void onCancelDonation(d.donation_id)}
                      className="rounded-lg border border-rose-200 bg-white px-2.5 py-1 font-medium text-rose-700 hover:bg-rose-50"
                    >
                      Cancel
                    </button>
                  )}
                </div>
              </div>
            ))}
          </div>
        )}
      </section>
    );
  }

  function renderMyRequestsList(
    items: ShelterRequestItem[],
    title: string,
    showViewAll: boolean,
    allowFilter: boolean
  ) {
    const filtered =
      allowFilter && historyFilter !== "ALL"
        ? items.filter((r) => r.open_status === historyFilter)
        : items;

    return (
      <section className="br-card space-y-4 p-5 sm:p-6">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h3 className="text-base font-bold text-[#172820]">{title}</h3>
            <p className="text-xs text-[#68766E]">
              Showing only requests created by your authenticated account.
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            {allowFilter && (
              <select
                aria-label="Filter request status"
                value={historyFilter}
                onChange={(e) =>
                  setHistoryFilter(
                    e.target.value as "ALL" | ShelterRequestStatus
                  )
                }
                className="br-input w-auto py-1.5 text-xs"
              >
                <option value="ALL">All Statuses</option>
                <option value="OPEN">OPEN</option>
                <option value="FULFILLED">FULFILLED</option>
                <option value="CANCELLED">CANCELLED</option>
              </select>
            )}
            <button
              type="button"
              disabled={refreshing}
              onClick={() => void handleRefreshRequestsClick()}
              className="br-btn-secondary px-3 py-1.5 text-xs"
            >
              <RefreshCw
                className={`h-3.5 w-3.5 ${refreshing ? "animate-spin" : ""}`}
              />{" "}
              Refresh
            </button>
            {showViewAll && (
              <button
                type="button"
                onClick={() => onSelectSection("my_requests")}
                className="inline-flex items-center gap-1 text-xs font-semibold text-[#176B45] hover:text-[#073B2A]"
              >
                View All <ArrowRight className="h-3.5 w-3.5" />
              </button>
            )}
          </div>
        </div>

        {filtered.length === 0 ? (
          <div className="br-card-subtle p-6 text-center text-xs text-[#68766E]">
            No requests found.{" "}
            {canUseRequesterForm && (
              <button
                type="button"
                onClick={() => onSelectSection("request")}
                className="font-semibold text-[#176B45] underline"
              >
                Submit a blanket request
              </button>
            )}
          </div>
        ) : (
          <div className="space-y-3">
            {filtered.map((r) => {
              const key = `${r.shelter_id}#${r.request_id}`;
              const isEditing = editingReqKey === key;
              return (
                <div
                  key={key}
                  className="br-card-subtle space-y-3 p-4 text-xs"
                >
                  <div className="flex flex-wrap items-start justify-between gap-3">
                    <div className="space-y-0.5">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="font-semibold text-[#172820]">
                          {r.shelter_name}
                        </span>
                        <span className="rounded-full bg-[#DCEFE8] px-2 py-0.5 text-[10px] font-semibold text-[#073B2A]">
                          {r.zone}
                        </span>
                      </div>
                      <p className="font-mono text-[11px] text-[#68766E]">
                        {r.request_id} · {r.requested_qty} × {r.item_type} ·{" "}
                        {formatDate(r.updated_at || r.created_at)}
                      </p>
                      {r.notes && (
                        <p className="text-[11px] text-[#37473F]">{r.notes}</p>
                      )}
                    </div>

                    <div className="flex flex-wrap items-center gap-2">
                      <StatusBadge
                        label={r.urgency}
                        tone={urgencyTone(r.urgency)}
                      />
                      <StatusBadge
                        label={r.open_status}
                        tone={requestStatusTone(r.open_status)}
                      />
                      {r.open_status === "OPEN" && !showViewAll && (
                        <button
                          type="button"
                          onClick={() => {
                            if (isEditing) {
                              setEditingReqKey(null);
                            } else {
                              setEditingReqKey(key);
                              setEditQty(r.requested_qty);
                              setEditUrgency(r.urgency);
                            }
                          }}
                          className="br-btn-secondary px-2.5 py-1 text-[11px]"
                        >
                          {isEditing ? "Close" : "Update"}
                        </button>
                      )}
                    </div>
                  </div>

                  {/* Real backend allocation/delivery counters */}
                  <div className="grid grid-cols-2 gap-2 border-t border-[#E6E2D8] pt-2.5 sm:grid-cols-4">
                    <div>
                      <p className="text-[10px] text-[#68766E]">Awaiting</p>
                      <p className="font-bold text-[#172820]">
                        {r.remaining_qty}
                      </p>
                    </div>
                    <div>
                      <p className="text-[10px] text-[#68766E]">Allocated</p>
                      <p className="font-bold text-[#073B2A]">
                        {r.allocated_qty}
                      </p>
                    </div>
                    <div>
                      <p className="text-[10px] text-[#68766E]">In Transit</p>
                      <p className="font-bold text-amber-800">
                        {r.in_transit_qty}
                      </p>
                    </div>
                    <div>
                      <p className="text-[10px] text-[#68766E]">Delivered</p>
                      <p className="font-bold text-[#176B45]">
                        {r.delivered_qty}
                      </p>
                    </div>
                  </div>

                  {isEditing && (
                    <div className="flex flex-wrap items-end gap-2 rounded-xl border border-[#D5CFC2] bg-white p-3">
                      <div>
                        <label className="mb-1 block text-[10px] font-medium text-[#68766E]">
                          Increase Qty (min {r.requested_qty})
                        </label>
                        <input
                          type="number"
                          min={r.requested_qty}
                          max={100000}
                          value={editQty}
                          onChange={(e) => setEditQty(Number(e.target.value))}
                          className="br-input w-28 py-1 text-xs"
                        />
                      </div>
                      <div>
                        <label className="mb-1 block text-[10px] font-medium text-[#68766E]">
                          Urgency
                        </label>
                        <select
                          value={editUrgency}
                          onChange={(e) =>
                            setEditUrgency(e.target.value as UrgencyLevel)
                          }
                          className="br-input w-32 py-1 text-xs"
                        >
                          {URGENCY_LEVELS.map((u) => (
                            <option key={u} value={u}>
                              {u}
                            </option>
                          ))}
                        </select>
                      </div>
                      <button
                        type="button"
                        disabled={savingEdit}
                        onClick={() => void handleSaveRequestEdit(r)}
                        className="br-btn-primary px-3 py-1.5 text-xs"
                      >
                        {savingEdit ? "Saving..." : "Save Update"}
                      </button>
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        )}
      </section>
    );
  }

  function renderCentresSection() {
    return (
      <section className="br-card space-y-4 p-5 sm:p-6">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2.5">
            <Building2 className="h-5 w-5 text-[#176B45]" />
            <div>
              <h3 className="text-base font-bold text-[#172820]">
                Active Collection Centres
              </h3>
              <p className="text-xs text-[#68766E]">
                Browse centres and inspect available stock before pledging.
              </p>
            </div>
          </div>
          <div className="flex items-center gap-2">
            <input
              type="text"
              value={zoneFilter}
              onChange={(e) => setZoneFilter(e.target.value)}
              placeholder="Filter by zone"
              className="br-input w-40 py-1.5 text-xs"
            />
            <button
              type="button"
              onClick={() => void onFilterCentres(zoneFilter)}
              className="br-btn-secondary py-1.5 text-xs"
            >
              <RefreshCw className="h-3.5 w-3.5" /> Refresh
            </button>
          </div>
        </div>

        {centres.length === 0 ? (
          <p className="text-sm text-[#68766E]">No active centres found.</p>
        ) : (
          <div className="grid gap-3 sm:grid-cols-2">
            {centres.map((c) => (
              <div key={c.centre_id} className="br-card-subtle p-4">
                <div className="flex items-start justify-between gap-2">
                  <div>
                    <p className="font-semibold text-[#172820]">
                      {c.centre_name}
                    </p>
                    <p className="mt-0.5 flex items-center gap-1 text-xs text-[#68766E]">
                      <MapPin className="h-3.5 w-3.5 text-[#176B45]" />
                      {c.zone} · {c.address}
                    </p>
                  </div>
                  <StatusBadge label={c.status} tone="success" />
                </div>
                <button
                  type="button"
                  onClick={() => void onSelectCentreDetail(c.centre_id)}
                  className="mt-3 text-xs font-semibold text-[#176B45] hover:underline"
                >
                  View Available Inventory ({c.centre_id})
                </button>
              </div>
            ))}
          </div>
        )}

        {selectedCentreId && (
          <div className="br-card-subtle p-4">
            <h4 className="text-sm font-semibold text-[#172820]">
              Inventory for {selectedCentreId}
            </h4>
            <div className="mt-3 grid gap-2 sm:grid-cols-4">
              {selectedInventory.map((row) => (
                <div
                  key={row.item_type}
                  className="rounded-xl border border-[#E6E2D8] bg-white p-3"
                >
                  <p className="font-mono text-xs text-[#68766E]">
                    {row.item_type}
                  </p>
                  <p className="mt-1 text-lg font-bold text-[#176B45]">
                    {row.available_qty}
                  </p>
                  <p className="text-[11px] text-[#68766E]">available</p>
                </div>
              ))}
            </div>
          </div>
        )}
      </section>
    );
  }

  return (
    <div className="space-y-6">
      {!isLoadingAuth && !user && <AuthPanel />}

      {/* HOME OVERVIEW */}
      {activeSection === "home" && (
        <>
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h1 className="text-2xl font-extrabold tracking-tight text-[#172820] sm:text-3xl">
                Welcome Back, {displayName}!
              </h1>
              <p className="mt-1 text-sm text-[#68766E]">
                {isPureRequester
                  ? "Submit blanket requests and track verified relief deliveries for your community."
                  : "Your contributions are bringing warmth and comfort to communities."}
              </p>
            </div>
          </div>

          {isPureRequester ? (
            <>
              {/* Requester KPI Cards */}
              <div className="grid gap-4 sm:grid-cols-3">
                <div className="br-card flex items-center gap-4 p-5">
                  <div className="flex h-12 w-12 shrink-0 items-center justify-center rounded-2xl bg-[#DCEFE8] text-[#176B45]">
                    <ClipboardList className="h-6 w-6" />
                  </div>
                  <div>
                    <p className="text-2xl font-extrabold text-[#172820]">
                      {myRequests.length}
                    </p>
                    <p className="text-xs font-semibold text-[#172820]">
                      Total Requests
                    </p>
                    <p className="text-[11px] text-[#68766E]">
                      {openRequestsCount} open · {fulfilledRequestsCount}{" "}
                      fulfilled
                    </p>
                  </div>
                </div>

                <div className="br-card flex items-center gap-4 p-5">
                  <div className="flex h-12 w-12 shrink-0 items-center justify-center rounded-2xl bg-[#F4E2CE] text-[#073B2A]">
                    <Package className="h-6 w-6" />
                  </div>
                  <div>
                    <p className="text-2xl font-extrabold text-[#172820]">
                      {totalRequestedBlankets}
                    </p>
                    <p className="text-xs font-semibold text-[#172820]">
                      Blankets Requested
                    </p>
                    <p className="text-[11px] text-[#68766E]">
                      {totalAllocatedOrTransit} allocated / in transit
                    </p>
                  </div>
                </div>

                <div className="br-card flex items-center gap-4 p-5">
                  <div className="flex h-12 w-12 shrink-0 items-center justify-center rounded-2xl bg-[#DCEFE8] text-[#073B2A]">
                    <Truck className="h-6 w-6" />
                  </div>
                  <div>
                    <p className="text-2xl font-extrabold text-[#172820]">
                      {totalDeliveredBlankets}
                    </p>
                    <p className="text-xs font-semibold text-[#172820]">
                      Blankets Delivered
                    </p>
                    <p className="text-[11px] text-[#68766E]">
                      Verified volunteer deliveries
                    </p>
                  </div>
                </div>
              </div>

              {/* Requester Action Cards */}
              <div className="grid gap-5 lg:grid-cols-12">
                <div className="flex flex-col justify-between rounded-2xl border border-[#E8C9A6] bg-gradient-to-br from-[#FAF0E4] via-[#F4E2CE]/70 to-[#F9EFE3] p-6 shadow-sm lg:col-span-7">
                  <div className="flex items-start justify-between gap-4">
                    <div className="space-y-2">
                      <h2 className="text-xl font-extrabold text-[#172820]">
                        Request Blankets
                      </h2>
                      <p className="max-w-md text-sm text-[#37473F]">
                        Submit a verified winter-relief blanket request for an
                        individual, family, or shelter.
                      </p>
                    </div>
                    <div className="hidden h-12 w-12 shrink-0 items-center justify-center rounded-2xl bg-white/80 text-[#073B2A] shadow-xs sm:flex">
                      <HeartHandshake className="h-6 w-6" />
                    </div>
                  </div>
                  <div className="mt-6">
                    <button
                      type="button"
                      onClick={() => onSelectSection("request")}
                      className="br-btn-primary px-5 py-2.5 text-sm"
                    >
                      Request Blankets <ArrowRight className="h-4 w-4" />
                    </button>
                  </div>
                </div>

                <div className="flex flex-col justify-between rounded-2xl border border-[#B7DFCE] bg-gradient-to-br from-[#EEF7F4] to-[#DCEFE8]/75 p-6 shadow-sm lg:col-span-5">
                  <div className="flex items-start justify-between gap-4">
                    <div className="space-y-2">
                      <h2 className="text-xl font-extrabold text-[#172820]">
                        Track Delivery
                      </h2>
                      <p className="text-sm text-[#37473F]">
                        Monitor live allocation, in-transit, and delivered
                        quantities for your requests.
                      </p>
                    </div>
                    <div className="hidden h-12 w-12 shrink-0 items-center justify-center rounded-2xl bg-white/80 text-[#176B45] shadow-xs sm:flex">
                      <Truck className="h-6 w-6" />
                    </div>
                  </div>
                  <div className="mt-6">
                    <button
                      type="button"
                      onClick={() => onSelectSection("track_delivery")}
                      className="br-btn-secondary border-[#073B2A]/20 px-5 py-2.5 text-sm font-semibold"
                    >
                      Track Delivery <ArrowRight className="h-4 w-4" />
                    </button>
                  </div>
                </div>
              </div>

              {renderMyRequestsList(
                myRequests.slice(0, 5),
                "Recent Requests",
                true,
                false
              )}
            </>
          ) : (
            <>
              {/* Donor KPI Summary Cards */}
              <div className="grid gap-4 sm:grid-cols-3">
                <div className="br-card flex items-center gap-4 p-5">
                  <div className="flex h-12 w-12 shrink-0 items-center justify-center rounded-2xl bg-[#DCEFE8] text-[#176B45]">
                    <Heart className="h-6 w-6" />
                  </div>
                  <div>
                    <p className="text-2xl font-extrabold text-[#172820]">
                      {myDonations.length}
                    </p>
                    <p className="text-xs font-semibold text-[#172820]">
                      Total Donations
                    </p>
                    <p className="text-[11px] text-[#68766E]">
                      {pledgedCount} pledged · {receivedCount} received
                    </p>
                  </div>
                </div>

                <div className="br-card flex items-center gap-4 p-5">
                  <div className="flex h-12 w-12 shrink-0 items-center justify-center rounded-2xl bg-[#F4E2CE] text-[#073B2A]">
                    <Package className="h-6 w-6" />
                  </div>
                  <div>
                    <p className="text-2xl font-extrabold text-[#172820]">
                      {activeBlanketsQty}
                    </p>
                    <p className="text-xs font-semibold text-[#172820]">
                      Blankets Donated
                    </p>
                    <p className="text-[11px] text-[#68766E]">
                      Active pledged &amp; received units
                    </p>
                  </div>
                </div>

                <div className="br-card flex items-center gap-4 p-5">
                  <div className="flex h-12 w-12 shrink-0 items-center justify-center rounded-2xl bg-[#DCEFE8] text-[#073B2A]">
                    <Truck className="h-6 w-6" />
                  </div>
                  <div>
                    <p className="text-xl font-extrabold text-[#172820]">
                      {receivedCount} Intake Verified
                    </p>
                    <p className="text-xs font-semibold text-[#172820]">
                      Deliveries Completed
                    </p>
                    <p className="text-[11px] text-[#68766E]">
                      Tracked by ops after centre intake
                    </p>
                  </div>
                </div>
              </div>

              {/* 2 Prominent Action Cards */}
              <div className="grid gap-5 lg:grid-cols-12">
                <div className="flex flex-col justify-between rounded-2xl border border-[#E8C9A6] bg-gradient-to-br from-[#FAF0E4] via-[#F4E2CE]/70 to-[#F9EFE3] p-6 shadow-sm lg:col-span-7">
                  <div className="flex items-start justify-between gap-4">
                    <div className="space-y-2">
                      <h2 className="text-xl font-extrabold text-[#172820]">
                        Donate Blankets
                      </h2>
                      <p className="max-w-md text-sm text-[#37473F]">
                        Help shelters and individuals stay warm this winter
                        season by pledging blankets to an active collection
                        centre.
                      </p>
                    </div>
                    <div className="hidden h-12 w-12 shrink-0 items-center justify-center rounded-2xl bg-white/80 text-[#073B2A] shadow-xs sm:flex">
                      <HeartHandshake className="h-6 w-6" />
                    </div>
                  </div>

                  <div className="mt-6 flex flex-wrap items-center gap-3">
                    <button
                      type="button"
                      onClick={() => onSelectSection("donate")}
                      className="br-btn-primary px-5 py-2.5 text-sm"
                    >
                      Donate Now <ArrowRight className="h-4 w-4" />
                    </button>
                    <span className="text-xs font-medium text-[#68766E]">
                      {centres.length} active collection centres available
                    </span>
                  </div>
                </div>

                <div className="flex flex-col justify-between rounded-2xl border border-[#B7DFCE] bg-gradient-to-br from-[#EEF7F4] to-[#DCEFE8]/75 p-6 shadow-sm lg:col-span-5">
                  <div className="flex items-start justify-between gap-4">
                    <div className="space-y-2">
                      <h2 className="text-xl font-extrabold text-[#172820]">
                        Collection Centres
                      </h2>
                      <p className="text-sm text-[#37473F]">
                        Browse active centres and inspect available blanket
                        stock before pledging.
                      </p>
                    </div>
                    <div className="hidden h-12 w-12 shrink-0 items-center justify-center rounded-2xl bg-white/80 text-[#176B45] shadow-xs sm:flex">
                      <Building2 className="h-6 w-6" />
                    </div>
                  </div>

                  <div className="mt-6 flex flex-wrap items-center gap-3">
                    <button
                      type="button"
                      onClick={() => onSelectSection("centres")}
                      className="br-btn-secondary border-[#073B2A]/20 px-5 py-2.5 text-sm font-semibold"
                    >
                      View Centres <ArrowRight className="h-4 w-4" />
                    </button>
                  </div>
                </div>
              </div>

              {canDonate && renderDonationList(myDonations.slice(0, 5), true)}
            </>
          )}
        </>
      )}

      {/* DONATE BLANKETS */}
      {activeSection === "donate" && (
        <div className="space-y-6">
          {canDonate ? (
            <section className="br-card space-y-5 p-6">
              <form onSubmit={handlePledgeSubmit} className="space-y-4">
                <div className="flex items-center gap-2.5">
                  <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-[#F4E2CE] text-[#073B2A]">
                    <HeartHandshake className="h-5 w-5" />
                  </div>
                  <div>
                    <h2 className="text-lg font-bold text-[#172820]">
                      Pledge Winter-Relief Blankets
                    </h2>
                    <p className="text-xs text-[#68766E]">
                      Select an active centre, blanket type, and quantity to
                      submit your pledge.
                    </p>
                  </div>
                </div>

                <div className="grid gap-3 sm:grid-cols-3">
                  <select
                    required
                    value={effectiveCentreId}
                    onChange={(e) => setPledgeCentreId(e.target.value)}
                    className="br-input"
                  >
                    {centres.map((c) => (
                      <option key={c.centre_id} value={c.centre_id}>
                        {c.centre_name} ({c.zone})
                      </option>
                    ))}
                  </select>
                  <select
                    value={pledgeType}
                    onChange={(e) =>
                      setPledgeType(e.target.value as BlanketType)
                    }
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
                    value={pledgeQty}
                    onChange={(e) => setPledgeQty(Number(e.target.value))}
                    className="br-input"
                  />
                </div>

                <input
                  type="text"
                  maxLength={500}
                  value={pledgeNotes}
                  onChange={(e) => setPledgeNotes(e.target.value)}
                  placeholder="Optional drop-off notes"
                  className="br-input"
                />

                <button
                  type="submit"
                  disabled={submittingPledge || !effectiveCentreId}
                  className="br-btn-primary"
                >
                  {submittingPledge ? "Submitting..." : "Submit Pledge"}
                </button>
              </form>
            </section>
          ) : (
            <div className="br-alert-warning">
              Pledge submission requires a Donor or Admin account.
            </div>
          )}

          {renderCentresSection()}
        </div>
      )}

      {/* REQUEST BLANKETS */}
      {activeSection === "request" && (
        <>
          {canUseRequesterForm ? (
            <section className="br-card space-y-5 p-6">
              <div className="flex items-center gap-2.5">
                <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-[#F4E2CE] text-[#073B2A]">
                  <HeartHandshake className="h-5 w-5" />
                </div>
                <div>
                  <h2 className="text-lg font-bold text-[#172820]">
                    Request Winter-Relief Blankets
                  </h2>
                  <p className="text-xs text-[#68766E]">
                    Submit a blanket request. Requests are reviewed and
                    allocated by verified Centre Managers.
                  </p>
                </div>
              </div>

              {reqValidationErr && (
                <div className="br-alert-error">{reqValidationErr}</div>
              )}

              <form onSubmit={handleRequesterSubmit} className="space-y-4">
                <div className="grid gap-3 sm:grid-cols-3">
                  <div>
                    <label className="mb-1 block text-xs font-medium text-[#37473F]">
                      Requester / Shelter Name
                    </label>
                    <input
                      type="text"
                      required
                      maxLength={100}
                      value={reqName}
                      onChange={(e) => setReqName(e.target.value)}
                      placeholder="Full name or shelter name"
                      className="br-input"
                    />
                  </div>
                  <div>
                    <label className="mb-1 block text-xs font-medium text-[#37473F]">
                      Contact Information
                    </label>
                    <input
                      type="text"
                      required
                      maxLength={120}
                      value={reqContact}
                      onChange={(e) => setReqContact(e.target.value)}
                      placeholder="Phone or email"
                      className="br-input"
                    />
                  </div>
                  <div>
                    <label className="mb-1 block text-xs font-medium text-[#37473F]">
                      Recipient Category
                    </label>
                    <select
                      value={reqCategory}
                      onChange={(e) =>
                        setReqCategory(e.target.value as RecipientCategory)
                      }
                      className="br-input"
                    >
                      <option value="Individual">Individual</option>
                      <option value="Family">Family</option>
                      <option value="Shelter">Shelter</option>
                    </select>
                  </div>
                </div>

                <div className="grid gap-3 sm:grid-cols-3">
                  <div>
                    <label className="mb-1 block text-xs font-medium text-[#37473F]">
                      Blanket Type
                    </label>
                    <select
                      value={reqItemType}
                      onChange={(e) =>
                        setReqItemType(e.target.value as BlanketType)
                      }
                      className="br-input"
                    >
                      {BLANKET_TYPES.map((t) => (
                        <option key={t} value={t}>
                          {t}
                        </option>
                      ))}
                    </select>
                  </div>
                  <div>
                    <label className="mb-1 block text-xs font-medium text-[#37473F]">
                      Quantity
                    </label>
                    <input
                      type="number"
                      min={1}
                      max={100000}
                      required
                      value={reqQty}
                      onChange={(e) => setReqQty(Number(e.target.value))}
                      className="br-input"
                    />
                  </div>
                  <div>
                    <label className="mb-1 block text-xs font-medium text-[#37473F]">
                      Urgency
                    </label>
                    <select
                      value={reqUrgency}
                      onChange={(e) =>
                        setReqUrgency(e.target.value as UrgencyLevel)
                      }
                      className="br-input"
                    >
                      {URGENCY_LEVELS.map((u) => (
                        <option key={u} value={u}>
                          {u}
                        </option>
                      ))}
                    </select>
                  </div>
                </div>

                <div className="grid gap-3 sm:grid-cols-4">
                  <div>
                    <label className="mb-1 block text-xs font-medium text-[#37473F]">
                      City / Zone
                    </label>
                    <input
                      type="text"
                      required
                      maxLength={40}
                      value={reqZone}
                      onChange={(e) => setReqZone(e.target.value)}
                      placeholder="e.g. CHENNAI"
                      className="br-input"
                    />
                  </div>
                  <div className="sm:col-span-3">
                    <label className="mb-1 block text-xs font-medium text-[#37473F]">
                      Location &amp; Address
                    </label>
                    <input
                      type="text"
                      required
                      maxLength={200}
                      value={reqAddress}
                      onChange={(e) => setReqAddress(e.target.value)}
                      placeholder="Street address / landmark"
                      className="br-input"
                    />
                  </div>
                </div>

                <div className="grid gap-3 sm:grid-cols-2">
                  <div>
                    <label className="mb-1 block text-xs font-medium text-[#37473F]">
                      Latitude
                    </label>
                    <input
                      type="number"
                      step="any"
                      required
                      value={reqLat}
                      onChange={(e) => setReqLat(e.target.value)}
                      className="br-input font-mono text-xs"
                    />
                  </div>
                  <div>
                    <label className="mb-1 block text-xs font-medium text-[#37473F]">
                      Longitude
                    </label>
                    <input
                      type="number"
                      step="any"
                      required
                      value={reqLng}
                      onChange={(e) => setReqLng(e.target.value)}
                      className="br-input font-mono text-xs"
                    />
                  </div>
                </div>

                <div>
                  <label className="mb-1 block text-xs font-medium text-[#37473F]">
                    Additional Information
                  </label>
                  <input
                    type="text"
                    maxLength={250}
                    value={reqAdditional}
                    onChange={(e) => setReqAdditional(e.target.value)}
                    placeholder="Optional delivery instructions or special notes"
                    className="br-input"
                  />
                </div>

                <button
                  type="submit"
                  disabled={submittingReq}
                  className="br-btn-primary"
                >
                  {submittingReq ? "Submitting..." : "Submit Blanket Request"}
                </button>
              </form>
            </section>
          ) : canAccessOperatorShelters ? (
            <SheltersMatchingPanel
              canManage={isCentreManager || isAdmin}
              onAllocationCreated={(runId) => onAllocationCreated?.(runId)}
            />
          ) : (
            <section className="br-card space-y-4 p-6">
              <div className="flex items-start gap-3">
                <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-[#DCEFE8] text-[#073B2A]">
                  <ShieldAlert className="h-5 w-5" />
                </div>
                <div className="space-y-1.5">
                  <h2 className="text-base font-bold text-[#172820]">
                    Requester Account Required
                  </h2>
                  <p className="text-sm leading-relaxed text-[#68766E]">
                    Blanket requests are submitted by registered Requester,
                    Centre Manager, or Admin accounts. Your current Donor
                    account can pledge blankets and track donations.
                  </p>
                </div>
              </div>
              <div className="flex flex-wrap gap-2 pt-1">
                <button
                  type="button"
                  onClick={() => onSelectSection("donate")}
                  className="br-btn-primary text-xs"
                >
                  Go to Donate Blankets
                </button>
                <button
                  type="button"
                  onClick={() => onSelectSection("home")}
                  className="br-btn-secondary text-xs"
                >
                  Back to Home
                </button>
              </div>
            </section>
          )}
        </>
      )}

      {/* MY REQUESTS */}
      {activeSection === "my_requests" && (
        <>
          {canUseRequesterForm ? (
            renderMyRequestsList(myRequests, "My Requests", false, false)
          ) : canAccessOperatorShelters ? (
            <SheltersMatchingPanel
              canManage={isCentreManager || isAdmin}
              onAllocationCreated={(runId) => onAllocationCreated?.(runId)}
            />
          ) : (
            <div className="br-alert-info">
              Register or sign in with a Requester account to submit and view
              your own blanket requests.
            </div>
          )}
        </>
      )}

      {/* REQUEST HISTORY */}
      {activeSection === "request_history" &&
        renderMyRequestsList(myRequests, "Request History", false, true)}

      {/* TRACK DELIVERY */}
      {activeSection === "track_delivery" && (
        <section className="br-card space-y-4 p-5 sm:p-6">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h2 className="text-base font-bold text-[#172820]">
                Track Delivery Progress
              </h2>
              <p className="text-xs text-[#68766E]">
                Live allocation and delivery quantities reported by the backend.
              </p>
            </div>
            <button
              type="button"
              disabled={refreshing}
              onClick={() => void handleRefreshRequestsClick()}
              className="br-btn-secondary px-3 py-1.5 text-xs"
            >
              <RefreshCw
                className={`h-3.5 w-3.5 ${refreshing ? "animate-spin" : ""}`}
              />{" "}
              Refresh
            </button>
          </div>

          {myRequests.length === 0 ? (
            <div className="br-card-subtle p-6 text-center text-xs text-[#68766E]">
              No requests to track yet.
            </div>
          ) : (
            <div className="space-y-3">
              {myRequests.map((r) => {
                const total = Math.max(1, r.requested_qty);
                const deliveredPct = Math.min(
                  100,
                  Math.round((r.delivered_qty / total) * 100)
                );
                const transitPct = Math.min(
                  100 - deliveredPct,
                  Math.round((r.in_transit_qty / total) * 100)
                );
                const allocatedPct = Math.min(
                  100 - deliveredPct - transitPct,
                  Math.round((r.allocated_qty / total) * 100)
                );
                return (
                  <div
                    key={`${r.shelter_id}#${r.request_id}`}
                    className="br-card-subtle space-y-3 p-4 text-xs"
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div>
                        <p className="font-semibold text-[#172820]">
                          {r.shelter_name} · {r.requested_qty} × {r.item_type}
                        </p>
                        <p className="font-mono text-[11px] text-[#68766E]">
                          {r.request_id} · {r.zone}
                        </p>
                      </div>
                      <StatusBadge
                        label={r.open_status}
                        tone={requestStatusTone(r.open_status)}
                      />
                    </div>

                    {/* Stacked Progress Bar */}
                    <div className="h-2.5 w-full overflow-hidden rounded-full bg-[#E6E2D8]">
                      <div className="flex h-full w-full">
                        <div
                          style={{ width: `${deliveredPct}%` }}
                          className="bg-[#176B45]"
                          title={`Delivered: ${r.delivered_qty}`}
                        />
                        <div
                          style={{ width: `${transitPct}%` }}
                          className="bg-amber-500"
                          title={`In Transit: ${r.in_transit_qty}`}
                        />
                        <div
                          style={{ width: `${allocatedPct}%` }}
                          className="bg-[#073B2A]/60"
                          title={`Allocated: ${r.allocated_qty}`}
                        />
                      </div>
                    </div>

                    <div className="grid grid-cols-2 gap-2 text-[11px] sm:grid-cols-4">
                      <span className="text-[#68766E]">
                        Awaiting:{" "}
                        <strong className="text-[#172820]">
                          {r.remaining_qty}
                        </strong>
                      </span>
                      <span className="text-[#68766E]">
                        Allocated:{" "}
                        <strong className="text-[#073B2A]">
                          {r.allocated_qty}
                        </strong>
                      </span>
                      <span className="text-[#68766E]">
                        In Transit:{" "}
                        <strong className="text-amber-800">
                          {r.in_transit_qty}
                        </strong>
                      </span>
                      <span className="text-[#68766E]">
                        Delivered:{" "}
                        <strong className="text-[#176B45]">
                          {r.delivered_qty}
                        </strong>
                      </span>
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </section>
      )}

      {/* COLLECTION CENTRES */}
      {activeSection === "centres" && renderCentresSection()}

      {/* MY DONATIONS */}
      {activeSection === "my_donations" && (
        <div className="space-y-6">
          {canDonate ? (
            renderDonationList(myDonations, false)
          ) : (
            <div className="br-alert-info">
              Donation history is available for Donor and Admin accounts.
            </div>
          )}
        </div>
      )}
    </div>
  );
}
