<template>
  <div id="app">
    <header class="app-header">
      <router-link to="/" class="brand" aria-label="合同审查首页">
        <img src="/asserts/logo.png" alt="合同审查" />
        <span>合同审查</span>
      </router-link>
      <nav class="app-nav">
        <router-link to="/" class="nav-link" active-class="nav-link-active">工作台</router-link>
        <router-link to="/review" class="nav-link" active-class="nav-link-active">合同审查</router-link>
        <router-link to="/ledger" class="nav-link" active-class="nav-link-active">合同台账</router-link>
        <router-link to="/business" class="nav-link" active-class="nav-link-active">业务运营</router-link>
        <router-link v-if="canSeeRiskControl" to="/risk-control" class="nav-link" active-class="nav-link-active">风控中心</router-link>
        <router-link v-if="canSeeApprovals" to="/approvals" class="nav-link" active-class="nav-link-active">审批待办</router-link>
        <router-link to="/risks" class="nav-link" active-class="nav-link-active">风险整改</router-link>
        <router-link to="/qna" class="nav-link" active-class="nav-link-active">智能问答</router-link>
        <router-link v-if="canSeeSettings" to="/settings" class="nav-link" active-class="nav-link-active">知识库</router-link>
      </nav>
      <div v-if="user" class="user-box">
        <div class="notification-box">
          <button class="notice-button" @click="toggleNotifications">通知 <strong v-if="unreadCount">{{ unreadCount }}</strong></button>
          <section v-if="notificationsOpen" class="notice-popover">
            <div class="notice-head">
              <span>通知中心</span>
              <button @click="loadNotifications">刷新</button>
            </div>
            <div v-if="notifications.length === 0" class="notice-empty">暂无通知</div>
            <article v-for="item in notifications" :key="item.id" class="notice-row" :class="{ unread: item.status === 'unread' }">
              <strong>{{ item.title }}</strong>
              <p>{{ item.content || '无详细内容' }}</p>
              <button v-if="item.status === 'unread'" @click="markNoticeRead(item)">标记已读</button>
            </article>
          </section>
        </div>
        <span>{{ user.display_name || user.username }} · {{ roleText(user.role) }}</span>
        <button @click="logout">退出</button>
      </div>
    </header>
    <router-view />
  </div>
</template>

<script>
import { computed, onMounted, ref, watch } from 'vue';
import { useRouter } from 'vue-router';
import { authState, clearAuthSession } from './user';
import api from './api';

export default {
  name: 'App',
  setup() {
    const router = useRouter();
    const user = computed(() => authState.user);
    const notifications = ref([]);
    const notificationsOpen = ref(false);
    const adminRoles = ['admin', 'legal_manager', 'risk_manager'];
    const canSeeRiskControl = computed(() => adminRoles.includes(user.value?.role) || user.value?.role === 'reviewer');
    const canSeeApprovals = computed(() => ['admin', 'legal_manager', 'reviewer'].includes(user.value?.role));
    const canSeeSettings = computed(() => ['admin', 'legal_manager'].includes(user.value?.role));
    const roleText = (role) => ({ admin: '管理员', legal_manager: '法务主管', risk_manager: '风控经理', reviewer: '审查员', business_user: '业务用户' }[role] || role);
    const logout = async () => {
      try {
        await api.logout();
      } catch (error) {
        // 本地退出优先，后端令牌撤销失败由审计与过期机制兜底。
      }
      clearAuthSession();
      notifications.value = [];
      notificationsOpen.value = false;
      router.replace('/login');
    };
    const loadNotifications = async () => {
      if (!user.value) {
        notifications.value = [];
        return;
      }
      try {
        const res = await api.listNotifications();
        const items = res?.data?.items || [];
        notifications.value = Array.isArray(items) ? items : [];
      } catch (error) {
        notifications.value = [];
      }
    };
    const toggleNotifications = async () => {
      notificationsOpen.value = !notificationsOpen.value;
      if (notificationsOpen.value) {
        await loadNotifications();
      }
    };
    const markNoticeRead = async (item) => {
      if (!item?.id) return;
      try {
        await api.markNotificationRead(item.id);
        item.status = 'read';
      } catch (error) {
        // ignore
      }
    };
    const unreadCount = computed(() => notifications.value.filter((n) => n.status === 'unread').length);
    watch(user, () => {
      notifications.value = [];
      notificationsOpen.value = false;
      loadNotifications();
    });
    onMounted(loadNotifications);
    return {
      user,
      notifications,
      notificationsOpen,
      unreadCount,
      canSeeRiskControl,
      canSeeApprovals,
      canSeeSettings,
      roleText,
      loadNotifications,
      toggleNotifications,
      markNoticeRead,
      logout,
    };
  },
};
</script>

