"""Unified Command Line Interface for OpenFlexure Microscope Agent System."""

import argparse
import asyncio
import os
import sys
import uvicorn

from openflexure_agent.config import get_settings


def run_mock():
    """Launch the local mock OpenFlexure API server."""
    parser = argparse.ArgumentParser(description="Run Mock OpenFlexure Microscope Server")
    parser.add_argument("--host", default="127.0.0.1", help="Host interface to bind (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=5000, help="Port to bind (default: 5000)")
    args = parser.parse_args()

    from openflexure_agent.mock.mock_server import create_mock_app
    app = create_mock_app()
    print(f"Starting Mock OpenFlexure Microscope API at http://{args.host}:{args.port}")
    uvicorn.run(app, host=args.host, port=args.port)


def run_mcp():
    """Launch the OpenFlexure Model Context Protocol (MCP) server."""
    parser = argparse.ArgumentParser(description="Run OpenFlexure MCP Server")
    parser.add_argument("--base-url", default=None, help="Microscope HTTP base URL (e.g. http://microscope.local:5000)")
    parser.add_argument("--mock", action="store_true", help="Run against a local mock server")
    parser.add_argument("--transport", default="stdio", choices=["stdio", "sse", "streamable-http"], help="MCP transport type")
    parser.add_argument("--port", type=int, default=8000, help="Port for SSE/HTTP transport")
    args = parser.parse_args()

    settings = get_settings()
    if args.base_url:
        settings.base_url = args.base_url
    if args.mock:
        settings.mock_mode = True
        # If mock flag passed and base_url not explicitly specified, point to local mock port
        if not args.base_url:
            settings.base_url = "http://127.0.0.1:5000"

    from openflexure_agent.client.api_client import OpenFlexureClient
    from openflexure_agent.mcp.server import create_mcp_server

    client = OpenFlexureClient(settings=settings)
    server = create_mcp_server(client=client)

    if args.transport == "stdio":
        server.run(transport="stdio")
    elif args.transport in ("sse", "streamable-http"):
        try:
            server.run(transport=args.transport, port=args.port)
        except TypeError:
            # Compatibility fallback for older FastMCP builds where port is configured on server.settings
            if hasattr(server, "settings") and hasattr(server.settings, "port"):
                server.settings.port = args.port
            server.run(transport=args.transport)


def run_agent():
    """Interactive CLI runner for Google ADK OpenFlexure Agent."""
    parser = argparse.ArgumentParser(description="Run Google ADK OpenFlexure Agent")
    parser.add_argument("--mcp", action="store_true", help="Use MCP toolset instead of direct function tools")
    parser.add_argument("--model", default="gemini-4-hydrogen", help="Gemini or local model name (e.g. local/medgemma-1.5-4b-it)")
    parser.add_argument("--local-url", default=None, help="Local OpenAI/LM Studio endpoint URL (default: http://127.0.0.1:1234)")
    parser.add_argument(
        "--role",
        default="operator",
        choices=["operator", "scanner", "medical_assistant"],
        help="Specialist agent role (default: operator)",
    )
    parser.add_argument("--base-url", default=None, help="Microscope base URL")
    parser.add_argument("prompt", nargs="*", help="Optional initial instruction prompt")
    args = parser.parse_args()

    settings = get_settings()
    if args.base_url:
        settings.base_url = args.base_url
    if args.local_url:
        settings.local_llm_base_url = args.local_url

    from openflexure_agent.adk.local_llm import is_local_model
    if not is_local_model(args.model) and not settings.google_api_key and not os.environ.get("GOOGLE_API_KEY"):
        print("WARNING: GOOGLE_API_KEY environment variable is not set. ADK requires Gemini credentials.", file=sys.stderr)

    from openflexure_agent.adk.agent import create_agent_by_role
    from openflexure_agent.client.api_client import OpenFlexureClient

    client = OpenFlexureClient(settings=settings)
    agent = create_agent_by_role(
        role=args.role,
        model=args.model,
        use_mcp=args.mcp,
        client=client,
        settings=settings,
    )

    print(f"Loaded Google ADK Agent: {agent.name} (Role: {args.role}, Model: {args.model}, MCP: {args.mcp})")
    print("Microscope Target URL:", client.base_url)
    print("Ready to receive instructions. Type 'exit' or 'quit' to end.\n")

    initial_prompt = " ".join(args.prompt).strip()
    if initial_prompt:
        print(f"User: {initial_prompt}")
        print("(Running agent instruction...)")


def run_ui():
    """Launch the OpenFlexure Web UI Dashboard."""
    from pathlib import Path

    parser = argparse.ArgumentParser(description="Run OpenFlexure Web UI Dashboard")
    parser.add_argument("--host", default="127.0.0.1", help="Host interface to bind (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8080, help="Port to bind (default: 8080)")
    parser.add_argument("--no-reload", action="store_true", help="Disable automatic reload on Python code changes")
    args = parser.parse_args()

    pkg_dir = str(Path(__file__).resolve().parent)
    print(f"\n🔬 Starting OpenFlexure AI Dashboard at http://{args.host}:{args.port}")
    print("Open this URL in your web browser to configure .env, start MCP, and chat with the agent.\n")
    uvicorn.run(
        "openflexure_agent.ui.app:app",
        host=args.host,
        port=args.port,
        reload=not args.no_reload,
        reload_dirs=[pkg_dir] if not args.no_reload else None,
    )


def main():
    """Main CLI router."""
    parser = argparse.ArgumentParser(description="OpenFlexure Microscope Agent Toolkit")
    subparsers = parser.add_subparsers(dest="command", required=True)

    subparsers.add_parser("ui", help="Launch Web UI Dashboard")
    subparsers.add_parser("mcp", help="Launch MCP server")
    subparsers.add_parser("mock", help="Launch Mock OpenFlexure server")
    subparsers.add_parser("agent", help="Run ADK agent")

    # Delegate to subcommands
    if len(sys.argv) > 1 and sys.argv[1] == "ui":
        sys.argv.pop(1)
        run_ui()
    elif len(sys.argv) > 1 and sys.argv[1] == "mcp":
        sys.argv.pop(1)
        run_mcp()
    elif len(sys.argv) > 1 and sys.argv[1] == "mock":
        sys.argv.pop(1)
        run_mock()
    elif len(sys.argv) > 1 and sys.argv[1] == "agent":
        sys.argv.pop(1)
        run_agent()
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
