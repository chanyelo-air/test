#!/usr/bin/env python3
"""Generate OpsPlatform introduction PowerPoint from slide definitions."""

from __future__ import annotations

import sys
from pathlib import Path

try:
    from pptx import Presentation
    from pptx.dml.color import RGBColor
    from pptx.enum.text import PP_ALIGN, MSO_ANCHOR
    from pptx.util import Inches, Pt
except ImportError:
    print("请先安装: pip install python-pptx", file=sys.stderr)
    sys.exit(1)

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "ppt" / "OpsPlatform介绍.pptx"

BLUE = RGBColor(0x1A, 0x56, 0xDB)
DARK = RGBColor(0x1F, 0x29, 0x37)
GRAY = RGBColor(0x6B, 0x72, 0x80)

SLIDES: list[dict] = [
    {
        "type": "title",
        "title": "OpsPlatform",
        "subtitle": "DevOps 运维平台\n统一 CMDB · 发布流水线 · Web 终端 · 安全审计",
    },
    {
        "type": "content",
        "title": "目录",
        "bullets": [
            "平台定位与价值",
            "功能模块概览",
            "权限与安全体系",
            "发布流水线",
            "部署架构",
            "生产部署要点",
            "总结与展望",
        ],
    },
    {
        "type": "content",
        "title": "1. 平台定位",
        "bullets": [
            "面向运维与研发团队的一站式运维入口",
            "资产统一管理（CMDB）",
            "标准化发布流程（Git / Docker）",
            "安全可控的远程运维（Web 终端 + SFTP）",
            "批量作业与审计合规",
        ],
        "note": "替代分散的 SSH 工具、手工脚本与缺乏权限控制的发布方式",
    },
    {
        "type": "table",
        "title": "2. 功能模块",
        "headers": ["模块", "能力"],
        "rows": [
            ["总览", "主机、应用、发布概况"],
            ["CMDB", "目录树、主机、云同步"],
            ["密钥中心", "SSH / Git / 镜像仓库凭证"],
            ["发布中心", "应用、任务、流水线"],
            ["作业平台", "批量脚本执行"],
            ["Web 终端", "SSH + SFTP + 会话录像"],
            ["安全审计", "录像回放、危险命令规则"],
            ["系统管理", "用户、角色、资产授权"],
        ],
    },
    {
        "type": "content",
        "title": "3. 项目与隔离",
        "bullets": [
            "顶部项目切换器决定数据范围",
            "每个项目独立 CMDB 目录树",
            "应用、任务、发布记录按项目隔离",
            "支持多团队 / 多业务线共用一套平台",
        ],
    },
    {
        "type": "content",
        "title": "4. 权限体系（RBAC + 资产授权）",
        "bullets": [
            "角色权限：控制能访问哪些菜单与 API",
            "资产授权：控制能操作哪些主机 / 应用 / 作业",
            "用户 → 角色 → 功能权限（如 pipeline:deploy）",
            "用户/角色 → 资产授权 → 指定资源列表",
            "超级管理员不受资产授权限制",
        ],
        "note": "最小权限原则：运维人员只见授权范围内的资源",
    },
    {
        "type": "content",
        "title": "5. 安全特性",
        "bullets": [
            "HttpOnly Cookie 认证，防 XSS 窃取 Token",
            "登录失败限流（Redis）",
            "凭证 AES 加密存储",
            "SSH 主机密钥校验（可选严格模式）",
            "终端危险命令拦截 + 会话录像",
            "生产环境弱密钥启动拦截",
            "API 文档在生产环境关闭",
        ],
    },
    {
        "type": "content",
        "title": "6. 发布流水线 — Git 模式",
        "bullets": [
            "流程：prepare → fetch → 编译 → 发布",
            "可选编译镜像：#编译 在 node/dotnet SDK 容器内执行",
            "#发布 在 Worker 执行（docker push / ssh 部署）",
            "占位符：{image_tag}、{BUILD_ID}、{REMOTE_HOSTS}、{registry_*}",
            "支持取消：自动删除 ops-compile-{run_id} 编译容器",
        ],
    },
    {
        "type": "content",
        "title": "6b. 流水线脚本示例",
        "bullets": [
            "#编译 → dotnet publish / npm ci / docker build",
            "#发布 → docker run 或 scp+ssh 到 REMOTE_HOSTS",
            "IMAGE_TAG 示例：main.5（分支/Tag + 构建号）",
            "详见 docs/任务与发布配置说明.md",
        ],
    },
    {
        "type": "content",
        "title": "7. 发布流水线 — Docker 模式",
        "bullets": [
            "接入 Harbor / 阿里云 ACR / 腾讯云 TCR",
            "流水线选择镜像 Tag",
            "平台自动 SSH 到 CMDB 目标主机",
            "执行 docker pull + docker run",
            "适用：CI 已构建镜像、运维负责发布的场景",
        ],
    },
    {
        "type": "content",
        "title": "8. 发布审批",
        "bullets": [
            "全局配置 Webhook（企业微信 / 钉钉）",
            "任务环境开启「发布审批」",
            "Build 时生成验证码并推送",
            "审批人输入验证码后发布开始",
        ],
        "note": "满足变更管控与双人复核要求",
    },
    {
        "type": "content",
        "title": "9. Web 终端",
        "bullets": [
            "浏览器内 SSH，无需安装客户端",
            "多 Tab、跳板机链路",
            "SFTP 文件传输",
            "会话水印 + asciinema 录像回放",
            "资产树按授权过滤主机",
        ],
    },
    {
        "type": "content",
        "title": "10. 批量作业",
        "bullets": [
            "选择多台主机并行执行 Shell",
            "支持作业模板复用",
            "实时查看每台主机输出",
            "与 CMDB 凭证、资产授权联动",
        ],
    },
    {
        "type": "content",
        "title": "11. 部署架构",
        "bullets": [
            "浏览器 → Nginx(frontend) → FastAPI(backend)",
            "backend → PostgreSQL + Redis",
            "Celery Worker → 异步流水线 / 长任务",
            "backend/celery → SSH 被管主机 / Git / Harbor",
            "生产：Docker Compose 一键部署，5 个容器",
        ],
    },
    {
        "type": "table",
        "title": "12. 容器组件",
        "headers": ["容器", "职责"],
        "rows": [
            ["frontend", "Vue SPA + Nginx 反代"],
            ["backend", "API + WebSocket 终端"],
            ["celery", "异步流水线 / 长任务"],
            ["postgres", "主数据库"],
            ["redis", "缓存 + 消息队列"],
        ],
        "note": "DB/Redis 不暴露公网；仅 frontend 80/443 对外",
    },
    {
        "type": "content",
        "title": "13. 生产部署步骤",
        "bullets": [
            "cp .env.production.example .env",
            "修改 SECRET_KEY、JWT、AES、数据库/Redis 密码",
            "设置 CORS_ORIGINS 为实际访问域名",
            "docker compose -f docker-compose.prod.yml up -d --build",
            "首次登录后立即修改管理员密码",
            "建议前置 HTTPS 负载均衡",
        ],
    },
    {
        "type": "table",
        "title": "14. 数据持久化",
        "headers": ["卷", "内容"],
        "rows": [
            ["postgres_data", "业务数据库"],
            ["redis_data", "Redis AOF"],
            ["backend_data", "构建目录、SSH 指纹、系统配置"],
        ],
        "note": "建议定期 pg_dump + backend_data 备份",
    },
    {
        "type": "table",
        "title": "15. 典型应用场景",
        "headers": ["场景", "方案"],
        "rows": [
            ["多环境 Java 发布", "Git 脚本 + 远程 scp/ssh"],
            ["容器化应用", "Docker 镜像发布"],
            ["日常巡检", "批量作业模板"],
            ["外包/临时人员", "资产授权限定主机"],
            ["合规审计", "会话录像 + 审计日志"],
        ],
    },
    {
        "type": "content",
        "title": "16. 总结",
        "bullets": [
            "OpsPlatform = CMDB + 发布 + 终端 + 审计 + 权限",
            "一套平台覆盖运维核心场景",
            "Docker Compose 快速落地生产",
            "文档：使用手册 / 部署文档 / 系统架构 / 流水线参数说明",
        ],
    },
    {
        "type": "title",
        "title": "谢谢",
        "subtitle": "文档：docs/README.md\n流水线参数：docs/任务与发布配置说明.md",
    },
]


