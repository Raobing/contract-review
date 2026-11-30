<template>
  <section class="org-tab">
    <div class="section-head">
      <div>
        <h2>租户与组织</h2>
        <p>管理当前租户下的部门、用户角色和数据归属。</p>
      </div>
      <button class="secondary-button" @click="loadAll">刷新</button>
    </div>

    <div class="tenant-card">
      <span>当前租户</span>
      <strong>{{ tenant?.name || tenant?.id || 'default' }}</strong>
      <small>{{ tenant?.status || 'active' }}</small>
    </div>

    <div class="grid">
      <div class="panel">
        <div class="panel-head">
          <h3>部门</h3>
        </div>
        <form class="inline-form" @submit.prevent="createDepartment">
          <input v-model="departmentName" placeholder="部门名称" />
          <button class="primary-button" type="submit">新增</button>
        </form>
        <div v-if="departments.length === 0" class="empty">暂无部门</div>
        <div v-for="dep in departments" :key="dep.id" class="row">
          <span>{{ dep.name }}</span>
          <small>{{ dep.status }}</small>
        </div>
      </div>

      <div class="panel">
        <div class="panel-head">
          <h3>用户与角色</h3>
        </div>
        <form class="user-create" @submit.prevent="createUser">
          <input v-model="userForm.username" placeholder="用户名" />
          <input v-model="userForm.display_name" placeholder="姓名" />
          <input v-model="userForm.password" type="password" placeholder="初始密码" />
          <select v-model="userForm.role">
            <option v-for="role in roleOptions" :key="role.role" :value="role.role">{{ role.role }}</option>
          </select>
          <button class="primary-button" type="submit">新增账号</button>
        </form>
        <div v-if="users.length === 0" class="empty">暂无用户</div>
        <div v-for="user in users" :key="user.id" class="user-row">
          <div>
            <strong>{{ user.display_name || user.username || `#${user.id}` }}</strong>
            <p>{{ user.username || user.fingerprint_id }} · {{ user.status }} · 最近登录 {{ formatTime(user.last_login_at) }}</p>
            <p class="security-line">
              失败 {{ user.failed_login_count || 0 }} 次
              <span v-if="isLocked(user)">· 锁定至 {{ formatTime(user.locked_until) }}</span>
              <span v-else>· 未锁定</span>
            </p>
          </div>
          <select v-model="user.role" @change="saveUser(user)">
            <option v-for="role in roleOptions" :key="role.role" :value="role.role">{{ role.role }}</option>
          </select>
          <select v-model="user.department_id" @change="saveUser(user)">
            <option :value="null">未分配部门</option>
            <option v-for="dep in departments" :key="dep.id" :value="dep.id">{{ dep.name }}</option>
          </select>
          <div class="user-actions">
            <button class="secondary-button" @click="toggleStatus(user)">{{ user.status === 'active' ? '禁用' : '启用' }}</button>
            <button v-if="isLocked(user) || Number(user.failed_login_count || 0) > 0" class="secondary-button" @click="unlockUser(user)">解锁</button>
            <button class="secondary-button" @click="resetPassword(user)">重置密码</button>
          </div>
        </div>
      </div>
    </div>

    <div class="panel">
      <div class="panel-head">
        <h3>角色权限矩阵</h3>
      </div>
      <div class="permission-grid">
        <article v-for="role in editableRoles" :key="role.role" class="permission-card">
          <div class="permission-title">
            <strong>{{ role.role }}</strong>
            <small>{{ role.inherited ? '默认权限' : '租户自定义' }}</small>
          </div>
          <div class="permission-options">
            <label v-for="permission in permissionOptions" :key="`${role.role}-${permission}`">
              <input v-model="role.permissions" type="checkbox" :value="permission" />
              <span>{{ permission }}</span>
            </label>
          </div>
          <button class="secondary-button" @click="saveRolePermissions(role)">保存权限</button>
        </article>
      </div>
    </div>
  </section>
</template>

<script>
import { computed, onMounted, ref } from 'vue';
import { ElMessage } from 'element-plus';
import api from '../../api';

