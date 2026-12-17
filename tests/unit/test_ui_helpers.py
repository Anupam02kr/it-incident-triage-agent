"""Unit tests for Streamlit UI backend client helper."""

import httpx

from app.ui.streamlit_app import submit_ticket_to_backend


def test_submit_ticket_handles_400_and_unreachable_errors(monkeypatch):
    def fake_post_400(self, url, json):
        return httpx.Response(
            status_code=400,
            json={"error": "Invalid incident ticket payload", "details": [{"field": "body.description"}]},
        )

    monkeypatch.setattr(httpx.Client, "post", fake_post_400)
    result, err = submit_ticket_to_backend("http://localhost:8000", {"description": ""})
    assert result is None
    assert err is not None
    assert "HTTP 400" in err
