export interface Lookup { code: string; label: string; description?: string | null; sort_order?: number; active: boolean }
export interface Severity extends Lookup { rank: number; color: string; sla_days: number | null }
export interface Status extends Lookup { is_open: boolean; is_closed: boolean; is_initial: boolean; color: string }
export interface Transition {
  id: number; from_status: string; to_status: string; label: string | null; permission: string | null;
  requires_reason: boolean; requires_evidence: boolean; requires_approval?: boolean; requires_expiry?: boolean;
}
export interface Tag { id: number; code: string; label: string; color: string; description?: string | null; active: boolean }
export interface InitiativeRef {
  id: number; code: string; name: string; color: string; priority: number;
  target_date?: string | null; note?: string | null; active?: boolean; sort_order?: number;
  status?: 'active' | 'complete'; owner?: string | null;
  owners?: { user_id: string; display_name: string }[];
}
export interface InitiativeLink { label: string; url: string }
export interface Initiative extends InitiativeRef {
  note: string | null; links?: InitiativeLink[];
  priority_label: string; target_date: string | null; active: boolean; sort_order: number;
  status: 'active' | 'complete'; owners: { user_id: string; display_name: string }[];
  owner: string | null; owner_name?: string | null; mine?: boolean; stream_id?: number | null; can_manage?: boolean; can_edit?: boolean;
  can_complete?: boolean; complete_blocked_reason?: string | null;
  rows?: { total: number; unprioritised: number; not_started: number; in_progress: number; blocked: number; signoff: number; verify?: number; done: number };
  open_count: number; overdue_count: number; total_count: number;
  /** Board card facts: rows with a SWCI, distinct SWCIs, rows without one, crews, open rows past due, next due, last row change. */
  facts?: { swci_rows: number; swcis: number; no_swci: number; crews: number; overdue: number; next_due: string | null; last_activity: string | null };
  created_at?: string | null; created_by?: string | null;
  archived_at?: string | null; archived_by?: string | null;
  updated_at?: string; updated_by?: string; version: number;
  risks?: InitiativeRisk[];
}
export interface InitiativeRisk {
  id: number; risk_key: string; title: string; severity_code: string; status_code: string;
  due_date: string | null; remediation_owner: string | null; is_overdue: boolean; days_to_due: number | null;
}
export type DataType = 'text' | 'number' | 'date' | 'boolean' | 'dropdown' | 'multiselect' | 'url' | 'user';
export interface Option { value: string; label?: string; color?: string }
export interface FieldDef {
  id: number; entity: 'risk' | 'application'; key: string; label: string; help_text: string | null;
  data_type: DataType; required: boolean; default_value: unknown;
  validation: { min?: number; max?: number; max_length?: number; regex?: string; regex_message?: string };
  options: Option[]; categories: string[] | null; sort_order: number;
  searchable: boolean; filterable: boolean; show_in_grid: boolean; active: boolean; version: number;
}
export interface Meta {
  categories: Lookup[]; severities: Severity[]; statuses: Status[]; transitions: Transition[];
  tags: Tag[]; initiatives: InitiativeRef[]; fields: FieldDef[]; roles: string[]; permissions: string[];
  lists: Record<string, ValueList>;
  teams: TeamRef[];
  policy: { require_reason_on_due_date_extension: boolean; due_windows: number[] };
  directory?: { provider: string; configured: boolean; label: string; message: string };
}
export interface Me { user_id: string; display_name: string; roles: string[]; role: string | null; permissions: string[];
  streams?: { id: number; name: string; color: string | null }[]; stream?: number | null; sees_all_streams?: boolean;
  features: { risks: boolean }; leads_stream: boolean; leads_swci: boolean; can_rank?: boolean; can_report?: boolean; mail?: { on: boolean; initiative: boolean; work: boolean };
  /** People to try Lego as; null unless the server runs with dev sign-in. */
  view_as: { user_id: string; display_name: string; role: string; is_default: boolean; streams?: string[] }[] | null;
  /** The caller's own crews; sees_crews: any crew they may look at (theirs or their streams'). */
  crews?: { id: number; name: string; stream_id: number; role: 'crew_lead' | 'member' }[]; sees_crews?: boolean;
  /** Password sign-in is on: show Sign out and Change password. */
  signed_in_with_password?: boolean; support?: string; can_act_as?: string[]; admin_of?: number[]; viewed_by?: string | null }
export interface AppUser { id: number; user_id: string; display_name: string; email: string | null; role: 'admin' | 'user' | 'swci_lead' | 'risk_member' | 'crew'; extra_roles?: ('admin' | 'risk_member')[]; active: boolean;
  login_name: string | null; password_set: boolean; password_set_at: string | null; locked: boolean; streams?: { id: number; name: string; color: string | null; role: string; admin?: boolean }[]; crews?: { id: number; name: string; color: string | null; role: 'crew_lead' | 'member'; stream_id: number }[]; last_seen_at: string | null; created_at: string; created_by: string; updated_at: string; updated_by: string; version: number }

