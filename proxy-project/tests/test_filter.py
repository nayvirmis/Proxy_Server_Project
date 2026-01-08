"""
Tests for domain/IP filtering.
"""

import pytest
import tempfile
from pathlib import Path

from src.filter import DomainFilter


class TestDomainFilter:
    """Tests for DomainFilter class."""
    
    @pytest.fixture
    def temp_blocked_file(self):
        """Create a temporary blocked domains file."""
        with tempfile.NamedTemporaryFile(mode="w", suffix=".txt", delete=False) as f:
            f.write("# Comment line\n")
            f.write("blocked.com\n")
            f.write("UPPERCASE.ORG\n")
            f.write("  whitespace.net  \n")
            f.write("192.0.2.1\n")
            f.write("\n")  # Empty line
            f.write("*.wildcard.com\n")
            return Path(f.name)
    
    def test_load_blocked_domains(self, temp_blocked_file):
        """Load blocked domains from file."""
        filter = DomainFilter(temp_blocked_file)
        count = filter.load()
        
        # Should load 4 exact entries (wildcard only if enabled)
        assert count == 4
        assert filter.blocked_count == 4
    
    def test_exact_match_blocking(self, temp_blocked_file):
        """Exact domain match is blocked."""
        filter = DomainFilter(temp_blocked_file)
        filter.load()
        
        assert filter.is_blocked("blocked.com") is True
        assert filter.is_blocked("allowed.com") is False
    
    def test_case_insensitive(self, temp_blocked_file):
        """Matching is case-insensitive."""
        filter = DomainFilter(temp_blocked_file)
        filter.load()
        
        assert filter.is_blocked("BLOCKED.COM") is True
        assert filter.is_blocked("Blocked.Com") is True
        assert filter.is_blocked("uppercase.org") is True
    
    def test_whitespace_handling(self, temp_blocked_file):
        """Whitespace in entries is trimmed."""
        filter = DomainFilter(temp_blocked_file)
        filter.load()
        
        assert filter.is_blocked("whitespace.net") is True
    
    def test_ip_blocking(self, temp_blocked_file):
        """IP addresses are blocked."""
        filter = DomainFilter(temp_blocked_file)
        filter.load()
        
        assert filter.is_blocked("192.0.2.1") is True
        assert filter.is_blocked("192.0.2.2") is False
    
    def test_wildcard_matching_disabled(self, temp_blocked_file):
        """Wildcard matching when disabled."""
        filter = DomainFilter(temp_blocked_file, enable_wildcard=False)
        filter.load()
        
        # Without wildcard, subdomain is not blocked
        assert filter.is_blocked("sub.wildcard.com") is False
    
    def test_wildcard_matching_enabled(self, temp_blocked_file):
        """Wildcard matching when enabled."""
        filter = DomainFilter(temp_blocked_file, enable_wildcard=True)
        count = filter.load()
        
        # Should now include the wildcard entry
        assert count == 5
        
        # Subdomain should be blocked
        assert filter.is_blocked("sub.wildcard.com") is True
        assert filter.is_blocked("deep.sub.wildcard.com") is True
        
        # Exact match also works
        assert filter.is_blocked("wildcard.com") is True
    
    def test_empty_host(self, temp_blocked_file):
        """Empty host is not blocked."""
        filter = DomainFilter(temp_blocked_file)
        filter.load()
        
        assert filter.is_blocked("") is False
        assert filter.is_blocked(None) is False  # type: ignore
    
    def test_missing_file(self):
        """Missing blocked file doesn't crash."""
        filter = DomainFilter(Path("/nonexistent/path.txt"))
        count = filter.load()
        
        assert count == 0
        assert filter.is_blocked("anything.com") is False
    
    def test_runtime_add_blocked(self, temp_blocked_file):
        """Add blocked domain at runtime."""
        filter = DomainFilter(temp_blocked_file)
        filter.load()
        
        assert filter.is_blocked("newblock.com") is False
        
        filter.add_blocked("newblock.com")
        
        assert filter.is_blocked("newblock.com") is True
    
    def test_runtime_remove_blocked(self, temp_blocked_file):
        """Remove blocked domain at runtime."""
        filter = DomainFilter(temp_blocked_file)
        filter.load()
        
        assert filter.is_blocked("blocked.com") is True
        
        removed = filter.remove_blocked("blocked.com")
        
        assert removed is True
        assert filter.is_blocked("blocked.com") is False
    
    def test_remove_nonexistent(self, temp_blocked_file):
        """Remove non-existent domain returns False."""
        filter = DomainFilter(temp_blocked_file)
        filter.load()
        
        removed = filter.remove_blocked("notinlist.com")
        assert removed is False


class TestDomainFilterEdgeCases:
    """Edge case tests for filtering."""
    
    @pytest.fixture
    def empty_file(self):
        """Create empty blocked domains file."""
        with tempfile.NamedTemporaryFile(mode="w", suffix=".txt", delete=False) as f:
            return Path(f.name)
    
    @pytest.fixture
    def comment_only_file(self):
        """Create file with only comments."""
        with tempfile.NamedTemporaryFile(mode="w", suffix=".txt", delete=False) as f:
            f.write("# This is a comment\n")
            f.write("# Another comment\n")
            return Path(f.name)
    
    def test_empty_file(self, empty_file):
        """Empty file loads successfully."""
        filter = DomainFilter(empty_file)
        count = filter.load()
        
        assert count == 0
    
    def test_comment_only_file(self, comment_only_file):
        """File with only comments loads successfully."""
        filter = DomainFilter(comment_only_file)
        count = filter.load()
        
        assert count == 0

