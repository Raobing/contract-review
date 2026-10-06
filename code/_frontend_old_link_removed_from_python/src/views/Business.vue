<template>
  <main class="biz-page">
    <section class="biz-head">
      <div>
        <p class="eyebrow">业务运营</p>
        <h1>合同业务闭环</h1>
      </div>
      <div class="head-actions">
        <button class="secondary-button" @click="scanReminders">扫描提醒</button>
        <button class="secondary-button" @click="loadAll">刷新</button>
      </div>
    </section>

    <section class="workbench">
      <article>
        <span>未读通知</span>
        <strong>{{ workbench?.unread_notifications || unreadCount }}</strong>
      </article>
      <article>
        <span>待审批任务</span>
        <strong>{{ workbench?.pending_approvals || 0 }}</strong>
      </article>
      <article>
        <span>进行中立项</span>
        <strong>{{ workbench?.active_applications || 0 }}</strong>
      </article>
      <article>
        <span>开放履约节点</span>
        <strong>{{ workbench?.open_obligations || 0 }}</strong>
      </article>
      <article>
        <span>续约任务</span>
        <strong>{{ workbench?.renewal_tasks || 0 }}</strong>
      </article>
    </section>

    <section class="biz-grid">
      <section class="panel">
        <div class="panel-head">
          <h2>合同立项</h2>
          <span>{{ applications.length }} 项</span>
        </div>
        <form class="form-grid" @submit.prevent="createApplication">
          <input v-model="applicationForm.title" placeholder="立项标题" />
          <select v-model="applicationForm.counterparty_id">
            <option value="">选择相对方</option>
            <option v-for="item in counterparties" :key="item.id" :value="item.id">{{ item.name }}</option>
          </select>
          <input v-model="applicationForm.contract_type" placeholder="合同类型" />
          <input v-model="applicationForm.amount" type="number" step="0.01" placeholder="合同金额" />
          <input v-model="applicationForm.budget_source" placeholder="预算来源" />
          <input v-model="applicationForm.expected_sign_date" type="date" />
          <textarea v-model="applicationForm.purpose" placeholder="立项目的"></textarea>
          <button class="primary-button wide" type="submit">提交立项</button>
        </form>
        <div v-if="applications.length === 0" class="empty compact">暂无合同立项</div>
        <article v-for="item in applications" :key="item.id" class="list-item">
          <div>
            <h3>{{ item.title }}</h3>
            <p>{{ item.counterparty_name || '未关联相对方' }} · {{ item.contract_type || '未填写类型' }} · {{ money(item.amount, item.currency) }}</p>
            <p class="muted">预计签署：{{ item.expected_sign_date || '—' }} · {{ applicationStatusText(item.status) }}</p>
          </div>
          <div class="actions">
            <button class="secondary-button" @click="updateApplicationStatus(item, 'approved')">通过</button>
            <button class="secondary-button" @click="updateApplicationStatus(item, 'closed')">关闭</button>
          </div>
        </article>
      </section>

      <section class="panel">
        <div class="panel-head">
          <h2>相对方档案</h2>
          <span>{{ counterparties.length }} 家</span>
        </div>
        <form class="form-grid compact-form" @submit.prevent="createCounterparty">
          <input v-model="counterpartyForm.name" placeholder="相对方名称" />
          <input v-model="counterpartyForm.unified_code" placeholder="统一社会信用代码" />
          <select v-model="counterpartyForm.risk_level">
            <option value="unknown">风险未知</option>
            <option value="low">低风险</option>
            <option value="medium">中风险</option>
            <option value="high">高风险</option>
          </select>
          <label class="check-line">
            <input v-model="counterpartyForm.blacklisted" type="checkbox" />
            黑名单
          </label>
          <button class="primary-button wide" type="submit">新增相对方</button>
        </form>
        <article v-for="item in counterparties" :key="item.id" class="list-item">
          <div>
            <h3>{{ item.name }}</h3>
            <p>{{ item.unified_code || '未填统一代码' }} · {{ item.legal_representative || '未填法定代表人' }}</p>
          </div>
          <span :class="['pill', riskClass(item)]">{{ counterpartyRiskText(item) }}</span>
        </article>
      </section>

      <section class="panel wide-panel">
        <div class="panel-head">
          <div>
            <h2>履约节点</h2>
            <p>选择已签署或已审合同后维护付款、交付、验收、续约等节点。</p>
          </div>
          <select v-model="selectedContractId" @change="loadObligations">
            <option value="">选择合同</option>
            <option v-for="item in contracts" :key="item.id" :value="item.id">{{ item.original_filename }}</option>
          </select>
        </div>
        <form class="obligation-form" @submit.prevent="createObligation">
          <input v-model="obligationForm.title" :disabled="!selectedContractId" placeholder="节点标题" />
          <select v-model="obligationForm.type" :disabled="!selectedContractId">
            <option value="milestone">里程碑</option>
            <option value="payment">付款</option>
            <option value="delivery">交付</option>
            <option value="acceptance">验收</option>
            <option value="renewal">续约</option>
          </select>
          <input v-model="obligationForm.amount" :disabled="!selectedContractId" type="number" step="0.01" placeholder="金额" />
          <input v-model="obligationForm.due_date" :disabled="!selectedContractId" type="date" />
          <button class="primary-button" :disabled="!selectedContractId" type="submit">新增节点</button>
        </form>
        <div v-if="!selectedContractId" class="empty">请选择合同维护履约节点</div>
        <div v-else-if="obligations.length === 0" class="empty">暂无履约节点</div>
        <article v-for="item in obligations" v-else :key="item.id" class="list-item obligation-item">
          <div>
            <h3>{{ item.title }}</h3>
            <p>{{ obligationTypeText(item.type) }} · 到期 {{ item.due_date || '—' }} · {{ money(item.amount, 'CNY') }}</p>
            <p v-if="item.description" class="muted">{{ item.description }}</p>
          </div>
          <div class="actions">
            <span :class="['pill', item.status]">{{ obligationStatusText(item.status) }}</span>
            <button class="secondary-button" @click="updateObligation(item, 'completed')">完成</button>
            <button class="secondary-button" @click="updateObligation(item, 'overdue')">逾期</button>
          </div>
        </article>
      </section>

      <section class="panel">
        <div class="panel-head">
          <h2>通知任务</h2>
          <span>{{ unreadCount }} 未读</span>
        </div>
        <div v-if="notifications.length === 0" class="empty compact">暂无通知</div>
        <article v-for="item in notifications" :key="item.id" class="notice-item" :class="{ unread: item.status === 'unread' }">
          <h3>{{ item.title }}</h3>
          <p>{{ item.content || '无详细内容' }}</p>
          <button class="secondary-button" :disabled="item.status === 'read'" @click="markRead(item)">标记已读</button>
        </article>
      </section>
    </section>
  </main>
