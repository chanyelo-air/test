import { createApp } from 'vue'
import { createPinia } from 'pinia'
import ElementPlus from 'element-plus'
import 'element-plus/dist/index.css'
import './styles/fonts.css'
import './styles/global.css'
import './styles/ambient-bg.css'
import './styles/workbench.css'
import './composables/useTheme'
import * as ElementPlusIconsVue from '@element-plus/icons-vue'
import App from './App.vue'
import router from './router'
import { useBrandingStore } from './stores/branding'
import { useEnvDefinitionsStore } from './stores/envDefinitions'
import { registerUnauthorizedHandler } from './utils/authSession'
import { blockGoogleFonts } from './utils/blockGoogleFonts'
import { useAuthStore } from './stores/auth'

function bootstrap() {
  blockGoogleFonts()

  const app = createApp(App)
  const pinia = createPinia()

  for (const [key, component] of Object.entries(ElementPlusIconsVue)) {
    app.component(key, component)
  }

  app.config.errorHandler = (err, _instance, info) => {
    console.error('[Vue Error]', info, err)
  }

  app.use(pinia)
  app.use(router)
  registerUnauthorizedHandler(async () => {
    const auth = useAuthStore()
    await auth.logout()
    if (!router.currentRoute.value.path.startsWith('/login')) {
      await router.push('/login')
    }
  })
  app.use(ElementPlus)
  app.mount('#app')
  void useBrandingStore().load()
  void useEnvDefinitionsStore().load()
}

try {
  bootstrap()
} catch (err) {
  console.error('[bootstrap]', err)
}
