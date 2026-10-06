<template>
  <main class="rc-page">
    <section class="rc-head">
      <div>
        <p class="eyebrow">风控中心</p>
        <h1>合同准入与风险决策</h1>
      </div>
      <button class="secondary-button" @click="loadAll">刷新</button>
    </section>

    <section class="metric-grid">
      <article class="metric"><span>评估合同</span><strong>{{ metrics.assessment_count || 0 }}</strong></article>
      <article class="metric"><span>平均风险分</span><strong>{{ metrics.avg_score || 0 }}</strong></article>
      <article class="metric"><span>待整改风险</span><strong>{{ metrics.open_risk_count || 0 }}</strong></article>
      <article class="metric"><span>待审豁免</span><strong>{{ metrics.pending_exception_count || 0 }}</strong></article>
      <article class="metric"><span>黑名单相对方</span><strong>{{ metrics.blacklisted_counterparty_count || 0 }}</strong></article>
      <article class="metric"><span>启用规则</span><strong>{{ metrics.active_rule_count || 0 }}</strong></article>
    </section>

    <section class="rc-grid">
      <section class="panel">
        <div class="panel-head">
          <h2>合同风险评估</h2>
          <select v-model="selectedContractId">
            <option value="">选择合同</option>
            <option v-for="item in contracts" :key="item.id" :value="item.id">{{ item.original_filename }}</option>
          </select>
        </div>
        <button class="primary-button full" :disabled="!selectedContractId || assessing" @click="assessSelected">
          {{ assessing ? '评估中...' : '执行风控评估' }}
        </button>
        <div v-if="assessments.length === 0" class="empty compact">暂无评估记录</div>
        <article v-for="item in assessments" :key="item.id" class="assessment-item" @click="activeAssessment = item">
          <div>
            <h3>{{ item.original_filename || `合同 #${item.contract_id}` }}</h3>
            <p>{{ item.counterparty_name || '未关联相对方' }} · {{ conclusionText(item.conclusion) }}</p>
          </div>
          <div class="score-box">
            <strong>{{ item.score }}</strong>
            <span :class="['pill', item.level]">{{ levelText(item.level) }}</span>
          </div>
        </article>
      </section>

      <section class="panel">
        <div class="panel-head">
          <h2>命中明细</h2>
          <span>{{ activeAssessment?.items?.length || 0 }} 项</span>
        </div>
        <div v-if="!activeAssessment" class="empty">选择一条评估记录查看命中规则</div>
        <template v-else>
          <div class="summary">
            <strong>{{ activeAssessment.summary }}</strong>
          </div>
          <article v-for="item in activeAssessment.items || []" :key="item.id" class="hit-item">
            <div class="hit-title">
              <h3>{{ item.title }}</h3>
              <span :class="['pill', normalizeLevel(item.severity)]">{{ item.score }} 分</span>
            </div>
            <p>{{ item.description || '无详细说明' }}</p>
            <button class="secondary-button" @click="openException(item)">申请豁免</button>
          </article>
        </template>
      </section>

      <section class="panel">
        <div class="panel-head">
          <h2>风控规则</h2>
          <span>{{ rules.length }} 条</span>
        </div>
        <form class="rule-form" @submit.prevent="createRule">
          <input v-model="ruleForm.name" placeholder="规则名称" />
          <select v-model="ruleForm.condition_json.field">
            <option value="application.amount">合同金额</option>
            <option value="counterparty.risk_level">相对方风险等级</option>
            <option value="counterparty.blacklisted">相对方黑名单</option>
            <option value="ai.high_risk_count">AI 高风险数量</option>
            <option value="obligation.overdue_count">履约逾期数量</option>
          </select>
          <select v-model="ruleForm.condition_json.operator">
            <option value="gte">大于等于</option>
            <option value="eq">等于</option>
            <option value="in">包含于</option>
          </select>
          <input v-model="ruleValue" placeholder="阈值，如 1000000 或 high" />
          <select v-model="ruleForm.action">
            <option value="warn">预警</option>
            <option value="require_approval">升级审批</option>
            <option value="require_exception">要求豁免</option>
            <option value="block">阻断</option>
          </select>
          <input v-model.number="ruleForm.score" type="number" placeholder="分值" />
          <button class="primary-button" type="submit">新增规则</button>
        </form>
        <article v-for="rule in rules" :key="rule.id" class="rule-item">
          <div>
            <h3>{{ rule.name }}</h3>
            <p>{{ rule.condition_json.field }} {{ rule.condition_json.operator }} {{ displayRuleValue(rule.condition_json.value) }}</p>
          </div>
          <button class="secondary-button" @click="toggleRule(rule)">{{ rule.is_active ? '停用' : '启用' }}</button>
        </article>
      </section>

      <section class="panel">
        <div class="panel-head">
          <h2>风险豁免</h2>
          <span>{{ exceptions.length }} 单</span>
        </div>
        <div v-if="exceptions.length === 0" class="empty compact">暂无豁免申请</div>
        <article v-for="item in exceptions" :key="item.id" class="exception-item">
          <h3>{{ item.original_filename || `合同 #${item.contract_id}` }}</h3>
          <p>{{ item.reason }}</p>
          <div class="actions">
            <span :class="['pill', item.status]">{{ exceptionStatusText(item.status) }}</span>
            <button class="secondary-button" :disabled="item.status !== 'pending'" @click="decideException(item, 'approved')">通过</button>
            <button class="secondary-button" :disabled="item.status !== 'pending'" @click="decideException(item, 'rejected')">驳回</button>
          </div>
        </article>
      </section>
    </section>

    <div v-if="exceptionDraft" class="modal-mask" @click.self="exceptionDraft = null">
      <form class="modal" @submit.prevent="submitException">
        <h2>申请风险豁免</h2>
        <p>{{ exceptionDraft.title }}</p>
        <textarea v-model="exceptionForm.reason" placeholder="豁免理由"></textarea>
        <textarea v-model="exceptionForm.commitment" placeholder="业务承诺或补偿措施"></textarea>
        <input v-model="exceptionForm.effective_until" type="date" />
        <div class="actions">
          <button class="secondary-button" type="button" @click="exceptionDraft = null">取消</button>
          <button class="primary-button" type="submit">提交豁免</button>
        </div>
      </form>
    </div>
  </main>
