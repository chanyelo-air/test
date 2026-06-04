---
marp: true
theme: default
paginate: true
header: 'OpsPlatform DevOps 运维平台'
footer: '© OpsPlatform'
style: |
  section { font-family: "Microsoft YaHei", "PingFang SC", sans-serif; }
  h1 { color: #1a56db; }
  h2 { color: #2563eb; }
---

# OpsPlatform
## DevOps 运维平台

统一 CMDB · 发布流水线 · Web 终端 · 安全审计

---

## 目录

1. 平台定位与价值
2. 功能模块概览
3. 权限与安全体系
4. 发布流水线
5. 部署架构
6. 生产部署要点
7. 总结与展望

---

## 1. 平台定位

**OpsPlatform** 面向运维与研发团队，提供一站式运维入口：

- 资产统一管理（CMDB）
- 标准化发布流程（Git / Docker）
- 安全可控的远程运维（Web 终端）
- 批量作业与审计合规

> 替代分散的 SSH 工具、手工脚本与缺乏权限控制的发布方式

---

## 2. 功能模块

| 模块 | 能力 |
|------|------|
| **总览** | 主机、应用、发布概况 |
| **CMDB** | 目录树、主机、云同步 |
| **密钥中心** | SSH / Git / 镜像仓库凭证 |
| **发布中心** | 应用、任务、流水线 |
| **作业平台** | 批量脚本、Cron 定时作业 |
| **工单** | 权限申请、审批、自动资产授权 |
| **Web 终端** | SSH + SFTP + 会话录像 |
| **安全审计** | 录像回放、危险命令规则 |
| **系统管理** | 用户、角色、资产授权、模板市场 |

---

## 3. 项目与隔离

- 顶部 **项目切换器** 决定数据范围
- 每个项目独立 CMDB 目录树
- 应用、任务、发布记录按项目隔离
- 支持多团队 / 多业务线共用一套平台

---

## 4. 权限体系（RBAC + 资产授权）

**两层模型：**

1. **角色权限** — 能访问哪些菜单/API
2. **资产授权** — 能操作哪些主机 / 应用 / 作业

```
用户 → 角色 → 功能权限（pipeline:deploy）
用户/角色 → 资产授权 → 指定主机列表
```

> 最小权限原则：运维人员只见授权范围内的资源

---

## 5. 安全特性

- HttpOnly Cookie 认证 + **CSRF 双提交 Cookie**
- WebSocket **仅 Cookie** 鉴权（禁止 URL 传 token）
- 登录失败限流；审批验证码 **8–12 位** + 失败限速
- Webhook **HTTPS** + 内网 SSRF 拦截
- 凭证 AES 加密；云/Git/仓库密钥可**跨项目复制**，SSH 私钥/密码不可
- SSH 主机密钥校验（可选严格模式）
- 终端危险命令拦截、会话录像与操作审计
- 生产环境弱密钥启动拦截

---

## 6. 发布流水线 — Git 模式

**流程：** prepare → fetch → 编译 → 发布

- 平台负责：拉代码到 Workspace、分阶段执行脚本
- `#编译`：可选 **编译镜像**（node/dotnet SDK 容器）
- `#发布`：在 Worker 执行（docker push / ssh 部署）
- 占位符：`{image_tag}`、`{BUILD_ID}`、`{REMOTE_HOSTS}`、`{registry_*}`

---

## 6b. 流水线参数示例

```bash
#编译
dotnet publish -c Release -o ./publish
docker build -t myapp:{image_tag} .

#发布
docker run -d --name myapp -p 8080:8080 myapp:{image_tag}
```

| 变量 | 示例 |
|------|------|
| `IMAGE_TAG` | `main.5` |
| `REMOTE_HOSTS` | `web-01:10.0.0.1:22` |

---

## 7. 发布流水线 — Docker 模式

- 接入 Harbor / ACR / TCR 镜像仓库
- 流水线选择镜像 Tag
- 平台自动 SSH 到 CMDB 目标主机
- 执行 `docker pull` + `docker run`

**适用：** 已有 CI 构建镜像、运维负责发布的场景

---

## 8. 发布审批

1. 全局配置 Webhook（企业微信 / 钉钉，**须 HTTPS**）
2. 任务环境开启「发布审批」
3. Build 时生成 **8 位+** 验证码并推送
4. 审批人输入验证码后发布开始（此前不进 Celery）

> 满足变更管控与双人复核要求

---

## 9. Web 终端

- 浏览器内 SSH，无需安装客户端
- 多 Tab、跳板机链路
- SFTP 文件传输
- 会话水印 + asciinema 录像
- 资产树按授权过滤

**独立窗口：** `/terminal` 支持多屏运维

---

## 10. 批量作业与定时任务

- 选择多台主机并行执行 Shell
- 支持作业模板复用 + **全局模板市场**
- **Cron 定时作业**：backend 内置调度，到期自动执行
- 实时查看每台主机输出
- 与 CMDB 凭证、资产授权联动

---

## 10b. 权限工单

- 用户自助申请主机 / 应用访问权限
- 审批人选择 **授权时长**（1h～30d 或永久）后自动写入资产授权
- 临时授权到期自动回收，无需手工删除
- 权限码：`ticket:view` / `submit` / `approve`

---

## 11. 部署架构

```
浏览器 → Nginx(frontend) → FastAPI(backend)
                              ↓
                    PostgreSQL + Redis
                              ↓
                         Celery Worker
                              ↓
                    SSH → 被管主机 / Git / Harbor
```

**生产：** Docker Compose 一键部署，5 个容器

---

## 12. 容器组件

| 容器 | 职责 |
|------|------|
| frontend | Vue SPA + Nginx 反代 |
| backend | API + WebSocket 终端 |
| celery | 异步流水线 / 长任务 |
| postgres | 主数据库 |
| redis | 缓存 + 消息队列 |

- DB/Redis **不暴露**公网
- 仅 frontend **80/443** 对外

---

## 13. 生产部署步骤

```bash
cp .env.production.example .env
# 修改密钥、密码、CORS_ORIGINS

docker compose -f docker-compose.prod.yml up -d --build
```

**必做：**
- 强随机 SECRET_KEY / JWT / AES 密钥
- 修改默认管理员密码
- 配置 HTTPS
- 启用 SSH_STRICT_HOST_KEYS

---

## 14. 数据持久化

| 卷 | 内容 |
|----|------|
| postgres_data | 业务数据库 |
| redis_data | Redis AOF |
| backend_data | 构建目录、SSH 指纹、系统配置 |

**建议：** 定期 pg_dump + backend_data  tarball 备份

---

## 15. 典型应用场景

| 场景 | 方案 |
|------|------|
| 多环境 Java 发布 | Git 脚本 + 远程 scp/ssh |
| 容器化应用 | Docker 镜像发布 |
| 日常巡检 | 批量作业 / 定时 Cron |
| 临时外包人员 | 权限工单 + 资产授权 |
| 合规审计 | 会话录像 + 审计日志 |

---

## 16. 与 Jenkins 等工具对比

| 维度 | OpsPlatform | 传统 CI |
|------|-------------|---------|
| CMDB 集成 | 原生 | 需插件 |
| 权限粒度 | RBAC + 资产级 | 通常较粗 |
| Web 终端 | 内置 | 需额外工具 |
| 上手成本 | 一体化 Web UI | 流水线即代码 |
| 适用 | 中小团队统一运维 | 复杂 CI/CD |

> 可互补：CI 构建镜像 → OpsPlatform 部署

---

## 17. 路线图（建议）

- [x] 云同步规则与定时同步
- [x] 流水线取消 + 编译容器自动清理
- [x] 权限工单与自动资产授权（含临时授权时长）
- [x] 定时作业 + 模板市场
- [ ] K8s Helm Chart 部署
- [ ] 多租户增强
- [ ] 更多云厂商 CMDB 同步
- [ ] Prometheus 监控大盘

---

## 18. 总结

**OpsPlatform = CMDB + 发布 + 终端 + 工单 + 审计 + 权限**

- 一套平台覆盖运维核心场景
- Docker Compose 快速落地
- Git 脚本发布 + 编译容器 + Docker 镜像发布
- 文档齐全：使用手册 / 部署 / 系统架构 / 流水线参数

---

# 谢谢

**文档：** `docs/README.md`

**流水线参数：** `docs/任务与发布配置说明.md`

**演示环境：** 使用管理员账号登录后体验各模块
