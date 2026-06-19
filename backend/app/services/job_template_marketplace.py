"""作业模板市场：内置默认目录 + 数据库可配置。"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy.orm import Session, joinedload

from app.models import JobMarketplaceCategory, JobMarketplaceTemplate


@dataclass(frozen=True)
class MarketplaceTemplate:
    key: str
    name: str
    category: str
    category_label: str
    description: str
    script: str
    timeout_seconds: int = 120
    tags: tuple[str, ...] = ()


CATEGORY_LABELS: dict[str, str] = {
    "inspect": "巡检",
    "maintain": "维护",
    "docker": "Docker",
    "network": "网络",
    "service": "服务",
    "security": "安全",
    "database": "数据库",
}


MARKETPLACE_TEMPLATES: tuple[MarketplaceTemplate, ...] = (
    MarketplaceTemplate(
        key="inspect-resources",
        name="主机资源巡检",
        category="inspect",
        category_label="巡检",
        description="查看负载、内存、磁盘与 inode 使用情况",
        timeout_seconds=120,
        tags=("linux", "巡检", "资源"),
        script="""#!/bin/bash
set -e
echo "=== 系统负载 ==="
uptime
echo
echo "=== 内存 ==="
free -h
echo
echo "=== 磁盘 ==="
df -hT
echo
echo "=== Inode ==="
df -i
""",
    ),
    MarketplaceTemplate(
        key="inspect-top-process",
        name="CPU/内存 Top 进程",
        category="inspect",
        category_label="巡检",
        description="列出 CPU 与内存占用最高的进程",
        timeout_seconds=120,
        tags=("linux", "进程"),
        script="""#!/bin/bash
echo "=== CPU Top 10 ==="
ps aux --sort=-%cpu | head -n 11
echo
echo "=== 内存 Top 10 ==="
ps aux --sort=-%mem | head -n 11
""",
    ),
    MarketplaceTemplate(
        key="inspect-disk-large",
        name="大目录排查",
        category="inspect",
        category_label="巡检",
        description="扫描根目录下占用空间最大的目录（深度 2）",
        timeout_seconds=300,
        tags=("linux", "磁盘"),
        script="""#!/bin/bash
echo "=== / 下 Top 20 目录（深度 2）==="
du -xh / --max-depth=2 2>/dev/null | sort -hr | head -n 20
""",
    ),
    MarketplaceTemplate(
        key="inspect-listening-ports",
        name="监听端口检查",
        category="network",
        category_label="网络",
        description="列出 TCP/UDP 监听端口及对应进程",
        timeout_seconds=120,
        tags=("linux", "网络", "安全"),
        script="""#!/bin/bash
echo "=== TCP 监听 ==="
ss -tlnp 2>/dev/null || netstat -tlnp
echo
echo "=== UDP 监听 ==="
ss -ulnp 2>/dev/null || netstat -ulnp
""",
    ),
    MarketplaceTemplate(
        key="inspect-time-sync",
        name="时间同步状态",
        category="inspect",
        category_label="巡检",
        description="检查系统时间与 NTP/chrony 同步状态",
        timeout_seconds=60,
        tags=("linux", "时间"),
        script="""#!/bin/bash
echo "=== 当前时间 ==="
date -R
echo
if command -v timedatectl >/dev/null 2>&1; then
  timedatectl status
elif command -v chronyc >/dev/null 2>&1; then
  chronyc tracking
else
  echo "未检测到 timedatectl/chronyc"
fi
""",
    ),
    MarketplaceTemplate(
        key="maintain-clean-journal",
        name="清理 systemd 日志",
        category="maintain",
        category_label="维护",
        description="保留最近 7 天 journal 日志并显示释放空间",
        timeout_seconds=180,
        tags=("linux", "日志", "清理"),
        script="""#!/bin/bash
set -e
echo "清理前磁盘:"
df -h /var/log 2>/dev/null || df -h /
echo
journalctl --vacuum-time=7d
echo
echo "清理后磁盘:"
df -h /var/log 2>/dev/null || df -h /
""",
    ),
    MarketplaceTemplate(
        key="maintain-clean-tmp",
        name="清理临时文件",
        category="maintain",
        category_label="维护",
        description="删除 /tmp 下超过 7 天未访问的文件（不递归删目录）",
        timeout_seconds=180,
        tags=("linux", "清理"),
        script="""#!/bin/bash
set -e
echo "清理 /tmp 下 7 天前的文件..."
find /tmp -type f -atime +7 -print -delete 2>/dev/null | head -n 50
echo "完成"
""",
    ),
    MarketplaceTemplate(
        key="maintain-rotate-logs",
        name="应用日志压缩归档",
        category="maintain",
        category_label="维护",
        description="压缩 /var/log 下超过 14 天的 *.log 为 .gz（需 root）",
        timeout_seconds=300,
        tags=("linux", "日志"),
        script="""#!/bin/bash
