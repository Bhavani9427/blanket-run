import {
  ArrowRight,
  HeartHandshake,
  Home,
  MapPin,
  Menu,
  PackageCheck,
  Truck,
  Users,
  X,
} from "lucide-react";
import { useState } from "react";
import { useAuth } from "../auth/AuthContext";
import type { CentreSummary } from "../types/domain";
import { AuthPanel } from "./AuthPanel";
import { BrandLogo } from "./BrandLogo";

interface PublicLandingPageProps {
  authConfigured: boolean;
  isLoadingAuth: boolean;
  centres: CentreSummary[];
  errorMessage: string | null;
}

export function PublicLandingPage({
  authConfigured,
  isLoadingAuth,
  centres,
  errorMessage,
}: PublicLandingPageProps) {
  const { challenge } = useAuth();
  const [mobileNavOpen, setMobileNavOpen] = useState(false);
  const [authModalOpen, setAuthModalOpen] = useState(false);
  const [authInitialMode, setAuthInitialMode] = useState<"signin" | "signup">(
    "signin"
  );
  const [authNotice, setAuthNotice] = useState<string | null>(null);

  const uniqueZonesCount = new Set(
    centres.map((c) => c.zone.trim().toUpperCase()).filter(Boolean)
  ).size;

  const isModalVisible = authModalOpen || challenge.type !== "NONE";

  function openAuthModal(mode: "signin" | "signup", notice?: string) {
    setAuthInitialMode(mode);
    setAuthNotice(notice ?? null);
    setAuthModalOpen(true);
    setMobileNavOpen(false);
  }

  return (
    <div className="min-h-screen bg-[#F8F7F2] text-[#172820]">
      {/* Header */}
      <header className="sticky top-0 z-30 border-b border-[#E6E2D8] bg-[#F8F7F2]/95 backdrop-blur">
        <div className="mx-auto flex max-w-7xl items-center justify-between gap-6 px-4 py-4 sm:px-8 sm:py-5">
          <a href="#hero" className="shrink-0">
            <BrandLogo variant="dark" />
          </a>

          <nav
            aria-label="Primary navigation"
            className="hidden items-center gap-8 text-sm font-semibold text-[#37473F] md:flex"
          >
            <a href="#hero" className="transition-colors hover:text-[#073B2A]">
              Home
            </a>
            <a
              href="#how-it-works"
              className="transition-colors hover:text-[#073B2A]"
            >
              How It Works
            </a>
            <a href="#impact" className="transition-colors hover:text-[#073B2A]">
              Our Impact
            </a>
            <button
              type="button"
              onClick={() =>
                openAuthModal(
                  "signup",
                  "Create a Donor or Requester account to get involved with Blanket Run."
                )
              }
              className="transition-colors hover:text-[#073B2A]"
            >
              Get Involved
            </button>
          </nav>

          <div className="hidden items-center gap-3 md:flex">
            <button
              type="button"
              onClick={() => openAuthModal("signin")}
              className="br-btn-secondary px-5 py-2.5 text-sm"
            >
              Sign In
            </button>
            <button
              type="button"
              onClick={() =>
                openAuthModal(
                  "signup",
                  "Create a Donor account or switch to Sign In if you already have credentials."
                )
              }
              className="br-btn-primary px-5 py-2.5 text-sm"
            >
              Get Started
            </button>
          </div>

          {/* Mobile Menu Toggle */}
          <button
            type="button"
            aria-label={mobileNavOpen ? "Close menu" : "Open menu"}
            onClick={() => setMobileNavOpen((prev) => !prev)}
            className="inline-flex h-10 w-10 items-center justify-center rounded-xl border border-[#D5CFC2] bg-white text-[#172820] md:hidden"
          >
            {mobileNavOpen ? (
              <X className="h-5 w-5" />
            ) : (
              <Menu className="h-5 w-5" />
            )}
          </button>
        </div>

        {/* Mobile Navigation Drawer */}
        {mobileNavOpen && (
          <div className="border-t border-[#E6E2D8] bg-white px-4 py-4 md:hidden">
            <nav
              aria-label="Mobile navigation"
              className="flex flex-col space-y-2 text-sm font-medium text-[#37473F]"
            >
              <a
                href="#hero"
                onClick={() => setMobileNavOpen(false)}
                className="rounded-lg px-3 py-2 hover:bg-[#F8F7F2]"
              >
                Home
              </a>
              <a
                href="#how-it-works"
                onClick={() => setMobileNavOpen(false)}
                className="rounded-lg px-3 py-2 hover:bg-[#F8F7F2]"
              >
                How It Works
              </a>
              <a
                href="#impact"
                onClick={() => setMobileNavOpen(false)}
                className="rounded-lg px-3 py-2 hover:bg-[#F8F7F2]"
              >
                Our Impact
              </a>
              <button
                type="button"
                onClick={() =>
                  openAuthModal(
                    "signup",
                    "Create a Donor or Requester account to get involved with Blanket Run."
                  )
                }
                className="rounded-lg px-3 py-2 text-left hover:bg-[#F8F7F2]"
              >
                Get Involved
              </button>
            </nav>
            <div className="mt-4 grid grid-cols-2 gap-2.5 border-t border-[#E6E2D8] pt-4">
              <button
                type="button"
                onClick={() => openAuthModal("signin")}
                className="br-btn-secondary w-full py-2.5 text-sm"
              >
                Sign In
              </button>
              <button
                type="button"
                onClick={() =>
                  openAuthModal(
                    "signup",
                    "Create a Donor account or sign in to continue."
                  )
                }
                className="br-btn-primary w-full py-2.5 text-sm"
              >
                Get Started
              </button>
            </div>
          </div>
        )}
      </header>

      <main className="mx-auto max-w-7xl space-y-16 px-4 pb-20 pt-6 sm:px-8 sm:pt-10">
        {errorMessage && <div className="br-alert-error">{errorMessage}</div>}

        {/* Hero + Integrated Impact Strip */}
        <section
          id="hero"
          className="overflow-hidden rounded-3xl border border-[#E6E2D8] bg-white shadow-[0_8px_32px_rgba(23,40,32,0.06)]"
        >
          <div className="grid items-center gap-8 bg-gradient-to-br from-[#FBF9F4] via-[#F8F7F2] to-[#F1ECE2] p-6 sm:p-12 lg:grid-cols-12 lg:gap-12 lg:px-14 lg:py-16">
            {/* Left Copy & CTAs */}
            <div className="space-y-6 lg:col-span-5">
              <h1 className="text-4xl font-extrabold tracking-tight text-[#172820] sm:text-5xl lg:text-[3.5rem] lg:leading-[1.06]">
                Wrap Warmth,
                <br />
                Spread Hope
              </h1>

              <p className="max-w-lg text-base leading-relaxed text-[#68766E] sm:text-lg">
                A community-driven platform connecting donors, shelters, and
                volunteers to get blankets to those who need them most.
              </p>

              <div className="flex flex-wrap items-center gap-3.5 pt-2">
                <button
                  type="button"
                  onClick={() =>
                    openAuthModal(
                      "signup",
                      "Sign in or register as a Donor to pledge winter blankets to an active centre."
                    )
                  }
                  className="br-btn-primary px-7 py-3.5 text-sm"
                >
                  Donate Now <ArrowRight className="h-4 w-4" />
                </button>
                <button
                  type="button"
                  onClick={() =>
                    openAuthModal(
                      "signin",
                      "Sign in with your Centre Manager or Admin account to submit and coordinate shelter requests."
                    )
                  }
                  className="br-btn-secondary border-[#172820]/25 px-7 py-3.5 text-sm font-semibold"
                >
                  Request Support
                </button>
              </div>
            </div>

            {/* Right Humanitarian Photograph */}
            <div className="lg:col-span-7">
              <div className="relative overflow-hidden rounded-2xl border border-[#E6E2D8] bg-[#EDE8DD] shadow-md">
                <img
                  src="/hero-humanitarian.jpg"
                  alt="A Blanket Run volunteer gently wrapping a warm woven winter blanket around an elderly community member"
                  className="aspect-[16/10] w-full object-cover object-center lg:min-h-[380px]"
                />
              </div>
            </div>
          </div>

          {/* Integrated Impact Statistics Strip */}
          <div
            id="impact"
            aria-label="Impact statistics"
            className="grid grid-cols-2 divide-y divide-[#E6E2D8] border-t border-[#E6E2D8] bg-white sm:grid-cols-4 sm:divide-x sm:divide-y-0"
          >
            <div className="flex flex-col items-center px-5 py-6 text-center">
              <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-[#DCEFE8] text-[#176B45]">
                <PackageCheck className="h-5 w-5" />
              </div>
              <p className="mt-2.5 text-lg font-extrabold text-[#172820] sm:text-xl">
                Live in Portal
              </p>
              <p className="mt-0.5 text-xs font-medium text-[#68766E]">
                Blankets Donated
              </p>
            </div>

            <div className="flex flex-col items-center px-5 py-6 text-center">
              <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-[#DCEFE8] text-[#176B45]">
                <Home className="h-5 w-5" />
              </div>
              <p className="mt-2.5 text-lg font-extrabold text-[#172820] sm:text-2xl">
                {centres.length}
              </p>
              <p className="mt-0.5 text-xs font-medium text-[#68766E]">
                Shelter Centres
              </p>
            </div>

            <div className="flex flex-col items-center px-5 py-6 text-center">
              <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-[#DCEFE8] text-[#176B45]">
                <Users className="h-5 w-5" />
              </div>
              <p className="mt-2.5 text-lg font-extrabold text-[#172820] sm:text-xl">
                Verified Teams
              </p>
              <p className="mt-0.5 text-xs font-medium text-[#68766E]">
                Volunteers
              </p>
            </div>

            <div className="flex flex-col items-center px-5 py-6 text-center">
              <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-[#DCEFE8] text-[#176B45]">
                <MapPin className="h-5 w-5" />
              </div>
              <p className="mt-2.5 text-lg font-extrabold text-[#172820] sm:text-2xl">
                {uniqueZonesCount}
              </p>
              <p className="mt-0.5 text-xs font-medium text-[#68766E]">
                Cities Covered
              </p>
            </div>
          </div>
        </section>

        {/* How It Works */}
        <section id="how-it-works" className="space-y-6">
          <div className="max-w-2xl space-y-1.5">
            <h2 className="text-2xl font-bold tracking-tight text-[#172820]">
              How It Works
            </h2>
            <p className="text-sm text-[#68766E]">
              Every blanket moves through verified collection, shelter matching,
              and tracked volunteer delivery.
            </p>
          </div>

          <div className="grid gap-5 md:grid-cols-3">
            <div className="br-card space-y-3 p-6">
              <div className="flex h-11 w-11 items-center justify-center rounded-xl bg-[#F4E2CE] text-[#073B2A]">
                <HeartHandshake className="h-5 w-5" />
              </div>
              <h3 className="text-base font-bold text-[#172820]">
                1. Pledge &amp; Drop Off
              </h3>
              <p className="text-sm leading-relaxed text-[#68766E]">
                Browse nearby collection centres, check needed blanket types,
                and submit a pledge before dropping off your donation.
              </p>
            </div>

            <div className="br-card space-y-3 p-6">
              <div className="flex h-11 w-11 items-center justify-center rounded-xl bg-[#DCEFE8] text-[#073B2A]">
                <PackageCheck className="h-5 w-5" />
              </div>
              <h3 className="text-base font-bold text-[#172820]">
                2. Intake &amp; Smart Matching
              </h3>
              <p className="text-sm leading-relaxed text-[#68766E]">
                Centre Managers verify physical intake into stock and match
                inventory to shelter requests by urgency and distance.
              </p>
            </div>

            <div className="br-card space-y-3 p-6">
              <div className="flex h-11 w-11 items-center justify-center rounded-xl bg-[#073B2A] text-white">
                <Truck className="h-5 w-5" />
              </div>
              <h3 className="text-base font-bold text-[#172820]">
                3. Volunteer Pickup &amp; Proof
              </h3>
              <p className="text-sm leading-relaxed text-[#68766E]">
                Volunteers claim delivery tasks, confirm pickup, upload optional
                proof photos, and complete verified shelter handoff.
              </p>
            </div>
          </div>
        </section>
      </main>

      {/* Footer */}
      <footer className="border-t border-[#E6E2D8] bg-white py-7">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-3 px-4 text-xs text-[#68766E] sm:px-8">
          <BrandLogo variant="dark" />
          <p>
            Blanket Run Winter-Relief Logistics ·{" "}
            {authConfigured ? "Cognito Protected" : "Awaiting Config"}
          </p>
        </div>
      </footer>

      {/* Cognito Authentication Modal */}
      {isModalVisible && !isLoadingAuth && (
        <div
          role="dialog"
          aria-modal="true"
          aria-label="Blanket Run authentication"
          className="fixed inset-0 z-50 flex items-center justify-center bg-[#172820]/55 p-4 backdrop-blur-xs"
        >
          <div className="relative w-full max-w-lg space-y-3">
            <div className="flex items-center justify-between rounded-2xl border border-[#E6E2D8] bg-white px-5 py-3 shadow-sm">
              <BrandLogo variant="dark" subtitle="Account Access" />
              {challenge.type === "NONE" && (
                <button
                  type="button"
                  aria-label="Close sign in dialog"
                  onClick={() => setAuthModalOpen(false)}
                  className="inline-flex h-8 w-8 items-center justify-center rounded-lg text-[#68766E] hover:bg-[#F2EFE8] hover:text-[#172820]"
                >
                  <X className="h-4 w-4" />
                </button>
              )}
            </div>

            {authNotice && <div className="br-alert-info">{authNotice}</div>}

            <AuthPanel initialMode={authInitialMode} />
          </div>
        </div>
      )}
    </div>
  );
}
