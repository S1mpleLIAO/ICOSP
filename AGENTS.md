# ICOSP 项目开发约定

ICOSP（Intelligent Computing Operations & Scheduling Platform，智算运营调度系统）独立开发、独立部署。现有算力管理平台仅用于设计参考。

## 当前开发阶段

ICOSP 当前处于原型开发阶段，优先跑通各平台的核心用户流程。算力调度、AIGC 创作、智能体和具身智能后续将分别根据使用反馈调整页面与业务流程，并逐步扩展各自的功能。

## 工作位置

- 统一通过 `ssh aliyun` 进入阿里云。在 `/opt/ICOSP/dev/repo` 编辑、运行 Git、构建并测试。Mac 用于访问服务器与整理设计资料。不要连接旧主机。
- 部署前阅读 `/opt/ICOSP/README.md`。线上服务使用 `/opt/ICOSP/repo` 与 `/opt/ICOSP/bin`，开发改动验证通过后再按发布范围更新。不要覆盖线上配置、业务数据或直接在部署目录切换 Git 分支。
- 现场配置与凭据位于 `/opt/ICOSP/config`，数据、日志、备份分别在同级的 data、logs、backups。凭据不得入库或输出到日志。
- 需求规格 V1.0、概要设计 V1.0 和详细设计 V1.4 是当前设计基线。第二批按最新决定采用平台用户、用户组和组成员关系。用户可不分组，也可加入多个组。组用于组织人员，授权由平台角色负责。第二批不建立租户或工作空间。

## 开发网络与服务

- 依赖下载使用阿里云当前网络，不加载迁移前的代理脚本。公网入口为 https://icosp.supercomputing7.xyz ，共享 Nginx 按域名转发，18080 仅监听本机。临时调试使用空闲回环端口。
- 仅按需操作对应的 icosp-* 单元，保留同机其他服务。不要重启共享 Docker、Nginx 或部门数据库。部署后运行 `/opt/ICOSP/bin/healthcheck` 并核验受影响的业务流程。

## 工程结构

- 单仓库。frontend 使用 Vue 3、TypeScript、Vite、Element Plus，backend 使用 Python、FastAPI、SQLAlchemy、Alembic 和 PostgreSQL。
- 后端为模块化单体，API 与 Worker 独立启动。API 处理鉴权、校验与受理事务；Worker 领取持久化任务，执行、核对并恢复长作业。
- backend/icosp/modules 下设 identity、assets、compute、agent_gateway、workflow、aigc、agents、robotics、operations 九个同级业务目录。各模块就近组织接口、业务规则、数据访问和测试，按职责增长拆分子目录。
- robotics 按本体、环境、控制、规划、仿真与实验划分职责。执行后端、模型服务、邮件、文件存储等外部依赖封装在适配器中。首个执行器运行服务器本地 CPU 作业。
- 每张业务表明确唯一写入模块。跨模块调用公开业务入口，并保持依赖单向。例如 aigc 或 robotics 提交作业时调用 compute，配额扣减与释放统一由 compute 执行。通用基础设施放 core，业务规则留在所属模块。

## 阿里云开发环境

- 在开发仓库根目录用 `/opt/ICOSP/tools/python312/bin/python3.12 -m venv .venv` 初始化独立环境。后端直接依赖见 `backend/requirements.in`，使用 `.venv/bin/python -m pip install -r backend/requirements.lock` 安装。勿修改线上 tools/venv-mirror 环境。
- 前端在开发仓库的 frontend 目录使用 package.json 指定的 pnpm 版本，执行 `pnpm install --frozen-lockfile` 和 `pnpm build`。
- 线上数据库为独立容器 icosp-postgres 中的 PostgreSQL 17.11，地址 `127.0.0.1:55435`，库名为 icosp。测试使用独立测试库和测试目录，禁止将线上库用于自动化测试。执行 Alembic 迁移前核对目标库及端口，线上迁移前确认备份。

## 验证

- 在开发仓库根目录执行 `. ../bin/activate`。用 `../bin/build` 检查依赖并构建前端，`../bin/test` 分批运行仿真与集成测试。测试库、测试 Web 和 Mailpit 位于专用网络命名空间。单独执行数据库命令须用 `../bin/in-test`，不要在宿主环境直接启用 `ICOSP_RUN_LIVE_TESTS`。详见 README。

- 使用 Alembic 管理数据库变更；在服务器真实 PostgreSQL 上验证迁移、唯一约束、事务和并发行为。
- 身份相关变更检查用户组与角色授权独立、普通用户访问管理接口被拒绝、停用和密码变更后已有会话失效。算力变更检查重复提交返回同一作业、最后一份配额只准入一次、重复终态只释放一次。
- 保持项目可维护、可扩展。改动集中在负责该功能的模块，使用相关模块测试验证行为，并检查跨模块导入和循环依赖。

## 版本提交

开发和验证完成后，使用 git add 暂存本次改动，供用户审核。提交、合并或推送到 main 前须取得用户对本批改动的明确确认。
