# GZCTF MCP v0.5 工具清单

默认保留 77 个工具的旧名称。加 `--canonical-names` 后展示第二列名称，仍可按第一列调用。相同名称以“同左”表示。参数名后的 `*` 表示必填。参阅[启动配置](uvx-stdio.md)和[工作流说明](gap-remediation-usage.md)。

| 模式 | 工具数 | 包含范围 |
| --- | ---: | --- |
| `public` | 15 | 站点与登录、公开查询 |
| `player` | 37 | public 的全部工具，另加队伍、报名、参赛与本地连接 |
| `full` | 77 | player 的全部工具，另加 40 个管理工具和共享工具的管理身份 |

公开查询默认优先使用已配置的选手，传 `role="public"` 可强制匿名。所有模式均可在进程内切站。

## 站点与登录

| 默认名称 | 动词优先名称 | 参数 | 使用场景 |
| --- | --- | --- | --- |
| `site_connect` | `connect_site` | `base_url*`, `name`, `role`, `username`, `password`, `cookie`, `challenge` | 接入指定站点并激活，可传本人账号密码或 Cookie |
| `site_list` | `list_sites` | 无 | 查看已连接站点和当前选择 |
| `site_switch` | `switch_site` | `site*` | 按别名或站点地址切换 |
| `site_remove` | `remove_site` | `site*` | 在本地忘记站点，关闭关联代理 |
| `connection_info` | `get_connection_info` | 无 | 核对当前站点、工具范围、版本和工作区 |
| `check_session` | 同左 | `role*` | 在线核验指定身份 |
| `auth_requirements` | `get_auth_requirements` | 无 | 查看登录要求和验证码策略 |
| `auth_pow_challenge` | `get_pow_challenge` | 无 | 获取平台签发的验证任务 |
| `auth_login` | `login_from_config` | `role*`, `challenge` | 用预配置的账号密码登录 |
| `auth_logout` | `logout_session` | `role*` | 在服务端注销一个身份并清理本地会话 |

## 公开查询

| 默认名称 | 动词优先名称 | 参数 | 使用场景 |
| --- | --- | --- | --- |
| `list_games` | 同左 | `count`, `skip`, `role` | 列出可见比赛，获取比赛 ID |
| `get_game` | 同左 | `game_id*`, `role` | 查看比赛详情和当前报名状态 |
| `scoreboard` | `get_scoreboard` | `game_id*`, `role` | 查看当前身份可见的榜单 |
| `notices` | `list_notices` | `game_id*`, `count`, `skip`, `role` | 分页读取公告，按 type 和 values 识别消息 |
| `platform_config` | `get_platform_config` | `role` | 查看站点配置、容器时限和端口映射方式 |

## 队伍与报名

| 默认名称 | 动词优先名称 | 参数 | 使用场景 |
| --- | --- | --- | --- |
| `list_teams` | 同左 | 无 | 获取已加入队伍及 ID |
| `get_team` | 同左 | `team_id*` | 查看队伍资料和成员 UUID |
| `save_team` | `upsert_team` | `team*`, `team_id` | 创建队伍，传 team_id 则更新资料 |
| `team_invite` | `get_team_invite` | `team_id*` | 读取当前队伍邀请码 |
| `team_rotate_invite` | `rotate_team_invite` | `team_id*` | 更换队伍邀请码，使旧码失效 |
| `team_accept_invite` | `accept_team_invite` | `code*` | 凭邀请加入队伍 |
| `team_action` | `manage_team_membership` | `team_id*`, `action*`, `user_id` | 退队、解散、移除成员或移交队长 |
| `team_avatar` | `upload_team_avatar` | `team_id*`, `path*` | 上传队伍头像 |
| `join_check` | `check_registration` | `game_id*` | 查询报名条件和可选分组 |
| `join_game` | 同左 | `game_id*`, `team_id*`, `division_id`, `invite_code`, `division_name` | 用已有队伍报名，旧站点可传分组名称 |
| `leave_game` | 同左 | `game_id*` | 撤销待审或已拒绝的报名 |

## 参赛与本地连接

| 默认名称 | 动词优先名称 | 参数 | 使用场景 |
| --- | --- | --- | --- |
| `list_challenges` | 同左 | `game_id*` | 列出已参赛队伍可见的题目 |
| `get_challenge` | 同左 | `game_id*`, `challenge_id*` | 获取题面、附件和当前实例信息 |
| `download_attachment` | 同左 | `asset_path*`, `filename*`, `role` | 下载并校验同站点附件 |
| `submit_flag` | 同左 | `game_id*`, `challenge_id*`, `flag*` | 提交一次答案并获取提交 ID |
| `submission_status` | `get_submission_status` | `game_id*`, `challenge_id*`, `submission_id*` | 查询判定，只有 Accepted 表示通过 |
| `container_action` | `manage_container` | `game_id*`, `challenge_id*`, `action*` | 启动、续期或停止队伍容器 |
| `proxy_open` | `open_proxy` | `game_id*`, `challenge_id*`, `role`, `local_port` | 获取直连地址或为运行中的实例打开本地代理 |
| `proxy_list` | `list_proxies` | 无 | 查看当前站点的本地代理 |
| `proxy_close` | `close_proxy` | `proxy_id*` | 关闭本地连接，保留远端容器 |
| `submit_writeup` | 同左 | `game_id*`, `path*` | 提交或替换队伍的 PDF 题解 |
| `writeup_status` | `get_writeup_status` | `game_id*` | 查询题解提交情况 |

## 赛务设置

