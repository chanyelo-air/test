# OpsPlatform 文档中心

OpsPlatform 是一套面向运维与研发团队的 **DevOps 运维平台**，集成 CMDB、发布流水线、Web 终端、批量作业、安全审计与 RBAC 权限体系。

## 文档目录

| 文档 | 说明 |
|------|------|
| [使用手册](./使用手册.md) | 功能介绍、操作流程、权限与常见问题 |
| [部署文档](./部署文档.md) | 开发/生产环境部署、升级、备份与排障 |
| [部署架构](./部署架构.md) | 系统架构、网络拓扑、组件说明与安全设计 |
| [任务与发布配置说明](./任务与发布配置说明.md) | Git/Docker 发布脚本、占位符与远程发布详解 |
| [版本划分](./版本划分.md) | 开源版 vs 商业版功能对照与导出推送 |
| [License 授权说明](./License授权说明.md) | 商业版 License 签发与部署 |
| [PPT 演示文稿（HTML）](./ppt/OpsPlatform介绍.html) | 浏览器打开即可演示（← → 翻页，F 全屏） |
| [PPT 源文件（Marp）](./ppt/OpsPlatform介绍.md) | Markdown 幻灯片，可用 Marp 导出 PDF/PPTX |
| [PPT 生成脚本](../scripts/generate_ppt.py) | 运行后输出 `OpsPlatform介绍.pptx` |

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
docker compose up -d

# 生产环境
cp .env.production.example .env
# 编辑 .env 填写密钥与密码
docker compose -f docker-compose.prod.yml up -d --build
```

默认访问：`http://localhost`（生产）或 `http://localhost:5173`（前端 dev profile）。

首次启动会自动创建管理员账号（见 `.env` 中 `DEFAULT_ADMIN_USERNAME` / `DEFAULT_ADMIN_PASSWORD`），**生产环境务必修改默认密码**。
