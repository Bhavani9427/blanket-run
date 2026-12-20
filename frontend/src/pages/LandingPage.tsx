import {
  Building2,
  ClipboardList,
  FileSearch,
  FileText,
  HeartHandshake,
  Home,
  PackageCheck,
  PackageOpen,
  PackagePlus,
  ShieldCheck,
  Truck,
} from "lucide-react";
import { useCallback, useEffect, useMemo, useState } from "react";
import {
  adminListCentres,
  cancelDonation,
  createCentre,
  createDonation,
  createShelterRequest,
  getCentre,
  listCentreDonations,
  listCentres,
  listMyDonations,
  listMyShelterRequests,
  receiveDonation,
  updateCentre,
  updateShelterRequest,
} from "../api/client";
import { useAuth } from "../auth/AuthContext";
import { PublicLandingPage } from "../components/PublicLandingPage";
import {
  AdminDashboard,
  type AdminSectionId,
} from "../components/portals/AdminDashboard";
import {
  CentreDashboard,
  type CentreSectionId,
} from "../components/portals/CentreDashboard";
import {
  DonorRequesterPortal,
  type DonorSectionId,
} from "../components/portals/DonorRequesterPortal";
import {
  PortalShell,
  type PortalId,
  type PortalNavOption,
  type PortalSubNavItem,
} from "../components/portals/PortalShell";
import { VolunteerPortal } from "../components/portals/VolunteerPortal";
import type { VolunteerSectionId } from "../components/VolunteerTasksPanel";
import type {
  AdminCentreSummary,
  BlanketType,
  CentreInventoryRow,
  CentreSummary,
  CreateShelterRequestPayload,
  DonationItem,
  ShelterRequestItem,
  UpdateShelterRequestPayload,
} from "../types/domain";

