DOMAIN = "elpris_dk"

CONF_SOURCE_ENTITY = "source_entity"
CONF_PRICE_AREA = "price_area"
CONF_GRID_GLN = "grid_gln"
CONF_CONTRACTS = "contracts"

DEFAULT_SOURCE_ENTITY = "sensor.eloverblik_energy_statistic"
DEFAULT_PRICE_AREA = "DK1"
DEFAULT_GRID_GLN = "5790001089030"
ENERGINET_GLN = "5790000432752"

VAT_RATE = 1.25

# Dansk elafgift i kr./kWh ekskl. moms (sorteret efter dato)
ELAFGIFT_EXCL_VAT = [
    ("2024-01-01", 0.761),
    ("2025-01-01", 0.720),
    ("2026-01-01", 0.008),
]
