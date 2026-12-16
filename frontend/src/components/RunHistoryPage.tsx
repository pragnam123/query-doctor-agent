import { RunSummary } from '../api';
import { statusBadge } from './RunDetailPage';

interface Props {
  runs: RunSummary[];
  loading: boolean;
  onSelectRun: (runId: string) => void;
  onRefresh: () => void;
}

export function RunHistoryPage({ runs, loading, onSelectRun, onRefresh }: Props) {
  return (
    <section className="card" aria-labelledby="history-heading">
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: '1rem' }}>
        <h1 id="history-heading">Run History</h1>
        <button type="button" className="btn-secondary" onClick={onRefresh} disabled={loading}>
          {loading ? 'Refreshing...' : 'Refresh History'}
        </button>
      </div>

      {runs.length === 0 ? (
        <p className="help-text">No agent runs recorded yet. Submit a query to begin.</p>
      ) : (
        <div style={{ overflowX: 'auto' }}>
          <table>
            <thead>
              <tr>
                <th scope="col">Status</th>
                <th scope="col">SQL Query</th>
                <th scope="col">Proposal</th>
                <th scope="col">Before / After</th>
                <th scope="col">Action</th>
              </tr>
            </thead>
            <tbody>
              {runs.map((r) => (
                <tr key={r.id}>
                  <td>{statusBadge(r.status)}</td>
                  <td>
                    <code>{r.sql_text.slice(0, 90)}{r.sql_text.length > 90 ? '...' : ''}</code>
                  </td>
                  <td>{r.proposal_status ? statusBadge(r.proposal_status) : 'None'}</td>
                  <td>
                    {r.before_execution_ms !== null
                      ? `${r.before_execution_ms.toFixed(2)} ms -> ${
                          r.after_execution_ms !== null
                            ? `${r.after_execution_ms.toFixed(2)} ms`
                            : 'pending'
                        }`
                      : '—'}
                  </td>
                  <td>
                    <button
                      type="button"
                      className="btn-secondary"
                      onClick={() => onSelectRun(r.id)}
                    >
                      Inspect Run
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
