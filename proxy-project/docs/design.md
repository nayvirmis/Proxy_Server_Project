# Proxy Server Design Document

## 1. High-Level Architecture

```
                                    ┌─────────────────────────────────────────┐
                                    │           Proxy Server                   │
                                    │                                          │
┌──────────┐   TCP    ┌─────────────▼──────────────┐                          │
│  Client  │─────────▶│      Server Module         │                          │
│  (curl)  │          │  - Accept connections      │                          │
└──────────┘          │  - Manage async tasks      │                          │
     ▲                └─────────────┬──────────────┘                          │
     │                              │                                          │
     │                              ▼                                          │
     │                ┌─────────────────────────────┐                          │
     │                │      Parser Module          │                          │
     │                │  - Accumulate until \r\n\r\n│                          │
     │                │  - Parse request line       │                          │
     │                │  - Extract headers          │                          │
     │                └─────────────┬───────────────┘                          │
     │                              │                                          │
     │                              ▼                                          │
     │                ┌─────────────────────────────┐                          │
     │                │      Filter Module          │◀──── blocked_domains.txt │
     │                │  - Check domain/IP          │                          │
     │                │  - Canonicalize hostname    │                          │
     │                └─────────────┬───────────────┘                          │
     │                              │                                          │
     │                              ▼                                          │
     │                ┌─────────────────────────────┐      ┌──────────────┐   │
     │                │     Forwarder Module        │─────▶│  Upstream    │   │
     │                │  - Connect to upstream      │      │  Server      │   │
     │                │  - Stream request body      │◀─────│              │   │
     │                │  - Stream response          │      └──────────────┘   │
     │                └─────────────┬───────────────┘                          │
     │                              │                                          │
     │                              ▼                                          │
     │                ┌─────────────────────────────┐                          │
     │◀───────────────│      Access Logger          │──────▶ logs/access.log  │
                      │  - Structured format        │                          │
                      │  - Rotating file handler    │                          │
                      └─────────────────────────────┘                          │
                                    │                                          │
                                    └──────────────────────────────────────────┘
```

## 2. Component Descriptions

### 2.1 Server Module (`server.py`)

**Responsibility**: TCP connection lifecycle management

- Creates listening socket bound to configured host:port using `asyncio.start_server`
- Spawns async task per connection (event-driven concurrency)
- Enforces connection limits (default: 100 concurrent)
- Handles graceful shutdown on SIGINT/SIGTERM
- Coordinates request flow through parser → filter → forwarder

**Key Design Decisions**:
- Each connection handles exactly ONE request/response cycle
- `Connection: close` is added to all forwarded requests
- This simplifies implementation and avoids keep-alive complexities

### 2.2 Parser Module (`parser.py`)

**Responsibility**: HTTP request parsing

**Correctness Points**:
1. **Header Accumulation**: Does NOT assume headers arrive in one read. Loops reading chunks until `\r\n\r\n` terminator is found.
2. **Size Limits**: Enforces 64KB max header size, 8KB max request line, 100 max headers.
3. **Body Start Capture**: Any bytes read after header terminator are captured for body forwarding.

**Parsing Flow**:
```
1. Read chunks until \r\n\r\n found
2. Parse request line: METHOD TARGET HTTP/VERSION
3. Parse headers into dictionary
4. Extract host from absolute URI or Host header
5. Canonicalize hostname (lowercase, trim)
6. Return HttpRequest with parsed data
```

**Supported Request Formats**:
- Absolute URI: `GET http://example.com/path HTTP/1.1`
- Relative path: `GET /path HTTP/1.1` (with Host header)
- CONNECT: `CONNECT example.com:443 HTTP/1.1`

### 2.3 Forwarder Module (`forwarder.py`)

**Responsibility**: Upstream connection and data relay

**Correctness Points**:
1. **Partial Write Handling**: Uses `writer.write()` + `drain()` to ensure all bytes sent.
2. **Content-Length Body**: Forwards exactly `Content-Length` bytes for POST/PUT.
3. **Body Start**: Uses any body bytes captured during header parsing.
4. **Streaming**: Responses are streamed without buffering entire response.

**Flow**:
```
1. Connect to upstream (with timeout)
2. Build upstream request (convert absolute URI to relative)
3. Send request headers
4. Forward request body (if Content-Length > 0)
5. Stream response back to client
6. Return (status_code, bytes_transferred)
```

### 2.4 Filter Module (`filter.py`)

**Responsibility**: Access control based on domain/IP

- Loads blocked list from configuration file
- Canonicalizes hostnames (lowercase, strip whitespace)
- Performs exact match (and optional wildcard suffix match)
- Returns allow/block decision

**File Format** (`blocked_domains.txt`):
```
# Comment lines start with #
blocked.com
badsite.org
192.0.2.5
*.wildcard.com  # Only if enable_wildcard=true
```

### 2.5 Logger Module (`logger.py`)

**Responsibility**: Structured access logging

**Access Log Format**:
```
timestamp | client_ip:port | host:port | request_line | action | status | bytes
```

**Example**:
```
2024-01-15T10:30:45.123456 | 127.0.0.1:54321 | example.com:80 | GET / HTTP/1.1 | ALLOWED | 200 | 1256
```

**Features**:
- Rotating file handler (10MB max, 5 backups)
- Sanitized output (escapes pipe characters, removes control chars)
- Separate access.log and proxy.log files

## 3. Concurrency Model

**Choice: asyncio (event-driven I/O)**

