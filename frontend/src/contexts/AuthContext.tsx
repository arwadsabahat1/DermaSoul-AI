import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import axios from "axios";
import toast from "react-hot-toast";
import {
  api,
  AUTH_REQUEST_TIMEOUT_MS,
  resetCsrfToken,
  advanceSessionEpoch,
} from "../api/client";
import type { User } from "../types/models";
import { getApiErrorMessage } from "../lib/errors";
import {
  exchangeGoogleCredential,
  GooglePasswordRequiredError,
  EmailVerificationRequiredError,
} from "../api/accountAccess";

type AuthContextValue = {
  user: User | null;
  loading: boolean;
  refreshUser: () => Promise<void>;
  login: (email: string, password: string) => Promise<void>;
  loginWithGoogle: (
    credential: string,
    nonce: string,
    verifier: string,
    existingPassword?: string,
  ) => Promise<void>;
  register: (email: string, password: string) => Promise<void>;
  logout: () => Promise<boolean>;
};
const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [loading, setLoading] = useState(true);
  const authAttempt = useRef(0);
  const tail = useRef<Promise<unknown>>(Promise.resolve());
  const channel = useRef<BroadcastChannel | null>(null);
  const serialise = useCallback(<T,>(task: () => Promise<T>): Promise<T> => {
    const next = tail.current.then(task, task);
    tail.current = next.catch(() => undefined);
    return next;
  }, []);
  const refreshUser = useCallback(async () => {
    const attempt = authAttempt.current;
    try {
      const { data } = await api.get<User>("/auth/me", {
        timeout: AUTH_REQUEST_TIMEOUT_MS,
      });
      if (authAttempt.current === attempt) setUser(data);
    } catch (error) {
      if (
        authAttempt.current === attempt &&
        axios.isAxiosError(error) &&
        [401, 403].includes(error.response?.status ?? 0)
      )
        setUser(null);
      throw error;
    }
  }, []);
  useEffect(() => {
    let active = true;
    const initialAttempt = authAttempt.current;
    void refreshUser()
      .catch(() => {})
      .finally(() => {
        if (active && authAttempt.current === initialAttempt) setLoading(false);
      });
    function ended() {
      ++authAttempt.current;
      advanceSessionEpoch();
      setUser(null);
      setLoading(false);
    }
    window.addEventListener("dermasoul:session-ended", ended);
    if (typeof BroadcastChannel !== "undefined") {
      channel.current = new BroadcastChannel("dermasoul-auth");
      channel.current.onmessage = () => {
        const attempt = ++authAttempt.current;
        advanceSessionEpoch();
        // Unmount private screens before making a request with the changed cookie.
        setUser(null);
        setLoading(true);
        void refreshUser()
          .catch(() => {})
          .finally(() => {
            if (authAttempt.current === attempt) setLoading(false);
          });
      };
    }
    return () => {
      active = false;
      window.removeEventListener("dermasoul:session-ended", ended);
      channel.current?.close();
    };
  }, [refreshUser]);
  const announce = useCallback(() => {
    channel.current?.postMessage("changed");
    window.dispatchEvent(new Event("dermasoul:case-updated"));
  }, []);
  const login = useCallback(
    (email: string, password: string) =>
      serialise(async () => {
        const attempt = ++authAttempt.current;
        advanceSessionEpoch();
        try {
          await api.post(
            "/auth/login",
            { email, password },
            { timeout: AUTH_REQUEST_TIMEOUT_MS },
          );
          await refreshUser();
          announce();
        } catch (error) {
          if (
            axios.isAxiosError(error) &&
            error.response?.status === 403 &&
            error.response.data?.detail?.code === "email_verification_required"
          ) {
            throw new EmailVerificationRequiredError(
              error.response.data.detail.message,
            );
          }
          throw new Error(getApiErrorMessage(error, "Login failed."));
        } finally {
          if (authAttempt.current === attempt) setLoading(false);
        }
      }),
    [serialise, refreshUser, announce],
  );
  const register = useCallback(async (email: string, password: string) => {
    try {
        await api.post<{ message: string }>(
        "/auth/register",
        { email, password },
        { timeout: AUTH_REQUEST_TIMEOUT_MS },
      );
    } catch (error) {
      throw new Error(getApiErrorMessage(error, "Registration failed."));
    }
  }, []);
  const loginWithGoogle = useCallback(
    (
      credential: string,
      nonce: string,
      verifier: string,
      existingPassword?: string,
    ) =>
      serialise(async () => {
        const attempt = ++authAttempt.current;
        advanceSessionEpoch();
        try {
          await exchangeGoogleCredential(
            credential,
            nonce,
            verifier,
            existingPassword,
          );
          await refreshUser();
          announce();
        } catch (error) {
          if (error instanceof GooglePasswordRequiredError) throw error;
          throw new Error(getApiErrorMessage(error, "Google sign-in failed."));
        } finally {
          if (authAttempt.current === attempt) setLoading(false);
        }
      }),
    [serialise, refreshUser, announce],
  );
  const logout = useCallback(
    () =>
      serialise(async () => {
        const attempt = ++authAttempt.current;
        advanceSessionEpoch();
        try {
          await api.post(
            "/auth/logout",
            {},
            { timeout: AUTH_REQUEST_TIMEOUT_MS },
          );
          resetCsrfToken();
          setUser(null);
          announce();
          return true;
        } catch (error) {
          toast.error(
            getApiErrorMessage(error, "Could not sign out. Please try again."),
          );
          return false;
        } finally {
          if (authAttempt.current === attempt) setLoading(false);
        }
      }),
    [serialise, announce],
  );
  const value = useMemo(
    () => ({
      user,
      loading,
      refreshUser,
      login,
      loginWithGoogle,
      register,
      logout,
    }),
    [user, loading, refreshUser, login, loginWithGoogle, register, logout],
  );
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used within AuthProvider");
  return ctx;
}
