type Capability = {
  name: string
  description: string
  input: string
  output: string
}
type Workspace = {
  name: string
  summary: string
  capabilities: Capability[]
}

export const platforms = {
  compute: {
    name: '算力调度',
    summary: '沿着一份作业的执行过程，查看资源如何分配、任务如何调度，以及结果如何回传。',
    capabilities: [
      { name: '资源目录', description: '集群下的资源池组织计算节点。规格描述一次作业需要的 CPU、内存等资源，队列决定作业可以发往哪里。', input: '集群、计算节点、资源规格', output: '可选资源池与调度队列' },
      { name: '作业准入', description: '算力网关核对作业参数和剩余容量。受理后登记资源预留，让重复提交的同一请求对应同一份作业。', input: '目标资源池、执行入口、资源需求', output: '平台作业编号与预留明细' },
      { name: '执行调度', description: '调度器将已受理的作业交给执行端，按平台作业编号核对执行状态，并记录实际调度去向。', input: '作业编号、队列、执行参数', output: '执行端任务编号与状态事件' },
      { name: '结果与用量', description: '执行结束后，系统关联日志与产物、释放预留资源，并保留用量记录供核对。', input: '执行状态、日志片段、产物引用', output: '作业时间线与资源用量记录' },
    ],
  },
  aigc: {
    name: 'AIGC 创作',
    summary: '从素材到作品，在创作画布中组织提示词、模型和生成步骤。',
    capabilities: [
      { name: '创作素材', description: '素材是画布节点的输入。为图像、文本等素材保留引用，便于在多次创作中复用同一份来源。', input: '创作素材与来源信息', output: '可供画布引用的素材记录' },
      { name: '创作画布', description: '用连线表达素材、提示词和模型节点之间的依赖。发布时固定画布版本，后续修改可以另存新版本。', input: '素材引用、提示词、模型节点', output: '带输入绑定的画布版本' },
      { name: '生成任务', description: '工作流引擎按依赖运行节点，记录每一步的输入、输出和失败位置。每次执行都有独立运行编号。', input: '画布版本与本次创作参数', output: '流程运行记录与生成结果' },
      { name: '作品管理', description: '将选定的生成结果保存为作品，并关联原始素材、画布版本和生成运行，便于追溯。', input: '生成结果与作品信息', output: '作品记录与来源引用' },
    ],
  },
  agents: {
    name: '智能体',
    summary: '将知识、工具和工作流组织成可对话的智能体，追踪每次回答的来源。',
    capabilities: [
      { name: '知识检索', description: '按授权范围检索知识片段，并保留命中的来源，使回答能够关联到具体材料。', input: '用户问题与知识范围', output: '相关片段与来源引用' },
      { name: '流程编排', description: '将意图判断、检索和工具调用编排成分支，明确每个节点从哪里取得输入、向哪里交付结果。', input: '节点、条件、知识与工具引用', output: '可用于智能体实例的流程版本' },
      { name: '智能体实例', description: '实例绑定已发布的流程及可用资源。智能体网关在调用模型或工具时检查授权和策略，并记录调用结果。', input: '流程版本与实例配置', output: '可关联会话的实例编号' },
      { name: '会话追踪', description: '将消息、流程运行、知识来源或工具请求串联起来，查看一次回答经过哪些步骤。', input: '会话消息与实例编号', output: '回答、引用和调用记录' },
    ],
  },
  robotics: {
    name: '具身智能',
    summary: '围绕机器人本体与环境，查看从关节建模到仿真、控制和任务规划的实验过程。',
    capabilities: [
      { name: '本体管理', description: '本体实例描述机器人自身的结构和运动能力。同一类四轮、双足或四足机器人可以建立多个实验实例。', input: '本体模型版本与运动参数', output: '可用于实验的本体实例' },
      { name: '环境管理', description: '环境实例固定场景版本与初始条件，供机器人放置、观测和重置。', input: '场景版本与初始条件', output: '独立的环境实例' },
      { name: '快速建模', description: '结合设计图与参数表建立关节级模型草稿，核对几何结构、关节约束及运动范围。', input: '设计图、尺寸和关节参数', output: '可核对的本体建模草稿' },
      { name: '物理仿真', description: '本体在环境中接收动作并返回观测。按实验、回合和步号记录轨迹，以便按相同条件复查。', input: '本体、环境与动作指令', output: '观测、回合轨迹与仿真结果' },
      { name: '控制训练', description: '将控制策略与训练条件关联，再用独立验证实验核对表现，保留模型版本的来源。', input: '本体、场景、算法与训练数据', output: '控制模型版本与验证记录' },
      { name: '认知规划', description: '根据环境观测理解任务目标、生成行动计划。实验可采用端到端策略，也可分别配置规划和控制。', input: '环境观测、任务目标与策略', output: '行动计划或控制指令' },
    ],
  },
} satisfies Record<string, Workspace>

export type PlatformId = keyof typeof platforms
