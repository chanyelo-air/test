import yaml


def validate_kubeconfig(kubeconfig_yaml: str) -> dict:
    """Parse kubeconfig YAML, return summary dict.

    Returns:
        {"valid": bool, "clusters": [str], "contexts": [str],
         "current_context": str, "error": str|None}
    """
    try:
        config = yaml.safe_load(kubeconfig_yaml)
        if not isinstance(config, dict):
            return {"valid": False, "error": "Invalid YAML: expected dict"}
        clusters = [c.get("name", "?") for c in config.get("clusters", [])]
        contexts = [c.get("name", "?") for c in config.get("contexts", [])]
        current = config.get("current-context", "")
        return {
            "valid": True,
            "clusters": clusters,
            "contexts": contexts,
            "current_context": current,
            "error": None,
        }
    except yaml.YAMLError as e:
        return {"valid": False, "error": f"YAML parse error: {e}"}
