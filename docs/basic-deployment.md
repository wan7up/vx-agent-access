# v2 自建文字服务

目标是先让一个已登录的 VX 个人号回复一个指定联系人，再逐步开放群聊、主动发言和通话。
无需安装 OpenClaw。已有旧版的用户先读[迁移与回退](#迁移与回退)。

## 准备桌面

1. 准备常开 Linux 主机、systemd、Docker、Python 3.11+ 和可持久化的数据目录。详见[设备与网络](device-and-network.md)。
2. 使用 [agent-wechat 0.14.0 桌面架构参考](https://github.com/thisnick/agent-wechat/tree/533a557a6894fefd6b5235a44221c67a53244c65)，自行准备与 CPU、数据库匹配的桌面镜像，不使用任意最新版。容器名为 `agent-wechat`，内部 API 端口 6174 仅映射到宿主机 `127.0.0.1:6274`。若参考[基础 Compose](../deploy/basic/compose.yaml)，必须显式填写镜像、私有 token 文件和 `AGENT_WECHAT_PORT=6274`，核对权限、持久卷和桌面入口。已有真实数据不要换卷、覆盖 token 或直接重建。
3. 通过私有桌面完成扫码登录，保留登录态。容器内需要 X11、AT-SPI、Python GI 的 Atspi 绑定、`xdotool`、`xclip` 与 `timeout`；`docker exec` 要能访问同一用户的显示器和 D-Bus。普通 REST 镜像不一定满足要求。可参考[桌面重建说明](../deploy/desktop-rebuild/README.md)。
4. 在主机上用本机 token 作 Bearer 认证，私下核对 `GET /api/status/auth` 的 `status=logged_in` 与 `loggedInUser`，以及 `GET /api/chats?limit=500` 的 `id`、`name`。用已有聊天测试，要求 `GET /api/messages/{URL编码的聊天ID}?limit=40` 非空、`localId` 在同一聊天内递增。不要把响应或 token 发到公开 issue。

## 选择文字后端

| 后端 | 接入方式 |
| --- | --- |
| 兼容 Chat Completions 的模型或 Agent 网关 | 配置 `base`、`key`、`model`，先用 `--check` 验证 |
| 自有 Agent 只有消息回调、专用 SDK 或其他协议 | 增加适配器，或替换 [Worker.model](../services/headmao.py)；不必改变桌面发送逻辑 |
| 已有 OpenClaw 工具、文件和渠道插件 | 可留在[旧版路线](openclaw-legacy.md)，不要同时开启两个写入端 |

服务以 Bearer 认证向 `{base}/chat/completions` 发 POST，`base` 不带结尾斜线。请求包含 `model`、`stream: false` 和两条 `messages`：系统人设及规则、包含近期对话和当前消息的 JSON 字符串。图片需要后端支持 `text` 与 `image_url` 数据 URI。返回示例：

```json
{"choices":[{"message":{"content":"收到。"}}]}
```

只接受非空文字回复，不执行工具调用。主动插话可返回 `NO_REPLY`。后端应按单次请求处理，默认没有发送稳定的会话 ID；有状态网关不要把不同聊天合并成一个默认会话。按需在适配层增加隔离。遇到部分临时错误会重试一次，不要把有副作用的工具直接绑到推理请求。服务不跟随重定向，也不读取系统 HTTP 代理环境变量。明确搜索请求会把关键词发送到 DuckDuckGo；近期对话、图片和匹配记忆可能发往配置的后端。

## 私有配置

在仓库根目录运行，以下是新装示例。需要管理员权限和对 Docker 的访问权；先审查代码，勿在多人共用的 Docker 主机上直接照搬。

```bash
sudo install -d -m 700 /opt/headmao /etc/headmao
sudo install -m 700 services/headmao.py services/headmao_desktop.py /opt/headmao/
sudo install -m 700 scripts/wechat-group-call.py /opt/headmao/wechat-group-call
sudo install -m 644 deploy/headmao/headmao.service /etc/systemd/system/
sudo systemctl daemon-reload
if ! sudo test -e /etc/headmao/config.json; then
  sudo install -m 600 deploy/headmao/config.example.json /etc/headmao/config.json
fi
sudoedit /etc/headmao/config.json
```

按[样例](../deploy/headmao/config.example.json)替换占位符，不把真实配置放进 Git：

- `account` 是登录账号 ID，`token` 是桌面 API token，`key` 才是模型密钥。优先使用可信的 HTTPS 模型接口。
- `dm` 和 `groups` 是允许的聊天 ID 数组，至少保留一个聊天；不用的设为 `[]`。首测建议只留一个私聊。同步替换 `names` 中的键和准确显示名，不能重名。改名后先核对 ID。
- `name` 是被 @ 的显示名，`persona` 是通用人设。可选 `friends_chat` 只填一个允许的群 ID；`friends` 仅作为该群的额外背景，不要把私人资料写进通用人设。
- `proactive` 仅填愿意启用低频插话的群 ID。明确 @ 不受插话冷却限制。
- `members` 初始为空，不会拨出。完成[语音验收](voice-deployment.md)后才设置，例如 `{"示例成员":["示例别名"]}`。映射对所有允许的群生效，不是逐群通讯录。不要让两个成员共用同一别名。

## 启动与验收

```bash
sudo python3 -I /opt/headmao/headmao.py --check
```

此命令验证当前账号、每个聊天的读取和一次要求返回 OK 的模型请求，消耗一次模型调用，不发送 VX 消息。失败先排查，不要启用。确认没有旧发送端后运行：

```bash
sudo systemctl enable --now headmao.service
sudo journalctl -u headmao.service -n 40 --no-pager
```

等首次轮询为各聊天建立基线，再从手机发两条不同的私聊，接着验证群内 @、非白名单不回复、连续追问和通话后补处理。真实手机收到正确内容、正确会话出现 `receipt=confirmed` 才算通过；`pending` 或 `unconfirmed` 不是成功，也不能据此盲目重发。日志聊天序号从 0 开始，先私聊后群聊。

可以试“记住：我喜欢咖啡”。同一聊天、同一发言人的显式记忆写入本机 SQLite，不按条数淘汰，每次直接答复最多选取 12 条。只有明确要求“忘记：我喜欢咖啡”并匹配原文才删除该笔记，不改 VX 历史。近期聊天窗口和小智语音不是这份记忆。详见[处理规则](../deploy/headmao/README.md)。

## 迁移与回退

1. 等待通话和待发任务结束，私下备份配置、桌面卷及原服务状态。已有独立服务还要备份 `/var/lib/headmao/state.sqlite`。不要把备份放进仓库。
2. 参照样例手动转移白名单、人设和后端设置；不会自动导入旧会话。新服务不用旧缓存代理。若旧渠道还服务其他用户，只停 VX 渠道及其主动观察器，不要直接停止整个 Gateway。
3. 只读检查通过后再切换唯一发送端。保留旧服务文件直到真实私聊、群聊、双向通话与持续运行验证完成。
4. 回退先 `sudo systemctl disable --now headmao.service`，确认进程退出后，按备份恢复旧缓存、渠道及原本启用的服务。不要回滚聊天游标触发重放。无需更换桌面账号或重建容器。
