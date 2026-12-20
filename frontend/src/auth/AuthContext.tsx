import {
  confirmSignIn,
  confirmSignUp,
  fetchAuthSession,
  resendSignUpCode,
  signIn,
  signOut,
  signUp,
} from "aws-amplify/auth";
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useState,
  type ReactNode,
} from "react";
import { getMe } from "../api/client";
import type { CentreSummary, UserRole } from "../types/domain";

const VALID_ROLES: UserRole[] = [
  "Admin",
  "CentreManager",
  "Volunteer",
  "Requester",
  "Donor",
];

export interface AuthUser {
  sub: string;
  email: string;
  groups: UserRole[];
  primaryRole: UserRole | "Unassigned";
  assignedCentres: CentreSummary[];
}

export type AuthChallenge =
  | { type: "NONE" }
  | { type: "CONFIRM_SIGN_UP"; email: string }
  | { type: "NEW_PASSWORD_REQUIRED"; email: string };

interface AuthContextValue {
  authConfigured: boolean;
  isLoading: boolean;
  user: AuthUser | null;
  challenge: AuthChallenge;
  login: (email: string, password: string) => Promise<AuthChallenge>;
  completeNewPassword: (newPassword: string) => Promise<void>;
  register: (
    email: string,
    password: string,
    accountType?: "Donor" | "Requester"
  ) => Promise<AuthChallenge>;
  confirmRegistration: (email: string, code: string) => Promise<void>;
  resendCode: (email: string) => Promise<void>;
  logout: () => Promise<void>;
  refreshSession: () => Promise<void>;
  clearChallenge: () => void;
}

const AuthContext = createContext<AuthContextValue | null>(null);

function parseGroups(raw: unknown): UserRole[] {
  if (!Array.isArray(raw)) {
    return [];
  }
  return raw
    .map((entry) => String(entry).trim())
    .filter((entry): entry is UserRole => VALID_ROLES.includes(entry as UserRole));
}

function resolvePrimaryRole(groups: UserRole[]): UserRole | "Unassigned" {
  for (const role of VALID_ROLES) {
    if (groups.includes(role)) {
      return role;
    }
  }
  return "Unassigned";
}

export function AuthProvider({
  authConfigured,
  children,
}: {
  authConfigured: boolean;
  children: ReactNode;
}) {
  const [isLoading, setIsLoading] = useState<boolean>(authConfigured);
  const [user, setUser] = useState<AuthUser | null>(null);
  const [challenge, setChallenge] = useState<AuthChallenge>({ type: "NONE" });

  const refreshSession = useCallback(async () => {
    if (!authConfigured) {
      setUser(null);
      setIsLoading(false);
      return;
    }

    setIsLoading(true);
    try {
      const session = await fetchAuthSession();
      const payload = session.tokens?.idToken?.payload;
      if (!payload || typeof payload.sub !== "string") {
        setUser(null);
        return;
      }

      const groups = parseGroups(payload["cognito:groups"]);
      const baseUser: AuthUser = {
        sub: payload.sub,
        email: typeof payload.email === "string" ? payload.email : "",
        groups,
        primaryRole: resolvePrimaryRole(groups),
        assignedCentres: [],
      };

      try {
        const me = await getMe();
        setUser({
          sub: me.sub,
          email: me.email || baseUser.email,
          groups: me.groups,
          primaryRole: me.primary_role,
          assignedCentres: me.assigned_centres,
        });
      } catch {
        // Fallback to verified ID token claims if API is offline during local UI dev.
        setUser(baseUser);
      }
    } catch {
      setUser(null);
    } finally {
      setIsLoading(false);
    }
  }, [authConfigured]);

  useEffect(() => {
    void refreshSession();
  }, [refreshSession]);

  const login = useCallback(
    async (email: string, password: string): Promise<AuthChallenge> => {
      const trimmedEmail = email.trim().toLowerCase();
      const result = await signIn({ username: trimmedEmail, password });
      const step = result.nextStep.signInStep;

      if (step === "CONFIRM_SIGN_IN_WITH_NEW_PASSWORD_REQUIRED") {
        const next: AuthChallenge = {
          type: "NEW_PASSWORD_REQUIRED",
          email: trimmedEmail,
        };
        setChallenge(next);
        return next;
      }
      if (step === "CONFIRM_SIGN_UP") {
        const next: AuthChallenge = {
          type: "CONFIRM_SIGN_UP",
          email: trimmedEmail,
        };
        setChallenge(next);
        return next;
      }
      if (result.isSignedIn) {
        setChallenge({ type: "NONE" });
        await refreshSession();
      }
      return { type: "NONE" };
    },
    [refreshSession]
  );

  const completeNewPassword = useCallback(
    async (newPassword: string) => {
      const result = await confirmSignIn({ challengeResponse: newPassword });
      if (result.isSignedIn) {
        setChallenge({ type: "NONE" });
        await refreshSession();
      }
    },
    [refreshSession]
  );

  const register = useCallback(
    async (
      email: string,
      password: string,
      accountType: "Donor" | "Requester" = "Donor"
    ): Promise<AuthChallenge> => {
      const trimmedEmail = email.trim().toLowerCase();
      const safeAccountType = accountType === "Requester" ? "Requester" : "Donor";
      const result = await signUp({
        username: trimmedEmail,
        password,
        options: {
          userAttributes: {
            email: trimmedEmail,
            "custom:account_type": safeAccountType,
          },
        },
      });
      if (!result.isSignUpComplete) {
        const next: AuthChallenge = {
          type: "CONFIRM_SIGN_UP",
          email: trimmedEmail,
        };
        setChallenge(next);
        return next;
      }
      setChallenge({ type: "NONE" });
      return { type: "NONE" };
    },
    []
  );

  const confirmRegistration = useCallback(
    async (email: string, code: string) => {
      await confirmSignUp({
        username: email.trim().toLowerCase(),
        confirmationCode: code.trim(),
      });
      setChallenge({ type: "NONE" });
    },
    []
  );

  const resendCode = useCallback(async (email: string) => {
    await resendSignUpCode({ username: email.trim().toLowerCase() });
  }, []);

  const logout = useCallback(async () => {
    await signOut();
    setUser(null);
    setChallenge({ type: "NONE" });
  }, []);

  const clearChallenge = useCallback(() => {
    setChallenge({ type: "NONE" });
  }, []);

  return (
    <AuthContext.Provider
      value={{
        authConfigured,
        isLoading,
        user,
        challenge,
        login,
        completeNewPassword,
        register,
        confirmRegistration,
        resendCode,
        logout,
        refreshSession,
        clearChallenge,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) {
    throw new Error("useAuth must be used inside AuthProvider");
  }
  return ctx;
}
