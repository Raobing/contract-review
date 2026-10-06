/**
 * @file utils/apiResponse.js
 * @brief 统一 API 成功/失败响应与错误对象工具。
 */

class ApiError extends Error {
    constructor(code, message, status = 500, details = null) {
        super(message);
        this.name = 'ApiError';
        this.code = code || 'INTERNAL_ERROR';
        this.status = status || 500;
        this.details = details;
    }
}

const ok = (res, data = {}, meta = {}) => res.json({
    success: true,
    data,
    meta: {
        requestId: res.req?.id || null,
        ...meta,
    },
});

const fail = (res, error, fallbackStatus = 500) => {
    const status = error?.status || error?.statusCode || fallbackStatus;
    const code = error?.code || 'INTERNAL_ERROR';
    const message = error?.message || '服务器处理请求时发生错误。';
    return res.status(status).json({
        success: false,
        code,
        message,
        error: message,
        requestId: res.req?.id || null,
        details: error?.details || undefined,
    });
};

const notFound = (message = '资源不存在或无权访问。') => new ApiError('NOT_FOUND', message, 404);
const unauthorized = (message = '请先完成认证。') => new ApiError('UNAUTHORIZED', message, 401);
const forbidden = (message = '当前账号无权执行该操作。') => new ApiError('FORBIDDEN', message, 403);
const badRequest = (message = '请求参数不合法。', details = null) => new ApiError('BAD_REQUEST', message, 400, details);

module.exports = {
    ApiError,
    ok,
    fail,
    notFound,
    unauthorized,
    forbidden,
    badRequest,
};
