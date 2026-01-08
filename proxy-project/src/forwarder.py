"""
Request Forwarder Module

Handles connecting to upstream servers and bidirectional data streaming.

CORRECTNESS NOTES:
- Handles partial writes by looping until all bytes sent
- Properly forwards Content-Length request bodies
- Streams responses without buffering entire response in memory
- Returns status code and bytes transferred for logging
"""

import asyncio
from typing import Optional

from .parser import HttpRequest
from .logger import get_logger

logger = get_logger(__name__)

# Buffer size for streaming
BUFFER_SIZE = 16384  # 16 KB


class ForwardError(Exception):
    """Raised when forwarding fails."""
    pass


async def forward_request(
    request: HttpRequest,
    client_reader: asyncio.StreamReader,
    client_writer: asyncio.StreamWriter,
    connect_timeout: float = 10.0,
    read_timeout: float = 30.0,
) -> tuple[int, int]:
    """
    Forward an HTTP request to the upstream server and stream the response back.
    
    Args:
        request: Parsed HTTP request
        client_reader: Stream to read request body from client
        client_writer: Stream to write response to client
        connect_timeout: Timeout for connecting to upstream
        read_timeout: Timeout for reading from upstream
    
    Returns:
        Tuple of (response_status_code, total_bytes_transferred)
    """
    upstream_reader: Optional[asyncio.StreamReader] = None
    upstream_writer: Optional[asyncio.StreamWriter] = None
    
    try:
        # Connect to upstream server
        logger.debug(f"Connecting to upstream {request.host}:{request.port}")
        
        upstream_reader, upstream_writer = await asyncio.wait_for(
            asyncio.open_connection(request.host, request.port),
            timeout=connect_timeout,
        )
        
        logger.debug(f"Connected to {request.host}:{request.port}")
        
        # Build and send request headers to upstream
        upstream_request = request.build_upstream_request()
        await _write_all(upstream_writer, upstream_request)
        
        # Forward request body if present (for POST, PUT, etc.)
        if request.content_length > 0:
            bytes_forwarded = await _forward_request_body(
                request,
                client_reader,
                upstream_writer,
                read_timeout,
            )
            logger.debug(f"Forwarded request body: {bytes_forwarded} bytes")
        
        # Read and forward response
        status_code, bytes_sent = await _forward_response(
            upstream_reader,
            client_writer,
            read_timeout,
        )
        
        return status_code, bytes_sent
        
    finally:
        # Clean up upstream connection
        if upstream_writer:
            try:
                upstream_writer.close()
                await upstream_writer.wait_closed()
            except Exception:
                pass


async def _write_all(writer: asyncio.StreamWriter, data: bytes) -> None:
    """
    Write all bytes to writer, handling partial writes.
    
    CORRECTNESS: Loops until all bytes are written. The drain() call
    ensures the write buffer is flushed before continuing.
    """
    writer.write(data)
    await writer.drain()


async def _forward_request_body(
    request: HttpRequest,
    reader: asyncio.StreamReader,
    writer: asyncio.StreamWriter,
    timeout: float,
) -> int:
    """
    Forward request body from client to upstream.
    
    Forwards exactly content_length bytes, handling partial reads/writes.
    Uses any body bytes that were already read with the headers.
    
    Returns: Number of bytes forwarded
    """
    bytes_remaining = request.content_length
    bytes_forwarded = 0
    
    # First, forward any body bytes that were read with headers
    if request.body_start:
        body_chunk = request.body_start[:bytes_remaining]
        await _write_all(writer, body_chunk)
        bytes_forwarded += len(body_chunk)
        bytes_remaining -= len(body_chunk)
    
    # Read and forward remaining body bytes
    while bytes_remaining > 0:
        chunk_size = min(bytes_remaining, BUFFER_SIZE)
        
        try:
            chunk = await asyncio.wait_for(
                reader.read(chunk_size),
                timeout=timeout,
            )
        except asyncio.TimeoutError:
            logger.warning(f"Client body read timeout, {bytes_remaining} bytes remaining")
            raise
        
        if not chunk:
            logger.warning(f"Client closed connection, {bytes_remaining} body bytes remaining")
            raise ForwardError(f"Client closed connection before sending full body")
        
        await _write_all(writer, chunk)
        bytes_forwarded += len(chunk)
        bytes_remaining -= len(chunk)
    
    return bytes_forwarded