<style>
:root {
  color: #111111;
  background: #ffffff;
  font-family: Inter, ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Microsoft YaHei", Arial, sans-serif;
  letter-spacing: 0;
}

* {
  box-sizing: border-box;
}

html,
body,
#app {
  min-height: 100%;
  margin: 0;
}

body {
  background: #ffffff;
  -webkit-font-smoothing: antialiased;
  -moz-osx-font-smoothing: grayscale;
}

a {
  color: inherit;
}

.app-header {
  position: sticky;
  top: 0;
  z-index: 40;
  height: 56px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 14px;
  padding: 0 18px;
  background: rgba(255, 255, 255, 0.92);
  backdrop-filter: blur(18px);
  box-shadow: inset 0 -1px 0 #e5e5e5;
}

.brand {
  display: flex;
  align-items: center;
  gap: 8px;
  color: #111111;
  text-decoration: none;
  font-size: 15px;
  font-weight: 900;
  white-space: nowrap;
}

.brand img {
  width: 26px;
  height: 26px;
  border-radius: 8px;
}

.app-nav {
  display: flex;
  align-items: center;
  gap: 5px;
  overflow-x: auto;
}

.user-box {
  position: relative;
  display: flex;
  align-items: center;
  gap: 8px;
  color: #555;
  font-size: 12px;
  font-weight: 800;
  white-space: nowrap;
}

.notification-box {
  position: relative;
}

.notice-button {
  position: relative;
}

.notice-button strong {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 18px;
  height: 18px;
  margin-left: 4px;
  border-radius: 999px;
  background: #b91c1c;
  color: #fff;
  font-size: 11px;
}

.notice-popover {
  position: absolute;
  right: 0;
  top: 36px;
  z-index: 90;
  width: min(360px, calc(100vw - 28px));
  max-height: 460px;
  overflow: auto;
  border: 1px solid #e5e5e5;
  border-radius: 8px;
  background: #fff;
  padding: 10px;
  box-shadow: 0 18px 44px rgba(0, 0, 0, 0.14);
}

.notice-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 8px;
  color: #111;
  font-weight: 900;
}

.notice-row {
  border: 1px solid #eee;
  border-radius: 8px;
  padding: 9px;
  margin-bottom: 7px;
  white-space: normal;
}

.notice-row.unread {
  border-color: #111;
}

.notice-row strong {
  display: block;
  color: #111;
  font-size: 13px;
}

.notice-row p {
  margin: 4px 0 7px;
  color: #666;
  line-height: 1.45;
}

.notice-empty {
  padding: 16px;
  text-align: center;
  color: #666;
}

.user-box button {
  height: 28px;
  border: 0;
  border-radius: 8px;
  padding: 0 9px;
  background: #f5f5f5;
  color: #111;
  font-weight: 900;
  cursor: pointer;
}

.nav-link {
  display: inline-flex;
  align-items: center;
  min-height: 32px;
  padding: 0 10px;
  border-radius: 8px;
  color: #666666;
  text-decoration: none;
  font-size: 13px;
  font-weight: 800;
  white-space: nowrap;
  transition: background 0.15s ease, color 0.15s ease;
}

.nav-link:hover {
  color: #111111;
  background: #f5f5f5;
}

.nav-link-active {
  color: #ffffff;
  background: #111111;
}

.el-button,
.el-input__wrapper,
.el-textarea__inner,
.el-select__wrapper {
  border-radius: 8px !important;
}

.el-input__wrapper,
.el-select__wrapper {
  min-height: 34px !important;
}

.el-textarea__inner {
  font-size: 13px !important;
  line-height: 1.45 !important;
}

@media (max-width: 680px) {
  .app-header {
    height: auto;
    min-height: 56px;
    align-items: flex-start;
    flex-direction: column;
    padding: 10px 14px;
  }

  .app-nav {
    width: 100%;
  }

  .user-box {
    width: 100%;
    justify-content: space-between;
  }
}
</style>

