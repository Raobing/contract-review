<template>
  <main class="ops-page">
    <section class="ops-head">
      <div>
        <p class="eyebrow">审批中心</p>
        <h1>合同审批待办</h1>
      </div>
      <button class="secondary-button" @click="loadAll">刷新</button>
    </section>

    <section class="ops-grid">
      <div class="panel">
        <div class="panel-head">
          <h2>待处理任务</h2>
          <span>{{ tasks.length }} 项</span>
        </div>
        <div v-if="loading" class="empty">正在加载...</div>
        <div v-else-if="tasks.length === 0" class="empty">暂无审批待办</div>
        <article v-for="task in tasks" v-else :key="task.id" class="task-item">
          <div class="task-main">
            <h3>{{ task.original_filename }}</h3>
            <p>节点 {{ task.step_no }} · {{ task.assignee_type }}: {{ task.assignee_value }}</p>
            <p class="muted">合同状态：{{ task.lifecycle_status || '—' }} / {{ task.approval_status || '—' }}</p>
          </div>
          <div class="actions">
            <button class="primary-button" @click="decide(task, 'approved')">通过</button>
            <button class="danger-button" @click="decide(task, 'rejected')">驳回</button>
            <button class="secondary-button" @click="transferTask(task)">转办</button>
            <button class="secondary-button" @click="urgeTask(task)">催办</button>
            <button class="secondary-button" @click="withdrawInstance(task)">撤回</button>
            <button class="secondary-button" @click="showEvents(task)">轨迹</button>
          </div>
        </article>
      </div>

      <div class="panel">
        <div class="panel-head">
          <h2>审批流配置</h2>
          <span>{{ flows.length }} 条</span>
        </div>
        <form class="flow-form" @submit.prevent="createDefaultFlow">
          <input v-model="flowName" placeholder="审批流名称" />
          <div class="form-row">
            <input v-model="flowForm.contract_type" placeholder="合同类型，如采购合同" />
            <select v-model="flowForm.risk_level">
              <option value="">全部风险等级</option>
              <option value="高">高风险</option>
              <option value="中">中风险</option>
              <option value="低">低风险</option>
            </select>
          </div>
          <div class="form-row">
            <input v-model="flowForm.min_amount" type="number" min="0" step="0.01" placeholder="最小金额" />
            <input v-model="flowForm.max_amount" type="number" min="0" step="0.01" placeholder="最大金额" />
          </div>
          <div class="form-row">
            <input v-model="flowForm.department_id" placeholder="部门ID，可为空" />
            <select v-model="flowForm.risk_conclusion">
              <option value="">全部风控结论</option>
              <option value="pass">通过</option>
              <option value="conditional_pass">有条件通过</option>
              <option value="reject">拒绝</option>
            </select>
          </div>
          <button class="primary-button" type="submit">创建两级审批流</button>
        </form>
        <div v-if="flows.length === 0" class="empty compact">暂无审批流，系统提交审批时会使用默认两级流程。</div>
        <article v-for="flow in flows" :key="flow.id" class="flow-item">
          <h3>{{ flow.name }}</h3>
          <p>{{ describeFlow(flow) }}</p>
          <ol>
            <li v-for="step in flow.steps" :key="step.step_no">{{ step.step_no }}. {{ step.name }} - {{ step.assignee_value }}</li>
          </ol>
        </article>
      </div>
    </section>

    <section class="timeline-panel">
      <div class="panel-head">
        <div>
          <h2>审批事件时间线</h2>
          <p>{{ selectedTask ? selectedTask.original_filename : '选择待办查看审批轨迹' }}</p>
        </div>
        <span>{{ approvalEvents.length }} 条</span>
      </div>
      <div v-if="eventsLoading" class="empty compact">正在加载审批轨迹...</div>
      <div v-else-if="!selectedTask" class="empty compact">暂无选中审批任务</div>
      <ol v-else-if="approvalEvents.length" class="timeline">
        <li v-for="event in approvalEvents" :key="event.id">
          <span class="dot"></span>
          <div>
            <strong>{{ eventTypeText(event.event_type) }}</strong>
            <p>{{ event.comment || '无备注' }}</p>
            <small>{{ event.actor_display_name || event.actor_username || event.actor_user_id || '系统' }} · {{ formatTime(event.created_at) }}</small>
          </div>
        </li>
      </ol>
      <div v-else class="empty compact">暂无审批事件</div>
    </section>
  </main>