</template>

<script>
import { computed, onMounted, ref } from 'vue';
import { ElMessage } from 'element-plus';
import api from '../api';

const emptyApplication = () => ({ title: '', counterparty_id: '', contract_type: '', amount: '', budget_source: '', expected_sign_date: '', purpose: '' });
const emptyCounterparty = () => ({ name: '', unified_code: '', risk_level: 'unknown', blacklisted: false });
const emptyObligation = () => ({ title: '', type: 'milestone', amount: '', due_date: '' });

export default {
  name: 'BusinessView',
  setup() {
    const applications = ref([]);
    const counterparties = ref([]);
    const contracts = ref([]);
    const obligations = ref([]);
    const notifications = ref([]);
    const workbench = ref(null);
    const selectedContractId = ref('');
    const applicationForm = ref(emptyApplication());
    const counterpartyForm = ref(emptyCounterparty());
    const obligationForm = ref(emptyObligation());

    const unreadCount = computed(() => notifications.value.filter((item) => item.status === 'unread').length);

    const loadAll = async () => {
      try {
        const [appsRes, partiesRes, contractsRes, noticesRes, workbenchRes] = await Promise.all([
          api.listContractApplications(),
          api.listCounterparties(),
          api.getContractHistory(),
          api.listNotifications(),
          api.getBusinessWorkbench(),
        ]);
        applications.value = appsRes.data.items || [];
        counterparties.value = partiesRes.data.items || [];
        contracts.value = (Array.isArray(contractsRes.data) ? contractsRes.data : []).filter((item) => item.record_type !== 'group');
        notifications.value = noticesRes.data.items || [];
        workbench.value = workbenchRes.data.summary || null;
        if (!selectedContractId.value && contracts.value.length) {
          selectedContractId.value = contracts.value[0].id;
          await loadObligations();
        }
      } catch (error) {
        ElMessage.error(error.response?.data?.error || '加载业务数据失败');
      }
    };

    const scanReminders = async () => {
      try {
        const res = await api.scanBusinessReminders();
        const stats = res.data.stats || {};
        ElMessage.success(`扫描完成：审批超时 ${stats.approval_overdue || 0}，签署临期 ${stats.sign_due || 0}，履约逾期 ${stats.obligation_overdue || 0}，续约提醒 ${stats.renewal_due || 0}`);
        await loadAll();
        if (selectedContractId.value) await loadObligations();
      } catch (error) {
        ElMessage.error(error.response?.data?.error || '扫描提醒失败');
      }
    };

    const createApplication = async () => {
      if (!applicationForm.value.title.trim()) return ElMessage.warning('请填写立项标题');
      try {
        await api.createContractApplication({ ...applicationForm.value, counterparty_id: applicationForm.value.counterparty_id || null });
        applicationForm.value = emptyApplication();
        ElMessage.success('立项已提交');
        await loadAll();
      } catch (error) {
        ElMessage.error(error.response?.data?.error || '提交立项失败');
      }
    };

    const updateApplicationStatus = async (item, status) => {
      try {
        await api.updateContractApplication(item.id, { status });
        ElMessage.success('立项状态已更新');
        await loadAll();
      } catch (error) {
        ElMessage.error(error.response?.data?.error || '更新立项失败');
      }
    };

    const createCounterparty = async () => {
      if (!counterpartyForm.value.name.trim()) return ElMessage.warning('请填写相对方名称');
      try {
        await api.createCounterparty(counterpartyForm.value);
        counterpartyForm.value = emptyCounterparty();
        ElMessage.success('相对方已新增');
        await loadAll();
      } catch (error) {
        ElMessage.error(error.response?.data?.error || '新增相对方失败');
      }
    };

    const loadObligations = async () => {
      obligations.value = [];
      if (!selectedContractId.value) return;
      try {
        const res = await api.listContractObligations(selectedContractId.value);
        obligations.value = res.data.items || [];
      } catch (error) {
        ElMessage.error(error.response?.data?.error || '加载履约节点失败');
      }
    };

    const createObligation = async () => {
      if (!selectedContractId.value) return;
      if (!obligationForm.value.title.trim()) return ElMessage.warning('请填写节点标题');
      try {
        await api.createContractObligation(selectedContractId.value, obligationForm.value);
        obligationForm.value = emptyObligation();
        ElMessage.success('履约节点已创建');
        await loadObligations();
        const res = await api.listNotifications();
        notifications.value = res.data.items || [];
      } catch (error) {
        ElMessage.error(error.response?.data?.error || '创建履约节点失败');
      }
    };

    const updateObligation = async (item, status) => {
      try {
        await api.updateContractObligation(item.id, { status });
        ElMessage.success('履约状态已更新');
        await loadObligations();
      } catch (error) {
        ElMessage.error(error.response?.data?.error || '更新履约节点失败');
      }
    };

    const markRead = async (item) => {
      await api.markNotificationRead(item.id);
      const res = await api.listNotifications();
      notifications.value = res.data.items || [];
    };

    const money = (amount, currency = 'CNY') => {
      if (amount === null || amount === undefined || amount === '') return '未填金额';
      return `${currency || 'CNY'} ${Number(amount).toLocaleString('zh-CN')}`;
    };
    const applicationStatusText = (status) => ({ draft: '草稿', submitted: '已提交', approved: '已通过', rejected: '已驳回', closed: '已关闭' }[status] || status || '—');
    const obligationTypeText = (type) => ({ milestone: '里程碑', payment: '付款', delivery: '交付', acceptance: '验收', renewal: '续约' }[type] || type || '—');
    const obligationStatusText = (status) => ({ pending: '待处理', completed: '已完成', overdue: '已逾期', cancelled: '已取消' }[status] || status || '—');
    const counterpartyRiskText = (item) => item.blacklisted ? '黑名单' : ({ unknown: '未知', low: '低风险', medium: '中风险', high: '高风险' }[item.risk_level] || item.risk_level);
    const riskClass = (item) => item.blacklisted ? 'blocked' : item.risk_level || 'unknown';

    onMounted(loadAll);
    return {
      applications, counterparties, contracts, obligations, notifications, workbench, unreadCount,
      selectedContractId, applicationForm, counterpartyForm, obligationForm,
      loadAll, createApplication, updateApplicationStatus, createCounterparty, loadObligations,
      createObligation, updateObligation, markRead, scanReminders, money, applicationStatusText,
      obligationTypeText, obligationStatusText, counterpartyRiskText, riskClass,
    };
  },
};
</script>

