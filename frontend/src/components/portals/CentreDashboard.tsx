import {
  ArrowRight,
  Building2,
  Compass,
  Package,
  PackageCheck,
  RefreshCw,
  Truck,
} from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { getCentre, listShelterRequests } from "../../api/client";
import type { AuthUser } from "../../auth/AuthContext";
import type {
  CentreInventoryRow,
  CentreSummary,
  DonationItem,
  ShelterRequestItem,
} from "../../types/domain";
import { AllocationsPanel } from "../AllocationsPanel";
import { SheltersMatchingPanel } from "../SheltersMatchingPanel";
import { StatusBadge } from "../StatusBadge";

export type CentreSectionId = "home" | "intake" | "shelters" | "allocations";

interface CentreDashboardProps {
  user?: AuthUser | null;
  isAdmin: boolean;
  activeSection?: CentreSectionId;
  onSelectSection?: (section: CentreSectionId) => void;
  availableCentres: CentreSummary[];
  managerCentreId: string;
  onSelectCentreId: (centreId: string) => void;
  centreDonations: DonationItem[];
  onLoadCentreDonations: (centreId: string) => Promise<void>;
  onReceiveDonation: (donationId: string) => Promise<void>;
  onCancelDonation?: (donationId: string) => Promise<void>;
  latestRunId: string;
  onAllocationCreated: (runId: string) => void;
}

