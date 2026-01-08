"""
Integration tests for the proxy server.

These tests verify end-to-end functionality of the proxy.
Some tests require network access and run against real endpoints.
"""

import asyncio
import pytest
from pathlib import Path
import tempfile
import socket
import time
import subprocess
import sys
import os

from src.config import ProxyConfig, load_config
from src.server import ProxyServer
from src.parser import parse_request, ParseError


class TestConfig:
    """Tests for configuration loading."""
    
    def test_default_config(self):
        """Default configuration values."""
        config = ProxyConfig()
        
        assert config.host == "127.0.0.1"
        assert config.port == 8888
        assert config.max_connections == 100
        assert config.client_read_timeout == 30.0
    
    def test_config_validation(self):
        """Configuration validation catches errors."""
        config = ProxyConfig(port=99999)
        errors = config.validate()
        
        assert len(errors) > 0
        assert any("port" in e.lower() for e in errors)
    
    def test_load_config_file(self):
        """Load configuration from TOML file."""
        with tempfile.NamedTemporaryFile(mode="w", suffix=".toml", delete=False) as f:
            f.write("""
[server]
host = "0.0.0.0"
port = 9999

[concurrency]
max_connections = 50

[timeouts]
client_read = 60.0
""")
            config_path = Path(f.name)
        
        try:
            config = load_config(config_path)
            
            assert config.host == "0.0.0.0"
            assert config.port == 9999
            assert config.max_connections == 50
            assert config.client_read_timeout == 60.0
        finally:
            config_path.unlink()


@pytest.mark.asyncio
class TestServerLifecycle:
    """Tests for server start/stop lifecycle."""
    
    async def test_server_starts_and_stops(self):
        """Server can start and stop cleanly."""
        with tempfile.NamedTemporaryFile(mode="w", suffix=".txt", delete=False) as f:
            blocked_file = Path(f.name)
        
        try:
            config = ProxyConfig(
                port=0,  # Use random available port
                blocked_domains_file=blocked_file,
            )
            
            server = ProxyServer(config)
            
            await server.start()
            assert server.server is not None
            
            await server.stop()
        finally:
            blocked_file.unlink()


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
class TestParserIntegration:
    """Integration tests for HTTP parsing."""
    
    async def test_parse_absolute_uri(self):
        """Parse proxy-style absolute URI request."""
        raw = (
            b"GET http://example.com/path HTTP/1.1\r\n"
            b"Host: example.com\r\n"
            b"User-Agent: test\r\n"
            b"\r\n"
        )
        reader = AsyncStreamReader(raw)
        request = await parse_request(reader)
        
        assert request.method == "GET"
        assert request.host == "example.com"
        assert request.port == 80
        assert request.path == "/path"
    
    async def test_parse_post_with_body(self):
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
        assert request.body_start == b'{"key":"val"}'
    
    async def test_parse_connect(self):
        """Parse CONNECT request for HTTPS tunneling."""
        raw = (
            b"CONNECT example.com:443 HTTP/1.1\r\n"
            b"Host: example.com:443\r\n"
            b"\r\n"
        )
        reader = AsyncStreamReader(raw)
        request = await parse_request(reader)
        
        assert request.method == "CONNECT"
        assert request.host == "example.com"
        assert request.port == 443
        assert request.is_connect is True
    
    async def test_parse_malformed_request(self):
        """Malformed request raises ParseError."""
        raw = b"INVALID REQUEST LINE\r\n\r\n"
        reader = AsyncStreamReader(raw)
        
        with pytest.raises(ParseError):
            await parse_request(reader)
    
    async def test_parse_empty_request(self):
        """Empty request raises ParseError."""
        raw = b""
        reader = AsyncStreamReader(raw)
        
        with pytest.raises(ParseError, match="Empty request"):
            await parse_request(reader)


@pytest.mark.asyncio
class TestEndToEnd:
    """
    End-to-end tests that run the actual proxy server.
    
    These tests require network access and start a real server.
    """
    
    @pytest.fixture
    async def proxy_server(self):
        """Start a proxy server for testing."""
        with tempfile.NamedTemporaryFile(mode="w", suffix=".txt", delete=False) as f:
            f.write("# Blocked domains\n")
            f.write("blocked-test.example.com\n")
            blocked_file = Path(f.name)
        
        # Find available port
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        sock.close()
        
        config = ProxyConfig(
            host="127.0.0.1",
            port=port,
            blocked_domains_file=blocked_file,
        )
        
        server = ProxyServer(config)
        await server.start()
        
        yield server, port
        
        await server.stop()
        blocked_file.unlink()
    
    async def test_proxy_accepts_connection(self, proxy_server):
        """Proxy accepts TCP connection."""
        server, port = proxy_server
        
        reader, writer = await asyncio.open_connection("127.0.0.1", port)
        
        # Send a simple request
        writer.write(b"GET http://example.com/ HTTP/1.1\r\nHost: example.com\r\n\r\n")
        await writer.drain()
        
        # Read response (with timeout)
        response = await asyncio.wait_for(reader.read(1024), timeout=10.0)
        
        # Should get some response
        assert len(response) > 0
        assert b"HTTP/" in response
        
        writer.close()
        await writer.wait_closed()


class TestCurlCommands:
    """
    Documentation of curl commands for manual testing.
    
    These are not automated tests, but serve as documentation
    for manual testing procedures.
    """
    
    def test_document_curl_commands(self):
        """Document curl commands for testing."""
        commands = """
        # Start the proxy server first:
        python -m src.main --port 8888
        
        # Basic HTTP GET:
        curl -x localhost:8888 http://example.com
        
        # HEAD request:
        curl -x localhost:8888 -I http://example.com
        
        # POST with data:
        curl -x localhost:8888 -X POST -d "key=value" http://httpbingo.org/post
        
        # Verbose output (see headers):
        curl -x localhost:8888 -v http://example.com
        
        # Test blocked domain (httpbin.org is in blocked list):
        curl -x localhost:8888 http://httpbin.org
        # Expected: 403 Forbidden
        
        # Concurrent requests:
        for i in {1..10}; do curl -x localhost:8888 http://example.com & done; wait
        
        # Malformed request with netcat:
        echo -e "INVALID\\r\\n\\r\\n" | nc localhost 8888
        # Expected: 400 Bad Request
        
        # HTTPS tunneling (when supported):
        curl -x localhost:8888 https://example.com
        """
        
        # This test always passes - it's documentation
        assert True
