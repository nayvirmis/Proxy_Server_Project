"""
Domain/IP Filter Module

Implements blacklist-based filtering for domain names and IP addresses.
"""

from pathlib import Path
from typing import Optional
import re

from .logger import get_logger

logger = get_logger(__name__)


class DomainFilter:
    """
    Filter for blocking domains and IP addresses.
    
    Loads blocked entries from a configuration file and checks
    incoming requests against the blocklist.
    """
    
    def __init__(
        self,
        blocked_file: Path,
        enable_wildcard: bool = False,
    ):
        """
        Initialize the filter.
        
        Args:
            blocked_file: Path to file containing blocked domains/IPs
            enable_wildcard: Enable wildcard matching (*.example.com)
        """
        self.blocked_file = blocked_file
        self.enable_wildcard = enable_wildcard
        
        # Exact match set (lowercase)
        self._blocked_exact: set[str] = set()
        
        # Wildcard patterns (for suffix matching)
        self._blocked_wildcards: list[str] = []
        
        # Compiled regex for wildcards (optional)
        self._wildcard_pattern: Optional[re.Pattern] = None
    
    def load(self) -> int:
        """
        Load blocked domains from file.
        
        Returns number of entries loaded.
        File format: one entry per line, # for comments.
        """
        self._blocked_exact.clear()
        self._blocked_wildcards.clear()
        
        if not self.blocked_file.exists():
            logger.warning(f"Blocked domains file not found: {self.blocked_file}")
            return 0
        
        count = 0
        
        try:
            with open(self.blocked_file, "r") as f:
                for line in f:
                    line = line.strip()
                    
                    # Skip empty lines and comments
                    if not line or line.startswith("#"):
                        continue
                    
                    # Canonicalize: lowercase
                    entry = line.lower()
                    
                    # Check for wildcard pattern
                    if entry.startswith("*."):
                        if self.enable_wildcard:
                            # Store suffix (without *.)
                            suffix = entry[2:]
                            self._blocked_wildcards.append(suffix)
                            count += 1
                    else:
                        self._blocked_exact.add(entry)
                        count += 1
            
            # Compile wildcard pattern for efficient matching
            if self._blocked_wildcards:
                pattern_parts = [re.escape(s) for s in self._blocked_wildcards]
                # Match domain ending with any of the suffixes
                pattern = r"(?:^|\.)" + "(" + "|".join(pattern_parts) + ")$"
                self._wildcard_pattern = re.compile(pattern)
            
            logger.info(f"Loaded {count} blocked entries from {self.blocked_file}")
            
        except Exception as e:
            logger.error(f"Error loading blocked domains: {e}")
        
        return count
    
    def is_blocked(self, host: str) -> bool:
        """
        Check if a host is blocked.
        
        Args:
            host: Hostname or IP address to check
            
        Returns:
            True if the host is blocked, False otherwise
        """
        if not host:
            return False
        
        # Canonicalize: lowercase, strip whitespace
        host = host.lower().strip()
        
        # Check exact match
        if host in self._blocked_exact:
            return True
        
        # Check wildcard match (suffix matching)
        if self.enable_wildcard and self._wildcard_pattern:
            if self._wildcard_pattern.search(host):
                return True
        
        return False
    
    def add_blocked(self, host: str) -> None:
        """
        Add a host to the blocked list (runtime only, not persisted).
        
        Args:
            host: Hostname or IP to block
        """
        self._blocked_exact.add(host.lower().strip())
    
    def remove_blocked(self, host: str) -> bool:
        """
        Remove a host from the blocked list (runtime only).
        
        Returns True if the host was in the list.
        """
        host = host.lower().strip()
        if host in self._blocked_exact:
            self._blocked_exact.discard(host)
            return True
        return False
    
    @property
    def blocked_count(self) -> int:
        """Return total number of blocked entries."""
        return len(self._blocked_exact) + len(self._blocked_wildcards)