### Rationale

1. **I/O-bound workload**: Proxy primarily waits on network I/O, not CPU
2. **Single-threaded**: No GIL contention, simpler debugging
3. **Scalable**: Can handle thousands of concurrent connections
4. **Native Python**: No external dependencies, uses async/await syntax

### Implementation

```python
async def handle_client(reader, writer):
    # Each connection is an independent coroutine
    request = await parse_request(reader)  # Yields at I/O
    if filter.is_blocked(request.host):
        await send_403(writer)  # Yields at I/O
    else:
        await forward_request(...)  # Yields at I/O
```

### Connection Flow

1. `asyncio.start_server` creates listening socket
2. Each accepted connection spawns `handle_client` task
3. Tasks yield at I/O operations (read/write)
4. Event loop multiplexes all connections efficiently

## 4. Data Flow

### 4.1 Allowed Request Flow

```
Client                    Proxy                      Upstream
  │                         │                           │
  │──GET http://...────────▶│                           │
  │                         │──Parse headers            │
  │                         │──Check filter (ALLOW)     │
  │                         │──Connect─────────────────▶│
  │                         │──Forward request─────────▶│
  │                         │                           │
  │                         │◀─────────Response─────────│
  │◀────────Response────────│                           │
  │                         │──Log access entry         │
  │                         │                           │
```

### 4.2 Blocked Request Flow

```
Client                    Proxy                      
  │                         │                         
  │──GET http://blocked.com─▶│                         
  │                         │──Parse headers            
  │                         │──Check filter (BLOCK)     
  │◀───403 Forbidden────────│                         
  │                         │──Log access entry         
```

### 4.3 CONNECT Tunneling Flow

```
Client                    Proxy                      Upstream
  │                         │                           │
  │──CONNECT host:443──────▶│                           │
  │                         │──Connect TCP─────────────▶│
  │◀──200 Established───────│                           │
  │                         │                           │
  │══TLS encrypted data═════│══════════════════════════▶│
  │◀════════════════════════│◀══════════════════════════│
  │                         │                           │
```

## 5. Error Handling

### 5.1 Client Errors

| Error | Response | Log Level |
|-------|----------|-----------|
| Malformed request line | 400 Bad Request | WARNING |
| Missing Host header | 400 Bad Request | WARNING |
| Invalid method | 400 Bad Request | WARNING |
| Headers too large | 400 Bad Request | WARNING |
| Request timeout | 408 Request Timeout | INFO |

### 5.2 Upstream Errors

| Error | Response | Log Level |
|-------|----------|-----------|
| DNS resolution failed | 502 Bad Gateway | WARNING |
| Connection refused | 502 Bad Gateway | WARNING |
| Connection timeout | 504 Gateway Timeout | WARNING |
| Read timeout | 504 Gateway Timeout | WARNING |

### 5.3 Filter Errors

| Error | Response | Log Level |
|-------|----------|-----------|
| Domain blocked | 403 Forbidden | INFO |

### 5.4 Internal Errors

| Error | Response | Log Level |
|-------|----------|-----------|
| Unexpected exception | 500 Internal Server Error | ERROR |
| Connection limit | 503 Service Unavailable | WARNING |

## 6. Limitations

1. **Single request per connection**: No HTTP keep-alive support
2. **No chunked encoding parsing**: Passed through transparently
3. **No TLS interception**: CONNECT tunneling only
4. **No HTTP/2 or HTTP/3**: HTTP/1.1 only
5. **No connection pooling**: New upstream connection per request
6. **No request transformation**: Passthrough only

## 7. Security Considerations

### 7.1 Input Validation

- Maximum header size: 64KB
- Maximum request line: 8KB
- Maximum number of headers: 100
- Reject null bytes in headers
- Validate Content-Length is non-negative

### 7.2 Resource Protection

- Connection limit (default: 100)
- Timeout enforcement (connect: 10s, read: 30s)
- Graceful shutdown on signals

### 7.3 Log Sanitization

- Escape pipe characters in log fields
- Remove control characters
- Truncate excessively long values (>500 chars)

### 7.4 Network Security

- Bind to localhost by default (127.0.0.1)
- No forwarding to loopback addresses (future enhancement)

## 8. Testing Strategy

### 8.1 Unit Tests

- **Parser**: Request line formats, header parsing, edge cases
- **Filter**: Exact match, wildcard, case handling, missing file
- **Config**: Valid/invalid configurations, defaults

### 8.2 Integration Tests

- Full request/response cycle
- Blocked domain handling
- Error responses (400, 403, 502, 504)
- Concurrent connections

### 8.3 Manual Tests

```bash
# HTTP GET
curl -x localhost:8888 http://example.com

# HEAD request
curl -x localhost:8888 -I http://example.com

# POST with body
curl -x localhost:8888 -X POST -d "data" http://httpbingo.org/post

# Blocked domain
curl -x localhost:8888 http://httpbin.org  # Returns 403

# Malformed request
printf "INVALID\r\n\r\n" | nc localhost 8888  # Returns 400

# Concurrent
for i in {1..10}; do curl -x localhost:8888 http://example.com & done
```

## 9. Future Extensions

1. **Response caching**: LRU cache with configurable size/TTL
2. **Connection pooling**: Reuse upstream connections
3. **Authentication**: Basic auth or token-based
4. **Metrics endpoint**: Prometheus-compatible metrics
5. **Rate limiting**: Per-IP request limits
6. **HTTP/2 support**: Multiplex requests
