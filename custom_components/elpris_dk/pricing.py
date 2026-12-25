from __future__ import annotations

import asyncio
import json
import logging
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from zoneinfo import ZoneInfo

import aiohttp

from .const import ELAFGIFT_EXCL_VAT, ENERGINET_GLN, VAT_RATE

_LOGGER = logging.getLogger(__name__)
DK_TZ = ZoneInfo("Europe/Copenhagen")
EDS_BASE = "https://api.energidataservice.dk/dataset"
DAY_AHEAD_CUTOFF = datetime(2025, 10, 1, 0, 0, tzinfo=timezone.utc)
EDS_MAX_RETRIES = 4


def _retry_delay(retry_after: str | None, retry_number: int) -> float:
    if retry_after:
        try:
            return max(0.0, float(retry_after))
        except ValueError:
            try:
                retry_at = parsedate_to_datetime(retry_after)
                if retry_at.tzinfo is None:
                    retry_at = retry_at.replace(tzinfo=timezone.utc)
                return max(
                    0.0, (retry_at - datetime.now(timezone.utc)).total_seconds()
                )
            except (TypeError, ValueError, OverflowError):
                pass
    return float(2**retry_number)


def get_elafgift_excl_vat(dt_dk: datetime) -> float:
    date_str = dt_dk.strftime("%Y-%m-%d")
    rate = ELAFGIFT_EXCL_VAT[0][1]
    for valid_from, val in ELAFGIFT_EXCL_VAT:
        if date_str >= valid_from:
            rate = val
    return rate


def get_active_contract(contracts: list[dict], dt_dk: datetime) -> dict:
    date_str = dt_dk.strftime("%Y-%m-%d")
    sorted_contracts = sorted(
        contracts, key=lambda contract: contract.get("valid_from", "1970-01-01")
    )
    if not sorted_contracts:
        raise ValueError("Mindst én el-aftale skal være konfigureret")

    active = sorted_contracts[0]
    for contract in sorted_contracts:
        if date_str >= contract.get("valid_from", "1970-01-01"):
            active = contract
    return active


async def _fetch_eds(
    session: aiohttp.ClientSession, dataset: str, params: dict
) -> list[dict]:
    url = f"{EDS_BASE}/{dataset}"
    for retry_number in range(EDS_MAX_RETRIES + 1):
        async with session.get(
            url, params=params, timeout=aiohttp.ClientTimeout(total=30)
        ) as response:
            if response.status != 429:
                response.raise_for_status()
                data = await response.json()
                return data.get("records", [])

            if retry_number == EDS_MAX_RETRIES:
                response.raise_for_status()

            delay = _retry_delay(
                response.headers.get("Retry-After"), retry_number
            )

        _LOGGER.warning(
            "Energi Data Service rate-limited %s; retrying in %.1f seconds "
            "(attempt %d/%d)",
            dataset,
            delay,
            retry_number + 1,
            EDS_MAX_RETRIES,
        )
        await asyncio.sleep(delay)

    raise RuntimeError("Uventet afslutning af Energi Data Service retry-loop")


async def fetch_hourly_spot_prices(
    session: aiohttp.ClientSession,
    start_utc: datetime,
    end_utc: datetime,
    price_area: str,
) -> dict[datetime, float]:
    """Returner {hour_start_utc: spot_kr_per_kwh_excl_vat}."""
    prices: dict[datetime, float] = {}
    filt = json.dumps({"PriceArea": [price_area]})

    if start_utc < DAY_AHEAD_CUTOFF:
        cur = start_utc
        stop = min(end_utc, DAY_AHEAD_CUTOFF)
        while cur < stop:
            chunk_end = min(cur + timedelta(days=365), stop)
            records = await _fetch_eds(
                session,
                "Elspotprices",
                {
                    "start": cur.strftime("%Y-%m-%dT%H:%M"),
                    "end": chunk_end.strftime("%Y-%m-%dT%H:%M"),
                    "filter": filt,
                    "limit": 0,
                },
            )
            for record in records:
                value = record.get("SpotPriceDKK")
                timestamp = record.get("HourUTC")
                if value is None or not timestamp:
                    continue
                dt = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                prices[dt.replace(minute=0, second=0, microsecond=0)] = (
                    float(value) / 1000.0
                )
            cur = chunk_end

    if end_utc > DAY_AHEAD_CUTOFF:
        cur = max(start_utc, DAY_AHEAD_CUTOFF)
        hourly_buckets: dict[datetime, list[float]] = defaultdict(list)
        while cur < end_utc:
            chunk_end = min(cur + timedelta(days=90), end_utc)
            records = await _fetch_eds(
                session,
                "DayAheadPrices",
                {
                    "start": cur.strftime("%Y-%m-%dT%H:%M"),
                    "end": chunk_end.strftime("%Y-%m-%dT%H:%M"),
                    "filter": filt,
                    "limit": 0,
                },
            )
            for record in records:
                value = record.get("DayAheadPriceDKK")
                timestamp = record.get("TimeUTC")
                if value is None or not timestamp:
                    continue
                dt = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                hour_dt = dt.replace(minute=0, second=0, microsecond=0)
                hourly_buckets[hour_dt].append(float(value) / 1000.0)
            cur = chunk_end

        for hour_dt, values in hourly_buckets.items():
            if values:
                prices[hour_dt] = sum(values) / len(values)

    return prices


