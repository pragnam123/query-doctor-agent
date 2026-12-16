// Drives the running Docker Compose app in a real browser: submit, review, approve, re-measure.
import { mkdirSync } from 'node:fs';
import { chromium } from '@playwright/test';

const OUT = process.env.SCREENSHOT_DIR ?? 'live-screenshots';
const TOKEN = process.env.APPROVER_TOKEN ?? 'dev-approver-token-change-me';
mkdirSync(OUT, { recursive: true });

const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
const shot = (name) => page.screenshot({ path: `${OUT}/${name}.png`, fullPage: true });

try {
  await page.goto(process.env.APP_URL ?? 'http://localhost:3000');
  await shot('01_submit_query');
  await page.getByRole('button', { name: 'Run Query Doctor Agent' }).click();
  await page
    .getByRole('heading', { name: 'Agent Run Inspection' })
    .or(page.getByRole('alert'))
    .first()
    .waitFor({ timeout: 20 * 60 * 1000 });
  await shot('02_proposal_review');
  console.log(await page.locator('main').innerText());

  await page.getByLabel('Approver Token').fill(TOKEN, { timeout: 5000 });
  await page.getByLabel('Review Comment (Required)').fill('Plan shows a Seq Scan; index looks right.');
  await page.getByRole('button', { name: 'Approve & Apply Index' }).click();
  await page.getByRole('heading', { name: 'Before / After Verification' }).waitFor({ timeout: 60000 });
  await shot('03_before_after');
  console.log(await page.locator('section[aria-labelledby="before-after-heading"]').innerText());

  await page.getByRole('button', { name: 'Run History' }).click();
  await page.getByText('gpt-oss').first().waitFor({ timeout: 10000 }).catch(() => {});
  await shot('04_run_history');
} catch (err) {
  await shot('99_failure');
  throw err;
} finally {
  await browser.close();
}
