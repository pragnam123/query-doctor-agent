export interface AgentStep {
  id: number;
  step_number: number;
  step_type: string;
  tool_name: string | null;
  tool_input: Record<string, unknown> | null;
  tool_output: Record<string, unknown> | null;
  duration_ms: number | null;
  created_at: string;
}

export interface Proposal {
  id: string;
  table_name: string;
  columns: string[];
  sort_orders: string[];
  ddl_preview: string;
  reason: string;
  evidence: Record<string, unknown>;
  cited_notes: string[];
  before_execution_ms: number;
  before_plan: Record<string, unknown>;
  status: string;
  created_at: string;
  expires_at: string;
}

export interface Approval {
  id: number;
  decision: string;
  approver_id: string;
  comment: string;
  applied_index_name: string | null;
  after_execution_ms: number | null;
  after_plan: Record<string, unknown> | null;
  created_at: string;
}

export interface AuditEntry {
  id: number;
  event_type: string;
  actor: string;
  details: Record<string, unknown>;
  created_at: string;
}

export interface RunDetail {
  id: string;
  sql_text: string;
  status: string;
  diagnosis: string | null;
  evidence_summary: string | null;
  model_name: string;
  prompt_tokens: number;
  completion_tokens: number;
  total_tokens: number;
  duration_ms: number | null;
  error_message: string | null;
  created_at: string;
  finished_at: string | null;
  steps: AgentStep[];
  proposal: Proposal | null;
  approval: Approval | null;
  audit_log: AuditEntry[];
}

export interface RunSummary {
  id: string;
  sql_text: string;
  status: string;
  model_name: string;
  duration_ms: number | null;
  total_tokens: number;
  created_at: string;
  proposal_status: string | null;
  before_execution_ms: number | null;
  after_execution_ms: number | null;
}

async function parseJsonOrError(res: Response) {
  const text = await res.text();
  const data = text ? JSON.parse(text) : {};
  if (!res.ok) {
    throw new Error(data.detail || `Request failed with status ${res.status}`);
  }
  return data;
}

export async function submitRun(sql: string): Promise<RunDetail> {
  const res = await fetch('/api/runs', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ sql }),
  });
  return parseJsonOrError(res);
}

export async function listRuns(): Promise<RunSummary[]> {
  const res = await fetch('/api/runs');
  return parseJsonOrError(res);
}

export async function getRun(runId: string): Promise<RunDetail> {
  const res = await fetch(`/api/runs/${encodeURIComponent(runId)}`);
  return parseJsonOrError(res);
}

export async function decideProposal(
  proposalId: string,
  action: 'approve' | 'reject',
  token: string,
  approverId: string,
  comment: string,
): Promise<Record<string, unknown>> {
  const res = await fetch(`/api/proposals/${encodeURIComponent(proposalId)}/${action}`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      Authorization: `Bearer ${token}`,
      'X-Approver-Id': approverId || 'approver',
    },
    body: JSON.stringify({ comment }),
  });
  return parseJsonOrError(res);
}
