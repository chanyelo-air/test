<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { authApi } from '@/api'
import { useAuthStore } from '@/stores/auth'
import { formatLocalDateTime } from '@/utils/datetime'

const auth = useAuthStore()
const profileLoading = ref(false)
const profileSaving = ref(false)
const passwordSaving = ref(false)

const profileForm = reactive({
  display_name: '',
  email: '',
})

const passwordForm = reactive({
  current_password: '',
  new_password: '',
  confirm_password: '',
})

const isLdap = computed(() => auth.user?.auth_source === 'ldap')

const authSourceLabel = computed(() => (isLdap.value ? 'LDAP' : '本地账号'))

const roleLabels = computed(() =>
  (auth.user?.roles || []).map((r) => r.name).join('、') || '-',
)

function formatTime(value?: string) {
  return formatLocalDateTime(value)
}

async function loadProfile() {
  profileLoading.value = true
  try {
    await auth.fetchProfile()
    profileForm.display_name = auth.user?.display_name || ''
    profileForm.email = auth.user?.email || ''
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.detail || '加载个人资料失败')
  } finally {
    profileLoading.value = false
  }
}

async function saveProfile() {
  profileSaving.value = true
  try {
    const { data } = await authApi.updateProfile({
      display_name: profileForm.display_name.trim() || undefined,
      email: profileForm.email.trim() || undefined,
    })
    auth.user = data
    ElMessage.success('资料已保存')
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.detail || '保存失败')
  } finally {
    profileSaving.value = false
  }
}

async function submitPassword() {
  if (passwordForm.new_password !== passwordForm.confirm_password) {
    ElMessage.warning('两次输入的新密码不一致')
    return
  }
  passwordSaving.value = true
  try {
    const { data } = await authApi.changePassword({
      current_password: passwordForm.current_password,
      new_password: passwordForm.new_password,
    })
    passwordForm.current_password = ''
    passwordForm.new_password = ''
    passwordForm.confirm_password = ''
    await auth.fetchProfile()
    ElMessage.success(data.message || '密码已更新')
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.detail || '修改密码失败')
  } finally {
    passwordSaving.value = false
  }
}

onMounted(() => {
  void loadProfile()
})
</script>

<template>
  <div class="profile-page">
    <el-card v-loading="profileLoading" shadow="never" class="profile-card">
      <template #header>
        <span>基本信息</span>
      </template>
      <el-descriptions :column="2" border size="small" class="profile-desc">
        <el-descriptions-item label="用户名">{{ auth.user?.username }}</el-descriptions-item>
        <el-descriptions-item label="登录方式">{{ authSourceLabel }}</el-descriptions-item>
        <el-descriptions-item label="角色">{{ roleLabels }}</el-descriptions-item>
        <el-descriptions-item label="注册时间">{{ formatTime(auth.user?.created_at) }}</el-descriptions-item>
      </el-descriptions>
      <el-form label-width="96px" class="profile-form" @submit.prevent="saveProfile">
        <el-form-item label="显示名称">
          <el-input v-model="profileForm.display_name" maxlength="64" show-word-limit placeholder="侧边栏显示名" />
        </el-form-item>
        <el-form-item label="邮箱">
          <el-input v-model="profileForm.email" maxlength="128" placeholder="可选" />
        </el-form-item>
        <el-form-item>
          <el-button type="primary" :loading="profileSaving" @click="saveProfile">保存资料</el-button>
        </el-form-item>
      </el-form>
    </el-card>

    <el-card shadow="never" class="profile-card">
      <template #header>
        <span>修改密码</span>
      </template>
      <template v-if="isLdap">
        <el-alert
          type="info"
          :closable="false"
          title="LDAP 用户请在企业目录服务中修改密码，本系统不支持修改。"
        />
      </template>
      <el-form
        v-else
        label-width="96px"
        class="profile-form"
        @submit.prevent="submitPassword"
      >
        <el-form-item label="当前密码" required>
          <el-input v-model="passwordForm.current_password" type="password" show-password autocomplete="current-password" />
        </el-form-item>
        <el-form-item label="新密码" required>
          <el-input v-model="passwordForm.new_password" type="password" show-password autocomplete="new-password" />
          <div class="form-hint">至少 8 位，须同时包含字母和数字</div>
        </el-form-item>
        <el-form-item label="确认密码" required>
          <el-input v-model="passwordForm.confirm_password" type="password" show-password autocomplete="new-password" />
        </el-form-item>
        <el-form-item>
          <el-button type="primary" :loading="passwordSaving" @click="submitPassword">更新密码</el-button>
        </el-form-item>
      </el-form>
    </el-card>
  </div>
</template>

<style scoped>
.profile-page {
  display: flex;
  flex-direction: column;
  gap: 16px;
  max-width: 720px;
}

.profile-card {
  border-radius: var(--op-radius, 12px);
}

.profile-desc {
  margin-bottom: 20px;
}

.profile-form {
  max-width: 480px;
}

.form-hint {
  margin-top: 6px;
  font-size: 12px;
  color: var(--el-text-color-secondary);
}
</style>