def _set_title_style(shape, size: int = 32, color: RGBColor = BLUE) -> None:
    tf = shape.text_frame
    tf.word_wrap = True
    for i, para in enumerate(tf.paragraphs):
        para.font.size = Pt(size if i == 0 else size - 6)
        para.font.bold = True if i == 0 else False
        para.font.color.rgb = color if i == 0 else DARK
        para.font.name = "Microsoft YaHei"


def _add_title_slide(prs: Presentation, title: str, subtitle: str = "") -> None:
    layout = prs.slide_layouts[0]
    slide = prs.slides.add_slide(layout)
    slide.shapes.title.text = title
    _set_title_style(slide.shapes.title, 40, BLUE)
    if subtitle and len(slide.placeholders) > 1:
        sub = slide.placeholders[1]
        sub.text = subtitle
        for para in sub.text_frame.paragraphs:
            para.font.size = Pt(18)
            para.font.color.rgb = GRAY
            para.font.name = "Microsoft YaHei"
            para.alignment = PP_ALIGN.CENTER


def _add_content_slide(
    prs: Presentation,
    title: str,
    bullets: list[str],
    note: str = "",
) -> None:
    layout = prs.slide_layouts[1]
    slide = prs.slides.add_slide(layout)
    slide.shapes.title.text = title
    _set_title_style(slide.shapes.title, 28, BLUE)

    body = slide.placeholders[1]
    tf = body.text_frame
    tf.clear()
    for i, bullet in enumerate(bullets):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.text = bullet
        p.level = 0
        p.font.size = Pt(18)
        p.font.color.rgb = DARK
        p.font.name = "Microsoft YaHei"
        p.space_after = Pt(8)

    if note:
        box = slide.shapes.add_textbox(Inches(0.6), Inches(6.2), Inches(8.8), Inches(0.8))
        tf2 = box.text_frame
        tf2.text = note
        para = tf2.paragraphs[0]
        para.font.size = Pt(14)
        para.font.italic = True
        para.font.color.rgb = GRAY
        para.font.name = "Microsoft YaHei"


