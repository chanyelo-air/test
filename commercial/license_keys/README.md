# License 私钥目录

**`private.pem` 切勿提交 Git、切勿放入开源导出包。**

生成密钥对：

```bash
python scripts/generate_license_keys.py
```

为客户签发 License：

```bash
python scripts/generate_license.py --customer "客户公司名" --days 365 -o backend/data/license.key
```

绑定当前服务器（可选）：

```bash
cd backend
python -c "from app.core.license import instance_fingerprint; print(instance_fingerprint())"
python scripts/generate_license.py --customer "客户" --bind-fingerprint <上面输出的指纹>
```
