<script setup lang="ts">
/** 密钥输入框：明文查看切换（明文按需从后端拉取，由父级控制）。 */
defineProps<{ value: string; placeholder?: string; revealed?: boolean }>()
const emit = defineEmits<{ (e: 'update:value', v: string): void; (e: 'toggle'): void }>()
</script>

<template>
  <n-input-group>
    <n-input
      :value="value"
      :type="revealed ? 'text' : 'password'"
      :placeholder="placeholder"
      @update:value="(v: string) => emit('update:value', v)"
    />
    <n-button @click="emit('toggle')">{{ revealed ? '隐藏' : '查看' }}</n-button>
  </n-input-group>
</template>
