# OpsPlatform 商业版扩展（私有仓库保留）

本目录用于存放**仅商业版**提供的扩展模块（可选插件式加载）。

当前商业功能已通过 `APP_EDITION=commercial` + `backend/app/core/edition.py` 功能开关实现，
核心代码仍在主仓库中按版本启用/禁用。

后续可将以下模块逐步迁移至本目录：

- 高级审计与合规报表
- 多租户 / SSO 扩展
- 企业 support 集成

开源版导出脚本 `scripts/export_oss.py` 会**排除**本目录。
