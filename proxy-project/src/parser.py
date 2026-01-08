"""
HTTP Request Parser

Parses HTTP/1.1 request lines and headers from incoming connections.
Handles both absolute URIs (proxy requests) and relative paths.

CORRECTNESS NOTES:
- Header accumulation: reads byte-by-byte until \\r\\n\\r\\n terminator
- Does NOT assume recv/read gets full headers in one call
- Validates against size limits during accumulation
"""

import asyncio
from dataclasses import dataclass, field
from typing import Optional
from urllib.parse import urlparse

from .logger import get_logger

logger = get_logger(__name__)

# Constants
MAX_HEADER_SIZE = 64 * 1024  # 64 KB max header size
MAX_HEADERS = 100  # Maximum number of headers
MAX_REQUEST_LINE = 8 * 1024  # 8 KB max request line
HEADER_TERMINATOR = b"\r\n\r\n"
READ_CHUNK_SIZE = 4096  # Bytes to read per iteration


class ParseError(Exception):
    """Raised when HTTP parsing fails."""
    pass


@dataclass
class HttpRequest:
    """Parsed HTTP request."""
    
    method: str
    path: str
    version: str
    host: str
    port: int
    headers: dict[str, str] = field(default_factory=dict)
    raw_headers: bytes = b""
    content_length: int = 0
    # Store any body bytes that were read with headers
    body_start: bytes = b""
    
    @property
    def is_connect(self) -> bool:
        return self.method == "CONNECT"
    
    @property
    def request_line(self) -> str:
        """Original request line for logging."""
        if self.method == "CONNECT":
            return f"{self.method} {self.host}:{self.port} {self.version}"
        return f"{self.method} {self.path} {self.version}"
    
    def build_upstream_request(self) -> bytes:
        """
        Build the HTTP request to send to upstream server.
        
        Converts absolute URI to relative path for upstream.
        """
        # Rebuild request line with relative path
        request_line = f"{self.method} {self.path} {self.version}\r\n"
        
        # Rebuild headers (ensuring Host is present)
        header_lines = []
        host_added = False
        
        for name, value in self.headers.items():
            # Skip hop-by-hop headers that shouldn't be forwarded
            if name.lower() in ("proxy-connection", "proxy-authorization", "connection"):
                continue
            if name.lower() == "host":
                host_added = True
            header_lines.append(f"{name}: {value}\r\n")
        
        if not host_added:
            header_lines.insert(0, f"Host: {self.host}\r\n")
        
        # Add Connection: close since we don't support keep-alive
        header_lines.append("Connection: close\r\n")
        
        # Build full request
        request = request_line + "".join(header_lines) + "\r\n"
        return request.encode("utf-8")


async def parse_request(reader: asyncio.StreamReader) -> HttpRequest:
    """
    Parse an HTTP request from the stream.
    
    Reads headers (until \\r\\n\\r\\n), parses request line and headers,
    and returns structured HttpRequest.
    
    This function properly handles partial reads by accumulating bytes
    until the complete header terminator is found.
    """
    # Read headers until we find the terminator
    header_data, body_start = await _read_until_headers_complete(reader)
    
    if not header_data:
        raise ParseError("Empty request")
    
    # Split into lines
    try:
        header_text = header_data.decode("utf-8", errors="replace")
    except Exception as e:
        raise ParseError(f"Failed to decode headers: {e}")
    
    lines = header_text.split("\r\n")
    if not lines:
        raise ParseError("No request line")
    
    # Parse request line
    request_line = lines[0]
    
    # Validate request line length
    if len(request_line) > MAX_REQUEST_LINE:
        raise ParseError(f"Request line too long (>{MAX_REQUEST_LINE} bytes)")
    
    method, target, version, host, port, path = _parse_request_line(request_line)
    
    # Parse headers
    headers = _parse_headers(lines[1:])
    
    # Extract host from headers if not in URI
    if not host:
        host_header = headers.get("Host", headers.get("host", ""))
        if not host_header:
            raise ParseError("Missing Host header")
        host, port = _parse_host_header(host_header, port)
    
    # Canonicalize host (lowercase)
    host = host.lower().strip()
    
    # Get Content-Length if present
    content_length = 0
    cl_header = headers.get("Content-Length", headers.get("content-length", ""))
    if cl_header:
        try:
            content_length = int(cl_header)
            if content_length < 0:
                raise ParseError(f"Invalid Content-Length: {cl_header}")
        except ValueError:
            raise ParseError(f"Invalid Content-Length: {cl_header}")
    
    return HttpRequest(
        method=method,
        path=path,
        version=version,
        host=host,
        port=port,
        headers=headers,
        raw_headers=header_data,
        content_length=content_length,
        body_start=body_start,
    )