set -e
echo "查找 /var/log 下超过 14 天的 .log 文件..."
find /var/log -type f -name '*.log' -mtime +14 -print 2>/dev/null | while read -r f; do
  gzip -f "$f" && echo "compressed: $f"
done
echo "完成"
""",
    ),
    MarketplaceTemplate(
        key="docker-status",
        name="Docker 运行状态",
        category="docker",
        category_label="Docker",
        description="查看 Docker 版本、容器列表与磁盘占用",
        timeout_seconds=120,
        tags=("docker", "巡检"),
        script="""#!/bin/bash
set -e
docker version --format '{{.Server.Version}}' 2>/dev/null || docker --version
echo
echo "=== 运行中容器 ==="
docker ps --format 'table {{.Names}}\\t{{.Status}}\\t{{.Ports}}'
echo
echo "=== 磁盘占用 ==="
docker system df
""",
    ),
    MarketplaceTemplate(
        key="docker-prune",
        name="Docker 资源清理",
        category="docker",
        category_label="Docker",
        description="清理已停止容器、无用网络与 dangling 镜像（不删未使用卷）",
        timeout_seconds=300,
        tags=("docker", "清理"),
        script="""#!/bin/bash
set -e
echo "清理前:"
docker system df
echo
docker system prune -f
echo
echo "清理后:"
docker system df
""",
    ),
    MarketplaceTemplate(
        key="docker-restart-all",
        name="重启所有运行中容器",
        category="docker",
        category_label="Docker",
        description="依次 restart 当前运行中的容器（短暂中断服务）",
        timeout_seconds=600,
        tags=("docker", "重启"),
        script="""#!/bin/bash
set -e
ids=$(docker ps -q)
if [ -z "$ids" ]; then
  echo "无运行中容器"
  exit 0
fi
for id in $ids; do
  name=$(docker inspect --format '{{.Name}}' "$id" | sed 's|^/||')
  echo "restarting $name ..."
  docker restart "$id"
done
echo "完成"
""",
    ),
    MarketplaceTemplate(
        key="service-nginx-test-reload",
        name="Nginx 检测并重载",
        category="service",
        category_label="服务",
        description="nginx -t 通过后 reload（systemd 或 nginx 命令）",
        timeout_seconds=120,
        tags=("nginx", "服务"),
        script="""#!/bin/bash
set -e
if command -v nginx >/dev/null 2>&1; then
  nginx -t
  if command -v systemctl >/dev/null 2>&1; then
    systemctl reload nginx
  else
    nginx -s reload
  fi
  echo "Nginx 已重载"
else
  echo "未安装 nginx"
  exit 1
fi
""",
    ),
    MarketplaceTemplate(
        key="service-systemd-failed",
        name="失败 systemd 单元",
        category="service",
        category_label="服务",
        description="列出 failed 状态的 systemd 服务单元",
        timeout_seconds=60,
        tags=("systemd", "巡检"),
        script="""#!/bin/bash
if ! command -v systemctl >/dev/null 2>&1; then
  echo "非 systemd 系统"
  exit 0
fi
systemctl --failed --no-pager
""",
    ),
    MarketplaceTemplate(
        key="network-connectivity",
        name="外网连通性探测",
        category="network",
        category_label="网络",
        description="ping 公共 DNS 并尝试 HTTPS 连通（需出网）",
        timeout_seconds=60,
        tags=("网络", "探测"),
        script="""#!/bin/bash
set -e
for host in 223.5.5.5 8.8.8.8; do
  echo -n "ping $host: "
  ping -c 2 -W 2 "$host" >/dev/null && echo OK || echo FAIL
done
echo -n "curl https://www.baidu.com: "
curl -fsS -o /dev/null -m 5 https://www.baidu.com && echo OK || echo FAIL
""",
    ),
    MarketplaceTemplate(
        key="inspect-kernel-msg",
        name="内核/系统最近告警",
        category="inspect",
        category_label="巡检",
        description="查看 dmesg 与 journal 最近 error 级别日志",
        timeout_seconds=120,
        tags=("linux", "日志", "告警"),
        script="""#!/bin/bash
echo "=== dmesg 最近 30 行 ==="
dmesg -T 2>/dev/null | tail -n 30 || dmesg | tail -n 30
echo
echo "=== journal ERR 最近 20 条 ==="
journalctl -p err -n 20 --no-pager 2>/dev/null || echo "journalctl 不可用"
""",
    ),
    MarketplaceTemplate(
        key="inspect-system-info",
        name="系统基础信息",
        category="inspect",
        category_label="巡检",
        description="内核、发行版、运行时间与最后启动时间",
        timeout_seconds=60,
        tags=("linux", "巡检"),
        script="""#!/bin/bash