<style scoped>
.biz-page { height: calc(100vh - 56px); overflow: auto; padding: 18px; background: #fff; color: #111; font-size: 13px; }
.biz-head { max-width: 1220px; margin: 0 auto 12px; display: flex; align-items: end; justify-content: space-between; gap: 12px; }
.head-actions { display: flex; gap: 8px; flex-wrap: wrap; }
.eyebrow { margin: 0 0 4px; color: #666; font-size: 11px; font-weight: 900; }
h1, h2, h3, p { margin: 0; letter-spacing: 0; }
h1 { font-size: 24px; line-height: 1.2; }
.workbench { max-width: 1220px; margin: 0 auto 12px; display: grid; grid-template-columns: repeat(5, minmax(0, 1fr)); gap: 10px; }
.workbench article { border: 1px solid #e5e5e5; border-radius: 8px; padding: 12px; background: #fff; }
.workbench span { display: block; color: #666; font-size: 12px; font-weight: 800; }
.workbench strong { display: block; margin-top: 5px; font-size: 22px; color: #111; }
.biz-grid { max-width: 1220px; margin: 0 auto; display: grid; grid-template-columns: minmax(0, 1.15fr) minmax(320px, .85fr); gap: 12px; }
.panel { border-radius: 8px; box-shadow: inset 0 0 0 1px #e5e5e5; padding: 14px; min-height: 330px; }
.wide-panel { grid-column: span 1; }
.panel-head { display: flex; justify-content: space-between; align-items: center; gap: 12px; margin-bottom: 10px; }
.panel-head h2 { font-size: 17px; }
.panel-head p, .panel-head span { color: #666; font-weight: 800; }
.panel-head select { min-width: 260px; height: 34px; border: 1px solid #e5e5e5; border-radius: 8px; padding: 0 10px; }
button { border: 0; border-radius: 8px; font-weight: 800; cursor: pointer; min-height: 32px; padding: 0 11px; }
button:disabled, input:disabled, select:disabled { opacity: .45; cursor: not-allowed; }
.primary-button { color: #fff; background: #111; }
.secondary-button { background: #fff; color: #111; box-shadow: inset 0 0 0 1px #e5e5e5; }
.form-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; margin-bottom: 10px; }
.compact-form { grid-template-columns: 1fr 1fr; }
.form-grid input, .form-grid select, .form-grid textarea, .obligation-form input, .obligation-form select {
  min-height: 34px; border: 1px solid #e5e5e5; border-radius: 8px; padding: 0 10px; font-size: 13px; color: #111; background: #fff;
}
.form-grid textarea { grid-column: span 2; min-height: 64px; padding: 8px 10px; resize: vertical; }
.wide { grid-column: span 2; }
.check-line { min-height: 34px; display: flex; align-items: center; gap: 8px; color: #333; font-weight: 800; }
.list-item { border: 1px solid #eee; border-radius: 8px; padding: 12px; margin-bottom: 8px; display: flex; justify-content: space-between; gap: 12px; align-items: center; }
.list-item h3, .notice-item h3 { font-size: 14px; margin-bottom: 4px; }
.list-item p, .notice-item p { color: #666; line-height: 1.45; }
.muted { margin-top: 3px; font-size: 12px; }
.actions { display: flex; align-items: center; gap: 7px; flex-wrap: wrap; }
.pill { border-radius: 999px; padding: 4px 9px; font-size: 12px; font-weight: 900; background: #f5f5f5; color: #333; white-space: nowrap; }
.pill.low, .pill.completed { background: #dcfce7; color: #166534; }
.pill.medium, .pill.pending { background: #fef3c7; color: #92400e; }
.pill.high, .pill.overdue, .pill.blocked { background: #fee2e2; color: #b91c1c; }
.pill.unknown { background: #f5f5f5; color: #555; }
.obligation-form { display: grid; grid-template-columns: minmax(180px, 1fr) 130px 130px 150px auto; gap: 8px; margin-bottom: 10px; }
.notice-item { border: 1px solid #eee; border-radius: 8px; padding: 12px; margin-bottom: 8px; }
.notice-item.unread { border-color: #111; }
.notice-item button { margin-top: 10px; }
.empty { padding: 26px; text-align: center; color: #666; background: #fafafa; border-radius: 8px; }
.empty.compact { padding: 14px; }
@media (max-width: 980px) {
  .biz-grid, .form-grid, .compact-form, .obligation-form, .workbench { grid-template-columns: 1fr; }
  .wide, .form-grid textarea { grid-column: auto; }
  .panel-head, .list-item { display: block; }
  .panel-head select, .actions { margin-top: 10px; width: 100%; }
}
</style>
