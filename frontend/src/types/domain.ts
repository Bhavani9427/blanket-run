export type UserRole =
  | "Donor"
  | "Requester"
  | "CentreManager"
  | "Volunteer"
  | "Admin";

export type BlanketType =
  | "HEAVY_WOOL"
  | "THERMAL_FLEECE"
  | "QUILT"
  | "KIDS_BLANKET";

export type CentreStatus = "ACTIVE" | "INACTIVE";

export type DonationStatus = "PLEDGED" | "RECEIVED" | "CANCELLED";

export type UrgencyLevel = "CRITICAL" | "HIGH" | "MEDIUM" | "LOW";

export type ShelterRequestStatus = "OPEN" | "FULFILLED" | "CANCELLED";

export type DeliveryTaskStatus =
  | "OPEN_FOR_CLAIM"
  | "SPLIT"
  | "CLAIMED"
  | "IN_TRANSIT"
  | "DELIVERED"
  | "RELEASED"
  | "CANCELLED";

export interface HealthResponse {
  status: string;
  service: string;
  region: string;
  environment?: string;
  phase?: string;
}

export interface CentreSummary {
  centre_id: string;
  centre_name: string;
  zone: string;
  address: string;
  lat: number;
  lng: number;
  status: CentreStatus;
  created_at?: string;
  updated_at?: string;
}

export interface AdminCentreSummary extends CentreSummary {
  assigned_manager_ids: string[];
}

export interface CentreInventoryRow {
  item_type: BlanketType;
  total_received_qty?: number;
  available_qty: number;
  reserved_qty: number;
  in_transit_qty?: number;
  delivered_qty?: number;
  updated_at?: string;
}

export interface CentreDetailResponse {
  centre: CentreSummary;
  inventory: CentreInventoryRow[];
}

export interface DonationItem {
  donation_id: string;
  donor_id: string;
  donor_email: string;
  centre_id: string;
  centre_name: string;
  item_type: BlanketType;
  quantity: number;
  status: DonationStatus;
  created_at: string;
  updated_at: string;
  notes?: string;
  received_at?: string;
  received_by?: string;
  cancelled_at?: string;
  cancelled_by?: string;
}

export interface MeResponse {
  sub: string;
  email: string;
  groups: UserRole[];
  primary_role: UserRole | "Unassigned";
  assigned_centres: CentreSummary[];
}

export interface CreateCentrePayload {
  centre_name: string;
  zone: string;
  address: string;
  lat: number;
  lng: number;
  status?: CentreStatus;
  assigned_manager_ids?: string[];
}

export interface UpdateCentrePayload {
  centre_name?: string;
  zone?: string;
  address?: string;
  lat?: number;
  lng?: number;
  status?: CentreStatus;
  assigned_manager_ids?: string[];
}

export interface CreateDonationPayload {
  centre_id: string;
  item_type: BlanketType;
  quantity: number;
  notes?: string;
}

export interface ShelterRequestItem {
  shelter_id: string;
  request_id: string;
  shelter_name: string;
  zone: string;
  lat: number;
  lng: number;
  item_type: BlanketType;
  urgency: UrgencyLevel;
  open_status: ShelterRequestStatus;
  requested_qty: number;
  remaining_qty: number;
  allocated_qty: number;
  in_transit_qty: number;
  delivered_qty: number;
  created_by: string;
  created_at: string;
  updated_at: string;
  notes?: string;
}

export interface CreateShelterRequestPayload {
  shelter_id?: string;
  shelter_name: string;
  zone: string;
  lat: number;
  lng: number;
  item_type: BlanketType;
  requested_qty: number;
  urgency: UrgencyLevel;
  notes?: string;
}

export interface UpdateShelterRequestPayload {
  requested_qty?: number;
  urgency?: UrgencyLevel;
  notes?: string;
}

export interface MatchRecommendation {
  centre_id: string;
  centre_name: string;
  zone: string;
  item_type: BlanketType;
  available_qty: number;
  suggested_qty: number;
  distance_km: number;
  score: number;
  score_breakdown: {
    urgency_score: number;
    coverage_score: number;
    distance_penalty: number;
  };
}

export interface MatchRecommendResponse {
  item_type: BlanketType;
  urgency: UrgencyLevel;
  needed_qty: number;
  covered_qty: number;
  uncovered_qty: number;
  recommendations: MatchRecommendation[];
}

export interface AllocationStepInput {
  centre_id: string;
  shelter_id: string;
  request_id: string;
  item_type: BlanketType;
  quantity: number;
}

export interface AllocationStepOutcome extends AllocationStepInput {
  status: "COMMITTED" | "FAILED";
  allocation_id?: string;
  task_id?: string;
  error_code?: string;
  retryable?: boolean;
}

export interface AllocationRun {
  run_id: string;
  status: "COMPLETED" | "PARTIAL" | "FAILED";
  total_steps: number;
  committed_steps: number;
  failed_steps: number;
  steps: AllocationStepOutcome[];
  created_by: string;
  created_at: string;
  updated_at: string;
}

export interface AllocationHeader {
  allocation_id: string;
  run_id: string;
  centre_id: string;
  shelter_id: string;
  request_id: string;
  item_type: BlanketType;
  allocated_qty: number;
  open_task_qty: number;
  claimed_task_qty: number;
  in_transit_qty: number;
  delivered_qty: number;
  released_qty: number;
  cancelled_qty: number;
  status: string;
  created_at: string;
  updated_at: string;
}

export interface DeliveryTaskItem {
  allocation_id: string;
  task_id: string;
  centre_id: string;
  shelter_id: string;
  request_id: string;
  item_type: BlanketType;
  quantity: number;
  task_status: DeliveryTaskStatus;
  parent_task_id?: string | null;
  child_task_ids: string[];
  volunteer_id?: string;
  claimed_at?: string;
  picked_up_at?: string;
  delivered_at?: string;
  proof_s3_key?: string;
  created_at: string;
  updated_at: string;
}

export interface AllocationDetailResponse {
  allocation: AllocationHeader;
  tasks: DeliveryTaskItem[];
}

export interface ProofUploadUrlResponse {
  upload_url: string;
  proof_s3_key: string;
  expires_in: number;
  content_type: string;
}

export interface AuditEventItem {
  entity_key: string;
  event_sk: string;
  event_id: string;
  event_type: string;
  actor_id: string;
  actor_role: string;
  correlation_id: string;
  created_at: string;
  reason?: string;
  before_state?: Record<string, unknown>;
  after_state?: Record<string, unknown>;
}

export interface AuditEventsResponse {
  events: AuditEventItem[];
  next_cursor: string | null;
}
