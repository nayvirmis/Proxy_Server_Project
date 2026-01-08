# HTTP Forward Proxy Server

A forward proxy server that handles HTTP traffic over TCP, implementing socket programming, concurrency, request parsing, forwarding logic, logging, and rule-based filtering.

## Quick Start

```bash
cd proxy-project

# Start proxy server
make run

# In another terminal, test with curl
curl -x localhost:8888 http://example.com
```

## Documentation

| Document | Description |
|----------|-------------|
| [docs/demo.md](docs/demo.md) | Step-by-step demo guide with expected outputs |
| [docs/design.md](docs/design.md) | Architecture, concurrency model, data flow |
| [artifacts/](artifacts/) | Sample log files and terminal output |

## Project Status

| Milestone | Status | Description |
|-----------|--------|-------------|
| M0: Scaffold | ✅ | Repository structure, listening socket |
| M1: HTTP Parsing | ✅ | Parse request line + headers, handle partial reads |
| M2: Forwarding | ✅ | Connect upstream, stream data, handle partial writes |
| M3: Filtering + Logging | ✅ | Blacklist check, structured access logs |
| M4: Robustness | ✅ | Timeouts, error handling, graceful shutdown |
| M5: CONNECT (Optional) | ✅ | HTTPS tunneling support |
| M6: Caching (Optional) | ⬜ | LRU cache with eviction |

## Requirements

- Python 3.11+ (tested on macOS Apple Silicon)
- No external dependencies for core functionality
- `pytest` and `pytest-asyncio` for testing

## Installation

```bash
# (Optional) Create virtual environment
python3 -m venv venv
source venv/bin/activate

# Install test dependencies
pip install -r requirements.txt
```

## Usage

### Running the Proxy

```bash
# Default: localhost:8888
make run

# Custom port
make run PORT=9000

# Bind to all interfaces
make run HOST=0.0.0.0 PORT=8888

# Or directly with Python
python3 -m src.main --port 8888
```

### Running Tests

```bash
# Unit tests
make test

# Tests with coverage
make test-cov

# Full demo with artifact generation
make demo
```

## Testing with curl

```bash
# HTTP GET
curl -x localhost:8888 http://example.com

# HEAD request
curl -x localhost:8888 -I http://example.com

# Blocked domain (returns 403)
curl -x localhost:8888 http://httpbin.org

# HTTPS tunneling
curl -x localhost:8888 https://example.com

# Malformed request (returns 400)
printf "INVALID\r\n\r\n" | nc localhost 8888
```

See [docs/demo.md](docs/demo.md) for complete test scenarios with expected outputs.

## Configuration

### Server Configuration (`config/server.toml`)

```toml
[server]
host = "127.0.0.1"
port = 8888

[timeouts]
client_read = 30.0
upstream_connect = 10.0
upstream_read = 30.0

[filtering]
blocked_domains_file = "config/blocked_domains.txt"
```

### Blocked Domains (`config/blocked_domains.txt`)

```
# One domain or IP per line
httpbin.org
blocked.example.com
192.0.2.5
```

## Logs

Logs are written to the `logs/` directory:

- `logs/proxy.log` - Application logs
- `logs/access.log` - Structured access logs

### Access Log Format

```
timestamp | client_ip:port | host:port | request_line | action | status | bytes
```

Example:
```
2024-01-15T10:30:45.123456 | 127.0.0.1:54321 | example.com:80 | GET / HTTP/1.1 | ALLOWED | 200 | 1256
```

See [artifacts/sample_access.log](artifacts/sample_access.log) for more examples.

## Project Structure

```
proxy-project/
├── src/                    # Source code
│   ├── main.py            # Entry point
│   ├── server.py          # TCP server, connection handling
│   ├── parser.py          # HTTP request parsing
│   ├── forwarder.py       # Upstream forwarding
│   ├── filter.py          # Domain blocking
│   ├── logger.py          # Access logging
│   └── config.py          # Configuration
├── tests/                  # Test suite
├── config/                 # Configuration files
├── docs/                   # Documentation
│   ├── demo.md            # Demo guide
│   └── design.md          # Design document
├── artifacts/              # Sample outputs
├── scripts/                # Utility scripts
├── logs/                   # Log files (generated)
├── Makefile               # Build/run commands
├── LICENSE                # MIT License
└── README.md              # This file
```

## Limitations

1. **Single request per connection**: No HTTP keep-alive support
2. **No chunked encoding parsing**: Passed through transparently
3. **No TLS interception**: HTTPS tunneled only (CONNECT method)
4. **HTTP/1.1 only**: No HTTP/2 or HTTP/3

See [docs/design.md](docs/design.md) for detailed limitations and design rationale.

## License

MIT
