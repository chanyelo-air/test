#!/usr/bin/env python3
"""生成 License RSA 密钥对（仅需运行一次，私钥妥善保管）。"""

from __future__ import annotations

import argparse
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

ROOT = Path(__file__).resolve().parent.parent
PUBLIC_OUT = ROOT / "backend" / "app" / "core" / "license_public.pem"
PRIVATE_OUT = ROOT / "commercial" / "license_keys" / "private.pem"


def main() -> None:
    parser = argparse.ArgumentParser(description="生成 OpsPlatform License RSA 密钥对")
    parser.add_argument("--force", action="store_true", help="覆盖已有密钥")
    args = parser.parse_args()

    if PUBLIC_OUT.exists() and not args.force:
        print(f"公钥已存在: {PUBLIC_OUT}")
        print("使用 --force 覆盖，或直接用 scripts/generate_license.py 签发 License")
        return

    PRIVATE_OUT.parent.mkdir(parents=True, exist_ok=True)

    private_key = rsa.generate_private_key(public_exponent=65537, key_size=3072)
    public_key = private_key.public_key()

    private_pem = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )
    public_pem = public_key.public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )

    PRIVATE_OUT.write_bytes(private_pem)
    PUBLIC_OUT.write_bytes(public_pem)

    print(f"私钥（勿提交 Git、勿泄露）: {PRIVATE_OUT}")
    print(f"公钥（随代码分发）:         {PUBLIC_OUT}")
    print("\n下一步: python scripts/generate_license.py --customer 你的公司名")


if __name__ == "__main__":
    main()
