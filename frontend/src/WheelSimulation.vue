<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue'
import * as THREE from 'three'
import { OrbitControls } from 'three/addons/controls/OrbitControls.js'
import { ApiError, request, type Session } from './api'
import type { SceneObject, World } from './roboticsTypes'
import { disposeObjects, goalText, WorldScene, type SceneFrame, type TerrainBlock } from './robotWorldScene'

type Motion = 'forward' | 'backward' | 'left' | 'right' | 'brake' | 'wheel' | 'goal'
type Action = Motion | 'reset'
type Vector = [number, number, number]
interface State extends SceneFrame {
  pose: number[]; angles: number[]; speeds: number[]; speed: number; wheel_contacts: boolean[]
  yaw: number; travel: number; distance: number; target: [number, number]; time: number
  goal_status: 'idle' | 'running' | 'arrived' | 'timeout'
}
interface Geometry {
  dimensions: { length: number; width: number; height: number; wheel_radius: number }
  mounts: Vector[]; tire_width: number; wheels: string[]; blocks: TerrainBlock[]; objects?: SceneObject[]
}
interface Instance { id: string; name: string; version: number; engine: string; geometry: Geometry; state: State }
const props = defineProps<{ session: Session; bodyId: string; world: World }>()
const emit = defineEmits<{ ended: [message: string] }>()
const viewport = ref<HTMLDivElement>()
const instance = shallowRef<Instance>()
const state = shallowRef<State>()
const selected = ref(0)
const names = ['左前轮', '右前轮', '左后轮', '右后轮']
const motionLabel: Record<Action, string> = { forward:'前进', backward:'后退', left:'左转', right:'右转', brake:'制动', wheel:'单轮试转', goal:'直行一米', reset:'复位' }
const busy = ref('')
const error = ref('')
const prefix = '/robotics/wheels/sessions'
let generation = 0
let active: { id: string; token: string } | undefined
let unwatch: (() => void) | undefined
let nextAction: Action | undefined
let running = false
let renderer: THREE.WebGLRenderer | undefined
let controls: OrbitControls | undefined
let observer: ResizeObserver | undefined
const scene = new THREE.Scene()
const objects = new THREE.Group()
const terrain = new WorldScene()
const camera = new THREE.PerspectiveCamera(38, 1, .005, 150)
let robot: THREE.Group | undefined
let wheels: THREE.Group[] = []
const lastCenter = new THREE.Vector3()

