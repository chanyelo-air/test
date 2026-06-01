#!/usr/bin/env python3
"""为商业版客户签发 License（RSA 签名）。"""

from __future__ import annotations

import argparse
import base64
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding

ROOT = Path(__file__).resolve().parent.parent
PRIVATE_KEY_PATH = ROOT / "commercial" / "license_keys" / "private.pem"
LICENSE_PREFIX = "OPS1"


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def sign_license(
    *,
    customer: str,
    expires_days: int,
    bind_fingerprint: str | None,
    features: list[str],
) -> str:
    if not PRIVATE_KEY_PATH.is_file():
        print(f"缺少私钥: {PRIVATE_KEY_PATH}", file=sys.stderr)
        print("请先运行: python scripts/generate_license_keys.py", file=sys.stderr)
        sys.exit(1)

    private_key = serialization.load_pem_private_key(PRIVATE_KEY_PATH.read_bytes(), password=None)
    now = datetime.now(timezone.utc)
    expires = now + timedelta(days=expires_days)

    payload = {
        "v": 1,
        "customer": customer,
        "edition": "commercial",
        "issued_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "expires_at": expires.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "bind_fingerprint": bind_fingerprint,
        "features": features,
    }
    payload_bytes = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    signature = private_key.sign(
        payload_bytes,
        padding.PSS(mgf=padding.MGF1(hashes.SHA256()), salt_length=padding.PSS.MAX_LENGTH),
        hashes.SHA256(),
    )
    return f"{LICENSE_PREFIX}.{_b64url(payload_bytes)}.{_b64url(signature)}"


def main() -> None:
    parser = argparse.ArgumentParser(description="签发 OpsPlatform 商业版 License")
    parser.add_argument("--customer", required=True, help="客户名称")
    parser.add_argument("--days", type=int, default=365, help="有效天数（默认 365）")
    parser.add_argument(
        "--bind-fingerprint",
        default="",
        help="绑定实例指纹（python -c \"from app.core.license import instance_fingerprint; print(instance_fingerprint())\"）",
    )
    parser.add_argument(
        "--output",
        "-o",
        type=Path,
        default="",
        help="写入文件路径（默认 stdout）",
    )
    args = parser.parse_args()

    token = sign_license(
        customer=args.customer,
        expires_days=args.days,
        bind_fingerprint=args.bind_fingerprint.strip() or None,
        features=["*"],
    )

    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(token + "\n", encoding="utf-8")
        print(f"已写入: {args.output}")
    else:
        print(token)
        print("\n# 配置方式（任选其一）:")
        print(f"LICENSE_KEY={token[:48]}...")
        print("# 或写入 backend/data/license.key")


if __name__ == "__main__":
    main()
