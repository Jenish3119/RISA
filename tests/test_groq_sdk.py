"""Offline checks for the official SDK client and its structured error types."""
import pytest

from app import agent


def test_official_groq_sdk_client_constructs_and_closes():
    groq = pytest.importorskip("groq")
    client = agent._create_groq_client("test-only-key", 17)
    try:
        assert isinstance(client, groq.Groq)
    finally:
        client.close()


def test_official_sdk_errors_are_classified_without_body_logging():
    groq = pytest.importorskip("groq")
    import httpx

    request = httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions")
    model_body = {"error": {"type": "permission_error", "message": "Model is not available to this project."}}
    model_response = httpx.Response(403, headers={"x-request-id": "req-model"}, json=model_body, request=request)
    model_error = groq.PermissionDeniedError("forbidden", response=model_response, body=model_body)
    assert agent._groq_error_details(model_error)[1] == "model_permission"

    edge_response = httpx.Response(403, headers={"content-type": "text/html", "cf-ray": "ray-1"},
                                   text="Cloudflare access denied", request=request)
    edge_error = groq.PermissionDeniedError("forbidden", response=edge_response, body="Cloudflare access denied")
    assert agent._groq_error_details(edge_error)[1] == "edge_or_network_restriction"

    auth_body = {"error": {"type": "authentication_error", "code": "invalid_api_key"}}
    auth_response = httpx.Response(401, headers={"x-request-id": "req-auth"}, json=auth_body, request=request)
    auth_error = groq.AuthenticationError("unauthorized", response=auth_response, body=auth_body)
    assert agent._groq_error_details(auth_error)[1] == "authentication"
