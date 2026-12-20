import { fetchAuthSession } from "aws-amplify/auth";
import { envConfig } from "../config/env";
import type {
  AdminCentreSummary,
  AllocationDetailResponse,
  AllocationRun,
  AllocationStepInput,
  AuditEventsResponse,
  BlanketType,
  CentreDetailResponse,
  CentreSummary,
  CreateCentrePayload,
  CreateDonationPayload,
  CreateShelterRequestPayload,
  DeliveryTaskItem,
  DeliveryTaskStatus,
  DonationItem,
  DonationStatus,
  HealthResponse,
  MatchRecommendResponse,
  MeResponse,
  ProofUploadUrlResponse,
  ShelterRequestItem,
  ShelterRequestStatus,
  UpdateCentrePayload,
  UpdateShelterRequestPayload,
} from "../types/domain";

export class ApiError extends Error {
  status: number;
  errorCode: string;
  details?: Record<string, unknown>;

  constructor(
    message: string,
    status: number,
    errorCode = "API_ERROR",
    details?: Record<string, unknown>
  ) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.errorCode = errorCode;
    this.details = details;
  }
}

async function getIdToken(): Promise<string> {
  const session = await fetchAuthSession();
  const idToken = session.tokens?.idToken?.toString();
  if (!idToken) {
    throw new ApiError("Authentication required. Please sign in.", 401, "UNAUTHORIZED");
  }
  return idToken;
}

interface RequestOptions {
  method?: "GET" | "POST" | "PATCH";
  body?: unknown;
  requireAuth?: boolean;
  idempotencyKey?: string;
}

async function apiRequest<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const method = options.method ?? "GET";
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
  };

  if (options.requireAuth) {
    const token = await getIdToken();
    headers.Authorization = `Bearer ${token}`;
  }

  if (method === "POST") {
    headers["Idempotency-Key"] = options.idempotencyKey ?? crypto.randomUUID();
  }

  const response = await fetch(`${envConfig.apiBaseUrl}${path}`, {
    method,
    headers,
    body: options.body !== undefined ? JSON.stringify(options.body) : undefined,
  });

  const text = await response.text();
  let parsed: Record<string, unknown> = {};
  if (text) {
    try {
      parsed = JSON.parse(text) as Record<string, unknown>;
    } catch {
      parsed = {};
    }
  }

  if (!response.ok) {
    const message =
      typeof parsed.message === "string"
        ? parsed.message
        : `Request failed with status ${response.status}`;
    const errorCode =
      typeof parsed.error === "string" ? parsed.error : "API_ERROR";
    const details =
      parsed.details && typeof parsed.details === "object"
        ? (parsed.details as Record<string, unknown>)
        : undefined;
    throw new ApiError(message, response.status, errorCode, details);
  }

  return parsed as T;
}

export function checkApiHealth(): Promise<HealthResponse> {
  return apiRequest<HealthResponse>("/health");
}

export function getMe(): Promise<MeResponse> {
  return apiRequest<MeResponse>("/me", { requireAuth: true });
}

export async function listCentres(zone?: string): Promise<CentreSummary[]> {
  const query = zone?.trim() ? `?zone=${encodeURIComponent(zone.trim())}` : "";
  const data = await apiRequest<{ centres: CentreSummary[] }>(`/centres${query}`);
  return data.centres;
}

export async function adminListCentres(zone?: string): Promise<AdminCentreSummary[]> {
  const query = zone?.trim() ? `?zone=${encodeURIComponent(zone.trim())}` : "";
  const data = await apiRequest<{ centres: AdminCentreSummary[] }>(
    `/admin/centres${query}`,
    { requireAuth: true }
  );
  return data.centres;
}

export function getCentre(centreId: string): Promise<CentreDetailResponse> {
  return apiRequest<CentreDetailResponse>(`/centres/${encodeURIComponent(centreId)}`);
}

export function createCentre(
  payload: CreateCentrePayload,
  idempotencyKey?: string
): Promise<{ centre: AdminCentreSummary; inventory: CentreDetailResponse["inventory"] }> {
  return apiRequest("/centres", {
    method: "POST",
    body: payload,
    requireAuth: true,
    idempotencyKey,
  });
}