function paint() { renderer?.render(scene, camera) }
function initView() {
  const host = viewport.value!
  renderer = new THREE.WebGLRenderer({ antialias: true })
  renderer.setPixelRatio(Math.min(2, window.devicePixelRatio || 1))
  renderer.domElement.setAttribute('aria-label', '四轮底盘三维仿真，可拖动旋转，滚轮缩放')
  host.prepend(renderer.domElement)
  camera.up.set(0, 0, 1)
  scene.background = new THREE.Color(0xeaf0f1)
  scene.add(objects, terrain.group, new THREE.HemisphereLight(0xffffff, 0x647c82, 2.2))
  const sun = new THREE.DirectionalLight(0xffffff, 2.2)
  sun.position.set(-3, -5, 8)
  scene.add(sun)
  controls = new OrbitControls(camera, renderer.domElement)
  controls.maxPolarAngle = Math.PI * .49
  controls.minDistance = .08
  controls.maxDistance = 55
  controls.addEventListener('change', paint)
  observer = new ResizeObserver(() => {
    const w = Math.max(1, host.clientWidth), h = Math.max(1, host.clientHeight)
    renderer?.setSize(w, h, false)
    camera.aspect = w / h
    camera.updateProjectionMatrix()
    paint()
  })
  observer.observe(host)
}
function clearModel() {
  terrain.clear()
  disposeObjects(objects)
  objects.clear()
  robot = undefined
  wheels = []
  paint()
}
function shape(parent: THREE.Group, geometry: THREE.BufferGeometry, color: number) {
  const mesh = new THREE.Mesh(geometry, new THREE.MeshStandardMaterial({color, roughness: .75}))
  parent.add(mesh)
  return mesh
}
function buildModel(item: Instance) {
  clearModel()
  const g = item.geometry, d = g.dimensions, s = item.state
  robot = new THREE.Group()
  objects.add(robot)
  shape(robot, new THREE.BoxGeometry(d.length, d.width, d.height), 0x2a8883)
  // A body-fixed mark distinguishes the front edge when the chassis rotates.
  const nose = shape(robot, new THREE.BoxGeometry(.07*d.length, .77*d.width, .025*d.height), 0xdef2e5)
  nose.position.set(.38*d.length, 0, .51*d.height)
  wheels = g.mounts.map((mount, i) => {
    const link = new THREE.Group()
    link.position.fromArray(mount)
    robot!.add(link)
    shape(link, new THREE.CylinderGeometry(d.wheel_radius, d.wheel_radius, g.tire_width, 32), 0x29343c)
    const side = i % 2 === 0 ? 1 : -1
    const hub = shape(link, new THREE.CylinderGeometry(.64*d.wheel_radius, .64*d.wheel_radius, .04*g.tire_width, 24), 0x8896a0)
    hub.position.y = side * .505*g.tire_width
    const spoke = shape(link, new THREE.BoxGeometry(.99*d.wheel_radius, .03*g.tire_width, .10*d.wheel_radius), 0xeed196)
    spoke.position.y = side * .54*g.tire_width
    return link
  })
  const grid = new THREE.GridHelper(80, 320, 0x829c9f, 0xc4d1d2)
  grid.rotation.x = Math.PI / 2
  grid.position.set(s.pose[0], s.pose[1], -.001)
  objects.add(grid)
  terrain.build(g.blocks, g.objects)
  const marker = shape(objects, new THREE.TorusGeometry(.055, .008, 8, 36), 0xc37729)
  marker.position.set(...s.target, .009)
  lastCenter.set(s.pose[0], s.pose[1], s.pose[2])
  controls!.target.copy(lastCenter)
  const scale = Math.max(.62, d.length, ...g.mounts.map(v => 2*Math.abs(v[1])), d.height)
  camera.position.copy(lastCenter).addScaledVector(new THREE.Vector3(1.4, -2.1, 1.35), scale)
  controls!.update()
  display(s)
}
function display(s: State) {
  state.value = s
  if (!robot || !controls) return
  terrain.display(s)
  const [x,y,z,w,qx,qy,qz] = s.pose
  robot.position.set(x,y,z)
  robot.quaternion.set(qx,qy,qz,w)
  for (let i=0; i<wheels.length; i++) wheels[i].rotation.y = s.angles[i]
  const delta = robot.position.clone().sub(lastCenter)
  controls.target.add(delta)
  camera.position.add(delta)
  lastCenter.copy(robot.position)
  controls.update()
  paint()
}
function fail(e: unknown) {
  error.value = e instanceof Error ? e.message : '无法加载物理视窗'
  if (e instanceof ApiError && e.status === 401) emit('ended', '登录已过期，请重新登录。')
}
function closeSession(session: { id: string; token: string }) {
  void request(prefix + '/' + session.id, 'DELETE', undefined, session.token).catch(() => {})
}
async function open() {
  const gen = ++generation
  if (active) closeSession(active)
  active = undefined
  instance.value = undefined
  state.value = undefined
  running = false
  nextAction = undefined
  error.value = ''
  busy.value = '正在载入底盘…'
  clearModel()
  const token = props.session.access_token
  try {
    const item = await request<Instance>(prefix, 'POST', { body_id: props.bodyId, world_id: props.world.id }, token)
    if (gen !== generation) { closeSession({ id: item.id, token }); return }
    active = { id: item.id, token }
    buildModel(item)
    instance.value = item
  } catch (e) { if (gen === generation) fail(e) }
  finally { if (gen === generation) busy.value = '' }
}
async function command(action: Action) {
  if (!active) return
  nextAction = action
  if (running) return
  running = true
  error.value = ''
  const gen = generation, session = active
  let mode: Action | undefined
  let count = 0
  const send = (operation: 'step' | 'reset', data?: unknown) =>
    request<State>(prefix+'/'+session.id+'/'+operation, 'POST', data, session.token)
  try {
    while (gen === generation && (nextAction || mode)) {
      if (nextAction) {
        mode = nextAction
        nextAction = undefined
        // Manual clicks run a short motion followed by active braking.
        count = mode === 'wheel' ? 10 : 6
        busy.value = motionLabel[mode]
        if (mode === 'reset' || mode === 'goal') {
          const initial = await send('reset')
          if (gen !== generation) break
          display(initial)
          if (mode === 'reset') { mode = undefined; continue }
        }
      }
      const started = performance.now()
      const result = await send('step', { mode, wheel: selected.value })
      if (gen !== generation) break
      display(result)
      count--
      if (mode === 'goal') {
        if (result.goal_status !== 'running') mode = undefined
      } else if (mode === 'brake') {
        if (result.speed < .015 || count <= 0) mode = undefined
      } else if (count <= 0) { mode = 'brake'; count = 10 }
      if (mode && !nextAction) await new Promise(resolve => window.setTimeout(resolve, Math.max(0,80-(performance.now()-started))))
    }
  } catch (e) { if (gen === generation) fail(e) }
  finally { if (gen === generation) { running = false; nextAction = undefined; busy.value = '' } }
}
onMounted(() => {
  try { initView() }
  catch { error.value = '无法创建 WebGL 2 三维视窗，请开启浏览器图形加速后重新加载。'; return }
  unwatch = watch(() => [props.bodyId, props.world.id, props.session.access_token], open, { immediate: true })
})
onBeforeUnmount(() => {
  generation++
  unwatch?.()
  if (active) closeSession(active)
  observer?.disconnect()
  controls?.dispose()
  clearModel()
  renderer?.dispose()
  renderer?.domElement.remove()
})
</script>

