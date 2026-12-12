# ICOSP · 智算运营调度系统

Intelligent Computing Operations & Scheduling Platform。用户中心支持邮箱注册、登录、本人资料、修改及找回密码。普通用户可从账户菜单申请加入或新建用户组，管理员在「用户管理」维护账号、成员关系并审核申请。

## 访问平台

[登录](https://icosp.supercomputing7.xyz/login)或[注册](https://icosp.supercomputing7.xyz/register)使用线上服务。自动化验收使用独立的测试服务和收件箱，禁止向线上提交测试数据。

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
| deploy | 服务定义、启动脚本和配置样例。服务器实际配置集中在 /opt/ICOSP/config |

## 阿里云开发与验证

通过 `ssh aliyun` 进入服务器。以下命令使用已配置好的开发环境，服务脚本、测试配置与数据在仓库外的 `/opt/ICOSP/dev` 下。线上目录 `/opt/ICOSP/repo` 只在部署时更新。

~~~sh
cd /opt/ICOSP/dev/repo
. ../bin/activate
python -m pip install -r backend/requirements.lock
../bin/build
../bin/test
~~~

- `build` 检查 Python 依赖，按前端锁文件安装依赖、运行类型检查并生成开发副本的 dist。前端变更后先构建再运行测试。
- `test` 先运行机器人仿真，再启动独立的 API、Web、Mailpit、算力与知识库 Worker、Docling，执行其余测试。两批结果分别见 `../logs/robotics.log` 和 `../logs/suite.log`。测试期间不接入线上容器控制接口、外部模型或付费服务。
- 测试库在 `icosp-test-postgres` 容器内，使用独立数据目录、凭据和网络命名空间，不发布端口。内部端口号与线上相同。请通过 `../bin/in-test` 进入测试网络，勿在宿主机直接设置 `ICOSP_RUN_LIVE_TESTS=1` 或加载线上数据库配置。
- 例如在仓库根目录运行 `../bin/in-test bash -ec 'cd backend && python -m alembic current'` 核对迁移版本。单独运行一组集成测试可用 `../bin/in-test suite tests/test_identity_live.py`。测试命令串行执行。每轮自动化测试开始前仅清理测试库本机来源的邮件和登录计数，单轮内的限流规则保持有效。

### 前后端联调

Vite 默认连接本机 18081，保留既有开发环境的设置。阿里云开发副本在未入库的 `frontend/.env.local` 中设置 `ICOSP_ISOLATED_DEV=1`，重新克隆时需恢复此项。

在阿里云开发仓库执行 `../bin/in-test suite --serve`。脚本在测试网络启动 Vite 和独立 API，页面使用 18181 端口的测试后端。看到就绪提示后，保持该终端打开，在 Mac 另一个终端执行以下命令。

~~~sh
ssh -NT -o ExitOnForwardFailure=yes -L 127.0.0.1:15173:/opt/ICOSP/dev/run/vite.sock aliyun
~~~

浏览器打开 http://127.0.0.1:15173 。按回车结束服务器联调，再关闭本地转发。只有开发预览需要转发，线上域名访问不受影响。联调与自动化测试共用测试库，不同时运行。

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

登录后默认进入算力调度。全局平台切换器提供算力调度、AIGC 创作、智能体和具身智能四个独立页面，地址分别为 /platforms/compute、/platforms/aigc、/platforms/agents 和 /platforms/robotics。算力调度页可以在本机提交和跟踪本机 CPU 作业；智能体工作台默认进入「我的应用」，另设网关调用、个人调用记录和管理员配置入口；AIGC 创作与具身智能当前提供功能导览。

右上角账户菜单以登录用户名标识当前账号。从「我的用户组」可浏览组目录、申请加入已有组或提交新组名称，并查看本人的申请结果。组目录对普通用户仅展示组名和本人的成员或申请状态。

管理员在「用户管理」下切换用户目录、用户组管理和申请审核。通过加入申请后添加成员；通过新建申请会同时建立用户组并加入申请人。驳回需说明理由，申请人可查看。一个用户可以加入多个组，审核通过后仍沿用原有平台角色。

## 算力调度

入口为 [算力调度](https://icosp.supercomputing7.xyz/platforms/compute)。管理员维护资源池的容量、启用状态和发布规格。用户选取规格、开通本地容器或提交批作业，在个人记录中查看排队状态、运行日志和结果，也可以取消排队、停止作业或释放实例。

本机使用项目预算划分逻辑资源池。首次迁移建立 2 核、512 MiB 的本地池和两档规格。所有启用池的容量之和受节点预算限制，API 默认 4 核、2048 MiB。现场参数集中在 /opt/ICOSP/config。单个任务会保存受理时的规格名称、CPU、内存与资源池，修改规格仅影响后续申请。池中尚有作业时会校验停用、缩容对运行中和排队中作业的影响。

API 在同一事务内写入作业和首条日志。每个账号最多同时保有 8 个排队或运行中的任务；相同用户以相同 Idempotency-Key 重试会返回原记录。管理员配置通过 /api/v1/compute/pools 与 /api/v1/compute/specs 登记；作业、日志、脚本下载和停止接口按登录用户隔离。

Slurm 批作业当前由本机 Worker 执行，提供素数统计与 CPU 基准两个模板。作业详情可下载独立的 .sbatch 文件，包含选定的 CPU、内存、日志指令与同一份 Python 计算逻辑。文件可在提供 Python 3 的 Slurm 节点上提交。当前验收读取的是 ICOSP 本地队列的作业编号。

容器通过项目专用 Unix socket 开通，运行在本机已有的容器运行时。固定镜像由主机静态 BusyBox 构建，采用非 root 用户、只读根文件系统、独立无网络环境，按规格限制 CPU、内存和进程数。容器保持运行至用户停止。Worker 通过项目容器标签核对真实状态；运行态作业的 CPU 和内存计入池占用。服务配置模板见 deploy/icosp-worker.service、deploy/icosp-container.socket 和 deploy/icosp-container.service。

首次准备本机镜像（如已有该标签，保留并核对来源）：

~~~sh
tar -C / -cf - usr/bin/busybox | docker import --change 'USER 65534:65534' - icosp-local-busybox:1
~~~

在 /opt/ICOSP/config/systemd 保管服务文件，安装单元后执行 systemctl daemon-reload，再启用 icosp-container.socket 和 icosp-worker。Web、API、Worker 和容器适配器的状态可通过 systemctl 查询，服务日志可通过 journalctl 查询。


## 智能体应用草稿

从[我的应用](https://icosp.supercomputing7.xyz/platforms/agents)新建 Agent 或工作流，填写名称和描述后保存。再次打开可编辑，复制生成单独的私有草稿。列表、打开、保存和复制均按当前登录用户校验归属。不同页面同时编辑时，后保存的一方需载入最新版本、核对修改后再保存。

## 智能体网关原型

进入[网关调用](https://icosp.supercomputing7.xyz/platforms/agents/gateway)可调用本机内置文本统计服务，查看字符数、行数和处理端点。管理员可以直接试用，也可以在「网关管理」中按用户名授予或撤销调用权限、启停两个预置端点、调整每个账号每分钟的调用上限（默认 30）。普通用户在「调用记录」中查看自己的成功与拒绝记录。

两个端点在 API 进程内执行，用于验证网关调用链。相同账号用相同请求键和输入重试成功调用时，会取回原结果；撤销权限后重新鉴权。调用记录仅保存必要元数据、统计结果和用于幂等校验的摘要。后续可在 agent_gateway 接入实际模型服务。

## 智能体知识库与模型管理

登录后可在「智能体 → 模型管理」测试平台 Embedding，也可以注册自己的 LLM 或 Embedding。管理员可以登记 OpenAI 兼容服务的基础地址，并选择共享模型。个人密钥加密存储，解密密钥由 systemd 在启动时提供。

「智能体 → 知识库」支持创建空库，或上传 PDF、DOCX、Markdown、UTF-8 TXT。每个文件最大 20 MiB。用户可调整分隔符、长度、重叠与清洗规则，按文件预览后提交。知识 Worker 持久化解析和索引状态。检索测试支持向量、全文和加权混合检索，可展开命中段的上下文。重建成功后才切换已发布的索引。

部署在项目库中启用 PostgreSQL 扩展 `vector`，用 Alembic 升级至当前版本。API 与 `icosp-knowledge.service` 共用 `/opt/ICOSP/config/models.env`、`bgem3.env` 和 `model-key`。配置样例在 `deploy/models.env.example`。首次部署为 `model-key` 生成 Fernet 密钥，迁移现有部署时须随加密凭据备份并恢复原密钥。内置硅基流动模型使用已有 `bgem3.env`。部署单元与 Nginx 配置见 `deploy/`。Docling 接口地址由 `ICOSP_DOCLING_URL` 配置，原始文档、解析结果、分段与向量均保存在项目数据库中。

Web 服务以 `icosp-web` 运行。首次部署或迁移时，使用以下命令初始化 Nginx 的私有缓冲目录。大于内存缓冲区的上传会写入 `body`，所以配置检查也应以服务账号执行。
~~~sh
install -d -m 0700 -o icosp-web -g icosp-web /opt/ICOSP/run/web/{body,proxy,fastcgi,uwsgi,scgi}
runuser -u icosp-web -- /usr/sbin/nginx -t -p /opt/ICOSP/run/web -c /opt/ICOSP/config/nginx.conf
~~~
