<script setup lang="ts">
import { computed, nextTick, ref } from 'vue'
import { nodeMeta, readValue, showValue, upstreamNodes, type Catalog, type FlowNode, type Graph, type Issue } from './workflowGraph'
const props = defineProps<{ node:FlowNode; graph:Graph; catalog?:Catalog; issues:Issue[]; disabled:boolean }>()
const emit = defineEmits<{ change:[value:FlowNode]; remove:[] }>()
const form = ref<HTMLElement>()
const focused = ref('')
const upstream = computed(()=>upstreamNodes(props.graph,props.node.id))
const tool = computed(()=>props.catalog?.tools.find(t=>t.id===props.node.config.tool_id))
const args = computed(()=>(props.node.config.arguments ?? {}) as Record<string,unknown>)
const text = (field:string)=>showValue(props.node.config[field])
const value = (e:Event)=>(e.target as HTMLInputElement).value
function set(field:string, v:unknown){
  const config={...props.node.config}
  if(v===undefined)delete config[field]
  else config[field]=v
  emit('change',{...props.node,config})
}
function setTool(id:string){ emit('change',{...props.node,config:{...props.node.config,tool_id:id,arguments:{}}}) }
function setArg(key:string,raw:string){
  const values={...args.value}
  if(raw==='')delete values[key]
  else values[key]=tool.value?.parameters.properties?.[key]?.type==='string'?raw:readValue(raw)
  set('arguments',values)
}
function setOperand(key:string, raw:string){set(key, raw==='' && key==='default' ? undefined : readValue(raw))}
function focusField(field:string){
  void nextTick(()=>{
    const controls=Array.from(form.value?.querySelectorAll<HTMLElement>('[data-field]')??[])
    const input=controls.find(el=>el.dataset.field===field)||controls.find(el=>el.dataset.field===field.split('.')[0])||controls[0]
    input?.focus({preventScroll:true});input?.scrollIntoView({block:'nearest'})
  })
}
function insertRef(id:string){
  const token='{{'+id+'}}'
  const fallback: Partial<Record<FlowNode['type'],string>>={output:'value',template:'template',knowledge:'query',llm:'prompt',condition:'left'}
  const field=focused.value || fallback[props.node.type]
  if(!field)return
  if(field.startsWith('arguments.')){const key=field.slice(10);setArg(key,showValue(args.value[key])+token)}
  else set(field,text(field)+token)
  focusField(field)
}
defineExpose({focusField})
</script>
<template>
  <section ref="form" class="wf-panel wf-node-form">
    <header class="panel-header"><div><small>{{ nodeMeta(node.type).label }}节点</small><h2>节点配置</h2></div>
      <button type="button" class="text-button wf-remove" :disabled="disabled" @click="emit('remove')">删除节点</button></header>
    <p v-for="issue in issues" :key="issue.field+issue.message" class="wf-error">{{ issue.message }}</p>
    <fieldset :disabled="disabled" class="wf-fields">
      <label>节点名称<input data-field="label" :value="node.label" maxlength="100" @input="emit('change',{...node,label:value($event)})"></label>
      <small class="wf-muted">标识 <code>{{ node.id }}</code></small>
      <template v-if="node.type==='input'">
        <label>输入变量名<input data-field="key" :value="text('key')" @input="set('key',value($event))"></label>
        <label class="wf-check"><input type="checkbox" data-field="required" :checked="node.config.required!==false" @change="set('required',($event.target as HTMLInputElement).checked)"> 必填</label>
        <label>默认值（选填）<input data-field="default" :value="text('default')" placeholder="文本或 JSON" @input="setOperand('default',value($event))"></label>
      </template>
      <label v-else-if="node.type==='template'">模板内容<textarea rows="5" data-field="template" :value="text('template')" @focus="focused='template'" @input="set('template',value($event))" placeholder="输入文本，或插入上游变量"></textarea></label>
      <template v-else-if="node.type==='tool'">
        <label>可用工具<select data-field="tool_id" :value="text('tool_id')" :disabled="!catalog || disabled" @change="setTool(value($event))">
          <option value="">选择工具</option><option v-if="text('tool_id') && !tool" :value="text('tool_id')" disabled>原工具不可用</option>
          <option v-for="t in catalog?.tools" :key="t.id" :value="t.id">{{ t.group }} · {{ t.name }}</option>
        </select></label>
        <small v-if="tool">{{ tool.description }}</small>
        <label v-for="(param,key) in tool?.parameters.properties" :key="key">{{ key }}{{ tool?.parameters.required?.includes(String(key))?'（必填）':'' }}
          <input :data-field="'arguments.'+key" :value="showValue(args[key])" :placeholder="param.type || '值或上游变量'"
            @focus="focused='arguments.'+key" @input="setArg(String(key), value($event))"><small v-if="param.description">{{ param.description }}</small>
        </label>
        <small v-if="tool && !Object.keys(tool.parameters.properties??{}).length">此工具无需填写参数。</small>
      </template>
      <template v-else-if="node.type==='llm'">
        <label>大语言模型<select data-field="model_id" :value="text('model_id')" :disabled="!catalog || disabled" @change="set('model_id',value($event))">
          <option value="">选择模型</option><option v-if="text('model_id') && !catalog?.models.some(m=>m.id===text('model_id'))" :value="text('model_id')" disabled>原模型不可用</option>
          <option v-for="m in catalog?.models" :key="m.id" :value="m.id">{{ m.name }}</option>
        </select></label>
        <label>提示词<textarea rows="5" data-field="prompt" :value="text('prompt')" @focus="focused='prompt'" @input="set('prompt',value($event))"></textarea></label>
      </template>
      <template v-else-if="node.type==='knowledge'">
        <label>知识库<select data-field="base_id" :value="text('base_id')" :disabled="!catalog || disabled" @change="set('base_id',value($event))">
          <option value="">选择知识库</option><option v-if="text('base_id') && !catalog?.knowledge_bases.some(k=>k.id===text('base_id'))" :value="text('base_id')" disabled>原知识库不可用</option>
          <option v-for="k in catalog?.knowledge_bases" :key="k.id" :value="k.id">{{ k.name }}</option>
        </select></label>
        <label>检索问题<textarea rows="3" data-field="query" :value="text('query')" @focus="focused='query'" @input="set('query',value($event))"></textarea></label>
      </template>
      <template v-else-if="node.type==='condition'">
        <label>比较值<input data-field="left" :value="text('left')" @focus="focused='left'" @input="setOperand('left',value($event))"></label>
        <label>判断条件<select data-field="operator" :value="text('operator')" @change="set('operator',value($event))">
          <option value="equals">等于</option><option value="contains">包含</option><option value="truthy">值为真</option>
        </select></label>
        <label v-if="node.config.operator!=='truthy'">目标值<input data-field="right" :value="text('right')" @focus="focused='right'" @input="setOperand('right',value($event))"></label>
      </template>
      <label v-else-if="node.type==='output'">输出值<textarea rows="3" data-field="value" :value="text('value')" placeholder="填写值或插入上游变量" @focus="focused='value'" @input="setOperand('value',value($event))"></textarea></label>
      <p v-else class="wf-error">当前版本无法配置此类型的节点，可删除后重新添加。</p>
      <div v-if="upstream.length" class="ref-picker"><small>插入上游变量{{ node.type==='tool' ? '（先选择参数栏）' : '' }}</small>
        <button v-for="n in upstream" :key="n.id" type="button" :disabled="node.type==='tool' && !focused.startsWith('arguments.')" @click="insertRef(n.id)">{{ n.label }} · {{ n.id }}</button>
      </div>
    </fieldset>
  </section>
</template>
