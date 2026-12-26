import { apiFetch } from "./api";
import type { TokenResponse } from "./types";

export interface Passkey {
  id: string;
  name: string;
  created_at: string;
  last_used_at: string | null;
}

interface Challenge<T> {
  challenge_id: string;
  options: T;
}

/** True when both this browser and the server can do passkeys. Browsers only
 * offer them over https, so not on the server's plain LAN address. */
export async function passkeysAvailable(): Promise<boolean> {
  if (!window.PublicKeyCredential?.parseCreationOptionsFromJSON) return false;
  return apiFetch<boolean>("/auth/passkeys/available").catch(() => false);
}

export const listPasskeys = () => apiFetch<Passkey[]>("/auth/passkeys");

export const removePasskey = (id: string) => apiFetch<void>(`/auth/passkeys/${id}`, { method: "DELETE" });

export async function addPasskey(currentPassword: string, name: string): Promise<Passkey> {
  const { challenge_id, options } = await apiFetch<Challenge<PublicKeyCredentialCreationOptionsJSON>>(
    "/auth/passkeys/options",
    { method: "POST", body: JSON.stringify({ current_password: currentPassword }) }
  );
  const credential = await navigator.credentials.create({
    publicKey: PublicKeyCredential.parseCreationOptionsFromJSON(options),
  });
  return apiFetch<Passkey>("/auth/passkeys", {
    method: "POST",
    body: JSON.stringify({ challenge_id, name, credential: (credential as PublicKeyCredential).toJSON() }),
  });
}

export async function signInWithPasskey(): Promise<TokenResponse> {
  const { challenge_id, options } = await apiFetch<Challenge<PublicKeyCredentialRequestOptionsJSON>>(
    "/auth/passkeys/login/options",
    { method: "POST" }
  );
  const credential = await navigator.credentials.get({
    publicKey: PublicKeyCredential.parseRequestOptionsFromJSON(options),
  });
  return apiFetch<TokenResponse>("/auth/passkeys/login", {
    method: "POST",
    body: JSON.stringify({ challenge_id, credential: (credential as PublicKeyCredential).toJSON() }),
  });
}

/** Closing the passkey sheet isn't an error worth a message. */
export const wasCancelled = (err: unknown) => err instanceof DOMException && err.name === "NotAllowedError";
