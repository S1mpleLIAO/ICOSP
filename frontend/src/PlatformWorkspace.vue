<script setup lang="ts">
import { computed } from 'vue'
import SiliconStack from './SiliconStack.vue'
import { platforms, type PlatformId } from './platformCatalog'
import './platform-workspace.css'

const props = withDefaults(defineProps<{ platform: PlatformId; section?: number }>(), { section: 1 })
const workspace = computed(() => platforms[props.platform])
const capability = computed(() => workspace.value.capabilities[props.section - 1] ?? workspace.value.capabilities[0])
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
    <section class="pw-detail" aria-labelledby="platform-capability" aria-live="polite" aria-atomic="true">
      <h2 id="platform-capability">{{ capability.name }}</h2>
      <p>{{ capability.description }}</p>
      <dl><div><dt>输入</dt><dd>{{ capability.input }}</dd></div>
          <div><dt>输出</dt><dd>{{ capability.output }}</dd></div></dl>
    </section>
  </article>
</template>
