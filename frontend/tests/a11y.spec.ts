import { expect, test } from '@playwright/test';
import AxeBuilder from '@axe-core/playwright';

const MOCK_RUN_PENDING = {
  id: '11111111-1111-1111-1111-111111111111',
  sql_text: "SELECT id, total_cents FROM orders WHERE status = 'PENDING' ORDER BY created_at DESC LIMIT 25",
  status: 'PROPOSED',
  diagnosis: 'Seq Scan on orders; composite index (status ASC, created_at DESC) recommended.',
  evidence_summary: 'Before execution: 22.40 ms. Cited notes: 02_composite_index_order.md.',
  model_name: 'fake-deterministic-v1',
  prompt_tokens: 780,
  completion_tokens: 185,
  total_tokens: 965,
  duration_ms: 48.2,
  error_message: null,
  created_at: '2026-12-16T10:00:00Z',
  finished_at: '2026-12-16T10:00:00Z',
  steps: [
    {
      id: 1,
      step_number: 1,
      step_type: 'LLM_CALL',
      tool_name: null,
      tool_input: { turn: 1 },
      tool_output: { tool_calls: ['list_tables'] },
      duration_ms: 1.2,
      created_at: '2026-12-16T10:00:00Z',
    },
    {
      id: 2,
      step_number: 2,
      step_type: 'TOOL_CALL',
      tool_name: 'explain_query',
      tool_input: { sql: 'SELECT ...' },
      tool_output: { execution_time_ms: 22.4, top_node_type: 'Limit' },
      duration_ms: 23.0,
      created_at: '2026-12-16T10:00:00Z',
    },
  ],
  proposal: {
    id: '22222222-2222-2222-2222-222222222222',
    table_name: 'orders',
    columns: ['status', 'created_at'],
    sort_orders: ['ASC', 'DESC'],
    ddl_preview: 'CREATE INDEX IF NOT EXISTS "idx_orders_status_created_at" ON "orders" ("status" ASC, "created_at" DESC)',
    reason: 'Filters by status equality and sorts by created_at DESC.',
    evidence: { execution_time_ms: 22.4 },
    cited_notes: ['02_composite_index_order.md'],
    before_execution_ms: 22.4,
    before_plan: {},
    status: 'PENDING',
    created_at: '2026-12-16T10:00:00Z',
    expires_at: '2026-12-16T10:30:00Z',
  },
  approval: null,
  audit_log: [],
};

const MOCK_RUN_APPLIED = {
  ...MOCK_RUN_PENDING,
  proposal: { ...MOCK_RUN_PENDING.proposal, status: 'APPLIED' },
  approval: {
    id: 1,
    decision: 'APPROVED',
    approver_id: 'reviewer-1',
    comment: 'Looks clean and improves latency.',
    applied_index_name: 'idx_orders_status_created_at',
    after_execution_ms: 0.45,
    after_plan: {},
    created_at: '2026-12-16T10:01:00Z',
  },
};

test('all pages pass WCAG 2.2 AA axe-core checks and keyboard navigation works', async ({ page }) => {
  let approved = false;

  await page.route('**/api/runs', async (route) => {
    const req = route.request();
    if (req.method() === 'POST') {
      await route.fulfill({ json: MOCK_RUN_PENDING, status: 201 });
      return;
    }
    await route.fulfill({
      json: [
        {
          id: MOCK_RUN_PENDING.id,
          sql_text: MOCK_RUN_PENDING.sql_text,
          status: 'PROPOSED',
          model_name: 'fake-deterministic-v1',
          duration_ms: 48.2,
          total_tokens: 965,
          created_at: '2026-12-16T10:00:00Z',
          proposal_status: approved ? 'APPLIED' : 'PENDING',
          before_execution_ms: 22.4,
          after_execution_ms: approved ? 0.45 : null,
        },
      ],
    });
  });

  await page.route(`**/api/runs/${MOCK_RUN_PENDING.id}`, async (route) => {
    await route.fulfill({ json: approved ? MOCK_RUN_APPLIED : MOCK_RUN_PENDING });
  });

  await page.route(`**/api/proposals/${MOCK_RUN_PENDING.proposal.id}/approve`, async (route) => {
    approved = true;
    await route.fulfill({ json: { decision: 'APPROVED', status: 'APPLIED' } });
  });

  await page.goto('/');
  await expect(page.getByRole('heading', { name: 'Submit Slow Query for Investigation' })).toBeVisible();

  // Check Submit page with axe
  const submitScan = await new AxeBuilder({ page })
    .withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa'])
    .analyze();
  expect(submitScan.violations).toEqual([]);

  // Keyboard navigation test: Tab into skip link then submit
  await page.keyboard.press('Tab');
  await expect(page.getByRole('link', { name: 'Skip to main content' })).toBeFocused();

  await page.getByRole('button', { name: 'Run Query Doctor Agent' }).click();
  await expect(page.getByRole('heading', { name: 'Agent Run Inspection' })).toBeVisible();

  // Check Proposal Review page (PENDING) with axe
  const pendingScan = await new AxeBuilder({ page })
    .withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa'])
    .analyze();
  expect(pendingScan.violations).toEqual([]);

  // Fill approval form and submit
  await page.getByLabel('Approver Token').fill('test-token');
  await page.getByLabel('Review Comment (Required)').fill('Verified Seq Scan on orders.');
  await page.getByRole('button', { name: 'Approve & Apply Index' }).click();
  await expect(page.getByRole('heading', { name: 'Before / After Verification' })).toBeVisible();

  // Check Applied Before/After view with axe
  const appliedScan = await new AxeBuilder({ page })
    .withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa'])
    .analyze();
  expect(appliedScan.violations).toEqual([]);

  // Navigate to Run History and check with axe
  await page.getByRole('button', { name: 'Run History' }).click();
  await expect(page.getByRole('heading', { name: 'Run History' })).toBeVisible();

  const historyScan = await new AxeBuilder({ page })
    .withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa'])
    .analyze();
  expect(historyScan.violations).toEqual([]);
});