export function updateCentre(
  centreId: string,
  payload: UpdateCentrePayload
): Promise<{ centre: AdminCentreSummary; inventory: CentreDetailResponse["inventory"] }> {
  return apiRequest(`/centres/${encodeURIComponent(centreId)}`, {
    method: "PATCH",
    body: payload,
    requireAuth: true,
  });
}

export async function listCentreDonations(
  centreId: string,
  status?: DonationStatus
): Promise<DonationItem[]> {
  const query = status ? `?status=${encodeURIComponent(status)}` : "";
  const data = await apiRequest<{ donations: DonationItem[] }>(
    `/centres/${encodeURIComponent(centreId)}/donations${query}`,
    { requireAuth: true }
  );
  return data.donations;
}

export async function createDonation(
  payload: CreateDonationPayload,
  idempotencyKey?: string
): Promise<DonationItem> {
  const data = await apiRequest<{ donation: DonationItem }>("/donations", {
    method: "POST",
    body: payload,
    requireAuth: true,
    idempotencyKey,
  });
  return data.donation;
}

export async function listMyDonations(status?: DonationStatus): Promise<DonationItem[]> {
  const query = status ? `?status=${encodeURIComponent(status)}` : "";
  const data = await apiRequest<{ donations: DonationItem[] }>(
    `/donations/my${query}`,
    { requireAuth: true }
  );
  return data.donations;
}

export async function getDonation(donationId: string): Promise<DonationItem> {
  const data = await apiRequest<{ donation: DonationItem }>(
    `/donations/${encodeURIComponent(donationId)}`,
    { requireAuth: true }
  );
  return data.donation;
}

export async function receiveDonation(
  donationId: string,
  notes?: string,
  idempotencyKey?: string
): Promise<DonationItem> {
  const data = await apiRequest<{ donation: DonationItem }>(
    `/donations/${encodeURIComponent(donationId)}/receive`,
    {
      method: "POST",
      body: notes ? { notes } : {},
      requireAuth: true,
      idempotencyKey,
    }
  );
  return data.donation;
}

export async function cancelDonation(
  donationId: string,
  reason?: string,
  idempotencyKey?: string
): Promise<DonationItem> {
  const data = await apiRequest<{ donation: DonationItem }>(
    `/donations/${encodeURIComponent(donationId)}/cancel`,
    {
      method: "POST",
      body: reason ? { reason } : {},
      requireAuth: true,
      idempotencyKey,
    }
  );
  return data.donation;
}

// ============================================================================
// Phase 2: Shelters, Matching, Allocation Runs, Delivery Tasks & Confirmation
// ============================================================================

export async function listShelterRequests(params?: {
  status?: ShelterRequestStatus;
  itemType?: BlanketType;
  zone?: string;
}): Promise<ShelterRequestItem[]> {
  const qs = new URLSearchParams();
  if (params?.status) qs.set("status", params.status);
  if (params?.itemType) qs.set("item_type", params.itemType);
  if (params?.zone?.trim()) qs.set("zone", params.zone.trim());
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  const data = await apiRequest<{ requests: ShelterRequestItem[] }>(
    `/shelters/requests${suffix}`,
    { requireAuth: true }
  );
  return data.requests;
}

export async function listMyShelterRequests(
  status?: ShelterRequestStatus
): Promise<ShelterRequestItem[]> {
  const suffix = status ? `?status=${encodeURIComponent(status)}` : "";
  const data = await apiRequest<{ requests: ShelterRequestItem[] }>(
    `/shelters/requests/my${suffix}`,
    { requireAuth: true }
  );
  return data.requests;
}

export async function createShelterRequest(
  payload: CreateShelterRequestPayload,
  idempotencyKey?: string
): Promise<ShelterRequestItem> {
  const data = await apiRequest<{ request: ShelterRequestItem }>("/shelters/requests", {
    method: "POST",
    body: payload,
    requireAuth: true,
    idempotencyKey,
  });
  return data.request;
}

