import * as THREE from 'three'
import { sceneNames, type SceneObject } from './roboticsTypes'

type Vector = [number, number, number]
export type TerrainBlock = { position: Vector; half_size: Vector }
export type GoalState = { index: number; robot: boolean; objects: number[] }
export interface SceneFrame {
  object_poses?: { index: number; pose: number[] }[]
  goals?: GoalState[]
}

export function goalText(goal: GoalState, objects: SceneObject[] = []) {
  const occupants = goal.robot ? ['机器人'] : []
  for (const index of goal.objects) {
    const object = objects[index]
    if (object) occupants.push(sceneNames[object.kind] + ' ' + (index + 1))
  }
  return '目标区 ' + (goal.index + 1) + ' · ' + (occupants.length ? occupants.join('、') + ' 已进入' : '未到达')
}

export function disposeObjects(root: THREE.Object3D) {
  const geometries = new Set<THREE.BufferGeometry>()
  const materials = new Set<THREE.Material>()
  root.traverse(object => {
    const mesh = object as THREE.Mesh
    if (mesh.geometry) geometries.add(mesh.geometry)
    if (mesh.material) {
      for (const material of Array.isArray(mesh.material) ? mesh.material : [mesh.material]) materials.add(material)
    }
  })
  geometries.forEach(geometry => geometry.dispose())
  materials.forEach(material => material.dispose())
}

function solid(parent: THREE.Group, geometry: THREE.BufferGeometry, color: number) {
  const mesh = new THREE.Mesh(geometry, new THREE.MeshStandardMaterial({ color, roughness: .72 }))
  mesh.castShadow = mesh.receiveShadow = true
  parent.add(mesh)
  return mesh
}

function box(parent: THREE.Group, length: number, width: number, height: number, color: number, x = 0, bottom = 0) {
  const mesh = solid(parent, new THREE.BoxGeometry(length, width, height), color)
  mesh.position.set(x, 0, bottom + height / 2)
}

function rampGeometry(length: number, width: number, slope: number) {
  const profile = new THREE.Shape()
  profile.moveTo(-length / 2, 0)
  profile.lineTo(length / 2, 0)
  profile.lineTo(length / 2, length * Math.tan(THREE.MathUtils.degToRad(slope)))
  profile.closePath()
  const geometry = new THREE.ExtrudeGeometry(profile, { depth: width, bevelEnabled: false })
  geometry.rotateX(Math.PI / 2)
  geometry.translate(0, width / 2, 0)
  return geometry
}

function ball(parent: THREE.Group, radius: number) {
  const geometry = new THREE.SphereGeometry(radius, 32, 24)
  const normals = geometry.getAttribute('normal')
  const colors = []
  const base = new THREE.Color(0xef9b44), stripe = new THREE.Color(0x275a73)
  for (let i = 0; i < normals.count; i++) {
    const color = Math.abs(normals.getZ(i)) < .16 || normals.getX(i) > .89 ? stripe : base
    colors.push(color.r, color.g, color.b)
  }
  geometry.setAttribute('color', new THREE.Float32BufferAttribute(colors, 3))
  solid(parent, geometry, 0xffffff).material.vertexColors = true
}

const goalIdle = 0x347697, goalReached = 0x238341

export class WorldScene {
  readonly group = new THREE.Group()
  private dynamic = new Map<number, THREE.Group>()
  private goals = new Map<number, THREE.MeshBasicMaterial>()

  clear() {
    disposeObjects(this.group)
    this.group.clear()
    this.dynamic.clear()
    this.goals.clear()
  }

  build(blocks: TerrainBlock[], objects: SceneObject[] = []) {
    this.clear()
    for (const block of blocks) {
      const [x, y, z] = block.half_size
      solid(this.group, new THREE.BoxGeometry(2*x, 2*y, 2*z), 0xba8257).position.fromArray(block.position)
    }
    objects.forEach((object, index) => this.add(object, index))
  }

  private add(o: SceneObject, index: number) {
    // Session metadata contains the validated dimensions for each kind, including its defaults.
    const part = new THREE.Group()
    this.group.add(part)
    part.position.set(o.x, o.y, 0)
    part.rotation.z = THREE.MathUtils.degToRad(o.yaw)
    switch (o.kind) {
      case 'wall':
      case 'step':
        box(part, o.length!, o.width!, o.height!, o.kind === 'wall' ? 0x71828a : 0xac8762)
        break
      case 'post': {
        const mesh = solid(part, new THREE.CylinderGeometry(o.radius!, o.radius!, o.height!, 32), 0x71828a)
        mesh.rotation.x = Math.PI / 2
        mesh.position.z = o.height! / 2
        break
      }
      case 'gate': {
        const jamb = (o.length! - o.opening!) / 2
        const offset = (o.opening! + jamb) / 2
        for (const x of [-offset, offset]) box(part, jamb, o.width!, o.height!, 0x59848c, x)
        box(part, o.length!, o.width!, .10, 0x59848c, 0, o.height!)
        break
      }
      case 'box':
        solid(part, new THREE.BoxGeometry(o.length!, o.width!, o.height!), o.movable ? 0xc98440 : 0xaa8764)
        part.position.z = o.height! / 2
        if (o.movable) this.dynamic.set(index, part)
        break
      case 'ramp':
        solid(part, rampGeometry(o.length!, o.width!, o.slope!), 0xb58b62)
        break
      case 'stairs':
        for (let i = 0; i < o.steps!; i++) {
          const x = (i + .5 - o.steps! / 2) * o.tread!
          box(part, o.tread!, o.width!, (i + 1) * o.rise!, 0xac8762, x)
        }
        break
      case 'ball':
        ball(part, o.radius!)
        part.position.z = o.radius!
        this.dynamic.set(index, part)
        break
      case 'goal': {
        // Render the trigger footprint flush with the floor, with no solid sides.
        const rect = new THREE.PlaneGeometry(o.length!, o.width!)
        const fill = new THREE.MeshBasicMaterial({ color: goalIdle, transparent: true, opacity: .28, depthWrite: false })
        const area = new THREE.Mesh(rect, fill)
        area.position.z = .002
        part.add(area)
        const border = new THREE.LineSegments(new THREE.EdgesGeometry(rect), new THREE.LineBasicMaterial({ color: 0x225e65 }))
        border.position.z = .003
        part.add(border)
        this.goals.set(index, fill)
        break
      }
    }
  }

  display(frame: SceneFrame) {
    for (const {index, pose} of frame.object_poses ?? []) {
      const part = this.dynamic.get(index)
      if (!part) continue
      const [x, y, z, w, qx, qy, qz] = pose
      part.position.set(x, y, z)
      part.quaternion.set(qx, qy, qz, w).normalize()
    }
    for (const goal of frame.goals ?? []) {
      const material = this.goals.get(goal.index)
      material?.color.setHex(goal.robot || goal.objects.length ? goalReached : goalIdle)
    }
  }
}
