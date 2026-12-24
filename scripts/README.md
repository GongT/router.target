# 虚拟机开发环境

[`router-lab`](./router-lab) 管理本地 libvirt/KVM 实验环境：一个
`isp`、`dev-router`、多个 `client-N` 和隔离网络。Python 入口使用项目的
Poetry 环境；修改主机网络、子卷或虚拟机需要 root 权限。

## 根文件系统

仓库所在文件系统必须是 Btrfs，并且 `.development/` 下有足够空间：

```text
.development/
├── dnf-root/                # 持久、可写的 DNF 安装子卷，但运行时完全不需要
├── dnf-root.json            # DNF 安装层的发行版和软件包清单
├── base-root/               # 初始化完成后的只读快照
├── roots/<name>/            # 每台 VM 的独立、可写根子卷
├── boot/                    # 按主机内核版本生成的 initramfs
├── ssh-client/              # SSH 登录密钥
└── ssh-hostkeys/            # 共享来宾 SSH 主机密钥，作用不大
```

`rootfs build` 先将 [`guest-packages.lst`](./guest-packages.lst) 安装到
`dnf-root`，然后从其创建可写快照、执行来宾通用初始化及
[`sysroot/`](./sysroot/) 中的 `post-install-script.sh`，最后将快照设为只读
并发布为 `base-root`。再次构建会保留并更新 DNF 层，只替换初始化快照，
不会改变或删除已有虚拟机根目录。构建过程中临时绑定 `/dev`、`/proc` 和
`/sys`；操作在私有 mount namespace 中执行，失败时会清理挂载。
安装软件包时会临时遮蔽来宾视角中的 SELinux 控制文件，防止 FreeRADIUS
安装脚本改变主机 SELinux 开关。

DNF 安装使用主机 DNF5 配置和 `/var/cache/libdnf5`。发行版版本或架构变化、
软件包清单删除条目时，构建会拒绝复用原 DNF 层；确认不再需要后由管理员
手动删除该子卷和元数据，再重新构建。工具不会自动迁移旧数据。
已有虚拟机不会自动获得新增软件包，必须重建基础快照并重新创建虚拟机根目录。

所有虚拟机共享完全相同的基础镜像，通过向其根文件系统写入各种配置实现实例的区分。

创建虚拟机时从只读基础快照派生可写子卷，并直接写入主机名、
systemd-networkd 配置和所需的挂载配置，或控制其中 systemd 单元是否启用。
来宾的整个根目录都是持久的，关机和重启不会丢弃修改。

## 启动与共享

虚拟机通过 libvirt direct kernel boot 使用**当前运行的主机内核**，根目录
通过标签 `root` 的 virtiofs 设备读写挂载。脚本使用主机 dracut 为对应
内核生成包含 virtiofs 驱动的 initramfs，并将匹配的主机内核模块复制到
每台来宾。每次启动已停止的虚拟机时重新检查主机当前内核；内核版本变化
时更新该 VM 的模块和 libvirt 定义。主机须保留当前运行内核的文件及模块。

所有虚拟机通过 virtiofs 读写挂载 [`config.yaml`](./config.yaml) 中的
`dnf_cache_share` 和 `dnf_repos_share`；创建时会生成并启用相应的 systemd
`.mount` 单元。只有 `dev-router` 额外挂载 `project_share`，libvirt 和来宾
均以只读方式挂载。来宾挂载路径与主机相同，每台 VM 都要求
`shared_memory: true`。共享目录必须存在，且宿主权限允许相应访问；多台
虚拟机共享 DNF 缓存和仓库数据，须避免并发操作产生冲突。三个共享路径
必须是互不相同的规范绝对路径。
virtiofs 使用 passthrough，来宾 UID/GID 对应主机上的文件所有权；只运行
可信来宾，并由管理员按需配置主机目录权限和 SELinux 策略。

SSH 使用独立 VSOCK socket，不监听实验网卡。构建时生成共享客户端密钥和
所有来宾共享的主机密钥，仅适用于可信本地实验环境。
`ROUTER_LAB_SSH_PRIVATE_KEY`、`ROUTER_LAB_SSH_PUBLIC_KEY` 可指定客户端
密钥；修改公钥后需要重新构建基础快照，并重新创建需要更新的 VM 根目录。

## 命令

```bash
# 构建根文件系统并创建虚拟机
./scripts/router-lab rootfs build
./scripts/router-lab rootfs status

# 创建、启动虚拟机
./scripts/router-lab vm create all
./scripts/router-lab vm start all
./scripts/router-lab vm status

# 登录虚拟机
./scripts/router-lab vm ssh dev-router
./scripts/router-lab vm ssh isp
./scripts/router-lab vm ssh client-1 -- systemctl status
./scripts/router-lab vm console client-1

# 选择 ISP 下次启动的模式（不切换当前运行模式）
sudo ./scripts/router-lab isp mode ppp

# 模拟拔出并重新连接客户端网线
./scripts/router-lab network down client-1
./scripts/router-lab network status client-1
./scripts/router-lab network up client-1
## 也可以指定路由器 LAN；默认操作其 WAN；此功能基本不需要使用
./scripts/router-lab network down dev-router --interface lan
```

`vm create` 会准备隔离网络；对已存在的定义不会覆盖。`vm delete NAME`
默认只删除定义并保留整个根子卷；即使定义已删除，也可以用
`vm delete NAME --delete-data --yes` 显式删除保留的根子卷及其中**所有**
数据。`--stop` 允许先正常关闭运行中的 VM。
要使用新快照，显式删除根目录并重新创建。多个 VM 可使用 `all`。

