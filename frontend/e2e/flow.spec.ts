import { expect, test } from '@playwright/test'

test('load, move the slider, draw a polygon, run a what-if, save and rename it, export', async ({ page }) => {
  await page.goto('/')
  await expect(page.getByTestId('data-badge')).toHaveText('Synthetic data')
  await page.getByRole('navigation', { name: 'Modules' }).getByRole('button', { name: 'Heat Atlas' }).click()
  const overlay = page.locator('img.uc-heat')
  await expect(overlay).toHaveAttribute('src', /^data:image\/png/)

  // slider: repaint from memory within 300 ms (NFR-03), night note appears
  const before = await overlay.getAttribute('src')
  const elapsed = await page.evaluate(async () => {
    const s = document.querySelector<HTMLInputElement>('[data-testid=hour-slider]')!
    const img = document.querySelector<HTMLImageElement>('img.uc-heat')!
    const old = img.src
    const t0 = performance.now()
    const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!
    setter.call(s, '3')
    s.dispatchEvent(new Event('input', { bubbles: true }))
    while (img.src === old && performance.now() - t0 < 2000) await new Promise(r => requestAnimationFrame(r))
    return performance.now() - t0
  })
  expect(elapsed).toBeLessThan(300)
  await expect(page.getByTestId('night-note')).toHaveText('Modelled, not satellite-observed')
  expect(await overlay.getAttribute('src')).not.toBe(before)

  // context layer: residents, then back to temperature
  await page.getByText('More map options').click()
  await page.getByTestId('context-layer').selectOption('pop')
  await expect(page.getByTestId('legend')).toContainText('Residents per 100 m cell')
  await page.getByTestId('context-layer').selectOption('')
  await expect(page.getByTestId('legend')).toContainText('Surface temperature')

  // what-if: draw a polygon by clicking vertices, finish, run
  await page.getByRole('navigation', { name: 'Modules' }).getByRole('button', { name: 'Cooling Planner' }).click()
  await page.getByText('Plant trees').click()
  await page.getByTestId('draw').click()
  const box = (await page.getByTestId('map').boundingBox())!
  const cx = box.x + box.width * 0.55, cy = box.y + box.height * 0.45
  for (const [dx, dy] of [[-40, -30], [40, -30], [40, 30], [-40, 30]]) await page.mouse.click(cx + dx, cy + dy)
  await page.getByTestId('finish').click()
  await page.getByTestId('run').click()
  const result = page.getByTestId('whatif-result')
  await expect(result).toBeVisible({ timeout: 10_000 })
  await expect(result).toContainText('Predicted change')
  await expect(result).toContainText('Assumptions used')
  await page.screenshot({ path: 'test-results/whatif.png' })

  // save it
  await page.getByTestId('save').click()
  const name = page.getByTestId('scenario-name').first()
  await expect(name).toHaveValue(/^Trees 40 %/)
  await name.fill('Riverside trees')
  await name.press('Enter')
  await page.reload()
  await page.getByRole('navigation', { name: 'Modules' }).getByRole('button', { name: 'Cooling Planner' }).click()
  await expect(page.getByTestId('scenario-name').first()).toHaveValue('Riverside trees')

  // export the map PNG (offscreen canvas, no basemap)
  await page.getByRole('navigation', { name: 'Modules' }).getByRole('button', { name: 'Heat Atlas' }).click()
  const [png] = await Promise.all([page.waitForEvent('download'), page.getByTestId('export-png').click()])
  expect(png.suggestedFilename()).toMatch(/^urbanclime_map_2025-05-20_\d{4}_baseline_synthetic\.png$/)

  // export the zone ranking CSV with date, hour and data_source columns
  await expect(page.getByTestId('hotspot-table').locator('tbody tr')).toHaveCount(20)
  await page.getByTestId('hotspot-table').locator('tbody tr').first().click()
  const [csv] = await Promise.all([page.waitForEvent('download'), page.getByTestId('export-csv').click()])
  expect(csv.suggestedFilename()).toMatch(/^urbanclime_zones_2025-05-20_\d{4}_baseline_synthetic\.csv$/)
  const text = await (await csv.createReadStream()).toArray().then(b => Buffer.concat(b).toString())
  expect(text.split('\n')[0]).toContain('date,hour,scenario,data_source')
  await page.screenshot({ path: 'test-results/hotspots.png' })
})
