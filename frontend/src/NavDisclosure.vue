<script setup lang="ts">
import { nextTick, ref } from 'vue'
const props = defineProps<{ id: string; label: string; open: boolean; disabled?: boolean }>()
const emit = defineEmits<{ toggle: [open: boolean] }>()
const trigger = ref<HTMLButtonElement>()
const root = ref<HTMLElement>()
const panel = ref<HTMLElement>()
const entries = () => Array.from(panel.value?.querySelectorAll<HTMLElement>('a[href],button:not([disabled])') || [])
function openAt(last = false) {
  emit('toggle',true)
  nextTick(() => { const items=entries(); items[last ? items.length-1 : 0]?.focus() })
}
function keys(event: KeyboardEvent) {
  if (event.key === 'Escape' && props.open) {
    event.preventDefault()
    emit('toggle',false)
    trigger.value?.focus()
    return
  }
  if (event.target === trigger.value) {
    if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault()
      openAt(event.key === 'ArrowUp')
    }
    return
  }
  const items = entries()
  const index = items.indexOf(event.target as HTMLElement)
  if (index < 0) return
  const target = ({ ArrowDown:(index+1)%items.length, ArrowUp:(index+items.length-1)%items.length, Home:0, End:items.length-1 } as Record<string,number>)[event.key]
  if (target !== undefined) { event.preventDefault(); items[target]?.focus() }
}
function blur(event: FocusEvent) {
  if (event.relatedTarget && !root.value?.contains(event.relatedTarget as Node)) emit('toggle',false)
}
</script>
<template>
  <div ref="root" class="nav-disclosure" @keydown="keys" @focusout="blur">
    <button ref="trigger" :id="id+'-button'" type="button" class="menu-trigger" :aria-label="label"
      :aria-expanded="open" :aria-controls="open ? id : undefined" :disabled="disabled" @click="$emit('toggle', !open)">
      <slot name="trigger"/><i class="menu-chevron" aria-hidden="true"></i>
    </button>
    <div v-if="open" ref="panel" :id="id" class="nav-popover glass" :aria-labelledby="id+'-button'"><slot/></div>
  </div>
</template>
