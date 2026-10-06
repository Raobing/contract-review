/**
 * @file scripts/check-production-config.js
 * @brief 生产配置安全检查，避免默认密钥和弱配置上线。
 */
const fs = require('fs');
const path = require('path');

const envPath = path.join(__dirname, '..', '.env');
if (fs.existsSync(envPath)) {
    const content = fs.readFileSync(envPath, 'utf8');
    for (const line of content.split(/\r?\n/)) {
        const trimmed = line.trim();
        if (!trimmed || trimmed.startsWith('#')) continue;
        const idx = trimmed.indexOf('=');
        if (idx <= 0) continue;
        const key = trimmed.slice(0, idx).trim();
        const value = trimmed.slice(idx + 1).trim().replace(/^['"]|['"]$/g, '');
        if (process.env[key] === undefined) process.env[key] = value;
    }
}

const failures = [];
const warnings = [];

const isDefaultSecret = (value = '') => !value
    || value.includes('change-me')
    || value.includes('your-')
    || value === 'contract_review'
    || value === '1234'
    || value.length < 16;

if (process.env.JWT_AUTH_ENABLED !== 'true') {
    warnings.push('JWT_AUTH_ENABLED 未开启，当前仍兼容 X-User-ID 演示模式。');
}

if (process.env.JWT_AUTH_ENABLED === 'true' && isDefaultSecret(process.env.JWT_SECRET)) {
    failures.push('JWT_SECRET 不能为空或默认值。');
}

if (process.env.JWT_AUTH_ENABLED === 'true' && Number(process.env.REFRESH_TOKEN_DAYS || 0) <= 0) {
    failures.push('REFRESH_TOKEN_DAYS 必须大于 0。');
}

if (isDefaultSecret(process.env.ONLYOFFICE_JWT_SECRET)) {
    failures.push('ONLYOFFICE_JWT_SECRET 不能为空或默认值。');
}

if (process.env.DATABASE_URL && process.env.DATABASE_URL.includes('contract_review:contract_review')) {
    failures.push('DATABASE_URL 使用了默认数据库账号密码。');
}

if (process.env.STORAGE_PROVIDER === 'minio') {
    if (isDefaultSecret(process.env.MINIO_SECRET_KEY) || process.env.MINIO_SECRET_KEY === 'minioadmin') {
        failures.push('MINIO_SECRET_KEY 不能为空或默认值。');
    }
    if (process.env.MINIO_REQUIRED !== 'true') {
        warnings.push('MINIO_REQUIRED 未开启，MinIO 故障时会降级保留本地缓存。');
    }
}

if (Number(process.env.API_RATE_LIMIT_MAX || 0) <= 0) {
    failures.push('API_RATE_LIMIT_MAX 必须大于 0。');
}

if (!process.env.LLM_API_KEY || process.env.LLM_API_KEY.includes('your-')) {
    warnings.push('LLM_API_KEY 未配置真实值，AI 审查能力可能不可用。');
}

warnings.forEach((msg) => console.warn(`[config:warn] ${msg}`));
failures.forEach((msg) => console.error(`[config:fail] ${msg}`));

if (failures.length > 0) {
    process.exit(1);
}

console.log('[config] production config check passed.');
