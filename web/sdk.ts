import type { components } from "./api.js";

type Models = components["schemas"];
export type Session = Models["Session"];
export type Query = Models["Recommendation"];
export type Result =
  | Models["Compare"]
  | Models["RecommendResult"]
  | Models["Abstain"]
  | Models["NeedInput"];
export type Pair = Models["Candidate"];
export interface FitClient {
  compare(request: Query, key: string, signal: AbortSignal): Promise<Result>;
  available(sku: string): Promise<boolean>;
}
export interface Shop {
  theme?: Models["Theme"];
  manualLabel?: string;
  references?: {
    id: string;
    label: string;
    waist: number;
    inseam: number;
    hip?: number;
    rise?: number;
    stretch?: number;
    cut: NonNullable<Query["reference"]["cut"]>;
  }[];
  style: string;
  session: Session;
  client: FitClient;
  onSelectSku: (sku: string, decision: string) => void;
  onSubscribe?: (sku: string) => Promise<void>;
  onManual: () => void;
  manualSelection?: EventTarget;
  onMeasure?: (zone: string) => void;
}
export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly code = "",
  ) {
    super(String(status));
  }
}
export class DenimClient implements FitClient {
  constructor(
    readonly session: Session,
    readonly base = "",
  ) {}
  headers(): Record<string, string> {
    return { Authorization: "Bearer " + this.session.access_token };
  }
  async send<T>(
    path: string,
    method = "GET",
    body?: unknown,
    opts: { signal?: AbortSignal; key?: string; timeout?: number } = {},
  ): Promise<T> {
    const timeout = AbortSignal.timeout(opts.timeout ?? 3500);
    const response = await fetch(this.base + path, {
      method,
      headers: {
        ...this.headers(),
        ...(body === undefined ? {} : { "Content-Type": "application/json" }),
        ...(opts.key ? { "Idempotency-Key": opts.key } : {}),
      },
      signal: opts.signal ? AbortSignal.any([opts.signal, timeout]) : timeout,
      body: body === undefined ? undefined : JSON.stringify(body),
    });
    if (!response.ok) {
      const problem = response.headers
        .get("content-type")
        ?.includes("application/json")
        ? await response.json()
        : {};
      throw new ApiError(
        response.status,
        typeof problem?.code === "string" ? problem.code : "",
      );
    }
    return response.status === 204 ? (undefined as T) : response.json();
  }
  compare(request: Query, key: string, signal: AbortSignal) {
    return this.send<Result>("/v1/recommendations", "POST", request, {
      key,
      signal,
    });
  }
  async available(sku: string) {
    return (
      await this.send<Models["Availability"]>(
        "/v1/stock/" + encodeURIComponent(sku),
      )
    ).available;
  }
  close() {
    return this.send<void>("/v1/session", "DELETE");
  }
}