<template>
  <section class="rb-card wheel-sim">
    <header><div><h2>{{ instance ? instance.name + ' · v' + instance.version : '四轮底盘控制测试' }}</h2>
      <p>{{ world.name }}<template v-if="instance"> · {{ instance.engine }}</template></p></div>
      <span v-if="state">{{ state.time.toFixed(2) }} s</span></header>
    <div ref="viewport" class="wheel-viewport"></div>
    <div v-if="error" class="wheel-error" role="alert">{{ error }} <button v-if="renderer" type="button" @click="open">重新载入</button></div>
    <p v-if="busy" role="status">{{ busy }}</p>
    <template v-if="state && instance">
      <dl class="wheel-metrics"><div><dt>沿初始航向位移</dt><dd>{{ state.travel.toFixed(3) }} m</dd></div>
        <div><dt>航向角</dt><dd>{{ state.yaw.toFixed(1) }}°</dd></div>
        <div><dt>平移速度</dt><dd>{{ state.speed.toFixed(3) }} m/s</dd></div>
        <div><dt>距一米目标</dt><dd>{{ state.distance.toFixed(3) }} m</dd></div></dl>
      <div v-if="state.goals?.length" class="wheel-goals" aria-label="目标区状态">
        <span v-for="goal in state.goals" :key="goal.index">{{ goalText(goal, instance.geometry.objects) }}</span>
      </div>
      <div class="rb-buttons"><button v-for="key in (['forward','backward','left','right','brake'] as const)" :key="key" type="button" @click="command(key)">{{ motionLabel[key] }}</button>
        <button type="button" @click="command('reset')">复位</button>
        <button class="rb-primary" type="button" @click="command('goal')">从起点直行 1 m</button></div>
      <p v-if="state.goal_status === 'arrived'" role="status">已到达目标，误差 {{ (state.distance*100).toFixed(1) }} cm。</p>
      <p v-if="state.goal_status === 'timeout'" role="status">15 秒内未到达目标，请检查地形、起点和底盘参数。</p>
      <div class="wheel-axes"><label>检查轮轴 <select v-model.number="selected"><option v-for="(label,i) in names" :key="label" :value="i">{{ label }}</option></select></label>
        <button type="button" @click="command('wheel')">单轮试转</button>
        <span>{{ instance.geometry.wheels[selected] }} · 局部 Y 轴 · {{ (state.angles[selected]*180/Math.PI).toFixed(1) }}° · {{ state.speeds[selected].toFixed(2) }} rad/s · {{ state.wheel_contacts[selected] ? '接触中' : '无接触' }}</span></div>
    </template>
  </section>
</template>

<style scoped>
.wheel-sim { display:grid; gap:14px; overflow:hidden; }
.wheel-sim header,.wheel-axes { display:flex; align-items:center; justify-content:space-between; gap:12px; flex-wrap:wrap; }
.wheel-sim h2,.wheel-sim p,.wheel-metrics { margin:0; }
.wheel-sim header p,.wheel-axes span,.wheel-metrics dt { color:#53666a; font-size:.85rem; }
.wheel-viewport { height:clamp(270px,44vh,520px); min-width:0; border-radius:10px; overflow:hidden; background:#eaf0f1; }
.wheel-viewport :deep(canvas) { width:100%; height:100%; display:block; }
.wheel-metrics { display:grid; grid-template-columns:repeat(auto-fit,minmax(125px,1fr)); gap:12px; }
.wheel-metrics dd { margin:4px 0 0; font-variant-numeric:tabular-nums; }
.wheel-goals { display:flex; flex-wrap:wrap; gap:6px 18px; font-size:.85rem; color:#384e58; }
.wheel-axes { justify-content:flex-start; border-top:1px solid #d8e1e1; padding-top:12px; }
.wheel-error { color:#9e3a29; }
</style>
