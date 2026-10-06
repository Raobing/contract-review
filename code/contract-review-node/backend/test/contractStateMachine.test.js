const test = require('node:test');
const assert = require('node:assert/strict');
const { canTransition, validateContractAction } = require('../services/contractStateMachine');

test('state machine allows normal approved contract signing path', () => {
    assert.equal(canTransition('approved', 'signed'), true);
    const result = validateContractAction({
        lifecycle_status: 'approved',
        approval_status: 'approved',
        risk_status: 'cleared',
    }, 'mark_signed');
    assert.equal(result.ok, true);
    assert.equal(result.target, 'signed');
});

test('state machine blocks signing before approval', () => {
    const result = validateContractAction({
        lifecycle_status: 'reviewed',
        approval_status: 'pending',
        risk_status: 'cleared',
    }, 'mark_signed');
    assert.equal(result.ok, false);
    assert.equal(result.status, 409);
});

test('state machine blocks signing when open risks remain', () => {
    const result = validateContractAction({
        lifecycle_status: 'approved',
        approval_status: 'approved',
        risk_status: 'open',
    }, 'mark_signed');
    assert.equal(result.ok, false);
    assert.match(result.error, /开放风险|风险/);
});

test('state machine blocks illegal lifecycle jump', () => {
    const result = validateContractAction({
        lifecycle_status: 'draft',
        approval_status: 'not_submitted',
        risk_status: 'not_reviewed',
    }, 'archive');
    assert.equal(result.ok, false);
    assert.equal(result.status, 409);
});
