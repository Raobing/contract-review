/**
 * @file middleware/notFoundHandler.js
 * @brief API 404 兜底处理，避免未知接口返回 HTML。
 */
const { fail, ApiError } = require('../utils/apiResponse');

const notFoundHandler = (req, res, next) => {
    if (!req.path.startsWith('/api/')) return next();
    return fail(res, new ApiError('ROUTE_NOT_FOUND', '接口不存在。', 404));
};

module.exports = notFoundHandler;
