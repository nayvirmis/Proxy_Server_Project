"""
Tests for HTTP request parser.
"""

import asyncio
import pytest

from src.parser import (
    parse_request,
    _parse_request_line,
    _parse_headers,
    _parse_host_header,
    ParseError,
    HttpRequest,
)


class TestParseRequestLine:
    """Tests for request line parsing."""
    
    def test_simple_get(self):
        """Parse simple GET request."""
        method, target, version, host, port, path = _parse_request_line(
            "GET /index.html HTTP/1.1"
        )
        assert method == "GET"
        assert target == "/index.html"
        assert version == "HTTP/1.1"
        assert path == "/index.html"
        assert host == ""  # Will come from Host header
    
    def test_absolute_uri(self):
        """Parse proxy-style absolute URI."""
        method, target, version, host, port, path = _parse_request_line(
            "GET http://example.com/path HTTP/1.1"
        )
        assert method == "GET"
        assert host == "example.com"
        assert port == 80
        assert path == "/path"
    
    def test_absolute_uri_with_port(self):
        """Parse absolute URI with explicit port."""
        method, target, version, host, port, path = _parse_request_line(
            "GET http://example.com:8080/test HTTP/1.1"
        )
        assert host == "example.com"
        assert port == 8080
        assert path == "/test"
    
    def test_absolute_uri_with_query(self):
        """Parse absolute URI with query string."""
        method, target, version, host, port, path = _parse_request_line(
            "GET http://example.com/search?q=test HTTP/1.1"
        )
        assert path == "/search?q=test"
    
    def test_connect_method(self):
        """Parse CONNECT method for HTTPS tunneling."""
        method, target, version, host, port, path = _parse_request_line(
            "CONNECT example.com:443 HTTP/1.1"
        )
        assert method == "CONNECT"
        assert host == "example.com"
        assert port == 443
        assert path == ""
    
    def test_post_method(self):
        """Parse POST request."""
        method, target, version, host, port, path = _parse_request_line(
            "POST /api/data HTTP/1.1"
        )
        assert method == "POST"
        assert path == "/api/data"
    
    def test_invalid_method(self):
        """Reject invalid HTTP method."""
        with pytest.raises(ParseError, match="Invalid method"):
            _parse_request_line("INVALID /path HTTP/1.1")
    
    def test_invalid_format(self):
        """Reject malformed request line."""
        with pytest.raises(ParseError, match="Invalid request line"):
            _parse_request_line("GET /path")
    
    def test_invalid_version(self):
        """Reject invalid HTTP version."""
        with pytest.raises(ParseError, match="Invalid HTTP version"):
            _parse_request_line("GET /path HTTTP/1.1")


class TestParseHeaders:
    """Tests for header parsing."""
    
    def test_simple_headers(self):
        """Parse simple headers."""
        lines = [
            "Host: example.com",
            "User-Agent: curl/7.68.0",
            "Accept: */*",
        ]
        headers = _parse_headers(lines)
        assert headers["Host"] == "example.com"
        assert headers["User-Agent"] == "curl/7.68.0"
        assert headers["Accept"] == "*/*"
    
    def test_header_with_colon_in_value(self):
        """Parse header with colon in value."""
        lines = ["Location: http://example.com/path"]
        headers = _parse_headers(lines)
        assert headers["Location"] == "http://example.com/path"
    
    def test_header_with_whitespace(self):
        """Parse header with extra whitespace."""
        lines = ["Content-Type:   application/json  "]
        headers = _parse_headers(lines)
        assert headers["Content-Type"] == "application/json"
    
    def test_empty_lines_ignored(self):
        """Empty lines are skipped."""
        lines = ["Host: example.com", "", "Accept: */*"]
        headers = _parse_headers(lines)
        assert len(headers) == 2
    
    def test_continuation_header(self):
        """Parse multi-line header continuation."""
        lines = [
            "X-Custom: first part",
            " second part",
        ]
        headers = _parse_headers(lines)
        assert headers["X-Custom"] == "first part second part"
    
    def test_null_byte_rejected(self):
        """Null bytes in headers are rejected."""
        lines = ["X-Bad: value\x00with\x00nulls"]
        with pytest.raises(ParseError, match="Null byte"):
            _parse_headers(lines)


