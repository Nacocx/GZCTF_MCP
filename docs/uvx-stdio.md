# 通过 uvx 连接 GZCTF MCP

[安装 uv](https://docs.astral.sh/uv/getting-started/installation/) 后，在 [PyPI 项目页](https://pypi.org/project/gzctf-mcp-nax/) 确认目标版本已经发布。需要 Python 3.12 或更高版本。uvx 会准备隔离环境，首次启动需要下载依赖。

## 客户端配置

1. 将 [配置模板](../.env.example) 保存为本机的 `gzctf.env`，填写站点地址、已有工作区的绝对路径和所需角色的凭据。
2. 复制 [uvx 客户端示例](../examples/mcp-client.json)，将 `GZCTF_ENV_FILE` 改为刚才保存的文件的绝对路径。桌面客户端找不到 `uvx` 时，将 `command` 换为 `command -v uvx` 输出的路径。
3. 连接后调用 `connection_info`，核对站点、工作区和 `mcpVersion`。

在终端里也可以直接启动。stdio 服务会等待客户端输入，日志写入 stderr。

```bash
uvx gzctf-mcp-nax --version
uvx gzctf-mcp-nax --env-file /absolute/path/to/gzctf.env
```

需要固定版本时，将客户端的 `args` 改为 `["gzctf-mcp-nax@0.3.2"]`。需要每次检查更新时使用 `["gzctf-mcp-nax@latest"]`。若要指定解释器，在包名前加 `"--python", "3.12"`。详见 [uv 工具版本说明](https://docs.astral.sh/uv/concepts/tools/#tool-versions)。

服务只读取显式指定的配置文件。进程内已有的环境变量优先于文件内的同名变量。使用 PlatformProxy 时，另行安装 WebSocketReflectorX CLI，并将 `wsrx` 加入 PATH 或设置 `GZCTF_WSRX_BINARY`。

## 首发前和本地开发

从仓库根目录启动当前代码，或从指定 wheel 启动。

```bash
uvx --python 3.12 --from . gzctf-mcp-nax --env-file "$PWD/.env"
uvx --python 3.12 --from /absolute/path/gzctf_mcp_nax-0.3.2-py3-none-any.whl \
  gzctf-mcp-nax --env-file /absolute/path/to/gzctf.env
```

旧的 `uvx --from /path/to/GZCTF_MCP gzctf-mcp`、[conda 配置](../examples/mcp-client-conda.json) 和 `python -m gzctf_mcp` 继续可用。裸命令 `uvx gzctf-mcp` 会查找另一个 PyPI 项目，请按新名称配置。

维护者可参照 [发布和本地验收](pypi.md)。此前的源码及 wheel 验收记录见 [0.3.1 报告](records/uvx-stdio-2026-10-22.json)。