def _add_table_slide(
    prs: Presentation,
    title: str,
    headers: list[str],
    rows: list[list[str]],
    note: str = "",
) -> None:
    layout = prs.slide_layouts[5]  # blank
    slide = prs.slides.add_slide(layout)

    title_box = slide.shapes.add_textbox(Inches(0.5), Inches(0.3), Inches(9), Inches(0.8))
    title_box.text_frame.text = title
    _set_title_style(title_box, 28, BLUE)

    nrows = len(rows) + 1
    ncols = len(headers)
    table_shape = slide.shapes.add_table(nrows, ncols, Inches(0.5), Inches(1.2), Inches(9), Inches(0.45 * nrows))
    table = table_shape.table

    for c, header in enumerate(headers):
        cell = table.cell(0, c)
        cell.text = header
        cell.fill.solid()
        cell.fill.fore_color.rgb = RGBColor(0xDB, 0xEA, 0xFE)
        for para in cell.text_frame.paragraphs:
            para.font.bold = True
            para.font.size = Pt(14)
            para.font.name = "Microsoft YaHei"
            para.font.color.rgb = DARK

    for r, row in enumerate(rows, start=1):
        for c, val in enumerate(row):
            cell = table.cell(r, c)
            cell.text = val
            for para in cell.text_frame.paragraphs:
                para.font.size = Pt(13)
                para.font.name = "Microsoft YaHei"
                para.font.color.rgb = DARK

    if note:
        box = slide.shapes.add_textbox(Inches(0.5), Inches(6.2), Inches(9), Inches(0.8))
        box.text_frame.text = note
        para = box.text_frame.paragraphs[0]
        para.font.size = Pt(14)
        para.font.italic = True
        para.font.color.rgb = GRAY
        para.font.name = "Microsoft YaHei"


def build_presentation() -> Presentation:
    prs = Presentation()
    prs.slide_width = Inches(10)
    prs.slide_height = Inches(7.5)

    for spec in SLIDES:
        stype = spec["type"]
        if stype == "title":
            _add_title_slide(prs, spec["title"], spec.get("subtitle", ""))
        elif stype == "content":
            _add_content_slide(prs, spec["title"], spec["bullets"], spec.get("note", ""))
        elif stype == "table":
            _add_table_slide(
                prs,
                spec["title"],
                spec["headers"],
                spec["rows"],
                spec.get("note", ""),
            )
    return prs


def main() -> None:
    OUT.parent.mkdir(parents=True, exist_ok=True)
    prs = build_presentation()
    prs.save(str(OUT))
    print(f"已生成: {OUT}")


if __name__ == "__main__":
    main()
