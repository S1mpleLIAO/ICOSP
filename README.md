# ICOSP · 智算运营调度系统

Intelligent Computing Operations & Scheduling Platform。用户中心支持邮箱注册、登录、本人资料、修改及找回密码。普通用户可从账户菜单申请加入或新建用户组，管理员在「用户管理」维护账号、成员关系并审核申请。

## 访问开发环境

能通过内网或 VPN 访问 192.168.11.7:18080 的设备可以直接打开 [登录页](http://192.168.11.7:18080/login) 或[注册页](http://192.168.11.7:18080/register)。Web 入口通过同一端口转发 API 请求。登录后按账户角色授权。

注册验证链接指向上述内网入口，有效期 15 分钟。开发收件箱由授权人员在服务器回环地址 127.0.0.1:18025 访问，凭据位于 /research/ICOSP/config/mailbox-admin.env。

## 工程结构

| 位置 | 职责 |
| --- | --- |
| frontend/src | Vue 3、TypeScript、Element Plus 页面及 API 调用 |
| backend/icosp/api.py | FastAPI 入口、统一响应、请求标识和数据库健康检查 |
| backend/icosp/core | 数据库连接、业务错误、SMTP 投递 |
| backend/icosp/modules/identity | 用户、凭据、注册验证、会话和个人资料 |
| backend/icosp/modules/compute | CPU 作业接口、独立 Worker 与本机执行器 |
| backend/icosp/modules/agents | 私有应用草稿、知识库向导、Docling 解析、索引任务与检索 |
| backend/icosp/modules/agent_gateway | 本地服务调用、端点轮询、个人授权与调用记录 |
| backend/icosp/modules | assets 管理共享与个人模型；另设 workflow、aigc、robotics、operations 业务目录，供后续批次实现 |
| backend/migrations | Alembic 迁移；0001_identity 建立身份基础，0002_platform_admin 增加平台角色，0003_user_groups 增加用户组和成员关系，0004_group_requests 记录申请与审核，0005_local_cpu_jobs 建作业及日志表，0006_resource_catalog 增加池、规格和作业资源快照，0007_agent_gateway 增加网关端点、授权与调用记录，0008_agent_apps 保存应用草稿 |
| backend/tests | 通过 Web 入口测试身份接口，验证真实数据库和收件箱 |
| deploy | 服务定义、启动脚本和配置样例。服务器实际配置集中在 /research/ICOSP/config |

## 在 11.7 开发与验证

~~~sh
cd /research/ICOSP/repo
. /root/miniconda3/etc/profile.d/conda.sh
conda activate ICOSP
. /research/ICOSP/config/dev-proxy.sh
. /research/ICOSP/config/db-env.sh
python -m pip install -r backend/requirements.lock
(cd backend && python -m alembic upgrade head && python -m alembic current)
export PATH=/opt/node-v22.22.3/bin:$PATH
(cd frontend && pnpm install --frozen-lockfile && pnpm build)
~~~

API 使用相同 Conda 环境的项目内运行副本，以 icosp-run 账号启动。修改 Python 依赖并更新锁文件后，先同步运行副本，再重启 API。Web 服务直接读取 frontend/dist。

~~~sh
rsync -a --chown=root:icosp-run --chmod=g+rX,o-rwx /root/miniconda3/envs/ICOSP/ /research/ICOSP/tools/identity-python/
systemctl restart icosp-api
systemctl is-active icosp-api icosp-web icosp-mail icosp-worker
curl -fsS http://127.0.0.1:18080/api/v1/health
. /research/ICOSP/config/mailbox-admin.env
ICOSP_RUN_LIVE_TESTS=1 python -m pytest -q backend/tests
~~~

验收用例创建独立测试账号，只清理该轮的账号、注册挑战和邮件。限流窗口自然过期。通过 journalctl -u icosp-api 查看服务日志。现场连接串、数据库密码文件和收件箱凭据保存在仓库外。

## 平台管理员

平台级超级管理员由运维人员在服务器上创建。加载 ICOSP 环境和数据库配置后，在 backend 目录运行以下命令，交互输入初始口令。

~~~sh
python -m icosp.modules.identity.provision_admin <username>
~~~

该命令在一个事务中创建账号、口令哈希、资料和角色授权；遇到已有用户名会退出。此类账号用用户名登录，邮箱可为空。普通注册账号的邮箱仍需验证。GET /api/v1/admin/user-center/summary 返回平台用户统计，每次请求都会核实当前会话及有效的平台级角色。


## 用户与用户组

管理员可按用户名、昵称或邮箱查询账号，启用或停用用户。停用会撤销现有会话和找回凭据，重新启用后可使用原密码重新登录。管理员可创建用户组、改名、查看及增删成员。用户可以暂未分组，也可属于多个组。组名在平台内唯一。组内成员关系不授予平台管理权限，移出组不会停用账号。

已登录用户可以验证当前密码后改密。忘记密码时，可以用已验证邮箱获取重置链接。密码变更会使该账号的所有本地会话失效。仅用用户名开设的管理员可凭当前密码改密。开发环境的找回邮件和注册邮件在同一开发收件箱内查看。

## 平台入口与用户组申请

登录后默认进入算力调度。全局平台切换器提供算力调度、AIGC 创作、智能体和具身智能四个独立页面，地址分别为 /platforms/compute、/platforms/aigc、/platforms/agents 和 /platforms/robotics。算力调度页可以在 11.7 提交和跟踪本机 CPU 作业；智能体工作台默认进入「我的应用」，另设网关调用、个人调用记录和管理员配置入口；AIGC 创作与具身智能当前提供功能导览。

右上角账户菜单以登录用户名标识当前账号。从「我的用户组」可浏览组目录、申请加入已有组或提交新组名称，并查看本人的申请结果。组目录对普通用户仅展示组名和本人的成员或申请状态。

管理员在「用户管理」下切换用户目录、用户组管理和申请审核。通过加入申请后添加成员；通过新建申请会同时建立用户组并加入申请人。驳回需说明理由，申请人可查看。一个用户可以加入多个组，审核通过后仍沿用原有平台角色。

## 算力调度

入口为 [算力调度](http://192.168.11.7:18080/platforms/compute)。管理员维护资源池的容量、启用状态和发布规格。用户选取规格、开通本地容器或提交批作业，在个人记录中查看排队状态、运行日志和结果，也可以取消排队、停止作业或释放实例。

11.7 使用项目预算划分逻辑资源池。首次迁移建立 2 核、512 MiB 的本地池和两档规格。所有启用池的容量之和受节点预算限制，API 默认 4 核、2048 MiB。现场参数集中在 /research/ICOSP/config。单个任务会保存受理时的规格名称、CPU、内存与资源池，修改规格仅影响后续申请。池中尚有作业时会校验停用、缩容对运行中和排队中作业的影响。

API 在同一事务内写入作业和首条日志。每个账号最多同时保有 8 个排队或运行中的任务；相同用户以相同 Idempotency-Key 重试会返回原记录。管理员配置通过 /api/v1/compute/pools 与 /api/v1/compute/specs 登记；作业、日志、脚本下载和停止接口按登录用户隔离。

Slurm 批作业当前由本机 Worker 执行，提供素数统计与 CPU 基准两个模板。作业详情可下载独立的 .sbatch 文件，包含选定的 CPU、内存、日志指令与同一份 Python 计算逻辑。文件可在提供 Python 3 的 Slurm 节点上提交。当前验收读取的是 ICOSP 本地队列的作业编号。

容器通过项目专用 Unix socket 开通，运行在 11.7 上已有的容器运行时。固定镜像由主机静态 BusyBox 构建，采用非 root 用户、只读根文件系统、独立无网络环境，按规格限制 CPU、内存和进程数。容器保持运行至用户停止。Worker 通过项目容器标签核对真实状态；运行态作业的 CPU 和内存计入池占用。服务配置模板见 deploy/icosp-worker.service、deploy/icosp-container.socket 和 deploy/icosp-container.service。

首次准备本机镜像（如已有该标签，保留并核对来源）：

~~~sh
tar -C / -cf - usr/bin/busybox | docker import --change 'USER 65534:65534' - icosp-local-busybox:1
~~~

在 /research/ICOSP/config 保管服务文件，安装单元后执行 systemctl daemon-reload，再启用 icosp-container.socket 和 icosp-worker。Web、API、Worker 和容器适配器的状态可通过 systemctl 查询，服务日志可通过 journalctl 查询。


## 智能体应用草稿

从[我的应用](http://192.168.11.7:18080/platforms/agents)新建 Agent 或工作流，填写名称和描述后保存。再次打开可编辑，复制生成单独的私有草稿。列表、打开、保存和复制均按当前登录用户校验归属。不同页面同时编辑时，后保存的一方需载入最新版本、核对修改后再保存。

## 智能体网关原型

进入[网关调用](http://192.168.11.7:18080/platforms/agents/gateway)可调用本机内置文本统计服务，查看字符数、行数和处理端点。管理员可以直接试用，也可以在「网关管理」中按用户名授予或撤销调用权限、启停两个预置端点、调整每个账号每分钟的调用上限（默认 30）。普通用户在「调用记录」中查看自己的成功与拒绝记录。

两个端点在 API 进程内执行，用于验证网关调用链。相同账号用相同请求键和输入重试成功调用时，会取回原结果；撤销权限后重新鉴权。调用记录仅保存必要元数据、统计结果和用于幂等校验的摘要。后续可在 agent_gateway 接入实际模型服务。

## 智能体知识库与模型管理

登录后可在「智能体 → 模型管理」测试平台 Embedding，也可以注册自己的 LLM 或 Embedding。管理员可以登记 OpenAI 兼容服务的基础地址，并选择共享模型。个人密钥加密存储，解密密钥由 systemd 在启动时提供。

「智能体 → 知识库」支持创建空库，或上传 PDF、DOCX、Markdown、UTF-8 TXT。每个文件最大 20 MiB。用户可调整分隔符、长度、重叠与清洗规则，按文件预览后提交。知识 Worker 持久化解析和索引状态。检索测试支持向量、全文和加权混合检索，可展开命中段的上下文。重建成功后才切换已发布的索引。

部署在项目库中启用 PostgreSQL 扩展 `vector`，用 Alembic 升级至当前版本。API 与 `icosp-knowledge.service` 共用 `/research/ICOSP/config/models.env`、`bgem3.env` 和 `model-key`。配置样例在 `deploy/models.env.example`。首次部署为 `model-key` 生成 Fernet 密钥，迁移现有部署时须随加密凭据备份并恢复原密钥。内置硅基流动模型使用已有 `bgem3.env`。部署单元与 Nginx 配置见 `deploy/`。Docling 接口地址由 `ICOSP_DOCLING_URL` 配置，原始文档、解析结果、分段与向量均保存在项目数据库中。

Web 服务以 `icosp-web` 运行。首次部署或迁移时，使用以下命令初始化 Nginx 的私有缓冲目录。大于内存缓冲区的上传会写入 `body`，所以配置检查也应以服务账号执行。
~~~sh
install -d -m 0700 -o icosp-web -g icosp-web /research/ICOSP/run/web/{body,proxy,fastcgi,uwsgi,scgi}
runuser -u icosp-web -- /usr/sbin/nginx -t -p /research/ICOSP/run/web -c /research/ICOSP/repo/deploy/nginx.conf
~~~
