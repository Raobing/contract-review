/**
 * @file services/authService.js
 * @brief 账号密码认证、密码哈希和 JWT 签发。
 */
const crypto = require('crypto');
const jwt = require('jsonwebtoken');
const db = require('../database');
const { DEFAULT_TENANT_ID, normalizeTenantId } = require('./tenantContext');

const JWT_SECRET = process.env.JWT_SECRET || process.env.ONLYOFFICE_JWT_SECRET || 'contract-review-local-dev-secret';
const JWT_EXPIRES_IN = process.env.JWT_EXPIRES_IN || '8h';
const REFRESH_TOKEN_DAYS = Number(process.env.REFRESH_TOKEN_DAYS || 7);

const hashPassword = (password, salt = crypto.randomBytes(16).toString('hex')) => {
    const hash = crypto.pbkdf2Sync(String(password), salt, 120000, 32, 'sha256').toString('hex');
    return `pbkdf2$${salt}$${hash}`;
};

const verifyPassword = (password, storedHash) => {
    if (!storedHash || !storedHash.startsWith('pbkdf2$')) return false;
    const [, salt, hash] = storedHash.split('$');
    const candidate = hashPassword(password, salt).split('$')[2];
    if (!hash || hash.length !== candidate.length) return false;
    return crypto.timingSafeEqual(Buffer.from(hash, 'hex'), Buffer.from(candidate, 'hex'));
};

const validatePasswordPolicy = (password) => {
    const value = String(password || '');
    const errors = [];
    if (value.length < 8) errors.push('至少 8 位');
    if (!/[A-Z]/.test(value)) errors.push('包含大写字母');
    if (!/[a-z]/.test(value)) errors.push('包含小写字母');
    if (!/[0-9]/.test(value)) errors.push('包含数字');
    if (!/[^A-Za-z0-9]/.test(value)) errors.push('包含特殊字符');
    return { ok: errors.length === 0, errors };
};

const sanitizeUser = (user) => ({
    id: user.id,
    username: user.username,
    display_name: user.display_name || user.username || `用户${user.id}`,
    tenant_id: user.tenant_id || DEFAULT_TENANT_ID,
    department_id: user.department_id || null,
    role: user.role || 'reviewer',
    status: user.status || 'active',
});

const signToken = (user) => jwt.sign({
    sub: String(user.id),
    userId: user.id,
    tenantId: user.tenant_id || DEFAULT_TENANT_ID,
    departmentId: user.department_id || null,
    role: user.role || 'reviewer',
}, JWT_SECRET, { expiresIn: JWT_EXPIRES_IN });

const hashToken = (token) => crypto.createHash('sha256').update(token).digest('hex');

const issueRefreshToken = async (user, req = {}) => {
    const token = crypto.randomBytes(48).toString('base64url');
    const expiresAt = new Date(Date.now() + REFRESH_TOKEN_DAYS * 24 * 60 * 60 * 1000);
    await db('refresh_tokens').insert({
        id: crypto.randomUUID(),
        user_id: user.id,
        tenant_id: user.tenant_id || DEFAULT_TENANT_ID,
        token_hash: hashToken(token),
        user_agent: req.header?.('User-Agent') || null,
        ip_address: req.ip || req.socket?.remoteAddress || null,
        expires_at: expiresAt,
    });
    return token;
};

const rotateRefreshToken = async (refreshToken, req = {}) => {
    const tokenHash = hashToken(refreshToken);
    const tokenRow = await db('refresh_tokens').where({ token_hash: tokenHash }).first();
    if (!tokenRow || tokenRow.revoked_at || new Date(tokenRow.expires_at).getTime() <= Date.now()) {
        return null;
    }
    const user = await db('users').where({ id: tokenRow.user_id, tenant_id: tokenRow.tenant_id }).first();
    if (!user || user.status !== 'active') return null;
    await db('refresh_tokens').where({ id: tokenRow.id }).update({ revoked_at: db.fn.now(), updated_at: db.fn.now() });
    return {
        user,
        token: signToken(user),
        refreshToken: await issueRefreshToken(user, req),
    };
};

const revokeRefreshToken = async (refreshToken) => {
    if (!refreshToken) return;
    await db('refresh_tokens')
        .where({ token_hash: hashToken(refreshToken) })
        .whereNull('revoked_at')
        .update({ revoked_at: db.fn.now(), updated_at: db.fn.now() });
};

const ensureDefaultAdmin = async () => {
    const tenantId = normalizeTenantId(process.env.DEFAULT_TENANT_ID || DEFAULT_TENANT_ID);
    const username = process.env.DEFAULT_ADMIN_USERNAME || 'admin';
    const password = process.env.DEFAULT_ADMIN_PASSWORD || 'Admin@123456';
    const existing = await db('users').where({ tenant_id: tenantId, username }).first();
    if (existing) return existing;
    const fingerprint = `account:${tenantId}:${username}`;
    const [row] = await db('users').insert({
        fingerprint_id: fingerprint,
        tenant_id: tenantId,
        username,
        display_name: '系统管理员',
        password_hash: hashPassword(password),
        password_changed_at: db.fn.now(),
        role: 'admin',
        status: 'active',
    }).returning('*');
    return row;
};

module.exports = {
    hashPassword,
    verifyPassword,
    validatePasswordPolicy,
    sanitizeUser,
    signToken,
    issueRefreshToken,
    rotateRefreshToken,
    revokeRefreshToken,
    ensureDefaultAdmin,
};
