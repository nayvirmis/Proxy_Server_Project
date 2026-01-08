# Proxy Server Demo Guide

This document provides step-by-step instructions to demonstrate all proxy server features.

## Prerequisites

- macOS or Linux
- Python 3.11+
- curl (pre-installed on macOS)
- netcat (`nc`) for malformed request tests

## Setup

```bash
# Navigate to project directory
cd proxy-project

# (Optional) Create and activate virtual environment
python3 -m venv venv
source venv/bin/activate

# Install test dependencies (optional, for pytest)
pip install -r requirements.txt
```

## Starting the Proxy Server

### Terminal 1: Start the proxy

```bash
python3 -m src.main --port 8888
```

**Expected output:**
```
2024-01-15 10:30:00 [INFO] src.filter: Loaded 3 blocked entries from config/blocked_domains.txt
2024-01-15 10:30:00 [INFO] src.server: Server started on 127.0.0.1:8888 (max_connections=100)
2024-01-15 10:30:00 [INFO] __main__: Proxy server listening on 127.0.0.1:8888
```

### Terminal 2: Run tests (keep the proxy running in Terminal 1)

---

## Test 1: HTTP GET Request

**Command:**
```bash
curl -x localhost:8888 http://example.com
```

**Expected output cues:**
- HTML content containing "Example Domain"
- Status code 200 (visible with `-v` flag)

**Full expected output:**
```html
<!doctype html>
<html>
<head>
    <title>Example Domain</title>
...
</html>
```

---

## Test 2: HTTP HEAD Request

**Command:**
```bash
curl -x localhost:8888 -I http://example.com
```

**Expected output:**
```
HTTP/1.1 200 OK
Content-Type: text/html; charset=UTF-8
...
```

**Key cues:**
- First line: `HTTP/1.1 200 OK`
- Headers only, no body

---

## Test 3: Blocked Domain (403 Forbidden)

The domain `httpbin.org` is pre-configured in `config/blocked_domains.txt`.

**Command:**
```bash
curl -x localhost:8888 http://httpbin.org/
```

**Expected output:**
```
403 Forbidden
Forbidden: httpbin.org is blocked by proxy policy
```

**Key cues:**
- Status code: 403
- Message mentions "blocked"

---

## Test 4: Malformed Request (400 Bad Request)

**Command:**
```bash
printf "INVALID REQUEST LINE\r\n\r\n" | nc localhost 8888
```

> **Note (macOS):** Use `printf` instead of `echo -e` as macOS's built-in echo doesn't interpret escape sequences.

**Expected output:**
```
HTTP/1.1 400 Bad Request
Content-Type: text/plain; charset=utf-8
Content-Length: 53
Connection: close

400 Bad Request
Bad Request: Invalid request line: INVALID REQUEST LINE
```

**Key cues:**
- Status code: 400
- "Bad Request" in response

---

## Test 5: Concurrent Requests

**Command:**
```bash
# Run 10 concurrent requests
for i in {1..10}; do
  curl -s -x localhost:8888 http://example.com > /dev/null &
done
wait
echo "All 10 requests completed successfully"
```

**Expected output:**
```
All 10 requests completed successfully
```

**Verification in proxy terminal:**
- Should see 10 log lines, no errors

---

## Test 6: HTTPS Tunneling (CONNECT Method)

**Command:**
```bash
curl -x localhost:8888 https://example.com
```

**Expected output:**
- HTML content from example.com (same as HTTP test)
- Proxy internally uses CONNECT method for tunneling

**Verbose command to see CONNECT:**
```bash
curl -v -x localhost:8888 https://example.com 2>&1 | grep -E "(CONNECT|HTTP/1.1 200)"
```

**Expected verbose output:**
```
> CONNECT example.com:443 HTTP/1.1
< HTTP/1.1 200 Connection Established
```

**Key cues:**
- `200 Connection Established` response to CONNECT

---

## Test 7: POST Request with Body

**Command:**
```bash
curl -x localhost:8888 -X POST \
  -H "Content-Type: application/x-www-form-urlencoded" \
  -d "name=test&value=123" \
  http://httpbingo.org/post
```

**Note:** httpbingo.org echoes back POST data. If blocked, use another endpoint.

**Expected output cues:**
- JSON response containing submitted form data
- Status 200

---

## Checking Access Logs

After running tests, check the access log:

```bash
cat logs/access.log
```

**Expected format:**
```
timestamp | client_ip:port | host:port | request_line | action | status | bytes
```

**Example entries:**
```
2024-01-15T10:30:45.123456 | 127.0.0.1:54321 | example.com:80 | GET / HTTP/1.1 | ALLOWED | 200 | 1256
2024-01-15T10:30:46.234567 | 127.0.0.1:54322 | httpbin.org:80 | GET / HTTP/1.1 | BLOCKED | 403 | 0
```

---

## Stopping the Server

In Terminal 1, press `Ctrl+C`:

**Expected output:**
```
2024-01-15 10:35:00 [INFO] __main__: Received signal SIGINT, initiating shutdown...
2024-01-15 10:35:00 [INFO] src.server: Initiating graceful shutdown...
2024-01-15 10:35:00 [INFO] src.server: Server stopped. Active connections at shutdown: 0
2024-01-15 10:35:00 [INFO] __main__: Server stopped
```

---

## Automated Demo Script

Run all tests automatically:

```bash
# Run the demo script
./scripts/generate_artifacts.sh
```

This generates:
- `artifacts/sample_terminal_output.txt` - Full demo output
- `artifacts/sample_access.log` - Copy of access log

---

## Troubleshooting

### Port Already in Use

**Error:**
```
OSError: [Errno 48] Address already in use
```

**Solution:**
```bash
# Find process using port 8888
lsof -i :8888

# Kill it (replace PID)
kill -9 <PID>

# Or use a different port
python3 -m src.main --port 9999
```

### netcat (nc) Not Available

**Error:**
```
zsh: command not found: nc
```

**Solution (macOS):**
```bash
# nc is usually pre-installed, but try:
brew install netcat
```

**Alternative (without nc):**
```bash
# Use Python to send malformed request
python3 -c "
import socket
s = socket.socket()
s.connect(('localhost', 8888))
s.send(b'INVALID\r\n\r\n')
print(s.recv(1024).decode())
s.close()
"
```

### Permission Denied

**Error:**
```
PermissionError: [Errno 13] Permission denied
```

**Solution:**
```bash
# Ports below 1024 require root, use higher port
python3 -m src.main --port 8888  # Use port > 1024
```

### Blocked Domain Not Working

**Check blocklist:**
```bash
cat config/blocked_domains.txt
```

**Ensure domain is listed without protocol:**
```
# Correct:
httpbin.org

# Wrong:
http://httpbin.org
```

### curl Proxy Not Working

**Verify proxy is running:**
```bash
curl http://localhost:8888/
# Should get "400 Bad Request" (direct request, not proxy request)
```

**Use correct proxy syntax:**
```bash
# Correct:
curl -x localhost:8888 http://example.com

# Wrong:
curl http://localhost:8888/http://example.com
```

---

## Quick Reference

| Test | Command | Expected Status |
|------|---------|-----------------|
| HTTP GET | `curl -x localhost:8888 http://example.com` | 200 + HTML |
| HTTP HEAD | `curl -x localhost:8888 -I http://example.com` | 200 + headers |
| Blocked | `curl -x localhost:8888 http://httpbin.org` | 403 Forbidden |
| Malformed | `printf "INVALID\r\n\r\n" \| nc localhost 8888` | 400 Bad Request |
| HTTPS | `curl -x localhost:8888 https://example.com` | 200 + HTML |