</template>

<script>
import { onMounted, ref } from 'vue';
import { ElMessage } from 'element-plus';
import api from '../api';

const emptyRule = () => ({
  name: '',
  category: 'contract',
  target_type: 'contract',
  severity: 'medium',
  score: 10,
  action: 'warn',
  condition_json: { field: 'application.amount', operator: 'gte', value: 1000000 },
});

export default {
  name: 'RiskControlView',
  setup() {
    const metrics = ref({});
    const rules = ref([]);
    const assessments = ref([]);
    const contracts = ref([]);
    const exceptions = ref([]);
    const activeAssessment = ref(null);
    const selectedContractId = ref('');
    const assessing = ref(false);
    const ruleForm = ref(emptyRule());
    const ruleValue = ref('1000000');
    const exceptionDraft = ref(null);
    const exceptionForm = ref({ reason: '', commitment: '', effective_until: '' });

    const loadAll = async () => {
      try {
        const [dashboardRes, rulesRes, assessmentsRes, contractsRes, exceptionsRes] = await Promise.all([
          api.getRiskDashboard(),
          api.listRiskRules(),
          api.listRiskAssessments(),
          api.getContractHistory(),
          api.listRiskExceptions(),
        ]);
        metrics.value = dashboardRes.data.metrics || {};
        rules.value = rulesRes.data.items || [];
        assessments.value = assessmentsRes.data.items || [];
        contracts.value = (Array.isArray(contractsRes.data) ? contractsRes.data : []).filter((item) => item.record_type !== 'group');
        exceptions.value = exceptionsRes.data.items || [];
        if (!selectedContractId.value && contracts.value.length) selectedContractId.value = contracts.value[0].id;
        if (!activeAssessment.value && assessments.value.length) {
          await loadAssessmentDetail(assessments.value[0]);
        }
      } catch (error) {
        ElMessage.error(error.response?.data?.error || '加载风控数据失败');
      }
    };

    const loadAssessmentDetail = async (item) => {
      const res = await api.getContractRiskAssessment(item.contract_id);
      activeAssessment.value = res.data.item || item;
    };

    const assessSelected = async () => {
      assessing.value = true;
      try {
        const res = await api.assessContractRisk(selectedContractId.value);
        activeAssessment.value = res.data.item;
        ElMessage.success('风控评估已完成');
        await loadAll();
      } catch (error) {
        ElMessage.error(error.response?.data?.error || '风控评估失败');
      } finally {
        assessing.value = false;
      }
    };

    const createRule = async () => {
      if (!ruleForm.value.name.trim()) return ElMessage.warning('请填写规则名称');
      const rawValue = ruleValue.value;
      const value = ruleForm.value.condition_json.operator === 'in'
        ? String(rawValue).split(',').map((item) => item.trim()).filter(Boolean)
        : rawValue === 'true' ? true : rawValue === 'false' ? false : Number.isNaN(Number(rawValue)) ? rawValue : Number(rawValue);
      try {
        await api.createRiskRule({ ...ruleForm.value, condition_json: { ...ruleForm.value.condition_json, value } });
        ruleForm.value = emptyRule();
        ruleValue.value = '1000000';
        ElMessage.success('规则已创建');
        await loadAll();
      } catch (error) {
        ElMessage.error(error.response?.data?.error || '创建规则失败');
      }
    };

    const toggleRule = async (rule) => {
      await api.updateRiskRule(rule.id, { is_active: !rule.is_active });
      await loadAll();
    };

    const openException = (item) => {
      if (!activeAssessment.value?.contract_id) return;
      exceptionDraft.value = item;
      exceptionForm.value = { reason: '', commitment: '', effective_until: '' };
    };

    const submitException = async () => {
      if (!exceptionForm.value.reason.trim()) return ElMessage.warning('请填写豁免理由');
      await api.createRiskException({
        contract_id: activeAssessment.value.contract_id,
        assessment_item_id: exceptionDraft.value.id,
        ...exceptionForm.value,
      });
      exceptionDraft.value = null;
      ElMessage.success('豁免申请已提交');
      await loadAll();
    };

    const decideException = async (item, decision) => {
      try {
        await api.decideRiskException(item.id, { decision, comment: decision === 'approved' ? '同意豁免' : '不同意豁免' });
        ElMessage.success('豁免审批已处理');
        await loadAll();
      } catch (error) {
        ElMessage.error(error.response?.data?.error || '处理豁免失败');
      }
    };

    const levelText = (level) => ({ low: '低风险', medium: '中风险', high: '高风险', critical: '极高风险' }[level] || level || '—');
    const conclusionText = (value) => ({ pass: '通过', rectify: '需整改', approve: '需审批', exception_required: '需豁免', block: '禁止签署' }[value] || value || '—');
    const exceptionStatusText = (value) => ({ pending: '待审批', approved: '已通过', rejected: '已驳回', expired: '已过期' }[value] || value || '—');
    const normalizeLevel = (value) => ({ '高': 'high', '中': 'medium', '低': 'low' }[value] || value || 'medium');
    const displayRuleValue = (value) => Array.isArray(value) ? value.join(', ') : String(value);

    onMounted(loadAll);
    return {
      metrics, rules, assessments, contracts, exceptions, activeAssessment, selectedContractId,
      assessing, ruleForm, ruleValue, exceptionDraft, exceptionForm, loadAll, assessSelected,
      createRule, toggleRule, openException, submitException, decideException, levelText,
      conclusionText, exceptionStatusText, normalizeLevel, displayRuleValue,
    };
  },
};
</script>

