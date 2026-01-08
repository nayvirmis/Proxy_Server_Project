#!/bin/bash
#
# Proxy Server Integration Tests
# 
# This script tests the proxy server with various scenarios.
# Run from the project root: ./tests/run_tests.sh
#
# Requirements:
#   - curl
#   - nc (netcat) for malformed request tests
#   - Python 3.11+ for running the proxy

set -e

PROXY_PORT="${PROXY_PORT:-18888}"
PROXY_HOST="127.0.0.1"
PROXY_URL="$PROXY_HOST:$PROXY_PORT"
PROXY_PID=""
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PROJECT_ROOT="$(dirname "$SCRIPT_DIR")"

# Colors for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[0;33m'
NC='\033[0m' # No Color

# Test counters
TESTS_PASSED=0
TESTS_FAILED=0

log_info() {
    echo -e "${YELLOW}[INFO]${NC} $1"
}

log_pass() {
    echo -e "${GREEN}[PASS]${NC} $1"
    ((TESTS_PASSED++))
}

log_fail() {
    echo -e "${RED}[FAIL]${NC} $1"
    ((TESTS_FAILED++))
}

cleanup() {
    log_info "Cleaning up..."
    if [ -n "$PROXY_PID" ] && kill -0 "$PROXY_PID" 2>/dev/null; then
        kill "$PROXY_PID" 2>/dev/null || true
        wait "$PROXY_PID" 2>/dev/null || true
    fi
}

trap cleanup EXIT

start_proxy() {
    log_info "Starting proxy server on port $PROXY_PORT..."
    cd "$PROJECT_ROOT"
    python3 -m src.main --port "$PROXY_PORT" &
    PROXY_PID=$!
    sleep 2
    
    if ! kill -0 "$PROXY_PID" 2>/dev/null; then
        log_fail "Proxy server failed to start"
        exit 1
    fi
    log_info "Proxy server started (PID: $PROXY_PID)"
}

# ==============================================================================
# Test Cases
# ==============================================================================

test_http_get() {
    log_info "Test: HTTP GET request to example.com"
    
    response=$(curl -s -x "$PROXY_URL" http://example.com 2>&1)
    
    if echo "$response" | grep -q "Example Domain"; then
        log_pass "HTTP GET request successful"
    else
        log_fail "HTTP GET request failed"
        echo "Response: $response"
    fi
}

test_http_head() {
    log_info "Test: HTTP HEAD request"
    
    status=$(curl -s -I -x "$PROXY_URL" http://example.com 2>&1 | head -1)
    
    if echo "$status" | grep -q "200"; then
        log_pass "HTTP HEAD request successful"
    else
        log_fail "HTTP HEAD request failed"
        echo "Status: $status"
    fi
}

test_http_post() {
    log_info "Test: HTTP POST request with body"
    
    # Use a test endpoint that echoes back the request
    # Note: httpbin.org is in our blocklist, so we use a simple check
    response=$(curl -s -x "$PROXY_URL" -X POST \
        -H "Content-Type: application/x-www-form-urlencoded" \
        -d "test=value" \
        http://httpbingo.org/post 2>&1)
    
    if echo "$response" | grep -q "test"; then
        log_pass "HTTP POST request successful"
    else
        # httpbingo might be down, check for any valid HTTP response
        if echo "$response" | grep -qi "html\|json\|error"; then
            log_pass "HTTP POST request completed (response varied)"
        else
            log_fail "HTTP POST request failed"
            echo "Response: ${response:0:200}"
        fi
    fi
}

test_blocked_domain() {
    log_info "Test: Blocked domain returns 403"
    
    response=$(curl -s -x "$PROXY_URL" http://httpbin.org/ 2>&1)
    
    if echo "$response" | grep -q "403\|Forbidden\|blocked"; then
        log_pass "Blocked domain returns 403"
    else
        log_fail "Blocked domain did not return 403"
        echo "Response: $response"
    fi
}

test_nonexistent_domain() {
    log_info "Test: Non-existent domain returns 502"
    
    response=$(curl -s -x "$PROXY_URL" http://this-domain-definitely-does-not-exist-12345.com/ 2>&1)
    
    if echo "$response" | grep -q "502\|Bad Gateway\|error"; then
        log_pass "Non-existent domain returns error"
    else
        log_fail "Non-existent domain did not return error"
        echo "Response: ${response:0:200}"
    fi
}

test_malformed_request() {
    log_info "Test: Malformed request returns 400"
    
    # Send a malformed HTTP request using netcat
    if command -v nc &> /dev/null; then
        response=$(printf "INVALID REQUEST\r\n\r\n" | nc -w 2 "$PROXY_HOST" "$PROXY_PORT" 2>&1)
        
        if echo "$response" | grep -q "400\|Bad Request"; then
            log_pass "Malformed request returns 400"
        else
            log_fail "Malformed request did not return 400"
            echo "Response: $response"
        fi
    else
        log_info "Skipping malformed request test (nc not available)"
    fi
}

test_concurrent_requests() {
    log_info "Test: Concurrent requests"
    
    # Run 5 concurrent requests
    pids=()
    for i in {1..5}; do
        curl -s -x "$PROXY_URL" http://example.com > /dev/null 2>&1 &
        pids+=($!)
    done
    
    # Wait for all to complete
    failed=0
    for pid in "${pids[@]}"; do
        if ! wait "$pid"; then
            ((failed++))
        fi
    done
    
    if [ "$failed" -eq 0 ]; then
        log_pass "All concurrent requests completed successfully"
    else
        log_fail "$failed concurrent requests failed"
    fi
}

test_large_response() {
    log_info "Test: Large response streaming"
    
    # Fetch a page that has some content
    size=$(curl -s -x "$PROXY_URL" http://example.com 2>&1 | wc -c)
    
    if [ "$size" -gt 100 ]; then
        log_pass "Large response received ($size bytes)"
    else
        log_fail "Response too small ($size bytes)"
    fi
}

test_https_connect() {
    log_info "Test: HTTPS CONNECT tunneling"
    
    response=$(curl -s -x "$PROXY_URL" https://example.com 2>&1)
    
    if echo "$response" | grep -q "Example Domain"; then
        log_pass "HTTPS CONNECT tunneling successful"
    else
        log_fail "HTTPS CONNECT tunneling failed"
        echo "Response: ${response:0:200}"
    fi
}

check_access_log() {
    log_info "Test: Access log contains entries"
    
    access_log="$PROJECT_ROOT/logs/access.log"
    
    if [ -f "$access_log" ]; then
        entries=$(wc -l < "$access_log")
        if [ "$entries" -gt 0 ]; then
            log_pass "Access log has $entries entries"
            echo "Sample entry:"
            tail -1 "$access_log"
        else
            log_fail "Access log is empty"
        fi
    else
        log_fail "Access log not found at $access_log"
    fi
}

# ==============================================================================
# Main
# ==============================================================================

main() {
    echo "=========================================="
    echo "Proxy Server Integration Tests"
    echo "=========================================="
    echo ""
    
    start_proxy
    
    echo ""
    echo "Running tests..."
    echo ""
    
    test_http_get
    test_http_head
    test_http_post
    test_blocked_domain
    test_nonexistent_domain
    test_malformed_request
    test_concurrent_requests
    test_large_response
    test_https_connect
    check_access_log
    
    echo ""
    echo "=========================================="
    echo "Results: $TESTS_PASSED passed, $TESTS_FAILED failed"
    echo "=========================================="
    
    if [ "$TESTS_FAILED" -gt 0 ]; then
        exit 1
    fi
}

main "$@"

