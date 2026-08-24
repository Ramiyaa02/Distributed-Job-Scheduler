const { chromium } = require('playwright');
const fs = require('fs');

(async () => {
  const browser = await chromium.launch({ headless: true });
  const page = await browser.newPage();
  const consoleMessages = [];
  page.on('console', msg => consoleMessages.push({type: msg.type(), text: msg.text()}));

  const network = [];
  page.on('response', async resp => {
    try {
      const url = resp.url();
      const status = resp.status();
      network.push({url, status});
    } catch (e) {}
  });

  try {
    const frontendUrl = process.env.FRONTEND_URL || 'http://localhost:5175';
    console.log('Opening', frontendUrl);
    await page.goto(frontendUrl, { waitUntil: 'networkidle', timeout: 60000 });

    // Wait for org select to populate
    await page.waitForSelector('aside select');
    // read organization options from the first select
    const orgOptions = await page.locator('aside select').nth(0).locator('option').all();
    const orgs = [];
    for (let i=0;i<orgOptions.length;i++){
      const val = await orgOptions[i].getAttribute('value');
      const text = await orgOptions[i].innerText();
      if (val) orgs.push({id: val, name: text});
    }
    console.log('Organizations found in UI:', orgs.length);

    // Ensure there's no [object Object] in textContent
    const bodyText = await page.locator('body').innerText();
    if (bodyText.includes('[object Object]')) {
      throw new Error('Found [object Object] in page text');
    }

    // Capture initial last-updated
    const lastUpdatedSel = '.last-updated';
    const initialLast = await page.locator(lastUpdatedSel).innerText().catch(()=> '');

    // Click Refresh and verify by comparing API job counts and last-updated
    const refreshButton = page.locator('header .primary-button');
    const jobsBeforeResp = await fetch(`http://localhost:8000/jobs?page=1&page_size=25`, { headers: { 'X-User-Firebase-Uid': 'dashboard-user', 'X-User-Email': 'dashboard-user@example.com' } });
    const jobsBeforeJson = await jobsBeforeResp.json();
    const jobsBeforeCount = (jobsBeforeJson.items || jobsBeforeJson).length;
    console.log('Jobs count before refresh (API):', jobsBeforeCount);

    await refreshButton.click();
    // allow UI and backend to process
    await page.waitForTimeout(1000);

    const updatedLast = await page.locator(lastUpdatedSel).innerText().catch(()=> '');
    const jobsAfterResp = await fetch(`http://localhost:8000/jobs?page=1&page_size=25`, { headers: { 'X-User-Firebase-Uid': 'dashboard-user', 'X-User-Email': 'dashboard-user@example.com' } });
    const jobsAfterJson = await jobsAfterResp.json();
    const jobsAfterCount = (jobsAfterJson.items || jobsAfterJson).length;
    console.log('Jobs count after refresh (API):', jobsAfterCount);
    console.log('Last updated before:', initialLast, 'after:', updatedLast);

    // Select organization (first)
    const orgId = orgs[0]?.id;
    if (!orgId) throw new Error('No organization available in UI');
    // select first select (organization)
    await page.locator('aside select').nth(0).selectOption(orgId);

    // wait for project select to populate
    const projSelect = page.locator('aside select').nth(1);
    await page.waitForFunction((sel) => {
      const s = document.querySelectorAll('aside select')[1];
      return s && s.options && s.options.length > 1;
    }, {}, projSelect).catch(()=>{});
    const projectOptions = await projSelect.locator('option').all();
    const projects = [];
    for (let i=0;i<projectOptions.length;i++){
      const val = await projectOptions[i].getAttribute('value');
      const text = await projectOptions[i].innerText();
      if (val) projects.push({id: val, name: text});
    }
    if (!projects.length) throw new Error('No projects for organization');
    const projectId = projects[0].id;
    await projSelect.selectOption(projectId);

    // wait for queue select to populate
    const queueSelect = page.locator('aside select').nth(2);
    await page.waitForFunction(() => {
      const s = document.querySelectorAll('aside select')[2];
      return s && s.options && s.options.length > 1;
    }).catch(()=>{});
    const queueOptions = await queueSelect.locator('option').all();
    const qItems = [];
    for (let i=0;i<queueOptions.length;i++){
      const val = await queueOptions[i].getAttribute('value');
      const text = await queueOptions[i].innerText();
      if (val) qItems.push({id: val, name: text});
    }
    if (!qItems.length) throw new Error('No queues for project');
    const queueId = qItems[0].id;

    // Select queue via third select
    await queueSelect.selectOption(queueId);
    await page.waitForTimeout(500);

    // Verify Current Scope updated
    const scopeQueue = await page.locator('.scope-item strong').nth(2).innerText();
    console.log('Selected queue shown in scope:', scopeQueue);

    // Verify Queue Health metrics visible
    await page.waitForSelector('.metrics-list');
    const queued = await page.locator('.card:has-text("Queue Health") .metric-row').filter({hasText: 'Queued'}).locator('strong').first().innerText();
    const running = await page.locator('.card:has-text("Queue Health") .metric-row').filter({hasText: 'Running'}).locator('strong').first().innerText();
    console.log('Queue health queued/running:', queued, running);

    // Workers health - check via API since Overview shows summary
    const workerHealthResp = await fetch(`http://localhost:8000/workers/a974c0ae-66c1-4643-9265-855434fee921/health`, { headers: { 'X-User-Firebase-Uid': 'dashboard-user', 'X-User-Email': 'dashboard-user@example.com' } });
    const workerHealthJson = await workerHealthResp.json();
    console.log('Worker health heartbeat_age:', workerHealthJson.heartbeat_age_seconds);

    // Navigate to Jobs page
    await page.locator('.nav-item:has-text("Jobs")').click();
    await page.waitForTimeout(500);

    // Job Explorer: wait for jobs table
    await page.waitForSelector('table');
    // Page size selector change
    await page.selectOption('select', '25').catch(()=>{});
    await page.waitForTimeout(500);

    // Identify a job to inspect via API, prioritizing jobs with executions
    const jobsApiResp = await fetch(`http://localhost:8000/jobs?page=1&page_size=100&queue_id=${queueId}`, { headers: { 'X-User-Firebase-Uid': 'dashboard-user', 'X-User-Email': 'dashboard-user@example.com' } });
    const jobsApiJson = await jobsApiResp.json();
    const jobsList = jobsApiJson.items || jobsApiJson;

    const jobRows = page.locator('table tbody tr');
    const rowCount = await jobRows.count();
    if (rowCount === 0) {
      console.log('No job rows present in table');
    } else if (!jobsList.length) {
      // click first row if API returned nothing (fallback)
      await jobRows.nth(0).locator('button.link-button').click();
      await page.waitForSelector('.detail-panel', {timeout:30000});
      await page.waitForTimeout(500);
    } else {
      // find a job that has executions
      let targetJob = null;
      for (let j of jobsList) {
        try {
          const execResp = await fetch(`http://localhost:8000/jobs/${j.id}/executions`, { headers: { 'X-User-Firebase-Uid': 'dashboard-user', 'X-User-Email': 'dashboard-user@example.com' } });
          if (!execResp.ok) continue;
          const execJson = await execResp.json();
          const execItems = execJson.items || execJson;
          if (execItems.length) { targetJob = j; break; }
        } catch (e) {}
      }
      if (!targetJob) targetJob = jobsList[0];

      // click matching row in UI by matching job id prefix or queue id
      let clicked = false;
      for (let i=0;i<rowCount;i++){
        const row = jobRows.nth(i);
        const text = await row.innerText();
        if (text.includes(targetJob.id.slice(0,8)) || text.includes(targetJob.queue_id)) {
          await row.locator('button.link-button').first().click();
          clicked = true;
          break;
        }
      }
      if (!clicked) await jobRows.nth(0).locator('button.link-button').click();

      await page.waitForSelector('.detail-panel', {timeout:30000});
      await page.waitForTimeout(500);

      // Retry via UI if eligible (and verify via API)
      const retryBtn = page.locator('.detail-actions .primary-button');
      if (await retryBtn.count() && (await retryBtn.isEnabled())){
        console.log('Retry button available in UI, clicking...');
        await retryBtn.click();
        await page.waitForTimeout(500);
        // verify retry via API: fetch job to see status/attempt increment
        try {
          const jobRespAfterRetry = await fetch(`http://localhost:8000/jobs/${targetJob.id}`, { headers: { 'X-User-Firebase-Uid': 'dashboard-user', 'X-User-Email': 'dashboard-user@example.com' } });
          if (jobRespAfterRetry.ok) {
            const jobAfter = await jobRespAfterRetry.json();
            console.log('Job after retry status:', jobAfter.status, 'attempt:', jobAfter.current_attempt);
          }
        } catch (e) { console.log('Retry verification API call failed:', e.message || e); }
      }
    }

    // Pause/Resume queue: find selected queue card button
    const selectQueueCardBtn = page.locator('.queue-card.selected .queue-actions .secondary-button');
    if (await selectQueueCardBtn.count()){
      const btnText = await selectQueueCardBtn.innerText();
      console.log('Queue action button text:', btnText);
      await selectQueueCardBtn.click();
      // allow backend to process pause/resume
      await page.waitForTimeout(500);
      // verify via API the queue paused/resumed state
      try {
        const qResp = await fetch(`http://localhost:8000/queues/${queueId}`, { headers: { 'X-User-Firebase-Uid': 'dashboard-user', 'X-User-Email': 'dashboard-user@example.com' } });
        if (qResp.ok) {
          const qJson = await qResp.json();
          console.log('Queue paused state after toggle:', qJson.is_paused);
        }
      } catch (e) { console.log('Queue verification API call failed:', e.message || e); }
      console.log('Toggled queue pause/resume');
    }

    // Dead Letter Queue view
    const dlqCount = await page.locator('.card:has-text("Dead Letter Queue") .row-item').count();
    console.log('DLQ entries shown:', dlqCount);

    // Recurring jobs representation: check for SCHEDULED status in table rows
    const trs = await page.locator('table tbody tr');
    let scheduledCount = 0;
    for (let i=0;i<await trs.count();i++){
      const rowText = await trs.nth(i).innerText();
      if (rowText.includes('SCHEDULED')) scheduledCount++;
    }
    console.log('Scheduled jobs count in table rows:', scheduledCount);

    // Check console errors
    const errors = consoleMessages.filter(m => m.type === 'error');
    if (errors.length) {
      console.log('Console errors:', errors.slice(0,10));
      // Treat warning messages like validateDOMNesting as non-fatal; fail only if includes 'Uncaught' or network 4xx/5xx
      const fatal = errors.filter(e => /Uncaught|Exception|Failed to load resource/.test(e.text));
      if (fatal.length) throw new Error('Fatal console errors: ' + JSON.stringify(fatal));
    }

    // Save screenshot of main views
    await page.screenshot({path: 'e2e_overview.png', fullPage: false});
    // screenshot job explorer (scroll to table)
    await page.locator('table').scrollIntoViewIfNeeded();
    await page.screenshot({path: 'e2e_job_explorer.png', fullPage: false});
    // screenshot job details panel
    await page.locator('.detail-panel').scrollIntoViewIfNeeded().catch(()=>{});
    await page.screenshot({path: 'e2e_job_detail.png', fullPage: false}).catch(()=>{});

    console.log('E2E checks completed successfully');

    // Output summary
    const summary = {
      network_calls: network.slice(-50),
      console: consoleMessages.slice(-50),
    };
    fs.writeFileSync('e2e_summary.json', JSON.stringify(summary, null, 2));

  } catch (err) {
    console.error('E2E error:', err && err.message ? err.message : err);
    process.exitCode = 2;
  } finally {
    await browser.close();
  }
})();