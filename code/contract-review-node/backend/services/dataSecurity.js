/**
 * @file services/dataSecurity.js
 * @brief 数据访问控制与敏感信息脱敏工具。
 */

const PRIVILEGED_ROLES = new Set(['admin', 'legal_manager', 'risk_manager', 'auditor']);
const HIGH_SENSITIVITY = new Set(['confidential', 'secret', 'restricted']);

const canReadSensitiveContract = (principal = {}, contract = {}) => {
    const role = principal.role || 'anonymous';
    if (PRIVILEGED_ROLES.has(role)) return true;
    if (Number(contract.user_id) === Number(principal.userId)) return true;
    if (contract.owner_department_id && principal.departmentId && Number(contract.owner_department_id) === Number(principal.departmentId)) {
        return true;
    }
    return !HIGH_SENSITIVITY.has(String(contract.sensitivity_level || '').toLowerCase());
};

const canAccessContractRecord = (principal = {}, contract = {}) => {
    if (!contract || contract.tenant_id !== principal.tenantId) return false;
    if (PRIVILEGED_ROLES.has(principal.role)) return true;
    if (Number(contract.user_id) === Number(principal.userId)) return true;
    if (contract.owner_department_id && principal.departmentId && Number(contract.owner_department_id) === Number(principal.departmentId)) return true;
    return false;
};

const maskString = (value, visible = 4) => {
    const text = String(value || '');
    if (!text) return '';
    if (text.length <= visible) return '*'.repeat(text.length);
    return `${text.slice(0, visible)}${'*'.repeat(Math.min(8, text.length - visible))}`;
};

const redactSensitiveObject = (value) => {
    if (Array.isArray(value)) return value.map(redactSensitiveObject);
    if (!value || typeof value !== 'object') return value;
    return Object.fromEntries(Object.entries(value).map(([key, item]) => {
        if (/password|secret|token|api[_-]?key|authorization|cookie/i.test(key)) return [key, '[REDACTED]'];
        return [key, redactSensitiveObject(item)];
    }));
};

const redactContractForPrincipal = (contract = {}, principal = {}) => {
    if (canReadSensitiveContract(principal, contract)) return contract;
    return {
        ...contract,
        original_filename: maskString(contract.original_filename, 6),
        storage_path: undefined,
        object_key: undefined,
        document_key: undefined,
        analysis_result: undefined,
        analysis_partial_result: undefined,
        pre_analysis_data: undefined,
        pre_analysis_cache: undefined,
        redacted: true,
    };
};

module.exports = {
    canAccessContractRecord,
    canReadSensitiveContract,
    redactContractForPrincipal,
    redactSensitiveObject,
};
