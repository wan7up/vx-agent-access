# vx agent接入

让 **VX 个人号** 在 Linux 桌面上回复私聊、参与群聊，也可以通过小智接听和发起语音通话。

**v2.1.0：部署 Skill + 参考实现 + 技术档案。** 文字使用独立轻量服务，不需要 OpenClaw。提供兼容 Chat Completions 接口的模型或 Agent 可以直接接入；其他协议需要适配。

## 交给你的 Agent

把下面这段话发给能读取 GitHub 的 Agent，无需先安装 Skill：

> 请阅读 https://github.com/wan7up/vx-agent-access 根目录的 SKILL.md，参考同一版本的源码和文档，帮我在常开的 Linux 设备上接入 VX 个人号。先只读评估设备、现有服务和网络，给出改动范围及回退方案，等我确认再部署。先验收私聊和群内 @，再按需接入小智语音。需要扫码、绑定或真实通话时请让我配合。

只想做文字，可以加一句“只做文字，不装语音”。已有部署可以改为“只排查当前问题，不重装”。若 Agent 不能访问 GitHub，下载仓库并让它打开本地 [SKILL.md](SKILL.md)。没有目标机权限时，它只能根据你提供的信息出方案。

支持本地 Skill 的工具可按其约定加载整个 `vx-agent-access/` 目录，保留文档、源码和模板的相对路径。支持显式调用时可使用 `$vx-agent-access`。不要在聊天中粘贴密钥或登录数据。

## 自己搭建

