#!/bin/bash
#
# Generate Demo Artifacts
#
# This script runs the proxy server, executes tests, and captures output
# to artifacts/ for demonstration purposes.
#
# Usage: ./scripts/generate_artifacts.sh
#

set -e

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PROJECT_ROOT="$(dirname "$SCRIPT_DIR")"
ARTIFACTS_DIR="$PROJECT_ROOT/artifacts"
PROXY_PORT="${PROXY_PORT:-18888}"
PROXY_PID=""
OUTPUT_FILE="$ARTIFACTS_DIR/sample_terminal_output.txt"

cd "$PROJECT_ROOT"

# Colors
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[0;33m'
NC='\033[0m'

log() {
    echo -e "${GREEN}[DEMO]${NC} $1"
}

cleanup() {
    if [ -n "$PROXY_PID" ] && kill -0 "$PROXY_PID" 2>/dev/null; then
        log "Stopping proxy server..."
        kill "$PROXY_PID" 2>/dev/null || true
        wait "$PROXY_PID" 2>/dev/null || true
    fi
}

trap cleanup EXIT

# Create artifacts directory
mkdir -p "$ARTIFACTS_DIR"

# Start fresh output file
cat > "$OUTPUT_FILE" << 'HEADER'
================================================================================
PROXY SERVER DEMO - Generated Output
================================================================================
Generated on: 
HEADER
echo "$(date)" >> "$OUTPUT_FILE"
echo "" >> "$OUTPUT_FILE"

# Start proxy server
log "Starting proxy server on port $PROXY_PORT..."
python3 -m src.main --port "$PROXY_PORT" 2>&1 &
PROXY_PID=$!
sleep 2

if ! kill -0 "$PROXY_PID" 2>/dev/null; then
    echo "ERROR: Proxy server failed to start"
    exit 1
fi

log "Proxy server running (PID: $PROXY_PID)"

# Function to run test and capture output
run_test() {
    local name="$1"
    local cmd="$2"
    
    echo "" >> "$OUTPUT_FILE"
    echo "================================================================================" >> "$OUTPUT_FILE"
    echo "### $name ###" >> "$OUTPUT_FILE"
    echo "================================================================================" >> "$OUTPUT_FILE"
    echo "" >> "$OUTPUT_FILE"
    echo "\$ $cmd" >> "$OUTPUT_FILE"
    echo "" >> "$OUTPUT_FILE"
    eval "$cmd" 2>&1 >> "$OUTPUT_FILE" || true
    echo "" >> "$OUTPUT_FILE"
    
    log "Completed: $name"
}

# Run tests
run_test "Test 1: HTTP GET Request" \
    "curl -s -x localhost:$PROXY_PORT http://example.com"

run_test "Test 2: HTTP HEAD Request" \
    "curl -s -I -x localhost:$PROXY_PORT http://example.com"

run_test "Test 3: Blocked Domain (403 Forbidden)" \
    "curl -s -x localhost:$PROXY_PORT http://httpbin.org/"

run_test "Test 4: Malformed Request (400 Bad Request)" \
    "printf 'INVALID REQUEST\r\n\r\n' | nc -w 2 localhost $PROXY_PORT"

# Concurrent test
echo "" >> "$OUTPUT_FILE"
echo "================================================================================" >> "$OUTPUT_FILE"
echo "### Test 5: Concurrent Requests (5 parallel) ###" >> "$OUTPUT_FILE"
echo "================================================================================" >> "$OUTPUT_FILE"
echo "" >> "$OUTPUT_FILE"
echo "\$ for i in {1..5}; do curl -s -x localhost:$PROXY_PORT http://example.com > /dev/null & done; wait" >> "$OUTPUT_FILE"
echo "" >> "$OUTPUT_FILE"

pids=()
for i in {1..5}; do
    curl -s -x localhost:$PROXY_PORT http://example.com > /dev/null 2>&1 &
    pids+=($!)
done
for pid in "${pids[@]}"; do
    wait "$pid" 2>/dev/null || true
done
echo "All 5 concurrent requests completed" >> "$OUTPUT_FILE"
log "Completed: Concurrent Requests"

run_test "Test 6: HTTPS Tunneling (CONNECT Method)" \
    "curl -s -x localhost:$PROXY_PORT https://example.com | head -10"

# Copy access log
echo "" >> "$OUTPUT_FILE"
echo "================================================================================" >> "$OUTPUT_FILE"
echo "### Access Log Contents ###" >> "$OUTPUT_FILE"
echo "================================================================================" >> "$OUTPUT_FILE"
echo "" >> "$OUTPUT_FILE"
echo "\$ cat logs/access.log" >> "$OUTPUT_FILE"
echo "" >> "$OUTPUT_FILE"
cat logs/access.log 2>/dev/null >> "$OUTPUT_FILE" || echo "(no log entries)" >> "$OUTPUT_FILE"

# Copy access log to artifacts
if [ -f "logs/access.log" ]; then
    cp "logs/access.log" "$ARTIFACTS_DIR/sample_access.log"
    log "Copied access log to artifacts/"
fi

# Add unit test summary
echo "" >> "$OUTPUT_FILE"
echo "================================================================================" >> "$OUTPUT_FILE"
echo "### Unit Test Summary ###" >> "$OUTPUT_FILE"
echo "================================================================================" >> "$OUTPUT_FILE"
echo "" >> "$OUTPUT_FILE"
echo "\$ pytest tests/ -v --tb=no | tail -10" >> "$OUTPUT_FILE"
echo "" >> "$OUTPUT_FILE"
python3 -m pytest tests/ -v --tb=no 2>&1 | tail -10 >> "$OUTPUT_FILE" || true

echo "" >> "$OUTPUT_FILE"
echo "================================================================================" >> "$OUTPUT_FILE"
echo "END OF GENERATED DEMO OUTPUT" >> "$OUTPUT_FILE"
echo "================================================================================" >> "$OUTPUT_FILE"

log "Demo artifacts generated:"
log "  - $OUTPUT_FILE"
log "  - $ARTIFACTS_DIR/sample_access.log"

echo ""
echo "========================================"
echo "Demo completed successfully!"
echo "========================================"
echo ""
echo "Generated files:"
ls -la "$ARTIFACTS_DIR/"

