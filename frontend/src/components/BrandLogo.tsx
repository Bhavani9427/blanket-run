interface BrandLogoProps {
  variant?: "dark" | "light";
  subtitle?: string;
}

export function BrandLogo({ variant = "dark", subtitle }: BrandLogoProps) {
  const isLight = variant === "light";

  return (
    <div className="flex items-center gap-2.5">
      <div
        className={`flex h-9 w-9 shrink-0 items-center justify-center rounded-xl ${
          isLight
            ? "bg-[#176B45]/40 text-[#9FE0C2] ring-1 ring-white/15"
            : "bg-[#DCEFE8] text-[#073B2A] ring-1 ring-[#B7DFCE]"
        }`}
      >
        <svg
          viewBox="0 0 24 24"
          fill="none"
          className="h-5 w-5"
          aria-hidden="true"
        >
          <path
            d="M12 21V11M12 11C12 6.8 8.7 4 4.5 4C4.5 8.5 7.4 11.5 12 11ZM12 11C12 6.8 15.3 4 19.5 4C19.5 8.5 16.6 11.5 12 11Z"
            stroke="currentColor"
            strokeWidth="2"
            strokeLinecap="round"
            strokeLinejoin="round"
          />
        </svg>
      </div>
      <div className="leading-tight">
        <span
          className={`block text-base font-bold tracking-tight ${
            isLight ? "text-white" : "text-[#073B2A]"
          }`}
        >
          Blanket Run
        </span>
        {subtitle && (
          <span
            className={`block text-[11px] font-medium ${
              isLight ? "text-[#BFE3D2]" : "text-[#68766E]"
            }`}
          >
            {subtitle}
          </span>
        )}
      </div>
    </div>
  );
}
