<script setup lang="ts">
import { computed } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { darkTheme, dateZhCN, zhCN } from 'naive-ui'
import ApiErrorBridge from './components/ApiErrorBridge.vue'

const route = useRoute()
const router = useRouter()

const activeMenu = computed(() => {
  if (route.name === 'home') return 'home'
  if (route.name === 'trending') return 'trending'
  if (route.name === 'articles') return 'articles'
  if (route.name === 'ai-media') return 'ai-media'
  if (route.name === 'images') return 'images'
  if (route.name === 'style') return 'style'
  if (route.name === 'settings') return 'settings'
  return 'dashboard'
})

const menuOptions = [
  { label: '首页', key: 'home' },
  { label: '任务台', key: 'dashboard' },
  { label: '文章列表', key: 'articles' },
  { label: 'AI 媒体', key: 'ai-media' },
  { label: '图片库', key: 'images' },
  { label: '热点搜集', key: 'trending' },
  { label: '风格工场', key: 'style' },
  { label: '设置', key: 'settings' },
]

function onMenuClick(key: string) {
  router.push({ name: key })
}

const themeOverrides = {
  common: {
    primaryColor: '#6366f1',
    primaryColorHover: '#818cf8',
    primaryColorPressed: '#4f46e5',
    borderRadius: '8px',
  },
}
</script>

<template>
  <n-config-provider :theme="darkTheme" :theme-overrides="themeOverrides" :locale="zhCN" :date-locale="dateZhCN">
    <n-notification-provider placement="top-right">
      <n-message-provider>
        <n-dialog-provider>
          <api-error-bridge />
          <n-layout style="height: 100vh">
            <n-layout-header bordered style="height: 56px; display: flex; align-items: center; padding: 0 24px; gap: 24px">
              <div class="brand" @click="router.push({ name: 'home' })">
                <span style="font-size: 20px">📝</span>
                <span style="font-size: 16px; font-weight: 700; letter-spacing: 1px">InkFlow · AI 自媒体工场</span>
              </div>
              <n-menu mode="horizontal" :value="activeMenu" :options="menuOptions" :on-update:value="onMenuClick" style="flex: 1" />
            </n-layout-header>
            <n-layout-content content-style="padding: 24px; min-height: calc(100vh - 56px);">
              <router-view />
            </n-layout-content>
          </n-layout>
        </n-dialog-provider>
      </n-message-provider>
    </n-notification-provider>
  </n-config-provider>
</template>

<style scoped>
.brand {
  display: flex;
  align-items: center;
  gap: 10px;
  cursor: pointer;
  user-select: none;
}
.brand:hover {
  opacity: 0.85;
}
</style>
