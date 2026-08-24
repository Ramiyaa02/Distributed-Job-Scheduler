const { chromium } = require('playwright');

(async () => {
  const browser = await chromium.launch({ headless: true });
  const page = await browser.newPage();
  
  await page.goto('http://localhost:5175', { waitUntil: 'domcontentloaded', timeout: 30000 });
  await page.waitForSelector('.nav-item');
  console.log('Overview loaded');
  
  const navItems = await page.locator('.nav-item').allTextContents();
  console.log('Navigation items:', navItems);
  
  const statCards = await page.locator('.stat-card').count();
  console.log('Stat cards:', statCards);
  
  await page.locator('.nav-item:has-text("Queues")').click();
  await page.waitForTimeout(500);
  const queueCards = await page.locator('.queue-detail-card').count();
  console.log('Queue cards:', queueCards);
  
  await page.locator('.nav-item:has-text("Jobs")').click();
  await page.waitForTimeout(500);
  const tableVisible = await page.locator('table').count();
  console.log('Jobs table visible:', tableVisible > 0);
  
  await page.locator('.nav-item:has-text("Workers")').click();
  await page.waitForTimeout(500);
  const workerCards = await page.locator('.worker-card').count();
  console.log('Worker cards:', workerCards);
  
  await page.screenshot({ path: 'workers_page.png', fullPage: false });
  
  await page.locator('.nav-item:has-text("Scheduler")').click();
  await page.waitForTimeout(1000);
  const schedulerCards = await page.locator('.page-scheduler .card').count();
  console.log('Scheduler cards:', schedulerCards);
  await page.screenshot({ path: 'scheduler_page.png', fullPage: false });
  
  const dlqNav = page.locator('.nav-item:has-text("Dead Letter Queue")');
  await dlqNav.click();
  await page.waitForTimeout(1000);
  const dlqEntries = await page.locator('.dlq-entry').count();
  console.log('DLQ entries:', dlqEntries);
  await page.screenshot({ path: 'dlq_page.png', fullPage: false });
  
  await page.locator('.nav-item:has-text("Overview")').click();
  await page.waitForTimeout(500);
  console.log('Back to Overview');
  
  await page.screenshot({ path: 'restructure_overview.png', fullPage: false });
  console.log('Screenshots saved');
  
  await browser.close();
})();
