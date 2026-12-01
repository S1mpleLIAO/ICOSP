# ICOSP · 智算运营调度系统

Intelligent Computing Operations & Scheduling Platform。第一批交付用户中心，包含邮箱注册、用户名或邮箱登录、单设备退出和本人资料编辑。

## 访问开发环境

在 Mac 上打开 SSH 隧道并保持连接。

~~~sh
ssh -N -L 18080:127.0.0.1:18080 -L 18025:127.0.0.1:18025 root@huairouCPU
~~~

打开 [ICOSP 登录页](http://127.0.0.1:18080/login)，点击「注册账户」或直接进入[注册页](http://127.0.0.1:18080/register)。提交开发邮箱后，在[开发收件箱](http://127.0.0.1:18025)中打开验证链接，设置用户名和密码，再登录查看个人资料。收件箱凭据由服务器管理员保管在 /research/ICOSP/config/mailbox-admin.env。该收件箱集中接收开发环境的注册邮件，仅供获授权的开发人员使用。验证链接有效期 15 分钟，重新申请会使前一条链接失效。登录会话有效期 8 小时。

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
