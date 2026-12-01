<script setup lang="ts">
import { ref } from 'vue'
withDefaults(defineProps<{
  name: string; label: string; modelValue: string; type?: string; placeholder?: string; autocomplete?: string
  required?: boolean; maxlength?: number; hint?: string; error?: string; disabled?: boolean
}>(), { type: 'text' })
defineEmits<{ 'update:modelValue': [value: string] }>()
const visible = ref(false)
</script>

<template>
  <div class="field">
    <label :for="name">{{ label }}</label>
    <div class="input-wrap" :class="{ invalid: error }">
      <input :id="name" :name="name" :type="type === 'password' && visible ? 'text' : type" :value="modelValue"
        :placeholder="placeholder" :required="required" :maxlength="maxlength" :disabled="disabled" :autocomplete="autocomplete"
        :spellcheck="false" :aria-invalid="!!error" :aria-describedby="error || hint ? name + '-help' : undefined"
        @input="$emit('update:modelValue', ($event.target as HTMLInputElement).value)">
      <button v-if="type === 'password'" type="button" class="show-password"
        :aria-label="(visible ? '隐藏' : '显示') + label" :aria-pressed="visible" @click="visible = !visible">
        {{ visible ? '隐藏' : '显示' }}
      </button>
    </div>
    <small v-if="error || hint" :id="name + '-help'" :class="{ 'field-error': error }">{{ error || hint }}</small>
  </div>
</template>