async def fetch_tariffs(
    session: aiohttp.ClientSession, grid_gln: str
) -> tuple[list[dict], list[dict]]:
    """Hent historiske D03-tariffer for netselskab og Energinet."""
    grid_records = await _fetch_eds(
        session,
        "DatahubPricelist",
        {
            "filter": json.dumps({"GLN_Number": [grid_gln], "ChargeType": ["D03"]}),
            "limit": 0,
        },
    )
    tso_records = await _fetch_eds(
        session,
        "DatahubPricelist",
        {
            "filter": json.dumps(
                {"GLN_Number": [ENERGINET_GLN], "ChargeType": ["D03"]}
            ),
            "limit": 0,
        },
    )

    def _is_grid_c(record: dict) -> bool:
        note = (record.get("Note") or "").lower()
        code = (record.get("ChargeTypeCode") or "").lower()
        excluded = (
            "egenprod",
            "rådighed",
            "b-lav",
            "b-høj",
            "a-lav",
            "a-høj",
        )
        if any(term in note for term in excluded):
            return False
        return "nettarif c" in note or "c-kunde" in note or "_c" in code

    def _is_tso_consumption(record: dict) -> bool:
        note = (record.get("Note") or "").lower()
        if "produkt" in note or "egenprod" in note:
            return False
        return "systemtarif" in note or "transmissions" in note

    return (
        [record for record in grid_records if _is_grid_c(record)],
        [record for record in tso_records if _is_tso_consumption(record)],
    )


def _row_price_for_hour(record: dict, hour_dk: int) -> float:
    value = record.get(f"Price{hour_dk + 1}")
    if value is None:
        value = record.get("Price1")
    return float(value) if value is not None else 0.0


def _is_valid_on(record: dict, date_str: str) -> bool:
    valid_from = (record.get("ValidFrom") or "1970-01-01")[:10]
    valid_to = (record.get("ValidTo") or "2999-12-31")[:10]
    return valid_from <= date_str < valid_to


def get_grid_and_tso_excl_vat(
    dt_dk: datetime, grid_rows: list[dict], tso_rows: list[dict]
) -> tuple[float, float]:
    date_str = dt_dk.strftime("%Y-%m-%d")
    hour_dk = dt_dk.hour

    grid_tariff = 0.0
    for row in grid_rows:
        if _is_valid_on(row, date_str):
            grid_tariff = _row_price_for_hour(row, hour_dk)
            break

    tso_total = 0.0
    seen_types: set[str] = set()
    for row in tso_rows:
        if _is_valid_on(row, date_str):
            note = (row.get("Note") or "").lower()
            kind = "sys" if "systemtarif" in note else "trans"
            if kind not in seen_types:
                tso_total += _row_price_for_hour(row, hour_dk)
                seen_types.add(kind)

    return grid_tariff, tso_total


def calculate_hour_cost(
    dt_utc: datetime,
    kwh: float,
    spot_excl_vat: float,
    grid_rows: list[dict],
    tso_rows: list[dict],
    contracts: list[dict],
) -> float:
    dt_dk = dt_utc.astimezone(DK_TZ)
    contract = get_active_contract(contracts, dt_dk)

    grid_excl, tso_excl = get_grid_and_tso_excl_vat(dt_dk, grid_rows, tso_rows)
    grid_discount = float(contract.get("grid_discount_pct", 0.0)) / 100.0
    grid_excl_net = grid_excl * (1.0 - grid_discount)
    elafgift_excl = get_elafgift_excl_vat(dt_dk)

    if contract.get("fixed_kwh_price_incl_vat", 0.0) > 0:
        energy_incl = float(contract["fixed_kwh_price_incl_vat"])
    else:
        energy_incl = spot_excl_vat * VAT_RATE + float(
            contract.get("surcharge_incl_vat", 0.0)
        )

    variable_price_incl = (
        energy_incl + (grid_excl_net + tso_excl + elafgift_excl) * VAT_RATE
    )

    first_of_month = dt_dk.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    next_month = (first_of_month.replace(day=28) + timedelta(days=4)).replace(
        day=1
    )
    hours_in_month = (next_month - first_of_month).total_seconds() / 3600.0
    fixed_per_hour = float(contract.get("monthly_fixed_incl_vat", 0.0)) / hours_in_month

    return kwh * variable_price_incl + fixed_per_hour
