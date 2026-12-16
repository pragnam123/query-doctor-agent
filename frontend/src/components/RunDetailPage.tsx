import { useState } from 'react';
import { RunDetail, decideProposal } from '../api';

interface Props {
  run: RunDetail | null;
  onRefreshRun: (runId: string) => Promise<void>;
  onStatusMessage: (msg: string) => void;
}

export function statusBadge(status: string) {
  if (status === 'APPLIED' || status === 'APPROVED') {
    return <span className="badge badge-good">[OK] {status}</span>;
  }
  if (status === 'PROPOSED' || status === 'PENDING') {
    return <span className="badge badge-warn">[PENDING] {status}</span>;
  }
  if (status === 'REJECTED' || status === 'FAILED' || status === 'EXPIRED' || status === 'REJECTED_INPUT') {
    return <span className="badge badge-bad">[BLOCKED] {status}</span>;
  }
  return <span className="badge badge-neutral">[INFO] {status}</span>;
}

export function RunDetailPage({ run, onRefreshRun, onStatusMessage }: Props) {
  const [token, setToken] = useState('');
  const [approverId, setApproverId] = useState('reviewer-1');
  const [comment, setComment] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  if (!run) {
    return (
      <section className="card">
        <h1>Agent Run &amp; Proposal Review</h1>
        <p className="help-text">
          Submit a query first or select an existing run from Run History to inspect steps and proposals.
        </p>
      </section>
    );
  }

  const prop = run.proposal;
  const approval = run.approval;
  const beforeMs = prop?.before_execution_ms ?? 0;
  const afterMs = approval?.after_execution_ms ?? null;
  const maxMs = Math.max(beforeMs, afterMs ?? 0, 1);

  async function handleDecision(action: 'approve' | 'reject') {
    if (!prop) return;
    setError(null);
    if (!token.trim()) {
      setError('Approver token is required.');
      return;
    }
    if (comment.trim().length < 3) {
      setError('A review comment (at least 3 characters) is required.');
      return;
    }

    setBusy(true);
    try {
      await decideProposal(prop.id, action, token.trim(), approverId.trim(), comment.trim());
      await onRefreshRun(run!.id);
      onStatusMessage(
        action === 'approve'
          ? 'Proposal approved, index created in sandbox, and before/after measurements updated.'
          : 'Proposal rejected and logged in audit trail.',
      );
      setComment('');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Decision failed.');
    } finally {
      setBusy(false);
    }
  }

  return (
    <div>
      <section className="card" aria-labelledby="run-overview-heading">
        <div style={{ display: 'flex', justifyContent: 'space-between', flexWrap: 'wrap', gap: '0.5rem' }}>
          <h1 id="run-overview-heading">Agent Run Inspection</h1>
          <div>{statusBadge(run.status)}</div>
        </div>

        <p className="help-text">
          Run ID: <code>{run.id}</code> | Model: <code>{run.model_name}</code> | Duration:{' '}
          <strong>{run.duration_ms !== null ? `${run.duration_ms.toFixed(1)} ms` : '—'}</strong> |
          Tokens: <strong>{run.total_tokens}</strong>
        </p>

        <h2>Submitted Query</h2>
        <pre className="code-block">{run.sql_text}</pre>

        <h2>Diagnosis</h2>
        <p>{run.diagnosis || 'Pending diagnosis.'}</p>
        {run.evidence_summary && <p className="help-text">{run.evidence_summary}</p>}
      </section>

      <section className="card" aria-labelledby="steps-heading">
        <h2 id="steps-heading">Agent Execution Steps ({run.steps.length})</h2>
        <ol className="step-list">
          {run.steps.map((step) => (
            <li key={step.id} className="step-item">
              <div className="step-head">
                <span>
                  Step {step.step_number}: {step.step_type}
                  {step.tool_name ? ` — ${step.tool_name}` : ''}
                </span>
                <span>{step.duration_ms !== null ? `${step.duration_ms.toFixed(1)} ms` : ''}</span>
              </div>
              <details style={{ marginTop: '0.45rem' }}>
                <summary>Inspect step input &amp; output JSON</summary>
                <pre className="code-block" style={{ marginTop: '0.4rem' }}>
                  {JSON.stringify(
                    { input: step.tool_input, output: step.tool_output },
                    null,
                    2,
                  )}
                </pre>
              </details>
            </li>
          ))}
        </ol>
      </section>

      {prop && (
        <section className="card" aria-labelledby="proposal-heading">
          <div style={{ display: 'flex', justifyContent: 'space-between', flexWrap: 'wrap', gap: '0.5rem' }}>
            <h2 id="proposal-heading">Structured Index Proposal</h2>
            <div>{statusBadge(prop.status)}</div>
          </div>

          <p>
            <strong>Table:</strong> <code>{prop.table_name}</code> |{' '}
            <strong>Columns:</strong>{' '}
            <code>
              {prop.columns.map((c, idx) => `${c} ${prop.sort_orders[idx] || 'ASC'}`).join(', ')}
            </code>
          </p>
          <p>
            <strong>Reason:</strong> {prop.reason}
          </p>
          <p>
            <strong>Cited Notes:</strong> {prop.cited_notes.join(', ')}
          </p>
          <p className="help-text">Expires at: {new Date(prop.expires_at).toLocaleString()}</p>

          <h3>Server-Built DDL Preview (Never Executed by LLM)</h3>
          <pre className="code-block">{prop.ddl_preview}</pre>

          {prop.status === 'PENDING' && (
            <div style={{ marginTop: '1rem', borderTop: '1px solid var(--border)', paddingTop: '1rem' }}>
              <h3>Human Approval Gate</h3>
              <div className="form-grid">
                <div>
                  <label htmlFor="approverId">Approver ID</label>
                  <input
                    id="approverId"
                    type="text"
                    value={approverId}
                    onChange={(e) => setApproverId(e.target.value)}
                  />
                </div>
                <div>
                  <label htmlFor="approverToken">Approver Token</label>
                  <input
                    id="approverToken"
                    type="password"
                    value={token}
                    onChange={(e) => setToken(e.target.value)}
                    placeholder="Enter APPROVER_TOKEN"
                    autoComplete="off"
                  />
                </div>
              </div>

              <label htmlFor="decisionComment">Review Comment (Required)</label>
              <textarea
                id="decisionComment"
                rows={3}
                value={comment}
                onChange={(e) => setComment(e.target.value)}
                placeholder="Explain why you approve or reject creating this index in sandbox."
                required
              />

              <div className="btn-row">
                <button
                  type="button"
                  className="btn-primary"
                  disabled={busy}
                  onClick={() => handleDecision('approve')}
                >
                  {busy ? 'Applying...' : 'Approve & Apply Index'}
                </button>
                <button
                  type="button"
                  className="btn-danger"
                  disabled={busy}
                  onClick={() => handleDecision('reject')}
                >
                  Reject Proposal
                </button>
              </div>

              {error && (
                <div className="alert-error" role="alert">
                  <strong>Approval Error:</strong> {error}
                </div>
              )}
            </div>
          )}
        </section>
      )}

      {prop && approval && (
        <section className="card" aria-labelledby="before-after-heading">
          <h2 id="before-after-heading">Before / After Verification</h2>
          <p>
            <strong>Decision:</strong> {statusBadge(approval.decision)} by{' '}
            <code>{approval.approver_id}</code> — &ldquo;{approval.comment}&rdquo;
          </p>

          {approval.decision === 'APPROVED' && afterMs !== null && (
            <div className="bar-wrap">
              <div>
                <strong>Before Index:</strong> {beforeMs.toFixed(2)} ms
                <div className="bar-track" aria-hidden="true">
                  <div
                    className="bar-before"
                    style={{ width: `${Math.max(4, (beforeMs / maxMs) * 100)}%` }}
                  />
                </div>
              </div>

              <div>
                <strong>After Index (<code>{approval.applied_index_name}</code>):</strong>{' '}
                {afterMs.toFixed(2)} ms (
                <strong>{(beforeMs / Math.max(afterMs, 0.01)).toFixed(1)}x faster</strong>)
                <div className="bar-track" aria-hidden="true">
                  <div
                    className="bar-after"
                    style={{ width: `${Math.max(4, (afterMs / maxMs) * 100)}%` }}
                  />
                </div>
              </div>
            </div>
          )}
        </section>
      )}
    </div>
  );
}
