import os
from importlib import import_module
from typing import Any

import yaml
from fairproxy_api.models import Platform, ServerInfo
from fairproxy_api.repositories.server import ServerRepository


def _load_socrata_known_servers() -> dict[str, dict[str, Any]]:
    """Load known Socrata portals bundled in dartfx-socrata, if installed."""
    try:
        module = import_module("dartfx.socrata")
        known = module.get_known_servers()
        if isinstance(known, dict):
            return known
    except Exception:
        pass
    return {}


def _load_nada_known_servers() -> dict[str, dict[str, Any]]:
    """Load known NADA portals bundled in dartfx-nada, if installed."""
    try:
        module = import_module("dartfx.nada")
        known = module.get_known_servers()
        if isinstance(known, dict):
            out: dict[str, dict[str, Any]] = {}
            for host, inst in known.items():
                cust = None
                if inst.custodian:
                    cust = {
                        "name": inst.custodian.name,
                        "url": inst.custodian.url,
                        "ror": inst.custodian.ror,
                    }
                spatial: list[str] = []
                if inst.country:
                    spatial.append(inst.country)
                if inst.geocoverage:
                    spatial.extend(inst.geocoverage.geonames or [])
                out[host] = {
                    "platform": "nada",
                    "name": inst.name or host,
                    "description": inst.description,
                    "host": inst.clean_hostname or host,
                    "home": inst.url or f"https://{host}",
                    "country_code": inst.country_code,
                    "custodian": cust,
                    "domains": list(inst.domains or []),
                    "spatial": spatial,
                }
            return out
    except Exception:
        pass
    return {}


def _load_dataverse_known_servers() -> dict[str, dict[str, Any]]:
    """Load known Dataverse portals bundled in dartfx-dataverse, if installed."""
    try:
        module = import_module("dartfx.dataverse")
        known = module.get_known_servers()
        if isinstance(known, dict):
            out: dict[str, dict[str, Any]] = {}
            for host, inst in known.items():
                spatial: list[str] = [inst.country] if inst.country else []
                out[host] = {
                    "platform": "dataverse",
                    "name": inst.name or host,
                    "description": inst.description,
                    "host": inst.clean_hostname or host,
                    "home": inst.about_url or inst.url or f"https://{host}",
                    "country_code": inst.country_code,
                    "spatial": spatial,
                }
            return out
    except Exception:
        pass
    return {}


class YamlServerRepository(ServerRepository):
    """
    Local implementation of ServerRepository parsing a YAML configuration file.

    When using the embedded default configuration, Socrata portals from
    ``dartfx-socrata``'s bundled registry are seeded first and overlaid by
    ``servers.yaml`` (preserving custom overrides such as Postman workspaces).
    When an explicit ``file_path``, ``FAIRPROXY_SERVERS_CONFIG``, or container/system
    config file is used, only that file is loaded.
    """

    def __init__(self, file_path: str | None = None):
        self._using_embedded_default = False
        if file_path is None:
            # 1. Check for environment variable configuration override
            env_path = os.environ.get("FAIRPROXY_SERVERS_CONFIG")
            if env_path:
                self.file_path = env_path
            # 2. Check for container default config path
            elif os.path.exists("/app/config/servers.yaml"):
                self.file_path = "/app/config/servers.yaml"
            # 3. Check for system default config path
            elif os.path.exists("/etc/fairproxy/servers.yaml"):
                self.file_path = "/etc/fairproxy/servers.yaml"
            # 4. Fallback to package-embedded servers configuration
            else:
                module_dir = os.path.dirname(__file__)
                self.file_path = os.path.join(module_dir, "servers.yaml")
                self._using_embedded_default = True
        else:
            self.file_path = file_path

        self._cache: list[ServerInfo] = []
        self._loaded = False

    def _load_if_needed(self) -> None:
        if self._loaded:
            return

        merged: dict[str, dict[str, Any]] = {}

        if self._using_embedded_default:
            for host, entry in _load_socrata_known_servers().items():
                merged[host] = {
                    "platform": "socrata",
                    "name": entry.get("name"),
                    "description": entry.get("description"),
                    "host": host,
                    "home": entry.get("url") or f"https://{host}",
                    "country_code": entry.get("country_code"),
                    "custodian": entry.get("custodian"),
                    "domains": list(entry.get("domains") or []),
                    "publisher": list(entry.get("publisher") or []),
                    "spatial": list(entry.get("spatial") or []),
                }
            for host, entry in _load_nada_known_servers().items():
                if host not in merged:
                    merged[host] = entry
            for host, entry in _load_dataverse_known_servers().items():
                if host not in merged:
                    merged[host] = entry

        with open(self.file_path) as file:
            data = yaml.safe_load(file) or {}

        servers_data = data.get("servers", {}) or {}
        for key, value in servers_data.items():
            if key in merged and isinstance(value, dict):
                overlay = {k: v for k, v in value.items() if v is not None}
                merged[key] = {**merged[key], **overlay}
            else:
                merged[key] = dict(value or {})

        for key, value in merged.items():
            self._cache.append(ServerInfo(id=key, **value))

        self._loaded = True

    def get_all(self, platform: Platform | None = None) -> list[ServerInfo]:
        self._load_if_needed()
        if platform:
            return [s for s in self._cache if s.platform == platform.value.id]
        return self._cache

    def get_by_id(self, server_id: str) -> ServerInfo | None:
        self._load_if_needed()
        for server in self._cache:
            if server.id == server_id:
                return server
        return None
