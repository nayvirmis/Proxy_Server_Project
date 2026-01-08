"""
Configuration Management

Handles loading and validation of proxy server configuration.
"""

from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional
import sys

# Use tomllib for Python 3.11+, fallback to toml package
if sys.version_info >= (3, 11):
    import tomllib
else:
    try:
        import toml as tomllib  # type: ignore
    except ImportError:
        tomllib = None  # type: ignore


@dataclass
class ProxyConfig:
    """Proxy server configuration."""
    
    # Server settings
    host: str = "127.0.0.1"
    port: int = 8888
    backlog: int = 100
    
    # Concurrency
    max_connections: int = 100
    
    # Timeouts (seconds)
    client_read_timeout: float = 30.0
    upstream_connect_timeout: float = 10.0
    upstream_read_timeout: float = 30.0
    
    # Logging
    log_level: str = "INFO"
    log_file: Optional[Path] = None
    log_max_size_mb: int = 10
    log_format: str = "text"
    
    # Filtering
    blocked_domains_file: Path = field(default_factory=lambda: Path("config/blocked_domains.txt"))
    enable_wildcard: bool = False
    
    # Cache (optional feature)
    cache_enabled: bool = False
    cache_max_size_mb: int = 100
    cache_default_ttl: int = 300
    
    def validate(self) -> list[str]:
        """Validate configuration values. Returns list of errors."""
        errors = []
        
        if self.port < 1 or self.port > 65535:
            errors.append(f"Invalid port: {self.port}")
        
        if self.max_connections < 1:
            errors.append(f"Invalid max_connections: {self.max_connections}")
        
        if self.client_read_timeout <= 0:
            errors.append(f"Invalid client_read_timeout: {self.client_read_timeout}")
        
        if self.upstream_connect_timeout <= 0:
            errors.append(f"Invalid upstream_connect_timeout: {self.upstream_connect_timeout}")
        
        if self.log_level not in ("DEBUG", "INFO", "WARNING", "ERROR"):
            errors.append(f"Invalid log_level: {self.log_level}")
        
        return errors


def load_config(config_path: Path) -> ProxyConfig:
    """Load configuration from TOML file."""
    if tomllib is None:
        raise RuntimeError("TOML parsing not available. Install 'toml' package or use Python 3.11+")
    
    config = ProxyConfig()
    
    if not config_path.exists():
        return config
    
    with open(config_path, "rb") as f:
        data = tomllib.load(f)
    
    # Server section
    if "server" in data:
        server = data["server"]
        config.host = server.get("host", config.host)
        config.port = server.get("port", config.port)
        config.backlog = server.get("backlog", config.backlog)
    
    # Concurrency section
    if "concurrency" in data:
        conc = data["concurrency"]
        config.max_connections = conc.get("max_connections", config.max_connections)
    
    # Timeouts section
    if "timeouts" in data:
        timeouts = data["timeouts"]
        config.client_read_timeout = timeouts.get("client_read", config.client_read_timeout)
        config.upstream_connect_timeout = timeouts.get("upstream_connect", config.upstream_connect_timeout)
        config.upstream_read_timeout = timeouts.get("upstream_read", config.upstream_read_timeout)
    
    # Logging section
    if "logging" in data:
        logging = data["logging"]
        config.log_level = logging.get("level", config.log_level)
        if "file" in logging:
            config.log_file = Path(logging["file"])
        config.log_max_size_mb = logging.get("max_size_mb", config.log_max_size_mb)
        config.log_format = logging.get("format", config.log_format)
    
    # Filtering section
    if "filtering" in data:
        filtering = data["filtering"]
        if "blocked_domains_file" in filtering:
            config.blocked_domains_file = Path(filtering["blocked_domains_file"])
        config.enable_wildcard = filtering.get("enable_wildcard", config.enable_wildcard)
    
    # Cache section
    if "cache" in data:
        cache = data["cache"]
        config.cache_enabled = cache.get("enabled", config.cache_enabled)
        config.cache_max_size_mb = cache.get("max_size_mb", config.cache_max_size_mb)
        config.cache_default_ttl = cache.get("default_ttl", config.cache_default_ttl)
    
    # Validate
    errors = config.validate()
    if errors:
        raise ValueError(f"Configuration errors: {', '.join(errors)}")
    
    return config

