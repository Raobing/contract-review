const test = require('node:test');
const assert = require('node:assert/strict');
const {
    canAccessContractRecord,
    canReadSensitiveContract,
    redactContractForPrincipal,
    redactSensitiveObject,
} = require('../services/dataSecurity');

test('contract access is tenant isolated and owner/privileged aware', () => {
    const contract = { tenant_id: 'tenant-a', user_id: 2, owner_department_id: 9 };
    assert.equal(canAccessContractRecord({ tenantId: 'tenant-b', userId: 2, role: 'admin' }, contract), false);
    assert.equal(canAccessContractRecord({ tenantId: 'tenant-a', userId: 2, role: 'reviewer' }, contract), true);
    assert.equal(canAccessContractRecord({ tenantId: 'tenant-a', userId: 7, departmentId: 9, role: 'business_user' }, contract), true);
    assert.equal(canAccessContractRecord({ tenantId: 'tenant-a', userId: 7, role: 'legal_manager' }, contract), true);
});

test('sensitive contract content is hidden from non privileged non owners', () => {
    const contract = {
        tenant_id: 'default',
        user_id: 1,
        sensitivity_level: 'secret',
        original_filename: '战略并购合同.docx',
        storage_path: 'D:/private/file.docx',
        object_key: 'default/contracts/1/file.docx',
        analysis_result: '{"risk":true}',
    };
    assert.equal(canReadSensitiveContract({ userId: 2, role: 'reviewer' }, contract), false);
    const redacted = redactContractForPrincipal(contract, { userId: 2, role: 'reviewer' });
    assert.equal(redacted.redacted, true);
    assert.equal(redacted.storage_path, undefined);
    assert.equal(redacted.analysis_result, undefined);
    assert.match(redacted.original_filename, /\*/);
});

test('redactSensitiveObject removes credentials recursively', () => {
    const result = redactSensitiveObject({
        token: 'abc',
        nested: {
            api_key: 'secret',
            ok: 'value',
        },
        list: [{ password: 'pwd' }],
    });
    assert.equal(result.token, '[REDACTED]');
    assert.equal(result.nested.api_key, '[REDACTED]');
    assert.equal(result.nested.ok, 'value');
    assert.equal(result.list[0].password, '[REDACTED]');
});
