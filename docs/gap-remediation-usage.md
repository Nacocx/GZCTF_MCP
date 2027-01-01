# GZCTF MCP 使用说明

## 认证

0.4.0 起可通过 [site_connect](uvx-stdio.md) 在进程内接入多个站点。0.5.1 起，HTTP 和 HTTPS 站点均支持登录。HTTP 缺少传输加密，建议优先使用 HTTPS。用 `site_switch` 按别名或地址切换，等待切换成功后再调用业务工具。运行时登录过期后重新调用 `site_connect`。

`connection_info` 离线返回 `mcpVersion`。部署端可填写 `GZCTF_PLATFORM_VERSION` 和 `GZCTF_SOURCE_COMMIT`，分别对应 `platformVersion` 和 `sourceCommit`，未配置时为 null。Docker 验收脚本从容器版本文件和镜像标签写入这两项。兼容逻辑直接读取 API 返回的字段。

`list_games`、`get_game`、`notices`、`scoreboard`、`platform_config` 默认使用 `role="auto"`。已有选手会话、Cookie 或完整账密时使用选手身份，其余情况匿名。可传 `role="public"` 强制匿名，或传 `role="player"` 要求选手身份。`platform_config` 也接受 `admin`。已选择身份后遇到认证错误直接返回错误。比赛列表每页上限为公开 50 条、管理 100 条。

`.env.example` 新增 `GZCTF_ADMIN_USERNAME/PASSWORD`、`GZCTF_PLAYER_USERNAME/PASSWORD`。对启动时配置的账号，没有 Cookie 时首次请求会尝试一次账密登录；Cookie 过期不会重放写请求，先调用 `auth_login(role)` 再核对上次操作结果。Cookie 支持原始 Token、完整头值或 `Cookie:` 前缀，分块 Cookie 必须提供完整头。

`auth_requirements` 读取公开配置与验证码类型；非 None 时传入站点认可的 `challenge` 结果。`auth_pow_challenge` 只领取谜题，不绕过或代替验证码验证。`auth_logout` 清除当前内存会话；环境账密仍存在时后续请求可再次自动登录。密码与 Flag 按当前公开密钥采用官方 X25519 + SHA256 + AES-GCM 协议；公钥异常时停止，不降级发送明文。

## 题目配置及附件

`admin_upload_file` 的 `path` 和 `paths` 二选一。例如 `{"paths":["a.zip","b.zip"],"filename":"task.zip"}` 将两份文件放在同一个请求中，统一使用 task.zip。省略 `filename` 时各用原文件名。平台按哈希保存文件名，为相同内容指定新名称也可能更新已有文件记录。返回列表按上传顺序核对 SHA256，数量或内容不符时整批不登记引用。先用 `admin_files` 核对服务端状态再决定下一步。

旧版平台的容器端口仍使用 MCP 参数 `exposePort`。客户端按题目编辑详情选择发送 `exposePort` 或 `containerExposePort`。对缺少网络模式或截止时间支持的旧模型，配置阶段会提示不支持。新题如已创建，可用返回的 `challengeId` 恢复。

题面、提示、分值、难度、最低分比例、三血开关等仍由 `ChallengeUpdate` 配置；初始分非负、难度为有限正数、最低分比例在 0–1。截止时间必须有时区。清空调用：

```json
{"game_id":1,"challenge_id":2,"configuration":{"clearDeadline":true}}
```

`deadlineUtc:null` 被拒绝，因为官方更新接口把 null 当作不修改。显式清空映射为 Unix epoch 哨兵。

恢复上题先比较附件类型与哈希/URL，相同附件不重复上传或绑定；本地附件使用新 URL 读回并核对 SHA256，避免缓存掩盖上游文件丢失。部署返回 `resources`（题目 ID、是否新建、已确认上传的哈希），可用于核对与清理。超时后先查看题目，不能仅凭错误认定写入未发生。

新绑定的每个本地附件需要独立上传一次，即使多个附件内容相同。`admin_upload_file` 在当前 MCP 会话记录一次可消费引用，绑定公共附件或 Flag 时消费；`fileHash` 只是内容标识，不能独自证明有可用引用。重启后新绑定应重新上传，或在清单中使用 `attachmentPath` 自动处理。相同题目、相同附件的恢复不重新上传或消费。手动删除文件会作废本会话该 hash 的待用引用。

