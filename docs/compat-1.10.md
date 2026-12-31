# GZCTF MCP 0.3.2 本地兼容验收

2026-12-31，macOS arm64，Docker Desktop，PostgreSQL 16，conda Python 3.12。验收按[适配规格](compat-1.10-spec.md)执行。镜像摘要、源码提交、起止时间及逐项结果见[验收记录](records/docker-compat-20261231.json)。

## 结果

| GZCTF 实际版本 | 本地端口 | 通过组数 | 重点 | 验收后状态 |
| --- | ---: | ---: | --- | --- |
| [v1.10.2](https://github.com/GZTimeWalker/GZCTF/releases/tag/v1.10.2) | 18083 | 10/10 | 数字分组、动态容器、WebSocket 代理、实时判题 | 服务保留 |
| v1.9.0 | 18084 | 8/8 | 数字分组、旧版验证码响应 | 停止，保留卷 |
| v1.6.0 | 18085 | 8/8 | 名称分组、缺少 Check 路由、旧端口字段 | 停止，保留卷 |

每个版本都从独立 stdio 子进程完成 MCP 初始化和 73 个工具发现。下列检查覆盖本次变更及相关业务流程。

- 读取平台配置和验证码信息，开启 API 加密，管理员和选手分别登录并校验身份。在无凭据的另一个 MCP 进程中读取比赛列表、详情、榜单、公告和平台配置。验证管理员可请求 100 条、公开列表可请求 50 条。
- 建赛、建队、建组、按名称报名，从 Pending 审核为 Accepted。审核省略分组参数，管理端和选手端分别读回确认原组保留。另建比赛核对所有组都关闭报名时的无组报名，v1.6.0 验证没有 Check 路由的报名流程。
- 多文件统一命名上传、旧式单文件上传、三个独立附件引用绑定、匿名下载并逐字节核对。加密提交测试答案，轮询分别得到 WrongAnswer 和 Accepted。部署和修改容器端口，检查存储的端口从 8000 变为 8001。
- v1.10.2 额外验证管理员测试容器和选手动态容器。通过 MCP 启动、打开本地代理、访问自有 HTTP 测试程序、核对动态值注入，选手端提交动态测试值后得到 Accepted。停止容器后代理列表为空。
- 三个版本均删除本次比赛及队伍，读回比赛数、测试选手队伍数、实例数、文件数均为 0。保留本地管理员和一个测试选手账号。初始化账号及开启 API 加密使用本地 HTTP，业务检查通过 MCP 完成。

首轮直接映射模式下，临时题目容器的随机端口绑定了所有网卡。仅修改 Docker 网桥默认绑定仍未限制该端口。最终配置使用 PlatformProxy，实测题目容器无宿主机发布端口，wsrx 0.6.2 在 127.0.0.1 监听。平台入口仅绑定本机。首次注册时测试用户名超长，缩短后重跑通过。表中的组数只统计最终配置下的结果。

## 兼容范围

[新版审核逻辑](https://github.com/GZTimeWalker/GZCTF/blob/v1.10.2/src/GZCTF/Repositories/ParticipationRepository.cs#L106-L161)会把缺失的 divisionId 当作空值。[新版报名逻辑](https://github.com/GZTimeWalker/GZCTF/blob/v1.10.2/src/GZCTF/Controllers/GameController.cs#L194-L214)根据可报名分组判断是否需要选组。MCP 依据响应选择数字 ID 或[旧版名称](https://github.com/GZTimeWalker/GZCTF/blob/v1.6.0/src/GZCTF/Controllers/GameController.cs)，端口按[旧版编辑字段](https://github.com/GZTimeWalker/GZCTF/blob/v1.6.0/src/GZCTF/Models/Request/Edit/ChallengeUpdateModel.cs)转换。具体调用见[使用说明](gap-remediation-usage.md)。

旧版缺少的服务端能力仍有限制，如 v1.6.0 的分组权限、题目截止、网络模式和比赛导入导出。v1.7.2 的端口与截止字段组合按源码和模拟响应核对。阿里云验证码参数与合法响应透传使用模拟请求检查，未接入实际验证码服务。18 项定向回归通过，变更的 Python 文件通过 Ruff 检查。

## 本地使用

在仓库根目录执行以下命令启动本地 MCP。使用单独的配置，工作区位于 `.local-test/compat-1.10.2/workspace`。账号和密码保存在同级 `mcp.env`，文件权限 0600。原项目 `.env` 没有变更。已有进程环境变量优先于配置文件。

```sh
.conda/bin/gzctf-mcp --transport stdio --env-file "$PWD/.local-test/compat-1.10.2/mcp.env"
```

## 复跑

以下命令使用专用的测试项目和数据卷。首次准备时需有 Docker、当前项目的 conda 环境和 wsrx 0.6.2。使用仓库 Dockerfile 构建测试程序。本次复用了本机既有测试镜像，核对其中 challenge.py 与仓库文件的 SHA256 一致。

```sh
docker build -t gzctf-mcp-fixture:compat -f deploy/local/Dockerfile.challenge deploy/local
.conda/bin/python scripts/local_setup.py --compat 1.10.2
docker compose -p gzctf-mcp-v1102 --env-file .local-test/compat-1.10.2/compose.env \
  -f deploy/local/compose.yaml -f deploy/local/compose.compat.yaml up -d --wait
.conda/bin/python scripts/live_compat_acceptance.py 1.10.2
```

旧版逐个复跑时，将版本与项目名同时替换为 `1.9.0` 与 `gzctf-mcp-v190`，或 `1.6.0` 与 `gzctf-mcp-v160`。验证后用相同 Compose 项目和配置执行 `down` 保留数据库和文件卷。脚本会在专用实例开启 API 加密、初始化测试账号、创建并回收本轮测试资源，最终核对空库存。

## OpenAPI 差异检查

```sh
.conda/bin/python scripts/check_openapi.py
```

默认读取[官方 OpenAPI JSON](https://gzctf.gzti.me/openapi.json)，也可用 `--spec 文件路径` 离线检查。沿用[操作映射](records/api-review-20261117.json)核对注册工具名称，比较[当前基线](records/openapi-1.10.2.json)中 131 个 HTTP 操作的增删、76 个已用操作的定义和 79 个关联模型的结构。变化返回退出码 1，需要复核影响。可传 `--snapshot 新文件路径` 导出候选基线。

实测官方定义与基线相符。离线删除报名检查 GET 和题目更新的 exposePort 字段，脚本报告缺失路由、模型变化并以 1 退出。该检查依赖人工维护的工具映射，控制器行为变化仍需真实实例验证。
