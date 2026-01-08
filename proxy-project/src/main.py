#!/usr/bin/env python3
"""
Proxy Server Entry Point

Usage:
    python -m src.main [--host HOST] [--port PORT] [--config CONFIG]
"""

import argparse
import asyncio
import signal
import sys
from pathlib import Path

from .config import load_config, ProxyConfig
from .server import ProxyServer
from .logger import setup_logging, get_logger


def parse_args() -> argparse.Namespace:
    """Parse command line arguments."""
    parser = argparse.ArgumentParser(
        description="HTTP Forward Proxy Server",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument(
        "--host",
        type=str,
        default="127.0.0.1",
        help="Host address to bind to",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=8888,
        help="Port to listen on",
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=None,
        help="Path to configuration file (TOML)",
    )
    parser.add_argument(
        "--blocked-domains",
        type=Path,
        default=Path("config/blocked_domains.txt"),
        help="Path to blocked domains file",
    )
    parser.add_argument(
        "--log-level",
        type=str,
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
        default="INFO",
        help="Logging level",
    )
    return parser.parse_args()


async def main() -> int:
    """Main entry point."""
    args = parse_args()
    
    # Load configuration
    if args.config and args.config.exists():
        config = load_config(args.config)
    else:
        config = ProxyConfig(
            host=args.host,
            port=args.port,
            blocked_domains_file=args.blocked_domains,
            log_level=args.log_level,
        )
    
    # Override config with CLI arguments if provided
    if args.host != "127.0.0.1":
        config.host = args.host
    if args.port != 8888:
        config.port = args.port
    
    # Setup logging
    setup_logging(config.log_level, config.log_file)
    logger = get_logger(__name__)
    
    # Create and start server
    server = ProxyServer(config)
    
    # Setup signal handlers for graceful shutdown
    loop = asyncio.get_running_loop()
    shutdown_event = asyncio.Event()
    
    def signal_handler(sig: signal.Signals) -> None:
        logger.info(f"Received signal {sig.name}, initiating shutdown...")
        shutdown_event.set()
    
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, signal_handler, sig)
    
    try:
        # Start the server
        await server.start()
        logger.info(f"Proxy server listening on {config.host}:{config.port}")
        
        # Wait for shutdown signal
        await shutdown_event.wait()
        
    except Exception as e:
        logger.error(f"Server error: {e}")
        return 1
    finally:
        # Graceful shutdown
        await server.stop()
        logger.info("Server stopped")
    
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))

