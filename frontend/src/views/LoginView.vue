<script setup lang="ts">
import { nextTick, onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { User, Lock, RefreshRight, Monitor, Coin, CircleCheck, Connection, Promotion } from '@element-plus/icons-vue'
import { authApi } from '@/api'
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
  captcha_code: '',
})
const loading = ref(false)
const showLdap = ref(false)
const captchaRequired = ref(false)
const captchaId = ref('')
const captchaImage = ref('')
const captchaLoading = ref(false)
let statusTimer: ReturnType<typeof setTimeout> | null = null

const brandFeatures = [
  { icon: Monitor, title: 'CMDB 资产', desc: '自动发现 · 云同步 · 探针' },
  { icon: Coin, title: '数据库管理', desc: 'SQL 控制台 · 全链路审计' },
  { icon: CircleCheck, title: '安全合规', desc: 'RBAC · 工单 · 操作追溯' },
  { icon: Connection, title: 'Web 终端', desc: 'SSH / SFTP · 会话录像' },
  { icon: Promotion, title: '发布流水线', desc: '容器构建 · 审批 · 记录' },
] as const

async function refreshCaptcha() {
  captchaLoading.value = true
  try {
    const { data } = await authApi.loginCaptcha()
    captchaId.value = data.captcha_id
    captchaImage.value = data.image
    form.value.captcha_code = ''
  } catch {
    ElMessage.error('验证码加载失败')
  } finally {
    captchaLoading.value = false
  }
}

async function syncLoginStatus() {
  const username = form.value.username.trim()
  if (!username) {
    captchaRequired.value = false
    return
  }
  try {
    const { data } = await authApi.loginStatus(username)
    captchaRequired.value = data.captcha_required
    if (data.captcha_required && !captchaImage.value) {
      await refreshCaptcha()
    }
  } catch {
    // ignore
  }
}

function scheduleStatusCheck() {
  if (statusTimer) clearTimeout(statusTimer)
  statusTimer = setTimeout(() => {
    void syncLoginStatus()
  }, 300)
}

watch(() => form.value.username, scheduleStatusCheck)

