<template>
  <section class="ops-tab">
    <div class="section-head">
      <div>
        <h2>系统运维</h2>
        <p>检查运行健康、数据库迁移、生产配置和基础设施状态。</p>
      </div>
      <button class="secondary-button" @click="loadAll">刷新</button>
    </div>

    <div class="metrics">
      <article class="metric">
        <span>系统状态</span>
        <strong :class="health?.status === 'ok' ? 'ok' : 'bad'">{{ health?.status || 'unknown' }}</strong>
      </article>
      <article class="metric">
        <span>数据库</span>
        <strong :class="checkClass(health?.checks?.database)">{{ health?.checks?.database || 'unknown' }}</strong>
      </article>
      <article class="metric">
        <span>对象存储</span>
        <strong :class="checkClass(health?.checks?.object_storage)">{{ health?.checks?.object_storage || 'unknown' }}</strong>
      </article>
      <article class="metric">
        <span>迁移锁</span>
        <strong :class="migration?.locked ? 'bad' : 'ok'">{{ migration?.locked ? 'locked' : 'free' }}</strong>
      </article>
      <article class="metric">
        <span>API 运行时长</span>
        <strong>{{ formatDuration(metrics?.runtime?.uptime_seconds) }}</strong>
      </article>
      <article class="metric">
        <span>堆内存</span>
        <strong>{{ metrics?.runtime?.memory_mb?.heap_used || 0 }}MB</strong>
      </article>
      <article class="metric">
        <span>合同总量</span>
        <strong>{{ metrics?.business?.contracts_total || 0 }}</strong>
      </article>
      <article class="metric">
        <span>24h 错误率</span>
        <strong :class="Number(metrics?.audit?.error_rate_24h || 0) > 0.05 ? 'bad' : 'ok'">{{ percent(metrics?.audit?.error_rate_24h) }}</strong>
      </article>
      <article class="metric">
        <span>未处理告警</span>
        <strong :class="Number(metrics?.alerts?.open || 0) ? 'bad' : 'ok'">{{ metrics?.alerts?.open || 0 }}</strong>
      </article>
      <article class="metric">
        <span>LLM 24h 调用</span>
        <strong>{{ metrics?.llm?.calls_24h || 0 }}</strong>
      </article>
      <article class="metric">
        <span>LLM 失败率</span>
        <strong :class="Number(metrics?.llm?.failure_rate_24h || 0) > 0.05 ? 'bad' : 'ok'">{{ percent(metrics?.llm?.failure_rate_24h) }}</strong>
      </article>
      <article class="metric">
        <span>对象文件</span>
        <strong>{{ storageObjects.length }}</strong>
      </article>
    </div>

    <div class="grid">
      <article class="panel">
        <h3>健康详情</h3>
        <dl>
          <div v-for="(value, key) in health?.checks || {}" :key="key">
            <dt>{{ key }}</dt>
            <dd>{{ value }}</dd>
          </div>
        </dl>
      </article>

      <article class="panel">
        <h3>数据库迁移</h3>
        <div v-if="!migration?.completed?.length" class="empty compact">暂无迁移记录</div>
        <ol v-else>
          <li v-for="item in migration.completed" :key="item.name">
            <strong>{{ item.name }}</strong>
            <small>批次 {{ item.batch }} · {{ formatTime(item.migration_time) }}</small>
          </li>
        </ol>
      </article>
    </div>

    <div class="grid">
      <article class="panel">
        <h3>业务监控</h3>
        <dl>
          <div><dt>24h 新增合同</dt><dd>{{ metrics?.business?.contracts_created_24h || 0 }}</dd></div>
          <div><dt>用户总数</dt><dd>{{ metrics?.business?.users_total || 0 }}</dd></div>
          <div><dt>待审批</dt><dd>{{ metrics?.business?.approval_pending || 0 }}</dd></div>
          <div><dt>开放风险</dt><dd>{{ metrics?.business?.open_risks || 0 }}</dd></div>
        </dl>
      </article>

      <article class="panel">
        <h3>连接池</h3>
        <dl>
          <div><dt>最大连接</dt><dd>{{ metrics?.database?.pool?.max ?? '-' }}</dd></div>
          <div><dt>已用连接</dt><dd>{{ metrics?.database?.pool?.used ?? '-' }}</dd></div>
          <div><dt>空闲连接</dt><dd>{{ metrics?.database?.pool?.free ?? '-' }}</dd></div>
          <div><dt>等待获取</dt><dd>{{ metrics?.database?.pool?.pending_acquires ?? '-' }}</dd></div>
        </dl>
      </article>
    </div>

    <div class="grid">
      <article class="panel">
        <h3>任务状态分布</h3>
        <div class="status-cloud">
          <span v-for="(count, status) in metrics?.jobs?.system_by_status || {}" :key="`system-${status}`">{{ status }} {{ count }}</span>
          <span v-for="(count, status) in metrics?.jobs?.analysis_by_status || {}" :key="`analysis-${status}`">analysis:{{ status }} {{ count }}</span>
        </div>
        <ol class="compact-list">
          <li v-for="job in metrics?.jobs?.recent || []" :key="job.id">
            <strong>#{{ job.id }} {{ job.type }} · {{ job.status }} · {{ job.progress }}%</strong>
            <small>{{ job.error_message || formatTime(job.updated_at) }}</small>
          </li>
        </ol>
      </article>

      <article class="panel">
        <h3>审计异常</h3>
        <dl>
          <div><dt>24h 审计量</dt><dd>{{ metrics?.audit?.total_24h || 0 }}</dd></div>
          <div><dt>24h 错误数</dt><dd>{{ metrics?.audit?.errors_24h || 0 }}</dd></div>
        </dl>
        <ol class="compact-list">
          <li v-for="item in metrics?.audit?.recent_errors || []" :key="item.id">
            <strong>{{ item.action }}</strong>
            <small>{{ item.resource_type || '-' }} {{ item.resource_id || '' }} · {{ formatTime(item.created_at) }}</small>
          </li>
        </ol>
      </article>
    </div>

    <div class="grid">
      <article class="panel">
        <div class="panel-title">
          <h3>告警中心</h3>
          <button class="secondary-button compact-button" @click="evaluateAlerts">立即评估</button>
        </div>
        <div v-if="!alerts.length" class="empty compact">暂无未处理告警</div>
        <ol v-else class="compact-list">
          <li v-for="alert in alerts" :key="alert.id">
            <strong><span :class="alert.level === 'critical' ? 'bad' : 'warn'">{{ alert.level }}</span> · {{ alert.title }}</strong>
            <small>{{ alert.message }} · {{ formatTime(alert.triggered_at) }}</small>
            <button class="secondary-button compact-button" @click="resolveAlert(alert.id)">确认处理</button>
          </li>
        </ol>
      </article>

      <article class="panel">
        <h3>LLM 调用治理</h3>
        <dl>
          <div><dt>24h token</dt><dd>{{ metrics?.llm?.total_tokens_24h || 0 }}</dd></div>
          <div><dt>平均耗时</dt><dd>{{ metrics?.llm?.avg_latency_ms_24h || 0 }}ms</dd></div>
          <div><dt>失败次数</dt><dd>{{ metrics?.llm?.failures_24h || 0 }}</dd></div>
        </dl>
        <ol class="compact-list">
          <li v-for="item in metrics?.llm?.recent_failures || []" :key="item.id">
            <strong>{{ item.feature }} · {{ item.model || '-' }}</strong>
            <small>{{ item.error_message || '-' }} · {{ formatTime(item.created_at) }}</small>
          </li>
        </ol>
      </article>
    </div>

    <article class="panel">
      <div class="panel-title">
        <h3>对象存储文件</h3>
        <span>{{ storageObjects.length }} 个对象</span>
      </div>
      <div v-if="!storageObjects.length" class="empty compact">暂无 MinIO 对象文件</div>
      <div v-else class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>合同</th>
              <th>Provider</th>
              <th>Bucket</th>
              <th>Size</th>
              <th>Object Key</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="item in storageObjects" :key="item.id">
              <td>{{ item.original_filename }}</td>
              <td>{{ item.storage_provider }}</td>
              <td>{{ item.object_bucket || '-' }}</td>
              <td>{{ formatBytes(item.file_size) }}</td>
              <td class="object-key">{{ item.object_key }}</td>
              <td>
                <button class="secondary-button compact-button" @click="checkObject(item.id)">校验</button>
                <button class="secondary-button compact-button" @click="openObject(item.id)">临时链接</button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </article>

    <article class="panel">
      <div class="panel-title">
        <h3>生产配置体检</h3>
        <span :class="configCheck?.status === 'passed' ? 'ok' : 'bad'">{{ configCheck?.status || 'unknown' }}</span>
      </div>
      <pre>{{ configText }}</pre>
    </article>
  </section>
