<script setup lang="ts">
import { nextTick, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { User, Lock } from '@element-plus/icons-vue'
import { useAuthStore } from '@/stores/auth'
import { useBrandingStore } from '@/stores/branding'
import { useEditionStore } from '@/stores/edition'

const REMEMBER_KEY = 'ops:login_username'

const router = useRouter()
const auth = useAuthStore()
const branding = useBrandingStore()
const edition = useEditionStore()
const usernameRef = ref<{ focus: () => void } | null>(null)

const form = ref({
  username: localStorage.getItem(REMEMBER_KEY) || '',
  password: '',
  auth_type: 'local' as 'local' | 'ldap',
  remember: !!localStorage.getItem(REMEMBER_KEY),
})
const loading = ref(false)
const showLdap = ref(false)

onMounted(async () => {
  await edition.load()
  await branding.load()
  showLdap.value = edition.hasFeature('ldap')
  branding.applyDocumentTitle('登录')
  await nextTick()
  usernameRef.value?.focus()
})

async function onSubmit() {
  const username = form.value.username.trim()
  if (!username) {
    ElMessage.warning('请输入用户名')
    return
  }
  if (!form.value.password) {
    ElMessage.warning('请输入密码')
    return
  }
  loading.value = true
  try {
    await auth.login(username, form.value.password, form.value.auth_type)
    if (form.value.remember) {
      localStorage.setItem(REMEMBER_KEY, username)
    } else {
      localStorage.removeItem(REMEMBER_KEY)
    }
    ElMessage.success('登录成功')
    router.push('/dashboard')
  } catch (e: any) {
    ElMessage.error(e.response?.data?.detail || '登录失败')
  } finally {
    loading.value = false
  }
}
</script>

<template>
  <div class="login-page">
    <aside class="login-brand">
      <div class="brand-content">
        <div class="brand-logo">
          <img v-if="branding.safeLogoUrl" :src="branding.safeLogoUrl" alt="" class="brand-logo-img" />
          <span v-else>{{ branding.logo_abbr }}</span>
        </div>
        <h1>{{ branding.name }}</h1>
        <p class="brand-tagline">{{ branding.tagline }}</p>
        <ul class="brand-features">
          <li>CMDB 资产目录 · 网络规划与跳板穿透</li>
          <li>Web 终端 / SFTP · 全量会话录像审计</li>
          <li>容器发布流水线 · 批量与定时作业</li>
          <li>权限工单 · 审批通过自动授权</li>
          <li>RBAC 三权分立 · 操作全链路追溯</li>
        </ul>
      </div>
    </aside>

    <main class="login-form-wrap">
      <div class="login-card">
        <div class="mobile-brand">
          <div class="mobile-brand-logo">
            <img v-if="branding.safeLogoUrl" :src="branding.safeLogoUrl" alt="" />
            <span v-else>{{ branding.logo_abbr }}</span>
          </div>
          <span class="mobile-brand-name">{{ branding.name }}</span>
        </div>

        <h2>欢迎回来</h2>
        <p class="subtitle">登录以继续访问运维平台</p>

        <el-form :model="form" label-position="top" size="large" @submit.prevent="onSubmit">
          <el-form-item v-if="showLdap" label="认证方式">
            <el-radio-group v-model="form.auth_type" class="auth-radio">
              <el-radio-button label="local">本地用户</el-radio-button>
              <el-radio-button label="ldap">LDAP</el-radio-button>
            </el-radio-group>
          </el-form-item>

          <el-form-item label="用户名">
            <el-input
              ref="usernameRef"
              v-model="form.username"
              placeholder="请输入用户名"
              autocomplete="username"
            >
              <template #prefix><el-icon><User /></el-icon></template>
            </el-input>
          </el-form-item>

          <el-form-item label="密码">
            <el-input
              v-model="form.password"
              type="password"
              show-password
              placeholder="请输入密码"
              autocomplete="current-password"
              @keyup.enter="onSubmit"
            >
              <template #prefix><el-icon><Lock /></el-icon></template>
            </el-input>
          </el-form-item>

          <div class="login-meta">
            <el-checkbox v-model="form.remember">记住用户名</el-checkbox>
          </div>

          <el-button type="primary" native-type="submit" :loading="loading" class="submit-btn">
            登录
          </el-button>
        </el-form>

        <div class="login-footer">
          <span>{{ branding.copyright_text || `© ${new Date().getFullYear()} ${branding.name || 'OpsPlatform'}` }}</span>
        </div>
      </div>
    </main>
  </div>
</template>

<style scoped>
.login-page {
  min-height: 100vh;
  display: flex;
}

.login-brand {
  flex: 1;
  background: linear-gradient(145deg, #0f172a 0%, #1e3a5f 50%, #2563eb 100%);
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 48px;
}

.brand-content {
  max-width: 400px;
  color: #fff;
}

.brand-logo {
  width: 56px;
  height: 56px;
  border-radius: 14px;
  background: rgba(148, 163, 184, 0.15);
  backdrop-filter: blur(8px);
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 20px;
  font-weight: 800;
  margin-bottom: 24px;
  overflow: hidden;
  flex-shrink: 0;
}

.brand-logo-img {
  width: 100%;
  height: 100%;
  object-fit: contain;
  background: transparent;
}

.brand-content h1 {
  margin: 0;
  font-size: 32px;
  font-weight: 800;
  letter-spacing: -0.03em;
}

.brand-tagline {
  margin: 12px 0 32px;
  font-size: 16px;
  color: rgba(255, 255, 255, 0.75);
  line-height: 1.5;
}

.brand-features {
  list-style: none;
  padding: 0;
  margin: 0;
}

.brand-features li {
  padding: 9px 0;
  font-size: 14px;
  line-height: 1.45;
  color: rgba(255, 255, 255, 0.88);
  border-bottom: 1px solid rgba(255, 255, 255, 0.1);
}

.brand-features li:last-child {
  border-bottom: none;
}

.brand-features li::before {
  content: '✓';
  margin-right: 10px;
  color: #60a5fa;
  font-weight: 700;
}

.login-form-wrap {
  width: 480px;
  flex-shrink: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 48px;
  background: var(--el-bg-color);
}

.login-card {
  width: 100%;
  max-width: 360px;
  animation: loginSlideUp 0.6s ease-out;
}

.mobile-brand {
  display: none;
  align-items: center;
  gap: 12px;
  margin-bottom: 28px;
}

.mobile-brand-logo {
  width: 44px;
  height: 44px;
  border-radius: 12px;
  background: linear-gradient(145deg, #1e40af, #2563eb);
  display: flex;
  align-items: center;
  justify-content: center;
  overflow: hidden;
  color: #fff;
  font-weight: 800;
  font-size: 16px;
}

.mobile-brand-logo img {
  width: 100%;
  height: 100%;
  object-fit: contain;
  background: transparent;
}

.mobile-brand-name {
  font-size: 18px;
  font-weight: 700;
  color: var(--op-text);
}

.login-card h2 {
  margin: 0;
  font-size: 24px;
  font-weight: 700;
  color: var(--op-text);
}

.subtitle {
  color: var(--op-text-secondary);
  margin: 8px 0 28px;
  font-size: 14px;
}

.login-card :deep(.el-form-item__label) {
  font-weight: 600;
  color: var(--op-text);
  padding-bottom: 6px;
}

.login-card :deep(.el-input__wrapper) {
  background: var(--el-fill-color-light);
  box-shadow: none !important;
  border-radius: 8px;
  transition: box-shadow 0.2s;
}
.login-card :deep(.el-input__wrapper:hover) {
  box-shadow: 0 0 0 1px var(--el-color-primary-light-5) !important;
}
.login-card :deep(.el-input.is-focus .el-input__wrapper) {
  box-shadow: 0 0 0 1px var(--el-color-primary) !important;
}

.auth-radio {
  width: 100%;
  display: flex;
}

.auth-radio :deep(.el-radio-button) {
  flex: 1;
}

.auth-radio :deep(.el-radio-button__inner) {
  width: 100%;
}

.login-meta {
  margin: -4px 0 16px;
}

.login-meta :deep(.el-checkbox__label) {
  font-size: 13px;
  color: var(--op-text-secondary);
}

.submit-btn {
  width: 100%;
  height: 44px;
  font-size: 15px;
  font-weight: 600;
  border-radius: 8px;
  margin-top: 4px;
  transition: all 0.2s;
}
.submit-btn:hover {
  transform: translateY(-1px);
  box-shadow: 0 4px 12px rgba(37, 99, 235, 0.3);
}

.login-footer {
  text-align: center;
  margin-top: 32px;
  font-size: 12px;
  color: var(--op-text-muted);
}

@keyframes loginSlideUp {
  from { opacity: 0; transform: translateY(24px); }
  to { opacity: 1; transform: translateY(0); }
}

@media (max-width: 900px) {
  .login-brand {
    display: none;
  }

  .login-form-wrap {
    width: 100%;
    padding: 32px 24px;
  }

  .mobile-brand {
    display: flex;
  }
}
</style>
