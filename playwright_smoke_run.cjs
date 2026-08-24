const { chromium } = require('playwright');
const url = process.argv[2] || 'http://localhost:5174';

(async () => {
  const browser = await chromium.launch({ headless: true });
  const page = await browser.newPage();
  const consoleMessages = [];
  page.on('console', msg => consoleMessages.push({type: msg.type(), text: msg.text()}));
  const responses = [];
  page.on('response', resp => responses.push({url: resp.url(), status: resp.status()}));

  try {
    console.log('Opening frontend at', url);
    await page.goto(url, { waitUntil: 'networkidle', timeout: 30000 });
    console.log('Page loaded');
    const title = await page.title();
    console.log('Page title:', title);
    await page.screenshot({ path: 'playwright_screenshot2.png', fullPage: false });
    console.log('Screenshot saved: playwright_screenshot2.png');

    console.log('Captured responses (first 30):');
    for (let i = 0; i < Math.min(30, responses.length); i++) {
      console.log(i+1, responses[i].status, responses[i].url);
    }

    console.log('Console messages:');
    consoleMessages.forEach(m => console.log(m.type, m.text));

  } catch (err) {
    console.error('Error during smoke test:', err && err.message ? err.message : err);
    process.exitCode = 2;
  } finally {
    await browser.close();
  }
})();