echo "=== 内核 ==="
uname -a
echo
echo "=== 发行版 ==="
cat /etc/os-release 2>/dev/null | head -n 6 || lsb_release -a 2>/dev/null || echo "未知"
echo
echo "=== 运行时间 ==="
uptime
echo
if command -v systemd-analyze >/dev/null 2>&1; then
  echo "=== 启动耗时 ==="
  systemd-analyze time 2>/dev/null || true
fi
""",
    ),
    MarketplaceTemplate(
        key="inspect-memory-detail",
        name="内存与 Swap 详情",
        category="inspect",
        category_label="巡检",
        description="查看内存、Swap 与 /proc/meminfo 关键指标",
        timeout_seconds=60,
        tags=("linux", "内存"),
        script="""#!/bin/bash
echo "=== free -h ==="
free -h
echo
echo "=== meminfo 摘要 ==="
grep -E '^(MemTotal|MemFree|MemAvailable|Buffers|Cached|SwapTotal|SwapFree):' /proc/meminfo 2>/dev/null || true
echo
echo "=== vmstat ==="
vmstat -s 2>/dev/null | head -n 12 || echo "vmstat 不可用"
""",
    ),
    MarketplaceTemplate(
        key="inspect-inode-pressure",
        name="Inode 高占用分区",
        category="inspect",
        category_label="巡检",
        description="列出 inode 使用率超过 80% 的文件系统",
        timeout_seconds=60,
        tags=("linux", "磁盘"),
        script="""#!/bin/bash
echo "=== Inode 使用率 > 80% ==="
df -iP | awk 'NR==1 {print; next} {gsub(/%/,"",$5); if ($5+0 >= 80) print}'
count=$(df -iP | awk 'NR>1 {gsub(/%/,"",$5); if ($5+0 >= 80) c++} END {print c+0}')
echo
echo "共 ${count} 个分区 inode 偏高"
""",
    ),
    MarketplaceTemplate(
        key="inspect-crontab",
        name="定时任务清单",
        category="inspect",
        category_label="巡检",
        description="列出 root crontab 与 /etc/cron.* 配置",
        timeout_seconds=60,
        tags=("linux", "cron"),
        script="""#!/bin/bash
echo "=== root crontab ==="
crontab -l -u root 2>/dev/null || echo "(空或无权限)"
echo
for d in /etc/cron.d /etc/cron.daily /etc/cron.hourly /etc/cron.weekly; do
  if [ -d "$d" ]; then
    echo "=== $d ==="
    ls -la "$d" 2>/dev/null | head -n 20
    echo
  fi
done
""",
    ),
    MarketplaceTemplate(
        key="inspect-open-files",
        name="文件句柄与连接",
        category="inspect",
        category_label="巡检",
        description="查看 ulimit、系统级 fd 使用与 TCP 连接数",
        timeout_seconds=60,
        tags=("linux", "资源"),
        script="""#!/bin/bash
echo "=== ulimit -n ==="
ulimit -n
echo
echo "=== 系统 fd 使用 ==="
if [ -r /proc/sys/fs/file-nr ]; then
  read -r allocated unused max < /proc/sys/fs/file-nr
  echo "allocated=$allocated max=$max"
fi
echo
echo "=== TCP 连接统计 ==="
ss -s 2>/dev/null || netstat -s 2>/dev/null | head -n 15
""",
    ),
    MarketplaceTemplate(
        key="inspect-oom-events",
        name="OOM 事件排查",
        category="inspect",
        category_label="巡检",
        description="检索 dmesg / journal 中的 OOM 相关记录",
        timeout_seconds=90,
        tags=("linux", "内存", "告警"),
        script="""#!/bin/bash
echo "=== dmesg OOM ==="
dmesg -T 2>/dev/null | grep -i 'out of memory' | tail -n 15 || dmesg | grep -i 'out of memory' | tail -n 15 || echo "无 OOM 记录"
echo
echo "=== journal OOM ==="
journalctl -k --no-pager 2>/dev/null | grep -i 'out of memory' | tail -n 10 || echo "journal 不可用"
""",
    ),
    MarketplaceTemplate(
        key="inspect-disk-io",
        name="磁盘 IO 等待",
        category="inspect",
        category_label="巡检",
        description="iostat 查看磁盘利用率与 await（需 sysstat）",
        timeout_seconds=90,
        tags=("linux", "磁盘", "性能"),
        script="""#!/bin/bash
if ! command -v iostat >/dev/null 2>&1; then
  echo "未安装 sysstat (iostat)"
  exit 1
