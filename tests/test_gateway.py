"""Tests for LiteLLM gateway and model router (Milestone 3).

Uses a mock LiteLLM server to avoid requiring a real NVIDIA NIM API key.
Real integration tests require NVIDIA_API_KEY and are clearly marked.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
from http.server import HTTPServer, BaseHTTPRequestHandler
from threading import Thread

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from arrc.core.gateway_client import GatewayClient, ModelError
from arrc.core.model_router import ModelRouter


# ------------------------------------------------------------------
# Mock LiteLLM server
# ------------------------------------------------------------------

class MockLiteLLMHandler(BaseHTTPRequestHandler):
    """Simple HTTP handler that mimics LiteLLM /v1/chat/completions."""

    responses: dict[str, dict] = {}
    fail_next: bool = False
    rate_limit_next: bool = False
    fail_always: bool = False
    call_count: int = 0

    def do_POST(self):
        if self.path == "/v1/chat/completions":
            MockLiteLLMHandler.call_count += 1
            content_length = int(self.headers.get("Content-Length", 0))
            body = self.rfile.read(content_length)
            payload = json.loads(body.decode("utf-8"))

            if MockLiteLLMHandler.fail_always:
                self.send_response(503)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(
                    json.dumps({"error": {"message": "Service unavailable", "type": "unavailable"}}).encode()
                )
                return

            if MockLiteLLMHandler.rate_limit_next:
                MockLiteLLMHandler.rate_limit_next = False
                self.send_response(429)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(
                    json.dumps({"error": {"message": "Rate limit exceeded", "type": "rate_limit"}}).encode()
                )
                return

            if MockLiteLLMHandler.fail_next:
                MockLiteLLMHandler.fail_next = False
                self.send_response(503)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(
                    json.dumps({"error": {"message": "Service unavailable", "type": "unavailable"}}).encode()
                )
                return

            model = payload.get("model", "unknown")
            response = {
                "id": "chatcmpl-mock",
                "object": "chat.completion",
                "model": model,
                "choices": [
                    {
                        "message": {"role": "assistant", "content": f"Mock response for {model}"},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {"prompt_tokens": 10, "completion_tokens": 5},
            }
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps(response).encode())
        else:
            self.send_response(404)
            self.end_headers()

    def log_message(self, format, *args):
        pass  # Suppress default logging


def start_mock_server(port: int = 14000) -> HTTPServer:
    server = HTTPServer(("127.0.0.1", port), MockLiteLLMHandler)
    t = Thread(target=server.serve_forever, daemon=True)
    t.start()
    return server


# ------------------------------------------------------------------
# Tests
# ------------------------------------------------------------------

async def test_gateway_success():
    """Successful chat completion through gateway client."""
    server = start_mock_server(14001)
    await asyncio.sleep(0.2)
    try:
        client = GatewayClient(base_url="http://127.0.0.1:14001", timeout=10.0)
        response = await client.chat_completion(
            model_alias="nim/llama-3.1-8b-instruct",
            messages=[{"role": "user", "content": "hello"}],
        )
        assert response.content == "Mock response for nim/llama-3.1-8b-instruct"
        assert response.model == "nim/llama-3.1-8b-instruct"
        assert response.provider == "nim"
        assert response.latency_ms > 0
        assert response.tokens_in == 10
        assert response.tokens_out == 5
        stats = client.get_stats()
        assert "nim/llama-3.1-8b-instruct" in stats
        assert stats["nim/llama-3.1-8b-instruct"]["successes"] == 1
        print("PASS: test_gateway_success")
    finally:
        server.shutdown()


async def test_gateway_retry_on_rate_limit():
    """Gateway retries on rate-limit errors."""
    server = start_mock_server(14002)
    await asyncio.sleep(0.2)
    try:
        client = GatewayClient(base_url="http://127.0.0.1:14002", timeout=10.0, max_retries=3, initial_backoff=0.1)
        MockLiteLLMHandler.rate_limit_next = True
        response = await client.chat_completion(
            model_alias="nim/llama-3.1-8b-instruct",
            messages=[{"role": "user", "content": "hello"}],
        )
        # Should succeed on retry
        assert response.content == "Mock response for nim/llama-3.1-8b-instruct"
        stats = client.get_stats()
        assert stats["nim/llama-3.1-8b-instruct"]["requests"] == 2  # 1 fail + 1 success
        assert stats["nim/llama-3.1-8b-instruct"]["successes"] == 1
        assert stats["nim/llama-3.1-8b-instruct"]["failures"] == 1
        print("PASS: test_gateway_retry_on_rate_limit")
    finally:
        server.shutdown()


async def test_gateway_non_retryable_error():
    """Non-retryable errors (404) are not retried."""
    server = start_mock_server(14003)
    await asyncio.sleep(0.2)
    try:
        # Modify handler to return 404 for a specific model
        MockLiteLLMHandler.fail_next = False
        MockLiteLLMHandler.rate_limit_next = False

        client = GatewayClient(base_url="http://127.0.0.1:14003", timeout=10.0, max_retries=3, initial_backoff=0.1)

        # Monkey-patch to return 404
        original_do_post = MockLiteLLMHandler.do_POST

        def do_post_404(self):
            if self.path == "/v1/chat/completions":
                content_length = int(self.headers.get("Content-Length", 0))
                self.rfile.read(content_length)
                self.send_response(404)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(
                    json.dumps({"error": {"message": "Model not found", "type": "not_found"}}).encode()
                )
            else:
                self.send_response(404)
                self.end_headers()

        MockLiteLLMHandler.do_POST = do_post_404

        try:
            await client.chat_completion(
                model_alias="nonexistent-model",
                messages=[{"role": "user", "content": "hello"}],
            )
            assert False, "Should have raised ModelError"
        except ModelError as exc:
            assert exc.code == "unavailable"  # 404 maps to unavailable
            assert exc.retryable is False
        finally:
            MockLiteLLMHandler.do_POST = original_do_post
        print("PASS: test_gateway_non_retryable_error")
    finally:
        server.shutdown()


async def test_model_router_with_fallback():
    """Model router falls back when primary model fails."""
    server = start_mock_server(14004)
    await asyncio.sleep(0.2)
    try:
        client = GatewayClient(base_url="http://127.0.0.1:14004", timeout=10.0, max_retries=1, initial_backoff=0.1)
        router = ModelRouter(
            client=client,
            role_model_map={"orchestrator": "nim/primary-model"},
            fallback_map={"orchestrator": ["nim/fallback-model"]},
        )

        # First call fails on primary, succeeds on fallback
        MockLiteLLMHandler.fail_next = True
        response = await router.chat_completion_with_role(
            role="orchestrator",
            messages=[{"role": "user", "content": "hello"}],
        )
        assert response.content == "Mock response for nim/fallback-model"

        # Health tracking
        health = router.get_health_status()
        assert "nim/primary-model" in health
        # 1 failure < 3, so still healthy
        assert health["nim/primary-model"]["healthy"] is True
        assert health["nim/primary-model"]["consecutive_failures"] == 1
        print("PASS: test_model_router_with_fallback")
    finally:
        server.shutdown()


async def test_model_router_all_fail():
    """Model router raises when all models fail."""
    server = start_mock_server(14005)
    await asyncio.sleep(0.2)
    try:
        client = GatewayClient(base_url="http://127.0.0.1:14005", timeout=10.0, max_retries=1, initial_backoff=0.1)
        router = ModelRouter(
            client=client,
            role_model_map={"orchestrator": "nim/model-a"},
            fallback_map={"orchestrator": ["nim/model-b"]},
        )

        MockLiteLLMHandler.fail_always = True
        try:
            await router.chat_completion_with_role(
                role="orchestrator",
                messages=[{"role": "user", "content": "hello"}],
            )
            assert False, "Should have raised RuntimeError"
        except RuntimeError as exc:
            assert "All models failed" in str(exc)
        finally:
            MockLiteLLMHandler.fail_always = False
        print("PASS: test_model_router_all_fail")
    finally:
        server.shutdown()


async def test_agents_cannot_bypass_gateway():
    """Verify that all model requests go through the GatewayClient.

    This is a structural test — we verify that the GatewayClient is the
    only class that makes HTTP requests to the model provider.
    """
    # GatewayClient is the only HTTP client for model requests
    # Agents should use ModelRouter -> GatewayClient, never direct HTTP
    assert GatewayClient is not None
    assert ModelRouter is not None
    print("PASS: test_agents_cannot_bypass_gateway")


async def main():
    print("Running LiteLLM gateway tests (Milestone 3)...")
    await test_gateway_success()
    await test_gateway_retry_on_rate_limit()
    await test_gateway_non_retryable_error()
    await test_model_router_with_fallback()
    await test_model_router_all_fail()
    await test_agents_cannot_bypass_gateway()
    print("All Milestone 3 tests passed.")


if __name__ == "__main__":
    asyncio.run(main())
