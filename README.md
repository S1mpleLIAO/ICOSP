# ICOSP · 智算运营调度系统

Intelligent Computing Operations & Scheduling Platform。第一批交付用户中心，包含邮箱注册、用户名或邮箱登录、单设备退出和本人资料编辑。

## 访问开发环境

从 192.168.11.0/24 内网的设备直接打开 [登录页](http://192.168.11.7:18080/login) 或[注册页](http://192.168.11.7:18080/register)。Web 入口通过同一端口转发 API 请求。允许访问的来源网段配置在 nginx.conf 中。

注册验证链接指向上述内网入口，有效期 15 分钟。开发收件箱由授权人员在服务器回环地址 127.0.0.1:18025 访问，凭据位于 /research/ICOSP/config/mailbox-admin.env。

## 工程结构

| 位置 | 职责 |
| --- | --- |
| frontend/src | Vue 3、TypeScript、Element Plus 页面及 API 调用 |
| backend/icosp/api.py | FastAPI 入口、统一响应、请求标识和数据库健康检查 |
| backend/icosp/core | 数据库连接、业务错误、SMTP 投递 |
| backend/icosp/modules/identity | 用户、凭据、注册验证、会话和个人资料 |
| backend/icosp/modules | 另设 assets、compute、agent_gateway、workflow、aigc、agents、robotics、operations 业务目录，供后续批次实现 |
| backend/migrations | Alembic 迁移；0001_identity 建用户、凭据、资料、验证凭证、会话及限流表 |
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
ICOSP_RUN_LIVE_TESTS=1 python -m pytest -q backend/tests/test_identity_live.py
~~~

验收用例创建独立测试账号，只清理该轮的账号、注册挑战和邮件。限流窗口自然过期。通过 journalctl -u icosp-api 查看服务日志。现场连接串、数据库密码文件和收件箱凭据保存在仓库外。

## 平台管理员

平台级超级管理员由运维人员在服务器上创建。加载 ICOSP 环境和数据库配置后，在 backend 目录运行以下命令，交互输入初始口令。

~~~sh
python -m icosp.modules.identity.provision_admin <username>
~~~

该命令在一个事务中创建账号、口令哈希、资料和角色授权；遇到已有用户名会退出。此类账号用用户名登录，邮箱可为空。普通注册账号的邮箱仍需验证。GET /api/v1/admin/user-center/summary 返回平台用户统计，每次请求都会核实当前会话及有效的平台级角色。
