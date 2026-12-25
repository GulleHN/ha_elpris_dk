import asyncio
import sys
import types
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

package = types.ModuleType("custom_components.elpris_dk")
package.__path__ = [
    str(Path(__file__).resolve().parents[1] / "custom_components" / "elpris_dk")
]
sys.modules["custom_components.elpris_dk"] = package

from custom_components.elpris_dk.pricing import (
    _fetch_eds,
    calculate_hour_cost,
    fetch_hourly_spot_prices,
    get_active_contract,
    get_elafgift_excl_vat,
)
from custom_components.elpris_dk import pricing


def test_elafgift_changes_by_year():
    assert get_elafgift_excl_vat(datetime(2024, 6, 1)) == 0.761
    assert get_elafgift_excl_vat(datetime(2025, 6, 1)) == 0.720
    assert get_elafgift_excl_vat(datetime(2026, 6, 1)) == 0.008


def test_active_contract_uses_valid_from_date():
    contracts = [
        {"valid_from": "2026-01-01", "name": "A"},
        {"valid_from": "2027-01-01", "name": "B"},
    ]
    assert get_active_contract(
        contracts, datetime(2026, 12, 31)
    )["name"] == "A"
    assert get_active_contract(
        contracts, datetime(2027, 1, 1)
    )["name"] == "B"


def test_calculate_hour_cost_with_variable_spot_price():
    dt_utc = datetime(2026, 1, 15, 12, tzinfo=timezone.utc)
    contracts = [
        {
            "valid_from": "2026-01-01",
            "name": "AURA",
            "surcharge_incl_vat": 0.23,
            "fixed_kwh_price_incl_vat": 0.0,
            "monthly_fixed_incl_vat": 57.19,
            "grid_discount_pct": 18.28,
        }
    ]
    grid_rows = [
        {
            "ValidFrom": "2026-01-01",
            "ValidTo": "2027-01-01",
            "Price1": 0.2,
        }
    ]
    tso_rows = [
        {
            "Note": "Systemtarif",
            "ValidFrom": "2026-01-01",
            "ValidTo": "2027-01-01",
            "Price1": 0.1,
        }
    ]

    cost = calculate_hour_cost(
        dt_utc, 1.0, 1.0, grid_rows, tso_rows, contracts
    )
    assert cost > 1.0


def test_fetch_eds_retries_rate_limit_and_honors_retry_after(monkeypatch):
    class Response:
        def __init__(self, status, headers=None):
            self.status = status
            self.headers = headers or {}

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        def raise_for_status(self):
            if self.status >= 400:
                raise AssertionError(f"Unexpected HTTP status: {self.status}")

        async def json(self):
            return {"records": [{"value": 42}]}

    class Session:
        def __init__(self):
            self.responses = [
                Response(429, {"Retry-After": "3"}),
                Response(200),
            ]

        def get(self, *_args, **_kwargs):
            return self.responses.pop(0)

    delays = []

    async def fake_sleep(delay):
        delays.append(delay)

    monkeypatch.setattr(pricing.asyncio, "sleep", fake_sleep)
    records = asyncio.run(_fetch_eds(Session(), "DayAheadPrices", {}))

    assert records == [{"value": 42}]
    assert delays == [3.0]


def test_fetch_hourly_spot_prices_uses_larger_api_chunks(monkeypatch):
    requests = []

    async def fake_fetch(_session, dataset, params):
        requests.append((dataset, params))
        return []

    monkeypatch.setattr(pricing, "_fetch_eds", fake_fetch)
    prices = asyncio.run(
        fetch_hourly_spot_prices(
            None,
            datetime(2023, 1, 1, tzinfo=timezone.utc),
            datetime(2025, 12, 1, tzinfo=timezone.utc),
            "DK1",
        )
    )

    assert prices == {}
    assert [dataset for dataset, _params in requests] == [
        "Elspotprices",
        "Elspotprices",
        "Elspotprices",
        "DayAheadPrices",
    ]
