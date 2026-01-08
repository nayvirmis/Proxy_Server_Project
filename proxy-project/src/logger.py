"""
Logging Module

Provides structured logging for the proxy server with support for
both file and console output.

ACCESS LOG FORMAT:
  timestamp | client_ip:port | host:port | request_line | action | status | bytes

Example:
  2024-01-15T10:30:45.123456 | 127.0.0.1:54321 | example.com:80 | GET / HTTP/1.1 | ALLOWED | 200 | 1256
"""

import logging
import logging.handlers
import sys
import os
from datetime import datetime
from pathlib import Path
from typing import Optional

# Module-level logger cache
_loggers: dict[str, logging.Logger] = {}
_configured = False

# Default log directory
DEFAULT_LOG_DIR = Path("logs")
DEFAULT_ACCESS_LOG = DEFAULT_LOG_DIR / "access.log"
DEFAULT_ERROR_LOG = DEFAULT_LOG_DIR / "proxy.log"

# Log rotation settings
MAX_LOG_SIZE_BYTES = 10 * 1024 * 1024  # 10 MB
BACKUP_COUNT = 5


def setup_logging(
    level: str = "INFO",
    log_file: Optional[Path] = None,
    log_format: str = "text",
) -> None:
    """
    Configure logging for the proxy server.
    
    Args:
        level: Log level (DEBUG, INFO, WARNING, ERROR)
        log_file: Optional path to log file
        log_format: "text" or "json"
    """
    global _configured
    
    if _configured:
        return
    
    # Create logs directory
    DEFAULT_LOG_DIR.mkdir(parents=True, exist_ok=True)
    
    # Parse log level
    log_level = getattr(logging, level.upper(), logging.INFO)
    
    # Create formatter
    if log_format == "json":
        formatter = logging.Formatter(
            '{"timestamp": "%(asctime)s", "level": "%(levelname)s", '
            '"module": "%(name)s", "message": "%(message)s"}'
        )
    else:
        formatter = logging.Formatter(
            "%(asctime)s [%(levelname)s] %(name)s: %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        )
    
    # Console handler
    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setFormatter(formatter)
    console_handler.setLevel(log_level)
    
    # Configure root logger
    root_logger = logging.getLogger()
    root_logger.setLevel(log_level)
    root_logger.addHandler(console_handler)
    
    # File handler with rotation
    error_log_file = log_file or DEFAULT_ERROR_LOG
    error_log_file.parent.mkdir(parents=True, exist_ok=True)
    
    file_handler = logging.handlers.RotatingFileHandler(
        error_log_file,
        maxBytes=MAX_LOG_SIZE_BYTES,
        backupCount=BACKUP_COUNT,
    )
    file_handler.setFormatter(formatter)
    file_handler.setLevel(log_level)
    root_logger.addHandler(file_handler)
    
    _configured = True


def get_logger(name: str) -> logging.Logger:
    """
    Get or create a logger with the given name.
    
    Args:
        name: Logger name (typically __name__)
        
    Returns:
        Configured logger instance
    """
    if name not in _loggers:
        _loggers[name] = logging.getLogger(name)
    return _loggers[name]


class AccessLogger:
    """
    Access logger that writes structured access log entries.
    
    Log format:
        timestamp | client | host | request_line | action | status | bytes
    
    Uses rotating file handler to keep log files bounded.
    """
    
    def __init__(self, log_file: Optional[Path] = None):
        """
        Initialize the access logger.
        
        Args:
            log_file: Path to access log file. Defaults to logs/access.log
        """
        self.log_file = log_file or DEFAULT_ACCESS_LOG
        self.log_file.parent.mkdir(parents=True, exist_ok=True)
        
        # Create a dedicated logger for access logs
        self._logger = logging.getLogger("access")
        self._logger.setLevel(logging.INFO)
        self._logger.propagate = False  # Don't propagate to root logger
        
        # Clear any existing handlers
        self._logger.handlers.clear()
        
        # Create rotating file handler
        handler = logging.handlers.RotatingFileHandler(
            self.log_file,
            maxBytes=MAX_LOG_SIZE_BYTES,
            backupCount=BACKUP_COUNT,
        )
        
        # Simple formatter - we'll format the message ourselves
        handler.setFormatter(logging.Formatter("%(message)s"))
        self._logger.addHandler(handler)
        
        self._handler = handler
    
    def log(
        self,
        timestamp: datetime,
        client: str,
        host: str,
        request_line: str,
        action: str,
        status: int,
        bytes_transferred: int,
    ) -> None:
        """
        Log an access entry.
        
        Args:
            timestamp: Request timestamp
            client: Client IP:port
            host: Destination host:port
            request_line: HTTP request line (e.g., "GET /path HTTP/1.1")
            action: ALLOWED or BLOCKED
            status: HTTP status code
            bytes_transferred: Number of bytes transferred
        """
        # Format timestamp as ISO 8601
        ts_str = timestamp.isoformat()
        
        # Sanitize fields (escape pipe characters, remove control chars)
        client = self._sanitize(client)
        host = self._sanitize(host)
        request_line = self._sanitize(request_line)
        
        # Build log line
        log_line = (
            f"{ts_str} | "
            f"{client} | "
            f"{host} | "
            f"{request_line} | "
            f"{action} | "
            f"{status} | "
            f"{bytes_transferred}"
        )
        
        self._logger.info(log_line)
    
    def _sanitize(self, value: str, max_len: int = 500) -> str:
        """
        Sanitize a log value.
        
        - Replaces pipe characters to avoid breaking log format
        - Removes control characters
        - Truncates to max length
        """
        # Replace pipes
        value = value.replace("|", "\\|")
        
        # Remove control characters (except space)
        value = "".join(c if c.isprintable() or c == " " else "?" for c in value)
        
        # Truncate if too long
        if len(value) > max_len:
            value = value[:max_len] + "..."
        
        return value
    
    def close(self) -> None:
        """Close the access logger."""
        if self._handler:
            self._handler.close()
            self._logger.removeHandler(self._handler)


def log_access(
    client: str,
    host: str,
    request_line: str,
    action: str,
    status: int,
    bytes_transferred: int,
) -> None:
    """
    Convenience function for logging access entries.
    
    Creates a temporary AccessLogger if needed.
    For production use, prefer using AccessLogger instance directly.
    """
    logger = AccessLogger()
    logger.log(
        timestamp=datetime.now(),
        client=client,
        host=host,
        request_line=request_line,
        action=action,
        status=status,
        bytes_transferred=bytes_transferred,
    )
    logger.close()
