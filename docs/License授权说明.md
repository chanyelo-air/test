# License 授权说明

商业版通过 **RSA 签名 License** 控制，启动时自动校验。仅设置 `APP_EDITION=commercial` 不足以启用商业功能。

## 校验规则

| 场景 | 行为 |
|------|------|
| `APP_EDITION=opensource` | 跳过 License，仅开源功能 |
| 商业版 + 生产环境 + 无/无效 License | **拒绝启动** |
| 商业版 + 开发环境 + 无 License + `LICENSE_DEV_SKIP=true` | 允许启动（全商业功能，仅限开发） |
| 商业版 + 有效 License | 启用商业功能 |

## License 格式

```
OPS1.<Base64URL(JSON 载荷)>.<Base64URL(RSA 签名)>
```

载荷示例：

```json
{
  "v": 1,
  "customer": "示例科技",
  "edition": "commercial",
  "issued_at": "2026-06-01T00:00:00Z",
  "expires_at": "2027-06-01T00:00:00Z",
  "bind_fingerprint": null,
  "features": ["*"]
}
```

- `expires_at`：过期后启动失败
- `bind_fingerprint`：可选，绑定服务器 hostname 指纹
- `features`：`["*"]` 表示全部商业功能

## 客户部署

任选一种方式配置 License：

```bash
# 方式 1：环境变量
LICENSE_KEY=OPS1.eyJ...签名部分

# 方式 2：文件（推荐）
echo "OPS1.eyJ..." > backend/data/license.key
```

Docker Compose 在 `.env` 中设置 `LICENSE_KEY` 即可。

## 授权方操作（你）

### 1. 生成密钥对（一次性）

```bash
python scripts/generate_license_keys.py
```

- 公钥：`backend/app/core/license_public.pem`（随代码分发）
- 私钥：`commercial/license_keys/private.pem`（**绝不可泄露**）

### 2. 签发 License

```bash
# 标准一年授权
python scripts/generate_license.py --customer "客户公司名" --days 365

# 写入文件
python scripts/generate_license.py --customer "客户公司名" --days 365 -o license.key

# 绑定指定服务器
python scripts/generate_license.py \
  --customer "客户公司名" \
  --days 365 \
  --bind-fingerprint a1b2c3d4...
```

### 3. 获取客户服务器指纹

在客户服务器上（安装好代码后）：

```bash
cd backend
python -c "from app.core.license import instance_fingerprint; print(instance_fingerprint())"
```

将输出值用于 `--bind-fingerprint`。

## 验证

```bash
curl http://127.0.0.1:8000/health
```

成功时返回：

```json
{
  "status": "ok",
  "edition": "commercial",
  "label": "商业版",
  "license": {
    "valid": true,
    "customer": "示例科技",
    "expires_at": "2027-06-01T00:00:00Z"
  },
  "features": { "ldap": true, ... }
}
```

## 安全说明

- 私钥仅保存在授权方，用于签发
- 公钥内置在代码中，用于验签
- 开源仓库包含验签逻辑和公钥，**不包含私钥**
- 篡改 License 载荷会导致签名验证失败
