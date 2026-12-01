<script setup lang="ts">
import WorkspaceNavIcon from './WorkspaceNavIcon.vue'
import { menuActive, type WorkspaceGroup } from './workspaceMenu'

defineProps<{ groups: WorkspaceGroup[]; activePath: string }>()
defineEmits<{ follow: [event: MouseEvent, path: string] }>()
</script>
<template>
  <div class="wg-groups">
    <section v-for="group in groups" :key="group.name" class="wg-group">
      <h3 v-if="group.name">{{ group.name }}</h3>
      <a v-for="item in group.items" :key="item.path" class="wg-entry" :href="'/' + item.path"
        :aria-current="menuActive(activePath, item.path) ? 'page' : undefined" @click="$emit('follow',$event,item.path)">
        <WorkspaceNavIcon :name="item.icon" :path="item.path"/><span>{{ item.name }}</span>
      </a>
    </section>
  </div>
</template>
