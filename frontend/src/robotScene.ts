import { sceneNames, type SceneKind, type SceneObject, type WorldDraft } from './roboticsTypes'

export const sceneGroups: { name: string; kinds: SceneKind[] }[] = [
  { name: '场地结构', kinds: ['wall', 'post', 'gate'] },
  { name: '地形', kinds: ['ramp', 'step', 'stairs'] },
  { name: '交互物体与标记', kinds: ['box', 'ball', 'goal'] },
]

const defaults = {
  wall: { length: 2, width: .15, height: 1 },
  post: { radius: .15, height: 1 },
  gate: { length: 2, width: .25, height: 1.8, opening: 1.4 },
  ramp: { length: 1.5, width: 1, slope: 15 },
  step: { length: .6, width: 1, height: .15 },
  stairs: { width: 1, steps: 4, rise: .12, tread: .3 },
  box: { length: .5, width: .5, height: .5, movable: false, mass: 2, friction: .8 },
  ball: { radius: .2, mass: 1, friction: .8 },
  goal: { length: 1, width: 1 },
} satisfies Record<SceneKind, Partial<SceneObject>>

export function makeObject(kind: SceneKind, values: Partial<Omit<SceneObject,'kind'>> = {}): SceneObject {
  return { kind, x: 0, y: 0, yaw: 0, ...defaults[kind], ...values }
}

export function objectsIn(world?: Pick<WorldDraft, 'objects' | 'boxes'>): SceneObject[] {
  return [
    ...(world?.boxes || []).map(b => makeObject('box', b)),
    ...(world?.objects || []).map(o => makeObject(o.kind, o)),
  ]
}

export function warehouseDraft(): WorldDraft {
  return {
    name: '仓库通行测试场', environment: 'custom', position: [-2.4, 0, 0], yaw: 0,
    objects: [
      makeObject('wall', { x: 0, y: 1.65, length: 7 }),
      makeObject('wall', { x: 0, y: -1.65, length: 7 }),
      makeObject('gate', { x: -.6, yaw: 90, length: 3.15, opening: 1.8 }),
      makeObject('ramp', { x: 1.25, y: 1.02, width: .9, slope: 10 }),
      makeObject('box', { x: .95, length: .46, width: .46, height: .38, movable: true, mass: .35, friction: .45 }),
      makeObject('goal', { x: 2.65, length: 1.2, width: 1.1 }),
    ],
  }
}

export function footprint(o: SceneObject): [number, number] {
  if (o.kind === 'post' || o.kind === 'ball') return [2 * (o.radius || 0), 2 * (o.radius || 0)]
  const length = o.kind === 'stairs' ? (o.steps || 0) * (o.tread || 0) : (o.length || 0)
  return [length, o.width || 0]
}

export function objectName(o: SceneObject) {
  return o.kind === 'box' ? (o.movable ? '可推动箱体' : '固定箱体') : sceneNames[o.kind]
}

type NumberKey = Exclude<keyof SceneObject, 'kind' | 'movable'>
export const numericFields = {
  x: { label: '中心 X（米）', min: -25, max: 25 },
  y: { label: '中心 Y（米）', min: -25, max: 25 },
  yaw: { label: '旋转角（度）', min: -360, max: 360 },
  length: { label: '长度（米）', min: .05, max: 10 },
  width: { label: '宽度（米）', min: .05, max: 10 },
  height: { label: '高度（米）', min: .05, max: 5 },
  radius: { label: '半径（米）', min: .05, max: 2 },
  opening: { label: '门洞净宽（米）', min: .05, max: 9.9 },
  slope: { label: '坡度角（度）', min: 1, max: 45 },
  steps: { label: '级数', min: 2, max: 12 },
  rise: { label: '每级高度（米）', min: .025, max: .5 },
  tread: { label: '踏面深度（米）', min: .1, max: 1 },
  mass: { label: '质量（千克）', min: .05, max: 100 },
  friction: { label: '摩擦系数', min: .05, max: 2 },
} satisfies Record<NumberKey, {label: string; min: number; max: number}>

export function fieldLabel(o: SceneObject, key: NumberKey) {
  if (o.kind === 'gate' && key === 'height') return '门洞净高（米）'
  return numericFields[key].label
}

export function fieldsFor(o: SceneObject): NumberKey[] {
  return (Object.keys(numericFields) as NumberKey[]).filter(key =>
    key === 'x' || key === 'y' || key === 'yaw' || (key in defaults[o.kind] && (key !== 'mass' || o.kind !== 'box' || o.movable)))
}

export function objectError(o: SceneObject) {
  for (const key of fieldsFor(o)) {
    const field = numericFields[key]
    const n = o[key]
    if (typeof n !== 'number' || !Number.isFinite(n) || n < field.min || n > field.max)
      return field.label + '应在 ' + field.min + ' 至 ' + field.max + ' 之间。'
  }
  if (o.kind === 'stairs' && !Number.isInteger(o.steps)) return '楼梯级数须为整数。'
  if (o.kind === 'gate' && o.opening! > o.length! - .1 + 1e-9) return '门洞总长须比净宽至少大 0.1 米，以容纳两侧立柱。'
  return ''
}

export function objectSummary(o: SceneObject) {
  const shape = fieldsFor(o).filter(key => !['x','y','yaw'].includes(key)).map(key =>
    fieldLabel(o, key).replace('（米）', '').replace('（千克）', '').replace('（度）', '') + ' ' + o[key] +
      (key === 'friction' || key === 'steps' ? '' : key === 'mass' ? ' kg' : key === 'slope' ? '°' : ' m'))
  return ['中心 (' + o.x + ', ' + o.y + ') m', '旋转 ' + o.yaw + '°', ...shape].join('，')
}