`cpuCount` 单位为 0.1 核，`10` 表示 1 核；内存和存储单位为 MB。返回的官方时间值为 Unix 毫秒。预演会拒绝空白 `fileName` 和非容器题启用流量捕获；动态 Flag 模板的生成规则仍由服务器验证。

`download_attachment` 默认以 `role:"public"` 下载同站公开资产，无需配置选手凭据；仅在反向代理要求认证时显式传入 `admin` 或 `player`。下载及导出统一处理 Cookie 续期和网络异常，附件读回失败会保留部署阶段和题目 ID。

动态附件的每个 Flag 支持 `attachmentPath`，并要求 `attachmentType:"Local"`；路径相对 `GZCTF_WORKSPACE`。不要同时指定 fileHash。部署前检查全部文件，随后自动上传并保持 Flag/附件对应；普通 `admin_add_flags` 仍要求预先上传后的 hash。示例见 `examples/batch/plan.json`。

## 分组和审核

1. 用 `join_check` 核对开放分组。`joinableDivisions` 非空时指定 `division_name` 或 `division_id`，为空时可不指定。旧版名称分组返回 `legacy=true` 和 `divisionNames`，报名用 `division_name`。
2. 调用 `admin_participations(game_id=1)` 获取参与记录 ID。同一 MCP 会话中，可直接调用 `admin_review_participation(participation_id=8,status="Accepted")`。跨会话时补充 `game_id=1`，审核前重新获取当前组别，成功后读回校验。没有比赛信息且无法判断原组时，工具停止写入。
3. 指定 `division_id` 可以改组。纯名称分组版本支持创建、列出、按名称报名和保组审核，不支持按 ID 改组或设置分组权限。使用 ID 的版本在 `Rejected` 时清除分组。旧式直接传目标组或拒绝报名的调用仍可省略比赛信息，此时只执行一次 PUT，建议通过 `admin_participations` 核对。

用 `admin_list_divisions` 查看，`admin_save_division` 创建/更新，`admin_delete_division` 删除。保存时必须明确名称，避免上游默认空字符串改名。权限使用名称列表：`JoinGame`、`RankOverall`、`RequireReview`、`ViewChallenge`、`SubmitFlags`、`GetScore`、`GetBlood`、`AffectDynamicScore`、`All`。空列表表示全部禁止，All 包含 RequireReview；遗漏 defaultPermissions 则使用平台默认。

```json
{
  "game_id":1,
  "division":{
    "name":"Player",
    "defaultPermissions":["JoinGame","RequireReview","RankOverall","ViewChallenge","SubmitFlags","GetScore","GetBlood","AffectDynamicScore"],
    "challengeConfigs":[{"challengeId":2,"permissions":["ViewChallenge"]}]
  }
}
```

`challengeConfigs` 是完整替换列表，更新时省略则保留，`[]` 清除覆盖。邀请码更新传空字符串清除，null 或省略保留。报名示例为 `join_game(game_id=1,team_id=2,division_name="Player",invite_code="...")`。名称必须唯一，名称与 ID 同时填写时必须一致。仅 Accepted 表示通过。平台仅允许 Pending 或 Rejected 的参赛成员退赛。

## 比赛、队伍和赛务管理

`admin_update_game` 按比赛 ID 串行执行本 MCP 客户端内的读、合并、PUT 和读回，并检查本次修改字段；其他 MCP 进程或网页编辑仍需协调。三血奖励 `patch.bloodBonus={"first":100,"second":50,"third":20}` 使用千分比，100 表示加 10%；创建接口的 bloodBonus 是官方位打包整数。`admin_game_poster` 上传海报，`admin_save_notice/admin_notices/admin_delete_notice` 管理公告。选手 `notices` 支持 `count`（1–100）和 `skip`（0–300）。

队伍工具包括创建/修改、详情、邀请码查询/轮换/接受、队长转移、踢人、退出/删除和头像上传。转移/踢人需要用户 UUID。`writeup_status` 查询提交状态，PDF 提交仍使用 `submit_writeup`。`admin_events/admin_submissions/admin_instances/admin_stop_instance` 观察赛务和处理实例；删除实例和比赛会关闭本 MCP 管理的相应隧道。

