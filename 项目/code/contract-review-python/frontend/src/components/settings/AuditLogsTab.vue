<template>
  <section class="audit-tab">
    <div class="section-head">
      <div>
        <h2>审计日志</h2>
        <p>查看当前租户下关键操作记录。</p>
      </div>
      <div class="actions">
        <button class="secondary-button" @click="loadLogs">刷新</button>
        <button class="secondary-button" @click="exportLogs">导出CSV</button>
      </div>
    </div>

    <form class="filters" @submit.prevent="loadLogs">
      <input v-model="filters.action" placeholder="动作" />
      <input v-model="filters.resource_type" placeholder="资源类型" />
      <input v-model="filters.user_id" placeholder="用户ID" />
      <input v-model="filters.ip_address" placeholder="IP地址" />
      <input v-model="filters.start_date" type="date" />
      <input v-model="filters.end_date" type="date" />
      <button class="secondary-button" type="submit">筛选</button>
    </form>

    <div v-if="error" class="empty danger">{{ error }}</div>
    <div v-else-if="logs.length === 0" class="empty">暂无审计日志，或当前账号无审计权限。</div>
    <table v-else class="audit-table">
      <thead>
        <tr>
          <th>时间</th>
          <th>用户</th>
          <th>角色</th>
          <th>动作</th>
          <th>资源</th>
          <th>状态</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="log in logs" :key="log.id">
          <td>{{ formatDate(log.created_at) }}</td>
          <td>{{ log.user_id || '—' }}</td>
          <td>{{ log.actor_role || '—' }}</td>
          <td>{{ log.action }}</td>
          <td>{{ log.resource_type || '—' }} {{ log.resource_id || '' }}</td>
          <td>{{ log.metadata?.status_code || '—' }}</td>
        </tr>
      </tbody>
    </table>
  </section>
</template>

<script>
import { onMounted, ref } from 'vue';
import { ElMessage } from 'element-plus';
import api from '../../api';

export default {
  name: 'AuditLogsTab',
  setup() {
    const logs = ref([]);
    const error = ref('');
    const filters = ref({ action: '', resource_type: '', user_id: '', ip_address: '', start_date: '', end_date: '' });
    const cleanFilters = () => Object.fromEntries(Object.entries(filters.value).filter(([, value]) => value !== '' && value != null));
    const loadLogs = async () => {
      error.value = '';
      try {
        const res = await api.listAuditLogs({ page_size: 50, ...cleanFilters() });
        logs.value = res.data.items || [];
      } catch (err) {
        error.value = err.response?.data?.error || '加载审计日志失败';
      }
    };
    const exportLogs = async () => {
      try {
        const res = await api.exportAuditLogs(cleanFilters());
        const url = URL.createObjectURL(new Blob([res.data], { type: 'text/csv;charset=utf-8' }));
        const link = document.createElement('a');
        link.href = url;
        link.download = 'audit-logs.csv';
        link.click();
        URL.revokeObjectURL(url);
      } catch (err) {
        ElMessage.error(err.response?.data?.error || '导出审计日志失败');
      }
    };
    const formatDate = (value) => value ? new Date(value).toLocaleString('zh-CN') : '—';
    onMounted(loadLogs);
    return { logs, error, filters, loadLogs, exportLogs, formatDate };
  },
};
</script>

<style scoped>
.audit-tab { display: grid; gap: 12px; }
.section-head { display: flex; align-items: end; justify-content: space-between; gap: 12px; }
h2, p { margin: 0; letter-spacing: 0; }
h2 { font-size: 18px; }
p { color: #666; }
button { border: 0; border-radius: 8px; font-weight: 800; cursor: pointer; min-height: 32px; padding: 0 11px; }
.secondary-button { background: #fff; color: #111; box-shadow: inset 0 0 0 1px #e5e5e5; }
.actions { display: flex; gap: 8px; }
.filters { display: grid; grid-template-columns: repeat(7, minmax(0, 1fr)); gap: 8px; }
input { height: 34px; border: 1px solid #e5e5e5; border-radius: 8px; padding: 0 10px; font-size: 13px; min-width: 0; }
.empty { padding: 22px; text-align: center; color: #666; background: #fafafa; border-radius: 8px; }
.empty.danger { color: #b91c1c; background: #fee2e2; }
.audit-table { width: 100%; border-collapse: collapse; box-shadow: inset 0 0 0 1px #e5e5e5; border-radius: 8px; overflow: hidden; }
th, td { border-bottom: 1px solid #eee; padding: 9px; text-align: left; font-size: 12px; }
th { background: #fafafa; color: #666; font-weight: 900; }
@media (max-width: 900px) { .filters { grid-template-columns: 1fr 1fr; } }
@media (max-width: 560px) { .section-head { display: block; } .actions { margin-top: 8px; } .filters { grid-template-columns: 1fr; } }
</style>
