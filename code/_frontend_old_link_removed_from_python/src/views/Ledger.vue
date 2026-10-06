<template>
  <main class="ledger-page">
    <section class="ledger-head">
      <div>
        <p class="eyebrow">合同台账</p>
        <h1>合同资产与状态总览</h1>
      </div>
      <div class="actions">
        <button class="secondary-button" @click="exportCsv">导出 CSV</button>
        <button class="primary-button" @click="loadLedger">刷新</button>
      </div>
    </section>

    <section class="filter-bar">
      <input v-model="filters.q" placeholder="搜索合同、立项、相对方" @keyup.enter="loadLedger" />
      <select v-model="filters.lifecycle_status">
        <option value="">全部生命周期</option>
        <option value="draft">草稿</option>
        <option value="reviewed">已审查</option>
        <option value="approved">已批准</option>
        <option value="signed">已签署</option>
        <option value="archived">已归档</option>
      </select>
      <select v-model="filters.risk_status">
        <option value="">全部风险状态</option>
        <option value="not_reviewed">未审查</option>
        <option value="open">开放风险</option>
        <option value="cleared">已清除</option>
      </select>
      <select v-model="filters.approval_status">
        <option value="">全部审批状态</option>
        <option value="not_submitted">未提交</option>
        <option value="pending">审批中</option>
        <option value="approved">已通过</option>
        <option value="rejected">已驳回</option>
      </select>
      <button class="primary-button" @click="loadLedger">查询</button>
    </section>

    <section class="table-panel">
      <table>
        <thead>
          <tr>
            <th>合同</th>
            <th>相对方</th>
            <th>类型/金额</th>
            <th>状态</th>
            <th>部门</th>
            <th>创建时间</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="item in rows" :key="item.id">
            <td>
              <strong>{{ item.original_filename }}</strong>
              <span>{{ item.application_title || '未关联立项' }}</span>
            </td>
            <td>{{ item.counterparty_name || '—' }}</td>
            <td>{{ item.contract_type || '—' }} / {{ money(item.amount, item.currency) }}</td>
            <td>
              <span class="pill">{{ item.lifecycle_status || '—' }}</span>
              <span class="pill">{{ item.approval_status || '—' }}</span>
              <span class="pill risk">{{ item.risk_status || '—' }}</span>
            </td>
            <td>{{ item.department_name || '—' }}</td>
            <td>{{ formatTime(item.created_at) }}</td>
          </tr>
        </tbody>
      </table>
      <div v-if="rows.length === 0" class="empty">暂无台账数据</div>
    </section>
  </main>
</template>

<script>
import { onMounted, ref } from 'vue';
import { ElMessage } from 'element-plus';
import api from '../api';

export default {
  name: 'LedgerView',
  setup() {
    const rows = ref([]);
    const filters = ref({ q: '', lifecycle_status: '', risk_status: '', approval_status: '' });

    const activeFilters = () => Object.fromEntries(Object.entries(filters.value).filter(([, value]) => value !== ''));

    const loadLedger = async () => {
      try {
        const res = await api.listContractLedger(activeFilters());
        rows.value = res.data.items || [];
      } catch (error) {
        ElMessage.error(error.response?.data?.error || '加载台账失败');
      }
    };

    const exportCsv = async () => {
      const res = await api.exportContractLedger(activeFilters());
      const url = URL.createObjectURL(new Blob([res.data], { type: 'text/csv;charset=utf-8' }));
      const link = document.createElement('a');
      link.href = url;
      link.download = 'contract-ledger.csv';
      link.click();
      URL.revokeObjectURL(url);
    };

    const money = (amount, currency) => amount ? `${currency || 'CNY'} ${Number(amount).toLocaleString('zh-CN')}` : '—';
    const formatTime = (value) => value ? new Date(value).toLocaleString('zh-CN') : '—';

    onMounted(loadLedger);
    return { rows, filters, loadLedger, exportCsv, money, formatTime };
  },
};
</script>

<style scoped>
.ledger-page { height: calc(100vh - 56px); overflow: auto; padding: 18px; background: #fff; color: #111; font-size: 13px; }
.ledger-head { max-width: 1220px; margin: 0 auto 12px; display: flex; align-items: end; justify-content: space-between; gap: 12px; }
.eyebrow { margin: 0 0 4px; color: #666; font-size: 11px; font-weight: 900; }
h1, p { margin: 0; letter-spacing: 0; }
h1 { font-size: 24px; }
.actions { display: flex; gap: 8px; }
button { border: 0; border-radius: 8px; min-height: 32px; padding: 0 11px; font-weight: 900; cursor: pointer; }
.primary-button { background: #111; color: #fff; }
.secondary-button { background: #fff; color: #111; box-shadow: inset 0 0 0 1px #e5e5e5; }
.filter-bar { max-width: 1220px; margin: 0 auto 12px; display: grid; grid-template-columns: minmax(260px, 1fr) 160px 160px 160px auto; gap: 8px; }
input, select { height: 34px; border: 1px solid #e5e5e5; border-radius: 8px; padding: 0 10px; background: #fff; }
.table-panel { max-width: 1220px; margin: 0 auto; border-radius: 8px; box-shadow: inset 0 0 0 1px #e5e5e5; overflow: auto; }
table { width: 100%; border-collapse: collapse; min-width: 900px; }
th, td { padding: 11px; border-bottom: 1px solid #eee; text-align: left; vertical-align: top; }
th { color: #666; font-size: 12px; background: #fafafa; }
td strong, td span { display: block; }
td span { color: #666; margin-top: 3px; }
.pill { display: inline-block; border-radius: 999px; padding: 3px 8px; background: #f5f5f5; color: #333; font-weight: 900; margin: 0 4px 4px 0; }
.pill.risk { background: #fef3c7; color: #92400e; }
.empty { padding: 24px; text-align: center; color: #666; }
@media (max-width: 900px) { .filter-bar { grid-template-columns: 1fr; } .ledger-head { display: block; } .actions { margin-top: 10px; } }
</style>
