"""Launch Xiaodou through the upstream Xiaozhi MCP pipe."""

import argparse
import asyncio
import importlib.util
import json
import logging
import os
import subprocess
import sys
from functools import partial
from pathlib import Path
from urllib.parse import urlsplit

from dotenv import dotenv_values
from websockets.exceptions import InvalidStatus

from instance_lock import AlreadyRunning, instance_lock
from zhihu_client import CLI, read_answer_model, read_mode, read_voice_answer_timeout

ROOT = Path(__file__).resolve().parent
PIPE_PATH = ROOT / "vendor" / "mcp-calculator" / "mcp_pipe.py"
SERVER_PATH = ROOT / "zhihu_mcp.py"
logger = logging.getLogger("xiaodou")


class BridgeLogFilter(logging.Filter):
    """Keep useful failure types while discarding remote exception text."""

    def filter(self, record: logging.LogRecord) -> bool:
        if record.name != logger.name and record.levelno >= logging.WARNING:
            error = record.exc_info[1] if record.exc_info else sys.exception()
            record.msg = "桥接事件 %s"
            record.args = (record.funcName,)
            if isinstance(error, InvalidStatus):
                record.msg += "（HTTP %d）"
                record.args += (error.response.status_code,)
            elif error is not None:
                record.msg += "（%s）"
                record.args += (type(error).__name__,)
            record.exc_info = None
            record.exc_text = None
            record.stack_info = None
        return True


def read_endpoint(settings=None) -> str:
    endpoint = os.environ.get("MCP_ENDPOINT")
    if endpoint is None:
        if settings is None:
            settings = dotenv_values(ROOT / ".env", encoding="utf-8-sig", interpolate=False)
        endpoint = settings.get("MCP_ENDPOINT")
    return (endpoint or "").strip()


def is_secure_endpoint(endpoint: str) -> bool:
    if not endpoint or any(char.isspace() for char in endpoint) or "#" in endpoint:
        return False
    try:
        uri = urlsplit(endpoint)
        port = uri.port
        return bool(
            uri.scheme == "wss"
            and uri.hostname
            and uri.username is None
            and port != 0
        )
    except ValueError:
        return False


def server_command(_target: str, *, mode: str, model=None, voice_timeout=None) -> tuple[list[str], dict[str, str]]:
    env = os.environ.copy()
    env["ZHIHU_MODE"] = mode
    env.pop("MCP_ENDPOINT", None)
    if mode == "mock":
        env.pop("ZHIHU_ACCESS_SECRET", None)
    else:
        if model is not None:
            env["ZHIHU_ANSWER_MODEL"] = model
        if voice_timeout is not None:
            env["ZHIHU_VOICE_ANSWER_TIMEOUT"] = str(voice_timeout)
    return [sys.executable, "-E", "-X", "utf8", str(SERVER_PATH)], env


async def run_bridge(endpoint: str, *, mode: str = "mock", model=None, voice_timeout=None) -> None:
    # The launcher owns .env loading and the fixed single-server command.
    spec = importlib.util.spec_from_file_location("xiaozhi_mcp_pipe", PIPE_PATH)
    pipe = importlib.util.module_from_spec(spec)
    previous = os.environ.get("PYTHON_DOTENV_DISABLED")
    os.environ["PYTHON_DOTENV_DISABLED"] = "1"
    try:
        spec.loader.exec_module(pipe)
    finally:
        if previous is None:
            del os.environ["PYTHON_DOTENV_DISABLED"]
        else:
            os.environ["PYTHON_DOTENV_DISABLED"] = previous
    options = {"mode": mode, "model": model}
    if voice_timeout is not None:
        options["voice_timeout"] = voice_timeout
    pipe.build_server_command = partial(server_command, **options)
    await pipe.connect_with_retry(endpoint, SERVER_PATH.name)


def cli_status(*args):
    env = os.environ.copy()
    env.pop("MCP_ENDPOINT", None)
    return json.loads(subprocess.check_output(
        [str(CLI), *args], cwd=ROOT, env=env, stdin=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL, encoding="utf-8-sig", timeout=5,
    ))


def check_live_cli() -> bool:
    try:
        version = cli_status("version")
        auth = cli_status("auth", "status")
        if version.get("version") != CLI.parent.name or auth.get("ok") is not True:
            raise ValueError
    except (OSError, UnicodeError, ValueError, subprocess.SubprocessError, AttributeError):
        logger.error("无法检查本地知乎 CLI，请确认已按文档安装固定版本。")
        return False
    if auth.get("environment_set") is not True and auth.get("keychain") in (
        None, "missing", "unavailable", "empty", "not_configured",
    ):
        logger.error("未检测到可用的知乎凭证，请按本机授权文档配置后重试。")
        return False
    logger.info("知乎 CLI %s 本机检查通过。", CLI.parent.name)
    return True


def main() -> int:
    parser = argparse.ArgumentParser(description="小豆 MCP 桥接启动器")
    parser.add_argument("--check", action="store_true", help="只检查本机配置与依赖")
    args = parser.parse_args()
    handler = logging.StreamHandler(sys.stderr)
    handler.addFilter(BridgeLogFilter())
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
        handlers=[handler],
        force=True,
    )
    settings = dotenv_values(ROOT / ".env", encoding="utf-8-sig", interpolate=False)
    endpoint = read_endpoint(settings)
    if not is_secure_endpoint(endpoint):
        logger.error("请在本地 .env 或环境变量中设置完整的 wss:// MCP_ENDPOINT。")
        return 1
    if not PIPE_PATH.is_file():
        logger.error("找不到官方 mcp_pipe.py，请按 README 下载固定版本。")
        return 1
    try:
        mode = read_mode(settings)
        model = None
        voice_timeout = None
        if mode == "live":
            model = read_answer_model(settings)
            voice_timeout = read_voice_answer_timeout(settings)
            if not check_live_cli():
                return 1
            logger.info("知乎直答模型为 %s，语音工具总预算为 %g 秒。", model, voice_timeout)
    except ValueError as error:
        logger.error("%s", error)
        return 1
    try:
        logger.info("知乎数据模式为 %s。", mode)
        if args.check:
            logger.info("本机配置检查通过。")
            return 0
        with instance_lock(ROOT / ".local" / "xiaodou" / "bridge.lock"):
            asyncio.run(run_bridge(endpoint, mode=mode, model=model, voice_timeout=voice_timeout))
    except AlreadyRunning:
        logger.error("小豆 MCP 桥接已在本项目运行。")
        return 1
    except InvalidStatus as error:
        logger.error("小智拒绝接入（HTTP %d）。请检查控制台 MCP 接入点。", error.response.status_code)
        return 1
    except KeyboardInterrupt:
        logger.info("小豆 MCP 桥接已停止。")
    except Exception as error:
        logger.error("桥接启动失败（%s）。", type(error).__name__)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
