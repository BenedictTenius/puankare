"""Exercise the actual HTTP adapter, its allowlist and replayed selection."""

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from uuid import uuid4

import pytest
from test_offer_budget import BASE, calculation, post

from src.services.decisions.jobs import process_decision


@pytest.fixture
def model_server(monkeypatch):
    state = {"requests": [], "response": None}

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            assert self.path == "/api/chat"
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            state["requests"].append(body)
            reply = json.dumps(
                {"message": {"content": json.dumps(state["response"])}}
            ).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(reply)))
            self.end_headers()
            self.wfile.write(reply)

        def log_message(self, *args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        monkeypatch.setenv(
            "REGISTR_OLLAMA_URL", "http://127.0.0.1:" + str(server.server_port)
        )
        monkeypatch.setenv("REGISTR_OLLAMA_MODEL", "fixture")
        try:
            yield state
        finally:
            server.shutdown()
            worker.join()


def model_query(db, api, finance, key, version="model-1"):
    auth, _ = finance
    policy = api.get(BASE + "/finance/policies", headers=auth).json()[0]["policy"]
    new = post(
        api,
        auth,
        "/finance/policies",
        {
            "expected_version": policy["version"],
            "policy": dict(policy, version=version, selection_mode="model"),
        },
    )
    return dict(
        calculation(db, finance, key),
        as_of=new["published_at"],
        known_at=new["published_at"],
    )


def test_model_input_bounded_choice_immutable_memo_and_worker_parity(
    db, api, finance, model_server
):
    auth, _ = finance
    query = model_query(db, api, finance, "form")
    model_server["response"] = {
        "include": True,
        "basis": "feature_usage",
        "rule": "table-first",
        "discount_bps": 0,
        "target_feature": "export",
    }
    d = post(api, auth, "/decisions/preview", query)
    assert (
        d["action"] == "regular" and d["selection_source"] == "model" and d["advice_id"]
    )
    request = model_server["requests"][0]
    assert (
        request["stream"] is False
        and request["format"]["additionalProperties"] is False
    )
    context = json.loads(request["messages"][1]["content"])
    assert (
        context["facts"] and context["variants"] and "@example.test" not in str(context)
    )
    assert "fragment_text" not in str(context) and "event_ids" not in str(context)
    model_server["response"] = {"include": False, "basis": "usage_series"}
    assert post(api, auth, "/decisions/preview", query) == d
    key = str(uuid4())
    post(api, auth, "/decisions", dict(query, request_id=key), 202)
    process_decision(db)
    saved = api.get(BASE + "/decisions/" + key, headers=auth).json()
    assert (
        saved["result"] == d
        and saved["offer_state"] == "ready"
        and len(model_server["requests"]) == 1
    )
    audit = api.get(BASE + "/decisions/" + key + "/advice", headers=auth).json()
    assert audit["context"] == context and audit["choice"]["basis"] == "feature_usage"
    assert d["model_basis"] == "feature_usage"
    other = dict(
        calculation(db, finance, "sphere"),
        as_of=query["as_of"],
        known_at=query["known_at"],
    )
    excluded = post(api, auth, "/decisions/preview", other)
    assert (
        excluded["selection_source"] == "model"
        and excluded["quote"] is None
        and excluded["action"] == "skip"
    )


@pytest.mark.parametrize(
    "response",
    [
        {
            "include": True,
            "basis": "refund_history",
            "rule": "workspace-upgrade",
            "discount_bps": 0,
            "target_feature": "export",
        },
        {
            "include": True,
            "basis": "feature_usage",
            "rule": "workspace-upgrade",
            "discount_bps": 9500,
            "target_feature": "export",
        },
        {
            "include": True,
            "basis": "feature_usage",
            "rule": "workspace-upgrade",
            "discount_bps": 0,
            "target_feature": "unused",
        },
        {
            "include": True,
            "basis": "feature_usage",
            "rule": "workspace-upgrade",
            "discount_bps": True,
            "target_feature": "export",
        },
        {
            "include": True,
            "basis": "feature_usage",
            "rule": "workspace-upgrade",
            "discount_bps": 0,
            "target_feature": "export",
            "price_minor": 1,
        },
    ],
)
def test_invalid_model_rate_target_or_shape_reuses_company_policy(
    db, api, finance, model_server, response
):
    auth, _ = finance
    model_server["response"] = response
    d = post(api, auth, "/decisions/preview", model_query(db, api, finance, "sphere"))
    assert (
        d["selection_source"] == "policy_fallback"
        and d["quote"]["discount_bps"] == 1000
    )
    assert "model_fallback" in d["reason_codes"] and d["quote"]["requires_approval"]


def test_absent_model_still_prices_and_preserves_choice_across_retries(
    db, api, finance, monkeypatch
):
    monkeypatch.delenv("REGISTR_OLLAMA_URL", raising=False)
    auth, _ = finance
    query = model_query(db, api, finance, "form")
    d = post(api, auth, "/decisions/preview", query)
    assert (
        d["selection_source"] == "policy_fallback"
        and d["quote"]["price_minor"] == "45000"
    )
    assert post(api, auth, "/decisions/preview", query) == d