`admin_export_game` 写出官方 ZIP，`admin_import_game` 上传官方 ZIP，`admin_export_records(kind="scoreboard"|"submissions"|"writeups")` 写出 XLSX 或 TAR。导出和附件下载独占创建 `workspace/downloads/` 内的文件，限制大小并返回 SHA256。已有目录须属于当前用户，拒绝链接和目录联接。macOS 和 Linux 将目录收紧到 0700，新文件为 0600。Windows 通过 ACL 限制为当前用户，若原目录授权给了其他账号，请改用新的私有工作区。

## 批量部署与清理

```json
{"game_id":1,"plan_file":"examples/batch/plan.json","state_name":"trial-1","dry_run":true}
```

调用 `admin_deploy_batch`，检查预演后同参设置 `dry_run:false`。每批至多 100 道题、10000 个本地附件引用。按顺序执行，第一次失败即停止。使用相同的 `state_name` 和原计划可跳过已完成项并恢复已记录 ID 的禁用题。保留原计划和本地附件，恢复、人工核对和清理都要验证指纹。

0.4.1 起，账本位于 `~/.gzctf-mcp/batches/`，按站点和工作区隔离。预演返回 `statePath`。请将 `GZCTF_WORKSPACE` 指向独立的内容目录，避免用整个用户主目录。账本记录创建归属、进度、题目 ID 与指纹。

升级时保留工作区内的 `.mcp-state/` 原件，同名操作会停止。先在原比赛核对已有题目和附件，未完成的题目用新的 `state_name`、已确认的 `challengeId` 和本地附件路径恢复。已完成的旧题无需重新部署。

状态文件权限 0600，原子替换；同一状态名有进程锁。进程崩溃后可能留下 `.lock` 或 `.tmp`，必须先核对原站状态，再由操作者删除残留锁/临时文件。锁仅保护同一状态文件；不同状态名、独立单题调用或其它客户端仍不能并发编辑相同题目。

账本使用 `uploadReferences` 按 `attachment`（公共附件）或 `flag:0`、`flag:1` 等清单索引记录上传归属，状态为 uploading/uploaded/binding/bound。恢复只使用属于该位置的已确认引用，多个位置使用相同内容也分别记录。

处于 creating/uploading 的不确定状态不会自动重放。核对原站后调用 `admin_batch_reconcile(state_name,key,challenge_id,uploaded_hashes,reference_slot)`：创建结果已确认时传 `uploaded_hashes:[]`；确认某一次上传已完成且尚未被绑定消费时传 `[hash]`，`reference_slot` 指定已记录位置（默认使用 uncertainSlot）。仅发现文件存在不足以证明引用可用。对 uploading 位置传 `[]` 明确表示已确认上传未发生，恢复时才允许重新上传；已绑定引用不能这样释放。绑定响应丢失时先正常恢复，读回发现同一附件就完成该位置，发现缺失则停止等待核对。完成项代表上次成功，不是持续监控原站资源是否又被修改。

`admin_batch_status` 查看进度。`admin_cleanup_batch` 默认预演。`challengeIds` 仅列出本批确认创建且尚未清理的题目，`skippedChallengeIds` 列出计划指定或人工认领的已有题目。执行删除前再次核对比赛、题目 ID、标题和类型。已有题目如需删除，单独核对后调用 `admin_delete_challenge`。

`admin_delete_file` 默认预演，实际请求可能只减少共享引用。使用 `admin_files` 和新的资产 URL 复核。

清理在 DELETE 前保存 deleting。若删除已生效但响应丢失，再次调用时先确认管理员可访问原比赛，读取完整题目列表；已确认不存在的 deleting 条目会记为 deleted 后继续清理。权限失败或比赛不存在会停止，不能把所有 404 都当作成功。

## 错误

MCP isError 的文本包含 `httpStatus`、脱敏限长的 `title`、`nextStep`、`retryable` 和 `automaticRetry=false`。仅当状态与 HTTP 码一致或属于已知业务标识，并且不含请求敏感值时，才返回 `businessStatus`。认证错误还提示 `nextTool`。429 的 Retry-After 只接受数字。网络错误提示写入结果不确定，部署另外返回 completed=false、失败阶段及资源清单。
