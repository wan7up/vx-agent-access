# 同机 OpenWrt 出口：为什么需要 macvlan shim

这是一种实机部署记录，不是 VX 或小智的安装前提。旧模板中的
`hermes-openwrt-route.service` 是宿主机自建的路由初始化单元。
名字沿用早期部署，**它不运行 Hermes Agent，也不负责转发语音**。
v2.0.0 移除的是公开模板对这个本地单元的硬依赖，没有停用原机器上的路由。

如果主机本来就能访问所需后端，或网关是另一台物理设备，通常不需要这套配置。
下文仅讨论同机 Linux Docker macvlan、IPv4 和宿主机发起的连接。

## 流量从哪里走

示例使用文档保留地址，不是可直接复制的网络配置。

```mermaid
flowchart TD
    APP["宿主机：文字服务 / 小智 Bridge"] --> RT{"Linux IPv4 路由表"}
    RT -->|"本机桌面 API"| LO["127.0.0.1:6274"]
    RT -->|"同网段管理与指定例外"| NIC["物理网卡 eth0 · 192.0.2.10"]
    RT -->|"默认出口"| SHIM["宿主虚拟网卡 shim · 192.0.2.30"]
    SHIM -->|"同一 eth0 上的 macvlan bridge"| OW["OpenWrt 容器 · 192.0.2.20"]
    OW --> RULE{"OpenClash 按规则选路"}
    RULE -->|"直连或代理节点"| UP["上游网关 · 192.0.2.1"]
    NIC --> UP
```

OpenWrt 容器有独立的局域网地址，但和宿主机共用一块物理网卡。
Linux 的 macvlan 隔离使宿主机不能直接通过父接口访问这个容器。
所以其他 LAN 设备能访问软路由，不代表宿主机也能把它当网关。
解决办法是在宿主机的同一父接口上增加一个同级 macvlan 接口，取名 `shim`，
使用 bridge 模式和一个独立地址。这个地址要从 DHCP 和容器地址池中预留，
不是第三台设备。参见 [Docker macvlan 文档](https://docs.docker.com/engine/network/drivers/macvlan/)。

## 路由选择

两块宿主接口都在同一网段，关键是**先单独指定去网关的路径，再让它承担默认出口**。
下面是简化后的目标状态，不是安装命令。

| 目标 | 下一跳和接口 | 示例优先级 | 用途 |
| --- | --- | --- | --- |
| `192.0.2.20/32` | 直连 shim，源地址 `192.0.2.30` | 10 | 去同机 OpenWrt，不走父接口 |
| `192.0.2.0/24` | 直连 eth0，源地址 `192.0.2.10` | 100 | 保留 LAN 管理；shim 的同网段路由使用更高 metric |
| 指定 DNS、NTP 地址各自的 `/32` | 经 `192.0.2.1` 走 eth0 | 20 或 50 | 只对选定目的地址直连 |
| `0.0.0.0/0` | 经 `192.0.2.20` 走 shim | 50 | 宿主机默认出口 |
| `0.0.0.0/0` | 经 `192.0.2.1` 走 eth0 | 200 | 保留另一条默认路由 |

在同一路由表内先比较前缀长度，再比较同前缀路由的 metric，数值小的优先。
因此 `/32` 比 `/24` 更具体，后者又优先于默认路由。主路由的 metric 较高，
**不代表代理失联时会自动切换**：只要优先路由还在，内核仍可能选它。

宿主机把包交给 OpenWrt，之后是否代理由 OpenClash 规则决定。OpenWrt 自己的
默认出口仍指向上游网关。VX 桌面容器有自己的网络命名空间，不能把宿主机的
查询结果直接当作所有容器、IPv6 或每个域名实际使用代理的证据。

## 开机与恢复

原部署分三层维护状态：

1. **NetworkManager** 持久化物理网卡和 shim 的地址、父接口、网关主机路由和默认路由。
2. **systemd oneshot** 在网络初始化后执行脚本，检查 shim、补齐路由、禁用 IPv4 ICMP 重定向，并设置指定解析器的直连路径。另一个单元处理特定授时服务器。这里曾遇到软路由 DNS 监听失败，所以将解析器单独处理；不是所有网络都应直连 DNS。新部署先确定谁管理 `/etc/resolv.conf`，不要照搬覆盖行为。
3. **NetworkManager dispatcher** 收到 eth0 或 shim 的 `up`、`dhcp4-change` 时异步重启初始化单元。它不是定时健康检查。原服务设置 `RemainAfterExit=yes`，正常完成是 `active (exited)`，不需要常驻进程；没有 `ExecStop`，停止服务也不会自动清除路由。

这解释了为什么单看服务状态容易误判：NetworkManager 可能已经装好了默认路由，
脚本却没有执行；反过来，脚本成功也不保证 Docker 内部的 OpenWrt、DNS 或小智已就绪。

## 小智为何曾经依赖它

原主机给设备激活、来电监听、每通电话的 Bridge 模板加了两条依赖：

```ini
[Unit]
Requires=hermes-openwrt-route.service
After=hermes-openwrt-route.service
```

`Requires` 将该单元拉入启动事务，`After` 规定启动顺序。两者组合后，路由单元启动失败会阻止依赖方启动。
显式停止或重启它也可能连带影响监听或正在通话的 Bridge；网络事件触发的重启同样要考虑。
它不是每通电话都重新创建网卡，更不是小智的鉴权接口。

公开模板只要求通用网络和相应运行环境。确有同样需求且已部署本地路由单元时，
可以通过本机 systemd drop-in 恢复上述约束，分别放在以下目录的 `host-route.conf`：

- `/etc/systemd/system/xiaozhi-device-activation.service.d/`
- `/etc/systemd/system/agent-wechat-incoming-call-xiaozhi.service.d/`
- `/etc/systemd/system/xiaozhi-vx-bridge@.service.d/`

文字服务本身没有这一硬依赖，但访问模型时同样受系统选路影响。
如果仅想保证启动顺序又不希望重启传播，应先评估 `Wants=` 与 `After=`；
不要在通话期间修改。参考 [systemd 单元依赖](https://www.freedesktop.org/software/systemd/man/257/systemd.unit.html)
和 [NetworkManager dispatcher 事件](https://networkmanager.dev/docs/api/latest/NetworkManager-dispatcher.html)。

## 只读排查

把示例目标换成本机实际地址。以下命令查状态和内核选路，不会修改网络或拨号。

```sh
ip -d link show shim
ip -4 rule show
ip -4 route show table main
ip -4 route get 192.0.2.20
ip -4 route get 192.0.2.1
ip -4 route get 203.0.113.10
cat /etc/resolv.conf
systemctl show hermes-openwrt-route.service -p ActiveState -p SubState -p Result
systemctl show agent-wechat-incoming-call-xiaozhi.service -p Requires -p After
systemctl cat xiaozhi-vx-bridge@.service
```

先核对软路由走 shim、上游网关走 eth0、普通外部目标经软路由，再检查指定 DNS 和 NTP
例外。最后分别验证解析、模型请求、小智建链和真实双向音频。
`ip route get` 不发送业务请求，不能证明代理或通话可用。

**迁移或回退前**保留不依赖 shim 的管理通道和本地控制台，备份网络配置、
dispatcher、路由脚本、DNS 管理方式、容器网络及服务覆盖文件。
不要从唯一的远程 SSH 会话直接切换默认网关。恢复时先确保物理 LAN 可管理，
再核对软路由、shim、例外路由和应用依赖，不能把停止 oneshot 当成回退。