fi
echo "=== 磁盘 IO (3 次采样) ==="
iostat -xz 1 3
""",
    ),
    MarketplaceTemplate(
        key="maintain-yum-cache",
        name="清理 YUM/DNF 缓存",
        category="maintain",
        category_label="维护",
        description="清理包管理器缓存并显示释放空间",
        timeout_seconds=180,
        tags=("linux", "清理", "yum"),
        script="""#!/bin/bash
set -e
if command -v dnf >/dev/null 2>&1; then
  echo "=== dnf clean all ==="
  dnf clean all
elif command -v yum >/dev/null 2>&1; then
  echo "=== yum clean all ==="
  yum clean all
else
  echo "非 RHEL/CentOS 系或未安装 yum/dnf"
  exit 1
fi
echo "完成"
""",
    ),
    MarketplaceTemplate(
        key="maintain-apt-cache",
        name="清理 APT 缓存",
        category="maintain",
        category_label="维护",
        description="apt-get clean 与 autoremove（Debian/Ubuntu）",
        timeout_seconds=300,
        tags=("linux", "清理", "apt"),
        script="""#!/bin/bash
set -e
if ! command -v apt-get >/dev/null 2>&1; then
  echo "非 Debian/Ubuntu 或未安装 apt"
  exit 1
fi
echo "=== apt-get clean ==="
apt-get clean
echo
echo "=== apt-get autoremove -y ==="
apt-get autoremove -y
echo "完成"
""",
    ),
    MarketplaceTemplate(
        key="maintain-restart-failed-units",
        name="重启失败 systemd 单元",
        category="maintain",
        category_label="维护",
        description="列出 failed 单元并尝试 restart（需 root）",
        timeout_seconds=300,
        tags=("systemd", "恢复"),
        script="""#!/bin/bash
set -e
if ! command -v systemctl >/dev/null 2>&1; then
  echo "非 systemd 系统"
  exit 0
fi
failed=$(systemctl --failed --no-legend --no-pager | awk '{print $1}')
if [ -z "$failed" ]; then
  echo "无 failed 单元"
  exit 0
fi
echo "=== failed 单元 ==="
systemctl --failed --no-pager
echo
for unit in $failed; do
  echo "restarting $unit ..."
  systemctl restart "$unit" || echo "restart failed: $unit"
done
echo "完成"
""",
    ),
    MarketplaceTemplate(
        key="docker-unhealthy",
        name="Docker 不健康容器",
        category="docker",
        category_label="Docker",
        description="列出 health=unhealthy 的容器",
        timeout_seconds=120,
        tags=("docker", "巡检"),
        script="""#!/bin/bash
set -e
ids=$(docker ps -q -f health=unhealthy 2>/dev/null || true)
if [ -z "$ids" ]; then
  echo "无 unhealthy 容器"
  exit 0
fi
docker ps -f health=unhealthy --format 'table {{.Names}}\\t{{.Status}}\\t{{.Image}}'
""",
    ),
    MarketplaceTemplate(
        key="docker-images-top",
        name="Docker 镜像占用 Top",
        category="docker",
        category_label="Docker",
        description="按体积列出镜像（前 15）",
        timeout_seconds=120,
        tags=("docker", "磁盘"),
        script="""#!/bin/bash
set -e
echo "=== 镜像列表 (按大小) ==="
docker images --format '{{.Size}}\\t{{.Repository}}:{{.Tag}}' | sort -hr | head -n 15
echo
docker system df
""",
    ),
    MarketplaceTemplate(
        key="docker-logs-recent-errors",
        name="容器最近错误日志",
        category="docker",
        category_label="Docker",
        description="从运行中容器 tail 日志并 grep error/exception",
        timeout_seconds=180,
        tags=("docker", "日志"),
        script="""#!/bin/bash
set -e
names=$(docker ps --format '{{.Names}}')
if [ -z "$names" ]; then
  echo "无运行中容器"
  exit 0
fi
for name in $names; do
  echo "=== $name (最近 200 行中的 error) ==="
  docker logs --tail 200 "$name" 2>&1 | grep -iE 'error|exception|fatal|panic' | tail -n 10 || echo "(无匹配)"
  echo
done
""",
    ),
    MarketplaceTemplate(
        key="service-redis-info",
        name="Redis 状态",
        category="service",
        category_label="服务",
        description="redis-cli ping 与 INFO memory 摘要",
        timeout_seconds=60,
        tags=("redis", "巡检"),
        script="""#!/bin/bash
if ! command -v redis-cli >/dev/null 2>&1; then
  echo "未安装 redis-cli"
  exit 1
fi
echo -n "PING: "
redis-cli ping
echo
echo "=== INFO memory ==="
redis-cli INFO memory 2>/dev/null | grep -E '^(used_memory_human|maxmemory_human|mem_fragmentation_ratio):' || true
""",
    ),
    MarketplaceTemplate(
        key="service-mysql-status",
        name="MySQL 状态",
        category="service",
        category_label="服务",
        description="mysqladmin ping 与简要 status（需本地客户端）",
        timeout_seconds=60,
        tags=("mysql", "巡检"),
        script="""#!/bin/bash
