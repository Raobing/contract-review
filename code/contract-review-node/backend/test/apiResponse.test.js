const test = require('node:test');
const assert = require('node:assert/strict');
const { ApiError, badRequest, forbidden } = require('../utils/apiResponse');

test('ApiError carries code, status, message and details', () => {
    const err = new ApiError('TEST_CODE', '测试错误', 418, { field: 'name' });
    assert.equal(err.code, 'TEST_CODE');
    assert.equal(err.message, '测试错误');
    assert.equal(err.status, 418);
    assert.deepEqual(err.details, { field: 'name' });
});

test('badRequest helper creates a 400 error', () => {
    const err = badRequest('参数错误', { id: 'required' });
    assert.equal(err.code, 'BAD_REQUEST');
    assert.equal(err.status, 400);
    assert.deepEqual(err.details, { id: 'required' });
});

test('forbidden helper creates a 403 error', () => {
    const err = forbidden();
    assert.equal(err.code, 'FORBIDDEN');
    assert.equal(err.status, 403);
});

test('fail response keeps legacy error alias', () => {
    const { fail } = require('../utils/apiResponse');
    const res = {
        req: { id: 'req-1' },
        statusCode: 200,
        status(code) {
            this.statusCode = code;
            return this;
        },
        json(payload) {
            this.payload = payload;
            return payload;
        },
    };
    fail(res, badRequest('参数错误'));
    assert.equal(res.statusCode, 400);
    assert.equal(res.payload.message, '参数错误');
    assert.equal(res.payload.error, '参数错误');
    assert.equal(res.payload.requestId, 'req-1');
});
