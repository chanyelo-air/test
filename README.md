# OpsPlatform

开源 DevOps 运维平台 — CMDB、发布流水线、Web 终端、批量作业与 RBAC 权限。

[![License](https://img.shields.io/badge/License-Apache%202.0-blue.svg)](LICENSE)

> 本仓库为 **开源版**（`APP_EDITION=opensource`）。商业版功能见 [版本划分](docs/版本划分.md)。

## 功能特性

- **CMDB**：多级目录、主机管理、SSH 凭证
- **发布中心**：Git 脚本发布、Docker 镜像发布、实时日志
- **Web 终端**：浏览器 SSH / SFTP、跳板机
- **作业平台**：多主机批量脚本
- **权限**：RBAC 角色 + 项目成员隔离
- **部署**：Docker Compose 一键生产部署

## 快速开始

### Docker（推荐）

```bash
cp .env.example .env
# 确认 APP_EDITION=opensource

docker compose up -d
# 生产环境：
# cp .env.production.example .env && docker compose -f docker-compose.prod.yml up -d --build
```

访问 http://localhost ，默认管理员见 `.env` 中 `DEFAULT_ADMIN_*`（**请立即修改密码**）。

### 本地开发

```bash
# 后端
cd backend && pip install -r requirements.txt
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000

# 前端
cd frontend && npm install && npm run dev
```

## 文档

| 文档 | 说明 |
|------|------|
| [使用手册](docs/使用手册.md) | 功能操作指南 |
| [部署文档](docs/部署文档.md) | 生产部署与运维 |
| [部署架构](docs/部署架构.md) | 架构设计 |
| [版本划分](docs/版本划分.md) | 开源版 vs 商业版 |
| [任务与发布配置](docs/任务与发布配置说明.md) | Git/Docker 发布脚本 |

## 商业版

以下能力需 **有效 License** + `APP_EDITION=commercial`：

- 细粒度资产授权、LDAP、会话录像、危险命令规则
- 发布审批 Webhook、云主机同步、数据保留、自定义 Logo

签发与部署见 [docs/License授权说明.md](docs/License授权说明.md)。

## 技术栈

- 后端：Python 3.12 · FastAPI · SQLAlchemy · Celery
- 前端：Vue 3 · TypeScript · Element Plus · xterm.js
- 数据：PostgreSQL · Redis

## 许可证

Apache License 2.0 — 见 [LICENSE](LICENSE) 文件。

商业版与增值服务适用单独许可协议。
