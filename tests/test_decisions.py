"""Public acceptance of the commercial cases on one explicit, reproducible cut."""

from uuid import uuid4

from src.data.demo import install
from src.data.demo_finance import finance_token
from src.services.decisions.jobs import process_decision
from src.services.finance.contracts import Product
from src.services.finance.pricing import price_options


def test_demo_accounts_and_the_same_worker_price(db, api):
    token = uuid4().hex
    install(db, token)
    headers = {"Authorization": "Bearer " + finance_token(token)}
    cut = api.get("/api/v1/finance/policies", headers=headers).json()[0]["published_at"]
    accounts = api.get("/api/v1/accounts", headers=headers).json()["items"]
    expected = {
        "Бюро Сфера": ("A", "discount"),
        "Студия Маяк": ("B", "regular"),
        "Артель Форма": ("C", "discount"),
        "Дом Сетки": (None, "skip"),
        "Архив Луч": ("B", "discount"),
    }
    assert {a["name"] for a in accounts} == set(expected)
    for account in accounts:
        query = {
            "account_id": account["id"],
            "as_of": cut,
            "known_at": cut,
            "channel": "email",
        }
        view = api.post("/api/v1/decisions/preview", headers=headers, json=query)
        assert view.status_code == 200, view.text
        result = view.json()
        assert (result["track"], result["action"]) == expected[account["name"]]
        body = dict(query, request_id=str(uuid4()))
        queued = api.post("/api/v1/decisions", headers=headers, json=body)
        assert queued.status_code == 202, queued.text
        assert process_decision(db)
        job = api.get("/api/v1/decisions/" + body["request_id"], headers=headers).json()
        assert job["result"] == result
        assert (
            result["reasons"]
            and result["algorithm_version"]
            and result["policy_version"]
        )
        if result["quote"]:
            assert result["quote"]["price_minor"] and result["event_ids"]
        elif account["name"] == "Дом Сетки":
            assert "history_incomplete" in result["reason_codes"]


def test_integer_rounding_and_exact_margin_boundary():
    product = Product(
        key="unit",
        name="Единица",
        price_minor=101,
        variable_cost_minor=51,
        interval_months=0,
    )
    options = price_options(product, 1, [5000, 0], 0)
    assert [(o.price_minor, o.margin_minor, o.allowed) for o in options] == [
        (51, 0, True),
        (101, 50, True),
    ]
    product = product.model_copy(
        update={"price_minor": 10000, "variable_cost_minor": 7200}
    )
    assert price_options(product, 1, [1000, 0], 2000)[0].allowed
    assert not price_options(product, 1, [1000, 0], 2001)[0].allowed
