import engineeringSample from './robotics-examples/wheeled.csv?raw'
import bipedDrawing from './robotics-examples/biped.png'
import quadrupedDrawing from './robotics-examples/quadruped.png'
import wheeledDrawing from './robotics-examples/wheeled.png'

export type ExampleType = 'biped' | 'wheeled' | 'quadruped'
export type RobotType = ExampleType | 'other'
export const robotTypeNames: Record<RobotType, string> = {
  other: '其他机器人', biped: '双足机器人', wheeled: '轮式机器人', quadruped: '四足机器人',
}
export interface DraftJoint { name: string; parent: string; axis: string; lower: number | null; upper: number | null }
export const dimensions = [
  ['length', '底盘长', 'm'], ['width', '底盘宽', 'm'], ['height', '底盘高', 'm'],
  ['wheel_radius', '车轮半径', 'm'], ['wheelbase', '前后轴距', 'm'], ['track', '左右轮距', 'm'],
  ['mass', '底盘质量', 'kg'], ['wheel_mass', '单轮质量', 'kg'],
] as const
export type Dimension = typeof dimensions[number][0]
const dimensionBounds: Record<Dimension, readonly [number, number]> = {
  length: [.04,5], width: [.02,4], height: [.01,3], wheel_radius: [.01,1],
  wheelbase: [.025,5], track: [.025,5], mass: [.05,1000], wheel_mass: [.005,100],
}
export const sourceLabels = { drawing: '图纸', table: '参数表', estimated: '估算', unknown: '未知', manual: '人工填写' } as const
export interface Parameter { value: number | null; source: keyof typeof sourceLabels; evidence: string }
export type Parameters = Partial<Record<Dimension, Parameter>>
export interface Draft {
  name: string
  robot_type: RobotType
  sources: string[]
  joints: DraftJoint[]
  parameters?: Parameters
  model?: string | null
  notes?: string[]
}
export interface SavedDraft extends Draft { has_files?: boolean; id: string; version: number; created_at: string; status?: 'draft' | 'published'; accept_estimates?: boolean }

export const robotBodies = {
  biped: { name: 'Noetix E1', role: '可仿真人形本体', drawing: bipedDrawing, subject: '左腿运动链', count: 6 },
  wheeled: { name: '四轮差速底盘', role: '建模示例', drawing: wheeledDrawing, subject: '四轮底盘俯视图', count: 4 },
  quadruped: { name: '四足机器人', role: '建模示例', drawing: quadrupedDrawing, subject: '四足腿部结构', count: 12 },
} as const
const legs = ['front_left','front_right','rear_left','rear_right']
export function sampleJoints(robot: ExampleType): DraftJoint[] {
  if (robot === 'wheeled') return legs.map(corner => ({ name: corner+'_wheel', parent:'base', axis:'Y', lower:null, upper:null }))
  if (robot === 'quadruped') return legs.flatMap(corner => [
    { name: corner+'_hip_roll', parent:'base', axis:'X', lower:-0.50, upper:0.50 },
    { name: corner+'_hip_pitch', parent:corner+'_hip_roll', axis:'Y', lower:-1.1, upper:1.3 },
    { name: corner+'_knee', parent:corner+'_hip_pitch', axis:'Y', lower:null, upper:null },
  ])
  const links: [string,string,number|null,number|null][] = [
    ['hip_yaw','Z',-0.70,0.93],['hip_roll','X',-0.70,0.61],['hip_pitch','Y',-1.48,0.87],
    ['knee','Y',0,2.36],['ankle_pitch','Y',-1.01,0.42],['ankle_roll','X',null,null],
  ]
  return links.map(([key,axis,lower,upper],i)=>({
    name:'l_leg_'+key+'_joint',parent:i?'l_leg_'+links[i-1][0]+'_joint':'base',axis,lower,upper,
  }))
}
export const header = 'name,parent,axis,lower,upper'
export function csvRows(joints: DraftJoint[]) {
  return [header,...joints.map(j=>[j.name,j.parent,j.axis,j.lower,j.upper].join(','))].join('\n') + '\n'
}
export function parseJoints(text: string): DraftJoint[] {
  const lines = text.replace(/^\uFEFF/,'').trim().split(/\r?\n/).filter(line=>line.trim())
  if (lines.shift()?.trim() !== header) throw Error('CSV 表头应为 '+header)
  if (!lines.length || lines.length > 128) throw Error('参数表应包含 1 至 128 个关节。')
  const seen = new Set<string>(['base'])
  const rows = lines.map((line,i) => {
    const fields = line.split(',').map(v=>v.trim())
    if (fields.length !== 5) throw Error('第 '+(i+2)+' 行需要五列。')
    const [name,parent,rawAxis,min,max] = fields
    if (!name || name.length>120 || seen.has(name)) throw Error('第 '+(i+2)+' 行的关节名无效或重复。')
    const axis = rawAxis.trim() ? rawAxis.toUpperCase() : 'UNKNOWN'
    if (!['X','Y','Z','UNKNOWN'].includes(axis)) throw Error('第 '+(i+2)+' 行的转轴应为 X、Y、Z 或留空。')
    const lower = min ? Number(min) : null
    const upper = max ? Number(max) : null
    if ((lower !== null && !Number.isFinite(lower)) || (upper !== null && !Number.isFinite(upper)) ||
       (lower !== null && upper !== null && lower > upper)) throw Error('第 '+(i+2)+' 行的角度限位无效。')
    seen.add(name)
    return {name,parent,axis:axis === 'UNKNOWN' ? 'unknown' : axis,lower,upper}
  })
  const children = new Map<string, DraftJoint[]>()
  for (const row of rows) {
    if (!seen.has(row.parent)) throw Error('缺少父节点 '+row.parent+'。')
    const branch = children.get(row.parent) || []
    branch.push(row)
    children.set(row.parent,branch)
  }
  const sorted: DraftJoint[] = []
  function walk(parent: string) {
    for (const child of children.get(parent) || []) {
      sorted.push(child)
      walk(child.name)
    }
  }
  walk('base')
  if (sorted.length !== rows.length) throw Error('关节树存在循环，请检查父节点。')
  return sorted
}

