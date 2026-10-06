const test = require('node:test');
const assert = require('node:assert/strict');
const { hasPermission, ROLE_PERMISSIONS } = require('../services/permissions');

test('admin has every permission through wildcard', () => {
    assert.equal(hasPermission('admin', 'risk:rule:write'), true);
    assert.equal(hasPermission('admin', 'unknown:anything'), true);
});

test('reviewer can read risk but cannot maintain risk rules', () => {
    assert.equal(hasPermission('reviewer', 'risk:read'), true);
    assert.equal(hasPermission('reviewer', 'risk:rule:write'), false);
});

test('legal manager can maintain knowledge and organization', () => {
    assert.equal(hasPermission('legal_manager', 'knowledge:write'), true);
    assert.equal(hasPermission('legal_manager', 'organization:write'), true);
});

test('role permission registry contains known enterprise roles', () => {
    assert.ok(ROLE_PERMISSIONS.admin);
    assert.ok(ROLE_PERMISSIONS.legal_manager);
    assert.ok(ROLE_PERMISSIONS.risk_manager);
    assert.ok(ROLE_PERMISSIONS.reviewer);
    assert.ok(ROLE_PERMISSIONS.business_user);
});
