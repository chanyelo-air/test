#!/usr/bin/env python3
"""本地诊断 LDAP 连通性。用法: python scripts/test_ldap_connection.py [ldap://124.222.92.51:389]"""

from __future__ import annotations

import sys

DEFAULT_URLS = [
    "ldap://124.222.92.51:389",
    "ldap://127.0.0.1:389",
    "ldap://localhost:389",
]


def main() -> int:
    urls = [sys.argv[1]] if len(sys.argv) > 1 else DEFAULT_URLS
    try:
        from ldap3 import Connection, Server
    except ImportError:
        print("ERROR: 未安装 ldap3，请执行: pip install ldap3")
        return 1

    any_ok = False
    for url in urls:
        print(f"--- 测试 {url} ---")
        try:
            server = Server(url, connect_timeout=5)
            conn = Connection(server, auto_bind=False)
            conn.open()
            if conn.closed:
                print("FAIL:", conn.result)
            else:
                print("OK: TCP/LDAP 连接成功")
                conn.unbind()
                any_ok = True
        except Exception as exc:
            print(f"FAIL: {exc}")

    working = urls[0]
    bind_dn = "cn=admin,dc=test,dc=com"
    bind_pw = "Alibaba2023@."
    print(f"--- 测试管理员 Bind ({working}) ---")
    try:
        server = Server(working, connect_timeout=5)
        conn = Connection(server, user=bind_dn, password=bind_pw, auto_bind=True)
        if conn.bind():
            print("OK: 管理员 Bind 成功")
            any_ok = True
            conn.unbind()
        else:
            print("FAIL Bind:", conn.result)
    except Exception as exc:
        print(f"FAIL Bind: {exc}")

    return 0 if any_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
