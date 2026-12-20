import { ArrowLeft, Bell, LogOut, Menu, X } from "lucide-react";
import { useState, type ReactNode } from "react";
import type { AuthUser } from "../../auth/AuthContext";
import { BrandLogo } from "../BrandLogo";
import { StatusBadge } from "../StatusBadge";

export type PortalId = "donor" | "centre" | "volunteer" | "admin";

export interface PortalNavOption {
  id: PortalId;
  label: string;
  shortLabel?: string;
  icon: ReactNode;
}

export interface PortalSubNavItem {
  id: string;
  label: string;
  shortLabel?: string;
  icon: ReactNode;
}

interface PortalShellProps {
  authConfigured: boolean;
  user: AuthUser | null;
  activePortal: PortalId;
  availablePortals: PortalNavOption[];
  onSelectPortal: (portal: PortalId) => void;
  subNavItems?: PortalSubNavItem[];
  activeSubNavId?: string;
  onSelectSubNav?: (id: string) => void;
  canGoBack?: boolean;
  onBack?: () => void;
  onLogout: () => Promise<void>;
  statusMessage: string | null;
  errorMessage: string | null;
  children: ReactNode;
}

export function PortalShell({
  authConfigured,
  user,
  activePortal,
  availablePortals,
  onSelectPortal,
  subNavItems,
  activeSubNavId,
  onSelectSubNav,
  canGoBack,
  onBack,
  onLogout,
  statusMessage,
  errorMessage,
  children,
}: PortalShellProps) {
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);

  // Unauthenticated view delegates directly to PublicLandingPage
  if (!user) {
    return <>{children}</>;
  }

  const avatarInitial = (user.email?.[0] ?? "U").toUpperCase();
  const hasAlert = Boolean(statusMessage || errorMessage);

  function handlePortalClick(portal: PortalId) {
    onSelectPortal(portal);
    setMobileMenuOpen(false);
  }

  function handleSubNavClick(id: string) {
    onSelectSubNav?.(id);
    setMobileMenuOpen(false);
  }

  const hasSubNav = Boolean(subNavItems && subNavItems.length > 0 && onSelectSubNav);

  const sidebarContent = (
    <div className="flex h-full flex-col justify-between bg-[#073B2A] px-4 py-6 text-white">
      <div className="space-y-6">
        <div className="px-2">
          <BrandLogo variant="light" subtitle={user.primaryRole} />
        </div>

        {hasSubNav && subNavItems ? (
          <div className="space-y-5">
            <nav aria-label="Portal section navigation" className="space-y-1">
              {subNavItems.map((item) => {
                const isActive = activeSubNavId === item.id;
                return (
                  <button
                    key={item.id}
                    type="button"
                    onClick={() => handleSubNavClick(item.id)}
                    className={`flex w-full items-center gap-3 rounded-xl px-3 py-2.5 text-left text-sm font-medium transition-colors ${
                      isActive
                        ? "bg-[#176B45] text-white shadow-sm ring-1 ring-white/15"
                        : "text-emerald-100/80 hover:bg-white/10 hover:text-white"
                    }`}
                  >
                    <span className="shrink-0">{item.icon}</span>
                    <span className="truncate">{item.label}</span>
                  </button>
                );
              })}
            </nav>

            {availablePortals.length > 1 && (
              <div className="space-y-1 border-t border-white/10 pt-4">
                <p className="px-3 pb-1 text-[10px] font-semibold uppercase tracking-wider text-[#9FE0C2]/70">
                  Switch Workspace
                </p>
                <nav aria-label="Portal navigation" className="space-y-1">
                  {availablePortals.map((p) => {
                    const isActive = activePortal === p.id;
                    return (
                      <button
                        key={p.id}
                        type="button"
                        onClick={() => handlePortalClick(p.id)}
                        className={`flex w-full items-center gap-3 rounded-xl px-3 py-2 text-left text-xs font-medium transition-colors ${
                          isActive
                            ? "bg-white/15 text-white"
                            : "text-emerald-100/75 hover:bg-white/10 hover:text-white"
                        }`}
                      >
                        <span className="shrink-0">{p.icon}</span>
                        <span className="truncate">{p.label}</span>
                      </button>
                    );
                  })}
                </nav>
              </div>
            )}
          </div>
        ) : (
          <div className="space-y-1">
            <p className="px-3 pb-1 text-[10px] font-semibold uppercase tracking-wider text-[#9FE0C2]/70">
              Workspaces
            </p>
            <nav aria-label="Portal navigation" className="space-y-1">
              {availablePortals.map((p) => {
                const isActive = activePortal === p.id;
                return (
                  <button
                    key={p.id}
                    type="button"
                    onClick={() => handlePortalClick(p.id)}
                    className={`flex w-full items-center gap-3 rounded-xl px-3 py-2.5 text-left text-sm font-medium transition-colors ${
                      isActive
                        ? "bg-[#176B45] text-white shadow-sm ring-1 ring-white/15"
                        : "text-emerald-100/80 hover:bg-white/10 hover:text-white"
                    }`}
                  >
                    <span className="shrink-0">{p.icon}</span>
                    <span className="truncate">{p.label}</span>
                  </button>
                );
              })}
            </nav>
          </div>
        )}

        {user.assignedCentres.length > 0 && (
          <div className="mx-1 rounded-xl border border-white/10 bg-white/5 p-3 text-xs">
            <p className="font-semibold text-[#DCEFE8]">Assigned Centres</p>
            <p className="mt-0.5 text-[11px] text-emerald-100/75">
              {user.assignedCentres.map((c) => c.centre_name).join(", ")}
            </p>
          </div>
        )}
      </div>

      <div className="border-t border-white/10 pt-4">
        <button
          type="button"
          onClick={() => void onLogout()}
          className="flex w-full items-center gap-3 rounded-xl px-3 py-2.5 text-sm font-medium text-emerald-100/85 transition-colors hover:bg-white/10 hover:text-white"
        >
          <LogOut className="h-4 w-4 shrink-0" />
          <span>Logout</span>
        </button>
      </div>
    </div>
  );

  return (
    <div className="min-h-screen bg-[#F8F7F2] text-[#172820]">
      {/* Desktop Fixed Left Sidebar */}
      <aside className="hidden md:fixed md:inset-y-0 md:left-0 md:z-30 md:flex md:w-64 md:flex-col">
        {sidebarContent}
      </aside>

      {/* Mobile Slide-Out Sidebar Drawer */}
      {mobileMenuOpen && (
        <div className="fixed inset-0 z-50 flex md:hidden">
          <div
            className="fixed inset-0 bg-[#172820]/50 backdrop-blur-xs"
            onClick={() => setMobileMenuOpen(false)}
          />
          <div className="relative z-10 flex w-72 max-w-[82vw] flex-col">
            <button
              type="button"
              aria-label="Close navigation menu"
              onClick={() => setMobileMenuOpen(false)}
              className="absolute right-3 top-5 rounded-lg p-1.5 text-emerald-100 hover:bg-white/10"
            >
              <X className="h-5 w-5" />
            </button>
            {sidebarContent}
          </div>
        </div>
      )}

      {/* Main Content Area */}
      <div className="flex min-h-screen flex-col md:pl-64">
        {/* Top Utility Bar */}
        <header className="sticky top-0 z-20 border-b border-[#E6E2D8] bg-white/95 backdrop-blur">
          <div className="mx-auto flex max-w-6xl items-center justify-between gap-3 px-4 py-3 sm:px-6">
            <div className="flex items-center gap-3">
              <button
                type="button"
                aria-label="Open navigation menu"
                onClick={() => setMobileMenuOpen(true)}
                className="inline-flex h-9 w-9 items-center justify-center rounded-xl border border-[#D5CFC2] bg-white text-[#172820] hover:bg-[#F2EFE8] md:hidden"
              >
                <Menu className="h-5 w-5" />
              </button>
              <div>
                <p className="text-sm font-bold text-[#172820]">Blanket Run</p>
                <p className="hidden text-[11px] text-[#68766E] sm:block">
                  Winter-Relief Logistics Platform · ap-southeast-2
                </p>
              </div>
            </div>

            <div className="flex items-center gap-2 sm:gap-3">
              <span className="hidden sm:inline-flex">
                <StatusBadge
                  label={authConfigured ? "Cognito Ready" : "Awaiting Config"}
                  tone={authConfigured ? "success" : "warning"}
                />
              </span>

              <div
                aria-label="Notifications"
                title={
                  errorMessage || statusMessage || "No active notifications"
                }
                className="relative flex h-9 w-9 items-center justify-center rounded-xl border border-[#E6E2D8] bg-[#F8F7F2] text-[#37473F]"
              >
                <Bell className="h-4 w-4" />
                {hasAlert && (
                  <span className="absolute right-2 top-2 h-2 w-2 rounded-full bg-[#176B45]" />
                )}
              </div>

              <div className="flex items-center gap-2 rounded-full border border-[#E6E2D8] bg-[#F8F7F2] py-1 pl-1 pr-2.5">
                <span className="flex h-7 w-7 items-center justify-center rounded-full bg-[#DCEFE8] text-xs font-bold text-[#073B2A]">
                  {avatarInitial}
                </span>
                <span className="hidden max-w-[180px] truncate font-mono text-xs text-[#37473F] sm:inline">
                  {user.email}
                </span>
              </div>

              <button
                type="button"
                onClick={() => void onLogout()}
                className="br-btn-secondary hidden px-3 py-1.5 text-xs sm:inline-flex"
              >
                <LogOut className="h-3.5 w-3.5" /> Sign Out
              </button>
            </div>
          </div>
        </header>

        {/* Main Workspace Container */}
        <main className="mx-auto w-full max-w-6xl flex-1 px-4 py-6 pb-24 sm:px-6 md:pb-10">
          {canGoBack && onBack && (
            <div className="mb-4">
              <button
                type="button"
                onClick={onBack}
                className="inline-flex items-center gap-1.5 rounded-xl border border-[#D5CFC2] bg-white px-3 py-1.5 text-xs font-semibold text-[#073B2A] shadow-2xs transition-colors hover:border-[#176B45]/40 hover:bg-[#DCEFE8]/50"
              >
                <ArrowLeft className="h-3.5 w-3.5" /> Back
              </button>
            </div>
          )}
          {statusMessage && (
            <div className="br-alert-success mb-4">{statusMessage}</div>
          )}
          {errorMessage && (
            <div className="br-alert-error mb-4">{errorMessage}</div>
          )}

          {children}
        </main>
      </div>

      {/* Responsive Mobile Bottom Navigation */}
      {hasSubNav && subNavItems ? (
        <nav
          aria-label="Mobile section navigation"
          className="fixed inset-x-0 bottom-0 z-30 flex items-center justify-around border-t border-[#E6E2D8] bg-white/95 px-2 py-2 backdrop-blur md:hidden"
        >
          {subNavItems.slice(0, 5).map((item) => {
            const isActive = activeSubNavId === item.id;
            return (
              <button
                key={item.id}
                type="button"
                onClick={() => handleSubNavClick(item.id)}
                className={`flex min-w-0 flex-1 flex-col items-center gap-1 rounded-xl px-1.5 py-1.5 text-[10px] font-medium transition-colors ${
                  isActive
                    ? "bg-[#DCEFE8] font-semibold text-[#073B2A]"
                    : "text-[#68766E] hover:text-[#172820]"
                }`}
              >
                {item.icon}
                <span className="truncate">{item.shortLabel ?? item.label}</span>
              </button>
            );
          })}
        </nav>
      ) : (
        availablePortals.length > 1 && (
          <nav
            aria-label="Mobile portal navigation"
            className="fixed inset-x-0 bottom-0 z-30 flex items-center justify-around border-t border-[#E6E2D8] bg-white/95 px-2 py-2 backdrop-blur md:hidden"
          >
            {availablePortals.map((p) => {
              const isActive = activePortal === p.id;
              return (
                <button
                  key={p.id}
                  type="button"
                  onClick={() => handlePortalClick(p.id)}
                  className={`flex min-w-0 flex-1 flex-col items-center gap-1 rounded-xl px-2 py-1.5 text-[11px] font-medium transition-colors ${
                    isActive
                      ? "bg-[#DCEFE8] font-semibold text-[#073B2A]"
                      : "text-[#68766E] hover:text-[#172820]"
                  }`}
                >
                  {p.icon}
                  <span className="truncate">{p.shortLabel ?? p.label}</span>
                </button>
              );
            })}
          </nav>
        )
      )}
    </div>
  );
}