<style scoped>
.rc-page { height: calc(100vh - 56px); overflow: auto; padding: 18px; background: #fff; color: #111; font-size: 13px; }
.rc-head { max-width: 1220px; margin: 0 auto 12px; display: flex; align-items: end; justify-content: space-between; gap: 12px; }
.eyebrow { margin: 0 0 4px; color: #666; font-size: 11px; font-weight: 900; }
h1, h2, h3, p { margin: 0; letter-spacing: 0; }
h1 { font-size: 24px; line-height: 1.2; }
.metric-grid { max-width: 1220px; margin: 0 auto 12px; display: grid; grid-template-columns: repeat(6, minmax(0, 1fr)); gap: 10px; }
.metric { border-radius: 8px; box-shadow: inset 0 0 0 1px #e5e5e5; padding: 12px; display: grid; gap: 8px; }
.metric span { color: #666; font-weight: 800; }
.metric strong { font-size: 24px; line-height: 1; }
.rc-grid { max-width: 1220px; margin: 0 auto; display: grid; grid-template-columns: minmax(0, 1fr) minmax(340px, .9fr); gap: 12px; }
.panel { border-radius: 8px; box-shadow: inset 0 0 0 1px #e5e5e5; padding: 14px; min-height: 360px; }
.panel-head { display: flex; justify-content: space-between; align-items: center; gap: 12px; margin-bottom: 10px; }
.panel-head h2 { font-size: 17px; }
.panel-head span { color: #666; font-weight: 900; }
select, input, textarea { min-height: 34px; border: 1px solid #e5e5e5; border-radius: 8px; padding: 0 10px; font-size: 13px; background: #fff; color: #111; }
textarea { min-height: 88px; padding: 8px 10px; resize: vertical; }
button { border: 0; border-radius: 8px; font-weight: 800; cursor: pointer; min-height: 32px; padding: 0 11px; }
button:disabled { opacity: .45; cursor: not-allowed; }
.primary-button { color: #fff; background: #111; }
.secondary-button { color: #111; background: #fff; box-shadow: inset 0 0 0 1px #e5e5e5; }
.full { width: 100%; margin-bottom: 10px; }
.assessment-item, .rule-item, .exception-item, .hit-item { border: 1px solid #eee; border-radius: 8px; padding: 12px; margin-bottom: 8px; }
.assessment-item, .rule-item { display: flex; align-items: center; justify-content: space-between; gap: 12px; }
.assessment-item { cursor: pointer; }
.assessment-item:hover { border-color: #111; }
h3 { font-size: 14px; margin-bottom: 4px; }
p { color: #666; line-height: 1.45; }
.score-box { display: grid; justify-items: end; gap: 5px; }
.score-box strong { font-size: 22px; }
.pill { border-radius: 999px; padding: 4px 9px; font-size: 12px; font-weight: 900; background: #f5f5f5; color: #333; white-space: nowrap; }
.pill.low, .pill.approved { background: #dcfce7; color: #166534; }
.pill.medium, .pill.pending { background: #fef3c7; color: #92400e; }
.pill.high, .pill.critical, .pill.rejected { background: #fee2e2; color: #b91c1c; }
.summary { border-radius: 8px; background: #fafafa; padding: 10px; margin-bottom: 10px; line-height: 1.5; }
.hit-title { display: flex; justify-content: space-between; align-items: center; gap: 10px; }
.hit-item button { margin-top: 10px; }
.rule-form { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; margin-bottom: 10px; }
.rule-form button { grid-column: span 2; }
.actions { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; margin-top: 10px; }
.empty { padding: 26px; text-align: center; color: #666; background: #fafafa; border-radius: 8px; }
.empty.compact { padding: 14px; }
.modal-mask { position: fixed; inset: 0; z-index: 60; background: rgba(0,0,0,.28); display: grid; place-items: center; padding: 18px; }
.modal { width: min(520px, 100%); border-radius: 8px; background: #fff; padding: 16px; display: grid; gap: 10px; box-shadow: 0 20px 60px rgba(0,0,0,.18); }
.modal h2 { font-size: 18px; }
@media (max-width: 980px) {
  .metric-grid, .rc-grid, .rule-form { grid-template-columns: 1fr; }
  .rule-form button { grid-column: auto; }
  .panel-head, .assessment-item, .rule-item { display: block; }
  .panel-head select, .score-box { margin-top: 10px; width: 100%; justify-items: start; }
}
</style>
