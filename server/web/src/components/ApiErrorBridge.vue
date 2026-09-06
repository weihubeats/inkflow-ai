<script setup lang="ts">
/** 渲染在全局 Provider 之内，把 API 层的错误回调接到 NNotification。 */
import { onMounted } from 'vue'
import { useNotification } from 'naive-ui'
import { onApiError } from '../api/client'

const notification = useNotification()

onMounted(() => {
  onApiError((err) => {
    notification.error({ title: '请求失败', content: err.message, duration: 4000 })
  })
})
</script>

<template></template>