</template>

<script>
import { computed, onMounted, ref } from 'vue';
import { ElMessage } from 'element-plus';
import api from '../../api';

export default {
  name: 'SystemOpsTab',
  setup() {
    const health = ref(null);
    const migration = ref(null);
    const configCheck = ref(null);
    const metrics = ref(null);
    const alerts = ref([]);
    const storageObjects = ref([]);

    const loadAll = async () => {
      try {
        const [healthRes, migrationRes, configRes, metricsRes, alertsRes, storageRes] = await Promise.all([
          api.getSystemHealth(),
          api.getMigrationStatus(),
          api.getProductionConfigCheck(),
          api.getSystemMetrics(),
          api.listSystemAlerts({ status: 'open' }),
          api.listStorageObjects(),
        ]);
        health.value = healthRes.data;
        migration.value = migrationRes.data;
        configCheck.value = configRes.data;
        metrics.value = metricsRes.data;
        alerts.value = alertsRes.data.items || [];
        storageObjects.value = storageRes.data.items || [];
      } catch (error) {
        ElMessage.error(error.response?.data?.error || '加载系统运维信息失败');
      }
    };

    const evaluateAlerts = async () => {
      await api.evaluateSystemAlerts();
      ElMessage.success('告警评估完成');
      await loadAll();
    };

    const resolveAlert = async (alertId) => {
      await api.resolveSystemAlert(alertId);
      ElMessage.success('告警已处理');
      await loadAll();
    };

    const checkObject = async (contractId) => {
      const res = await api.getStorageObjectStat(contractId);
      ElMessage.success(`对象存在，大小 ${formatBytes(res.data.item?.size)}`);
    };

    const openObject = async (contractId) => {
      const res = await api.getStorageObjectPresignedUrl(contractId);
      window.open(res.data.url, '_blank', 'noopener,noreferrer');
    };

    const configText = computed(() => [
      configCheck.value?.stdout,
      configCheck.value?.stderr,
    ].filter(Boolean).join('\n') || '暂无输出');

    const checkClass = (value) => value === 'ok' ? 'ok' : (value ? 'bad' : '');
    const formatTime = (value) => value ? new Date(value).toLocaleString('zh-CN') : '-';
    const percent = (value) => `${Math.round(Number(value || 0) * 100)}%`;
    const formatBytes = (value) => {
      const size = Number(value || 0);
      if (size < 1024) return `${size}B`;
      if (size < 1024 * 1024) return `${Math.round(size / 1024)}KB`;
      return `${(size / 1024 / 1024).toFixed(1)}MB`;
    };
    const formatDuration = (seconds) => {
      const total = Number(seconds || 0);
      if (total < 60) return `${total}s`;
      if (total < 3600) return `${Math.floor(total / 60)}m`;
      return `${Math.floor(total / 3600)}h`;
    };

    onMounted(loadAll);
    return {
      health,
      migration,
      configCheck,
      metrics,
      alerts,
      storageObjects,
      configText,
      loadAll,
      evaluateAlerts,
      resolveAlert,
      checkObject,
      openObject,
      checkClass,
      formatTime,
      percent,
      formatBytes,
      formatDuration,
    };
  },
};
</script>

