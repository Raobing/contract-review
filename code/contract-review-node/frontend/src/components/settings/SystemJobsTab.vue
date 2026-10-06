<template>
  <section class="jobs-tab">
    <div class="section-head">
      <div>
        <h2>系统任务</h2>
        <p>管理知识库同步、台账导出、规则刷新等后台任务。</p>
      </div>
      <div class="actions">
        <button class="secondary-button" @click="loadJobs">刷新</button>
        <button class="secondary-button" @click="createReminderScan">扫描业务提醒</button>
        <button class="primary-button" @click="createKnowledgeSync">同步知识库</button>
      </div>
    </div>

    <div v-if="jobs.length === 0" class="empty">暂无后台任务</div>
    <article v-for="job in jobs" :key="job.id" class="job-row">
      <div class="job-main">
        <strong>#{{ job.id }} {{ job.type }}</strong>
        <p>{{ job.status }} · {{ job.progress || 0 }}% · {{ formatTime(job.updated_at || job.created_at) }}</p>
        <small v-if="job.error_message">{{ job.error_message }}</small>
      </div>
      <div class="progress-track">
        <span :style="{ width: `${Math.min(100, Math.max(0, Number(job.progress || 0)))}%` }"></span>
      </div>
      <div class="job-actions">
        <button v-if="['failed', 'cancelled'].includes(job.status)" class="secondary-button" @click="retryJob(job)">重试</button>
        <button v-if="['queued', 'running'].includes(job.status)" class="secondary-button" @click="cancelJob(job)">取消</button>
      </div>
    </article>
  </section>
</template>

<script>
import { onMounted, ref } from 'vue';
import { ElMessage } from 'element-plus';
import api from '../../api';

export default {
  name: 'SystemJobsTab',
  setup() {
    const jobs = ref([]);

    const loadJobs = async () => {
      try {
        const res = await api.listSystemJobs();
        jobs.value = res.data.items || [];
      } catch (error) {
        ElMessage.error(error.response?.data?.error || '加载系统任务失败');
      }
    };

    const createKnowledgeSync = async () => {
      try {
        await api.createSystemJob({ type: 'knowledge_sync', payload: { source: 'manual' } });
        ElMessage.success('知识库同步任务已提交');
        await loadJobs();
      } catch (error) {
        ElMessage.error(error.response?.data?.error || '创建任务失败');
      }
    };

    const createReminderScan = async () => {
      try {
        await api.createSystemJob({ type: 'business_reminder_scan', payload: { source: 'manual' } });
        ElMessage.success('业务提醒扫描任务已提交');
        await loadJobs();
      } catch (error) {
        ElMessage.error(error.response?.data?.error || '创建任务失败');
      }
    };

    const retryJob = async (job) => {
      await api.retrySystemJob(job.id);
      ElMessage.success('任务已重新排队');
      await loadJobs();
    };

    const cancelJob = async (job) => {
      await api.cancelSystemJob(job.id);
      ElMessage.success('任务已取消');
      await loadJobs();
    };

    const formatTime = (value) => value ? new Date(value).toLocaleString('zh-CN') : '-';

    onMounted(loadJobs);
    return { jobs, loadJobs, createKnowledgeSync, createReminderScan, retryJob, cancelJob, formatTime };
  },
};
</script>

<style scoped>
.jobs-tab { display: grid; gap: 10px; }
.section-head { display: flex; align-items: end; justify-content: space-between; gap: 12px; }
h2, p { margin: 0; letter-spacing: 0; }
h2 { font-size: 18px; }
p, small { color: #666; line-height: 1.45; }
button { border: 0; border-radius: 8px; font-weight: 800; cursor: pointer; min-height: 32px; padding: 0 11px; }
.primary-button { background: #111; color: #fff; }
.secondary-button { background: #fff; color: #111; box-shadow: inset 0 0 0 1px #e5e5e5; }
.actions, .job-actions { display: flex; gap: 8px; align-items: center; }
.job-row { border: 1px solid #eee; border-radius: 8px; padding: 10px; display: grid; grid-template-columns: minmax(0, 1fr) 160px 120px; gap: 10px; align-items: center; }
.job-main strong { display: block; font-size: 13px; }
.progress-track { height: 8px; border-radius: 999px; background: #eee; overflow: hidden; }
.progress-track span { display: block; height: 100%; background: #111; }
.empty { padding: 20px; border-radius: 8px; text-align: center; color: #666; background: #fafafa; }
@media (max-width: 780px) { .section-head, .job-row { display: block; } .actions, .job-actions, .progress-track { margin-top: 8px; } }
</style>
