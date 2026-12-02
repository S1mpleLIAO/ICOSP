<script setup lang="ts">
import type { Asset } from './roboticsTypes'
defineProps<{ asset: Asset }>()
</script>
<template>
  <dl class="rb-data">
    <div><dt>文件格式</dt><dd>{{ asset.format.toUpperCase() }}</dd></div>
    <template v-if="asset.kind === 'motion'">
      <div><dt>关节数</dt><dd>{{ asset.details.joints ?? '—' }}</dd></div>
      <div><dt>帧数</dt><dd>{{ asset.details.frames ?? '—' }}</dd></div>
      <div><dt>采样率</dt><dd>{{ asset.details.fps ?? '—' }} Hz</dd></div>
      <div><dt>时长</dt><dd>{{ asset.details.duration != null ? asset.details.duration.toFixed(2) + ' 秒' : '—' }}</dd></div>
    </template>
    <template v-else>
      <div><dt>执行兼容性</dt><dd>{{ asset.details.compatible ? '兼容 E1 执行器' : '仅可查看' }}</dd></div>
      <div v-for="field in (['inputs', 'outputs'] as const)" :key="field"><dt>{{ field === 'inputs' ? '输入张量' : '输出张量' }}</dt>
        <dd><template v-if="asset.details[field]?.length"><code v-for="port in asset.details[field]" :key="port.name">{{ port.name }} [{{ port.shape.map(n => n ?? '?').join(' × ') }}]</code></template><template v-else>—</template></dd>
      </div>
    </template>
  </dl>
  <p v-if="asset.details.compatibility" class="rb-note">{{ asset.details.compatibility }}</p>
</template>
