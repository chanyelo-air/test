# OpsPlatform 文档中心

OpsPlatform 是一套面向运维与研发团队的 **DevOps 运维平台**，集成 CMDB、发布流水线、Web 终端、批量作业、权限工单、安全审计与 RBAC 权限体系。

## 文档目录

| 文档 | 说明 |
|------|------|
| [使用手册](./使用手册.md) | 功能介绍、操作流程、权限与常见问题 |
| [部署文档](./部署文档.md) | 开发/生产环境部署、升级、备份与排障 |
| [部署架构](./部署架构.md) | 容器部署、网络拓扑、组件与安全边界 |
| [系统架构](./系统架构.md) | 逻辑模块、数据模型、核心流程与 API 划分 |
| [安全架构](./安全架构.md) | **完整安全架构图**：认证、CSRF、RBAC、加密、SSRF、操作审计与留存 |
| [任务与发布配置说明](./任务与发布配置说明.md) | **流水线参数速查**、占位符、脚本示例、编译容器 |
| [PPT 演示文稿（HTML）](./ppt/OpsPlatform介绍.html) | 浏览器打开即可演示（← → 翻页，F 全屏） |
| [PPT 源文件（Marp）](./ppt/OpsPlatform介绍.md) | Markdown 幻灯片，可用 Marp 导出 PDF/PPTX |
| [PPT 文件（PPTX）](./ppt/OpsPlatform介绍.pptx) | 运行脚本自动生成 |

## 版本与变更摘要（近期）

| 类别 | 说明 |
|------|------|
| **工单** | 权限工单审批可选授权时长（1h～30d / 永久）；`AssetGrant.expires_at` 到期自动失效 |
| **作业** | 定时作业（Cron）、全局模板市场（`job:manage`）；批量作业调度与执行记录 |
| **安全** | CSRF 双提交 Cookie；WebSocket 仅 Cookie 鉴权；登录失败限速 **Redis 滑动窗口**；Webhook HTTPS + SSRF 拦截；CSP 含 `wasm-unsafe-eval`（会话录像回放） |
| **终端** | 会话录像异步写入 DB；asciinema 视频回放；Web 终端点击自动聚焦 |
| **前端** | Inter 字体 `@fontsource/inter` 自托管至 `/assets`（无 Google CDN 外链） |
| **CMDB** | 云同步「目标分组」支持**跨项目**全局选择；主机定时探活；任务配置权限与项目成员范围优化 |
| **密钥中心** | 云 AK/SK、Git、仓库密钥支持**复制到其他项目**；SSH 私钥/密码不支持跨项目复制 |
| **发布** | 发布审批按**任务环境**配置；Git/镜像 Tag 支持任务级过滤规则；**单任务可复制到其他项目**；任务环境可编辑 |
| **时区** | **平台配置 → 系统时区**（`platform_timezone`）；Web + Webhook 统一展示，改后前端需刷新 |
| **Webhook** | 审批/结果通知时间按平台时区展示 |
| **运维** | Celery 界面配置持久化（`system_config.json`）+ compose 重启后自动 scale/restart；文档区分 `UVICORN_WORKERS` 与 Celery 任务并发 |

## 推荐阅读顺序

| 角色 | 路径 |
|------|------|
| **运维 / 开发** | 使用手册 → 任务与发布配置说明 |
| **部署工程师** | 部署文档 → 部署架构 |
| **架构 / 管理** | 系统架构 → [安全架构](./安全架构.md) → PPT 介绍 |

## 导出 PowerPoint（.pptx）

1. **HTML 演示（推荐）**：浏览器打开 [OpsPlatform介绍.html](./ppt/OpsPlatform介绍.html)
2. **Marp 导出**：VS Code 安装 [Marp for VS Code](https://marketplace.visualstudio.com/items?itemName=marp-team.marp-vscode)，打开 [OpsPlatform介绍.md](./ppt/OpsPlatform介绍.md) → Export Slide Deck → PPTX
3. **Python 脚本**：

```bash
pip install python-pptx
python scripts/generate_ppt.py
# 输出: docs/ppt/OpsPlatform介绍.pptx
```

## 快速开始

```bash
# 开发环境
cp .env.example .env
docker build -t opsplatform-backend:latest ./backend
docker build -t opsplatform-frontend:latest ./frontend
docker compose up -d

# 生产环境
cp .env.production.example .env
# 编辑 .env：SECRET_KEY、AES_MASTER_KEY、POSTGRES_PASSWORD、REDIS_PASSWORD
# Git 编译：BUILD_HOST_DATA_PATH、DOCKER_GID
docker compose -f docker-compose.prod.yml up -d
```

默认访问：`http://localhost`（生产）或 `http://localhost:5173`（前端 dev profile）。

首次启动会自动创建管理员账号（见 `.env` 中 `DEFAULT_ADMIN_USERNAME` / `DEFAULT_ADMIN_PASSWORD`），**生产环境务必修改默认密码**。

HTTPS 站点请在 `.env` 设置 `COOKIE_SECURE=true`，并确保 **frontend 与 backend 均为最新构建**（含 CSRF 与密钥复制功能）。

## 冒烟测试（可选）

```bash
cd backend && python scripts/smoke_test.py
```

## 流水线参数速查

完整说明见 [任务与发布配置说明 §0](./任务与发布配置说明.md#0-快速参考)。

| 占位符 | 环境变量 | 用途 |
|--------|----------|------|
| `{image_tag}` | `IMAGE_TAG` | Docker 镜像 Tag，如 `main.3` |
| `{build_id}` | `BUILD_ID` | 构建号 |
| `{remote_hosts}` | `REMOTE_HOSTS` | 远程主机列表 |
| `{registry_host}` | `REGISTRY_HOST` | 镜像仓库登录地址 |

脚本分段：`#编译`（可选编译容器）→ `#发布`（Worker 执行）。