if ! command -v mysqladmin >/dev/null 2>&1; then
  echo "未安装 mysqladmin"
  exit 1
fi
echo "=== ping ==="
mysqladmin ping 2>/dev/null || { echo "连接失败（需本机 socket 或配置 ~/.my.cnf）"; exit 1; }
echo
echo "=== status ==="
mysqladmin status 2>/dev/null || true
""",
    ),
    MarketplaceTemplate(
        key="service-postgres-ready",
        name="PostgreSQL 就绪检查",
        category="service",
        category_label="服务",
        description="pg_isready 检查 PostgreSQL 是否接受连接",
        timeout_seconds=60,
        tags=("postgres", "巡检"),
        script="""#!/bin/bash
if ! command -v pg_isready >/dev/null 2>&1; then
  echo "未安装 pg_isready"
  exit 1
fi
pg_isready -a
""",
    ),
    MarketplaceTemplate(
        key="service-nginx-access-summary",
        name="Nginx 访问日志摘要",
        category="service",
        category_label="服务",
        description="统计 access.log 中 Top IP（需可读日志路径）",
        timeout_seconds=120,
        tags=("nginx", "日志"),
        script="""#!/bin/bash
log=""
for p in /var/log/nginx/access.log /usr/local/nginx/logs/access.log; do
  if [ -r "$p" ]; then log="$p"; break; fi
done
if [ -z "$log" ]; then
  echo "未找到可读的 nginx access.log"
  exit 1
fi
echo "=== 日志: $log ==="
echo "=== Top 10 IP ==="
awk '{print $1}' "$log" | sort | uniq -c | sort -rn | head -n 10
""",
    ),
    MarketplaceTemplate(
        key="network-dns-resolve",
        name="DNS 解析检查",
        category="network",
        category_label="网络",
        description="解析常用域名并显示使用的 DNS",
        timeout_seconds=60,
        tags=("网络", "dns"),
        script="""#!/bin/bash
echo "=== 本机 DNS ==="
grep -E '^nameserver' /etc/resolv.conf 2>/dev/null || echo "无 resolv.conf"
echo
for host in www.baidu.com github.com; do
  echo -n "resolve $host: "
  if getent hosts "$host" >/dev/null 2>&1; then
    getent hosts "$host" | awk '{print $1}'
  else
    nslookup "$host" 2>/dev/null | awk '/^Address: / {print $2; exit}' || echo FAIL
  fi
done
""",
    ),
    MarketplaceTemplate(
        key="network-route-table",
        name="路由表",
        category="network",
        category_label="网络",
        description="显示默认路由与主要路由表项",
        timeout_seconds=60,
        tags=("网络", "路由"),
        script="""#!/bin/bash
echo "=== ip route ==="
ip route 2>/dev/null || route -n
echo
echo "=== 默认网关 ==="
ip route | awk '/default/ {print}' || true
""",
    ),
    MarketplaceTemplate(
        key="network-conn-summary",
        name="连接状态汇总",
        category="network",
        category_label="网络",
        description="ss 汇总各状态 TCP 连接数量",
        timeout_seconds=60,
        tags=("网络", "连接"),
        script="""#!/bin/bash
echo "=== ss -s ==="
ss -s 2>/dev/null || netstat -s | head -n 20
echo
echo "=== ESTAB 连接 Top 10 (远程) ==="
ss -Htn state established 2>/dev/null | awk '{print $4}' | sed 's/.*://' | sort | uniq -c | sort -rn | head -n 10 || echo "ss 不可用"
""",
    ),
    MarketplaceTemplate(
        key="network-firewall-status",
        name="防火墙状态",
        category="network",
        category_label="网络",
        description="firewalld / ufw / iptables 状态概览",
        timeout_seconds=60,
        tags=("网络", "安全"),
        script="""#!/bin/bash
if command -v firewall-cmd >/dev/null 2>&1; then
  echo "=== firewalld ==="
  firewall-cmd --state 2>/dev/null || true
  firewall-cmd --get-active-zones 2>/dev/null || true
elif command -v ufw >/dev/null 2>&1; then
  echo "=== ufw ==="
  ufw status verbose 2>/dev/null || ufw status
elif command -v iptables >/dev/null 2>&1; then
  echo "=== iptables filter (前 20 行) ==="
  iptables -L -n --line-numbers 2>/dev/null | head -n 20
else
  echo "未检测到 firewalld/ufw/iptables"
fi
""",
    ),
    MarketplaceTemplate(
        key="security-failed-login",
        name="登录失败记录",
        category="security",
        category_label="安全",
        description="lastb / faillog 最近失败登录",
        timeout_seconds=60,
        tags=("安全", "审计"),
        script="""#!/bin/bash
