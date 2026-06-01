<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { useAuthStore } from '@/stores/auth'
import { useBrandingStore } from '@/stores/branding'
import { useEditionStore } from '@/stores/edition'

const router = useRouter()
const auth = useAuthStore()
const branding = useBrandingStore()
const edition = useEditionStore()
const form = ref({
  username: '',
  password: '',
  auth_type: 'local' as 'local' | 'ldap',
})
const loading = ref(false)

onMounted(async () => {
  await edition.load()
  branding.load()
})

async function onSubmit() {
  loading.value = true
  try {
    await auth.login(form.value.username, form.value.password, form.value.auth_type)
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
    <div class="login-brand">
      <div class="brand-content">
        <div class="brand-logo">
          <img v-if="branding.logo_url" :src="branding.logo_url" alt="" class="brand-logo-img" />
          <span v-else>{{ branding.logo_abbr }}</span>
        </div>
        <h1>{{ branding.name }}</h1>
        <p>{{ branding.tagline }}</p>
        <ul class="brand-features">
          <li>CMDB 资产与跳板穿透</li>
          <li>SSH 终端 / SFTP 文件管理</li>
          <li>发布流水线与批量作业</li>
          <li>三重权限 · 审计可追溯</li>
        </ul>
      </div>
    </div>
    <div class="login-form-wrap">
      <div class="login-card">
        <h2>欢迎回来</h2>
        <p class="subtitle">登录以继续访问运维平台</p>
        <el-form :model="form" label-position="top" size="large" @submit.prevent="onSubmit">
          <el-form-item v-if="edition.hasFeature('ldap')" label="认证方式">
            <el-radio-group v-model="form.auth_type" class="auth-radio">
              <el-radio-button label="local">本地用户</el-radio-button>
              <el-radio-button label="ldap">LDAP</el-radio-button>
            </el-radio-group>
          </el-form-item>
          <el-form-item label="用户名">
            <el-input v-model="form.username" placeholder="请输入用户名" />
          </el-form-item>
          <el-form-item label="密码">
            <el-input v-model="form.password" type="password" show-password placeholder="请输入密码" />
          </el-form-item>
          <el-button type="primary" native-type="submit" :loading="loading" class="submit-btn">
            登录
          </el-button>
        </el-form>
      </div>
    </div>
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
  background: rgba(255, 255, 255, 0.15);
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
  background: rgba(255, 255, 255, 0.9);
}

.brand-content h1 {
  margin: 0;
  font-size: 32px;
  font-weight: 800;
  letter-spacing: -0.03em;
}

.brand-content > p {
  margin: 12px 0 32px;
  font-size: 16px;
  color: rgba(255, 255, 255, 0.75);
}

.brand-features {
  list-style: none;
  padding: 0;
  margin: 0;
}

.brand-features li {
  padding: 10px 0;
  font-size: 14px;
  color: rgba(255, 255, 255, 0.85);
  border-bottom: 1px solid rgba(255, 255, 255, 0.1);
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
  background: #f8fafc;
}

.login-card {
  width: 100%;
  max-width: 360px;
}

.login-card h2 {
  margin: 0;
  font-size: 24px;
  font-weight: 700;
  color: #0f172a;
}

.subtitle {
  color: #64748b;
  margin: 8px 0 28px;
  font-size: 14px;
}

.auth-radio {
  width: 100%;
}

.auth-radio :deep(.el-radio-button) {
  flex: 1;
}

.auth-radio :deep(.el-radio-button__inner) {
  width: 100%;
}

.submit-btn {
  width: 100%;
  margin-top: 8px;
  height: 44px;
  font-size: 15px;
  font-weight: 600;
}

@media (max-width: 900px) {
  .login-brand {
    display: none;
  }
  .login-form-wrap {
    width: 100%;
  }
}
</style>
