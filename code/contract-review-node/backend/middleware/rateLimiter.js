/**
 * @file middleware/rateLimiter.js
 * @brief 轻量级内存限流，保护登录与通用 API。
 */
const buckets = new Map();

const getClientKey = (req, scope) => `${scope}:${req.ip || req.socket?.remoteAddress || 'unknown'}`;

const rateLimit = ({ windowMs = 60_000, max = 60, scope = 'api' } = {}) => (req, res, next) => {
    const now = Date.now();
    const key = getClientKey(req, scope);
    const bucket = buckets.get(key) || { count: 0, resetAt: now + windowMs };
    if (bucket.resetAt <= now) {
        bucket.count = 0;
        bucket.resetAt = now + windowMs;
    }
    bucket.count += 1;
    buckets.set(key, bucket);
    res.setHeader('X-RateLimit-Limit', String(max));
    res.setHeader('X-RateLimit-Remaining', String(Math.max(0, max - bucket.count)));
    res.setHeader('X-RateLimit-Reset', String(Math.ceil(bucket.resetAt / 1000)));
    if (bucket.count > max) {
        return res.status(429).json({ error: '请求过于频繁，请稍后再试。', code: 'RATE_LIMITED' });
    }
    return next();
};

module.exports = { rateLimit };
