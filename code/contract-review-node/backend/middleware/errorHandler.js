/**
 * @file middleware/errorHandler.js
 * @brief Express 统一错误处理中间件。
 */
const { fail } = require('../utils/apiResponse');

const errorHandler = (err, req, res, next) => {
    if (!err) return next();

    if (err.code === 'LIMIT_FILE_SIZE') {
        err.status = 413;
        err.code = 'FILE_TOO_LARGE';
        err.message = '文件大小超过 50MB 限制，请压缩或拆分后上传。';
    } else if (err.message && err.message.startsWith('UNSUPPORTED_FILE_TYPE')) {
        err.status = 400;
        err.code = 'UNSUPPORTED_FILE_TYPE';
        err.message = '仅支持 .docx 和 .pdf 格式的文件。';
    }

    if ((err.status || 500) >= 500) {
        console.error('[ERROR] Unhandled request error:', {
            requestId: req.id,
            method: req.method,
            path: req.path,
            message: err.message,
            stack: err.stack,
        });
    }

    return fail(res, err);
};

module.exports = errorHandler;
