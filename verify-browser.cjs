const assert = require("node:assert/strict");
const {spawn} = require("node:child_process");
const {mkdtempSync, mkdirSync, writeFileSync, rmSync} = require("node:fs");
const {tmpdir} = require("node:os");
const {join} = require("node:path");
const {pbkdf2Sync, randomBytes} = require("node:crypto");
const {once} = require("node:events");
const {chromium} = require(process.env.JENNY_PLAYWRIGHT_MODULE || "playwright-core");

async function main() {
  const dir = mkdtempSync(join(tmpdir(), "jenny-browser-"));
  const salt = randomBytes(16);
  const password = randomBytes(24).toString("hex");
  const digest = pbkdf2Sync(password, salt, 310000, 32, "sha256");
  const workspace = "Synthetic browser test";
  const accounts = join(dir, "accounts.json");
  writeFileSync(accounts, JSON.stringify({analyst: {
    password_hash: `${salt.toString("hex")}:${digest.toString("hex")}`, role: "owner",
    workspaces: [workspace, "Synthetic Stripe sandbox", "CRM fixture Freshworks"]
  }, reviewer: {password_hash: `${salt.toString("hex")}:${digest.toString("hex")}`, role: "reviewer",
    workspaces: ["Synthetic Stripe sandbox"]}}));
  const server = spawn(process.env.JENNY_PYTHON || "python",
    ["app.py", "--port", "0", "--db", join(dir, "test.sqlite3"), "--auth-file", accounts]);
  let browser;
  try {
    const port = await new Promise((resolve, reject) => {
      const timer = setTimeout(() => reject(new Error("Local server did not start")), 10000);
      server.on("error", reject);
      server.on("exit", code => reject(new Error(`Local server exited: ${code}`)));
      server.stdout.on("data", chunk => {
        const match = /127\.0\.0\.1:(\d+)/.exec(String(chunk));
        if (match && match[1] !== "0") {
          clearTimeout(timer);
          resolve(match[1]);
        }
      });
    });
    const url = `http://127.0.0.1:${port}`;
    browser = await chromium.launch({headless: true, executablePath: process.env.JENNY_CHROMIUM});
    const context = await browser.newContext({viewport: {width: 1440, height: 900}, acceptDownloads: true});
    const page = await context.newPage();
    const errors = [];
    page.on("pageerror", error => errors.push(error.message));
    await page.goto(url + "/login");
    await page.getByLabel("Username").fill("analyst");
    await page.getByLabel("Password").fill(password);
    await Promise.all([page.waitForURL(url + "/"), page.getByRole("button", {name: "Sign in", exact: true}).click()]);

    const source = page.locator("#guided-source");
    const file = Buffer.from("Subscription,customer,amount,currency,interval,start,end,kind,reported_active\n" +
      "A,Acme,200,USD,monthly,2026-10-01,,recurring,yes\n");
    await source.locator("input[type=file]").setInputFiles({name: "subscriptions.csv", mimeType: "text/csv", buffer: file});
    await source.getByRole("button", {name: "Inspect file"}).click();
    await page.locator("#guided-headers").getByText(/Subscription/).waitFor();
    await source.getByLabel("Column mapping JSON").fill('{"id":"Subscription"}');
    await source.getByRole("button", {name: "Validate preview"}).click();
    await page.getByRole("button", {name: "Approve this preview"}).click();
    const commit = page.locator("#guided-commit");
    await commit.getByLabel("Workspace").fill(workspace);
    await commit.getByLabel("Cutoff").fill("2026-10-31");
    await commit.getByLabel("Period start").fill("2026-10-01");
    await commit.getByLabel("Period end (exclusive)").fill("2026-11-01");
    await commit.getByLabel("Claimed ARR (optional)").fill("3000");
    await commit.getByRole("button", {name: "Create snapshot"}).click();
    await page.locator("#results summary").getByText(/FIN-001.*FAIL/).click();
    if (process.env.JENNY_SCREENSHOTS) {
      const path = process.env.JENNY_SCREENSHOTS;
      mkdirSync(path, {recursive: true});
      await page.evaluate(() => window.scrollTo(0, 0));
      await page.screenshot({path: join(path, "overview-desktop.png")});
      await page.setViewportSize({width: 390, height: 844});
      await page.screenshot({path: join(path, "overview-mobile.png")});
      assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true,
        "Mobile overview should not overflow the viewport");
      await page.setViewportSize({width: 1440, height: 900});
    }
    await page.getByRole("link", {name: "Research Lab"}).click();
    await page.evaluate(async () => {
      await Promise.all([document.fonts.load('14px Geist'), document.fonts.load('italic 50px Newsreader'),
        document.fonts.load('50px Newsreader'), document.fonts.load('12px "Geist Mono"')]);
    });
    const cdp = await context.newCDPSession(page);
    await cdp.send("DOM.enable");
    await cdp.send("CSS.enable");
    const {root} = await cdp.send("DOM.getDocument");
    async function renderedFont(selector, expected) {
      const {nodeId} = await cdp.send("DOM.querySelector", {nodeId: root.nodeId, selector});
      const {fonts} = await cdp.send("CSS.getPlatformFontsForNode", {nodeId});
      assert.ok(fonts.some(font => font.isCustomFont && font.familyName.includes(expected) && font.glyphCount),
        `${selector} did not render ${expected}: ${JSON.stringify(fonts)}`);
      return fonts;
    }
    const upright = await renderedFont("#research-title span", "Newsreader");
    const italic = await renderedFont("#research-title em", "Newsreader");
    assert.notEqual(upright[0].postScriptName, italic[0].postScriptName);
    console.log("Chrome rendered", upright[0].postScriptName, "and", italic[0].postScriptName);
    await page.locator("#research-question").focus();
    await page.keyboard.press("Tab");
    assert.equal(await page.evaluate(() => document.activeElement.id), "research-workspace");
    await page.locator("#research-question").fill("Is the reported ARR accurate?");
    await page.locator("#research-submit").click();
    await page.locator("#research-result").getByText(/Expected 3000.00 · Observed 2400.00/).waitFor();
    await renderedFont(".research-finding h4", "Geist");
    await renderedFont(".research-meta", "Geist Mono");
    await page.locator("#research-result summary").getByText(/tool calls/).click();
    await page.locator("#research-result").getByText(/run checks · COMPLETE/).waitFor();
    if (process.env.JENNY_SCREENSHOTS) {
      await page.locator("#research").screenshot({path: join(process.env.JENNY_SCREENSHOTS, "research-lab.png")});
    }
    for (const width of [1440, 1280, 390]) {
      await page.setViewportSize({width, height: 900});
      assert.equal(await page.locator("#research-title").evaluate(node => getComputedStyle(node).fontSize),
        width === 390 ? "42px" : "64px");
      assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true,
        `Research layout overflows at ${width}px`);
      if (process.env.JENNY_SCREENSHOTS) {
        await page.locator("#research").scrollIntoViewIfNeeded();
        await page.locator("#research").screenshot({path: join(process.env.JENNY_SCREENSHOTS, `research-${width}.png`)});
      }
    }
    await page.setViewportSize({width: 1440, height: 900});
    await page.locator("#research-result summary").getByText(/verified references/).first().focus();
    await page.keyboard.press("Enter");
    await page.locator("#research-result").getByRole("button", {name: /subscriptions\.csv.*row 2/}).first().click();
    await page.locator("#evidence-tree h3").getByText("A", {exact: true}).waitFor();
    await page.getByRole("button", {name: "Trace and review ARR check"}).click();
    await page.locator("#evidence-tree h3").getByText(/Reported.*ARR/).waitFor();
    await page.locator("#evidence-tree").getByLabel("Investigation note or assignee").fill("Verified against the submitted ledger.");
    await page.getByRole("button", {name: "Save analyst action"}).click();
    await page.locator("#evidence-tree").getByText(/Verified against/).waitFor();
    const downloaded = page.waitForEvent("download");
    await page.getByText("Download JSON report", {exact: true}).click();
    assert.match((await downloaded).suggestedFilename(), /\.json$/);
    if (process.env.JENNY_VERIFY_REPORTS === "1") {
      for (const [label, extension] of [["Download PDF", ".pdf"], ["Download Excel", ".xlsx"]]) {
        const reportDownload = page.waitForEvent("download");
        await page.getByText(label, {exact: true}).click();
        assert.ok((await reportDownload).suggestedFilename().endsWith(extension));
      }
    }
    const output = process.env.JENNY_SCREENSHOTS;
    if (output) {
      mkdirSync(output, {recursive: true});
      for (const width of [1440, 1280]) {
        await page.setViewportSize({width, height: 900});
        await page.locator("#evidence").screenshot({path: join(output, `evidence-${width}.png`)});
      }
    }
    assert.equal((await context.request.get(url + "/api/v1/snapshots/99999/evidence")).status(), 404);
    const invalid = await context.request.post(url + "/api/v1/thesis", {data: {}});
    assert.equal(invalid.status(), 403);
    await source.getByRole("button", {name: "Validate preview"}).click();
    await page.getByRole("button", {name: "Approve this preview"}).click();
    await commit.getByLabel("Claimed ARR (optional)").fill("2400");
    await commit.getByRole("button", {name: "Create snapshot"}).click();
    await page.locator("#results summary").getByText(/FIN-001.*PASS/).waitFor();
    await page.getByRole("button", {name: "Save schedule"}).click();
    await page.getByText(/Next scheduled retest/).waitFor();
    let scheduled = false;
    for (let attempt = 0; attempt < 20 && !scheduled; attempt++) {
      const reply = await context.request.get(url + "/api/v1/snapshots/2");
      scheduled = (await reply.json()).scheduled_runs.some(run => run.status === "matched_saved_results");
      if (!scheduled) await new Promise(resolve => setTimeout(resolve, 1000));
    }
    assert.ok(scheduled, "Scheduled retest must compare results from the revised snapshot");
    const stripe = page.locator("#stripe");
    await stripe.getByRole("button", {name: "Save connection"}).click();
    await stripe.getByRole("button", {name: "Sync now"}).click();
    await stripe.getByRole("button", {name: "Open complete snapshot #3"}).click();
    const studio = page.locator("#studio");
    await studio.getByLabel("Rule instruction").fill("Flag customer concentration above 55 percent");
    await studio.getByRole("button", {name: "Interpret instruction"}).click();
    await studio.getByText(/Draft interpretation loaded/).waitFor();
    await studio.getByRole("button", {name: "Backtest"}).click();
    await studio.getByText(/Snapshot #3.*FAIL/).waitFor();
    await studio.getByRole("button", {name: "Save draft"}).click();
    await studio.getByText(/Customer concentration.*Draft/).waitFor();
    const reviewContext = await browser.newContext();
    const reviewer = await reviewContext.newPage();
    await reviewer.goto(url + "/login");
    await reviewer.getByLabel("Username").fill("reviewer");
    await reviewer.getByLabel("Password").fill(password);
    await Promise.all([reviewer.waitForURL(url + "/"), reviewer.getByRole("button", {name: "Sign in", exact: true}).click()]);
    const scopedResearch = await reviewContext.request.post(url + "/api/v1/research", {
      headers: {Origin: url}, data: {snapshot: 1, question: "Verify ARR"}
    });
    assert.equal(scopedResearch.status(), 404);
    await reviewer.locator("#snapshots").getByRole("button", {name: /#3/}).click();
    await reviewer.getByRole("button", {name: "Refresh library"}).click();
    await reviewer.getByRole("button", {name: "Approve version"}).click();
    await reviewer.locator("#studio-library").getByText(/v1.*Approved/).waitFor();
    await reviewContext.close();
    await studio.getByRole("button", {name: "Refresh library"}).click();
    await studio.getByRole("button", {name: "Assign version"}).click();
    await studio.getByText(/v1.*Assigned/).waitFor();
    if (output) await studio.screenshot({path: join(output, "studio-approved.png")});
    const arr = page.locator("#results details").filter({has: page.locator("summary").filter({hasText: /FIN-001.*FAIL/})});
    await arr.locator("summary").first().click();
    await arr.getByRole("button", {name: "Grant workspace AI consent"}).click();
    await arr.getByText("Workspace permission recorded", {exact: false}).waitFor();
    await arr.getByLabel("subscriptions:2", {exact: true}).check();
    await arr.getByLabel("Authorize this request", {exact: false}).check();
    await arr.getByRole("button", {name: "Generate investigation draft"}).click();
    await arr.getByText(/synthetic fixture draft/).waitFor();
    if (output) await arr.screenshot({path: join(output, "fixture-investigation.png")});
    await stripe.getByRole("button", {name: "Queue synthetic payout event"}).click();
    for (let attempt = 0; attempt < 22; attempt++) {
      await stripe.getByRole("button", {name: "Refresh sync history"}).click();
      if (await stripe.getByRole("button", {name: "Open complete snapshot #4"}).count()) break;
      await new Promise(resolve => setTimeout(resolve, 850));
    }
    await stripe.getByRole("button", {name: "Open complete snapshot #4"}).click();
    await page.locator("#results summary").getByText(/STUDIO-1.*FAIL/).click();
    await page.getByText("Configured threshold triggered.", {exact: false}).first().waitFor();
    if (output) await page.locator("#results > details").filter({hasText: /STUDIO-1/}).first()
      .screenshot({path: join(output, "studio-finding.png")});
    await page.locator("#results summary").getByText(/STRIPE-001.*FAIL/).click();
    await page.getByText("Automatic Stripe payout differs", {exact: false}).first().waitFor();
    if (output) await stripe.screenshot({path: join(output, "fixture-sync-history.png")});
    const deletion = await context.request.post(url + "/api/v1/workspace-delete", {
      headers: {Origin: url}, data: {workspace: "Synthetic Stripe sandbox", confirmation: "Synthetic Stripe sandbox"}
    });
    assert.equal(deletion.status(), 200);
    assert.equal((await context.request.get(url + "/api/v1/snapshots/4")).status(), 404);
    const fixture = page.locator("#integrations");
    await fixture.getByRole("button", {name: "Save CRM connection"}).click();
    await fixture.getByRole("button", {name: "Sync CRM now"}).click();
    await fixture.getByRole("button", {name: "Open CRM financial snapshot #5"}).click();
    await page.locator("#results summary").filter({hasText: /CRM-001.*PASS/}).waitFor();
    await fixture.getByRole("button", {name: "Queue synthetic agreement change"}).click();
    await fixture.getByRole("button", {name: "Sync CRM now"}).click();
    await fixture.getByRole("button", {name: "Open CRM financial snapshot #6"}).click();
    await page.locator("#results summary").filter({hasText: /CRM-001.*FAIL/}).waitFor();
    await page.locator("#financial-timeline").getByText(/#6/).waitFor();
    await fixture.getByRole("button", {name: "Disconnect CRM"}).click();
    await fixture.getByText(/fixture.*disconnected/i).waitFor();
    const org = await context.request.post(url + "/api/v1/organization", {
      headers: {Origin: url}, data: {action: "provision", name: "Synthetic Advisory", workspace}
    });
    assert.equal(org.status(), 200);
    const invite = await context.request.post(url + "/api/v1/organization", {
      headers: {Origin: url}, data: {action: "invite", recipient: "reviewer", role: "reviewer"}
    });
    assert.equal(invite.status(), 200);
    const invited = await browser.newContext();
    const headers = {Origin: url};
    assert.equal((await invited.request.post(url + "/api/v1/login", {
      headers, data: {username: "reviewer", password}
    })).status(), 200);
    assert.equal((await invited.request.get(url + "/api/v1/snapshots/1")).status(), 404);
    assert.equal((await invited.request.post(url + "/api/v1/organization", {
      headers, data: {action: "accept", token: (await invite.json()).token}
    })).status(), 200);
    assert.equal((await invited.request.get(url + "/api/v1/snapshots/1")).status(), 200);
    assert.equal((await invited.request.post(url + "/api/v1/organization", {
      headers, data: {action: "audit"}
    })).status(), 403);
    await invited.close();
    const crmFixture = await browser.newContext();
    const crmPage = await crmFixture.newPage();
    // The organization migration above changes the original test user's scope.
    // Run a second, isolated check of pre-organization endpoint authorization.
    await crmPage.goto(url + "/login");
    assert.equal((await crmFixture.request.get(url + "/api/v1/crm?workspace=CRM%20fixture%20Freshworks")).status(), 401);
    assert.equal((await crmFixture.request.post(url + "/api/v1/research", {
      headers: {Origin: url}, data: {snapshot: 1, question: "Verify ARR"}
    })).status(), 401);
    await crmFixture.close();
    await page.goto(url + "/login");
    await page.getByRole("button", {name: "Sign out"}).click();
    await page.getByText("Signed out.", {exact: true}).waitFor();
    assert.equal((await context.request.get(url + "/api/v1/snapshots")).status(), 401);
    assert.deepEqual(errors, []);
    console.log("Verified browser login/logout, upload, evidence, reports, revision, scheduled retests, Stripe fixture polling, investigation and scoped deletion.");
  } finally {
    if (browser) await browser.close();
    if (server.exitCode === null && server.signalCode === null) {
      server.kill();
      await once(server, "exit");
    }
    rmSync(dir, {recursive: true, force: true});
  }
}

main().catch(error => {
  console.error(error);
  process.exitCode = 1;
});