onMounted(async () => {
  await edition.load()
  await branding.load()
  showLdap.value = edition.hasFeature('ldap')
  branding.applyDocumentTitle('登录')
  await nextTick()
  usernameRef.value?.focus()
  if (form.value.username.trim()) {
    await syncLoginStatus()
  }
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
  if (captchaRequired.value) {
    if (!form.value.captcha_code.trim()) {
      ElMessage.warning('请输入图形验证码')
      return
    }
    if (!captchaId.value) {
      await refreshCaptcha()
      ElMessage.warning('请重新输入验证码')
      return
    }
  }
  loading.value = true
  try {
    await auth.login(
      username,
      form.value.password,
      form.value.auth_type,
      captchaRequired.value
        ? { captcha_id: captchaId.value, captcha_code: form.value.captcha_code.trim() }
        : undefined,
    )
    if (form.value.remember) {
      localStorage.setItem(REMEMBER_KEY, username)
    } else {
      localStorage.removeItem(REMEMBER_KEY)
    }
    ElMessage.success('登录成功')
    router.push('/dashboard')
  } catch (e: unknown) {
    const err = e as { response?: { status?: number; data?: { detail?: string } } }
    const detail = err.response?.data?.detail || '登录失败'
    ElMessage.error(detail)
    await syncLoginStatus()
    if (captchaRequired.value || err.response?.status === 400) {
      await refreshCaptcha()
    }
  } finally {
    loading.value = false
  }
}
</script>

<template>
  <div class="login-page">
    <div class="login-bg" aria-hidden="true">
      <span class="login-bg-orb login-bg-orb-a" />
      <span class="login-bg-orb login-bg-orb-b" />
      <span class="login-bg-orb login-bg-orb-c" />
    </div>
    <aside class="login-brand">
      <div class="brand-content">
        <div class="brand-head brand-reveal">
          <div class="brand-logo">
            <img v-if="branding.safeLogoUrl" :src="branding.safeLogoUrl" alt="" class="brand-logo-img" />
            <span v-else>{{ branding.logo_abbr }}</span>
          </div>
          <div class="brand-head-text">
            <h1>{{ branding.name }}</h1>
            <p v-if="branding.subtitle" class="brand-subtitle">{{ branding.subtitle }}</p>
          </div>
        </div>
        <p class="brand-tagline brand-reveal brand-reveal-delay-1">{{ branding.tagline || '企业级轻量容器云运维平台' }}</p>
        <div class="feature-grid">
          <div
            v-for="(item, idx) in brandFeatures"
            :key="item.title"
            class="feature-card feature-card-in"
            :style="{ '--stagger': idx }"
          >
            <div class="feature-icon">
              <el-icon><component :is="item.icon" /></el-icon>
            </div>
            <div class="feature-text">
              <strong>{{ item.title }}</strong>
              <span>{{ item.desc }}</span>
            </div>
          </div>
        </div>
      </div>
    </aside>

    <main class="login-form-wrap">
      <div class="login-card login-card-in">
        <div class="mobile-brand">
          <div class="mobile-brand-logo">
            <img v-if="branding.safeLogoUrl" :src="branding.safeLogoUrl" alt="" />
            <span v-else>{{ branding.logo_abbr }}</span>
          </div>
          <span class="mobile-brand-name">{{ branding.name }}</span>
        </div>

        <h2 class="login-title">登录</h2>
        <p class="subtitle">使用您的账号访问运维平台</p>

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

          <el-form-item v-if="captchaRequired" label="图形验证码">
            <div class="captcha-row">
              <el-input
                v-model="form.captcha_code"
                placeholder="请输入右侧字符"
                maxlength="6"
                autocomplete="off"
                @keyup.enter="onSubmit"
              />
              <button
                type="button"
                class="captcha-img-btn"
                title="点击刷新验证码"
                :disabled="captchaLoading"
                @click="refreshCaptcha"
              >
                <img v-if="captchaImage" :src="captchaImage" alt="验证码" class="captcha-img" />
                <el-icon v-else class="captcha-spin"><RefreshRight /></el-icon>
              </button>
            </div>
            <p class="captcha-hint">连续登录失败 3 次后需输入图形验证码</p>
          </el-form-item>

          <div class="login-meta">
            <el-checkbox v-model="form.remember">记住用户名</el-checkbox>
          </div>

          <el-button type="primary" native-type="submit" :loading="loading" class="submit-btn">
            登录
          </el-button>
          <p class="enter-hint">按 Enter 键可快速登录</p>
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
  position: relative;
  overflow: hidden;
  background: var(--op-bg);
}

.login-bg {
  position: absolute;
  inset: 0;
  z-index: 0;
  pointer-events: none;
  overflow: hidden;
  background:
    radial-gradient(ellipse 90% 70% at 8% 12%, rgba(37, 99, 235, 0.11), transparent 55%),
    radial-gradient(ellipse 60% 50% at 72% 78%, rgba(51, 65, 85, 0.08), transparent 50%),
    radial-gradient(ellipse 45% 35% at 55% 42%, rgba(37, 99, 235, 0.04), transparent 48%),
    linear-gradient(148deg, var(--op-bg) 35%, color-mix(in srgb, var(--op-bg) 82%, var(--op-primary)) 100%),
    var(--op-bg);
  box-shadow: inset 0 0 140px rgba(15, 23, 42, 0.05);
}

.login-bg-orb {
  position: absolute;
  border-radius: 50%;
  filter: blur(72px);
  opacity: 0.7;
  will-change: transform;
}

.login-bg-orb-a {
  width: min(480px, 55vw);
  height: min(480px, 55vw);
  top: -12%;
  left: -8%;
  background: rgba(37, 99, 235, 0.2);
  animation: orbDriftA 26s ease-in-out infinite alternate;
}

.login-bg-orb-b {
  width: min(380px, 45vw);
  height: min(380px, 45vw);
  bottom: -6%;
  left: 22%;
  background: rgba(100, 116, 139, 0.14);
  animation: orbDriftB 32s ease-in-out infinite alternate;
}

.login-bg-orb-c {
  width: min(300px, 38vw);
  height: min(300px, 38vw);
  top: 32%;
  right: 32%;
  background: rgba(37, 99, 235, 0.1);
  animation: orbDriftC 22s ease-in-out infinite alternate;
}

