import axios from 'axios';
import { clearAuthSession, getAuthToken, getRefreshToken, getUserId, setAuthSession } from './user';

const apiClient = axios.create({
    baseURL: (import.meta.env.VITE_APP_BACKEND_API_URL || 'http://localhost:3000') + '/api',
    headers: {
        'Content-Type': 'application/json'
    }
});

// 使用拦截器，在每个请求中自动注入用户ID到请求头
apiClient.interceptors.request.use(config => {
    const token = getAuthToken();
    if (token) {
        config.headers.Authorization = `Bearer ${token}`;
    }
    const userId = getUserId();
    if (userId) {
        config.headers['X-User-ID'] = userId;
    }
    return config;
}, error => {
    return Promise.reject(error);
});

let refreshPromise = null;
apiClient.interceptors.response.use(response => response, async error => {
    const original = error.config;
    const authEndpoint = String(original?.url || '').startsWith('/auth/');
    if (error.response?.status === 401 && !original?._retry && !authEndpoint && getRefreshToken()) {
        original._retry = true;
        refreshPromise = refreshPromise || apiClient.post('/auth/refresh', { refreshToken: getRefreshToken() })
            .then(res => {
                setAuthSession(res.data);
                return res.data.token;
            })
            .finally(() => {
                refreshPromise = null;
            });
        try {
            const token = await refreshPromise;
            original.headers.Authorization = `Bearer ${token}`;
            return apiClient(original);
        } catch (refreshError) {
            clearAuthSession();
            return Promise.reject(refreshError);
        }
    }
    return Promise.reject(error);
});

