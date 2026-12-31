# 通过 uvx 接入多个 GZCTF 站点

[安装 uv](https://docs.astral.sh/uv/getting-started/installation/) 后，在支持 stdio 的 Agent 中加入 [客户端配置](../examples/mcp-client.json)。服务命令为 `uvx gzctf-mcp-nax`，不要求预先创建 `.env`。桌面客户端找不到 uvx 时，将 `command` 改为 `command -v uvx` 的输出路径。

运行时切站需要 0.4.0 或更高版本。通过 `connection_info` 查看当前进程的 `mcpVersion`。旧进程升级时需要重新启动一次。更新后在同一进程内切换站点、补充身份、更新过期凭据均可直接完成。

## 直接告诉 Agent

> 连接 https://ctf.example.org，命名为「校赛」，使用选手身份，检查我加入的队伍。
>
> 再添加 https://training.example.org，命名为「训练」，先查看公开比赛。
>
> 切回「校赛」，告诉我当前站点和角色状态。

Agent 将第一条指令中的地址和用户提供的凭据交给 `site_connect`。以下示例使用占位值。若客户端支持私密参数，在客户端填入敏感字段。普通聊天和工具调用可能被客户端或模型服务记录，生产管理员账号建议用本地配置。

```json
{
  "base_url": "https://ctf.example.org",
  "name": "校赛",
  "role": "player",
  "username": "<账号>",
  "password": "<密码>"
}
```

也可省去 `username` 和 `password`，改用本人在这个站点的有效 Cookie。

```json
{
  "base_url": "https://ctf.example.org",
  "role": "admin",
  "cookie": "<该站点的 Cookie>"
}
```

- `base_url` 只填协议、主机及可选端口。0.4.1 起，远程登录、Cookie 和已认证请求必须使用 HTTPS。外部 HTTP 站点只能匿名访问。地址中不能嵌入凭据。
- `name` 可省略。别名支持中文、字母、数字、点、下划线和连字符，最长 64 字符。已有别名不能用于其他地址。
- `role` 默认为 `player`。同一站点可分别登录 `player` 和 `admin`。传入新的凭据只替换对应角色，验证失败保留原会话和当前选择。管理员还要通过管理端权限验证。
- 新地址省略凭据时匿名连接。已有地址省略凭据时恢复会话。若只想匿名查看公开信息，可在 `list_games` 等支持身份选择的工具中指定 `role="public"`。
- 登录要求验证码时，在平台完成验证后将有效结果作为 `challenge` 与原账号参数一起提交。运行时密码用完即从站点配置中清除。会话过期后重新调用 `site_connect`，写操作不会自动重试。

## 选择、核对与清理

| 目的 | 调用 |
| --- | --- |
| 查看当前进程的站点和角色状态 | `site_list()` |
| 切换到已有站点 | `site_switch(site="校赛")` 或 `site_switch(site="https://ctf.example.org")` |
| 核对当前站点和工作区 | `connection_info()` |
| 在线验证当前站点的选手身份 | `check_session(role="player")` |
| 在当前站远端注销一个角色 | `auth_logout(role="player")` |
| 清除本地站点、会话和代理 | `site_remove(site="校赛")` |

一个进程只有一个当前站点。等切换成功后再发起后续操作。切换会等待已经开始的调用完成。切站保留各自的会话、上传引用、报名记录缓存和本地代理，所有站点共用本地工作区和代理总数上限。移除当前站后须明确切换或连接其他站点。移除站点不会向远端发送注销请求，进程退出时清空运行时站点。

## 可选预配置与本地开发

需要固定默认站点时可复制 [配置模板](../.env.example)，设置工作区和身份，再通过 `GZCTF_ENV_FILE` 或 `--env-file` 指定。进程已有环境变量优先。初始站点名为 `default`，未配置地址时沿用 `http://localhost:8080`。其他站点不继承默认站点的凭据。

```bash
uvx gzctf-mcp-nax --env-file /absolute/path/to/gzctf.env
uvx --from . gzctf-mcp-nax
```

本机 HTTP 开发支持回环 IP。为避免代理和主机名解析影响连接，HTTP 的 `localhost` 固定连接 `127.0.0.1`，仅监听 IPv6 的站点请用 `http://[::1]:8080`。启动预设和 `site_connect` 使用相同规则。

旧命令 `gzctf-mcp`、[conda 配置](../examples/mcp-client-conda.json) 和 `python -m gzctf_mcp` 仍可用。详见 [发布和本地验收](pypi.md)。

## 使用容器代理

0.4.1 起，使用 uvx 或 wheel 时请把 `GZCTF_WSRX_BINARY` 设为官方 wsrx 0.6.2 可执行文件的绝对路径。仅将程序加入 PATH 无法启用代理。源码环境仍可通过 `python scripts/install_wsrx.py` 安装到项目的固定位置。普通直连模式无需配置。

服务启动代理前核对可执行文件的 SHA256。使用自编译版本时，同时配置来自可信构建记录的 `GZCTF_WSRX_SHA256`，填写可执行文件本身的 64 位十六进制摘要。版本检查和连接共用 `~/.gzctf-mcp/wsrx/` 下按摘要保存的私有副本。HTTPS 站点使用 WSS。
