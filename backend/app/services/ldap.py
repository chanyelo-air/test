from sqlalchemy.orm import Session



from app.services.system_settings_service import get_cached, ldap_enabled as ldap_is_enabled





LDAP_PROBE_URLS = (

    "ldap://127.0.0.1:389",

    "ldap://localhost:389",

    "ldap://host.docker.internal:389",

    "ldap://openldap:389",

)





class LDAPService:

    def probe_servers(self, preferred: str | None = None) -> tuple[str | None, list[str]]:

        """依次尝试常用地址，返回第一个可用的 URL 及全部错误。"""

        candidates: list[str] = []

        if preferred and preferred.strip():

            candidates.append(preferred.strip())

        for url in LDAP_PROBE_URLS:

            if url not in candidates:

                candidates.append(url)

        errors: list[str] = []

        for url in candidates:

            ok, msg = self.test_server(url)

            if ok:

                return url, errors

            errors.append(f"{url} → {msg}")

        return None, errors



    def test_server(self, server_url: str) -> tuple[bool, str]:

        server_url = (server_url or "").strip()

        if not server_url:

            return False, "请填写 LDAP 服务器地址，例如 ldap://127.0.0.1:389"

        try:

            from ldap3 import Connection, Server

        except ImportError:

            return False, "后端未安装 ldap3，请在后端环境执行 pip install ldap3"

        try:

            server = Server(server_url, connect_timeout=5)

            conn = Connection(server, auto_bind=False)

            try:

                conn.open()

            except Exception as exc:

                return False, f"LDAP 连接失败: {exc}"

            if conn.closed:

                result = conn.result or {}

                detail = result.get("description") or result.get("message") or "无法打开连接"

                return False, f"无法连接 {server_url}：{detail}"

            conn.unbind()

            return True, f"LDAP 服务器 {server_url} 连接成功"

        except Exception as exc:

            return False, f"LDAP 连接失败: {exc}"



    def test_connection(self, db: Session, *, server_url: str | None = None) -> tuple[bool, str]:

        url = (server_url or str(get_cached("ldap_server", db) or "")).strip()

        if not url:

            return False, "请填写 LDAP 服务器地址，例如 ldap://127.0.0.1:389"

        return self.test_server(url)



    def test_admin_bind(self, db: Session, *, server_url: str, bind_dn: str, bind_password: str) -> tuple[bool, str]:

        server_url = (server_url or "").strip()

        bind_dn = (bind_dn or "").strip()

        if not server_url or not bind_dn or not bind_password:

            return False, "请填写 LDAP 服务器、Bind DN 与 Bind 密码"

        try:

            from ldap3 import Connection, Server

        except ImportError:

            return False, "后端未安装 ldap3"

        try:

            server = Server(server_url, connect_timeout=5)

            conn = Connection(server, user=bind_dn, password=bind_password, auto_bind=True)

            if not conn.bound:

                result = conn.result or {}

                detail = result.get("description") or result.get("message") or "绑定失败"

                return False, f"管理员 Bind 失败: {detail}"

            conn.unbind()

            return True, "管理员 Bind 成功"

        except Exception as exc:

            return False, f"管理员 Bind 失败: {exc}"



    def _bind_user(self, server, user_dn: str, password: str) -> tuple[bool, object | None]:

        from ldap3 import Connection



        conn = Connection(server, user=user_dn, password=password, auto_bind=True)

        if not conn.bound:

            return False, None

        return True, conn



    def _search_user_dn(self, server, *, bind_dn: str, bind_password: str, base_dn: str, username: str, search_filter: str) -> str | None:

        from ldap3 import BASE, SUBTREE, Connection

        from ldap3.utils.conv import escape_filter_chars



        safe_name = escape_filter_chars(username)

        filter_expr = search_filter.format(username=safe_name)

        conn = Connection(server, user=bind_dn, password=bind_password, auto_bind=True)

        if not conn.bound:

            return None

        try:

            if conn.search(base_dn, filter_expr, search_scope=SUBTREE, attributes=["cn", "mail", "uid"], size_limit=1):

                if conn.entries:

                    return conn.entries[0].entry_dn

            # 部分目录仅允许在 ou 下搜索，再试 ou=people

            people_base = f"ou=people,{base_dn}"

            if people_base.lower() != base_dn.lower():

                if conn.search(people_base, filter_expr, search_scope=SUBTREE, attributes=["cn", "mail", "uid"], size_limit=1):

                    if conn.entries:

                        return conn.entries[0].entry_dn

        finally:

            conn.unbind()

        return None



    def authenticate(self, db: Session, username: str, password: str) -> dict | None:

        if not ldap_is_enabled(db):

            return None

        username = (username or "").strip()

        if not username or not password:

            return None

        try:

            from ldap3 import Connection, Server

        except ImportError:

            raise RuntimeError("LDAP 已启用但未安装 ldap3，请执行: pip install ldap3")



        server_url = str(get_cached("ldap_server", db) or "").strip()

        if not server_url:

            return None



        try:

            server = Server(server_url, connect_timeout=5)

            bind_dn = str(get_cached("ldap_bind_dn", db) or "").strip()

            bind_password = str(get_cached("ldap_bind_password", db) or "").strip()

            base_dn = str(get_cached("ldap_base_dn", db) or "dc=test,dc=com").strip()

            search_filter = str(get_cached("ldap_user_search_filter", db) or "(uid={username})").strip()

            template = str(get_cached("ldap_user_dn_template", db) or "uid={username},ou=people,dc=test,dc=com")



            user_dn: str | None = None

            if bind_dn and bind_password:

                user_dn = self._search_user_dn(

                    server,

                    bind_dn=bind_dn,

                    bind_password=bind_password,

                    base_dn=base_dn,

                    username=username,

                    search_filter=search_filter,

                )



            if not user_dn:
                if any(c in username for c in ",=+<>\\;\"#\0"):
                    return None
                user_dn = template.format(username=username)

            ok, conn = self._bind_user(server, user_dn, password)

            if not ok or conn is None:

                return None



            display_name = username

            email = None

            try:

                if conn.entries:

                    entry = conn.entries[0]

                    if hasattr(entry, "cn") and entry.cn:

                        display_name = str(entry.cn.value if hasattr(entry.cn, "value") else entry.cn)

                    if hasattr(entry, "mail") and entry.mail:

                        email = str(entry.mail.value if hasattr(entry.mail, "value") else entry.mail)

            finally:

                conn.unbind()



            return {"username": username, "display_name": display_name, "email": email}

        except Exception:

            return None





ldap_service = LDAPService()


