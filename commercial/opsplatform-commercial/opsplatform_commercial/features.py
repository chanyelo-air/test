"""商业版功能 ID（闭源包内定义）。"""

COMMERCIAL_FEATURES = frozenset(
    {
        "asset_grants",
        "ldap",
        "session_recordings",
        "dangerous_rules",
        "pipeline_approval",
        "cloud_sync",
        "retention",
        "branding",
    }
)

MENU_FEATURE_MAP = {
    "/system/asset-grants": "asset_grants",
    "/security/sessions": "session_recordings",
    "/security/dangerous-rules": "dangerous_rules",
}
