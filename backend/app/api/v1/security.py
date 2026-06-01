from fastapi import APIRouter

router = APIRouter(prefix="/security", tags=["安全"])

# 会话录像、危险命令等商业能力路由由 opsplatform-commercial 包提供
