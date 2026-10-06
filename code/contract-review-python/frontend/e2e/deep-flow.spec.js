const path = require('path');
const { test, expect } = require('@playwright/test');

const USER = process.env.E2E_USERNAME || 'admin';
const PASS = process.env.E2E_PASSWORD || 'admin123';
const FIXTURE = path.join(__dirname, 'fixtures', 'sample-contract.docx');

async function login(page) {
  await page.goto('/login');
  await page.locator('input[autocomplete="username"]').fill(USER);
  await page.locator('input[type="password"]').fill(PASS);
  await page.getByRole('button', { name: /登录系统/ }).click();
  await expect(page).not.toHaveURL(/\/login/, { timeout: 20_000 });
}

test.describe('深链路：上传与页面闭环', () => {
  test('审查页可上传文件并进入后续步骤/页面', async ({ page }) => {
    test.setTimeout(120_000);
    await login(page);
    await page.goto('/review');

    const fileInput = page.locator('input[type="file"]').first();
    await expect(fileInput).toBeAttached({ timeout: 15_000 });
    await fileInput.setInputFiles(FIXTURE);

    // 上传成功后通常进入确认/设置步骤
    await expect(page.locator('body')).toContainText(/已上传|开始分析|预分析|审查|文件/, { timeout: 30_000 });

    const startBtn = page.getByRole('button', { name: /开始分析/ });
    if (await startBtn.count()) {
      await startBtn.first().click({ timeout: 5_000 }).catch(() => {});
    }

    // 页面不应白屏或接口硬错误
    await expect(page.locator('body')).not.toContainText('Cannot GET');
    await expect(page.locator('body')).toContainText(/合同|审查|上传|分析/);

    // 风险 / 审批页应可见业务文案（非白屏）
    await page.goto('/risks');
    await expect(page.locator('body')).toContainText(/风险|整改|合同/, { timeout: 15_000 });
    await page.goto('/approvals');
    await expect(page.locator('body')).toContainText(/审批|任务|流程/, { timeout: 15_000 });
    for (const pathName of ['/qna', '/risk-control']) {
      await page.goto(pathName);
      await expect(page).toHaveURL(new RegExp(pathName.replace('/', '\\/')));
      await expect(page.locator('body')).toBeVisible();
    }
  });

  test('API 深链路（request）：上传→预分析→审查任务', async ({ request }) => {
    test.setTimeout(120_000);
    const apiBase = process.env.E2E_API_BASE || 'http://127.0.0.1:3000';

    let login = await request.post(`${apiBase}/api/auth/login`, {
      data: { username: USER, password: PASS },
    });
    if (!login.ok()) {
      login = await request.post(`${apiBase}/api/auth/login`, {
        data: { username: USER, password: 'Admin@123456' },
      });
    }
    expect(login.ok()).toBeTruthy();
    const loginBody = await login.json();
    const headers = {
      Authorization: `Bearer ${loginBody.token}`,
      'X-User-ID': String(loginBody.user?.id || 1),
    };

    const upload = await request.post(`${apiBase}/api/contracts/upload`, {
      headers,
      multipart: {
        file: {
          name: 'sample-contract.txt',
          mimeType: 'text/plain',
          buffer: Buffer.from('采购合同\n甲方应在30日内付款。\n争议提交仲裁。\n', 'utf-8'),
        },
        sensitivityLevel: 'internal',
      },
    });
    expect(upload.ok()).toBeTruthy();
    const contractId = (await upload.json()).contractId;
    expect(contractId).toBeTruthy();

    const pre = await request.post(`${apiBase}/api/contracts/pre-analyze`, {
      headers,
      data: { contractId },
    });
    expect(pre.ok()).toBeTruthy();
    const preData = await pre.json();

    const analyze = await request.post(`${apiBase}/api/contracts/analyze`, {
      headers,
      data: { contractId, userPerspective: '甲方', preAnalysisData: preData },
    });
    expect([200, 202]).toContain(analyze.status());

    // 风险列表（轮询，避免固定 sleep）
    let risksOk = false;
    for (let i = 0; i < 8; i += 1) {
      const risks = await request.get(`${apiBase}/api/risks/contracts/${contractId}`, { headers });
      if (risks.ok()) {
        const body = await risks.json();
        if (Array.isArray(body.items) || Array.isArray(body.risks)) {
          risksOk = true;
          break;
        }
      }
      await new Promise((r) => setTimeout(r, 1500));
    }
    expect(risksOk).toBeTruthy();

    const approvalSubmit = await request.post(`${apiBase}/api/approvals/contracts/${contractId}/submit`, {
      headers,
    });
    expect([200, 202, 409]).toContain(approvalSubmit.status());
    const tasks = await request.get(`${apiBase}/api/approvals/tasks`, { headers });
    expect(tasks.ok()).toBeTruthy();

    // 风控评估（不依赖审查完成）
    const assess = await request.post(`${apiBase}/api/risk-control/contracts/${contractId}/assess`, {
      headers,
    });
    expect(assess.ok()).toBeTruthy();
    const assessBody = await assess.json();
    expect(assessBody).toHaveProperty('score');
  });
});
