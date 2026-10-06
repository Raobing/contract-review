const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

const root = path.join(__dirname, '..', '..');

test('OpenAPI documents enterprise workflow and ops endpoints', () => {
    const spec = fs.readFileSync(path.join(root, 'docs', '接口文档.yaml'), 'utf8');
    [
        '/approvals/instances/{instanceId}/events',
        '/business/workbench',
        '/business/reminders/scan',
        '/business/notifications',
        '/system/metrics',
        '/system/jobs',
        '/system/alerts',
        '/system/storage/objects',
    ].forEach((apiPath) => assert.match(spec, new RegExp(apiPath.replace(/[{}]/g, '\\$&'))));
});

test('enterprise governance migration contains production schema extensions', () => {
    const migration = fs.readFileSync(path.join(__dirname, '..', 'migrations', '202609220002_enterprise_governance_extensions.js'), 'utf8');
    [
        'approval_events',
        'monitor_alerts',
        'llm_call_logs',
        'signed_at',
        'expiry_date',
        'archived_by',
    ].forEach((name) => assert.match(migration, new RegExp(name)));
});