export function CentreDashboard({
  user,
  isAdmin,
  activeSection,
  onSelectSection,
  availableCentres,
  managerCentreId,
  onSelectCentreId,
  centreDonations,
  onLoadCentreDonations,
  onReceiveDonation,
  onCancelDonation,
  latestRunId,
  onAllocationCreated,
}: CentreDashboardProps) {
  const [internalSection, setInternalSection] =
    useState<CentreSectionId>("home");
  const currentSection = activeSection ?? internalSection;
  const selectSection = onSelectSection ?? setInternalSection;

  const [inventory, setInventory] = useState<CentreInventoryRow[]>([]);
  const [loadingInv, setLoadingInv] = useState(false);
  const [openRequests, setOpenRequests] = useState<ShelterRequestItem[]>([]);
  const [loadingRequests, setLoadingRequests] = useState(false);

  const loadInventory = useCallback(async (cid: string) => {
    if (!cid) {
      setInventory([]);
      return;
    }
    setLoadingInv(true);
    try {
      const detail = await getCentre(cid);
      setInventory(detail.inventory);
    } catch {
      setInventory([]);
    } finally {
      setLoadingInv(false);
    }
  }, []);

  const loadOpenRequests = useCallback(async () => {
    setLoadingRequests(true);
    try {
      const items = await listShelterRequests({ status: "OPEN" });
      setOpenRequests(items);
    } catch {
      setOpenRequests([]);
    } finally {
      setLoadingRequests(false);
    }
  }, []);

  useEffect(() => {
    if (managerCentreId) {
      void loadInventory(managerCentreId);
    }
  }, [managerCentreId, loadInventory]);

  useEffect(() => {
    void loadOpenRequests();
  }, [loadOpenRequests]);

  const displayName =
    user?.email?.split("@")[0] || (isAdmin ? "Admin" : "Centre Manager");
  const pledgedCount = centreDonations.filter(
    (d) => d.status === "PLEDGED"
  ).length;
  const receivedCount = centreDonations.filter(
    (d) => d.status === "RECEIVED"
  ).length;
  const totalAvailableQty = inventory.reduce(
    (sum, r) => sum + r.available_qty,
    0
  );
  const totalReservedQty = inventory.reduce(
    (sum, r) => sum + r.reserved_qty,
    0
  );
  const totalInTransitQty = inventory.reduce(
    (sum, r) => sum + (r.in_transit_qty ?? 0),
    0
  );

  function handleRefreshCentre() {
    if (managerCentreId) {
      void onLoadCentreDonations(managerCentreId);
      void loadInventory(managerCentreId);
    }
    void loadOpenRequests();
  }

  return (
    <div className="space-y-6">
      {/* Centre Scope Selector Bar */}
      <section className="br-card flex flex-wrap items-center justify-between gap-3 p-4 sm:px-6 sm:py-4">
        <div>
          <h2 className="text-sm font-bold text-[#172820]">
            Collection Centre Scope
          </h2>
          <p className="text-xs text-[#68766E]">
            {isAdmin
              ? "Admin cross-centre view: select any active centre."
              : "Scoped to your assigned collection centres."}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <select
            aria-label="Select assigned collection centre"
            value={managerCentreId}
            onChange={(e) => onSelectCentreId(e.target.value)}
            className="br-input w-auto py-1.5 text-xs"
          >
            <option value="">Select centre</option>
            {availableCentres.map((c) => (
              <option key={c.centre_id} value={c.centre_id}>
                {c.centre_name} ({c.centre_id})
              </option>
            ))}
          </select>
          <button
            type="button"
            disabled={!managerCentreId}
            onClick={handleRefreshCentre}
            className="br-btn-secondary py-1.5 text-xs"
          >
            <RefreshCw className="h-3.5 w-3.5" /> Refresh
          </button>
        </div>
      </section>

      {/* CENTRE MANAGER HOME */}
      {currentSection === "home" && (
        <>
          <div>
            <h1 className="text-2xl font-extrabold tracking-tight text-[#172820] sm:text-3xl">
              Centre Manager Dashboard
            </h1>
            <p className="mt-1 text-sm text-[#68766E]">
              Welcome back, {displayName}. Manage inventory, incoming
              donations, shelter requests, and allocations.
            </p>
          </div>

          {/* 5 Operational KPI Cards */}
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-5">
            <div className="br-card flex items-center gap-3.5 p-4">
              <div className="flex h-11 w-11 shrink-0 items-center justify-center rounded-2xl bg-[#DCEFE8] text-[#073B2A]">
                <Building2 className="h-5 w-5" />
              </div>
              <div>
                <p className="text-xl font-extrabold text-[#172820]">
                  {availableCentres.length}
                </p>
                <p className="text-xs font-semibold text-[#172820]">
                  Assigned Centres
                </p>
              </div>
            </div>

            <div className="br-card flex items-center gap-3.5 p-4">
              <div className="flex h-11 w-11 shrink-0 items-center justify-center rounded-2xl bg-[#DCEFE8] text-[#176B45]">
                <Package className="h-5 w-5" />
              </div>
              <div>
                <p className="text-xl font-extrabold text-[#172820]">
                  {totalAvailableQty}
                </p>
                <p className="text-xs font-semibold text-[#172820]">
                  Available Stock
                </p>
              </div>
            </div>

            <div className="br-card flex items-center gap-3.5 p-4">
              <div className="flex h-11 w-11 shrink-0 items-center justify-center rounded-2xl bg-[#F4E2CE] text-[#073B2A]">
                <PackageCheck className="h-5 w-5" />
              </div>
              <div>
                <p className="text-xl font-extrabold text-[#172820]">
                  {pledgedCount}
                </p>
                <p className="text-xs font-semibold text-[#172820]">
                  Awaiting Intake
                </p>
              </div>
            </div>

            <div className="br-card flex items-center gap-3.5 p-4">
              <div className="flex h-11 w-11 shrink-0 items-center justify-center rounded-2xl bg-[#F4E2CE] text-[#073B2A]">
                <Compass className="h-5 w-5" />
              </div>
              <div>
                <p className="text-xl font-extrabold text-[#172820]">
                  {openRequests.length}
                </p>
                <p className="text-xs font-semibold text-[#172820]">
                  Pending Requests
                </p>
              </div>
            </div>

            <div className="br-card flex items-center gap-3.5 p-4">
              <div className="flex h-11 w-11 shrink-0 items-center justify-center rounded-2xl bg-[#DCEFE8] text-[#073B2A]">
                <Truck className="h-5 w-5" />
              </div>
              <div>
                <p className="text-xl font-extrabold text-[#172820]">
                  {totalReservedQty + totalInTransitQty}
                </p>
                <p className="text-xs font-semibold text-[#172820]">
                  Active Allocations
                </p>
                <p className="text-[10px] text-[#68766E]">
                  {totalReservedQty} reserved · {totalInTransitQty} transit
                </p>
              </div>
            </div>
          </div>

          {/* Two-Column Inventory Overview + Pending Shelter Requests */}
          <div className="grid gap-5 lg:grid-cols-12">
            <section className="br-card space-y-4 p-5 sm:p-6 lg:col-span-6">
              <div className="flex items-center justify-between gap-2">
                <div>
                  <h2 className="text-base font-bold text-[#172820]">
                    Inventory Overview
                  </h2>
                  <p className="text-xs text-[#68766E]">
                    Live stock conservation for selected centre
                  </p>
                </div>
                <button
                  type="button"
                  onClick={() => selectSection("intake")}
                  className="inline-flex items-center gap-1 text-xs font-semibold text-[#176B45] hover:text-[#073B2A]"
                >
                  Intake &amp; Stock <ArrowRight className="h-3.5 w-3.5" />
                </button>
              </div>

              {!managerCentreId ? (
                <p className="text-xs text-[#68766E]">
                  Select an assigned centre above to view inventory.
                </p>
              ) : loadingInv ? (
                <p className="text-xs text-[#68766E]">Loading inventory...</p>
              ) : inventory.length === 0 ? (
                <p className="text-xs text-[#68766E]">
                  No inventory records yet for this centre.
                </p>
              ) : (
                <div className="grid gap-2.5 sm:grid-cols-2">
                  {inventory.map((row) => (
                    <div key={row.item_type} className="br-card-subtle p-3.5">
                      <p className="font-mono text-xs font-semibold text-[#172820]">
                        {row.item_type}
                      </p>
                      <p className="mt-1 text-xl font-extrabold text-[#176B45]">
                        {row.available_qty}
                      </p>
                      <p className="text-[11px] text-[#68766E]">
                        available · reserved: {row.reserved_qty} · delivered:{" "}
                        {row.delivered_qty ?? 0}
                      </p>
                    </div>
                  ))}
                </div>
              )}
            </section>

            <section className="br-card space-y-4 p-5 sm:p-6 lg:col-span-6">
              <div className="flex items-center justify-between gap-2">
                <div>
                  <h2 className="text-base font-bold text-[#172820]">
                    Pending Shelter Requests
                  </h2>
                  <p className="text-xs text-[#68766E]">
                    Open requests prioritized by urgency
                  </p>
                </div>
                <button
                  type="button"
                  onClick={() => selectSection("shelters")}
                  className="inline-flex items-center gap-1 text-xs font-semibold text-[#176B45] hover:text-[#073B2A]"
                >
                  Review &amp; Match <ArrowRight className="h-3.5 w-3.5" />
                </button>
              </div>

              {loadingRequests ? (
                <p className="text-xs text-[#68766E]">
                  Loading open shelter requests...
                </p>
              ) : openRequests.length === 0 ? (
                <p className="text-xs text-[#68766E]">
                  No pending shelter requests.
                </p>
              ) : (
                <div className="space-y-2.5">
                  {openRequests.slice(0, 4).map((r) => (
                    <div
                      key={`${r.shelter_id}#${r.request_id}`}
                      className="br-card-subtle flex flex-wrap items-center justify-between gap-2 p-3 text-xs"
                    >
                      <div>
                        <p className="font-semibold text-[#172820]">
                          {r.shelter_name}
                        </p>
                        <p className="text-[#68766E]">
                          {r.remaining_qty} remaining × {r.item_type} · {r.zone}
                        </p>
                      </div>
                      <div className="flex items-center gap-2">
                        <StatusBadge
                          label={r.urgency}
                          tone={
                            r.urgency === "CRITICAL"
                              ? "danger"
                              : r.urgency === "HIGH"
                                ? "warning"
                                : "info"
                          }
                        />
                        <button
                          type="button"
                          onClick={() => selectSection("shelters")}
                          className="text-xs font-semibold text-[#176B45] hover:underline"
                        >
                          Review →
                        </button>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </section>
          </div>

          {/* Recent Centre Activity */}
          <section className="br-card space-y-4 p-5 sm:p-6">
            <div className="flex items-center justify-between gap-2">
              <div>
                <h2 className="text-base font-bold text-[#172820]">
                  Recent Centre Activity
                </h2>
                <p className="text-xs text-[#68766E]">
                  Latest pledged and received donations for the selected centre.
                </p>
              </div>
              <button
                type="button"
                onClick={() => selectSection("intake")}
                className="inline-flex items-center gap-1 text-xs font-semibold text-[#176B45] hover:text-[#073B2A]"
              >
                Manage Intake <ArrowRight className="h-3.5 w-3.5" />
              </button>
            </div>

            {centreDonations.length === 0 ? (
              <p className="text-xs text-[#68766E]">
                No donation activity recorded yet for this centre.
              </p>
            ) : (
              <div className="space-y-2.5">
                {centreDonations.slice(0, 5).map((d) => (
                  <div
                    key={d.donation_id}
                    className="br-card-subtle flex flex-wrap items-center justify-between gap-2 p-3 text-xs"
                  >
                    <div>
                      <p className="font-semibold text-[#172820]">
                        {d.quantity} × {d.item_type} ({d.donor_email || d.donor_id})
                      </p>
                      <p className="font-mono text-[#68766E]">
                        {d.donation_id}
                      </p>
                    </div>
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
                  </div>
                ))}
              </div>
            )}
          </section>
        </>
      )}

      {/* INTAKE & INVENTORY */}
      {currentSection === "intake" && (
        <>
          <section className="br-card space-y-3 p-5 sm:p-6">
            <div className="flex items-center justify-between gap-2">
              <h3 className="text-sm font-bold text-[#172820]">
                Centre Inventory Overview
              </h3>
              <span className="text-xs text-[#68766E]">
                {receivedCount} physical intake(s) recorded
              </span>
            </div>
            {!managerCentreId ? (
              <p className="text-xs text-[#68766E]">
                Select an assigned centre above to view inventory and intake
                pledges.
              </p>
            ) : loadingInv ? (
              <p className="text-xs text-[#68766E]">
                Loading centre inventory...
              </p>
            ) : (
              <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
                {inventory.map((row) => (
                  <div key={row.item_type} className="br-card-subtle p-3">
                    <p className="font-mono text-xs font-semibold text-[#172820]">
                      {row.item_type}
                    </p>
                    <p className="mt-1 text-xl font-extrabold text-[#176B45]">
                      {row.available_qty}
                    </p>
                    <p className="text-[11px] text-[#68766E]">
                      available · reserved: {row.reserved_qty}
                      {row.in_transit_qty !== undefined
                        ? ` · in transit: ${row.in_transit_qty}`
                        : ""}
                      {row.delivered_qty !== undefined
                        ? ` · delivered: ${row.delivered_qty}`
                        : ""}
                    </p>
                  </div>
                ))}
              </div>
            )}
          </section>

          <section className="br-card space-y-3 p-5 sm:p-6">
            <div>
              <h3 className="text-sm font-bold text-[#172820]">
                Incoming Donation Queue
              </h3>
              <p className="text-xs text-[#68766E]">
                Pledged donations remain in <strong>PLEDGED</strong> state until
                physically verified and marked received into centre stock.
              </p>
            </div>
            {centreDonations.length === 0 ? (
              <p className="text-xs text-[#68766E]">
                No donations loaded for this centre.
              </p>
            ) : (
              <div className="space-y-2">
                {centreDonations.map((d) => (
                  <div
                    key={d.donation_id}
                    className="br-card-subtle flex flex-wrap items-center justify-between gap-2 p-3 text-xs"
                  >
                    <div>
                      <p className="font-semibold text-[#172820]">
                        {d.quantity} × {d.item_type} ({d.donor_email || d.donor_id})
                      </p>
                      <p className="font-mono text-[#68766E]">
                        {d.donation_id}
                      </p>
                    </div>
                    <div className="flex flex-wrap items-center gap-2">
                      <StatusBadge
                        label={
                          d.status === "PLEDGED"
                            ? "PLEDGED (Awaiting Physical Intake)"
                            : d.status === "RECEIVED"
                              ? "RECEIVED (In Inventory)"
                              : d.status
                        }
                        tone={
                          d.status === "RECEIVED"
                            ? "success"
                            : d.status === "PLEDGED"
                              ? "info"
                              : "warning"
                        }
                      />
                      {d.status === "PLEDGED" && (
                        <>
                          <button
                            type="button"
                            onClick={() => {
                              void onReceiveDonation(d.donation_id).then(() =>
                                loadInventory(managerCentreId)
                              );
                            }}
                            className="br-btn-accent px-3 py-1 text-xs"
                          >
                            Mark Physically Received
                          </button>
                          {isAdmin && onCancelDonation && (
                            <button
                              type="button"
                              onClick={() => void onCancelDonation(d.donation_id)}
                              className="rounded-lg border border-rose-200 bg-white px-2.5 py-1 text-xs font-medium text-rose-700 hover:bg-rose-50"
                            >
                              Cancel Pledge
                            </button>
                          )}
                        </>
                      )}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </section>
        </>
      )}

      {/* SHELTERS & MATCHING */}
      {currentSection === "shelters" && (
        <SheltersMatchingPanel
          canManage={true}
          onAllocationCreated={(runId) => {
            onAllocationCreated(runId);
            selectSection("allocations");
          }}
        />
      )}

      {/* ALLOCATIONS & TASKS */}
      {currentSection === "allocations" && (
        <AllocationsPanel isAdmin={isAdmin} latestRunId={latestRunId} />
      )}
    </div>
  );
}