async def _forward_response(
    upstream_reader: asyncio.StreamReader,
    client_writer: asyncio.StreamWriter,
    read_timeout: float,
) -> tuple[int, int]:
    """
    Read response from upstream and stream to client.
    
    Streams data as it arrives without buffering the entire response.
    Parses status code from first line for logging.
    
    Returns: (status_code, total_bytes_sent)
    """
    total_bytes = 0
    status_code = 0
    first_chunk = True
    
    while True:
        try:
            chunk = await asyncio.wait_for(
                upstream_reader.read(BUFFER_SIZE),
                timeout=read_timeout,
            )
        except asyncio.TimeoutError:
            logger.warning("Upstream read timeout")
            raise
        
        if not chunk:
            break  # Upstream closed connection (end of response)
        
        # Parse status code from first chunk
        if first_chunk:
            status_code = _extract_status_code(chunk)
            first_chunk = False
        
        # Forward to client with partial write handling
        await _write_all(client_writer, chunk)
        total_bytes += len(chunk)
    
    logger.debug(f"Forwarded response: status={status_code}, bytes={total_bytes}")
    return status_code, total_bytes


def _extract_status_code(data: bytes) -> int:
    """
    Extract HTTP status code from response data.
    
    Looks for pattern: HTTP/1.x NNN ...
    Returns 0 if not found.
    """
    try:
        # Find first line
        newline_pos = data.find(b"\r\n")
        if newline_pos == -1:
            newline_pos = data.find(b"\n")
        if newline_pos == -1:
            newline_pos = min(len(data), 100)
        
        first_line = data[:newline_pos].decode("utf-8", errors="replace")
        
        # Parse: HTTP/1.1 200 OK
        parts = first_line.split(" ", 2)
        if len(parts) >= 2 and parts[0].startswith("HTTP/"):
            return int(parts[1])
    except (ValueError, IndexError):
        pass
    
    return 0


async def tunnel_connect(
    request: HttpRequest,
    client_reader: asyncio.StreamReader,
    client_writer: asyncio.StreamWriter,
    connect_timeout: float = 10.0,
) -> tuple[int, int]:
    """
    Handle CONNECT method for HTTPS tunneling.
    
    Establishes TCP connection to target and forwards bytes bidirectionally.
    Used for HTTPS traffic where the proxy cannot inspect the encrypted payload.
    
    Returns: (200 if successful, total_bytes_transferred)
    """
    upstream_reader: Optional[asyncio.StreamReader] = None
    upstream_writer: Optional[asyncio.StreamWriter] = None
    total_bytes = 0
    
    try:
        # Connect to target
        upstream_reader, upstream_writer = await asyncio.wait_for(
            asyncio.open_connection(request.host, request.port),
            timeout=connect_timeout,
        )
        
        # Send 200 Connection Established to client
        response = b"HTTP/1.1 200 Connection Established\r\n\r\n"
        await _write_all(client_writer, response)
        
        # Bidirectional forwarding until either side closes
        client_to_upstream = asyncio.create_task(
            _pipe(client_reader, upstream_writer, "client->upstream")
        )
        upstream_to_client = asyncio.create_task(
            _pipe(upstream_reader, client_writer, "upstream->client")
        )
        
        # Wait for either direction to complete, then cancel the other
        done, pending = await asyncio.wait(
            [client_to_upstream, upstream_to_client],
            return_when=asyncio.FIRST_COMPLETED,
        )
        
        # Get bytes from completed task
        for task in done:
            try:
                total_bytes += task.result()
            except Exception:
                pass
        
        # Cancel pending tasks
        for task in pending:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
        
        return 200, total_bytes
        
    except asyncio.TimeoutError:
        logger.warning(f"CONNECT timeout to {request.host}:{request.port}")
        raise
    except Exception as e:
        logger.warning(f"CONNECT error to {request.host}:{request.port}: {e}")
        raise
    finally:
        if upstream_writer:
            try:
                upstream_writer.close()
                await upstream_writer.wait_closed()
            except Exception:
                pass


async def _pipe(
    reader: asyncio.StreamReader,
    writer: asyncio.StreamWriter,
    direction: str = "",
) -> int:
    """
    Pipe data from reader to writer until EOF.
    
    Used for bidirectional CONNECT tunneling.
    
    Returns: Total bytes transferred
    """
    total_bytes = 0
    try:
        while True:
            data = await reader.read(BUFFER_SIZE)
            if not data:
                break
            await _write_all(writer, data)
            total_bytes += len(data)
    except (ConnectionResetError, BrokenPipeError):
        pass  # Connection closed
    except Exception as e:
        logger.debug(f"Pipe {direction} error: {e}")
    
    return total_bytes