export function sampleSheet(robot: ExampleType) {
  return robot === 'wheeled' ? engineeringSample : csvRows(sampleJoints(robot))
}

export function manualSheet(text: string): { joints: DraftJoint[]; parameters: Parameters } {
  const rows = text.replace(/^\uFEFF/, '').trim().split(/\r?\n/)
  if (rows[0]?.trim() !== 'kind,name,parent,axis,lower,upper,value,unit,definition') {
    return { joints: parseJoints(text), parameters: {} }
  }
  const parameters: Parameters = {}
  const jointRows: string[] = [header]
  for (const line of rows.slice(1)) {
    const [kind,name,parent,axis,lower,upper,raw,unit,...description] = line.split(',').map(item => item.trim())
    if (kind === 'joint') jointRows.push([name,parent,axis,lower,upper].join(','))
    if (kind !== 'dimension') continue
    const dimension = dimensions.find(([key]) => key === name)
    const value = Number(raw)
    if (!dimension || unit !== dimension[2] || !raw || !Number.isFinite(value) || parameters[dimension[0]]) {
      throw Error('参数表中存在未知、重复或单位不匹配的尺寸或质量，请核对 '+name+'。')
    }
    parameters[dimension[0]] = { value, source: 'table', evidence: [name, raw, unit, description.join(',')].join(' ').trim() }
  }
  return { joints: parseJoints(jointRows.join('\n')), parameters }
}

export function publicationIssue(draft: Draft): string {
  if (draft.robot_type !== 'wheeled') return '当前支持发布四轮差速底盘。'
  const wheels = sampleJoints('wheeled')
  if (draft.joints.length !== 4 || wheels.some(wheel => !draft.joints.some(j =>
    j.name === wheel.name && j.parent === 'base' && j.axis === 'Y' && j.lower === null && j.upper === null))) {
    return '需要 '+wheels.map(j => j.name).join('、')+' 四个关节，均直接连接 base、绕 Y 轴连续转动，且上下限留空。'
  }
  const parameters = draft.parameters || {}
  for (const [key,label,unit] of dimensions) {
    const [low,high] = dimensionBounds[key]
    const p = parameters[key]
    if (!p || p.source === 'unknown' || p.value === null || !Number.isFinite(p.value) ) return '请补齐有效的'+label+'。'
    if (p.value < low || p.value > high) return label+'应在 '+low+' 至 '+high+' '+unit+' 范围内。'
  }
  if (parameters.track!.value! <= parameters.width!.value!) return '外置轮底盘的左右轮距应大于底盘宽度。'
  if (parameters.wheelbase!.value! <= 2 * parameters.wheel_radius!.value!) return '前后轴距应大于车轮直径。'
  return ''
}