class TestParseHostHeader:
    """Tests for Host header parsing."""
    
    def test_simple_host(self):
        """Parse simple hostname."""
        host, port = _parse_host_header("example.com")
        assert host == "example.com"
        assert port == 80
    
    def test_host_with_port(self):
        """Parse hostname with port."""
        host, port = _parse_host_header("example.com:8080")
        assert host == "example.com"
        assert port == 8080
    
    def test_host_with_whitespace(self):
        """Parse hostname with whitespace."""
        host, port = _parse_host_header("  example.com  ")
        assert host == "example.com"
    
    def test_ipv6_host(self):
        """Parse IPv6 address with brackets."""
        host, port = _parse_host_header("[::1]:8080")
        assert host == "::1"
        assert port == 8080


class TestHttpRequest:
    """Tests for HttpRequest dataclass."""
    
    def test_build_upstream_request(self):
        """Build request for upstream server."""
        request = HttpRequest(
            method="GET",
            path="/path",
            version="HTTP/1.1",
            host="example.com",
            port=80,
            headers={"Host": "example.com", "Accept": "*/*"},
        )
        
        upstream = request.build_upstream_request()
        
        assert b"GET /path HTTP/1.1\r\n" in upstream
        assert b"Host: example.com\r\n" in upstream
        assert b"Accept: */*\r\n" in upstream
        assert b"Connection: close\r\n" in upstream
        assert upstream.endswith(b"\r\n\r\n")
    
    def test_is_connect(self):
        """Check CONNECT detection."""
        request = HttpRequest(
            method="CONNECT",
            path="",
            version="HTTP/1.1",
            host="example.com",
            port=443,
        )
        assert request.is_connect is True
        
        request.method = "GET"
        assert request.is_connect is False
    
    def test_request_line_property(self):
        """Request line for logging."""
        request = HttpRequest(
            method="GET",
            path="/test",
            version="HTTP/1.1",
            host="example.com",
            port=80,
        )
        assert request.request_line == "GET /test HTTP/1.1"


class AsyncStreamReader:
    """Mock async stream reader for testing."""
    
    def __init__(self, data: bytes):
        self.data = data
        self.pos = 0
    
    async def read(self, n: int) -> bytes:
        chunk = self.data[self.pos:self.pos + n]
        self.pos += n
        return chunk


@pytest.mark.asyncio
class TestParseRequest:
    """Integration tests for full request parsing."""
    
    async def test_simple_get_request(self):
        """Parse complete GET request."""
        raw = (
            b"GET http://example.com/path HTTP/1.1\r\n"
            b"Host: example.com\r\n"
            b"Accept: */*\r\n"
            b"\r\n"
        )
        reader = AsyncStreamReader(raw)
        request = await parse_request(reader)
        
        assert request.method == "GET"
        assert request.host == "example.com"
        assert request.port == 80
        assert request.path == "/path"
    
    async def test_post_request_with_content_length(self):
        """Parse POST request with Content-Length."""
        raw = (
            b"POST http://example.com/api HTTP/1.1\r\n"
            b"Host: example.com\r\n"
            b"Content-Type: application/json\r\n"
            b"Content-Length: 13\r\n"
            b"\r\n"
            b'{"key":"val"}'
        )
        reader = AsyncStreamReader(raw)
        request = await parse_request(reader)
        
        assert request.method == "POST"
        assert request.content_length == 13
        # Body bytes read with headers should be captured
        assert request.body_start == b'{"key":"val"}'
    
    async def test_empty_request_raises(self):
        """Empty request raises ParseError."""
        reader = AsyncStreamReader(b"")
        with pytest.raises(ParseError, match="Empty request"):
            await parse_request(reader)
    
    async def test_host_canonicalization(self):
        """Host is canonicalized to lowercase."""
        raw = (
            b"GET http://EXAMPLE.COM/path HTTP/1.1\r\n"
            b"Host: EXAMPLE.COM\r\n"
            b"\r\n"
        )
        reader = AsyncStreamReader(raw)
        request = await parse_request(reader)
        
        assert request.host == "example.com"
    
    async def test_partial_headers(self):
        """Headers split across multiple reads."""
        # This simulates the case where headers arrive in chunks
        raw = (
            b"GET http://example.com/ HTTP/1.1\r\n"
            b"Host: example.com\r\n"
            b"\r\n"
        )
        reader = AsyncStreamReader(raw)
        request = await parse_request(reader)
        
        assert request.method == "GET"
        assert request.host == "example.com"
