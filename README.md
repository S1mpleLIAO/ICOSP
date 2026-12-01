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
| backend/icosp/modules | 另设 assets、compute、agent_gateway、workflow、aigc、agents、robotics、operations 业务目录，供后续批次实现 |
| backend/migrations | Alembic 迁移；0001_identity 建立身份基础，0002_platform_admin 增加平台角色，0003_user_groups 增加用户组和成员关系，0004_group_requests 记录申请与审核 |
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
systemctl is-active icosp-api icosp-web icosp-mail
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

登录后默认进入算力调度。全局平台切换器提供算力调度、AIGC 创作、智能体和具身智能四个独立页面，地址分别为 /platforms/compute、/platforms/aigc、/platforms/agents 和 /platforms/robotics。当前页面提供各自的功能导览，可选择模块查看输入、输出和处理过程。

右上角账户菜单以登录用户名标识当前账号。从「我的用户组」可浏览组目录、申请加入已有组或提交新组名称，并查看本人的申请结果。组目录对普通用户仅展示组名和本人的成员或申请状态。

管理员在「用户管理」下切换用户目录、用户组管理和申请审核。通过加入申请后添加成员；通过新建申请会同时建立用户组并加入申请人。驳回需说明理由，申请人可查看。一个用户可以加入多个组，审核通过后仍沿用原有平台角色。
