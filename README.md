# FastAPI + Gitea 推送工作流

本示例位于现有 `Jeremy_liu/AI0814_jiaoan_public` 仓库中。现有 Windows 工作流与新增云端工作流分别测试、构建并部署 `main` 分支。

部署后的访问地址：<http://127.0.0.1:8140/docs>。查看当前提交：<http://127.0.0.1:8140/version>。

- 服务源码：`w6_d2/fastapi_cicd/src/wl814_fastapi_demo/main.py`
- 工作流：仓库根目录的 `.gitea/workflows/fastapi-ci.yml`
- 云端工作流：仓库根目录的 `.gitea/workflows/fastapi-cloud.yml`
- [查看 Gitea 工作流](http://47.106.207.27:3000/Jeremy_liu/AI0814_jiaoan_public/actions)
- [查看可用 Runner](http://47.106.207.27:3000/Jeremy_liu/AI0814_jiaoan_public/settings/actions/runners)

## 1. 本地启动

以下为 Windows PowerShell 命令，使用 Python 3.12 或更新版本：

```powershell
Set-Location 'D:\PythonProject\WL814\w6_d2\fastapi_cicd'
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-ci.lock
.\.venv\Scripts\python.exe -m pip install --no-deps --no-build-isolation -e .
.\.venv\Scripts\python.exe -m uvicorn wl814_fastapi_demo.main:app --reload
```

打开 <http://127.0.0.1:8000/docs> 可以试用接口：

- `GET /`：欢迎语。修改这里的 `message` 可以演示一次代码推送。
- `GET /health`：返回 `{"status":"ok"}`。
- `GET /version`：返回应用版本及实际部署的 Git commit；手动开发模式显示 `development`。
- `GET /hello/Jeremy`：返回问候语。
- `POST /add`：传入 `{"a":1,"b":2}`，返回 `{"result":3}`；缺少字段、非整数或额外字段返回 422。

## 2. 本地测试与构建

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m build --no-isolation
$wheel = (Get-ChildItem -LiteralPath dist -Filter '*.whl').FullName
.\.venv\Scripts\python.exe -m pip install --force-reinstall --no-deps $wheel
.\.venv\Scripts\python.exe scripts\smoke_test.py
```

`dist/` 中生成 wheel 和源码包。冒烟脚本在临时目录启动安装后的服务，真实请求 `/health`，检查结束后自动停止进程。

## 3. 推送触发

在服务源码中修改欢迎语，然后执行：

```powershell
Set-Location 'D:\PythonProject\WL814'
git add w6_d2/fastapi_cicd/src/wl814_fastapi_demo/main.py
git commit -m "feat(demo): 更新 FastAPI 欢迎语"
git push origin main
```

打开上方工作流链接，点击最新一次 `FastAPI CI/CD` 运行，查看各步骤日志。

若本地 Git 提示认证失败，请在 Git 凭据管理器中更新此 Gitea 站点的登录信息后再推送；不要把密码写进 remote URL 或工作流。本次远端验证使用临时进程凭据，没有修改本机保存的 Git 登录信息。

工作流监听 **所有 push 事件，包括分支与标签**，没有文件路径过滤；只要推送的提交包含此工作流，其他课程文件的推送也会触发。同样可在 Gitea 页面手动运行。仅在本地保存或 commit、没有 push，不会触发服务器工作流。

现有全局 Runner `wolin-27-demo` 提供 `python-latest` 标签。工作流直接通过当前 Gitea API 下载本次提交 SHA 对应的服务子目录，避免下载整个课程仓库，也不依赖外部 GitHub Action 下载。

各步骤按顺序执行：

1. 下载本次提交的服务源码。
2. 安装锁定版本的依赖和服务，检查依赖一致性。
3. 执行 13 项接口测试；失败时后续构建步骤不执行。
4. 构建 wheel 与源码包。
5. 重新安装生成的 wheel，在临时端口启动服务并检查 `/health`。

## 4. Windows 自动部署

`deploy-windows` 任务依赖 `test-and-build` 成功，并且只在 `refs/heads/main` 上执行。其他分支与标签执行 CI，不更新本机服务；在 `main` 上手动运行工作流也会部署。

本机专属 Runner 名为 `wl814-windows-desktop`，仓库级注册，标签为 `wl814-windows`，直接使用 Windows，不依赖 Docker。它从 Gitea 主动领取任务，不需要为电脑开放入站端口。

部署过程：

1. 下载 CI 已验证的同一个 Git SHA 的服务目录，不修改开发工作区。
2. 创建独立发布目录与 Python 3.12 虚拟环境，按哈希锁文件安装依赖。
3. 构建并安装 wheel，在 Windows 再运行 13 项接口测试和 HTTP 冒烟检查。
4. 再次确认此提交仍是 `main` 最新提交；过时任务跳过切换。
5. 切换 `WL814-FastAPI` 计划任务，检查 `/health` 和 `/version`；失败时尝试恢复之前的任务与版本。

服务监听 **127.0.0.1:8140**，从本机访问。运行文件全部位于 Git 仓库外：

```text
C:\Users\Windows\AppData\Local\WL814FastApiCD\
  runner\config.yaml       Runner 配置
  runner\.runner           Runner 凭据，不要提交或分享
  runner\runner.log        Runner 日志
  service\current.json     当前成功部署的 SHA 与目录
  service\logs\service.log 服务日志，自动轮转
  service\releases\        各次发布的环境、wheel、启动脚本和任务定义
  work\                    Runner 临时工作目录
```

`WL814-GiteaRunner` 与 `WL814-FastAPI` 均由 Windows 任务计划程序在当前用户登录时自动启动，以普通用户权限运行；异常退出每分钟重试。电脑需要开机、保持网络连接并登录当前 Windows 用户。电脑关机、睡眠或用户未登录时，本地部署会排队，已有服务也无法对外响应。重启后恢复能力由登录触发器提供，本轮不主动重启电脑。

切换版本会有短暂中断。本例保留旧发布目录用于回退，不自动清理历史发布；依赖环境会占用本地磁盘。远端 CI 的构建结果仍保存在临时工作目录，本地部署任务会将同一提交重新构建的 wheel 留在对应发布目录的 `dist/` 中。

常用管理命令（PowerShell）：

```powershell
Get-ScheduledTask -TaskName WL814-GiteaRunner,WL814-FastAPI
Start-ScheduledTask -TaskName WL814-GiteaRunner
Start-ScheduledTask -TaskName WL814-FastAPI
Invoke-RestMethod http://127.0.0.1:8140/version
Get-Content "$env:LOCALAPPDATA\WL814FastApiCD\service\logs\service.log" -Tail 30
# 手动停止服务（需要时再执行）
# Stop-ScheduledTask -TaskName WL814-FastAPI
```

此 Gitea 实例对仓库下载要求登录。工作流使用 Gitea 自动提供的临时 `GITEA_TOKEN`，并限制为 `contents: read`；无需在仓库 Secrets 中添加账号密码。令牌用于源码下载和部署前检查最新提交，不写入源码、Git remote 或日志，也不传给本地依赖安装与测试子进程。

如果任务一直等待，先在 Runner 页面检查云端 `wolin-27-demo` 或本机 `wl814-windows-desktop` 是否在线，并检查对应标签。网络、依赖源或 Runner 镜像变动导致的失败，以工作流日志为准。

## 5. 云服务器自动部署

云服务器：`106.14.168.150`。访问服务：<http://106.14.168.150:8140/>；接口文档：<http://106.14.168.150:8140/docs>；部署版本：<http://106.14.168.150:8140/version>。

新增工作流名为 **FastAPI Cloud CI/CD**，与 Windows 工作流独立运行：

- 自动触发：推送到 `main`，且修改了 `w6_d2/fastapi_cicd/**` 或 `.gitea/workflows/fastapi-cloud.yml`。
- 手动触发：支持 `workflow_dispatch`；只有选择 `main` 才会部署。
- `test-and-build`：由现有 `python-latest` Runner 安装锁定依赖、测试、构建并检查 wheel 能否运行。
- `deploy-cloud`：由本台云服务器的 `wl814-cloud` Runner 下载同一个 SHA，在独立虚拟环境中重新构建、测试，再切换 systemd 服务。
- 部署前检查最新 `main`，跳过过时提交；使用部署锁避免同时切换。切换后检查 `/health` 和 `/version`，失败时尝试恢复旧版本。

服务以普通系统用户 `wl814-fastapi` 运行，Python 为独立安装的 3.12.14。`root` 仅用于首次安装；工作流使用 Gitea 临时令牌下载源码，不存储服务器密码。Runner 只被允许通过 sudo 重启或停止 `wl814-fastapi.service`。

```text
/opt/wl814-fastapi/releases/          每次发布的虚拟环境、wheel 和版本信息
/opt/wl814-fastapi/current            当前发布目录的符号链接
/opt/wl814-fastapi/current.json       当前健康版本的 SHA 和发布目录
/var/lib/wl814-fastapi/runner/        Runner 配置及私有注册凭据
/var/lib/wl814-fastapi/work/          Runner 临时工作目录
/etc/systemd/system/wl814-fastapi.service
/etc/systemd/system/wl814-gitea-runner.service
```

两个 systemd 服务均设置开机启动。切换应用版本会有短暂中断；历史发布目录保留供回退，目前不自动清理。云端没有依赖这台 Windows 电脑在线，Runner 和应用直接运行在云服务器上。

服务器管理命令：

```bash
systemctl status wl814-fastapi wl814-gitea-runner
journalctl -u wl814-fastapi -n 50 --no-pager
journalctl -u wl814-gitea-runner -n 50 --no-pager
curl http://127.0.0.1:8140/version
```

服务单元模板位于 `deploy/linux/`。模板变更需要管理员安装到 `/etc/systemd/system/` 后执行 `systemctl daemon-reload`；普通自动部署只切换应用发布，不改系统级配置。

## 6. 依赖与技术依据

`pyproject.toml` 固定直接依赖，`requirements-ci.lock` 固定完整 CI 依赖版本与哈希。远端 Runner 使用清华 PyPI 镜像并继续校验锁文件哈希；已观察到其访问官方源下载较慢。修改依赖后，在安装了 uv 的环境中重新生成并提交锁文件：

```powershell
uv pip compile pyproject.toml --extra dev --universal --generate-hashes --output-file requirements-ci.lock
```

配置依据：[Gitea 1.27 Actions 快速开始](https://docs.gitea.com/1.27/usage/actions/quickstart/)、[Gitea 与 GitHub Actions 的差异](https://docs.gitea.com/1.27/usage/actions/comparison/)、[FastAPI 测试文档](https://fastapi.tiangolo.com/tutorial/testing/)。实际环境为 Gitea 1.27.3；实际验证证据见 [验证记录](验证记录.md)。
