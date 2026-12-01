# ICOSP 项目开发约定

ICOSP（Intelligent Computing Operations & Scheduling Platform，智算运营调度系统）独立开发、独立部署。现有算力管理平台仅用于设计参考。

## 当前开发阶段

ICOSP 当前处于原型开发阶段，优先跑通各平台的核心用户流程。算力调度、AIGC 创作、智能体和具身智能后续将分别根据使用反馈调整页面与业务流程，并逐步扩展各自的功能。

## 工作位置

- 项目运行配置的权威位置是 `/research/ICOSP/config/`，清单、权限与迁移步骤见该目录的 `README.md`。后续 API、Worker、SMTP、Web 入口等现场配置放在此目录，仓库可维护无凭据的示例和通用默认值。共享 PostgreSQL 实例由宿主管理，项目连接参数统一读取 `config/db-env.sh`。
- 开发主机为 huairouCPU（192.168.11.7）。在 /research/ICOSP/repo 中编辑源码、运行 Git、安装依赖、构建、迁移和测试。Mac 用于访问服务器与整理设计资料。
- /research/ICOSP 下的 config、data、logs、backups 与 repo 分开管理。凭据保存在受控配置目录，实际配置、运行数据和备份留在仓库之外。
- 需求规格 V1.0、概要设计 V1.0 和详细设计 V1.4 是当前设计基线。第二批按最新决定采用平台用户、用户组和组成员关系。用户可不分组，也可加入多个组。组用于组织人员，授权由平台角色负责。第二批不建立租户或工作空间。

## 开发网络

- 在服务器 shell 中访问外部依赖源前，执行 `. /research/ICOSP/config/dev-proxy.sh`。该文件设置 HTTP 和 HTTPS 代理；本机回环和开发主机自身直连。非交互 SSH 命令应在同一次远端 shell 中加载后再运行下载命令。

## 工程结构

- 单仓库。frontend 使用 Vue 3、TypeScript、Vite、Element Plus；backend 使用 Python、FastAPI、SQLAlchemy、Alembic 和 PostgreSQL 17.11。开发、构建、测试及本地联调均直接在 huairouCPU 宿主机上运行。Python 复用已有的 Conda 环境 ICOSP。非交互 SSH 中先执行 `. /root/miniconda3/etc/profile.d/conda.sh` 和 `conda activate ICOSP`，再运行后端安装、迁移和测试。当前环境为 Python 3.12.16，前端使用项目锁文件安装依赖，ICOSP 在 55435 共享实例中拥有独立数据库和登录角色。
- 后端为模块化单体，API 与 Worker 独立启动。API 处理鉴权、校验与受理事务；Worker 领取持久化任务，执行、核对并恢复长作业。
- backend/icosp/modules 下设 identity、assets、compute、agent_gateway、workflow、aigc、agents、robotics、operations 九个同级业务目录。各模块就近组织接口、业务规则、数据访问和测试，按职责增长拆分子目录。
- robotics 按本体、环境、控制、规划、仿真与实验划分职责。执行后端、模型服务、邮件、文件存储等外部依赖封装在适配器中。首个执行器运行服务器本地 CPU 作业。
- 每张业务表明确唯一写入模块。跨模块调用公开业务入口，并保持依赖单向。例如 aigc 或 robotics 提交作业时调用 compute，配额扣减与释放统一由 compute 执行。通用基础设施放 core，业务规则留在所属模块。

## 本地运行环境

- 项目数据库使用 huairouCPU 的 PostgreSQL 17.11，地址 `127.0.0.1:55435`，库名与项目角色均为 `icosp`。在获授权的开发 shell 加载 `. /research/ICOSP/config/db-env.sh`，使用 `/usr/bin/psql` 或 SQLAlchemy 的 `postgresql+psycopg://`。备份、迁移和验收均显式核对目标库及端口。
- 后端直接依赖记录在 `backend/requirements.in`，Linux / Python 3.12 环境的已验证版本记录在 `backend/requirements.lock`。在仓库根目录且已激活 ICOSP 环境时，用 `python -m pip install -r backend/requirements.lock` 安装。

## 验证

- 使用 Alembic 管理数据库变更；在服务器真实 PostgreSQL 上验证迁移、唯一约束、事务和并发行为。
- 身份相关变更检查用户组与角色授权独立、普通用户访问管理接口被拒绝、停用和密码变更后已有会话失效。算力变更检查重复提交返回同一作业、最后一份配额只准入一次、重复终态只释放一次。
- 保持项目可维护、可扩展。改动集中在负责该功能的模块，使用相关模块测试验证行为，并检查跨模块导入和循环依赖。

## 版本提交

开发和验证完成后，使用 git add 暂存本次改动，供用户审核。提交、合并或推送到 main 前须取得用户对本批改动的明确确认。