export async function updateShelterRequest(
  shelterId: string,
  requestId: string,
  payload: UpdateShelterRequestPayload
): Promise<ShelterRequestItem> {
  const data = await apiRequest<{ request: ShelterRequestItem }>(
    `/shelters/${encodeURIComponent(shelterId)}/requests/${encodeURIComponent(requestId)}`,
    {
      method: "PATCH",
      body: payload,
      requireAuth: true,
    }
  );
  return data.request;
}

export async function reduceShelterRequest(
  shelterId: string,
  requestId: string,
  newRequestedQty: number,
  reason?: string,
  idempotencyKey?: string
): Promise<{ request: ShelterRequestItem; released_qty: number }> {
  return apiRequest(
    `/shelters/${encodeURIComponent(shelterId)}/requests/${encodeURIComponent(requestId)}/reduce`,
    {
      method: "POST",
      body: {
        new_requested_qty: newRequestedQty,
        ...(reason?.trim() ? { reason: reason.trim() } : {}),
      },
      requireAuth: true,
      idempotencyKey,
    }
  );
}

export function recommendMatches(
  shelterId: string,
  requestId: string
): Promise<MatchRecommendResponse> {
  return apiRequest<MatchRecommendResponse>("/matching/recommend", {
    method: "POST",
    body: { shelter_id: shelterId, request_id: requestId },
    requireAuth: true,
  });
}

export async function createAllocationRun(
  steps: AllocationStepInput[],
  idempotencyKey?: string
): Promise<AllocationRun> {
  const data = await apiRequest<{ run: AllocationRun }>("/allocation-runs", {
    method: "POST",
    body: { steps },
    requireAuth: true,
    idempotencyKey,
  });
  return data.run;
}

export async function getAllocationRun(runId: string): Promise<AllocationRun> {
  const data = await apiRequest<{ run: AllocationRun }>(
    `/allocation-runs/${encodeURIComponent(runId)}`,
    { requireAuth: true }
  );
  return data.run;
}

export async function retryAllocationRun(
  runId: string,
  idempotencyKey?: string
): Promise<AllocationRun> {
  const data = await apiRequest<{ run: AllocationRun }>(
    `/allocation-runs/${encodeURIComponent(runId)}/retry`,
    {
      method: "POST",
      body: {},
      requireAuth: true,
      idempotencyKey,
    }
  );
  return data.run;
}

export function getAllocation(allocationId: string): Promise<AllocationDetailResponse> {
  return apiRequest<AllocationDetailResponse>(
    `/allocations/${encodeURIComponent(allocationId)}`,
    { requireAuth: true }
  );
}

export async function listTasks(params?: {
  mine?: boolean;
  status?: DeliveryTaskStatus;
}): Promise<DeliveryTaskItem[]> {
  const qs = new URLSearchParams();
  if (params?.mine) qs.set("mine", "true");
  if (params?.status) qs.set("status", params.status);
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  const data = await apiRequest<{ tasks: DeliveryTaskItem[] }>(`/tasks${suffix}`, {
    requireAuth: true,
  });
  return data.tasks;
}

export function splitTask(
  allocationId: string,
  taskId: string,
  quantities: number[],
  idempotencyKey?: string
): Promise<{ parent_task: DeliveryTaskItem; children: DeliveryTaskItem[] }> {
  return apiRequest(
    `/allocations/${encodeURIComponent(allocationId)}/tasks/${encodeURIComponent(taskId)}/split`,
    {
      method: "POST",
      body: { quantities },
      requireAuth: true,
      idempotencyKey,
    }
  );
}

export async function releaseTask(
  allocationId: string,
  taskId: string,
  reason?: string,
  idempotencyKey?: string
): Promise<DeliveryTaskItem> {
  const data = await apiRequest<{ task: DeliveryTaskItem }>(
    `/allocations/${encodeURIComponent(allocationId)}/tasks/${encodeURIComponent(taskId)}/release`,
    {
      method: "POST",
      body: reason?.trim() ? { reason: reason.trim() } : {},
      requireAuth: true,
      idempotencyKey,
    }
  );
  return data.task;
}

export async function cancelTask(
  allocationId: string,
  taskId: string,
  reason?: string,
  idempotencyKey?: string
): Promise<DeliveryTaskItem> {
  const data = await apiRequest<{ task: DeliveryTaskItem }>(
    `/allocations/${encodeURIComponent(allocationId)}/tasks/${encodeURIComponent(taskId)}/cancel`,
    {
      method: "POST",
      body: reason?.trim() ? { reason: reason.trim() } : {},
      requireAuth: true,
      idempotencyKey,
    }
  );
  return data.task;
}

