"""
TCP Server Module

Handles connection lifecycle, concurrency management, and coordinates
request handling through parser, filter, and forwarder modules.

DESIGN NOTES:
- Uses asyncio for concurrent connection handling (event-driven I/O)
- Each connection is handled in a single request/response cycle, then closed
- Connection: close is used to simplify implementation (no keep-alive)
- Graceful shutdown on SIGINT/SIGTERM
"""

import asyncio
from typing import Optional
from datetime import datetime

from .config import ProxyConfig
from .logger import get_logger, AccessLogger
from .parser import parse_request, HttpRequest, ParseError
from .filter import DomainFilter
from .forwarder import forward_request, tunnel_connect, ForwardError

logger = get_logger(__name__)


class ProxyServer:
    """
    Async TCP proxy server using asyncio.
    
    Accepts client connections and handles HTTP proxy requests.
    
    LIMITATION: Each connection handles exactly one request/response cycle,
    then the connection is closed. HTTP keep-alive is not supported.
    This simplifies implementation and avoids complexities with persistent
    connections and request pipelining.
    """
    
    def __init__(self, config: ProxyConfig):
        self.config = config
        self.server: Optional[asyncio.Server] = None
        self.active_connections: int = 0
        self.filter = DomainFilter(config.blocked_domains_file, config.enable_wildcard)
        self._shutdown_event = asyncio.Event()
        self.access_logger: Optional[AccessLogger] = None
    
    async def start(self) -> None:
        """Start the proxy server."""
        # Load blocked domains
        self.filter.load()
        
        # Initialize access logger
        self.access_logger = AccessLogger(self.config.log_file)
        
        # Start TCP server
        self.server = await asyncio.start_server(
            self._handle_client,
            self.config.host,
            self.config.port,
            backlog=self.config.backlog,
        )
        
        logger.info(
            f"Server started on {self.config.host}:{self.config.port} "
            f"(max_connections={self.config.max_connections})"
        )
    
    async def stop(self) -> None:
        """Stop the server gracefully."""
        logger.info("Initiating graceful shutdown...")
        self._shutdown_event.set()
        
        if self.server:
            self.server.close()
            await self.server.wait_closed()
        
        # Close access logger
        if self.access_logger:
            self.access_logger.close()
        
        logger.info(f"Server stopped. Active connections at shutdown: {self.active_connections}")
    
    async def _handle_client(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
    ) -> None:
        """
        Handle a single client connection.
        
        This is the main entry point for each client connection.
        Processes exactly one request, then closes the connection.
        """
        client_addr = writer.get_extra_info("peername")
        client_str = f"{client_addr[0]}:{client_addr[1]}" if client_addr else "unknown"
        
        # Check connection limit
        if self.active_connections >= self.config.max_connections:
            logger.warning(f"Connection limit reached, rejecting {client_str}")
            await self._send_error(writer, 503, "Service Unavailable")
            await self._close_writer(writer)
            return
        
        self.active_connections += 1
        logger.debug(f"New connection from {client_str} (active: {self.active_connections})")
        
        try:
            await self._process_request(reader, writer, client_str)
        except asyncio.TimeoutError:
            logger.warning(f"Timeout for {client_str}")
            await self._send_error(writer, 408, "Request Timeout")
        except ConnectionResetError:
            logger.debug(f"Connection reset by {client_str}")
        except BrokenPipeError:
            logger.debug(f"Broken pipe for {client_str}")
        except Exception as e:
            logger.error(f"Error handling {client_str}: {e}", exc_info=True)
            await self._send_error(writer, 500, "Internal Server Error")
        finally:
            self.active_connections -= 1
            await self._close_writer(writer)
    
    async def _close_writer(self, writer: asyncio.StreamWriter) -> None:
        """Safely close a stream writer."""
        try:
            writer.close()
            await asyncio.wait_for(writer.wait_closed(), timeout=5.0)
        except Exception:
            pass
    
    async def _process_request(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
        client_str: str,
    ) -> None:
        """Parse and process a single HTTP request."""
        
        start_time = datetime.now()
        request: Optional[HttpRequest] = None
        status_code = 0
        bytes_transferred = 0
        action = "ALLOWED"
        
        try:
            # Read and parse request with timeout
            try:
                request = await asyncio.wait_for(
                    parse_request(reader),
                    timeout=self.config.client_read_timeout,
                )
            except ParseError as e:
                logger.warning(f"Parse error from {client_str}: {e}")
                status_code = 400
                await self._send_error(writer, 400, f"Bad Request: {e}")
                return
            
            host_port = f"{request.host}:{request.port}"
            logger.debug(f"{client_str} -> {request.method} {host_port}{request.path}")
            
            # Check filter
            if self.filter.is_blocked(request.host):
                logger.info(f"BLOCKED: {request.host} for {client_str}")
                action = "BLOCKED"
                status_code = 403
                await self._send_error(writer, 403, f"Forbidden: {request.host} is blocked by proxy policy")
                return
            
            # Handle CONNECT method (HTTPS tunneling)
            if request.method == "CONNECT":
                try:
                    status_code, bytes_transferred = await tunnel_connect(
                        request,
                        reader,
                        writer,
                        connect_timeout=self.config.upstream_connect_timeout,
                    )
                except asyncio.TimeoutError:
                    status_code = 504
                    await self._send_error(writer, 504, "Gateway Timeout")
                except Exception as e:
                    status_code = 502
                    await self._send_error(writer, 502, f"Bad Gateway: {e}")
                return
            
            # Forward request to upstream
            try:
                status_code, bytes_transferred = await forward_request(
                    request,
                    reader,
                    writer,
                    connect_timeout=self.config.upstream_connect_timeout,
                    read_timeout=self.config.upstream_read_timeout,
                )
            except asyncio.TimeoutError:
                logger.warning(f"Upstream timeout for {request.host}:{request.port}")
                status_code = 504
                await self._send_error(writer, 504, "Gateway Timeout")
            except ConnectionRefusedError:
                logger.warning(f"Connection refused by {request.host}:{request.port}")
                status_code = 502
                await self._send_error(writer, 502, "Bad Gateway: Connection refused")
            except OSError as e:
                logger.warning(f"Upstream error for {request.host}:{request.port}: {e}")
                status_code = 502
                await self._send_error(writer, 502, f"Bad Gateway: {e}")
            except ForwardError as e:
                logger.warning(f"Forward error for {request.host}:{request.port}: {e}")
                status_code = 502
                await self._send_error(writer, 502, f"Bad Gateway: {e}")
                
        finally:
            # Log access entry
            if self.access_logger and request:
                self.access_logger.log(
                    timestamp=start_time,
                    client=client_str,
                    host=f"{request.host}:{request.port}",
                    request_line=request.request_line,
                    action=action,
                    status=status_code,
                    bytes_transferred=bytes_transferred,
                )
    
    async def _send_error(
        self,
        writer: asyncio.StreamWriter,
        status_code: int,
        message: str,
    ) -> None:
        """Send an HTTP error response to the client."""
        status_messages = {
            400: "Bad Request",
            403: "Forbidden",
            408: "Request Timeout",
            500: "Internal Server Error",
            501: "Not Implemented",
            502: "Bad Gateway",
            503: "Service Unavailable",
            504: "Gateway Timeout",
        }
        
        status_text = status_messages.get(status_code, "Error")
        body = f"{status_code} {status_text}\n{message}\n"
        body_bytes = body.encode("utf-8")
        
        response = (
            f"HTTP/1.1 {status_code} {status_text}\r\n"
            f"Content-Type: text/plain; charset=utf-8\r\n"
            f"Content-Length: {len(body_bytes)}\r\n"
            f"Connection: close\r\n"
            f"\r\n"
        )
        
        try:
            writer.write(response.encode("utf-8"))
            writer.write(body_bytes)
            await writer.drain()
        except Exception:
            pass  # Client may have disconnected
