/**
 * @file routes/auth.js
 * @brief 企业登录认证接口。
 */
const express = require('express');
const db = require('../database');
const { getRequestTenantId } = require('../services/tenantContext');
const {
    issueRefreshToken,
    revokeRefreshToken,
    rotateRefreshToken,
    verifyPassword,
    sanitizeUser,
    signToken,
    ensureDefaultAdmin,
} = require('../services/authService');
const { rateLimit } = require('../middleware/rateLimiter');

const router = express.Router();

router.post('/login', rateLimit({ scope: 'login', windowMs: 60_000, max: 10 }), async (req, res) => {
    const { username, password, tenant_id } = req.body || {};
    if (!username || !password) {
        return res.status(400).json({ error: '用户名和密码必填。' });
    }
    const tenantId = tenant_id || getRequestTenantId(req);
    await ensureDefaultAdmin();
    const user = await db('users').where({ tenant_id: tenantId, username }).first();
    const lockedUntil = user?.locked_until ? new Date(user.locked_until).getTime() : 0;
    if (lockedUntil > Date.now()) {
        return res.status(423).json({ error: '账号暂时锁定，请稍后再试。' });
    }
    if (!user || user.status !== 'active' || !verifyPassword(password, user.password_hash)) {
        if (user) {
            const failedCount = Number(user.failed_login_count || 0) + 1;
            const lockMinutes = Number(process.env.LOGIN_LOCK_MINUTES || 15);
            await db('users').where({ id: user.id }).update({
                failed_login_count: failedCount,
                locked_until: failedCount >= 5 ? new Date(Date.now() + lockMinutes * 60 * 1000) : null,
                updated_at: db.fn.now(),
            });
        }
        return res.status(401).json({ error: '用户名或密码错误。' });
    }
    await db('users').where({ id: user.id }).update({
        last_login_at: db.fn.now(),
        failed_login_count: 0,
        locked_until: null,
        updated_at: db.fn.now(),
    });
    res.json({
        token: signToken(user),
        refreshToken: await issueRefreshToken(user, req),
        user: sanitizeUser(user),
    });
});

router.post('/refresh', rateLimit({ scope: 'refresh', windowMs: 60_000, max: 30 }), async (req, res) => {
    const { refreshToken } = req.body || {};
    if (!refreshToken) return res.status(400).json({ error: 'refreshToken 必填。' });
    const result = await rotateRefreshToken(refreshToken, req);
    if (!result) return res.status(401).json({ error: '刷新令牌无效或已过期。' });
    res.json({
        token: result.token,
        refreshToken: result.refreshToken,
        user: sanitizeUser(result.user),
    });
});

router.get('/me', async (req, res) => {
    const userId = req.principal?.userId;
    if (!userId) return res.status(401).json({ error: '未登录。' });
    const user = await db('users').where({ id: userId, tenant_id: req.principal.tenantId }).first();
    if (!user || user.status !== 'active') return res.status(401).json({ error: '账号不可用。' });
    res.json({ user: sanitizeUser(user) });
});

router.post('/logout', async (req, res) => {
    await revokeRefreshToken(req.body?.refreshToken);
    res.json({ ok: true });
});

module.exports = router;
