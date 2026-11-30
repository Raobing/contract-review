<template>
  <main class="login-page">
    <section class="brand-panel">
      <div class="brand-mark">
        <span>法</span>
      </div>
      <div>
        <p class="eyebrow">Enterprise Contract Review</p>
        <h1>合同智能审查与风控平台</h1>
        <p class="lead">面向法务、风控与业务团队的合同全生命周期协同入口。</p>
      </div>
      <div class="feature-grid">
        <article>
          <strong>合同审查</strong>
          <span>条款风险识别、证据依据、修订建议</span>
        </article>
        <article>
          <strong>审批风控</strong>
          <span>准入评分、规则命中、豁免留痕</span>
        </article>
        <article>
          <strong>履约闭环</strong>
          <span>签署归档、节点跟踪、到期预警</span>
        </article>
      </div>
    </section>

    <section class="login-panel">
      <div class="panel-title">
        <p class="eyebrow">Secure Sign In</p>
        <h2>登录工作台</h2>
      </div>
      <form @submit.prevent="submitLogin">
        <label>
          <span>租户</span>
          <input v-model="form.tenant_id" placeholder="default" />
        </label>
        <label>
          <span>用户名</span>
          <input v-model="form.username" autocomplete="username" placeholder="admin" />
        </label>
        <label>
          <span>密码</span>
          <input v-model="form.password" type="password" autocomplete="current-password" placeholder="Admin@123456" />
        </label>
        <button class="primary-button" :disabled="loading" type="submit">{{ loading ? '登录中...' : '登录系统' }}</button>
      </form>
      <p class="hint">默认本地管理员：admin / Admin@123456</p>
    </section>
  </main>
</template>

<script>
import { reactive, ref } from 'vue';
import { useRoute, useRouter } from 'vue-router';
import { ElMessage } from 'element-plus';
import api from '../api';
import { setAuthSession } from '../user';

export default {
  name: 'LoginView',
  setup() {
    const router = useRouter();
    const route = useRoute();
    const loading = ref(false);
    const form = reactive({ tenant_id: 'default', username: 'admin', password: 'Admin@123456' });

    const submitLogin = async () => {
      loading.value = true;
      try {
        const res = await api.login(form);
        setAuthSession(res.data);
        ElMessage.success('登录成功');
        router.replace(route.query.redirect || '/');
      } catch (error) {
        ElMessage.error(error.response?.data?.error || '登录失败');
      } finally {
        loading.value = false;
      }
    };

    return { form, loading, submitLogin };
  },
};
</script>

<style scoped>
.login-page {
  min-height: 100vh;
  display: grid;
  grid-template-columns: minmax(0, 1.1fr) minmax(360px, .9fr);
  background:
    linear-gradient(90deg, rgba(17,17,17,.78), rgba(17,17,17,.56)),
    url('https://images.unsplash.com/photo-1589578527966-fdac0f44566c?auto=format&fit=crop&w=1800&q=80');
  background-size: cover;
  background-position: center;
  color: #111;
  padding: 34px;
  gap: 24px;
}
.brand-panel {
  color: #fff;
  display: flex;
  flex-direction: column;
  justify-content: center;
  max-width: 720px;
  padding: 34px;
}
.brand-mark {
  width: 58px;
  height: 58px;
  border-radius: 8px;
  display: grid;
  place-items: center;
  border: 1px solid rgba(255,255,255,.38);
  background: rgba(255,255,255,.12);
  margin-bottom: 22px;
  font-size: 26px;
  font-weight: 900;
}
.eyebrow { margin: 0 0 8px; color: inherit; opacity: .72; font-size: 12px; font-weight: 900; text-transform: uppercase; }
h1, h2, p { letter-spacing: 0; }
h1 { margin: 0; font-size: 46px; line-height: 1.08; max-width: 620px; }
h2 { margin: 0; font-size: 28px; }
.lead { margin: 16px 0 0; max-width: 560px; color: rgba(255,255,255,.78); font-size: 16px; line-height: 1.7; }
.feature-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 10px; margin-top: 34px; }
.feature-grid article {
  min-height: 112px;
  border-radius: 8px;
  border: 1px solid rgba(255,255,255,.2);
  background: rgba(255,255,255,.1);
  padding: 14px;
  display: grid;
  align-content: space-between;
}
.feature-grid strong { font-size: 15px; }
.feature-grid span { color: rgba(255,255,255,.72); line-height: 1.5; font-size: 13px; }
.login-panel {
  align-self: center;
  justify-self: center;
  width: min(430px, 100%);
  background: rgba(255,255,255,.96);
  border-radius: 8px;
  box-shadow: inset 0 0 0 1px rgba(255,255,255,.72), 0 24px 70px rgba(0,0,0,.22);
  padding: 28px;
}
.panel-title { margin-bottom: 18px; }
.login-panel .eyebrow { color: #666; opacity: 1; }
form { display: grid; gap: 12px; }
label { display: grid; gap: 6px; color: #333; font-size: 13px; font-weight: 800; }
input { height: 38px; border: 1px solid #e5e5e5; border-radius: 8px; padding: 0 11px; font-size: 14px; }
button { height: 38px; border: 0; border-radius: 8px; font-weight: 900; cursor: pointer; }
button:disabled { opacity: .5; cursor: not-allowed; }
.primary-button { background: #111; color: #fff; }
.hint { margin: 14px 0 0; color: #777; font-size: 12px; line-height: 1.5; }
@media (max-width: 900px) {
  .login-page { grid-template-columns: 1fr; padding: 18px; }
  .brand-panel { padding: 16px 4px 0; }
  h1 { font-size: 34px; }
  .feature-grid { grid-template-columns: 1fr; margin-top: 20px; }
  .feature-grid article { min-height: 82px; }
}
</style>
