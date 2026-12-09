import createClient from "openapi-fetch";

import type { paths } from "./generated";

export const DEFAULT_API_BASE_URL = "http://localhost:8000";

/** Resolve the API base URL from the environment, falling back to local development. */
export function getApiBaseUrl(): string {
  const configured = process.env.NEXT_PUBLIC_API_BASE_URL?.trim();
  return configured ? configured : DEFAULT_API_BASE_URL;
}

/** Create a typed API client for the AdmitIQ backend. */
export function createApiClient(baseUrl: string = getApiBaseUrl()) {
  return createClient<paths>({ baseUrl });
}

export type ApiClient = ReturnType<typeof createApiClient>;