`vm recreate NAME` 重建已停止 VM 的定义，**并且删除其根目录**；
重新创建定义时会更新工具管理的主机名、网络和共享挂载配置。

关机超时不会强制终止虚拟机。

`prepare` 会设置一些主机系统目录的 QEMU 用户 ACL。

## 网络和前提

管理连接使用 VSOCK，不影响任何以太网连接。

### ISP 和 dev-router

`isp` 与其他虚拟机一样通过 `vm create/start/stop` 管理，`all` 包含它；
启动 `dev-router` 不会自动启动 `isp`。ISP 使用客户端的 CPU 和内存配置。

路由器 WAN 和 ISP 的 `peer` 网卡连接隔离网络 `router-lab-peer`。
ISP 的 networkd 在 `peer` 上配置 IPv4 和 IPv6 链路本地地址。
ISP 的 `upstream` 网卡桥接到 `config.yaml` 的 `upstream_bridge`
（默认 `br-lan`），使用 DHCP 和 IPv6 RA，类似客户端 LAN。
主机网桥必须已存在，且其网络须允许另一设备连接和获取地址。

新建 ISP 根目录时默认启用 `isp-ppp.target`。它依赖 `multi-user.target`，
可在 ISP 内用 `sudo systemctl isolate isp-ppp.target` 立即切换；主机上的
`router-lab isp mode ppp` 仅设置下次启动的默认 target。当前只有 `ppp`
模式，切换默认模式需要 root 权限，不会改变正在运行的服务。

此模式通过 `peer` 提供 PPPoE，公开测试账号为 `pppoe-user` /
`pppoe-pass`（切勿用于不可信网络）。PPP 使用 IPv4 地址池
`198.18.0.2-254`，DNS 和网关为 `198.18.0.1`。IPv6 使用文档地址，
通过 DHCPv6-PD 分配 `2001:db8:0:1000::/60`，用于下游分配 /64；该池
只有一个 /60，因此同一时间只支持一条需要 IPv6 的 PPP 会话。服务使用
本机回环上的 FreeRADIUS 验证测试账号，不向上游监听 RADIUS。

ISP DNS 将 `example.com` 和所有 `*.example.com` 解析到 ISP 的
`198.18.0.1`、`2001:db8:ffff::1`，其他域名通过上游 DHCP 提供的 DNS
解析。HTTP 80 端口返回请求的 Host，例如
`curl http://hello.example.com/`；HTTPS 不受支持。IPv4 流量经 ISP 的
`upstream` NAT 上网，能否连接取决于上游网络；文档 IPv6 前缀仅供实验，
不转发到上游。以太网 `peer` 本身不提供 DHCP 或 RA。

这些服务只允许来自 ISP PPP 接口的访问；上游与宿主网桥无法直接访问
实验 DNS 和 HTTP 地址。目标停止时会移除 ISP VM 内的 NAT 规则并恢复
该目标启动前的转发开关。账号、地址和 DNS 均仅适用于本地实验。

### 客户端
客户端不支持 WAN。其 LAN 会被 networkd 自动管理。

### 隔离网络
用于模拟路由器的多个背板端口，连接路由器的 LAN 和客户端的唯一网卡。
`router-lab-lan` 和 `router-lab-peer` 是 libvirt 隔离网络，不配置主机 IP、
DHCP 或外部转发；libvirt 会创建并管理对应的主机网桥。主机网络管理器或
其他主机配置仍可能给网桥配置地址或访问它们，应避免对实验网桥进行额外配置。
工具在创建和启动 VM 时定义并启动网络，不自动删除其持久定义。


### 工具
`network down/up TARGET` 分别模拟拔出/连接指定 VM 的网线，
`network status [TARGET]` 查询实时链路状态。默认选择 `dev-router` 的 WAN
和客户端的 LAN，也可用 `--interface lan` 选择 `dev-router` 的 LAN。
TARGET 可为 `all`；省略状态查询目标时默认查询全部。ISP 的两个接口不受
这些命令控制，`all` 不包含 ISP。
状态查询会显示尚未定义或未启动的 VM。
拔插网线要求所有选定的 VM 已定义、由本工具管理并处于活动状态。活动 VM 的网卡须
匹配本工具生成的 MAC 和隔离网络。批量操作先检查全部目标，
再逐个执行；执行中途失败时之前已完成的修改不会回滚。
链路修改仅作用于当前运行实例，不修改持久定义，重启 VM 后恢复默认连接。
修改链路需要 root 权限。

### 系统前提

主机需要 Fedora/DNF5、Btrfs 和 `btrfs-progs`、dracut、libvirt/KVM、
支持 virtiofs 的 QEMU 与 virtiofsd、systemd、VSOCK、`/dev/net/tun`、
OpenSSH、`unshare` 和 Poetry 项目环境。
脚本不安装主机依赖。项目共享目录和根子卷还须满足 virtiofsd、QEMU 及
SELinux 的访问要求。

运行 `poetry run python scripts/check_unused_strings.py` 可列出
`supports/strings.yaml` 中未被 Python 代码引用的消息 ID；消息必须以
`m(数字 ID, ...)` 静态调用，工具只报告结果，不修改文件。
普通信息及进度均写入标准错误，外部命令的输出仍由其自身决定。

# 对主机的影响

本项目所有持久化数据全部位于 `.development` 目录下；
所有对主机系统的修改都尽量不落盘，以便出问题后重启可以恢复原状。

尤其是对网络、防火墙的修改必须谨慎，避免对主机系统造成不可恢复的影响。
不能影响主机网络连通性，例如主机原有接口、路由和防火墙规则。

例外:
* 虚拟机、虚拟网络定义只能留在 libvirt 里，不过虚拟机不会自动启动，影响很小。
