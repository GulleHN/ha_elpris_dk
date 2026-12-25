from __future__ import annotations

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.core import callback

from .const import (
    CONF_CONTRACTS,
    CONF_GRID_GLN,
    CONF_PRICE_AREA,
    CONF_SOURCE_ENTITY,
    DEFAULT_GRID_GLN,
    DEFAULT_PRICE_AREA,
    DEFAULT_SOURCE_ENTITY,
    DOMAIN,
)

DATE_SCHEMA = vol.All(str, vol.Match(r"^\d{4}-\d{2}-\d{2}$"))


def _contract_schema(defaults: dict | None = None) -> vol.Schema:
    values = defaults or {}
    return vol.Schema(
        {
            vol.Required(
                "valid_from", default=values.get("valid_from", "2026-01-01")
            ): DATE_SCHEMA,
            vol.Required("name", default=values.get("name", "AURA Light")): str,
            vol.Required(
                "surcharge_incl_vat",
                default=values.get("surcharge_incl_vat", 0.23),
            ): vol.Coerce(float),
            vol.Required(
                "fixed_kwh_price_incl_vat",
                default=values.get("fixed_kwh_price_incl_vat", 0.0),
            ): vol.Coerce(float),
            vol.Required(
                "monthly_fixed_incl_vat",
                default=values.get("monthly_fixed_incl_vat", 57.19),
            ): vol.Coerce(float),
            vol.Required(
                "grid_discount_pct",
                default=values.get("grid_discount_pct", 18.28),
            ): vol.Coerce(float),
        }
    )


class ElprisConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input=None):
        if self._async_current_entries():
            return self.async_abort(reason="already_configured")

        if user_input is not None:
            contract = {
                "valid_from": user_input["valid_from"],
                "name": user_input["name"],
                "surcharge_incl_vat": user_input["surcharge_incl_vat"],
                "fixed_kwh_price_incl_vat": user_input[
                    "fixed_kwh_price_incl_vat"
                ],
                "monthly_fixed_incl_vat": user_input["monthly_fixed_incl_vat"],
                "grid_discount_pct": user_input["grid_discount_pct"],
            }
            return self.async_create_entry(
                title="Elpris DK",
                data={
                    CONF_SOURCE_ENTITY: user_input[CONF_SOURCE_ENTITY],
                    CONF_PRICE_AREA: user_input[CONF_PRICE_AREA],
                    CONF_GRID_GLN: user_input[CONF_GRID_GLN],
                    CONF_CONTRACTS: [contract],
                },
            )

        schema = vol.Schema(
            {
                vol.Required(CONF_SOURCE_ENTITY, default=DEFAULT_SOURCE_ENTITY): str,
                vol.Required(CONF_PRICE_AREA, default=DEFAULT_PRICE_AREA): vol.In(
                    ["DK1", "DK2"]
                ),
                vol.Required(CONF_GRID_GLN, default=DEFAULT_GRID_GLN): str,
                vol.Required("valid_from", default="2026-01-01"): DATE_SCHEMA,
                vol.Required("name", default="AURA Light"): str,
                vol.Required("surcharge_incl_vat", default=0.23): vol.Coerce(float),
                vol.Required(
                    "fixed_kwh_price_incl_vat", default=0.0
                ): vol.Coerce(float),
                vol.Required(
                    "monthly_fixed_incl_vat", default=57.19
                ): vol.Coerce(float),
                vol.Required("grid_discount_pct", default=18.28): vol.Coerce(float),
            }
        )
        return self.async_show_form(step_id="user", data_schema=schema)

    @staticmethod
    @callback
    def async_get_options_flow(config_entry):
        return ElprisOptionsFlow(config_entry)


class ElprisOptionsFlow(config_entries.OptionsFlow):
    def __init__(self, config_entry: config_entries.ConfigEntry) -> None:
        super().__init__()
        self._entry = config_entry

    def _current(self) -> dict:
        return {**self._entry.data, **self._entry.options}

    async def async_step_init(self, user_input=None):
        return self.async_show_menu(
            step_id="init",
            menu_options=["add_contract", "delete_contract", "settings"],
        )

    async def async_step_add_contract(self, user_input=None):
        current = self._current()
        if user_input is not None:
            contracts = list(current.get(CONF_CONTRACTS, []))
            contracts.append(dict(user_input))
            contracts.sort(key=lambda contract: contract["valid_from"])
            return self.async_create_entry(
                title="", data={**current, CONF_CONTRACTS: contracts}
            )
        return self.async_show_form(
            step_id="add_contract", data_schema=_contract_schema()
        )

    async def async_step_delete_contract(self, user_input=None):
        current = self._current()
        contracts = list(current.get(CONF_CONTRACTS, []))
        if user_input is not None:
            index = int(user_input["index"])
            if 0 <= index < len(contracts) and len(contracts) > 1:
                contracts.pop(index)
            return self.async_create_entry(
                title="", data={**current, CONF_CONTRACTS: contracts}
            )

        choices = {
            str(index): (
                f"{contract['valid_from']} - {contract['name']} "
                f"({contract['monthly_fixed_incl_vat']} kr/md)"
            )
            for index, contract in enumerate(contracts)
        }
        return self.async_show_form(
            step_id="delete_contract",
            data_schema=vol.Schema({vol.Required("index"): vol.In(choices)}),
        )

    async def async_step_settings(self, user_input=None):
        current = self._current()
        if user_input is not None:
            return self.async_create_entry(
                title="",
                data={
                    **current,
                    CONF_SOURCE_ENTITY: user_input[CONF_SOURCE_ENTITY],
                    CONF_PRICE_AREA: user_input[CONF_PRICE_AREA],
                    CONF_GRID_GLN: user_input[CONF_GRID_GLN],
                },
            )

        schema = vol.Schema(
            {
                vol.Required(
                    CONF_SOURCE_ENTITY,
                    default=current.get(CONF_SOURCE_ENTITY, DEFAULT_SOURCE_ENTITY),
                ): str,
                vol.Required(
                    CONF_PRICE_AREA,
                    default=current.get(CONF_PRICE_AREA, DEFAULT_PRICE_AREA),
                ): vol.In(["DK1", "DK2"]),
                vol.Required(
                    CONF_GRID_GLN,
                    default=current.get(CONF_GRID_GLN, DEFAULT_GRID_GLN),
                ): str,
            }
        )
        return self.async_show_form(step_id="settings", data_schema=schema)
