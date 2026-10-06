<template>
  <main class="risk-page">
    <section class="risk-head">
      <div>
        <p class="eyebrow">风险整改</p>
        <h1>合同风险闭环</h1>
      </div>
      <button class="secondary-button" @click="loadHistory">刷新合同</button>
    </section>

    <section class="risk-grid">
      <aside class="panel contract-list">
        <h2>已审合同</h2>
        <button
          v-for="item in contracts"
          :key="item.id"
          :class="['contract-item', selectedContract?.id === item.id ? 'active' : '']"
          @click="selectContract(item)"
        >
          <span>{{ item.original_filename }}</span>
          <small>{{ riskStatusText(item.risk_status) }} · {{ item.risk_count || 0 }} 项</small>
        </button>
        <div v-if="contracts.length === 0" class="empty compact">暂无可整改合同</div>
      </aside>

      <section class="panel">
        <div class="panel-head">
          <div>
            <h2>{{ selectedContract?.original_filename || '选择合同查看风险' }}</h2>
            <p v-if="selectedContract">审批：{{ selectedContract.approval_status || '—' }} · 生命周期：{{ selectedContract.lifecycle_status || '—' }}</p>
          </div>
          <button class="primary-button" :disabled="!selectedContract" @click="syncRisks">从审查结果同步风险</button>
        </div>

        <div v-if="loading" class="empty">正在加载风险项...</div>
        <div v-else-if="!selectedContract" class="empty">请从左侧选择一份已审合同</div>
        <div v-else-if="risks.length === 0" class="empty">暂无风险项，或尚未从审查结果同步</div>
        <article v-for="risk in risks" v-else :key="risk.id" class="risk-item">
          <div class="risk-title">
            <h3>{{ risk.title }}</h3>
            <span :class="['severity', severityClass(risk.severity)]">{{ risk.severity }}</span>
            <span :class="['status', risk.status]">{{ riskStatusText(risk.status) }}</span>
          </div>
          <p class="desc">{{ risk.description || '无详细描述' }}</p>
          <p v-if="risk.suggestion" class="suggestion">建议：{{ risk.suggestion }}</p>
          <div class="actions">
            <button class="primary-button" @click="updateRisk(risk, 'resolved')">标记已整改</button>
            <button class="secondary-button" @click="updateRisk(risk, 'accepted')">接受风险</button>
            <button class="secondary-button" @click="updateRisk(risk, 'ignored')">忽略</button>
          </div>
        </article>
      </section>
    </section>
  </main>
</template>

<script>
import { computed, onMounted, ref } from 'vue';
import { ElMessage } from 'element-plus';
import api from '../api';

export default {
  name: 'RisksView',
  setup() {
    const history = ref([]);
    const selectedContract = ref(null);
    const risks = ref([]);
    const loading = ref(false);

    const contracts = computed(() => history.value.filter((item) => item.record_type !== 'group' && (['Reviewed', 'reviewed'].includes(item.status) || item.risk_status)));

    const loadHistory = async () => {
      const res = await api.getContractHistory();
      history.value = Array.isArray(res.data) ? res.data : [];
      if (!selectedContract.value && contracts.value.length) await selectContract(contracts.value[0]);
    };

    const selectContract = async (item) => {
      selectedContract.value = item;
      loading.value = true;
      try {
        const res = await api.listContractRisks(item.id);
        risks.value = res.data.items || [];
      } catch (error) {
        ElMessage.error(error.response?.data?.error || '加载风险项失败');
      } finally {
        loading.value = false;
      }
    };

    const syncRisks = async () => {
      if (!selectedContract.value) return;
      try {
        const res = await api.syncRisksFromAnalysis(selectedContract.value.id);
        ElMessage.success(`已同步 ${res.data.synced || 0} 项风险`);
        await selectContract(selectedContract.value);
        await loadHistory();
      } catch (error) {
        ElMessage.error(error.response?.data?.error || '同步风险失败');
      }
    };

    const updateRisk = async (risk, status) => {
      try {
        await api.updateRiskStatus(risk.id, { status });
        ElMessage.success('风险状态已更新');
        await selectContract(selectedContract.value);
      } catch (error) {
        ElMessage.error(error.response?.data?.error || '更新失败');
      }
    };

    const riskStatusText = (status) => ({
      open: '待整改',
      resolved: '已整改',
      accepted: '已接受',
      ignored: '已忽略',
      cleared: '已清除',
      not_reviewed: '未审查',
    }[status] || status || '—');

    const severityClass = (severity) => {
      if (severity === '高' || severity === 'high') return 'high';
      if (severity === '低' || severity === 'low') return 'low';
      return 'medium';
    };

    onMounted(loadHistory);
    return { history, contracts, selectedContract, risks, loading, loadHistory, selectContract, syncRisks, updateRisk, riskStatusText, severityClass };
  },
};
</script>

