import { useEffect, useState } from 'react';
import { RunDetail, RunSummary, getRun, listRuns } from './api';
import { RunDetailPage } from './components/RunDetailPage';
import { RunHistoryPage } from './components/RunHistoryPage';
import { SubmitQueryPage } from './components/SubmitQueryPage';

type Tab = 'submit' | 'detail' | 'history';

export function App() {
  const [tab, setTab] = useState<Tab>('submit');
  const [activeRun, setActiveRun] = useState<RunDetail | null>(null);
  const [history, setHistory] = useState<RunSummary[]>([]);
  const [loadingHistory, setLoadingHistory] = useState(false);
  const [statusMessage, setStatusMessage] = useState('Ready to inspect slow PostgreSQL queries.');

  async function refreshHistory() {
    setLoadingHistory(true);
    try {
      const rows = await listRuns();
      setHistory(rows);
    } catch {
      // Ignore initial offline error if backend is not yet ready
    } finally {
      setLoadingHistory(false);
    }
  }

  async function refreshRun(runId: string) {
    const detail = await getRun(runId);
    setActiveRun(detail);
    await refreshHistory();
  }

  useEffect(() => {
    refreshHistory();
  }, []);

  return (
    <div className="shell">
      <a href="#main-content" className="skip-link">
        Skip to main content
      </a>

      <header className="topbar">
        <p className="brand">Query Doctor Agent</p>
        <nav aria-label="Primary navigation">
          <ul className="nav-list">
            <li>
              <button
                type="button"
                className="nav-btn"
                aria-current={tab === 'submit' ? 'page' : undefined}
                onClick={() => setTab('submit')}
              >
                Submit Query
              </button>
            </li>
            <li>
              <button
                type="button"
                className="nav-btn"
                aria-current={tab === 'detail' ? 'page' : undefined}
                onClick={() => setTab('detail')}
              >
                Run &amp; Proposal
              </button>
            </li>
            <li>
              <button
                type="button"
                className="nav-btn"
                aria-current={tab === 'history' ? 'page' : undefined}
                onClick={() => {
                  setTab('history');
                  refreshHistory();
                }}
              >
                Run History
              </button>
            </li>
          </ul>
        </nav>
      </header>

      <div className="status-banner" role="status" aria-live="polite">
        {statusMessage}
      </div>

      <main id="main-content">
        {tab === 'submit' && (
          <SubmitQueryPage
            onRunCompleted={(run) => {
              setActiveRun(run);
              setTab('detail');
              setStatusMessage(`Investigation finished with status: ${run.status}.`);
              refreshHistory();
            }}
          />
        )}

        {tab === 'detail' && (
          <RunDetailPage
            run={activeRun}
            onRefreshRun={refreshRun}
            onStatusMessage={(msg) => setStatusMessage(msg)}
          />
        )}

        {tab === 'history' && (
          <RunHistoryPage
            runs={history}
            loading={loadingHistory}
            onRefresh={refreshHistory}
            onSelectRun={async (runId) => {
              const detail = await getRun(runId);
              setActiveRun(detail);
              setTab('detail');
              setStatusMessage(`Loaded run ${runId}.`);
            }}
          />
        )}
      </main>
    </div>
  );
}

export default App;