export default {
  name: 'OrganizationTab',
  setup() {
    const tenant = ref(null);
    const departments = ref([]);
    const users = ref([]);
    const roleOptions = ref([]);
    const permissionOptions = ref([]);
    const departmentName = ref('');
    const userForm = ref({ username: '', display_name: '', password: 'ChangeMe@123', role: 'reviewer' });

    const loadAll = async () => {
      try {
        const [tenantRes, depRes, userRes, roleRes] = await Promise.all([
          api.getTenantInfo(),
          api.listDepartments(),
          api.listOrganizationUsers(),
          api.listOrganizationRoles(),
        ]);
        tenant.value = tenantRes.data.tenant;
        departments.value = depRes.data.items || [];
        users.value = (userRes.data.items || []).map((user) => ({
          ...user,
          department_id: user.department_id || null,
        }));
        roleOptions.value = roleRes.data.items || [];
        permissionOptions.value = roleRes.data.permissions || [];
      } catch (error) {
        ElMessage.error(error.response?.data?.error || '加载组织信息失败');
      }
    };

    const createDepartment = async () => {
      if (!departmentName.value.trim()) return;
      try {
        await api.createDepartment({ name: departmentName.value.trim() });
        departmentName.value = '';
        ElMessage.success('部门已创建');
        await loadAll();
      } catch (error) {
        ElMessage.error(error.response?.data?.error || '创建部门失败');
      }
    };

    const saveUser = async (user) => {
      try {
        await api.updateOrganizationUser(user.id, {
          role: user.role,
          department_id: user.department_id || null,
        });
        ElMessage.success('用户已更新');
      } catch (error) {
        ElMessage.error(error.response?.data?.error || '更新用户失败');
      }
    };

    const createUser = async () => {
      if (!userForm.value.username || !userForm.value.password) return ElMessage.warning('请填写用户名和初始密码');
      try {
        await api.createOrganizationUser(userForm.value);
        userForm.value = { username: '', display_name: '', password: 'ChangeMe@123', role: 'reviewer' };
        ElMessage.success('账号已创建');
        await loadAll();
      } catch (error) {
        ElMessage.error(error.response?.data?.error || '创建账号失败');
      }
    };

    const toggleStatus = async (user) => {
      await api.updateOrganizationUser(user.id, { status: user.status === 'active' ? 'disabled' : 'active' });
      ElMessage.success('账号状态已更新');
      await loadAll();
    };

    const unlockUser = async (user) => {
      try {
        await api.unlockOrganizationUser(user.id);
        ElMessage.success('账号已解锁');
        await loadAll();
      } catch (error) {
        ElMessage.error(error.response?.data?.error || '解锁失败');
      }
    };

    const resetPassword = async (user) => {
      const password = window.prompt(`请输入 ${user.username || user.id} 的新密码`, 'ChangeMe@123');
      if (!password) return;
      try {
        await api.resetOrganizationUserPassword(user.id, { password });
        ElMessage.success('密码已重置');
      } catch (error) {
        ElMessage.error(error.response?.data?.error || '重置失败');
      }
    };

    const editableRoles = computed(() => roleOptions.value.filter((role) => role.role !== 'admin' && role.role !== 'anonymous'));

    const saveRolePermissions = async (role) => {
      try {
        await api.updateRolePermissions(role.role, { permissions: role.permissions || [] });
        ElMessage.success('角色权限已保存');
        await loadAll();
      } catch (error) {
        ElMessage.error(error.response?.data?.error || '保存角色权限失败');
      }
    };

    const formatTime = (value) => value ? new Date(value).toLocaleString('zh-CN') : '—';
    const isLocked = (user) => user.locked_until && new Date(user.locked_until).getTime() > Date.now();

    onMounted(loadAll);
    return { tenant, departments, users, roleOptions, permissionOptions, editableRoles, userForm, departmentName, loadAll, createDepartment, saveUser, createUser, toggleStatus, unlockUser, resetPassword, saveRolePermissions, formatTime, isLocked };
  },
};
</script>

<style scoped>
.org-tab { display: grid; gap: 12px; }
.section-head { display: flex; align-items: end; justify-content: space-between; gap: 12px; }
h2, h3, p { margin: 0; letter-spacing: 0; }
h2 { font-size: 18px; }
h3 { font-size: 15px; }
p { color: #666; line-height: 1.45; }
button { border: 0; border-radius: 8px; font-weight: 800; cursor: pointer; min-height: 32px; padding: 0 11px; }
.primary-button { background: #111; color: #fff; }
.secondary-button { background: #fff; color: #111; box-shadow: inset 0 0 0 1px #e5e5e5; }
.tenant-card, .panel { border-radius: 8px; box-shadow: inset 0 0 0 1px #e5e5e5; padding: 12px; }
.tenant-card { display: flex; align-items: center; gap: 10px; }
.tenant-card span, small { color: #666; }
.grid { display: grid; grid-template-columns: 340px minmax(0, 1fr); gap: 12px; }
.panel-head { margin-bottom: 10px; }
.inline-form { display: flex; gap: 8px; margin-bottom: 10px; }
input, select { height: 34px; border: 1px solid #e5e5e5; border-radius: 8px; padding: 0 10px; font-size: 13px; background: #fff; }
input { flex: 1; }
.row, .user-row { border: 1px solid #eee; border-radius: 8px; padding: 9px; margin-bottom: 8px; }
.row { display: flex; justify-content: space-between; }
.user-row { display: grid; grid-template-columns: minmax(0, 1fr) 150px 170px 160px; gap: 8px; align-items: center; }
.user-create { display: grid; grid-template-columns: repeat(5, minmax(0, 1fr)); gap: 8px; margin-bottom: 10px; }
.user-row strong { font-size: 13px; }
.user-row p { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-size: 12px; }
.security-line { color: #8a6d1d; }
.user-actions { display: flex; gap: 6px; flex-wrap: wrap; }
.user-actions button { min-height: 30px; padding: 0 8px; }
.permission-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px; }
.permission-card { border: 1px solid #eee; border-radius: 8px; padding: 10px; display: grid; gap: 8px; }
.permission-title { display: flex; justify-content: space-between; gap: 8px; align-items: center; }
.permission-options { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 6px 10px; max-height: 180px; overflow: auto; }
.permission-options label { display: flex; align-items: center; gap: 6px; min-width: 0; color: #333; font-size: 12px; }
.permission-options input { flex: 0 0 auto; width: 14px; height: 14px; padding: 0; }
.permission-options span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.empty { padding: 20px; border-radius: 8px; text-align: center; color: #666; background: #fafafa; }
@media (max-width: 900px) { .grid, .user-create, .permission-grid, .permission-options { grid-template-columns: 1fr; } .user-row { grid-template-columns: 1fr; } }
</style>