async def _read_until_headers_complete(reader: asyncio.StreamReader) -> tuple[bytes, bytes]:
    """
    Read from stream until we find the header terminator (\\r\\n\\r\\n).
    
    CORRECTNESS: This function accumulates bytes in a loop, handling
    the case where recv/read returns partial data. It does NOT assume
    headers arrive in a single read.
    
    Returns:
        Tuple of (header_bytes, body_start_bytes)
        - header_bytes: Everything before the \\r\\n\\r\\n terminator
        - body_start_bytes: Any bytes read after the terminator (start of body)
    """
    buffer = b""
    
    while True:
        # Check size limit BEFORE reading more
        if len(buffer) > MAX_HEADER_SIZE:
            raise ParseError(f"Headers too large (>{MAX_HEADER_SIZE} bytes)")
        
        # Try to read more data
        try:
            chunk = await reader.read(READ_CHUNK_SIZE)
        except ConnectionResetError:
            raise ParseError("Connection reset by client")
        except Exception as e:
            raise ParseError(f"Read error: {e}")
        
        if not chunk:
            # EOF - client closed connection
            if buffer:
                raise ParseError("Connection closed before headers complete")
            raise ParseError("Empty request")
        
        buffer += chunk
        
        # Check for header terminator
        if HEADER_TERMINATOR in buffer:
            terminator_pos = buffer.index(HEADER_TERMINATOR)
            header_data = buffer[:terminator_pos]
            # Everything after terminator is start of body
            body_start = buffer[terminator_pos + len(HEADER_TERMINATOR):]
            return header_data, body_start
    
    # Unreachable, but satisfies type checker
    return buffer, b""


def _parse_request_line(line: str) -> tuple[str, str, str, str, int, str]:
    """
    Parse HTTP request line.
    
    Formats:
      - GET /path HTTP/1.1 (relative, need Host header)
      - GET http://example.com/path HTTP/1.1 (absolute URI)
      - CONNECT example.com:443 HTTP/1.1 (CONNECT method)
    
    Returns: (method, target, version, host, port, path)
    """
    parts = line.split(" ")
    if len(parts) != 3:
        raise ParseError(f"Invalid request line: {line[:100]}")
    
    method, target, version = parts
    
    # Validate method
    valid_methods = {"GET", "POST", "PUT", "DELETE", "HEAD", "OPTIONS", "PATCH", "CONNECT"}
    if method not in valid_methods:
        raise ParseError(f"Invalid method: {method}")
    
    # Validate version
    if not version.startswith("HTTP/"):
        raise ParseError(f"Invalid HTTP version: {version}")
    
    # Parse target based on method and format
    host = ""
    port = 80
    path = target
    
    if method == "CONNECT":
        # CONNECT host:port
        if ":" in target:
            host, port_str = target.rsplit(":", 1)
            try:
                port = int(port_str)
            except ValueError:
                raise ParseError(f"Invalid port in CONNECT: {target}")
        else:
            host = target
            port = 443  # Default HTTPS port
        path = ""
    elif target.startswith("http://") or target.startswith("https://"):
        # Absolute URI
        parsed = urlparse(target)
        host = parsed.hostname or ""
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        path = parsed.path or "/"
        if parsed.query:
            path += "?" + parsed.query
    else:
        # Relative path - host will come from Host header
        path = target
    
    return method, target, version, host, port, path


def _parse_headers(lines: list[str]) -> dict[str, str]:
    """
    Parse HTTP headers from lines.
    
    Returns dictionary with header names and values.
    Handles multi-line headers (continuation with whitespace).
    """
    headers: dict[str, str] = {}
    current_name = ""
    
    for line in lines:
        if not line:
            continue
        
        # Reject null bytes (security)
        if "\x00" in line:
            raise ParseError("Null byte in header")
        
        # Check for header continuation (starts with whitespace)
        if line[0] in (" ", "\t"):
            if current_name:
                headers[current_name] += " " + line.strip()
            continue
        
        # Parse header line
        if ":" not in line:
            continue  # Skip malformed lines
        
        name, value = line.split(":", 1)
        name = name.strip()
        value = value.strip()
        
        if not name:
            continue
        
        # Check header count limit
        if len(headers) >= MAX_HEADERS:
            raise ParseError(f"Too many headers (>{MAX_HEADERS})")
        
        headers[name] = value
        current_name = name
    
    return headers


def _parse_host_header(host_header: str, default_port: int = 80) -> tuple[str, int]:
    """Parse Host header value into host and port."""
    host_header = host_header.strip()
    
    # Handle IPv6 addresses in brackets
    if host_header.startswith("["):
        bracket_end = host_header.find("]")
        if bracket_end == -1:
            raise ParseError(f"Invalid IPv6 host: {host_header}")
        host = host_header[1:bracket_end]
        remainder = host_header[bracket_end + 1:]
        if remainder.startswith(":"):
            try:
                port = int(remainder[1:])
            except ValueError:
                raise ParseError(f"Invalid port in host: {host_header}")
        else:
            port = default_port
    elif ":" in host_header:
        # host:port format
        host, port_str = host_header.rsplit(":", 1)
        try:
            port = int(port_str)
        except ValueError:
            # Might be IPv6 without brackets
            host = host_header
            port = default_port
    else:
        host = host_header
        port = default_port
    
    return host, port