export function LandingPage() {
  const { authConfigured, user, isLoading, logout } = useAuth();
  const [selectedPortal, setSelectedPortal] = useState<PortalId | null>(null);
  const [donorSection, setDonorSection] = useState<DonorSectionId>("home");
  const [centreSection, setCentreSection] = useState<CentreSectionId>("home");
  const [volunteerSection, setVolunteerSection] =
    useState<VolunteerSectionId>("home");
  const [adminSection, setAdminSection] = useState<AdminSectionId>("overview");
  const [sectionHistory, setSectionHistory] = useState<
    Record<PortalId, string[]>
  >({
    donor: [],
    centre: [],
    volunteer: [],
    admin: [],
  });
  const [centres, setCentres] = useState<CentreSummary[]>([]);
  const [adminCentres, setAdminCentres] = useState<AdminCentreSummary[]>([]);
  const [selectedCentreId, setSelectedCentreId] = useState<string>("");
  const [selectedInventory, setSelectedInventory] = useState<CentreInventoryRow[]>([]);
  const [myDonations, setMyDonations] = useState<DonationItem[]>([]);
  const [myRequests, setMyRequests] = useState<ShelterRequestItem[]>([]);
  const [centreDonations, setCentreDonations] = useState<DonationItem[]>([]);
  const [statusMessage, setStatusMessage] = useState<string | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [managerCentreId, setManagerCentreId] = useState("");
  const [latestRunId, setLatestRunId] = useState("");

  const isAdmin = Boolean(user?.groups.includes("Admin"));
  const isCentreManager = Boolean(user?.groups.includes("CentreManager"));
  const isDonor = Boolean(user?.groups.includes("Donor"));
  const isRequester = Boolean(user?.groups.includes("Requester"));
  const isVolunteer = Boolean(user?.groups.includes("Volunteer"));

  const availablePortals = useMemo<PortalNavOption[]>(() => {
    const showDonorPortal =
      isAdmin ||
      isDonor ||
      isRequester ||
      (!isVolunteer && !isCentreManager);
    const isOnlyRequester = isRequester && !isDonor && !isAdmin;
    const isOnlyDonor = isDonor && !isRequester && !isAdmin;
    const portals: PortalNavOption[] = [];
    if (showDonorPortal) {
      portals.push({
        id: "donor",
        label: isOnlyRequester
          ? "Requester Portal"
          : isOnlyDonor
            ? "Donor Portal"
            : "Donor & Requester Portal",
        shortLabel: isOnlyRequester
          ? "Requester"
          : isOnlyDonor
            ? "Donor"
            : "Donor/Req",
        icon: <HeartHandshake className="h-4 w-4" />,
      });
    }
    if (isCentreManager || isAdmin) {
      portals.push({
        id: "centre",
        label: "Centre Dashboard",
        shortLabel: "Centre",
        icon: <PackageCheck className="h-4 w-4" />,
      });
    }
    if (isVolunteer || isAdmin) {
      portals.push({
        id: "volunteer",
        label: "Volunteer Portal",
        shortLabel: "Volunteer",
        icon: <Truck className="h-4 w-4" />,
      });
    }
    if (isAdmin) {
      portals.push({
        id: "admin",
        label: "Admin Dashboard",
        shortLabel: "Admin",
        icon: <ShieldCheck className="h-4 w-4" />,
      });
    }
    return portals;
  }, [isAdmin, isCentreManager, isDonor, isRequester, isVolunteer]);

  const defaultPortal: PortalId = useMemo(() => {
    if (isAdmin) return "admin";
    if (isCentreManager) return "centre";
    if (isVolunteer) return "volunteer";
    return "donor";
  }, [isAdmin, isCentreManager, isVolunteer]);

  const activePortal: PortalId = useMemo(() => {
    if (
      selectedPortal &&
      availablePortals.some((p) => p.id === selectedPortal)
    ) {
      return selectedPortal;
    }
    return defaultPortal;
  }, [selectedPortal, availablePortals, defaultPortal]);

  useEffect(() => {
    if (!user) {
      setSelectedPortal(null);
      setDonorSection("home");
      setCentreSection("home");
      setVolunteerSection("home");
      setAdminSection("overview");
      setSectionHistory({ donor: [], centre: [], volunteer: [], admin: [] });
    }
  }, [user]);

  const loadPublicCentres = useCallback(async (zone?: string) => {
    setErrorMessage(null);
    try {
      setCentres(await listCentres(zone));
    } catch (err) {
      setErrorMessage(
        err instanceof Error ? err.message : "Failed to load collection centres."
      );
    }
  }, []);

  useEffect(() => {
    void loadPublicCentres();
  }, [loadPublicCentres]);

  useEffect(() => {
    if (user?.assignedCentres.length && !managerCentreId) {
      setManagerCentreId(user.assignedCentres[0].centre_id);
    }
  }, [user, managerCentreId]);

  const loadCentreDetail = useCallback(async (centreId: string) => {
    setSelectedCentreId(centreId);
    setErrorMessage(null);
    try {
      const detail = await getCentre(centreId);
      setSelectedInventory(detail.inventory);
    } catch (err) {
      setErrorMessage(
        err instanceof Error ? err.message : "Failed to fetch centre inventory."
      );
    }
  }, []);

  const loadMyDonations = useCallback(async () => {
    if (!user) return;
    setErrorMessage(null);
    try {
      setMyDonations(await listMyDonations());
    } catch (err) {
      setErrorMessage(
        err instanceof Error ? err.message : "Failed to load donations."
      );
    }
  }, [user]);

  const loadMyRequests = useCallback(async () => {
    if (!user) return;
    setErrorMessage(null);
    try {
      setMyRequests(await listMyShelterRequests());
    } catch (err) {
      setErrorMessage(
        err instanceof Error ? err.message : "Failed to load your requests."
      );
    }
  }, [user]);

  const loadCentreDonations = useCallback(async (centreId: string) => {
    if (!centreId) return;
    setErrorMessage(null);
    try {
      setCentreDonations(await listCentreDonations(centreId));
    } catch (err) {
      setErrorMessage(
        err instanceof Error ? err.message : "Failed to load centre donations."
      );
    }
  }, []);

  const loadAdminCentres = useCallback(async () => {
    if (!isAdmin) return;
    setErrorMessage(null);
    try {
      setAdminCentres(await adminListCentres());
    } catch (err) {
      setErrorMessage(
        err instanceof Error ? err.message : "Failed to load admin centres."
      );
    }
  }, [isAdmin]);

  useEffect(() => {
    if (activePortal === "donor") {
      if (isDonor || isAdmin) {
        void loadMyDonations();
      }
      if (isRequester || isAdmin) {
        void loadMyRequests();
      }
    } else if (
      activePortal === "centre" &&
      (isCentreManager || isAdmin) &&
      managerCentreId
    ) {
      void loadCentreDonations(managerCentreId);
    } else if (activePortal === "admin" && isAdmin) {
      void loadAdminCentres();
    }
  }, [
    activePortal,
    isAdmin,
    isCentreManager,
    isDonor,
    isRequester,
    managerCentreId,
    loadMyDonations,
    loadMyRequests,
    loadCentreDonations,
    loadAdminCentres,
  ]);

  async function handleCreatePledge(payload: {
    centre_id: string;
    item_type: BlanketType;
    quantity: number;
    notes?: string;
  }): Promise<boolean> {
    setStatusMessage(null);
    setErrorMessage(null);
    try {
      const created = await createDonation(payload);
      setStatusMessage(
        `Pledged ${created.quantity} ${created.item_type} (${created.donation_id}).`
      );
      await loadMyDonations();
      return true;
    } catch (err) {
      setErrorMessage(
        err instanceof Error ? err.message : "Failed to pledge donation."
      );
      return false;
    }
  }

  async function handleCancelDonation(donationId: string) {
    setStatusMessage(null);
    setErrorMessage(null);
    try {
      await cancelDonation(donationId, "Cancelled");
      setStatusMessage(`Donation ${donationId} cancelled.`);
      await loadMyDonations();
      if (managerCentreId) {
        await loadCentreDonations(managerCentreId);
      }
    } catch (err) {
      setErrorMessage(
        err instanceof Error ? err.message : "Failed to cancel donation."
      );
    }
  }

  async function handleReceiveDonation(donationId: string) {
    setStatusMessage(null);
    setErrorMessage(null);
    try {
      await receiveDonation(donationId, "Verified at centre intake");
      setStatusMessage(`Donation ${donationId} physically received into inventory.`);
      if (managerCentreId) {
        await loadCentreDonations(managerCentreId);
      }
      await loadPublicCentres();
    } catch (err) {
      setErrorMessage(
        err instanceof Error ? err.message : "Failed to receive donation."
      );
    }
  }

  async function handleCreateRequesterRequest(
    payload: CreateShelterRequestPayload
  ): Promise<boolean> {
    setStatusMessage(null);
    setErrorMessage(null);
    try {
      const created = await createShelterRequest(payload);
      setStatusMessage(
        `Submitted request ${created.request_id} for ${created.requested_qty} × ${created.item_type}.`
      );
      await loadMyRequests();
      return true;
    } catch (err) {
      setErrorMessage(
        err instanceof Error ? err.message : "Failed to submit blanket request."
      );
      return false;
    }
  }

  async function handleUpdateRequesterRequest(
    shelterId: string,
    requestId: string,
    payload: UpdateShelterRequestPayload
  ): Promise<boolean> {
    setStatusMessage(null);
    setErrorMessage(null);
    try {
      const updated = await updateShelterRequest(shelterId, requestId, payload);
      setStatusMessage(
        `Updated request ${updated.request_id} (${updated.requested_qty} × ${updated.item_type}, ${updated.urgency}).`
      );
      await loadMyRequests();
      return true;
    } catch (err) {
      setErrorMessage(
        err instanceof Error ? err.message : "Failed to update request."
      );
      return false;
    }
  }

  async function handleCreateCentre(payload: {
    centre_name: string;
    zone: string;
    address: string;
    lat: number;
    lng: number;
    assigned_manager_ids: string[];
  }): Promise<boolean> {
    setStatusMessage(null);
    setErrorMessage(null);
    try {
      const res = await createCentre(payload);
      setStatusMessage(`Created centre ${res.centre.centre_id}.`);
      await Promise.all([loadAdminCentres(), loadPublicCentres()]);
      return true;
    } catch (err) {
      setErrorMessage(
        err instanceof Error ? err.message : "Failed to create centre."
      );
      return false;
    }
  }

  async function handleToggleCentreStatus(centre: AdminCentreSummary) {
    setStatusMessage(null);
    setErrorMessage(null);
    const nextStatus = centre.status === "ACTIVE" ? "INACTIVE" : "ACTIVE";
    try {
      await updateCentre(centre.centre_id, { status: nextStatus });
      setStatusMessage(`Centre ${centre.centre_id} marked ${nextStatus}.`);
      await Promise.all([loadAdminCentres(), loadPublicCentres()]);
    } catch (err) {
      setErrorMessage(
        err instanceof Error ? err.message : "Failed to update centre."
      );
    }
  }

  async function handleSaveCentreEdit(
    centre: AdminCentreSummary,
    payload: { lat: number; lng: number; assigned_manager_ids: string[] }
  ): Promise<boolean> {
    setStatusMessage(null);
    setErrorMessage(null);
    try {
      await updateCentre(centre.centre_id, payload);
      setStatusMessage(
        `Updated coordinates and managers for ${centre.centre_name} (${centre.centre_id}).`
      );
      await Promise.all([loadAdminCentres(), loadPublicCentres()]);
      return true;
    } catch (err) {
      setErrorMessage(
        err instanceof Error ? err.message : "Failed to update centre."
      );
      return false;
    }
  }

  const donorSubNavItems = useMemo<PortalSubNavItem[]>(() => {
    if (isRequester && !isDonor && !isAdmin) {
      return [
        {
          id: "home",
          label: "Home",
          shortLabel: "Home",
          icon: <Home className="h-4 w-4" />,
        },
        {
          id: "request",
          label: "Request Blankets",
          shortLabel: "Request",
          icon: <HeartHandshake className="h-4 w-4" />,
        },
        {
          id: "my_requests",
          label: "My Requests",
          shortLabel: "Requests",
          icon: <FileText className="h-4 w-4" />,
        },
        {
          id: "request_history",
          label: "Request History",
          shortLabel: "History",
          icon: <ClipboardList className="h-4 w-4" />,
        },
        {
          id: "track_delivery",
          label: "Track Delivery",
          shortLabel: "Track",
          icon: <Truck className="h-4 w-4" />,
        },
      ];
    }

    if (!isRequester && !isAdmin) {
      return [
        {
          id: "home",
          label: "Home",
          shortLabel: "Home",
          icon: <Home className="h-4 w-4" />,
        },
        {
          id: "donate",
          label: "Donate Blankets",
          shortLabel: "Donate",
          icon: <PackagePlus className="h-4 w-4" />,
        },
        {
          id: "my_donations",
          label: "My Donations",
          shortLabel: "Donations",
          icon: <ClipboardList className="h-4 w-4" />,
        },
        {
          id: "centres",
          label: "Collection Centres",
          shortLabel: "Centres",
          icon: <Building2 className="h-4 w-4" />,
        },
      ];
    }

    return [
      {
        id: "home",
        label: "Home",
        shortLabel: "Home",
        icon: <Home className="h-4 w-4" />,
      },
      {
        id: "donate",
        label: "Donate Blankets",
        shortLabel: "Donate",
        icon: <PackagePlus className="h-4 w-4" />,
      },
      {
        id: "my_donations",
        label: "My Donations",
        shortLabel: "Donations",
        icon: <ClipboardList className="h-4 w-4" />,
      },
      {
        id: "centres",
        label: "Collection Centres",
        shortLabel: "Centres",
        icon: <Building2 className="h-4 w-4" />,
      },
      {
        id: "request",
        label: "Request Blankets",
        shortLabel: "Request",
        icon: <HeartHandshake className="h-4 w-4" />,
      },
      {
        id: "my_requests",
        label: "My Requests",
        shortLabel: "Requests",
        icon: <FileText className="h-4 w-4" />,
      },
      {
        id: "request_history",
        label: "Request History",
        shortLabel: "History",
        icon: <ClipboardList className="h-4 w-4" />,
      },
      {
        id: "track_delivery",
        label: "Track Delivery",
        shortLabel: "Track",
        icon: <Truck className="h-4 w-4" />,
      },
    ];
  }, [isRequester, isDonor, isAdmin]);

  const volunteerSubNavItems = useMemo<PortalSubNavItem[]>(
    () => [
      {
        id: "home",
        label: "Home",
        shortLabel: "Home",
        icon: <Home className="h-4 w-4" />,
      },
      {
        id: "available",
        label: "Available Tasks",
        shortLabel: "Available",
        icon: <PackageOpen className="h-4 w-4" />,
      },
      {
        id: "assigned",
        label: "My Assigned Tasks",
        shortLabel: "My Tasks",
        icon: <Truck className="h-4 w-4" />,
      },
    ],
    []
  );

  const centreSubNavItems = useMemo<PortalSubNavItem[]>(
    () => [
      {
        id: "home",
        label: "Home",
        shortLabel: "Home",
        icon: <Home className="h-4 w-4" />,
      },
      {
        id: "intake",
        label: "Intake & Inventory",
        shortLabel: "Intake",
        icon: <PackageCheck className="h-4 w-4" />,
      },
      {
        id: "shelters",
        label: "Shelters & Matching",
        shortLabel: "Matching",
        icon: <HeartHandshake className="h-4 w-4" />,
      },
      {
        id: "allocations",
        label: "Allocations & Tasks",
        shortLabel: "Allocations",
        icon: <ClipboardList className="h-4 w-4" />,
      },
    ],
    []
  );

  const adminSubNavItems = useMemo<PortalSubNavItem[]>(
    () => [
      {
        id: "overview",
        label: "Home",
        shortLabel: "Home",
        icon: <Home className="h-4 w-4" />,
      },
      {
        id: "centres",
        label: "Centre Management",
        shortLabel: "Centres",
        icon: <Building2 className="h-4 w-4" />,
      },
      {
        id: "logistics",
        label: "Shelters & Allocations",
        shortLabel: "Logistics",
        icon: <ClipboardList className="h-4 w-4" />,
      },
      {
        id: "audit",
        label: "Admin Audit Trail",
        shortLabel: "Audit",
        icon: <FileSearch className="h-4 w-4" />,
      },
    ],
    []
  );

  const activeSubNavItems =
    activePortal === "donor"
      ? donorSubNavItems
      : activePortal === "centre"
        ? centreSubNavItems
        : activePortal === "volunteer"
          ? volunteerSubNavItems
          : activePortal === "admin"
            ? adminSubNavItems
            : undefined;

  const activeSubNavId =
    activePortal === "donor"
      ? donorSection
      : activePortal === "centre"
        ? centreSection
        : activePortal === "volunteer"
          ? volunteerSection
          : activePortal === "admin"
            ? adminSection
            : undefined;

  const navigateSection = useCallback(
    (portal: PortalId, next: string) => {
      const current =
        portal === "donor"
          ? donorSection
          : portal === "centre"
            ? centreSection
            : portal === "volunteer"
              ? volunteerSection
              : adminSection;
      if (current === next) return;
      setSectionHistory((prev) => ({
        ...prev,
        [portal]: [...prev[portal], current],
      }));
      if (portal === "donor") setDonorSection(next as DonorSectionId);
      else if (portal === "centre") setCentreSection(next as CentreSectionId);
      else if (portal === "volunteer")
        setVolunteerSection(next as VolunteerSectionId);
      else setAdminSection(next as AdminSectionId);
    },
    [donorSection, centreSection, volunteerSection, adminSection]
  );

  const portalHomeId = activePortal === "admin" ? "overview" : "home";
  const canGoBack = Boolean(activeSubNavId && activeSubNavId !== portalHomeId);

  const handlePortalBack = useCallback(() => {
    const stack = sectionHistory[activePortal];
    const previous = stack.length > 0 ? stack[stack.length - 1] : portalHomeId;
    setSectionHistory((prev) => ({
      ...prev,
      [activePortal]: stack.length > 0 ? stack.slice(0, -1) : [],
    }));
    if (activePortal === "donor") setDonorSection(previous as DonorSectionId);
    else if (activePortal === "centre")
      setCentreSection(previous as CentreSectionId);
    else if (activePortal === "volunteer")
      setVolunteerSection(previous as VolunteerSectionId);
    else setAdminSection(previous as AdminSectionId);
  }, [activePortal, portalHomeId, sectionHistory]);

  const handleSelectSubNav =
    activePortal === "donor"
      ? (id: string) => navigateSection("donor", id)
      : activePortal === "centre"
        ? (id: string) => navigateSection("centre", id)
        : activePortal === "volunteer"
          ? (id: string) => navigateSection("volunteer", id)
          : activePortal === "admin"
            ? (id: string) => navigateSection("admin", id)
            : undefined;

  return (
    <PortalShell
      authConfigured={authConfigured}
      user={user}
      activePortal={activePortal}
      availablePortals={availablePortals}
      onSelectPortal={(portal) => {
        setStatusMessage(null);
        setErrorMessage(null);
        setSelectedPortal(portal);
      }}
      subNavItems={activeSubNavItems}
      activeSubNavId={activeSubNavId}
      onSelectSubNav={handleSelectSubNav}
      canGoBack={canGoBack}
      onBack={handlePortalBack}
      onLogout={logout}
      statusMessage={statusMessage}
      errorMessage={errorMessage}
    >
      {!user ? (
        <PublicLandingPage
          authConfigured={authConfigured}
          isLoadingAuth={isLoading}
          centres={centres}
          errorMessage={errorMessage}
        />
      ) : (
        <>
          {activePortal === "donor" && (
        <DonorRequesterPortal
          user={user}
          isLoadingAuth={isLoading}
          isDonor={isDonor}
          isRequester={isRequester}
          isAdmin={isAdmin}
          isCentreManager={isCentreManager}
          isVolunteer={isVolunteer}
          activeSection={donorSection}
          onSelectSection={(sec) => navigateSection("donor", sec)}
          centres={centres}
          selectedCentreId={selectedCentreId}
          selectedInventory={selectedInventory}
          myDonations={myDonations}
          myRequests={myRequests}
          onRefreshDonations={loadMyDonations}
          onRefreshMyRequests={loadMyRequests}
          onFilterCentres={loadPublicCentres}
          onSelectCentreDetail={loadCentreDetail}
          onCreatePledge={handleCreatePledge}
          onCancelDonation={handleCancelDonation}
          onCreateRequesterRequest={handleCreateRequesterRequest}
          onUpdateRequesterRequest={handleUpdateRequesterRequest}
          onAllocationCreated={(runId) => {
            setLatestRunId(runId);
            if (isCentreManager) {
              setSelectedPortal("centre");
            } else if (isAdmin) {
              setSelectedPortal("admin");
            }
          }}
        />
      )}

      {activePortal === "centre" && (isCentreManager || isAdmin) && (
        <CentreDashboard
          user={user}
          isAdmin={isAdmin}
          activeSection={centreSection}
          onSelectSection={(sec) => navigateSection("centre", sec)}
          availableCentres={isAdmin ? centres : user?.assignedCentres ?? []}
          managerCentreId={managerCentreId}
          onSelectCentreId={setManagerCentreId}
          centreDonations={centreDonations}
          onLoadCentreDonations={loadCentreDonations}
          onReceiveDonation={handleReceiveDonation}
          onCancelDonation={isAdmin ? handleCancelDonation : undefined}
          latestRunId={latestRunId}
          onAllocationCreated={setLatestRunId}
        />
      )}

      {activePortal === "volunteer" && (isVolunteer || isAdmin) && (
        <VolunteerPortal
          user={user}
          activeSection={volunteerSection}
          onSelectSection={(sec) => navigateSection("volunteer", sec)}
        />
      )}

      {activePortal === "admin" && isAdmin && (
        <AdminDashboard
          user={user}
          activeSection={adminSection}
          onSelectSection={(sec) => navigateSection("admin", sec)}
          adminCentres={adminCentres}
          latestRunId={latestRunId}
          onAllocationCreated={setLatestRunId}
          onCreateCentre={handleCreateCentre}
          onToggleCentreStatus={handleToggleCentreStatus}
          onSaveCentreEdit={handleSaveCentreEdit}
        />
      )}
        </>
      )}
    </PortalShell>
  );
}