.login-bg::before {
  content: '';
  position: absolute;
  inset: 0;
  background:
    radial-gradient(ellipse 130% 95% at 50% 50%, transparent 42%, rgba(15, 23, 42, 0.06) 100%),
    radial-gradient(circle at 24% 36%, rgba(37, 99, 235, 0.07) 0%, transparent 40%);
}

.login-bg::after {
  content: '';
  position: absolute;
  inset: 0;
  background:
    linear-gradient(118deg, transparent 36%, rgba(255, 255, 255, 0.32) 50%, transparent 64%),
    radial-gradient(rgba(15, 23, 42, 0.06) 0.6px, transparent 0.6px);
  background-size: auto, 4px 4px;
  opacity: 0.45;
}

[data-theme='dark'] .login-bg {
  background:
    radial-gradient(ellipse 90% 70% at 8% 12%, rgba(59, 130, 246, 0.14), transparent 55%),
    radial-gradient(ellipse 60% 50% at 72% 78%, rgba(0, 0, 0, 0.45), transparent 50%),
    radial-gradient(ellipse 45% 35% at 55% 42%, rgba(59, 130, 246, 0.06), transparent 48%),
    linear-gradient(148deg, var(--op-bg) 35%, color-mix(in srgb, var(--op-bg) 88%, var(--op-primary)) 100%),
    var(--op-bg);
  box-shadow: inset 0 0 160px rgba(0, 0, 0, 0.35);
}

[data-theme='dark'] .login-bg-orb-a {
  background: rgba(59, 130, 246, 0.22);
}

[data-theme='dark'] .login-bg-orb-b {
  background: rgba(30, 41, 59, 0.55);
}

[data-theme='dark'] .login-bg-orb-c {
  background: rgba(59, 130, 246, 0.12);
}

[data-theme='dark'] .login-bg::before {
  background:
    radial-gradient(ellipse 130% 95% at 50% 50%, transparent 38%, rgba(0, 0, 0, 0.35) 100%),
    radial-gradient(circle at 24% 36%, rgba(59, 130, 246, 0.1) 0%, transparent 40%);
}

[data-theme='dark'] .login-bg::after {
  background:
    linear-gradient(118deg, transparent 36%, rgba(255, 255, 255, 0.04) 50%, transparent 64%),
    radial-gradient(rgba(255, 255, 255, 0.04) 0.6px, transparent 0.6px);
  background-size: auto, 4px 4px;
  opacity: 0.55;
}

@keyframes orbDriftA {
  from { transform: translate(0, 0) scale(1); }
  to { transform: translate(36px, 28px) scale(1.06); }
}

@keyframes orbDriftB {
  from { transform: translate(0, 0) scale(1); }
  to { transform: translate(-28px, -22px) scale(1.04); }
}

@keyframes orbDriftC {
  from { transform: translate(0, 0) scale(1); }
  to { transform: translate(20px, -18px) scale(1.05); }
}

.login-brand {
  flex: 1.1;
  position: relative;
  z-index: 1;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 48px 56px;
}

.brand-content {
  position: relative;
  z-index: 1;
  max-width: 520px;
  width: 100%;
  -webkit-font-smoothing: antialiased;
}


.brand-head {
  display: flex;
  align-items: center;
  gap: 18px;
  margin-bottom: 16px;
}

.brand-head-text {
  min-width: 0;
}

.brand-head .brand-logo {
  margin-bottom: 0;
  flex-shrink: 0;
}

.brand-content h1 {
  margin: 0;
  font-size: 28px;
  font-weight: 700;
  line-height: 1.2;
  color: var(--op-text);
}

.brand-head .brand-subtitle {
  margin: 6px 0 0;
  font-size: 14px;
  font-weight: 600;
  color: var(--op-text-secondary);
}

.brand-tagline {
  margin: 0 0 28px;
  font-size: 15px;
  color: var(--op-text-secondary);
  line-height: 1.65;
  max-width: 42ch;
}

.feature-grid {
  display: grid;
  grid-template-columns: repeat(2, 1fr);
  gap: 12px;
}

.feature-card {
  display: flex;
  gap: 12px;
  padding: 12px 14px;
  border-radius: var(--op-radius);
  background: var(--op-surface-solid);
  border: 1px solid var(--op-border);
  transition: border-color 0.25s var(--op-ease-premium), box-shadow 0.25s var(--op-ease-premium);
}

