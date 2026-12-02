<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import type { RoboticsPage } from './roboticsTypes'
const props = defineProps<{ page: 'training' | 'planning' }>()
const emit = defineEmits<{ navigate: [page: RoboticsPage] }>()
interface Recipe {
  name: string
  description: string
  inputs: string
  outputs: string
  steps: { name: string; description: string }[]
}
const examples: Record<typeof props.page, Recipe[]> = {
  training: [
    { name: '参考动作模仿', description: '以 E1 的参考舞蹈为目标，建立策略训练和验收方案。', inputs: 'E1 模型、dance1 动作、地面接触观测', outputs: '关节目标策略、误差曲线、独立验证片段', steps: [
      { name: '对齐参考数据', description: '检查关节顺序、采样频率与根节点朝向，在工作台逐帧查看动作。' },
      { name: '定义奖励', description: '分别记录关节角误差、根节点姿态误差、足部滑移与失稳事件。' },
      { name: '设计验证', description: '将评估片段和初始姿态与训练集分开，比较同一片段上的跟踪误差。' }] },
    { name: '平衡策略微调', description: '基于已有平衡策略，针对起始姿态和外部扰动设计微调方案。', inputs: '已有策略检查点、身体姿态、角速度、足部接触', outputs: '微调后的策略、跌倒率与恢复时间', steps: [
      { name: '固定基准', description: '保留原始策略检查点，在相同场景下记录其站立时长和跌倒率。' },
      { name: '调整训练分布', description: '从基准检查点继续训练，逐步增加起始姿态和扰动幅度，保留独立评估组合。' },
      { name: '检查恢复', description: '依据站立时长、姿态恢复时间及控制能耗评估策略。' }] },
  ],
  planning: [
    { name: '舞蹈动作序列', description: '将舞蹈演示拆分成可独立检查的状态和动作。', inputs: '世界初始条件、E1 本体、参考动作', outputs: '准备、执行、结束三个阶段的动作计划', steps: [
      { name: '准备姿态', description: '检查起点周围的净空和机器人朝向，确认动作第一帧。' },
      { name: '执行动作', description: '按动作时间轴推进，核对双脚接触及各关节输出。' },
      { name: '结束检查', description: '检查末帧姿态，并保存实验配置用于复查。' }] },
    { name: '障碍场地通行', description: '依据起点、目标点和障碍物建立通行计划示例。', inputs: '场地布局、机器人尺寸、目标位置', outputs: '候选途经点、终止与重新规划条件', steps: [
      { name: '读取环境', description: '区分可通行地面和障碍物，并指定起始朝向。' },
      { name: '生成途经点', description: '为身体两侧预留空间，将目标路径拆成一组局部目标。' },
      { name: '验证终止条件', description: '为抵达、受阻和偏离路径分别定义判定条件。' }] },
  ],
}
const index = ref(0)
const recipe = computed(() => examples[props.page][index.value])
watch(() => props.page, () => { index.value = 0 })
</script>
<template>
  <div class="rb-split">
    <section class="rb-card"><h2>{{ page === 'training' ? '训练方案示例' : '任务方案示例' }}</h2><p>选择方案以查看输入、步骤和预期产出。</p>
      <div class="rb-list"><button v-for="(item,i) in examples[page]" :key="item.name" class="rb-list-item" :aria-pressed="index === i" @click="index=i"><strong>{{ item.name }}</strong><small>{{ item.description }}</small></button></div></section>
    <section class="rb-card"><span class="rb-tag">设计示例</span><h2>{{ recipe.name }}</h2><p>{{ recipe.description }}</p>
      <dl class="rb-data"><div><dt>输入</dt><dd>{{ recipe.inputs }}</dd></div><div><dt>预期产出</dt><dd>{{ recipe.outputs }}</dd></div></dl>
      <ol class="rb-steps"><li v-for="step in recipe.steps" :key="step.name"><strong>{{ step.name }}</strong><p>{{ step.description }}</p></li></ol>
      <p class="rb-note">{{ page === 'training' ? '当前页面提供训练方案参考。已有策略可导入资产库检查执行兼容性。' : '当前页面提供规划方案参考。可在世界实例中设置起始位置和地形。' }}</p>
      <button @click="emit('navigate',page === 'training' ? 'assets' : 'worlds')">{{ page === 'training' ? '查看动作与策略资产' : '查看世界实例' }}</button>
    </section>
  </div>
</template>
