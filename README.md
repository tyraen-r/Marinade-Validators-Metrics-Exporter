# Marinade Validators Metrics Exporter

This Python script fetches and processes data about Solana validators from the Marinade Finance APIs and outputs it in **InfluxDB line protocol** format.

## Features
- Reads a CSV filter file to select specific validators.
- Fetches validator details, bond data, and blacklist info from Marinade APIs.
- Calculates `marinade_stake` as the **sum** of:
  - `marinade_stake`
  - `marinade_native_stake`
- Outputs formatted lines ready for InfluxDB ingestion.

## Configuration
All paths and URLs are defined as constants at the top of the script:
```python
FILTER_FILENAME = '/path/to/solana_validators_filter.csv'
VALIDATORS_URL = "https://validators-api.marinade.finance/validators?epochs=1&limit=1000000"
BONDS_URL = "https://validator-bonds-api.marinade.finance/bonds"
BLACKLIST_URL = "https://raw.githubusercontent.com/marinade-finance/delegation-strategy-2/master/blacklist.csv"
```

## Usage
Ensure Python 3 and requests are installed:

```bash
pip install requests
```

Place your solana_validators_filter.csv in the configured location.

Run the script:

```bash
./marinade_exporter.py
```
The output will be printed to stdout in InfluxDB line protocol format.

Example Output
```sql
marinade_validator,identity=pubkey...,vote_account=voteacc...,dc_full_city=EU/Germany/Frankfurt,moniker=Validator marinade_stake=55.623,cpmpe=0.0,max_stake_wanted=0.0, ...
```