.feature-card:hover {
  border-color: color-mix(in srgb, var(--op-primary) 35%, var(--op-border));
  box-shadow: var(--op-shadow);
}

.feature-card-in {
  opacity: 0;
  animation: featureCutIn 0.7s cubic-bezier(0.16, 1, 0.3, 1) forwards;
  animation-delay: calc(0.28s + var(--stagger, 0) * 0.09s);
}

.brand-reveal {
  opacity: 0;
  animation: brandReveal 0.65s cubic-bezier(0.16, 1, 0.3, 1) forwards;
}

.brand-reveal-delay-1 {
  animation-delay: 0.1s;
}

.brand-logo {
  width: 48px;
  height: 48px;
  border-radius: 10px;
  background: var(--op-primary);
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 16px;
  font-weight: 700;
  color: #fff;
  margin-bottom: 20px;
  overflow: hidden;
  flex-shrink: 0;
}

.brand-logo-img {
  width: 100%;
  height: 100%;
  object-fit: contain;
  background: #fff;
  border-radius: 10px;
}

.feature-icon {
  width: 32px;
  height: 32px;
  border-radius: 8px;
  background: var(--op-surface-muted);
  border: 1px solid var(--op-border);
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 16px;
  color: var(--op-text-secondary);
  flex-shrink: 0;
}

.feature-grid .feature-card:last-child:nth-child(odd) {
  grid-column: 1 / -1;
  max-width: none;
}

.feature-text strong {
  font-size: 14px;
  font-weight: 600;
  color: var(--op-text);
}

.feature-text span {
  font-size: 13px;
  color: var(--op-text-secondary);
  line-height: 1.5;
}

.login-form-wrap {
  width: 440px;
  flex-shrink: 0;
  position: relative;
  z-index: 1;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 48px 32px;
  background: var(--op-surface-solid);
  border-left: 1px solid var(--op-border);
  box-shadow: -8px 0 32px rgba(15, 23, 42, 0.04);
}

[data-theme='dark'] .login-form-wrap {
  box-shadow: -8px 0 32px rgba(0, 0, 0, 0.25);
}

.login-card {
  width: 100%;
  max-width: 380px;
  padding: 0;
}

.login-card-in {
  opacity: 0;
  animation: loginSlideIn 0.75s cubic-bezier(0.16, 1, 0.3, 1) 0.12s forwards;
}

.login-title {
  margin: 0;
  font-size: 24px;
  font-weight: 700;
  color: var(--op-text);
}

.subtitle {
  color: var(--op-text-secondary);
  margin: 10px 0 28px;
  font-size: 14px;
  line-height: 1.5;
}

.login-card :deep(.el-form-item__label) {
  font-weight: 600;
  color: var(--op-text);
  padding-bottom: 6px;
}

.login-card :deep(.el-input__wrapper) {
  background: var(--op-surface-solid);
  box-shadow: 0 0 0 1px var(--op-border) inset !important;
  border-radius: var(--op-radius);
}

.login-card :deep(.el-input__wrapper:hover) {
  box-shadow: 0 0 0 1px var(--op-border-strong) inset !important;
}

.login-card :deep(.el-input.is-focus .el-input__wrapper) {
  box-shadow: 0 0 0 1px var(--op-primary) inset !important;
}

.login-card :deep(.el-input__prefix) {
  color: var(--op-text-muted);
}

.login-card :deep(.el-button--primary) {
  background: var(--op-primary);
  border-color: var(--op-primary);
  border-radius: var(--op-radius);
  box-shadow: none;
}

.login-card :deep(.el-button--primary:hover) {
  background: var(--op-primary-light);
  border-color: var(--op-primary-light);
}

.login-meta {
  margin: -4px 0 16px;
}

.login-meta :deep(.el-checkbox__label) {
  font-size: 13px;
  color: var(--op-text-secondary);
}

.enter-hint,
.login-footer {
  color: var(--op-text-muted);
}

.mobile-brand {
  display: none;
  align-items: center;
  gap: 12px;
  margin-bottom: 24px;
}

.mobile-brand-logo {
  width: 40px;
  height: 40px;
  border-radius: 8px;
  background: var(--op-primary);
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 14px;
  font-weight: 700;
  color: #fff;
  overflow: hidden;
}

