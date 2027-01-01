# 发布 gzctf-mcp-nax

## 首次登记

登录 [PyPI Publishing](https://pypi.org/manage/account/publishing/)，在 GitHub 选项卡中添加待发布者。表中值与 [发布工作流](../.github/workflows/publish.yml) 一致。

| 字段 | 填写值 |
| --- | --- |
| PyPI Project Name | `gzctf-mcp-nax` |
| Owner | `Nacocx` |
| Repository name | `GZCTF_MCP` |
| Workflow name | `publish.yml` |
| Environment name | `pypi` |

Workflow name 只填文件名。[GitHub 环境](https://github.com/Nacocx/GZCTF_MCP/settings/environments) 中的 `pypi` 允许 `v*` 标签。首次成功上传时 PyPI 自动创建项目，登记表单本身不保留包名。详见 [PyPI 创建项目说明](https://docs.pypi.org/trusted-publishers/creating-a-project-through-oidc/)。

## 本地验收

在仓库根目录运行。使用全新目录，避免混入旧版产物。

```bash
out="$(mktemp -d)"
uv build --no-sources --python 3.12 --out-dir "$out"
uv run --no-project --python 3.12 scripts/check_dist.py "$out" --tag v0.5.1
uv run --no-project --isolated --python 3.12 --with "$out"/*.whl \
  scripts/uvx_acceptance.py --source "$out"/*.whl --source "$out"/*.tar.gz
```

每个产物分别启动三种工具范围和两种命名方式，共 12 组 uvx 子进程。检查包名、标签、文件清单、许可、MCP 握手、工具数量与参数说明、配置、缺少身份或工具未注册时的错误，以及工作流资源的实际内容。wheel 无配置启动，源码包加载临时配置文件。发行包检查不连接 GZCTF。

本机还可按[三版本兼容验收](compat-1.10.md#复跑)准备 v1.10.2、v1.9.0 和 v1.6.0 的独立测试站点。三个容器组同时运行且已有专用测试账号时，可从仓库根目录执行以下命令，验证跨站切换、公告、榜单和新旧分组报名。脚本核对回环端口、容器版本和配置地址，在每个测试站点创建并清理一场临时比赛和一支临时队伍。

```bash
uv run --no-project --isolated --python 3.12 --with "$out"/*.whl \
  scripts/live_profiles_acceptance.py
```

## 正式发布

1. 核对 `pyproject.toml` 的 `project.version` 和 `src/gzctf_mcp/__init__.py` 的 `__version__`，更新 [变更记录](CHANGELOG.md)。每次发布使用新版本号。
2. 将包含工作流的代码合入 GitHub 默认分支。在 [新建 Release](https://github.com/Nacocx/GZCTF_MCP/releases/new) 选择对应提交，用 `v0.5.1` 这样的标签发布正式版。只推标签、保存草稿或勾选预发布均不会上传。
3. 在 [GitHub Actions](https://github.com/Nacocx/GZCTF_MCP/actions/workflows/publish.yml) 确认构建和发布任务成功。仅发布任务具有 OIDC 权限，使用 [uv Trusted Publishing](https://docs.astral.sh/uv/guides/integration/github/#publishing-to-pypi) 上传已验收的 wheel 与源码包。
4. 核对 [PyPI 发布文件](https://pypi.org/project/gzctf-mcp-nax/#files)，在源码目录外运行 `uvx --isolated gzctf-mcp-nax@0.5.1 --version` 并按 [接入说明](uvx-stdio.md) 验证客户端。
