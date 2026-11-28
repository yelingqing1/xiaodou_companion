import asyncio
import json
import logging
import os
import subprocess
import sys
import unittest
from contextlib import suppress
from unittest.mock import patch

from websockets.asyncio.server import serve
from websockets.exceptions import InvalidURI

from run_xiaozhi import BridgeLogFilter, ROOT, is_secure_endpoint, run_bridge, server_command


class LauncherTests(unittest.TestCase):
    def test_only_secure_endpoint_urls_are_accepted(self):
        self.assertTrue(is_secure_endpoint("wss://example.invalid/mcp?token=synthetic"))
        for endpoint in ("", "ws://example.invalid", "wss://", "wss://a:bad",
                         "wss://user:password@host", "wss://host/#fragment"):
            with self.subTest(endpoint=endpoint):
                self.assertFalse(is_secure_endpoint(endpoint))

    def test_mock_subprocess_leaves_credentials_out_of_its_environment(self):
        with patch.dict(os.environ, {
            "MCP_ENDPOINT": "wss://example.invalid/mcp?token=synthetic",
            "ZHIHU_ACCESS_SECRET": "synthetic-access-secret",
        }):
            args, child_env = server_command("ignored", mode="mock")
        self.assertEqual(args[0], sys.executable)
        self.assertEqual(args[-1], str(ROOT / "zhihu_mcp.py"))
        self.assertNotIn("MCP_ENDPOINT", child_env)
        self.assertNotIn("ZHIHU_ACCESS_SECRET", child_env)

    def test_upstream_exception_logs_omit_endpoint_and_payload(self):
        secret_url = "wss://example.invalid/path?token=synthetic-secret-marker"
        try:
            raise InvalidURI(secret_url, "synthetic response fragment")
        except InvalidURI as error:
            record = logging.LogRecord(
                "MCP_PIPE", logging.ERROR, __file__, 1, f"Connection error: {error}", (),
                sys.exc_info(), "connect_to_server",
            )
            self.assertTrue(BridgeLogFilter().filter(record))
        formatted = logging.Formatter().format(record)
        self.assertIn("InvalidURI", formatted)
        self.assertNotIn(secret_url, formatted)
        self.assertNotIn("synthetic", formatted)

    def test_missing_endpoint_exits_with_stderr_and_empty_stdout(self):
        env = os.environ.copy()
        env["MCP_ENDPOINT"] = ""
        result = subprocess.run(
            [sys.executable, "-X", "utf8", str(ROOT / "run_xiaozhi.py")],
            cwd=ROOT, env=env, capture_output=True, text=True, encoding="utf-8", timeout=15,
        )
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, "")
        self.assertIn("MCP_ENDPOINT", result.stderr)


class WebSocketBridgeTests(unittest.IsolatedAsyncioTestCase):
    async def test_child_exit_and_socket_disconnect_both_reconnect(self):
        connections = asyncio.Queue()
        launches = []
        original_command = server_command

        def command(target, *, mode, model=None):
            argv, env = original_command(target, mode=mode, model=model)
            launches.append(len(launches))
            if len(launches) == 1:
                return [sys.executable, "-c", "raise SystemExit(7)"], env
            if len(launches) == 2:
                # A hung child ignores stdin EOF until the bridge shuts it down.
                return [sys.executable, "-c", "import time; time.sleep(60)"], env
            return argv, env

        async def handle(socket):
            await connections.put(socket)
            await socket.wait_closed()

        async with serve(handle, "127.0.0.1", 0) as server:
            port = server.sockets[0].getsockname()[1]
            with patch("run_xiaozhi.server_command", side_effect=command):
                bridge = asyncio.create_task(run_bridge(f"ws://127.0.0.1:{port}"))
                try:
                    first = await asyncio.wait_for(connections.get(), 5)
                    await asyncio.wait_for(first.wait_closed(), 8)
                    second = await asyncio.wait_for(connections.get(), 8)
                    await second.close()
                    third = await asyncio.wait_for(connections.get(), 15)
                    await third.send(json.dumps({"jsonrpc": "2.0", "id": 1, "method": "ping"}))
                    response = json.loads(await asyncio.wait_for(third.recv(), 8))
                    self.assertEqual(response, {"jsonrpc": "2.0", "id": 1, "result": {}})
                    self.assertEqual(len(launches), 3)
                finally:
                    bridge.cancel()
                    with suppress(asyncio.CancelledError):
                        await bridge

    async def test_websocket_auth_failure_stops_without_retry(self):
        from http import HTTPStatus
        from websockets.exceptions import InvalidStatus

        handshakes = []

        def reject(connection, request):
            handshakes.append(request.path)
            return connection.respond(HTTPStatus.UNAUTHORIZED, "Synthetic test")

        async with serve(lambda socket: socket.close(), "127.0.0.1", 0, process_request=reject) as server:
            port = server.sockets[0].getsockname()[1]
            with self.assertRaises(InvalidStatus):
                await asyncio.wait_for(run_bridge(f"ws://127.0.0.1:{port}"), 5)
        self.assertEqual(handshakes, ["/"])

    async def test_official_pipe_discovers_and_calls_mock_tools_over_loopback(self):
        completed = asyncio.get_running_loop().create_future()

        async def handle(socket):
            async def request(req_id, method, params=None):
                frame = {"jsonrpc": "2.0", "id": req_id, "method": method}
                if params is not None:
                    frame["params"] = params
                await socket.send(json.dumps(frame, ensure_ascii=False))
                response = json.loads(await socket.recv())
                self.assertEqual(response["jsonrpc"], "2.0")
                self.assertEqual(response["id"], req_id)
                return response["result"]

            try:
                reply = await request(1, "initialize", {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {},
                    "clientInfo": {"name": "xiaodou-loopback", "version": "1"},
                })
                self.assertEqual(reply["serverInfo"]["name"], "xiaodou-zhihu-mock")
                await socket.send(json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}))
                cases = {
                    "get_zhihu_hot": {},
                    "ask_zhihu_zhida": {"question": "AI 能帮忙写作业吗？"},
                    "search_zhihu": {"query": "AI 写作业"},
                }
                listed = await request(2, "tools/list")
                self.assertCountEqual([tool["name"] for tool in listed["tools"]], cases)
                for req_id, (name, args) in enumerate(cases.items(), start=3):
                    result = await request(req_id, "tools/call", {"name": name, "arguments": args})
                    self.assertFalse(result.get("isError", False))
                    self.assertEqual(result["structuredContent"]["mode"], "mock")
                completed.set_result(None)
            except Exception as error:
                if not completed.done():
                    completed.set_exception(error)
            await socket.wait_closed()

        async with serve(handle, "127.0.0.1", 0) as server:
            port = server.sockets[0].getsockname()[1]
            # Loopback uses a local test server. The CLI accepts only wss endpoints.
            with patch.dict(os.environ):
                bridge = asyncio.create_task(run_bridge(f"ws://127.0.0.1:{port}"))
                try:
                    await asyncio.wait_for(completed, timeout=15)
                finally:
                    bridge.cancel()
                    with suppress(asyncio.CancelledError):
                        await bridge
