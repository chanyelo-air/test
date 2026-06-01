# 生成生产环境随机密钥
$Secret = -join ((1..32) | ForEach-Object { '{0:x2}' -f (Get-Random -Max 256) })
$Jwt = -join ((1..32) | ForEach-Object { '{0:x2}' -f (Get-Random -Max 256) })
$Aes = -join ((1..16) | ForEach-Object { '{0:x2}' -f (Get-Random -Max 256) })
$Redis = -join ((1..16) | ForEach-Object { '{0:x2}' -f (Get-Random -Max 256) })
$Db = -join ((1..16) | ForEach-Object { '{0:x2}' -f (Get-Random -Max 256) })
$Admin = -join ((48..57) + (65..90) + (97..122) | Get-Random -Count 16 | ForEach-Object { [char]$_ })

@"
# 将以下内容合并到生产 .env（勿提交到 Git）

APP_ENV=production
SECRET_KEY=$Secret
JWT_SECRET_KEY=$Jwt
AES_MASTER_KEY=$Aes
POSTGRES_PASSWORD=$Db
REDIS_PASSWORD=$Redis
DEFAULT_ADMIN_PASSWORD=$Admin
"@

Write-Host "`n已生成。更新 .env 后: docker compose -f docker-compose.prod.yml up -d --force-recreate backend celery" -ForegroundColor Yellow
