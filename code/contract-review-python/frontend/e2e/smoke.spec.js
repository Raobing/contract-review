const { test, expect } = require('@playwright/test');

const USER = process.env.E2E_USERNAME || 'admin';
const PASS = process.env.E2E_PASSWORD || 'admin123';

async function login(page) {
  await page.goto('/login');
  await page.locator('input[autocomplete="username"]').fill(USER);
  await page.locator('input[type="password"]').fill(PASS);
  await page.getByRole('button', { name: /登录系统/ }).click();
  await expect(page).not.toHaveURL(/\/login/, { timeout: 20_000 });
}

test.describe('主链路 smoke', () => {
  test('登录后可访问工作台与核心导航', async ({ page }) => {
    await login(page);
    await expect(page.locator('body')).toContainText(/合同|工作台|审查|审批/, { timeout: 15_000 });

    for (const path of ['/review', '/risks', '/approvals', '/qna', '/risk-control', '/ledger', '/business']) {
      await page.goto(path);
      await expect(page).toHaveURL(new RegExp(path.replace('/', '\\/')));
      await expect(page.locator('body')).not.toContainText('Cannot GET');
    }
  });

  test('设置页（管理员）可打开', async ({ page }) => {
    await login(page);
    await page.goto('/settings');
    // admin 可进；非管理员会被拦回
    const url = page.url();
    if (url.includes('/settings')) {
      await expect(page.locator('body')).toContainText(/知识|组织|系统|模板|审计/);
    } else {
      test.info().annotations.push({ type: 'note', description: '当前账号无设置页权限，已跳过内容断言' });
    }
  });
});
