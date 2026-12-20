import { KeyRound, MailCheck, UserPlus } from "lucide-react";
import { useEffect, useState, type FormEvent } from "react";
import { useAuth } from "../auth/AuthContext";

type AuthMode = "signin" | "signup";

interface AuthPanelProps {
  initialMode?: AuthMode;
}

export function AuthPanel({ initialMode = "signin" }: AuthPanelProps) {
  const {
    authConfigured,
    challenge,
    login,
    completeNewPassword,
    register,
    confirmRegistration,
    resendCode,
    clearChallenge,
  } = useAuth();

  const [mode, setMode] = useState<AuthMode>(initialMode);
  const [accountType, setAccountType] = useState<"Donor" | "Requester">(
    "Donor"
  );

  useEffect(() => {
    setMode(initialMode);
    setErrorMsg(null);
  }, [initialMode]);
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [code, setCode] = useState("");
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [infoMsg, setInfoMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  if (!authConfigured) {
    return (
      <div className="br-alert-warning text-sm">
        Cognito User Pool environment variables (`VITE_COGNITO_USER_POOL_ID`,
        `VITE_COGNITO_USER_POOL_CLIENT_ID`) are not configured yet. Public
        centre browsing remains available.
      </div>
    );
  }

  async function handleSignInOrSignUp(e: FormEvent) {
    e.preventDefault();
    setErrorMsg(null);
    setInfoMsg(null);
    setBusy(true);
    try {
      if (mode === "signin") {
        await login(email, password);
        setPassword("");
      } else {
        const next = await register(email, password, accountType);
        setPassword("");
        if (next.type === "CONFIRM_SIGN_UP") {
          setInfoMsg("Verification code sent to your email.");
        }
      }
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Authentication failed.");
    } finally {
      setBusy(false);
    }
  }

  async function handleConfirmSignUp(e: FormEvent) {
    e.preventDefault();
    if (challenge.type !== "CONFIRM_SIGN_UP") return;
    setErrorMsg(null);
    setInfoMsg(null);
    setBusy(true);
    try {
      await confirmRegistration(challenge.email, code);
      setCode("");
      setMode("signin");
      setEmail(challenge.email);
      setInfoMsg("Email confirmed. You may now sign in.");
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Verification failed.");
    } finally {
      setBusy(false);
    }
  }

  async function handleCompleteNewPassword(e: FormEvent) {
    e.preventDefault();
    setErrorMsg(null);
    setInfoMsg(null);
    setBusy(true);
    try {
      await completeNewPassword(newPassword);
      setNewPassword("");
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Password update failed.");
    } finally {
      setBusy(false);
    }
  }

  if (challenge.type === "NEW_PASSWORD_REQUIRED") {
    return (
      <form onSubmit={handleCompleteNewPassword} className="br-card space-y-4 p-6">
        <div className="flex items-center gap-2 text-[#176B45]">
          <KeyRound className="h-5 w-5" />
          <h2 className="text-base font-semibold text-[#172820]">
            Set Permanent Password
          </h2>
        </div>
        <p className="text-xs text-[#68766E]">
          Account <span className="font-mono font-medium text-[#172820]">{challenge.email}</span>{" "}
          requires a new permanent password before continuing.
        </p>
        {errorMsg && <p className="br-alert-error">{errorMsg}</p>}
        <input
          type="password"
          required
          minLength={10}
          value={newPassword}
          onChange={(e) => setNewPassword(e.target.value)}
          placeholder="New password (10+ chars, upper/lower/digit/symbol)"
          className="br-input"
        />
        <div className="flex flex-wrap gap-2">
          <button type="submit" disabled={busy} className="br-btn-primary">
            {busy ? "Updating..." : "Confirm Password"}
          </button>
          <button type="button" onClick={clearChallenge} className="br-btn-secondary">
            Cancel
          </button>
        </div>
      </form>
    );
  }

  if (challenge.type === "CONFIRM_SIGN_UP") {
    return (
      <form onSubmit={handleConfirmSignUp} className="br-card space-y-4 p-6">
        <div className="flex items-center gap-2 text-[#176B45]">
          <MailCheck className="h-5 w-5" />
          <h2 className="text-base font-semibold text-[#172820]">Verify Email</h2>
        </div>
        <p className="text-xs text-[#68766E]">
          Enter the confirmation code sent to{" "}
          <span className="font-mono font-medium text-[#172820]">{challenge.email}</span>.
        </p>
        {infoMsg && <p className="br-alert-success">{infoMsg}</p>}
        {errorMsg && <p className="br-alert-error">{errorMsg}</p>}
        <input
          type="text"
          required
          value={code}
          onChange={(e) => setCode(e.target.value)}
          placeholder="6-digit verification code"
          className="br-input"
        />
        <div className="flex flex-wrap gap-2">
          <button type="submit" disabled={busy} className="br-btn-primary">
            {busy ? "Verifying..." : "Confirm Email"}
          </button>
          <button
            type="button"
            disabled={busy}
            onClick={() => void resendCode(challenge.email)}
            className="br-btn-secondary"
          >
            Resend Code
          </button>
          <button type="button" onClick={clearChallenge} className="br-btn-secondary">
            Back
          </button>
        </div>
      </form>
    );
  }

  return (
    <form onSubmit={handleSignInOrSignUp} className="br-card space-y-4 p-6">
      <div className="flex flex-wrap items-center justify-between gap-2">
      <div className="flex items-center gap-2 text-[#176B45]">
        <UserPlus className="h-5 w-5" />
        <h2 className="text-base font-semibold text-[#172820]">
          {mode === "signin"
            ? "Sign In"
            : accountType === "Requester"
              ? "Requester Registration"
              : "Donor Registration"}
        </h2>
      </div>
        <div className="flex rounded-xl border border-[#D5CFC2] bg-[#F8F7F2] p-0.5 text-xs">
          <button
            type="button"
            onClick={() => {
              setMode("signin");
              setErrorMsg(null);
            }}
            className={`rounded-lg px-3 py-1 font-medium transition-colors ${
              mode === "signin"
                ? "bg-[#073B2A] text-white shadow-sm"
                : "text-[#68766E] hover:text-[#172820]"
            }`}
          >
            Sign In
          </button>
          <button
            type="button"
            onClick={() => {
              setMode("signup");
              setErrorMsg(null);
            }}
            className={`rounded-lg px-3 py-1 font-medium transition-colors ${
              mode === "signup"
                ? "bg-[#073B2A] text-white shadow-sm"
                : "text-[#68766E] hover:text-[#172820]"
            }`}
          >
            Register
          </button>
        </div>
      </div>

      {infoMsg && <p className="br-alert-success">{infoMsg}</p>}
      {errorMsg && <p className="br-alert-error">{errorMsg}</p>}

      <div className="grid gap-3 sm:grid-cols-2">
        <input
          type="email"
          required
          value={email}
          onChange={(e) => setEmail(e.target.value)}
          placeholder="Email address"
          className="br-input"
        />
        <input
          type="password"
          required
          minLength={10}
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          placeholder="Password"
          className="br-input"
        />
      </div>
      {mode === "signup" && (
        <div className="space-y-2 rounded-xl border border-[#E6E2D8] bg-[#F8F7F2] p-3">
          <p className="text-xs font-semibold text-[#172820]">
            Select Account Role
          </p>
          <div className="grid grid-cols-2 gap-2 text-xs">
            <button
              type="button"
              onClick={() => setAccountType("Donor")}
              className={`rounded-xl border px-3 py-2 text-left transition-colors ${
                accountType === "Donor"
                  ? "border-[#073B2A] bg-[#DCEFE8] font-semibold text-[#073B2A]"
                  : "border-[#D5CFC2] bg-white text-[#37473F] hover:bg-[#F2EFE8]"
              }`}
            >
              <span className="block">Donor</span>
              <span className="text-[11px] font-normal text-[#68766E]">
                Pledge winter blankets
              </span>
            </button>
            <button
              type="button"
              onClick={() => setAccountType("Requester")}
              className={`rounded-xl border px-3 py-2 text-left transition-colors ${
                accountType === "Requester"
                  ? "border-[#073B2A] bg-[#DCEFE8] font-semibold text-[#073B2A]"
                  : "border-[#D5CFC2] bg-white text-[#37473F] hover:bg-[#F2EFE8]"
              }`}
            >
              <span className="block">Requester</span>
              <span className="text-[11px] font-normal text-[#68766E]">
                Request blankets for relief
              </span>
            </button>
          </div>
          <p className="text-[11px] text-[#68766E]">
            Self-registered accounts can join only as Donor or Requester.
            Password requires 10+ characters with uppercase, lowercase, number,
            and symbol.
          </p>
        </div>
      )}
      <button type="submit" disabled={busy} className="br-btn-primary">
        {busy
          ? "Please wait..."
          : mode === "signin"
            ? "Sign In with Cognito"
            : `Create ${accountType} Account`}
      </button>
    </form>
  );
}
