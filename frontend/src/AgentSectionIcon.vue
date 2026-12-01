<script setup lang="ts">
defineProps<{ name: 'agent' | 'workflow' | 'knowledge' | 'integration' }>()
</script>
<template>
  <svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round">
    <g v-if="name === 'agent'"><rect x="3.5" y="7" width="17" height="13.5" rx="4"/><path d="M12 7V3.5M10.5 3.5h3M8 12h.1M16 12h.1M9 16h6"/></g>
    <g v-else-if="name === 'workflow'"><rect x="2.5" y="9" width="6" height="6" rx="1.4"/><rect x="15" y="3" width="6" height="6" rx="1.4"/><rect x="15" y="15" width="6" height="6" rx="1.4"/><path d="M8.5 12H12m3-6h-1.5A1.5 1.5 0 0 0 12 7.5v9a1.5 1.5 0 0 0 1.5 1.5H15"/></g>
    <g v-else-if="name === 'knowledge'"><path d="M3 4.5h5.5c1.6 0 2.8.5 3.5 1.5.7-1 1.9-1.5 3.5-1.5H21v14h-5.5c-1.5 0-2.7.5-3.5 1.5-.8-1-2-1.5-3.5-1.5H3zM12 6v14"/></g>
    <g v-else><path d="M8.5 3v5m7-5v5M5.5 8h13v3a6.5 6.5 0 0 1-13 0zM12 17.5V21"/></g>
  </svg>
</template>