<style scoped>
.ops-tab { display: grid; gap: 12px; }
.section-head, .panel-title { display: flex; justify-content: space-between; align-items: end; gap: 12px; }
h2, h3, p { margin: 0; letter-spacing: 0; }
h2 { font-size: 18px; }
h3 { font-size: 15px; }
p, small, dt { color: #666; }
button { border: 0; border-radius: 8px; font-weight: 800; cursor: pointer; min-height: 32px; padding: 0 11px; }
.secondary-button { background: #fff; color: #111; box-shadow: inset 0 0 0 1px #e5e5e5; }
.compact-button { min-height: 28px; padding: 0 8px; margin-top: 6px; }
.metrics { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 10px; }
.metric, .panel { border-radius: 8px; box-shadow: inset 0 0 0 1px #e5e5e5; padding: 12px; }
.metric span { display: block; color: #666; font-size: 12px; }
.metric strong { display: block; margin-top: 5px; font-size: 20px; }
.grid { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }
dl { display: grid; gap: 6px; margin: 10px 0 0; }
dl div { display: flex; justify-content: space-between; gap: 12px; border-bottom: 1px solid #eee; padding-bottom: 6px; }
dd { margin: 0; font-weight: 800; color: #111; text-align: right; word-break: break-all; }
ol { margin: 10px 0 0; padding-left: 18px; }
li { margin-bottom: 7px; }
li strong, li small { display: block; }
.status-cloud { display: flex; gap: 8px; flex-wrap: wrap; margin-top: 10px; }
.status-cloud span { padding: 5px 8px; border-radius: 999px; background: #f5f5f5; font-weight: 800; font-size: 12px; }
.compact-list { max-height: 180px; overflow: auto; }
.ok { color: #047857; }
.bad { color: #b91c1c; }
.warn { color: #b45309; }
.table-wrap { overflow: auto; margin-top: 10px; }
table { width: 100%; border-collapse: collapse; font-size: 12px; }
th, td { text-align: left; border-bottom: 1px solid #eee; padding: 8px; vertical-align: top; }
th { color: #666; font-weight: 800; background: #fafafa; }
.object-key { max-width: 340px; word-break: break-all; color: #555; }
pre { margin: 10px 0 0; padding: 10px; border-radius: 8px; background: #111; color: #f8fafc; white-space: pre-wrap; overflow: auto; max-height: 260px; font-size: 12px; line-height: 1.5; }
.empty.compact { padding: 14px; color: #666; background: #fafafa; border-radius: 8px; }
@media (max-width: 900px) { .metrics, .grid { grid-template-columns: 1fr; } .section-head { display: block; } .section-head button { margin-top: 8px; } }
</style>