.mobile-brand-logo img {
  width: 100%;
  height: 100%;
  object-fit: contain;
  background: #fff;
}

.mobile-brand-name {
  font-size: 16px;
  font-weight: 700;
  letter-spacing: -0.02em;
  color: var(--op-text);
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
  background: rgba(255, 255, 255, 0.7);
  border-color: var(--op-border);
  color: var(--op-text-secondary);
  border-radius: var(--op-radius);
}

.auth-radio :deep(.el-radio-button__original-radio:checked + .el-radio-button__inner) {
  background: var(--op-primary);
  border-color: var(--op-primary);
  color: #fff;
  box-shadow: none;
}

.captcha-row {
  display: flex;
  gap: 10px;
  width: 100%;
}

.captcha-row :deep(.el-input) {
  flex: 1;
}

.captcha-img-btn {
  flex-shrink: 0;
  width: 120px;
  height: 40px;
  padding: 0;
  border: 1px solid var(--op-border);
  border-radius: var(--op-radius);
  background: rgba(255, 255, 255, 0.85);
  cursor: pointer;
  overflow: hidden;
  display: flex;
  align-items: center;
  justify-content: center;
}

.captcha-img-btn:hover:not(:disabled) {
  border-color: var(--op-border-strong);
}

.captcha-img-btn:disabled {
  opacity: 0.7;
  cursor: wait;
}

.captcha-img {
  width: 100%;
  height: 100%;
  object-fit: cover;
}

.captcha-spin {
  font-size: 18px;
  color: var(--op-primary);
  animation: spin 0.8s linear infinite;
}

.captcha-hint {
  margin: 8px 0 0;
  font-size: 12px;
  color: var(--op-text-muted);
}

@keyframes spin {
  to { transform: rotate(360deg); }
}

.submit-btn {
  width: 100%;
  height: 46px;
  font-size: 15px;
  font-weight: 700;
  letter-spacing: -0.01em;
  border-radius: var(--op-radius-lg);
  margin-top: 4px;
}

.enter-hint {
  margin: 12px 0 0;
  text-align: center;
  font-size: 12px;
}

.login-footer {
  text-align: center;
  margin-top: 24px;
  padding-top: 16px;
  border-top: 1px solid var(--op-border);
  font-size: 12px;
}

@keyframes brandReveal {
  from {
    opacity: 0;
    transform: translateY(12px);
  }
  to {
    opacity: 1;
    transform: none;
  }
}

@keyframes featureCutIn {
  from {
    opacity: 0;
    transform: translateX(-28px);
    clip-path: inset(0 100% 0 0 round var(--op-radius));
  }
  to {
    opacity: 1;
    transform: translateX(0);
    clip-path: inset(0 0 0 0 round var(--op-radius));
  }
}

@keyframes loginSlideIn {
  from {
    opacity: 0;
    transform: translateX(20px);
  }
  to {
    opacity: 1;
    transform: none;
  }
}

[data-theme='dark'] .login-card :deep(.el-input__wrapper),
[data-theme='dark'] .captcha-img-btn {
  background: var(--op-surface-muted);
}

[data-theme='dark'] .auth-radio :deep(.el-radio-button__inner) {
  background: var(--op-surface-muted);
}

@media (prefers-reduced-motion: reduce) {
  .brand-reveal,
  .feature-card-in,
  .login-card-in {
    animation: none !important;
    opacity: 1 !important;
    transform: none !important;
    clip-path: none !important;
  }

  .login-bg-orb {
    animation: none !important;
  }
}

@media (prefers-reduced-transparency: reduce) {
  .feature-card,
  .login-card {
    backdrop-filter: none;
    -webkit-backdrop-filter: none;
    background: var(--op-surface);
  }
}

@media (max-width: 960px) {
  .login-brand {
    display: none;
  }

  .login-form-wrap {
    width: 100%;
    padding: 32px 20px;
    background: transparent;
    border-left: none;
    box-shadow: none;
  }

  .login-card {
    max-width: 420px;
    padding: 28px 24px 20px;
    background: var(--op-surface-solid);
    border: 1px solid var(--op-border);
    border-radius: var(--op-radius-lg);
    box-shadow: var(--op-shadow-md);
  }

  .mobile-brand {
    display: flex;
  }
}
</style>
