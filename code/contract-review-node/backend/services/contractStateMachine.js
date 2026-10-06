/**
 * @file services/contractStateMachine.js
 * @brief 合同生命周期状态机与业务前置条件。
 */

const TRANSITIONS = {
    draft: ['reviewed', 'terminated'],
    uploaded: ['reviewed', 'terminated'],
    reviewed: ['approval_pending', 'revision', 'terminated'],
    approval_pending: ['approved', 'rejected', 'revision', 'terminated'],
    approved: ['signed', 'revision', 'terminated'],
    rejected: ['revision', 'terminated'],
    revision: ['reviewed', 'terminated'],
    signed: ['archived', 'terminated'],
    archived: ['revision'],
    terminated: ['revision'],
};

const ACTION_TARGET = {
    submit_approval: 'approval_pending',
    approve: 'approved',
    reject: 'rejected',
    mark_reviewed: 'reviewed',
    mark_signed: 'signed',
    archive: 'archived',
    terminate: 'terminated',
    reopen: 'revision',
};

const normalizeLifecycle = (status) => status || 'draft';

const canTransition = (from, to) => {
    const source = normalizeLifecycle(from);
    return (TRANSITIONS[source] || []).includes(to);
};

const validateContractAction = (contract, action) => {
    const target = ACTION_TARGET[action];
    if (!target) return { ok: false, status: 400, error: '不支持的生命周期动作。' };
    const source = normalizeLifecycle(contract.lifecycle_status);
    if (!canTransition(source, target)) {
        return { ok: false, status: 409, error: `合同状态 ${source} 不允许流转到 ${target}。` };
    }
    if (action === 'submit_approval' && contract.risk_status === 'open') {
        return { ok: false, status: 409, error: '合同仍有待处理风险，不能提交审批。' };
    }
    if (action === 'mark_signed') {
        if (contract.approval_status !== 'approved') {
            return { ok: false, status: 409, error: '合同尚未审批通过，不能标记为已签署。' };
        }
        if (contract.risk_status === 'open') {
            return { ok: false, status: 409, error: '合同仍有开放风险，不能签署。' };
        }
    }
    return { ok: true, target };
};

module.exports = {
    TRANSITIONS,
    ACTION_TARGET,
    canTransition,
    validateContractAction,
};
