# OpsPlatform

DevOps 运维平台 — CMDB、发布流水线、Web 终端、批量作业、权限工单、RBAC 与资产授权。

## 功能特性

- **CMDB**：多级目录、主机管理、SSH 凭证、云主机同步（阿里云/腾讯云）、定时探活
- **发布中心**：Git/Docker 发布、审批 Webhook（HTTPS）、实时日志
- **安全**：CSRF 防护、WebSocket Cookie 鉴权、Webhook SSRF 拦截、Redis 登录限速
- **Web 终端**：浏览器 SSH / SFTP、会话录像、危险命令拦截
- **作业平台**：多主机批量脚本、Cron 定时作业、全局模板市场
- **工单**：机器/应用权限申请，审批通过自动写入资产授权
- **权限**：RBAC + 项目成员 + 细粒度资产授权
- **系统**：LDAP 登录、自定义 Logo、数据保留策略
- **部署**：Docker Compose 一键生产部署

## 快速开始

### Docker（推荐）

```bash
cp .env.example .env
# 构建镜像（国内推荐，比直接 docker build 快很多）：
#   powershell -File scripts/docker-build.ps1
docker compose up -d

# 生产环境（Redis 密码、内部网络）：
# cp .env.production.example .env && docker compose -f docker-compose.prod.yml up -d
```

默认账号：`admin` / `admin123`（首次登录后请修改）

### 本地开发

```bash
# 后端
cd backend && pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000

# 前端
cd frontend && npm install && npm run dev
```

## 文档

完整文档索引见 [docs/README.md](docs/README.md)。

- [使用手册](docs/使用手册.md) — 功能说明、密钥跨项目复制、常见问题
- [部署文档](docs/部署文档.md) — 生产部署、HTTPS/双层 Nginx、CSRF、Celery 排障
- [部署架构](docs/部署架构.md) · [系统架构](docs/系统架构.md)
- [任务与发布配置说明](docs/任务与发布配置说明.md)

生产 HTTPS 请设置 `COOKIE_SECURE=true`，升级后需同时重建 frontend 与 backend 镜像。

## 许可证

Apache License 2.0 — 见 [LICENSE](LICENSE)