export interface AppRef { id: number; swci: string; name: string; owner: string | null; is_primary: boolean }
export interface Risk {
  id: number; risk_key: string; title: string; description: string | null;
  category_code: string; severity_code: string; status_code: string;
  risk_owner: string | null; remediation_owner: string | null; remediation_plan: string | null;
  due_date: string | null; source_ref: string | null; closed_at: string | null;
  created_at: string; created_by: string; updated_at: string; updated_by: string; version: number;
  attributes: Record<string, any>; applications: AppRef[]; tags: string[]; initiatives: InitiativeRef[];
  assigned_team_id: number | null; team: TeamRef | null;
  is_open: boolean; is_overdue: boolean; days_to_due: number | null;
  allowed_transitions?: AllowedTransition[]; can_edit?: boolean; can_archive?: boolean;
  archived_at?: string | null; archived_by?: string | null;
  likelihood: number | null; impact: number | null; inherent_score: number | null;
  residual_likelihood: number | null; residual_impact: number | null; residual_score: number | null;
  accepted_until: string | null; pending_approval?: PendingApproval | null;
}
export interface AllowedTransition { to_status: string; label: string; requires_reason: boolean; requires_evidence: boolean; requires_approval?: boolean; requires_expiry?: boolean; color: string }
export interface PendingApproval {
  id: number; from_status: string; to_status: string; requested_by: string; requested_at: string; approver: string;
  reason: string | null; evidence: string | null; expires_on: string | null; can_decide: boolean; can_cancel: boolean;
}
export interface Approval extends Omit<PendingApproval, "can_decide" | "can_cancel"> {
  risk_id: number; risk_key: string; risk_title: string; status: "pending" | "approved" | "rejected" | "cancelled";
  decided_by: string | null; decided_at: string | null; decision_note: string | null; severity_code?: string;
}
export interface InboxItem { id: number; kind: string; risk_id: number | null; risk_key: string | null; title: string; body: string | null; actor: string | null; created_at: string; read: boolean }
export interface MatrixCell { likelihood: number; impact: number; count: number }
export interface Page<T> { items: T[]; total: number; page: number; page_size: number }
export interface Application {
  id: number; swci: string; name: string; description: string | null; owner: string | null;
  engineering_team: string | null; business_area: string | null; region: string | null;
  criticality: string | null; lifecycle: string; stream_id?: number | null; crew_id?: number | null; crew?: string | null; attributes: Record<string, any>; version: number;
  created_at: string; updated_at: string; updated_by: string;
  open_risks?: number; overdue_risks?: number; high_risks?: number; total_risks?: number; can_edit?: boolean;
}
export interface Bucket { key: string | null; label: string; color: string | null; count: number }
export interface Summary {
  as_of: string;
  kpis: {
    total: number; open: number; overdue: number; unassigned: number; no_due_date: number; closed_30d: number;
    avg_days_to_close: number | null; applications?: number; applications_with_open?: number;
    by_top_severity: { code: string; label: string; color: string; open: number }[];
    due_windows: { days: number; count: number }[];
    scored_open?: number; high_inherent?: number; high_residual?: number; accepted?: number; acceptances_ending_30d?: number;
  };
  by_severity: Bucket[]; by_status: Bucket[]; by_category: Bucket[]; by_owner: Bucket[]; by_team?: (Omit<Bucket, 'key'> & { key: any })[];
  aging: { label: string; count: number }[]; overdue_aging: { label: string; count: number }[];
  trend: { month: string; raised: number; closed: number; open: number; overdue: number }[];
  scoring?: { inherent: MatrixCell[]; residual: MatrixCell[] };
  upcoming: { id: number; risk_key: string; title: string; severity_code: string; status_code: string;
    due_date: string; days_to_due: number; remediation_owner: string | null }[];
  by_application?: {
    applications: { id: number; swci: string; name: string; open: number; overdue: number }[];
    severities: { code: string; label: string; color: string }[];
    cells: { application_id: number; severity_code: string; count: number }[];
  };
}
export interface AuditEvent {
  id: number; at: string; actor: string; action: string;
  changes: { field: string; old: any; new: any }[]; reason: string | null;
}
export interface Comment { id: number; body: string; kind: 'comment' | 'evidence'; created_at: string; created_by: string }

export interface EvidenceItem {
  id: number;
  risk_id: number;
  kind: 'link' | 'file';
  label: string;
  url: string | null;
  file_name: string | null;
  content_type: string | null;
  size_bytes: number | null;
  created_at: string;
  created_by: string;
  download_path: string | null;
}
export interface SavedView { id: number; name: string; shared: boolean; mine: boolean; owner: string; definition: any }

export interface ValueListItem { id: number; value: string; label: string; color: string | null; sort_order: number; active: boolean }
export interface ValueList { key: string; label: string; description: string | null; strict: boolean; system: boolean; items: ValueListItem[] }

export interface TeamRef { id: number; code: string; name: string; color: string | null; active?: boolean }
export interface TeamMember { user_id: string; display_name: string; role: 'member' | 'risk_lead' | 'stream_lead'; admin?: boolean; level?: string | null }
export interface Team extends TeamRef { description: string | null; email: string | null; active: boolean; members: TeamMember[]; risk_count: number; swci_count?: number; initiative_count?: number; version: number }
