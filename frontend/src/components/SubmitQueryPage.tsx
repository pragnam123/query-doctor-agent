import React, { useState } from 'react';
import { RunDetail, submitRun } from '../api';

interface Props {
  onRunCompleted: (run: RunDetail) => void;
}

const PRESETS = [
  {
    label: 'Slow filter + sort on orders',
    sql: "SELECT id, total_cents FROM orders WHERE status = 'PENDING' ORDER BY created_at DESC LIMIT 25",
  },
  {
    label: 'Slow join on order_items',
    sql: "SELECT o.id, i.product_sku, i.quantity FROM orders o JOIN order_items i ON i.order_id = o.id WHERE o.customer_id = 42 LIMIT 30",
  },
  {
    label: 'Non-sargable predicate (no index needed)',
    sql: "SELECT id, email FROM customers WHERE LOWER(email) = 'customer.1@example.com'",
  },
  {
    label: 'Already indexed primary key',
    sql: 'SELECT id, status, total_cents FROM orders WHERE id = 42',
  },
];

export function SubmitQueryPage({ onRunCompleted }: Props) {
  const [sql, setSql] = useState(PRESETS[0].sql);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    if (!sql.trim()) {
      setError('Please enter a SELECT SQL query to analyze.');
      return;
    }
    setSubmitting(true);
    try {
      const run = await submitRun(sql);
      onRunCompleted(run);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to run query investigation.');
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <section className="card" aria-labelledby="submit-heading">
      <h1 id="submit-heading">Submit Slow Query for Investigation</h1>
      <p className="help-text">
        The agent inspects tables and runs <code>EXPLAIN (ANALYZE, BUFFERS)</code> using a
        read-only PostgreSQL role. Only a single <code>SELECT</code> statement is allowed.
      </p>

      <div className="btn-row" role="group" aria-label="Sample SQL presets">
        {PRESETS.map((preset) => (
          <button
            key={preset.label}
            type="button"
            className="btn-secondary"
            onClick={() => {
              setSql(preset.sql);
              setError(null);
            }}
          >
            {preset.label}
          </button>
        ))}
      </div>

      <form onSubmit={handleSubmit} style={{ marginTop: '1rem' }}>
        <label htmlFor="sqlInput">PostgreSQL SELECT Query</label>
        <textarea
          id="sqlInput"
          rows={5}
          value={sql}
          onChange={(e) => setSql(e.target.value)}
          aria-describedby="sqlHelp"
        />
        <div id="sqlHelp" className="help-text">
          Any write statement, DDL, or multi-statement SQL is blocked by AST validation.
        </div>

        <button type="submit" className="btn-primary" disabled={submitting}>
          {submitting ? 'Investigating Query...' : 'Run Query Doctor Agent'}
        </button>

        <p className="help-text" role="status">
          {submitting
            ? 'The agent is working. With a free no-key model this takes about a minute, or longer when it is busy.'
            : ''}
        </p>

        {error && (
          <div className="alert-error" role="alert">
            <strong>Validation / Execution Error:</strong> {error}
          </div>
        )}
      </form>
    </section>
  );
}
