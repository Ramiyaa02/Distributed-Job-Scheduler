const { chromium } = require('playwright');

(async () => {
  const browser = await chromium.launch({ headless: true });
  const page = await browser.newPage();
  
  const errors = [];
  page.on('console', msg => {
    if (msg.type() === 'error') {
      errors.push(msg.text());
      console.log('Console error:', msg.text());
    }
  });
  
  page.on('pageerror', err => {
    errors.push(err.message);
    console.log('Page error:', err.message);
  });
  
  await page.goto('http://localhost:5175', { waitUntil: 'domcontentloaded', timeout: 30000 });
  await page.waitForSelector('.nav-item', { timeout: 10000 });
  console.log('Overview loaded');
  
  // Test each nav item independently
  const pages = ['Queues', 'Jobs', 'Workers', 'Scheduler', 'Dead Letter Queue'];
  for (const pageName of pages) {
    errors.length = 0;
    try {
      await page.locator('.nav-item').filter({ hasText: pageName }).click();
      await page.waitForTimeout(1000);
      
      const bodyText = await page.locator('body').innerText();
      console.log(`${pageName} page loaded, body length:`, bodyText.length);
      
      if (errors.length > 0) {
        console.log(`${pageName} errors:`, errors.slice(0, 3));
      }
    } catch (e) {
      console.log(`${pageName} failed:`, e.message);
      const bodyText = await page.locator('body').innerText();
      console.log(`${pageName} body text:`, bodyText.slice(0, 200));
    }
  }
  
  await browser.close();
})();
