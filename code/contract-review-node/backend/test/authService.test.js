const test = require('node:test');
const assert = require('node:assert/strict');
const jwt = require('jsonwebtoken');
const { hashPassword, sanitizeUser, signToken, validatePasswordPolicy, verifyPassword } = require('../services/authService');

test('password hash verifies correct password and rejects wrong password', () => {
    const hash = hashPassword('StrongPass@123');
    assert.equal(verifyPassword('StrongPass@123', hash), true);
    assert.equal(verifyPassword('wrong-password', hash), false);
    assert.equal(verifyPassword('StrongPass@123', 'pbkdf2$bad$hash'), false);
});

test('password policy requires enterprise complexity', () => {
    assert.equal(validatePasswordPolicy('ChangeMe@123').ok, true);
    const weak = validatePasswordPolicy('password');
    assert.equal(weak.ok, false);
    assert.ok(weak.errors.length >= 2);
});

test('sanitizeUser removes password hash from user payload', () => {
    const user = sanitizeUser({
        id: 1,
        username: 'admin',
        display_name: '管理员',
        tenant_id: 'default',
        role: 'admin',
        status: 'active',
        password_hash: 'secret',
    });
    assert.equal(user.password_hash, undefined);
    assert.equal(user.username, 'admin');
});

test('signToken contains tenant and role claims', () => {
    const token = signToken({ id: 1, tenant_id: 'default', role: 'admin' });
    const payload = jwt.decode(token);
    assert.equal(payload.userId, 1);
    assert.equal(payload.tenantId, 'default');
    assert.equal(payload.role, 'admin');
});
