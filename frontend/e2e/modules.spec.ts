import { expect, test } from '@playwright/test'

/** The demo sequence through the server-only modules. Needs a running API (sample mode is enough):
 *  URBANCLIME_ASSISTANT=rules make serve, then E2E_BASE_URL=http://localhost:5173 npx playwright test modules */
test.skip(!process.env.E2E_BASE_URL, 'needs the API server: set E2E_BASE_URL')

test('overview → HVI → comfort → optimiser → report → validation → assistant → data', async ({ page }) => {
  test.setTimeout(300_000)
  const go = (name: string) => page.getByRole('navigation', { name: 'Modules' }).getByRole('button', { name }).click()
  await page.goto('/')
  await expect(page.getByTestId('briefing')).toBeVisible({ timeout: 30_000 })

  await go('Heat Vulnerability')
  await page.getByTestId('hvi-table').locator('tbody tr').first().click({ timeout: 30_000 })
  await expect(page.getByTestId('hvi-zone')).toBeVisible()

  await go('Thermal Comfort')
  await expect(page.getByTestId('utci-table')).toBeVisible({ timeout: 30_000 })

  await go('Budget Optimizer')
  await expect(page.getByTestId('cost-note')).toBeVisible()
  await page.getByTestId('budget').fill('5')
  await page.getByTestId('cap-area').fill('10')
  await page.getByTestId('optimize').click()
  const prepare = page.getByRole('button', { name: 'Prepare and find plans' })
  await expect(page.getByTestId('plan').or(prepare)).toBeVisible({ timeout: 30_000 })
  if (await prepare.isVisible()) await prepare.click()
  await expect(page.getByTestId('plan')).toBeVisible({ timeout: 240_000 })
  await expect(page.getByTestId('allocation').locator('tbody tr').first()).toBeVisible()
  await page.getByRole('tab').nth(1).click()
  await expect(page.getByTestId('plan')).toContainText('Person-degrees')

  await go('Reports')
  await expect(page.getByTestId('report')).toContainText('from run', { timeout: 30_000 })
  await expect(page.getByTestId('print')).toBeEnabled()
  await page.getByTestId('report-area').selectOption({ index: 1 })
  await expect(page.getByTestId('report')).toContainText('This report focuses on', { timeout: 30_000 })
  await expect(page.getByTestId('report')).toContainText('Vegetation and buildings')

  await go('Validation Lab')
  await expect(page.getByTestId('ablation')).toBeVisible({ timeout: 60_000 })
  const [dl] = await Promise.all([page.waitForEvent('download'), page.getByTestId('download-validation').click()])
  expect(dl.suggestedFilename()).toMatch(/^urbanclime_validation_synthetic_\w+\.json$/)

  await go('AI Intelligence')
  await page.getByTestId('ask').fill('Which zones are most vulnerable, and how accurate is the model?')
  await page.getByRole('button', { name: 'Ask' }).click()
  await expect(page.getByTestId('answer-meta')).toContainText('Rule-based', { timeout: 30_000 })

  await go('Data Explorer')
  await page.getByTestId('verify').click()
  await expect(page.getByTestId('files')).not.toContainText('not checked', { timeout: 60_000 })
})
