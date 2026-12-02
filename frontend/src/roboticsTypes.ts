export type { RoboticsPage } from './navigation'
export type RunMode = 'reference' | 'physics'
export interface TerrainBox {
  x: number
  y: number
  length: number
  width: number
  height: number
}
export const sceneNames = {
  wall: '墙段', post: '立柱', gate: '门洞', box: '箱体', ramp: '坡道',
  step: '单级台阶', stairs: '楼梯', ball: '球体', goal: '目标区',
} as const
export type SceneKind = keyof typeof sceneNames
export interface SceneObject {
  kind: SceneKind
  x: number
  y: number
  yaw: number
  length?: number
  width?: number
  height?: number
  radius?: number
  opening?: number
  slope?: number
  steps?: number
  rise?: number
  tread?: number
  movable?: boolean
  mass?: number
  friction?: number
}
export interface World {
  id: string
  name: string
  environment: 'flat' | 'obstacles' | 'custom'
  boxes?: TerrainBox[]
  objects?: SceneObject[]
  body: 'e1'
  position: [number, number, number]
  yaw: number
}
export type WorldDraft = Pick<World, 'name' | 'environment' | 'position' | 'yaw' | 'boxes' | 'objects'>
export interface TensorPort {
  name: string
  shape: (string | number | null)[]
}
export interface Asset {
  id: string
  name: string
  kind: 'motion' | 'policy'
  format: string
  details: {
    frames?: number
    fps?: number
    duration?: number
    joints?: number
    inputs?: TensorPort[]
    outputs?: TensorPort[]
    profile?: 'walk' | 'mimic'
    compatible?: boolean
    compatibility?: string
  }
}
export interface Run {
  id: string
  world: World
  asset_id: string
  asset_name: string
  policy_id?: string | null
  recorded_frames?: number
  mode: RunMode
  created_at: string
}
export interface Workspace { bodies: { id: string; name: string; version: number }[]; assets: Asset[]; worlds: World[]; runs: Run[] }
export const modeNames = { reference: '参考动作回放', physics: '物理仿真' }
export const terrainNames = { flat: '平面地形', obstacles: '障碍地形', custom: '自定义地形' }