<style scoped>
.risk-page { height: calc(100vh - 56px); overflow: auto; padding: 18px; background: #fff; color: #111; font-size: 13px; }
.risk-head { max-width: 1180px; margin: 0 auto 12px; display: flex; align-items: end; justify-content: space-between; gap: 12px; }
.eyebrow { margin: 0 0 4px; color: #666; font-size: 11px; font-weight: 900; }
h1, h2, h3, p { margin: 0; letter-spacing: 0; }
h1 { font-size: 24px; }
.risk-grid { max-width: 1180px; margin: 0 auto; display: grid; grid-template-columns: 310px minmax(0, 1fr); gap: 12px; }
.panel { border-radius: 8px; box-shadow: inset 0 0 0 1px #e5e5e5; padding: 14px; min-height: 420px; }
.panel h2 { font-size: 17px; margin-bottom: 10px; }
.panel-head { display: flex; align-items: center; justify-content: space-between; gap: 12px; margin-bottom: 12px; }
.panel-head p { color: #666; margin-top: 4px; }
button { border: 0; border-radius: 8px; font-weight: 800; cursor: pointer; min-height: 32px; padding: 0 11px; }
button:disabled { opacity: 0.4; cursor: not-allowed; }
.primary-button { color: #fff; background: #111; }
.secondary-button { background: #fff; color: #111; box-shadow: inset 0 0 0 1px #e5e5e5; }
.contract-list { display: flex; flex-direction: column; gap: 8px; }
.contract-item { text-align: left; height: auto; min-height: 54px; padding: 9px; background: #fff; box-shadow: inset 0 0 0 1px #eee; display: grid; gap: 4px; }
.contract-item.active { background: #111; color: #fff; }
.contract-item span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.contract-item small { color: #777; }
.contract-item.active small { color: rgba(255,255,255,.72); }
.empty { padding: 28px; text-align: center; color: #666; background: #fafafa; border-radius: 8px; }
.empty.compact { padding: 14px; }
.risk-item { border: 1px solid #eee; border-radius: 8px; padding: 12px; margin-bottom: 9px; }
.risk-title { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.risk-title h3 { font-size: 14px; }
.severity, .status { border-radius: 999px; padding: 3px 8px; font-size: 12px; font-weight: 900; }
.severity.high { background: #fee2e2; color: #b91c1c; }
.severity.medium { background: #fef3c7; color: #92400e; }
.severity.low { background: #dbeafe; color: #1d4ed8; }
.status { background: #f5f5f5; color: #333; }
.status.open { background: #fee2e2; color: #b91c1c; }
.status.resolved, .status.accepted { background: #dcfce7; color: #166534; }
.desc { color: #333; line-height: 1.55; margin-top: 8px; white-space: pre-line; }
.suggestion { margin-top: 8px; color: #555; background: #fafafa; padding: 8px; border-radius: 8px; }
.actions { margin-top: 10px; display: flex; gap: 8px; flex-wrap: wrap; }
@media (max-width: 900px) { .risk-grid { grid-template-columns: 1fr; } .panel-head { display: block; } .panel-head button { margin-top: 10px; } }
</style>