</template>

<script>
import { onMounted, ref } from 'vue';
import { ElMessage } from 'element-plus';
import api from '../api';

export default {
  name: 'ApprovalsView',
  setup() {
    const loading = ref(false);
    const tasks = ref([]);
    const flows = ref([]);
    const users = ref([]);
    const selectedTask = ref(null);
    const approvalEvents = ref([]);
    const eventsLoading = ref(false);
    const flowName = ref('标准合同审批流');
    const flowForm = ref({
      contract_type: '',
      risk_level: '',
      min_amount: '',
      max_amount: '',
      department_id: '',
      risk_conclusion: '',
    });

    const loadAll = async () => {
      loading.value = true;
      try {
        const [taskRes, flowRes, userRes] = await Promise.all([
          api.listApprovalTasks({ status: 'pending' }),
          api.listApprovalFlows(),
          api.listOrganizationUsers().catch(() => ({ data: { items: [] } })),
        ]);
        tasks.value = taskRes.data.items || [];
        flows.value = flowRes.data.items || [];
        users.value = userRes.data.items || [];
      } catch (error) {
        ElMessage.error(error.response?.data?.error || '加载审批数据失败');
      } finally {
        loading.value = false;
      }
    };

    const decide = async (task, decision) => {
      try {
        await api.decideApprovalTask(task.id, { decision, comment: decision === 'approved' ? '同意' : '驳回修改' });
        ElMessage.success(decision === 'approved' ? '已通过' : '已驳回');
        await loadAll();
      } catch (error) {
        ElMessage.error(error.response?.data?.error || '审批处理失败');
      }
    };

    const showEvents = async (task) => {
      if (!task?.instance_id) return;
      selectedTask.value = task;
      eventsLoading.value = true;
      try {
        const res = await api.listApprovalEvents(task.instance_id);
        approvalEvents.value = res.data.items || [];
      } catch (error) {
        ElMessage.error(error.response?.data?.error || '加载审批轨迹失败');
      } finally {
        eventsLoading.value = false;
      }
    };

    const createDefaultFlow = async () => {
      try {
        await api.createApprovalFlow({
          name: flowName.value || '标准合同审批流',
          contract_type: flowForm.value.contract_type || null,
          risk_level: flowForm.value.risk_level || null,
          min_amount: flowForm.value.min_amount || null,
          max_amount: flowForm.value.max_amount || null,
          department_id: flowForm.value.department_id || null,
          risk_conclusion: flowForm.value.risk_conclusion || null,
          steps: [
            { step_no: 1, name: '法务复核', assignee_type: 'role', assignee_value: 'legal_manager' },
            { step_no: 2, name: '业务确认', assignee_type: 'role', assignee_value: 'reviewer' },
          ],
        });
        ElMessage.success('审批流已创建');
        await loadAll();
      } catch (error) {
        ElMessage.error(error.response?.data?.error || '创建审批流失败');
      }
    };

    const transferTask = async (task) => {
      const target = window.prompt('请输入转办目标用户ID', users.value[0]?.id ? String(users.value[0].id) : '');
      if (!target) return;
      try {
        await api.transferApprovalTask(task.id, { assignee_user_id: Number(target), comment: '审批转办' });
        ElMessage.success('已转办');
        await loadAll();
      } catch (error) {
        ElMessage.error(error.response?.data?.error || '转办失败');
      }
    };

    const urgeTask = async (task) => {
      try {
        await api.urgeApprovalTask(task.id, { comment: '请尽快处理审批待办' });
        ElMessage.success('已催办');
        await loadAll();
      } catch (error) {
        ElMessage.error(error.response?.data?.error || '催办失败');
      }
    };

    const withdrawInstance = async (task) => {
      if (!task.instance_id) return;
      const reason = window.prompt('请输入撤回原因', '发起人撤回修改');
      if (!reason) return;
      try {
        await api.withdrawApprovalInstance(task.instance_id, { reason });
        ElMessage.success('审批已撤回');
        await loadAll();
      } catch (error) {
        ElMessage.error(error.response?.data?.error || '撤回失败');
      }
    };

    const describeFlow = (flow) => {
      const amount = [
        flow.min_amount != null ? `>=${flow.min_amount}` : null,
        flow.max_amount != null ? `<=${flow.max_amount}` : null,
      ].filter(Boolean).join(' 且 ');
      return [
        flow.contract_type || '全部合同类型',
        flow.risk_level || '全部风险等级',
        amount ? `金额 ${amount}` : '全部金额',
        flow.department_id ? `部门 ${flow.department_id}` : '全部部门',
        flow.risk_conclusion ? `风控 ${flow.risk_conclusion}` : '全部风控结论',
      ].join(' · ');
    };

    const eventTypeText = (type) => ({
      submitted: '提交审批',
      approved: '审批通过',
      rejected: '审批驳回',
      transferred: '审批转办',
      urged: '审批催办',
      withdrawn: '审批撤回',
    }[type] || type || '事件');
    const formatTime = (value) => value ? new Date(value).toLocaleString('zh-CN') : '-';

    onMounted(loadAll);
    return {
      loading, tasks, flows, users, selectedTask, approvalEvents, eventsLoading,
      flowName, flowForm, describeFlow, eventTypeText, formatTime,
      loadAll, decide, createDefaultFlow, transferTask, urgeTask, withdrawInstance, showEvents,
    };
  },
};
</script>