echo "=== lastb (最近 20) ==="
lastb 2>/dev/null | head -n 20 || echo "无记录或无权限"
echo
echo "=== faillog ==="
faillog -a 2>/dev/null | tail -n 15 || echo "faillog 不可用"
""",
    ),
    MarketplaceTemplate(
        key="security-suid-scan",
        name="SUID 文件扫描",
        category="security",
        category_label="安全",
        description="统计常见目录下 SUID/SGID 文件（不含 /proc）",
        timeout_seconds=300,
        tags=("安全", "合规"),
        script="""#!/bin/bash
echo "=== SUID 文件 (前 30) ==="
find /usr /bin /sbin /opt -xdev \\( -perm -4000 -o -perm -2000 \\) -type f 2>/dev/null | head -n 30
count=$(find /usr /bin /sbin /opt -xdev \\( -perm -4000 -o -perm -2000 \\) -type f 2>/dev/null | wc -l)
echo
echo "共 ${count} 个 SUID/SGID 文件（/usr /bin /sbin /opt）"
""",
    ),
    MarketplaceTemplate(
        key="security-world-writable",
        name="全局可写目录",
        category="security",
        category_label="安全",
        description="查找 others 可写的目录（不含 /tmp /dev /proc）",
        timeout_seconds=300,
        tags=("安全", "合规"),
        script="""#!/bin/bash
echo "=== others 可写目录 (前 20) ==="
find / -xdev -type d -perm -0002 ! -path '/tmp/*' ! -path '/dev/*' ! -path '/proc/*' 2>/dev/null | head -n 20
""",
    ),
    MarketplaceTemplate(
        key="security-external-listeners",
        name="对外监听端口",
        category="security",
        category_label="安全",
        description="列出绑定 0.0.0.0 / [::] 的 TCP 监听端口",
        timeout_seconds=60,
        tags=("安全", "网络"),
        script="""#!/bin/bash
echo "=== 对外 TCP 监听 ==="
ss -tlnp 2>/dev/null | grep -E '0\\.0\\.0\\.0:|\\[::\\]:|\\*:' || netstat -tlnp 2>/dev/null | grep '0.0.0.0'
""",
    ),
    MarketplaceTemplate(
        key="database-mysql-processlist",
        name="MySQL 连接列表",
        category="database",
        category_label="数据库",
        description="SHOW PROCESSLIST 摘要（需 mysql 客户端）",
        timeout_seconds=60,
        tags=("mysql", "数据库"),
        script="""#!/bin/bash
if ! command -v mysql >/dev/null 2>&1; then
  echo "未安装 mysql 客户端"
  exit 1
fi
mysql -e "SHOW PROCESSLIST\\G" 2>/dev/null | head -n 80 || {
  echo "连接失败（需本机 socket 或 ~/.my.cnf）"
  exit 1
}
""",
    ),
    MarketplaceTemplate(
        key="database-redis-slowlog",
        name="Redis 慢查询",
        category="database",
        category_label="数据库",
        description="redis-cli SLOWLOG GET 最近 10 条",
        timeout_seconds=60,
        tags=("redis", "数据库"),
        script="""#!/bin/bash
if ! command -v redis-cli >/dev/null 2>&1; then
  echo "未安装 redis-cli"
  exit 1
fi
redis-cli SLOWLOG GET 10
""",
    ),
    MarketplaceTemplate(
        key="database-postgres-activity",
        name="PostgreSQL 活动会话",
        category="database",
        category_label="数据库",
        description="pg_stat_activity 活动连接（需 psql）",
        timeout_seconds=60,
        tags=("postgres", "数据库"),
        script="""#!/bin/bash
if ! command -v psql >/dev/null 2>&1; then
  echo "未安装 psql"
  exit 1
