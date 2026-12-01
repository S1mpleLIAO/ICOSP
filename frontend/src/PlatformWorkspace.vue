<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import SiliconStack from './SiliconStack.vue'
import { platforms, type PlatformId } from './platformCatalog'
import './platform-workspace.css'

const props = defineProps<{ platform: PlatformId }>()
const workspace = computed(() => platforms[props.platform])
const selection = ref(0)
const capability = computed(() => workspace.value.capabilities[selection.value] ?? workspace.value.capabilities[0])
watch(() => props.platform, () => { selection.value = 0 })
</script>

<template>
  <article class="platform-workspace" :class="'pw-' + platform">
    <header class="pw-hero">
      <div class="pw-heading">
        <h1>{{ workspace.name }}</h1>
        <p>{{ workspace.summary }}</p>
      </div>
      <div class="pw-art" aria-hidden="true">
        <SiliconStack v-if="platform === 'compute'"/>
        <div v-else-if="platform === 'aigc'" class="pw-canvas"><i/><i/><i><b/></i></div>
        <div v-else-if="platform === 'agents'" class="pw-network"><i/><i/><i/><i/></div>
        <div v-else class="pw-arm"><i class="pw-pedestal"/><i class="pw-link lower"/><i class="pw-link upper"/><i class="pw-tool"/></div>
      </div>
    </header>
    <section class="pw-guide" aria-label="平台功能导览">
      <div class="pw-index">
        <h2>功能导览</h2>
        <div class="pw-options">
          <button v-for="(step, i) in workspace.capabilities" :key="step.name" type="button"
            :aria-pressed="selection === i" aria-controls="platform-capability"
            @click="selection = i">{{ step.name }}<span aria-hidden="true">›</span></button>
        </div>
      </div>
      <div id="platform-capability" class="pw-detail" aria-live="polite" aria-atomic="true">
        <h3>{{ capability.name }}</h3>
        <p>{{ capability.description }}</p>
        <dl><div><dt>输入</dt><dd>{{ capability.input }}</dd></div>
            <div><dt>输出</dt><dd>{{ capability.output }}</dd></div></dl>
      </div>
    </section>
  </article>
</template>