<style scoped>
.ops-page { height: calc(100vh - 56px); overflow: auto; padding: 18px; background: #fff; color: #111; font-size: 13px; }
.ops-head { max-width: 1180px; margin: 0 auto 12px; display: flex; align-items: end; justify-content: space-between; gap: 12px; }
.eyebrow { margin: 0 0 4px; color: #666; font-size: 11px; font-weight: 900; }
h1, h2, h3, p { margin: 0; letter-spacing: 0; }
h1 { font-size: 24px; line-height: 1.2; }
.ops-grid { max-width: 1180px; margin: 0 auto; display: grid; grid-template-columns: minmax(0, 1.2fr) minmax(320px, 0.8fr); gap: 12px; }
.panel, .timeline-panel { border-radius: 8px; box-shadow: inset 0 0 0 1px #e5e5e5; padding: 14px; min-height: 360px; }
.timeline-panel { max-width: 1180px; margin: 12px auto 0; min-height: auto; }
.panel-head { display: flex; justify-content: space-between; align-items: center; margin-bottom: 10px; }
.panel-head h2 { font-size: 17px; }
.panel-head span { color: #666; font-weight: 800; }
.task-item, .flow-item { border-radius: 8px; border: 1px solid #eee; padding: 12px; margin-bottom: 8px; display: flex; justify-content: space-between; gap: 12px; }
.flow-item { display: block; }
.task-main h3, .flow-item h3 { font-size: 14px; margin-bottom: 4px; }
.task-main p, .flow-item p, .flow-item li { color: #666; line-height: 1.45; }
.muted { margin-top: 3px; font-size: 12px; }
.actions { display: flex; align-items: center; gap: 7px; flex-wrap: wrap; }
button { border: 0; border-radius: 8px; font-weight: 800; cursor: pointer; min-height: 32px; padding: 0 11px; }
.primary-button { color: #fff; background: #111; }
.secondary-button { background: #fff; color: #111; box-shadow: inset 0 0 0 1px #e5e5e5; }
.danger-button { color: #b91c1c; background: #fee2e2; }
.empty { padding: 26px; text-align: center; color: #666; background: #fafafa; border-radius: 8px; }
.empty.compact { padding: 14px; margin-bottom: 8px; }
.timeline { list-style: none; margin: 0; padding: 0; display: grid; gap: 10px; }
.timeline li { position: relative; display: grid; grid-template-columns: 18px minmax(0, 1fr); gap: 10px; padding: 10px; border: 1px solid #eee; border-radius: 8px; }
.timeline .dot { width: 10px; height: 10px; margin-top: 4px; border-radius: 50%; background: #111; }
.timeline strong { display: block; font-size: 13px; }
.timeline p { color: #333; margin-top: 3px; }
.timeline small { display: block; margin-top: 4px; color: #666; }
.flow-form { display: grid; gap: 8px; margin-bottom: 10px; }
.flow-form input, .flow-form select { height: 34px; border: 1px solid #e5e5e5; border-radius: 8px; padding: 0 10px; font-size: 13px; }
.form-row { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; min-width: 0; }
ol { margin: 8px 0 0; padding-left: 18px; }
@media (max-width: 900px) { .ops-grid { grid-template-columns: 1fr; } .task-item { display: block; } .actions { margin-top: 10px; } }
@media (max-width: 520px) { .form-row { grid-template-columns: 1fr; } }
</style>
