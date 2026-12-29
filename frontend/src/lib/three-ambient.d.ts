// three.js 的最小环境声明（`three@0.188.0` 本身不带类型，仓里也没装 `@types/three`）。
//
// 【为什么要这个文件】three 从 0.150 起就不再随包发 .d.ts，类型在 DefinitelyTyped 上单独发。
// 本变更只想加一个运行时依赖（见设计 D11：`package.json` 只多一行 `three`），
// 而 `vue-tsc` 在 strict 下对「没有声明文件」的模块直接报 TS7016，`make lint` 会红。
// 两条路：装 `@types/three`（多一个 dev 依赖 + 一处 deps.yaml/package.json 改动），
// 或者在仓内写一份**只覆盖实际用到的那一小块 API** 的声明。这里选了后者：
// 面小、review 得到、且升级 three 时类型报错落在我们自己写的声明上，不会被 DefinitelyTyped 的宽类型掩盖。
//
// 【只声明 `lib/pet-model.ts` 用到的东西。要用 three 的新 API，就在本文件补一条声明】
// ——不补的话 `vue-tsc` 立刻红，这正是想要的行为（比 `any` 兜住好）。
//
// 若将来决定装 `@types/three`：删掉本文件即可，两处声明同名模块会互相冲突。

declare module 'three' {
  export class Vector3 {
    constructor(x?: number, y?: number, z?: number)
    x: number
    y: number
    z: number
    set(x: number, y: number, z: number): this
    copy(v: Vector3): this
    clone(): Vector3
    add(v: Vector3): this
    addScaledVector(v: Vector3, s: number): this
    sub(v: Vector3): this
    normalize(): this
    length(): number
  }

  export class Matrix4 {
    elements: number[]
  }

  /**
   * 欧拉角（只声明本仓用到的两个成员：`set` 与构造函数）。
   *
   * 【order 用 string 而不是 union】`YXZ` 是唯一用到的顺序（先 yaw 再 pitch，
   * 否则"先抬头再转头"与"先转头再抬头"会给出不同的偏转方向）。
   */
  export class Euler {
    constructor(x?: number, y?: number, z?: number, order?: string)
    order: string
    set(x: number, y: number, z: number, order?: string): this
  }

  /** 四元数（只声明本仓用到的成员：构造、左/右乘、取逆）。 */
  export class Quaternion {
    setFromEuler(euler: Euler): this
    multiply(q: Quaternion): this
    premultiply(q: Quaternion): this
    copy(q: Quaternion): this
    invert(): this
  }

  export class Box3 {
    constructor(min?: Vector3, max?: Vector3)
    min: Vector3
    max: Vector3
    setFromObject(object: Object3D, precise?: boolean): this
    getCenter(target: Vector3): Vector3
    getSize(target: Vector3): Vector3
    applyMatrix4(matrix: Matrix4): this
    clone(): Box3
    isEmpty(): boolean
  }

  export class Object3D {
    name: string
    visible: boolean
    position: Vector3
    rotation: Vector3
    /** 本地旋转：渲染层的叠加姿态层在 `mixer.update` 之后右乘它（见 pet-model.ts 的 applyOverlay）。 */
    quaternion: Quaternion
    scale: Vector3
    children: Object3D[]
    parent: Object3D | null
    add(...objects: Object3D[]): this
    remove(...objects: Object3D[]): this
    traverse(callback: (object: Object3D) => void): void
    /**
     * 按名字找一个后代节点（含自身）；找不到返回 `undefined`。
     *
     * 渲染层原本不按名字取件——叠加姿态层是唯一例外，所以这个方法的返回值必须
     * 判空（缺件要静默降级，不能抛错）。
     */
    getObjectByName(name: string): Object3D | undefined
    updateMatrixWorld(force?: boolean): void
    updateWorldMatrix(updateParents: boolean, updateChildren: boolean): void
    /** 取世界空间朝向：叠加层要把模型空间的旋转差换成骨骼本地旋转，必须知道父骨当前朝向。 */
    getWorldQuaternion(target: Quaternion): Quaternion
  }

  export class Scene extends Object3D {
    /** null 表示透明（不画背景）。 */
    background: unknown
  }

  export class Camera extends Object3D {
    near: number
    far: number
    matrixWorldInverse: Matrix4
    lookAt(x: number | Vector3, y?: number, z?: number): void
  }

  export class OrthographicCamera extends Camera {
    constructor(left: number, right: number, top: number, bottom: number, near: number, far: number)
    left: number
    right: number
    top: number
    bottom: number
    zoom: number
    updateProjectionMatrix(): void
  }

  export interface WebGLRendererParameters {
    canvas?: HTMLCanvasElement
    alpha?: boolean
    antialias?: boolean
    premultipliedAlpha?: boolean
    powerPreference?: 'default' | 'high-performance' | 'low-power'
    depth?: boolean
    stencil?: boolean
  }

  export class WebGLRenderer {
    constructor(parameters?: WebGLRendererParameters)
    shadowMap: { enabled: boolean }
    setClearColor(color: number, alpha?: number): void
    setPixelRatio(value: number): void
    setSize(width: number, height: number, updateStyle?: boolean): void
    render(scene: Object3D, camera: Camera): void
    dispose(): void
    forceContextLoss(): void
  }

  export class HemisphereLight extends Object3D {
    constructor(skyColor?: number, groundColor?: number, intensity?: number)
    intensity: number
  }

  export class DirectionalLight extends Object3D {
    constructor(color?: number, intensity?: number)
    intensity: number
  }

  export class AnimationClip {
    name: string
    duration: number
  }

  export class AnimationAction {
    enabled: boolean
    clampWhenFinished: boolean
    time: number
    setLoop(mode: number, repetitions: number): this
    setEffectiveTimeScale(scale: number): this
    setEffectiveWeight(weight: number): this
    reset(): this
    play(): this
    stop(): this
    fadeIn(duration: number): this
    fadeOut(duration: number): this
    isRunning(): boolean
  }

  export class AnimationMixer {
    constructor(root: Object3D)
    clipAction(clip: AnimationClip, optionalRoot?: Object3D): AnimationAction
    stopAllAction(): void
    uncacheRoot(root: Object3D): void
    update(deltaTime: number): void
  }

  /** 循环播放（见 AnimationAction.setLoop）。 */
  export const LoopRepeat: number

  export class BufferGeometry {
    dispose(): void
  }

  export class Material {
    dispose(): void
  }

  export class Mesh extends Object3D {
    geometry: BufferGeometry
    material: Material | Material[]
  }
}

declare module 'three/examples/jsm/loaders/GLTFLoader.js' {
  import type { AnimationClip, Object3D } from 'three'

  /** GLTFLoader.parse 的成功产物：只要场景根与动画清单。 */
  export interface GLTF {
    scene: Object3D
    animations: AnimationClip[]
  }

  export class GLTFLoader {
    /**
     * 解析内存里的 GLB。
     *
     * path 传空串：资产已被 fetch 成字节流，不需要它再去解析相对路径。
     */
    parse(
      data: ArrayBuffer | string,
      path: string,
      onLoad: (gltf: GLTF) => void,
      onError?: (error: unknown) => void,
    ): void
  }
}
