import { API_URL as BASE_URL } from "./api";

export interface CvInfo {
  name: string;
  size: number;
  contentType: string;
  uploadedAt: string | null;
  hasText: boolean;
  textPreview: string;
}

export interface OperatingCost {
  software: number;
  equipment: number;
  internet: number;
  workspace: number;
  other: number;
  monthlyTotal: number;
  shareAnonymously: boolean;
  updatedAt: string | null;
}

export interface Profile {
  displayName: string;
  career: string;
  headline: string;
  location: string;
  bio: string;
  skills: string[];
  tools: string[];
  portfolioUrl: string;
  linkedinUrl: string;
  yearsExperience: number;
  availability: string;
  desiredRoles: string[];
  desiredModality: string;
  desiredLocation: string;
  salaryMin: number | null;
  researchConsent: boolean;
  researchConsentAt: string | null;
  researchConsentVersion: string;
  operatingCost: OperatingCost;
  updatedAt: string | null;
  cv: CvInfo | null;
  payoutClabe: string;
  payoutBankName: string;
  payoutHolderName: string;
  mpUserId: string;
  mpConnected: boolean;
  mpSubscriber: boolean;
  mpPreapprovalId: string;
  plan: string;
  planActive: boolean;
  planActiveUntil: string | null;
}

export interface AccountUser {
  id: number;
  email: string;
  name: string;
  profile: Profile;
}

export interface JobLink {
  portal: string;
  url: string;
}

export interface JobQuery {
  title: string;
  keywords: string;
  location: string;
  modality: string;
  links: JobLink[];
}

export interface RoleIdea {
  title: string;
  why: string;
  keywords: string[];
}

export interface Recommendations {
  generatedAt: string;
  source: "ai" | "rules";
  summary: string;
  profileScore: number;
  strengths: string[];
  gaps: string[];
  roleIdeas: RoleIdea[];
  queries: JobQuery[];
  tips: string[];
}

export class ApiError extends Error {
  fields: Record<string, string>;

  constructor(message: string, fields: Record<string, string> = {}) {
    super(message);
    this.name = "ApiError";
    this.fields = fields;
  }
}

const TOKEN_KEY = "tarifa-token";

export function getToken(): string | null {
  try {
    return localStorage.getItem(TOKEN_KEY);
  } catch {
    return null;
  }
}

export function setToken(token: string): void {
  try {
    localStorage.setItem(TOKEN_KEY, token);
  } catch {
    // Sin almacenamiento: la sesión dura lo que la pestaña.
  }
}

export function clearToken(): void {
  try {
    localStorage.removeItem(TOKEN_KEY);
  } catch {
    // Nada que limpiar.
  }
}

async function api<T>(
  path: string,
  options: RequestInit = {},
  token: string | null = getToken(),
): Promise<T> {
  const headers = new Headers(options.headers || {});
  headers.set("Accept", "application/json");
  if (token) headers.set("Authorization", `Bearer ${token}`);
  if (options.body && !(options.body instanceof FormData)) {
    headers.set("Content-Type", "application/json");
  }

  const response = await fetch(`${BASE_URL}${path}`, { ...options, headers });
  const text = await response.text();
  let data: unknown = null;
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    data = null;
  }

  if (!response.ok) {
    const payload = (data || {}) as {
      error?: string;
      fields?: Record<string, string>;
    };
    throw new ApiError(
      payload.error || "No pudimos completar la solicitud.",
      payload.fields || {},
    );
  }

  return data as T;
}

export async function getSession(): Promise<{ authenticated: boolean; user?: AccountUser }> {
  const token = getToken();
  if (!token) return { authenticated: false };
  try {
    return await api<{ authenticated: boolean; user?: AccountUser }>(
      "/api/auth/session",
    );
  } catch {
    clearToken();
    return { authenticated: false };
  }
}

export async function register(input: {
  name: string;
  email: string;
  password: string;
}): Promise<{ token: string; user: AccountUser }> {
  return api("/api/auth/register", {
    method: "POST",
    body: JSON.stringify(input),
  });
}

export async function login(input: {
  email: string;
  password: string;
}): Promise<{ token: string; user: AccountUser }> {
  return api("/api/auth/login", {
    method: "POST",
    body: JSON.stringify(input),
  });
}

export async function logout(): Promise<void> {
  try {
    await api("/api/auth/logout", { method: "POST" });
  } finally {
    clearToken();
  }
}

export async function deleteAccount(
  password: string,
  confirm: string,
): Promise<void> {
  await api("/api/auth/account/delete", {
    method: "POST",
    body: JSON.stringify({ password, confirm }),
  });
  clearToken();
}

export async function saveProfile(
  profile: Partial<Profile>,
): Promise<{ profile: Profile; user: AccountUser }> {
  return api("/api/profile", {
    method: "PUT",
    body: JSON.stringify(profile),
  });
}

export async function uploadCv(file: File): Promise<{ cv: CvInfo }> {
  const body = new FormData();
  body.append("file", file);
  return api("/api/profile/cv", { method: "POST", body });
}

export async function deleteCv(): Promise<void> {
  await api("/api/profile/cv", { method: "DELETE" });
}

export async function downloadCv(): Promise<Blob> {
  const headers = new Headers({ Accept: "application/octet-stream" });
  const token = getToken();
  if (token) headers.set("Authorization", `Bearer ${token}`);
  const response = await fetch(`${BASE_URL}/api/profile/cv/file`, { headers });
  if (!response.ok) {
    let message = "No pudimos descargar tu CV.";
    try {
      const data = await response.json();
      if (typeof data?.error === "string") message = data.error;
    } catch {
      // Respuesta sin JSON.
    }
    throw new ApiError(message);
  }
  return await response.blob();
}

export async function requestPasswordReset(email: string): Promise<void> {
  await api("/api/auth/password/reset", {
    method: "POST",
    body: JSON.stringify({ email }),
  });
}

export async function confirmPasswordReset(uid: string, token: string, password: string): Promise<{ token: string }> {
  return api("/api/auth/password/reset/confirm", {
    method: "POST",
    body: JSON.stringify({ uid, token, password }),
  });
}

export async function createPremiumSubscription(): Promise<{
  preapprovalId: string;
  initPoint: string;
}> {
  return api<{ preapprovalId: string; initPoint: string }>(
    "/api/premium/subscription",
    { method: "POST" },
  );
}

export async function createPlanPassCheckout(): Promise<{
  ok: boolean;
  initPoint: string;
  amountMxn: number;
}> {
  return api<{ ok: boolean; initPoint: string; amountMxn: number }>(
    "/api/plan/pass/checkout",
    { method: "POST" },
  );
}

export async function syncPaymentStatus(): Promise<{
  ok: boolean;
  plan: string;
  planActive: boolean;
  planActiveUntil: string | null;
  mpSubscriber: boolean;
}> {
  return api<{
    ok: boolean;
    plan: string;
    planActive: boolean;
    planActiveUntil: string | null;
    mpSubscriber: boolean;
  }>("/api/premium/status", { method: "POST" });
}

export async function getRecommendations(): Promise<Recommendations> {
  return api("/api/jobs/recommendations");
}

export function splitList(value: string): string[] {
  return value
    .split(",")
    .map((item) => item.trim())
    .filter(Boolean);
}