| 默认名称 | 动词优先名称 | 参数 | 使用场景 |
| --- | --- | --- | --- |
| `admin_list_games` | 同左 | `count`, `skip` | 列出全部可管理比赛，包括隐藏比赛 |
| `admin_create_game` | 同左 | `game*` | 创建比赛，默认隐藏 |
| `admin_get_game` | 同左 | `game_id*` | 查看管理端比赛设置 |
| `admin_update_game` | 同左 | `game_id*`, `patch*` | 修改指定字段并读回核对 |
| `admin_delete_game` | 同左 | `game_id*` | 永久删除整场比赛 |
| `admin_game_poster` | `admin_upload_game_poster` | `game_id*`, `path*` | 上传或替换海报 |
| `admin_list_divisions` | 同左 | `game_id*` | 查看分组及权限，兼容旧版名称分组 |
| `admin_save_division` | `admin_upsert_division` | `game_id*`, `division*`, `division_id` | 创建分组，传 division_id 则修改 |
| `admin_delete_division` | 同左 | `game_id*`, `division_id*` | 删除分组及权限 |
| `admin_participations` | `admin_list_participations` | `game_id*` | 获取报名记录 ID、分组和审核状态 |
| `admin_review_participation` | 同左 | `participation_id*`, `status*`, `division_id`, `game_id` | 审核报名或调整分组 |
| `admin_notices` | `admin_list_notices` | `game_id*` | 获取管理端公告，可用 Normal 类型的 ID 编辑 |
| `admin_save_notice` | `admin_upsert_notice` | `game_id*`, `content*`, `notice_id` | 发布普通公告，传 notice_id 则替换正文 |
| `admin_delete_notice` | 同左 | `game_id*`, `notice_id*` | 删除一条普通公告 |
| `admin_flush_scoreboard` | 同左 | `game_id*` | 使榜单缓存失效 |

## 题目、附件和实例

| 默认名称 | 动词优先名称 | 参数 | 使用场景 |
| --- | --- | --- | --- |
| `admin_list_challenges` | 同左 | `game_id*` | 查看全部题目，包括禁用草稿 |
| `admin_get_challenge` | 同左 | `game_id*`, `challenge_id*` | 读取出题配置、答案和测试实例 |
| `admin_create_challenge` | 同左 | `game_id*`, `challenge*` | 创建单题草稿，类型创建后固定 |
| `admin_update_challenge` | 同左 | `game_id*`, `challenge_id*`, `configuration*` | 编辑题目配置或切换发布状态 |
| `admin_delete_challenge` | 同左 | `game_id*`, `challenge_id*` | 永久删除一道题 |
| `admin_upload_file` | 同左 | `path`, `paths`, `filename` | 上传文件，获得可用于绑定的哈希与引用 |
| `admin_set_attachment` | 同左 | `game_id*`, `challenge_id*`, `attachment*` | 设置或移除整道题的公共附件 |
| `admin_add_flags` | 同左 | `game_id*`, `challenge_id*`, `flags*` | 追加答案和逐条绑定的动态附件 |
| `admin_delete_flag` | 同左 | `game_id*`, `challenge_id*`, `flag_id*` | 按记录 ID 删除单条答案 |
| `admin_files` | `admin_list_files` | `count`, `skip` | 查看全站已上传文件及其引用数 |
| `admin_delete_file` | 同左 | `file_hash*`, `dry_run` | 预演或减少一个文件引用 |
| `admin_test_container` | 同左 | `game_id*`, `challenge_id*`, `action*` | 启停管理端测试实例 |
| `admin_instances` | `admin_list_instances` | 无 | 查看运行中的实例及其 UUID |
| `admin_stop_instance` | 同左 | `instance_id*` | 按 UUID 销毁一个远端实例 |

## 部署、恢复与数据导出

| 默认名称 | 动词优先名称 | 参数 | 使用场景 |
| --- | --- | --- | --- |
| `admin_deploy_challenge` | 同左 | `game_id*`, `manifest*`, `dry_run`, `challenge_id` | 在已有比赛中用内联对象部署单题 |
| `admin_deploy_manifest_file` | 同左 | `game_id*`, `path*`, `dry_run`, `challenge_id` | 从工作区的单题 JSON 清单部署 |
| `admin_deploy_batch` | 同左 | `game_id*`, `plan_file*`, `state_name*`, `dry_run` | 从批量计划顺序部署并记录进度 |
| `admin_batch_status` | `admin_get_batch_status` | `state_name*` | 查看本地账本中的进度和引用 |
| `admin_batch_reconcile` | `admin_reconcile_batch_item` | `state_name*`, `key*`, `challenge_id*`, `uploaded_hashes*`, `reference_slot` | 核对远端后修正一项未完成的记录 |
| `admin_cleanup_batch` | `admin_delete_batch_challenges` | `state_name*`, `dry_run` | 预演或删除本批确认创建的题目 |
| `admin_import_game` | 同左 | `path*` | 用官方 ZIP 新建整场比赛 |
| `admin_export_game` | 同左 | `game_id*`, `filename*` | 导出可再次导入的比赛 ZIP |
| `admin_events` | `admin_list_events` | `game_id*`, `count`, `skip`, `hide_container` | 分页查阅赛事实时记录 |
| `admin_submissions` | `admin_list_submissions` | `game_id*`, `count`, `skip`, `result` | 按结果筛选选手提交 |
| `admin_export_records` | 同左 | `game_id*`, `kind*`, `filename*` | 导出榜单、提交表格或全部题解 |
