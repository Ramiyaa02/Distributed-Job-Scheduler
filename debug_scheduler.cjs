const { chromium } = require('playwright');

(async () => {
  const browser = await chromium.launch({ headless: true });
  const page = await browser.newPage();
  
  const errors = [];
  page.on('console', msg => {
    if (msg.type() === 'error') errors.push(msg.text());
  });
  
  await page.goto('http://localhost:5175', { waitUntil: 'networkidle', timeout: 30000 });
  await page.waitForSelector('.nav-item');
  
  // Check initial content
  console.log('Initial page title:', await page.title());
  console.log('Initial body text length:', (await page.locator('body').innerText()).length);
  
  // Click Scheduler
  await page.locator('.nav-item:has-text("Scheduler")').click();
  await page.waitForTimeout(2000);
  
  console.log('After Scheduler click - body text length:', (await page.locator('body').innerText()).length);
  console.log('Errors:', errors);
  
  // Check if app-shell exists
  const appShell = await page.locator('.app-shell').count();
  console.log('App shell exists:', appShell > 0);
  
  // Check sidebar
  const sidebar = await page.locator('.sidebar').count();
  console.log('Sidebar exists:', sidebar > 0);
  
  // Check main panel
  const mainPanel = await page.locator('.main-panel').count();
  console.log('Main panel exists:', mainPanel > 0);
  
  // Check all text content
  const bodyText = await page.locator('body').innerText();
  console.log('Body text (first 500 chars):', bodyText.slice(0, 500));
  
  await page.screenshot({ path: 'scheduler_debug.png', fullPage: false });
  
  await browser.close();
})();
