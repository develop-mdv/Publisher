"""Run the official MCP SDK over local stdio, never as a public unauthenticated service."""

from .server import main

if __name__ == "__main__":
    main()