fi
psql -c "SELECT pid, usename, datname, state, wait_event_type, left(query, 80) AS query FROM pg_stat_activity WHERE pid <> pg_backend_pid() ORDER BY state, pid LIMIT 20;" 2>/dev/null || {
  echo "连接失败（需本机 peer 认证或 PG* 环境变量）"
  exit 1
}
""",
    ),
)

_KEY_INDEX = {item.key: item for item in MARKETPLACE_TEMPLATES}


@dataclass(frozen=True)
class MarketplaceTemplateView:
    key: str
    name: str
    category: str
    category_label: str
    description: str
    script: str
    timeout_seconds: int = 120
    tags: tuple[str, ...] = ()


def _normalize_key(key: str) -> str:
    return key.strip().lower()


def _template_view(row: JobMarketplaceTemplate) -> MarketplaceTemplateView:
    return MarketplaceTemplateView(
        key=row.key,
        name=row.name,
        category=row.category.key,
        category_label=row.category.label,
        description=row.description,
        script=row.script,
        timeout_seconds=row.timeout_seconds,
        tags=tuple(row.tags or []),
    )


def seed_marketplace_defaults(db: Session) -> bool:
    """市场为空时导入内置分类与模板。"""
    if db.query(JobMarketplaceCategory).count() > 0:
        return False
    cat_map: dict[str, JobMarketplaceCategory] = {}
    order = 0
    for key, label in CATEGORY_LABELS.items():
        order += 10
        cat = JobMarketplaceCategory(key=key, label=label, sort_order=order, is_active=True)
        db.add(cat)
        cat_map[key] = cat
    db.flush()
    for idx, item in enumerate(MARKETPLACE_TEMPLATES):
        db.add(
            JobMarketplaceTemplate(
                key=item.key,
                name=item.name,
                category_id=cat_map[item.category].id,
                description=item.description,
                script=item.script,
                timeout_seconds=item.timeout_seconds,
                tags=list(item.tags),
                sort_order=(idx + 1) * 10,
                is_active=True,
            )
        )
    return True


def sync_marketplace_defaults(db: Session) -> bool:
    """补全内置分类与模板（仅新增缺失 key，不覆盖已有记录）。"""
    changed = False
    cat_map: dict[str, JobMarketplaceCategory] = {}
    order = 0
    for key, label in CATEGORY_LABELS.items():
        order += 10
        row = get_category_by_key(db, key)
        if row:
            cat_map[key] = row
            continue
        row = JobMarketplaceCategory(key=key, label=label, sort_order=order, is_active=True)
        db.add(row)
        db.flush()
        cat_map[key] = row
        changed = True

    existing_keys = {row[0] for row in db.query(JobMarketplaceTemplate.key).all()}
    next_sort = (
        db.query(JobMarketplaceTemplate.sort_order).order_by(JobMarketplaceTemplate.sort_order.desc()).limit(1).scalar()
        or 0
    )
    for item in MARKETPLACE_TEMPLATES:
        if item.key in existing_keys:
            continue
        category = cat_map.get(item.category)
        if not category:
            continue
        next_sort += 10
        db.add(
            JobMarketplaceTemplate(
                key=item.key,
                name=item.name,
                category_id=category.id,
                description=item.description,
                script=item.script,
                timeout_seconds=item.timeout_seconds,
                tags=list(item.tags),
                sort_order=next_sort,
                is_active=True,
            )
        )
        changed = True
    return changed


def ensure_marketplace_defaults(db: Session) -> bool:
    """初始化或增量同步内置脚本库。"""
    if db.query(JobMarketplaceCategory).count() == 0:
        return seed_marketplace_defaults(db)
    return sync_marketplace_defaults(db)


def list_categories(db: Session, *, active_only: bool = True) -> list[dict[str, str]]:
    q = db.query(JobMarketplaceCategory).order_by(
        JobMarketplaceCategory.sort_order, JobMarketplaceCategory.id
    )
    if active_only:
        q = q.filter(JobMarketplaceCategory.is_active.is_(True))
    return [{"key": c.key, "label": c.label} for c in q.all()]


def list_admin_categories(db: Session) -> list[JobMarketplaceCategory]:
    return (
        db.query(JobMarketplaceCategory)
        .order_by(JobMarketplaceCategory.sort_order, JobMarketplaceCategory.id)
        .all()
    )


def get_category_by_key(db: Session, key: str) -> JobMarketplaceCategory | None:
    return db.query(JobMarketplaceCategory).filter(JobMarketplaceCategory.key == _normalize_key(key)).first()


def create_category(
    db: Session,
    *,
    key: str,
    label: str,
    sort_order: int = 0,
    is_active: bool = True,
) -> JobMarketplaceCategory:
    norm_key = _normalize_key(key)
    if db.query(JobMarketplaceCategory).filter(JobMarketplaceCategory.key == norm_key).first():
        raise ValueError("分类标识已存在")
    row = JobMarketplaceCategory(key=norm_key, label=label.strip(), sort_order=sort_order, is_active=is_active)
    db.add(row)
    db.flush()
    return row


def update_category(
    db: Session,
    category_id: int,
    *,
    label: str | None = None,
    sort_order: int | None = None,
    is_active: bool | None = None,
) -> JobMarketplaceCategory:
    row = db.query(JobMarketplaceCategory).filter(JobMarketplaceCategory.id == category_id).first()
    if not row:
        raise LookupError("分类不存在")
    if label is not None:
        row.label = label.strip()
    if sort_order is not None:
        row.sort_order = sort_order
    if is_active is not None:
        row.is_active = is_active
    db.flush()
    return row


def delete_category(db: Session, category_id: int) -> None:
    row = db.query(JobMarketplaceCategory).filter(JobMarketplaceCategory.id == category_id).first()
    if not row:
        raise LookupError("分类不存在")
    if row.templates:
        raise ValueError("请先删除或迁移该分类下的模板")
    db.delete(row)


def list_marketplace_templates(
    db: Session,
    *,
    category: str | None = None,
    keyword: str | None = None,
    active_only: bool = True,
) -> list[MarketplaceTemplateView]:
    q = (
        db.query(JobMarketplaceTemplate)
        .options(joinedload(JobMarketplaceTemplate.category))
        .join(JobMarketplaceCategory)
        .order_by(JobMarketplaceCategory.sort_order, JobMarketplaceTemplate.sort_order, JobMarketplaceTemplate.id)
    )
    if active_only:
        q = q.filter(
            JobMarketplaceTemplate.is_active.is_(True),
            JobMarketplaceCategory.is_active.is_(True),
        )
    if category:
        q = q.filter(JobMarketplaceCategory.key == _normalize_key(category))
    rows = q.all()
    if keyword:
        kw = keyword.strip().lower()
        rows = [
            row
            for row in rows
            if kw in row.name.lower()
            or kw in row.description.lower()
            or kw in " ".join(row.tags or []).lower()
        ]
    return [_template_view(row) for row in rows]


def list_admin_templates(db: Session) -> list[JobMarketplaceTemplate]:
    return (
        db.query(JobMarketplaceTemplate)
        .options(joinedload(JobMarketplaceTemplate.category))
        .join(JobMarketplaceCategory)
        .order_by(JobMarketplaceCategory.sort_order, JobMarketplaceTemplate.sort_order, JobMarketplaceTemplate.id)
        .all()
    )


def get_marketplace_template(
    db: Session,
    key: str,
    *,
    active_only: bool = True,
) -> MarketplaceTemplateView | None:
    q = (
        db.query(JobMarketplaceTemplate)
        .options(joinedload(JobMarketplaceTemplate.category))
        .filter(JobMarketplaceTemplate.key == _normalize_key(key))
    )
    if active_only:
        q = q.filter(JobMarketplaceTemplate.is_active.is_(True))
    row = q.first()
    return _template_view(row) if row else None


def create_marketplace_template(
    db: Session,
    *,
    key: str,
    name: str,
    category_key: str,
    description: str,
    script: str,
    timeout_seconds: int = 120,
    tags: list[str] | None = None,
    sort_order: int = 0,
    is_active: bool = True,
) -> JobMarketplaceTemplate:
    norm_key = _normalize_key(key)
    if db.query(JobMarketplaceTemplate).filter(JobMarketplaceTemplate.key == norm_key).first():
        raise ValueError("模板标识已存在")
    category = get_category_by_key(db, category_key)
    if not category:
        raise ValueError("分类不存在")
    if not script.strip():
        raise ValueError("脚本内容不能为空")
    row = JobMarketplaceTemplate(
        key=norm_key,
        name=name.strip(),
        category_id=category.id,
        description=description.strip(),
        script=script,
        timeout_seconds=timeout_seconds,
        tags=tags or [],
        sort_order=sort_order,
        is_active=is_active,
    )
    db.add(row)
    db.flush()
    db.refresh(row, attribute_names=["category"])
    return row


def update_marketplace_template(
    db: Session,
    template_id: int,
    *,
    name: str | None = None,
    category_key: str | None = None,
    description: str | None = None,
    script: str | None = None,
    timeout_seconds: int | None = None,
    tags: list[str] | None = None,
    sort_order: int | None = None,
    is_active: bool | None = None,
) -> JobMarketplaceTemplate:
    row = (
        db.query(JobMarketplaceTemplate)
        .options(joinedload(JobMarketplaceTemplate.category))
        .filter(JobMarketplaceTemplate.id == template_id)
        .first()
    )
    if not row:
        raise LookupError("模板不存在")
    if name is not None:
        row.name = name.strip()
    if category_key is not None:
        category = get_category_by_key(db, category_key)
        if not category:
            raise ValueError("分类不存在")
        row.category_id = category.id
    if description is not None:
        row.description = description.strip()
    if script is not None:
        if not script.strip():
            raise ValueError("脚本内容不能为空")
        row.script = script
    if timeout_seconds is not None:
        row.timeout_seconds = timeout_seconds
    if tags is not None:
        row.tags = tags
    if sort_order is not None:
        row.sort_order = sort_order
    if is_active is not None:
        row.is_active = is_active
    db.flush()
    db.refresh(row, attribute_names=["category"])
    return row


def delete_marketplace_template(db: Session, template_id: int) -> None:
    row = db.query(JobMarketplaceTemplate).filter(JobMarketplaceTemplate.id == template_id).first()
    if not row:
        raise LookupError("模板不存在")
    db.delete(row)