export default {
    uploadContract(formData) {
        return apiClient.post('/contracts/upload', formData, {
            headers: {
                'Content-Type': 'multipart/form-data'
            }
        });
    },

    preAnalyzeContract(payload) {
        return apiClient.post('/contracts/pre-analyze', payload);
    },

    analyzeContract(payload) {
        // Payload now contains { contractId, contractType, userPerspective, reviewPoints, corePurposes }
        return apiClient.post('/contracts/analyze', payload);
    },

    getAnalyzeStatus(contractId) {
        return apiClient.get(`/contracts/analyze-status/${contractId}`);
    },

    reviewSelectedText(payload) {
        return apiClient.post('/contracts/review-text', payload);
    },

    getFocusedReviews(contractId) {
        return apiClient.get(`/contracts/${contractId}/focused-reviews`);
    },

    deleteFocusedReview(reviewId) {
        return apiClient.delete(`/contracts/focused-reviews/${reviewId}`);
    },

    replaceContractText(contractId, payload) {
        return apiClient.post(`/contracts/${contractId}/replace-text`, payload);
    },

    batchReplaceContractText(contractId, payload) {
        return apiClient.post(`/contracts/${contractId}/batch-replace-text`, payload);
    },

    getContractVersions(contractId) {
        return apiClient.get(`/contracts/${contractId}/versions`);
    },

    getContractDiff(contractId, params = {}) {
        return apiClient.get(`/contracts/${contractId}/diff`, { params });
    },

    exportReviewReport(contractId, format = 'html') {
        return apiClient.get(`/contracts/${contractId}/export-report`, {
            params: { format },
            responseType: 'blob'
        });
    },

    downloadPdfAnnotations(contractId) {
        return apiClient.get(`/contracts/${contractId}/pdf-annotations`, { responseType: 'blob' });
    },

    createContractGroup(payload) {
        return apiClient.post('/contracts/groups', payload);
    },

    analyzeContractGroup(groupId) {
        return apiClient.post(`/contracts/groups/${groupId}/analyze`);
    },

    getContractGroup(groupId) {
        return apiClient.get(`/contracts/groups/${groupId}`);
    },

    exportContractGroup(groupId, format = 'html') {
        return apiClient.get(`/contracts/groups/${groupId}/export`, {
            params: { format },
            responseType: 'blob'
        });
    },

    deleteContractGroup(groupId) {
        return apiClient.delete(`/contracts/groups/${groupId}`);
    },

    getFreshEditorConfig(contractId) {
        return apiClient.get(`/contracts/${contractId}/editor-config`);
    },

    forceSaveContract(contractId, payload = {}) {
        return apiClient.post(`/contracts/${contractId}/force-save`, payload);
    },

    // 3.1 条款级增量审查:对比当前合同与上一版本,仅审查变更条款
    reviewIncremental(contractId, payload = {}) {
        return apiClient.post(`/contracts/${contractId}/review-incremental`, payload);
    },

    // 4.1 谈判博弈模拟:对修改建议模拟对方立场反向论证
    simulateNegotiation(contractId, payload = {}) {
        return apiClient.post(`/contracts/${contractId}/simulate-negotiation`, payload);
    },

    // 4.3 行业标准条款库
    listStandards(params = {}) {
        return apiClient.get('/standards', { params });
    },
    createStandard(payload) {
        return apiClient.post('/standards', payload);
    },
    updateStandard(id, payload) {
        return apiClient.put(`/standards/${id}`, payload);
    },
    deleteStandard(id) {
        return apiClient.delete(`/standards/${id}`);
    },
    compareStandards(payload) {
        return apiClient.post('/standards/compare', payload);
    },

    getHistory() {
        return apiClient.get('/contracts/history');
    },

    identifyUser(payload) {
        return apiClient.post('/users/identify', payload);
    },
    login(payload) {
        return apiClient.post('/auth/login', payload);
    },
    getCurrentUser() {
        return apiClient.get('/auth/me');
    },
    logout() {
        return apiClient.post('/auth/logout', { refreshToken: getRefreshToken() });
    },

    // This function is now corrected to fetch history for the current user via headers
    // The userId parameter is kept for compatibility with the calling component but is no longer used in the URL.
    getUserHistory(userId) {
        console.log(`Fetching history for user ${userId} (via headers)`);
        return apiClient.get('/contracts'); // Corrected endpoint
    },

    getContractDetails(contractId) {
        // The interceptor will handle adding the user ID header
        return apiClient.get(`/contracts/${contractId}`);
    },

    deleteContract(contractId) {
        // The interceptor will handle adding the user ID header for any potential backend checks
        return apiClient.delete(`/contracts/${contractId}`);
    },

    getContractHistory() {
        return apiClient.get('/contracts');
    },
    listContractLedger(params = {}) {
        return apiClient.get('/contracts/ledger', { params });
    },
    exportContractLedger(params = {}) {
        return apiClient.get('/contracts/ledger', { params: { ...params, format: 'csv' }, responseType: 'blob' });
    },

    getQAHistory(sessionId, contractId) {
        const params = {};
        if (contractId !== undefined && contractId !== null) {
            params.contractId = contractId;
        } else {
            // 未选择合同时，只查询未关联合同的历史记录
            params.contractId = 'none';
        }
        return apiClient.get(`/qa/history/${sessionId}`, { params });
    },

    askQA(data) {
        return apiClient.post('/qa/ask', data);
    },

    getQaStreamUrl() {
        return `${apiClient.defaults.baseURL}/qa/ask-stream`;
    },

    searchKnowledge(query = '', params = {}) {
        return apiClient.get('/knowledge/search', { params: { q: query, ...params } });
    },

    listKnowledge(params = {}) {
        return apiClient.get('/knowledge/list', { params });
    },

    importKnowledge(laws) {
        return apiClient.post('/knowledge/import', { laws });
    },

    batchImportKnowledge(formData) {
        return apiClient.post('/knowledge/batch-import', formData, {
            headers: { 'Content-Type': 'multipart/form-data' }
        });
    },

    deleteKnowledge(payload) {
        return apiClient.delete('/knowledge', { data: payload });
    },

    deleteKnowledgeById(id) {
        return apiClient.delete(`/knowledge/${id}`);
    },

    downloadKnowledgeTemplate(type = 'law') {
        return apiClient.get('/knowledge/template', { params: { type }, responseType: 'blob' });
    },

    getVectorStatus() {
        return apiClient.get('/knowledge/vector-status');
    },

    getReviewTemplates() {
        return apiClient.get('/templates');
    },

    listApprovalFlows() {
        return apiClient.get('/approvals/flows');
    },
    createApprovalFlow(payload) {
        return apiClient.post('/approvals/flows', payload);
    },
    submitApproval(contractId) {
        return apiClient.post(`/approvals/contracts/${contractId}/submit`);
    },
    listApprovalTasks(params = {}) {
        return apiClient.get('/approvals/tasks', { params });
    },
    decideApprovalTask(taskId, payload) {
        return apiClient.post(`/approvals/tasks/${taskId}/decision`, payload);
    },
    transferApprovalTask(taskId, payload) {
        return apiClient.post(`/approvals/tasks/${taskId}/transfer`, payload);
    },
    urgeApprovalTask(taskId, payload = {}) {
        return apiClient.post(`/approvals/tasks/${taskId}/urge`, payload);
    },
    withdrawApprovalInstance(instanceId, payload = {}) {
        return apiClient.post(`/approvals/instances/${instanceId}/withdraw`, payload);
    },
    listApprovalEvents(instanceId) {
        return apiClient.get(`/approvals/instances/${instanceId}/events`);
    },

    syncRisksFromAnalysis(contractId) {
        return apiClient.post(`/risks/contracts/${contractId}/sync-from-analysis`);
    },
    listContractRisks(contractId) {
        return apiClient.get(`/risks/contracts/${contractId}`);
    },
    updateRiskStatus(riskId, payload) {
        return apiClient.patch(`/risks/${riskId}`, payload);
    },

    getTenantInfo() {
        return apiClient.get('/organization/tenant');
    },
    listDepartments() {
        return apiClient.get('/organization/departments');
    },
    createDepartment(payload) {
        return apiClient.post('/organization/departments', payload);
    },
    listOrganizationUsers() {
        return apiClient.get('/organization/users');
    },
    createOrganizationUser(payload) {
        return apiClient.post('/organization/users', payload);
    },
    updateOrganizationUser(userId, payload) {
        return apiClient.patch(`/organization/users/${userId}`, payload);
    },
    unlockOrganizationUser(userId) {
        return apiClient.post(`/organization/users/${userId}/unlock`);
    },
    resetOrganizationUserPassword(userId, payload) {
        return apiClient.post(`/organization/users/${userId}/reset-password`, payload);
    },
    listOrganizationRoles() {
        return apiClient.get('/organization/roles');
    },
    updateRolePermissions(role, payload) {
        return apiClient.put(`/organization/roles/${role}/permissions`, payload);
    },
    listAuditLogs(params = {}) {
        return apiClient.get('/audit/logs', { params });
    },
    exportAuditLogs(params = {}) {
        return apiClient.get('/audit/logs', { params: { ...params, format: 'csv' }, responseType: 'blob' });
    },
    listSystemJobs() {
        return apiClient.get('/system/jobs');
    },
    createSystemJob(payload) {
        return apiClient.post('/system/jobs', payload);
    },
    retrySystemJob(jobId) {
        return apiClient.post(`/system/jobs/${jobId}/retry`);
    },
    cancelSystemJob(jobId) {
        return apiClient.post(`/system/jobs/${jobId}/cancel`);
    },
    getSystemHealth() {
        return apiClient.get('/system/health');
    },
    getMigrationStatus() {
        return apiClient.get('/system/migrations/status');
    },
    getProductionConfigCheck() {
        return apiClient.get('/system/config-check');
    },
    getSystemMetrics() {
        return apiClient.get('/system/metrics');
    },
    evaluateSystemAlerts() {
        return apiClient.post('/system/alerts/evaluate');
    },
    listSystemAlerts(params = {}) {
        return apiClient.get('/system/alerts', { params });
    },
    resolveSystemAlert(alertId) {
        return apiClient.post(`/system/alerts/${alertId}/resolve`);
    },
    listStorageObjects(params = {}) {
        return apiClient.get('/system/storage/objects', { params });
    },
    getStorageObjectStat(contractId) {
        return apiClient.get(`/system/storage/objects/${contractId}/stat`);
    },
    getStorageObjectPresignedUrl(contractId) {
        return apiClient.get(`/system/storage/objects/${contractId}/presigned-url`);
    },
    updateContractLifecycle(contractId, payload) {
        return apiClient.post(`/contracts/${contractId}/lifecycle`, payload);
    },

    listCounterparties(params = {}) {
        return apiClient.get('/business/counterparties', { params });
    },
    createCounterparty(payload) {
        return apiClient.post('/business/counterparties', payload);
    },
    updateCounterparty(id, payload) {
        return apiClient.patch(`/business/counterparties/${id}`, payload);
    },
    listContractApplications(params = {}) {
        return apiClient.get('/business/applications', { params });
    },
    createContractApplication(payload) {
        return apiClient.post('/business/applications', payload);
    },
    updateContractApplication(id, payload) {
        return apiClient.patch(`/business/applications/${id}`, payload);
    },
    listContractObligations(contractId) {
        return apiClient.get(`/business/contracts/${contractId}/obligations`);
    },
    createContractObligation(contractId, payload) {
        return apiClient.post(`/business/contracts/${contractId}/obligations`, payload);
    },
    updateContractObligation(id, payload) {
        return apiClient.patch(`/business/obligations/${id}`, payload);
    },
    listNotifications(params = {}) {
        return apiClient.get('/business/notifications', { params });
    },
    markNotificationRead(id) {
        return apiClient.patch(`/business/notifications/${id}/read`);
    },
    getBusinessWorkbench() {
        return apiClient.get('/business/workbench');
    },
    scanBusinessReminders() {
        return apiClient.post('/business/reminders/scan');
    },

    listRiskRules() {
        return apiClient.get('/risk-control/rules');
    },
    createRiskRule(payload) {
        return apiClient.post('/risk-control/rules', payload);
    },
    updateRiskRule(id, payload) {
        return apiClient.patch(`/risk-control/rules/${id}`, payload);
    },
    assessContractRisk(contractId) {
        return apiClient.post(`/risk-control/contracts/${contractId}/assess`);
    },
    getContractRiskAssessment(contractId) {
        return apiClient.get(`/risk-control/contracts/${contractId}/assessment`);
    },
    listRiskAssessments(params = {}) {
        return apiClient.get('/risk-control/assessments', { params });
    },
    listRiskExceptions(params = {}) {
        return apiClient.get('/risk-control/exceptions', { params });
    },
    createRiskException(payload) {
        return apiClient.post('/risk-control/exceptions', payload);
    },
    decideRiskException(id, payload) {
        return apiClient.post(`/risk-control/exceptions/${id}/decision`, payload);
    },
    getRiskDashboard() {
        return apiClient.get('/risk-control/dashboard');
    }
};

export { apiClient };
