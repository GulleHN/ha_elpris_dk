# Elpris DK (Historisk)

Home Assistant-integration, der beregner historiske elomkostninger på timebasis ud fra:

- forbrug i en Home Assistant-statistikentitet;
- spotpriser fra Energi Data Service;
- nettariffer og Energinettariffer fra Datahub Pricelist;
- dansk elafgift;
- evt. fastpris eller elselskabstillæg;
- abonnement og netselskabsrabat.

Resultatet skrives som den eksterne statistik `elpris_dk:total_cost` i enheden DKK.

## Installation

### HACS

1. Tilføj dette repository som en brugerdefineret HACS-integration.
2. Installer **Elpris DK (Historisk)**.
3. Genstart Home Assistant.
4. Gå til **Indstillinger → Enheder og tjenester → Tilføj integration**.
5. Vælg **Elpris DK (Historisk)**.

### Manuel installation

1. Kopier mappen `custom_components/elpris_dk` til `/config/custom_components/`.
2. Genstart Home Assistant.
3. Tilføj integrationen fra brugerfladen.

## Konfiguration

Standardværdierne passer til:

- kildeentitet: `sensor.eloverblik_energy_statistic`
- prisområde: `DK1`
- GLN for Konstant Net A/S: `5790001089030`
- variabel elpris

Ved et selskabsskift kan du i integrationens indstillinger vælge **Tilføj aftale** og angive gyldighedsdato samt nye satser. Integrationens historik genberegnes automatisk efter ændringer.

## Tjeneste

Integrationen tilbyder tjenesten:

```yaml
service: elpris_dk.recalculate
```

Den genberegner også automatisk hver sjette time.

## Data og licens

Priser og tariffer hentes fra Energi Data Service. Kontroller netværksdata og aftalesatser mod din faktiske målerafregning og elselskabskontrakt, før resultatet bruges til økonomisk beslutning.
