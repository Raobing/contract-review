/**
 * @file routes/contracts/lifecycleRoutes.js
 * @brief 合同生命周期状态流转接口。
 */
const db = require('../../database');
const { requireRequestUserId, findOwnedContract, getRequestTenantId } = require('../../services/contractAnalysis/auth');
const { validateContractAction } = require('../../services/contractStateMachine');

const ALLOWED_ACTIONS = {
    mark_signed: { lifecycle_status: 'signed', requiresApproval: true },
    archive: { lifecycle_status: 'archived' },
    terminate: { lifecycle_status: 'terminated' },
    reopen: { lifecycle_status: 'revision' },
};

module.exports = function (router) {
    router.post('/:id/lifecycle', async (req, res) => {
        const userId = requireRequestUserId(req, res);
        if (!userId) return;
        const tenantId = getRequestTenantId(req);
        const action = req.body?.action;
        const rule = ALLOWED_ACTIONS[action];
        if (!rule) return res.status(400).json({ error: '不支持的生命周期动作。' });

        const contract = await findOwnedContract(req.params.id, userId, tenantId);
        if (!contract) return res.status(404).json({ error: '合同不存在或无权访问。' });
        const validation = validateContractAction(contract, action);
        if (!validation.ok) return res.status(validation.status).json({ error: validation.error });
        const updates = {
            lifecycle_status: rule.lifecycle_status,
            updated_at: db.fn.now(),
        };
        if (action === 'mark_signed') {
            updates.signed_at = db.fn.now();
            if (req.body?.effective_date !== undefined) updates.effective_date = req.body.effective_date || null;
            if (req.body?.expiry_date !== undefined) updates.expiry_date = req.body.expiry_date || null;
        }
        if (action === 'archive') {
            updates.archived_at = db.fn.now();
            updates.archived_by = userId;
        }
        await db('contracts').where({ id: contract.id, tenant_id: tenantId }).update(updates);
        res.json({ updated: true, lifecycle_status: rule.lifecycle_status });
    });
};
