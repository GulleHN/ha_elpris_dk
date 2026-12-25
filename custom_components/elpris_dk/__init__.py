from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from homeassistant.components.recorder import get_instance
from homeassistant.components.recorder.models import (
    StatisticData,
    StatisticMeanType,
    StatisticMetaData,
)
from homeassistant.components.recorder.statistics import (
    async_add_external_statistics,
    statistics_during_period,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.event import async_track_time_interval

from .const import (
    CONF_CONTRACTS,
    CONF_GRID_GLN,
    CONF_PRICE_AREA,
    CONF_SOURCE_ENTITY,
    DOMAIN,
)
from .pricing import calculate_hour_cost, fetch_hourly_spot_prices, fetch_tariffs

_LOGGER = logging.getLogger(__name__)


async def async_recalculate(hass: HomeAssistant, entry: ConfigEntry) -> None:
    config = {**entry.data, **entry.options}
    source_entity: str = config[CONF_SOURCE_ENTITY]
    price_area: str = config[CONF_PRICE_AREA]
    grid_gln: str = config[CONF_GRID_GLN]
    contracts: list[dict] = config[CONF_CONTRACTS]

    start_search = datetime(2023, 1, 1, 0, 0, tzinfo=timezone.utc)
    end_search = datetime.now(timezone.utc)

    raw_stats = await get_instance(hass).async_add_executor_job(
        statistics_during_period,
        hass,
        start_search,
        end_search,
        {source_entity},
        "hour",
        None,
        {"change"},
    )
    rows = raw_stats.get(source_entity, [])
    if not rows:
        _LOGGER.warning("elpris_dk: Ingen timedata fundet på %s", source_entity)
        return

    parsed: list[tuple[datetime, float]] = []
    for row in rows:
        change = row.get("change")
        if change is None:
            continue
        raw_start = row["start"]
        if isinstance(raw_start, (int, float)):
            dt_utc = datetime.fromtimestamp(raw_start, tz=timezone.utc)
        else:
            dt_utc = raw_start.astimezone(timezone.utc)
        parsed.append(
            (dt_utc.replace(minute=0, second=0, microsecond=0), float(change))
        )

    if not parsed:
        return

    parsed.sort(key=lambda item: item[0])
    first_dt = parsed[0][0]
    last_dt = parsed[-1][0] + timedelta(hours=1)

    session = async_get_clientsession(hass)
    spot_prices = await fetch_hourly_spot_prices(
        session, first_dt, last_dt, price_area
    )
    grid_rows, tso_rows = await fetch_tariffs(session, grid_gln)

    statistic_rows: list[StatisticData] = []
    running_sum = 0.0
    for dt_utc, kwh in parsed:
        spot = spot_prices.get(dt_utc)
        if spot is None:
            continue
        hour_cost = calculate_hour_cost(
            dt_utc, kwh, spot, grid_rows, tso_rows, contracts
        )
        running_sum += hour_cost
        statistic_rows.append(
            StatisticData(
                start=dt_utc,
                state=round(hour_cost, 4),
                sum=round(running_sum, 4),
            )
        )

    if not statistic_rows:
        _LOGGER.warning("elpris_dk: Ingen registreringer kunne beregnes")
        return

    metadata = StatisticMetaData(
        mean_type=StatisticMeanType.NONE,
        has_sum=True,
        name="Elpris (historisk)",
        source=DOMAIN,
        statistic_id=f"{DOMAIN}:total_cost",
        unit_class=None,
        unit_of_measurement="DKK",
    )
    async_add_external_statistics(hass, metadata, statistic_rows)
    _LOGGER.info(
        "elpris_dk: Skrev %d timeregistreringer til %s:total_cost (total %.2f DKK)",
        len(statistic_rows),
        DOMAIN,
        running_sum,
    )


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    async def _run(_now=None):
        try:
            await async_recalculate(hass, entry)
        except Exception as err:
            _LOGGER.exception("elpris_dk beregningsfejl: %s", err)

    hass.async_create_task(_run())
    unsubscribe = async_track_time_interval(hass, _run, timedelta(hours=6))
    entry.async_on_unload(unsubscribe)
    entry.async_on_unload(entry.add_update_listener(_async_reload_entry))

    async def _handle_service(_call: ServiceCall) -> None:
        await async_recalculate(hass, entry)

    if not hass.services.has_service(DOMAIN, "recalculate"):
        hass.services.async_register(DOMAIN, "recalculate", _handle_service)

    return True


async def _async_reload_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    if hass.services.has_service(DOMAIN, "recalculate"):
        hass.services.async_remove(DOMAIN, "recalculate")
    return True
