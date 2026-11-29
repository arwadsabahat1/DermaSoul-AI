import { api, AUTH_REQUEST_TIMEOUT_MS } from "./client";
import axios from "axios";

export class GooglePasswordRequiredError extends Error {}
export class EmailVerificationRequiredError extends Error {}

export async function requestEmailVerification(email: string): Promise<string> {
  const { data } = await api.post<{ message: string }>("/auth/request-email-verification", { email }, { timeout: AUTH_REQUEST_TIMEOUT_MS });
  return data.message;
}

export async function verifyEmail(token: string): Promise<string> {
  const { data } = await api.post<{ message: string }>("/auth/verify-email", { token }, { timeout: AUTH_REQUEST_TIMEOUT_MS });
  return data.message;
}

export type AuthOptions = {
  google_client_id: string | null;
  password_reset_enabled: boolean;
};

export async function fetchAuthOptions(): Promise<AuthOptions> {
  const { data } = await api.get<AuthOptions>("/auth/options", { timeout: AUTH_REQUEST_TIMEOUT_MS });
  return data;
}

export async function requestPasswordReset(email: string): Promise<string> {
  const { data } = await api.post<{ message: string }>(
    "/auth/forgot-password", { email }, { timeout: AUTH_REQUEST_TIMEOUT_MS },
  );
  return data.message;
}

export async function resetPassword(token: string, newPassword: string): Promise<void> {
  await api.post("/auth/reset-password", { token, new_password: newPassword }, { timeout: AUTH_REQUEST_TIMEOUT_MS });
}

export async function createGoogleChallenge(): Promise<{ nonce: string; verifier: string }> {
  const random = crypto.getRandomValues(new Uint8Array(32));
  const verifier = btoa(String.fromCharCode(...random)).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(verifier));
  const binding_hash = [...new Uint8Array(digest)].map((byte) => byte.toString(16).padStart(2, "0")).join("");
  const { data } = await api.post<{ nonce: string }>(
    "/auth/google/challenge", { binding_hash }, { timeout: AUTH_REQUEST_TIMEOUT_MS },
  );
  return { nonce: data.nonce, verifier };
}

export async function exchangeGoogleCredential(credential: string, nonce: string, verifier: string, existingPassword?: string): Promise<void> {
  try {
    await api.post(
      "/auth/google", { credential, nonce, verifier, existing_password: existingPassword }, { timeout: AUTH_REQUEST_TIMEOUT_MS },
    );
  } catch (error) {
    if (axios.isAxiosError(error) && error.response?.status === 409
        && error.response.data?.detail?.code === "google_password_required") {
      throw new GooglePasswordRequiredError(error.response.data.detail.message);
    }
    throw error;
  }
}
