<script setup lang="ts">
import { computed } from 'vue'

const props = defineProps<{ name?: string; path?: string }>()
const strokes: Record<string,string> = {
  compute: 'M4 4h16v7H4zM4 14h16v6H4zM7 7.5h.1M7 17h.1M15 7.5h2M15 17h2',
  agents: 'M12 3v4M7 7h10a3 3 0 0 1 3 3v7a3 3 0 0 1-3 3H7a3 3 0 0 1-3-3v-7a3 3 0 0 1 3-3Zm1 5h.1m7.9 0h.1M9 16h6',
  aigc: 'm13 3 2 5 5 2-5 2-2 5-2-5-5-2 5-2 2-5ZM5 14l1 2 2 1-2 1-1 2-1-2-2-1 2-1 1-2Z',
  robotics: 'M4 21h14M7 21l2-7-3-5a2 2 0 1 1 3-2l6 3 2-3m-1-1 2-2 3 2-1 3M9 10l4 4-1 7',
  grid: 'M4 4h6v6H4zM14 4h6v6h-6zM4 14h6v6H4zM14 14h6v6h-6z',
  cube: 'm12 3 8 4.5v9L12 21l-8-4.5v-9L12 3Zm-8 4.5 8 4.5 8-4.5M12 12v9',
  queue: 'M7 5H5v15h14V5h-2M9 3h6v4H9zM8.5 11h7m-7 4h7',
  flow: 'M3 9h6v6H3zM15 3h6v5h-6zM15 16h6v5h-6zM9 12h3V5.5h3m-3 6.5v6.5h3',
  book: 'M3 5c4-1 6 0 9 1.5C15 5 17 4 21 5v14c-4-1-6 0-9 1.5C9 19 7 18 3 19V5Zm9 1.5v14',
  plug: 'M8 3v5m8-5v5M5 8h14v3a7 7 0 0 1-14 0V8Zm7 10v3',
  clock: 'M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0ZM12 7v5l4 2',
  user: 'M16 8a4 4 0 1 1-8 0 4 4 0 0 1 8 0ZM4 21v-2c0-7.5 16-7.5 16 0v2',
  users: 'M15 8a3.6 3.6 0 1 1-7.2 0 3.6 3.6 0 0 1 7.2 0ZM4 20v-1a7.2 5.5 0 0 1 14.4 0v1M17 5a3 3 0 0 1 0 6m1 4a4 4 0 0 1 3 4',
  shield: 'M12 3 4 6v6c0 4.5 4 7.5 8 9 4-1.5 8-4.5 8-9V6l-8-3Zm-3 9 2 2 4-4',
  file: 'M6 3h8l4 4v14H6V3Zm8 0v5h4M9 13h6m-6 4h5',
  menu: 'M3 6h18M3 12h18M3 18h18',
  power: 'M12 3v9m-5.5-7A8.5 8.5 0 1 0 17.5 5',
}
const routeIcons: Record<string,string> = {
  'platforms/compute': 'grid', 'platforms/compute/containers/new': 'cube', 'platforms/compute/slurm/new': 'queue',
  'platforms/compute/jobs': 'queue', 'platforms/agents': 'agents', 'platforms/agents/workflows': 'flow',
  'platforms/agents/knowledge': 'book', 'platforms/agents/gateway': 'plug', 'platforms/agents/history': 'clock',
  'profile':'user', 'my/groups':'users', 'forgot-password':'shield', 'admin/users':'user', 'admin/groups':'users',
}
const d = computed(() => strokes[props.name || ''] || strokes[routeIcons[props.path || '']] || strokes.file)
</script>
<template>
  <svg class="wg-icon" aria-hidden="true" focusable="false" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round"><path :d="d"/></svg>
</template>