export async function claimTask(
  allocationId: string,
  taskId: string,
  idempotencyKey?: string
): Promise<DeliveryTaskItem> {
  const data = await apiRequest<{ task: DeliveryTaskItem }>(
    `/allocations/${encodeURIComponent(allocationId)}/tasks/${encodeURIComponent(taskId)}/claim`,
    {
      method: "POST",
      body: {},
      requireAuth: true,
      idempotencyKey,
    }
  );
  return data.task;
}

export async function unclaimTask(
  allocationId: string,
  taskId: string,
  idempotencyKey?: string
): Promise<DeliveryTaskItem> {
  const data = await apiRequest<{ task: DeliveryTaskItem }>(
    `/allocations/${encodeURIComponent(allocationId)}/tasks/${encodeURIComponent(taskId)}/unclaim`,
    {
      method: "POST",
      body: {},
      requireAuth: true,
      idempotencyKey,
    }
  );
  return data.task;
}

export async function pickupTask(
  allocationId: string,
  taskId: string,
  idempotencyKey?: string
): Promise<DeliveryTaskItem> {
  const data = await apiRequest<{ task: DeliveryTaskItem }>(
    `/allocations/${encodeURIComponent(allocationId)}/tasks/${encodeURIComponent(taskId)}/pickup`,
    {
      method: "POST",
      body: {},
      requireAuth: true,
      idempotencyKey,
    }
  );
  return data.task;
}

export async function requestProofUploadUrl(
  allocationId: string,
  taskId: string,
  contentType: string,
  fileSizeBytes?: number
): Promise<ProofUploadUrlResponse> {
  return apiRequest<ProofUploadUrlResponse>(
    `/allocations/${encodeURIComponent(allocationId)}/tasks/${encodeURIComponent(taskId)}/proof-url`,
    {
      method: "POST",
      body: {
        content_type: contentType,
        ...(fileSizeBytes !== undefined ? { file_size_bytes: fileSizeBytes } : {}),
      },
      requireAuth: true,
    }
  );
}

export async function uploadProofToS3(
  uploadUrl: string,
  file: File
): Promise<void> {
  const res = await fetch(uploadUrl, {
    method: "PUT",
    headers: {
      "Content-Type": file.type,
    },
    body: file,
  });
  if (!res.ok) {
    throw new ApiError(
      `Proof image upload failed with status ${res.status}.`,
      res.status,
      "S3_UPLOAD_FAILED"
    );
  }
}

export async function deliverTask(
  allocationId: string,
  taskId: string,
  notes?: string,
  proofS3Key?: string,
  idempotencyKey?: string
): Promise<DeliveryTaskItem> {
  const payload: Record<string, string> = {};
  if (notes?.trim()) {
    payload.notes = notes.trim();
  }
  if (proofS3Key?.trim()) {
    payload.proof_s3_key = proofS3Key.trim();
  }
  const data = await apiRequest<{ task: DeliveryTaskItem }>(
    `/allocations/${encodeURIComponent(allocationId)}/tasks/${encodeURIComponent(taskId)}/deliver`,
    {
      method: "POST",
      body: payload,
      requireAuth: true,
      idempotencyKey,
    }
  );
  return data.task;
}

export async function queryAuditEvents(params: {
  entityKey?: string;
  actorId?: string;
  eventType?: string;
  limit?: number;
  cursor?: string | null;
}): Promise<AuditEventsResponse> {
  const qs = new URLSearchParams();
  if (params.entityKey?.trim()) qs.set("entity_key", params.entityKey.trim());
  if (params.actorId?.trim()) qs.set("actor_id", params.actorId.trim());
  if (params.eventType?.trim()) qs.set("event_type", params.eventType.trim());
  if (params.limit) qs.set("limit", String(params.limit));
  if (params.cursor) qs.set("cursor", params.cursor);

  return apiRequest<AuditEventsResponse>(`/audit-events?${qs.toString()}`, {
    requireAuth: true,
  });
}
