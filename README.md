# GZCTF MCP

基于 [GZCTF](https://github.com/GZTimeWalker/GZCTF) API 的非官方 MCP 服务端（Python / stdio，共 **77 个工具**），支持出题管理、赛务运营、参赛答题与容器本地代理。

## 核心能力

- **出题与赛务**：单题清单预演与上题、多题批量断点恢复部署、附件上传与 Flag 管理、比赛/分组/队伍/公告/实例管理、ZIP/XLSX/TAR 导入导出。
- **参赛与答题**：队伍管理与报名、查看题面与榜单、同站附件下载（SHA256 校验）、容器启停/续期、提交 Flag 与异步判题查询、PDF Writeup 上传。
- **容器代理（PlatformProxy）**：调用独立 `wsrx` CLI，将动态容器 UUID 映射为本机 `127.0.0.1` TCP 端口。

## 快速开始

### 1. 用 uvx 启动

安装 [uv](https://docs.astral.sh/uv/getting-started/installation/) 后，使用 [PyPI 发行包](https://pypi.org/project/gzctf-mcp-nax/) 启动。uvx 会在隔离环境中安装依赖，项目要求 Python ≥ 3.12。

```bash
uvx gzctf-mcp-nax --version
uvx gzctf-mcp-nax
```

服务通过 stdio 等待 MCP 客户端调用。0.4.0 起可以直接连接多个站点，启动时无需 `.env`。从旧版升级时可先用 `uvx gzctf-mcp-nax@latest --version` 检查版本。

### 2. 接入 MCP 客户端

把 [客户端配置](https://github.com/Nacocx/GZCTF_MCP/blob/main/examples/mcp-client.json) 加入支持本地 stdio 的 Agent。桌面客户端找不到 `uvx` 时，将 `command` 换成 `command -v uvx` 输出的绝对路径。

```json
{
  "mcpServers": {
    "gzctf": {
      "command": "uvx",
      "args": ["gzctf-mcp-nax"]
    }
  }
}
```

### 3. 连接和切换站点

可以直接向 Agent 说明目标站点和角色。

> 连接 https://ctf.example.org，命名为「校赛」，先列出公开比赛。
>
> 切回「校赛」，检查选手身份，再列出我的队伍。

| 工具 | 用法 |
| --- | --- |
| `site_connect` | 填 `base_url` 和可选别名 `name`。登录时指定 `role`（默认 `player`，管理员用 `admin`），传 `username` 和 `password` 或单独传 `cookie`。 |
| `site_list` | 查看站点、当前选择和两个角色的配置状态。 |
| `site_switch` | 用 `site` 指定别名或站点根地址，切换后继续使用该站点的会话。 |
| `site_remove` | 用 `site` 移除站点及其本地会话、代理。需要在远端注销时先调用 `auth_logout`。 |

新凭据验证通过后才切换。各站点的管理员和选手会话互相独立。写操作前先用 `connection_info` 核对站点，必要时用 `check_session` 验证身份。进程退出后，运行时添加的站点和会话随之清除。

0.5.1 起，启动配置和 `site_connect` 均支持通过 HTTP 或 HTTPS 登录比赛平台。**HTTP 会明文传输会话 Cookie，建议优先使用 HTTPS。** 题目容器可以使用不同的协议。本地开发时，`http://localhost:8080` 固定连接 `127.0.0.1`，仅监听 IPv6 时请用 `http://[::1]:8080`。

**聊天记录和客户端工具日志可能保存输入。** 只使用自己有权访问的站点和身份。请通过客户端的私密输入功能或 [本地配置模板](https://github.com/Nacocx/GZCTF_MCP/blob/main/.env.example) 提供凭据。详见 [运行时登录与切站](https://github.com/Nacocx/GZCTF_MCP/blob/main/docs/uvx-stdio.md)。

### 本地开发

在仓库根目录直接运行 `uvx --from . gzctf-mcp-nax`，或使用 conda。

```bash
conda env create --prefix ./.conda --file environment.yml
conda activate ./.conda
gzctf-mcp-nax
```

保留旧命令 `gzctf-mcp` 和 `python -m gzctf_mcp`，对应的 [conda 客户端配置](https://github.com/Nacocx/GZCTF_MCP/blob/main/examples/mcp-client-conda.json) 可直接修改使用。

## 配置说明

需要预设默认站点、工作区或代理时，可复制 `.env.example`，再用 `--env-file` 或 `GZCTF_ENV_FILE` 指定配置文件。已有环境变量优先。所有站点共用启动时的工作区。

```bash
uvx gzctf-mcp-nax --env-file /absolute/path/to/gzctf.env
```

| 变量 | 说明 | 默认值 / 约束 |
| --- | --- | --- |
| `GZCTF_BASE_URL` | 站点根地址，仅含协议、主机和可选端口 | 默认 `http://localhost:8080`，支持 HTTP 和 HTTPS |
| `GZCTF_WORKSPACE` | 存放清单、附件、下载和导出文件的现有目录 | 默认当前工作目录。批量部署请选用独立的项目目录 |
| `GZCTF_ADMIN_COOKIE` | 管理员完整 `Cookie` 请求头或 `GZCTF_Token` | 管理端接口仅接受 Cookie，不接受 API Token |
| `GZCTF_PLAYER_COOKIE` | 选手完整 `Cookie` 请求头或 `GZCTF_Token` | 按需配置 |
| `GZCTF_ADMIN_USERNAME` / `GZCTF_ADMIN_PASSWORD` | 管理员账号和密码 | 可选。无 Cookie 时用于首次自动登录，也可供 `auth_login` 使用 |
| `GZCTF_PLAYER_USERNAME` / `GZCTF_PLAYER_PASSWORD` | 选手账号和密码 | 同上 |
| `GZCTF_WSRX_BINARY` | `wsrx` 可执行文件的绝对路径，Windows 使用 `wsrx.exe` | uvx 或 wheel 使用平台代理时必填。源码环境可自动识别安装脚本的默认位置 |
| `GZCTF_WSRX_SHA256` | 可执行文件本身的 SHA256，取自可信构建记录 | 使用脚本安装的官方 0.6.2 可留空。其他构建填写 64 位十六进制摘要 |
| `GZCTF_MAX_TUNNELS` | 同时允许的本地代理隧道数 | `8`（`1`–`32`） |
| `GZCTF_TIMEOUT` | HTTP 请求超时（秒） | `30` |
| `GZCTF_MAX_FILE_BYTES` | 通用文件上传/下载大小上限（字节） | `104857600`（100 MiB） |

- 附件下载和赛事导出写入 `GZCTF_WORKSPACE/downloads/`，不覆盖已有文件。macOS 和 Linux 上目录权限为 `0700`，新文件为 `0600`。Windows 通过 ACL 限制为当前用户，原目录若已授权其他账号，请切换到私有工作区。
- `submit_writeup` 仅限 `.pdf` 且 ≤ 20 MiB。比赛海报与队伍头像 ≤ 3 MiB。

## 常见工作流

### 自动上题与批量部署

提供可直接预演的 [静态附件示例](https://github.com/Nacocx/GZCTF_MCP/blob/main/examples/static-attachment.json)、[动态容器示例](https://github.com/Nacocx/GZCTF_MCP/blob/main/examples/dynamic-container.json) 与 [批量计划示例](https://github.com/Nacocx/GZCTF_MCP/blob/main/examples/batch/plan.json)。使用前需替换占位 Flag、容器镜像与附件，路径相对 `GZCTF_WORKSPACE`。

1. 先用 `dry_run: true` 调用 `admin_deploy_manifest_file`（或 `admin_deploy_challenge`）做本地校验与预演：
   ```json
   { "game_id": 1, "path": "examples/static-attachment.json", "dry_run": true }
   ```
2. 确认后设 `dry_run: false` 执行（默认 `publish: false` 保持禁用）。
3. 多题使用 `admin_deploy_batch`。预演返回的 `statePath` 指向 `~/.gzctf-mcp/batches/` 下按站点和工作区隔离的私有账本。请保留原计划和附件，断点恢复与清理时会核对指纹。部署失败后已创建的题目会保留，先用 `admin_get_challenge` 检查，避免并发部署同一题目。
4. `admin_cleanup_batch` 默认预演。`challengeIds` 列出本批确认创建且待清理的题目，`skippedChallengeIds` 列出计划指定或人工认领的已有题目。确认清单后再设 `dry_run: false`。

从旧版升级时，工作区内的 `.mcp-state/` 原件会保留。遇到同名旧账本时，先核对原比赛，再用新的 `state_name` 和已确认的 `challengeId` 恢复未完成的题目。详见[批量部署与清理](https://github.com/Nacocx/GZCTF_MCP/blob/main/docs/gap-remediation-usage.md#批量部署与清理)。

### 参赛与异步判题

典型顺序：`check_session` → `list_teams` / `join_check` / `join_game` → `list_challenges` → `get_challenge` → `download_attachment` / `container_action` → AI 分析 → `submit_flag` → `submission_status`。

- `submit_flag` 返回的 `submissionId` 只是提交编号，需调用 `submission_status` 直到结果不再是 `FlagSubmitted`（仅 `Accepted` 代表通过）；写请求与 429 均不自动重试。
- `download_attachment` 仅拉取同站 `/assets/<sha256>/<name>` 至工作区 `downloads/`，校验 SHA256 且不覆盖既有文件；题面与附件按不可信输入处理。

### 容器代理（PlatformProxy / wsrx）

仅 PlatformProxy 模式需要单独安装 `wsrx`。源码环境可在仓库根目录运行安装脚本，脚本校验官方 0.6.2 安装包并将程序放入 `.tools/wsrx/0.6.2/`。

```bash
python scripts/install_wsrx.py
```

使用 uvx 或 wheel 时，将安装脚本输出的 `GZCTF_WSRX_BINARY` 配置到 MCP 客户端环境或指定的配置文件中。0.4.1 起不再通过 `PATH` 查找程序。自编译版本还需设置 `GZCTF_WSRX_SHA256`。

启动前会校验可执行文件，版本检查和代理连接共用 `~/.gzctf-mcp/wsrx/` 下的私有副本。HTTPS 站点始终使用 WSS。

- 先通过 `admin_test_container` 或 `container_action` 启动实例，再调用 `proxy_open(game_id, challenge_id, role)` 获取本机 `127.0.0.1:<port>` 地址。
- 可用 `platform_config`、`proxy_list`、`proxy_close` 管理隧道；停止容器、禁用/删除题目或退出 MCP 时会自动关闭对应隧道。

## 接入 DeepSeek Harness（dsh 插件）

从 GitHub 仓库获取 [dsh-plugin](https://github.com/Nacocx/GZCTF_MCP/tree/main/dsh-plugin)。它通过 `@deepseek-ai/dsh-mcp-client` 以 stdio 拉起本服务，把全部工具注册为 `mcp__gzctf__*`。

1. 准备 uv，或确保某个 Python 环境能 `import gzctf_mcp, mcp`（见 [插件说明](https://github.com/Nacocx/GZCTF_MCP/blob/main/docs/dsh-plugin.md)）。
2. 在 dsh 的「插件」页点 **Add plugin**，粘贴 `dsh-plugin/` 的绝对路径（内置能力等价于把该目录安装为 bundle）。
3. 安装后调用 `mcp__gzctf__connection_info`，再调用 `mcp__gzctf__check_session` 验证身份；工具通常直接出现在当前会话，未出现时新开会话。

bundle 以 `link:` 指向本仓库，**移动仓库后需按新路径重新安装**。安装前修改 `dsh-plugin/cordis.patch.yml` 的默认路径，或在启动 dsh 前设置 `GZCTF_MCP_HOME=<仓库根目录>`（GUI 启动的 dsh 可能不继承 shell 导出的变量）。

## 测试与文档

```bash
python -m pytest -q
ruff check src tests
```

- [完整工具清单（77 个）](https://github.com/Nacocx/GZCTF_MCP/blob/main/docs/tools-v0.4.md)
- [详细使用说明](https://github.com/Nacocx/GZCTF_MCP/blob/main/docs/gap-remediation-usage.md)（加密认证、分组权限、动态附件、批量对账与错误码）
- [uvx / stdio 分发与接入说明](https://github.com/Nacocx/GZCTF_MCP/blob/main/docs/uvx-stdio.md)
- [DeepSeek Harness 插件接入](https://github.com/Nacocx/GZCTF_MCP/blob/main/docs/dsh-plugin.md)（bundle 结构、启动链路与故障排查）
- [更新日志](https://github.com/Nacocx/GZCTF_MCP/blob/main/docs/CHANGELOG.md)
- [本地 Docker 兼容验收](https://github.com/Nacocx/GZCTF_MCP/blob/main/docs/compat-1.10.md)（另见 [wsrx 验收](https://github.com/Nacocx/GZCTF_MCP/blob/main/docs/wsrx-acceptance.md)、[API 修复说明](https://github.com/Nacocx/GZCTF_MCP/blob/main/docs/api-fixes-20261117.md)）

## 许可证与声明

- 本项目原创适配代码采用 [MIT License](https://github.com/Nacocx/GZCTF_MCP/blob/main/LICENSE)（Copyright (c) 2026 Nacocx），为非官方 GZCTF MCP 客户端，不表示获得 GZCTF 官方背书。
- 容器代理调用独立的 [WebSocketReflectorX](https://github.com/XDSEC/WebSocketReflectorX)（MIT）。完整第三方许可与接口参考来源见 [THIRD_PARTY_NOTICES.md](https://github.com/Nacocx/GZCTF_MCP/blob/main/THIRD_PARTY_NOTICES.md)、[WebSocketReflectorX-MIT.txt](https://github.com/Nacocx/GZCTF_MCP/blob/main/licenses/WebSocketReflectorX-MIT.txt) 及 [源码来源核对](https://github.com/Nacocx/GZCTF_MCP/blob/main/docs/source-origin-review.md)。
