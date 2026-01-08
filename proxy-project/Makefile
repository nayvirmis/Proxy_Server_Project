.PHONY: run test test-cov lint clean help demo artifacts

# Default configuration
PORT ?= 8888
HOST ?= 127.0.0.1

help:
	@echo "Proxy Server - Available Commands"
	@echo "=================================="
	@echo ""
	@echo "Primary targets:"
	@echo "  make run           - Start the proxy server (PORT=8888)"
	@echo "  make test          - Run all unit tests"
	@echo "  make demo          - Run demo and generate artifacts"
	@echo ""
	@echo "Options:"
	@echo "  make run PORT=9000 - Start on custom port"
	@echo "  make run HOST=0.0.0.0 - Bind to all interfaces"
	@echo ""
	@echo "Additional targets:"
	@echo "  make test-cov      - Run tests with coverage report"
	@echo "  make lint          - Run type checker (mypy)"
	@echo "  make clean         - Remove cache files and logs"
	@echo "  make artifacts     - Generate demo artifacts only"
	@echo ""
	@echo "Documentation:"
	@echo "  See docs/demo.md for step-by-step demo guide"
	@echo "  See artifacts/ for sample outputs"

# Primary target: Run the proxy server
run:
	python3 -m src.main --host $(HOST) --port $(PORT)

# Primary target: Run unit tests
test:
	python3 -m pytest tests/ -v

# Run tests with coverage
test-cov:
	python3 -m pytest tests/ --cov=src --cov-report=term-missing --cov-report=html

# Type checking
lint:
	mypy src/ --ignore-missing-imports

# Clean up generated files
clean:
	find . -type d -name "__pycache__" -exec rm -rf {} + 2>/dev/null || true
	find . -type d -name ".pytest_cache" -exec rm -rf {} + 2>/dev/null || true
	find . -type d -name ".mypy_cache" -exec rm -rf {} + 2>/dev/null || true
	find . -type d -name "htmlcov" -exec rm -rf {} + 2>/dev/null || true
	find . -type f -name ".coverage" -delete 2>/dev/null || true
	rm -rf logs/*.log 2>/dev/null || true

# Primary target: Run full demo with artifact generation
demo: artifacts
	@echo ""
	@echo "Demo completed! See:"
	@echo "  - artifacts/sample_terminal_output.txt"
	@echo "  - artifacts/sample_access.log"
	@echo "  - docs/demo.md for step-by-step guide"

# Generate artifacts (runs proxy and tests)
artifacts:
	@chmod +x scripts/generate_artifacts.sh
	@./scripts/generate_artifacts.sh

# Quick interactive demo (starts server, shows commands)
demo-interactive:
	@echo "Starting proxy server on port $(PORT)..."
	@echo "Run these commands in another terminal:"
	@echo ""
	@echo "  curl -x localhost:$(PORT) http://example.com"
	@echo "  curl -x localhost:$(PORT) -I http://example.com"
	@echo "  curl -x localhost:$(PORT) http://httpbin.org  # (blocked)"
	@echo "  curl -x localhost:$(PORT) https://example.com"
	@echo ""
	@echo "Press Ctrl+C to stop."
	@echo ""
	python3 -m src.main --port $(PORT)