[从零配置文字](docs/basic-deployment.md) · [接入小智通话](docs/voice-deployment.md) · [从 OpenClaw 迁移](docs/basic-deployment.md#迁移与回退) · [版本变化](CHANGELOG.md)

这是一份从实际部署整理出的**实现流程参考**，附连接代码、配置样例、测试和故障边界。不是官方机器人接口，不是企业账号方案，也不是一键安装包。

## 能实现什么

| 场景 | 实现方式 | 前提与边界 |
| --- | --- | --- |
| 私聊 AI 助手 | 允许的联系人发消息，服务读取上下文并调用文字后端 | 本地人设与显式长期记忆，按聊天及发言人隔离 |
| 群内问答 | 在指定群里 `@` 机器人，回复问题 | 群白名单；默认需要 mention |
| 群内低频主动发言 | 自建服务按群启用，模型可以选择沉默 | 首次部署建议关闭；有冷却和每日次数上限 |
| 图片和搜索 | 图片可交给多模态后端，明确搜索请求可附联网摘要 | 不自动执行模型生成的工具调用、文件操作或命令 |
| 语音接听 | 成员拨打机器人，接听后转发双向音频 | 当前来电窗口不能可靠区分群；不保证按群限制接听 |
| 文字指令拨号 | 在可信群里明确 @ 并指定成员 | 本机按规则校验指令、群与唯一成员，不由模型决定拨号 |
| 语音角色聊天 | 当前由小智后台设置角色、语言和声音 | 文字与语音上下文独立，不天然共享群聊记忆 |

当前语音后端是**小智**，不是 ChatGPT 网页 Voice。曾经实现过的
**Codex CLI Realtime / GPT Voice** 保留在 [Codex Voice 归档](archive/codex-voice/README.md)，可研究，但不作为当前默认安装路径。

## 所需设备

| 项目 | 需求 |
| --- | --- |
| 长期开机主机 | Linux，建议 Debian/Ubuntu/Armbian 类 systemd 环境；已有 ARM64 Armbian 实机记录 |
| 架构与资源 | Linux VX 包、容器和依赖必须匹配 CPU 架构；4 GB 内存是规划下限，建议 8 GB 或更多，非最低配置保证 |
| 存储 | 为容器、账号数据、Agent 会话和备份预留持久存储；建议从 20 GB 可用空间规划 |
| 容器环境 | Docker、Compose；容器内运行图形桌面、AT-SPI 和 PulseAudio |
| 账号 | 可扫码登录的 VX 个人号；文字模型服务凭据；语音版另需绑定一个小智虚拟设备 |
| 网络 | 主机需持续访问 VX、文字模型、软件源及语音服务；访问不到的服务需可用代理 |
| 测试端 | 手机上的 VX，用于真实私聊、群聊和通话验收 |
| 管理方式 | SSH，以及登录或异常处理时可用的私有桌面访问方式 |

不需要专门的小智硬件、实体麦克风或音箱：语音通过容器内虚拟音频设备转发。
完整部署在 Linux 后，Mac 不参与运行，可以关机。

详细条件与网络检查见 [设备与网络](docs/device-and-network.md)。以上资源数值是部署规划建议，不是已经验证的性能门槛。

## 核心架构

```mermaid
flowchart LR
    USER["手机 VX：私聊 / 群聊 / 语音通话"] <--> DESKTOP["Linux 容器：VX 桌面客户端"]
    DESKTOP -->|"消息读取"| API["agent-wechat 桌面版 API"]
    API -->|"本机认证 REST"| TEXT["自建文字服务：白名单、上下文、记忆"]
    TEXT <-->|"Chat Completions"| AGENT["兼容的模型或 Agent"]
    TEXT -->|"校验窗口后发送或拨号"| DESKTOP
    DESKTOP <-->|"PulseAudio：通话播放流 / 虚拟麦克风"| BRIDGE["小智音频 Bridge"]
    BRIDGE <-->|"设备 WebSocket + Opus"| XIAOZHI["小智语音服务"]
```

关键参考是 [thisnick/agent-wechat](https://github.com/thisnick/agent-wechat)：
本仓库使用其 **0.14.0 桌面架构**，不是任意最新版。读取消息主要走数据库；
打开聊天、发送、拨号和接听仍涉及桌面控件，不是纯后台协议机器人。

文字服务使用 Python 3.11+ 标准库和 SQLite，不需要 OpenClaw、额外缓存代理或独立主动观察器。
当前小智链路不需要 Codex CLI、Codex 桌面版或 WebRTC；这些属于归档中的旧 GPT Voice 后端。

## 实现流程

按下面顺序逐层搭建，每一步都通过再继续：

1. **准备 Linux 与网络**：确认架构、Docker、持久存储和各服务网络可达。
2. **运行 VX 客户端**：使用匹配的桌面容器，扫码登录，验证本机 API 认证和非空聊天列表。
3. **选择文字后端**：用[私有配置样例](deploy/headmao/config.example.json)填写接口、模型、人设与白名单。
4. **接入自建文字服务**：先做只读检查，再启动唯一的文字发送服务。初次启动建立基线，不补回历史消息。
5. **真实文字验收**：手机发私聊、群内 `@` 后收到回复，再验证容器重启后的恢复。
6. **按需增加小智语音**：注册一个虚拟设备，分别验证设备建链、音频采集和虚拟麦克风注入。
7. **接入通话控制**：先手动通话验证双向音频，再启用自动接听及文字指令拨号。
8. **长期观察与回退**：确认挂断清理、登录态持久化和真实重启恢复，保留匹配的镜像、二进制与数据卷。

基础文字步骤见 [基础文字部署](docs/basic-deployment.md)，语音步骤见
[小智语音接入](docs/voice-deployment.md)，原理和故障边界见
[系统原理](docs/how-it-works.md)。

```bash
git clone https://github.com/wan7up/vx-agent-access.git
cd vx-agent-access
```

`scripts/configure-env.sh`、`scripts/install-services.sh` 和 `scripts/doctor.sh`
属于[旧版 OpenClaw 路线](docs/openclaw-legacy.md)，不是 v2 安装入口。两套文字服务不能同时发送。

## 文档与代码

| 入口 | 内容 |
| --- | --- |
| [设备与网络](docs/device-and-network.md) | 主机、账号、代理、端口和联网条件 |
| [同机 OpenWrt 出口](docs/host-routing.md) | macvlan shim 原理、默认路由、DNS 例外与小智服务依赖（可选） |
| [基础文字部署](docs/basic-deployment.md) | VX 容器、自建服务、后端接口、记忆与收发验证 |
| [小智语音接入](docs/voice-deployment.md) | 虚拟设备、音频桥接、来电/拨号和验收顺序 |
| [系统原理](docs/how-it-works.md) | 数据库、桌面自动化、Agent 与两种语音后端的职责 |
| [项目范围](docs/project-positioning.md) | 能力、限制与适用场景 |
| [兼容性与回退](docs/compatibility-and-recovery.md) | 已验证范围、已知风险、验收与回退原则 |
| [仓库整合记录](docs/repository-consolidation.md) | 两个旧仓库与统一仓库的关系 |
| [Codex Voice 归档](archive/codex-voice/README.md) | 历史 GPT Voice / WebRTC 实现与资料 |

`components/` 是小智 Bridge 和共享音频模块；[文字服务](services/headmao.py)
与[桌面发送校验](services/headmao_desktop.py)位于 `services/`；`deploy/` 是部署参考；`tests/` 是回归测试。
`deploy/desktop-rebuild/` 是桌面环境重建参考，需要自行提供匹配的基础镜像、
二进制和数据卷，**不是供新主机直接执行的 Compose**。

实机验证范围：ARM64 Armbian 上的 v2 私聊、群内 @ 和主动发言已有匹配发送记录；
小智双向通话在此前版本实测过。本次未重新拨号，也未验证所有后端或全新主机部署。

## 安全与限制

- 非 VX、OpenClaw、小智或 OpenAI 官方项目；账号自动化存在兼容性和账号风险。
- 只在自己控制并获得参与者同意的账号、联系人和群中使用。
- API 与缓存只监听 loopback，不公开暴露控制接口。
- token、登录态、设备身份、聊天记录和备份不提交 Git；私有仓库也不能代替凭据保护。
- 文字与语音会把相应内容送至各自的云服务，需理解所选服务的隐私与数据政策。
- 同时只允许一通语音；自动接听无法可靠按群分流，首次部署应使用专门测试号。
- 读取成功、服务 active 或 WebSocket 在线都不等于可用，必须验收真实收发和双向音频。
- 上游客户端、插件或 API 升级前先备份并重新验收；不要混搭不同数据库版本的二进制和数据卷。

本仓库自行编写的代码和文档采用 [MIT License](LICENSE)。第三方组件遵循各自许可与服务条款。
