# Marinade Validators Metrics Exporter

This Python script fetches and processes data about Solana validators from Marinade Finance APIs and prints **InfluxDB line protocol** to `stdout`.

## What’s new
- Adds **SAM** fields from the scoring API:
  - `marinadeSamTargetSol`
  - `effectiveBid`
- Automatically detects the **current epoch** via Solana JSON-RPC and, if SAM data for that epoch isn’t available, **falls back to `epoch-1`** (a notice is printed to `stderr`).
- All paths/URLs/timeouts are centralized in a config block at the top of the file.
- `marinade_stake` is the **sum** of `marinade_stake` + `marinade_native_stake` (converted from lamports to SOL).

## Data sources
- Validators: `https://validators-api.marinade.finance/validators?epochs=1&limit=1000000`
- Bonds: `https://validator-bonds-api.marinade.finance/bonds`
- Blacklist: `https://raw.githubusercontent.com/marinade-finance/delegation-strategy-2/master/blacklist.csv`
- SAM scores (by epoch): `https://scoring.marinade.finance/api/v1/scores/sam?epoch=EPOCH`
- Current epoch: Solana RPC `getEpochInfo`

## Features
- Reads a **CSV filter** (identity → moniker) and exports only those validators.
- Merges validator/bond/SAM/blacklist data.
- Outputs a single line per validator in InfluxDB line protocol.

## Configuration
All settings are defined as constants at the top of the script:
```python
FILTER_FILENAME = '/home/graf/monitor/solana_validators_filter.csv'

VALIDATORS_URL = "https://validators-api.marinade.finance/validators?epochs=1&limit=1000000"
BONDS_URL = "https://validator-bonds-api.marinade.finance/bonds"
BLACKLIST_URL = "https://raw.githubusercontent.com/marinade-finance/delegation-strategy-2/master/blacklist.csv"

SCORING_API_BASE = "https://scoring.marinade.finance"    # SAM scores
SOLANA_RPC_URL    = "https://api.mainnet-beta.solana.com" # current epoch
REQUEST_TIMEOUT   = 10
LAMPORTS_PER_SOL  = 1_000_000_000
```

## Filter CSV format
Two columns: identity,moniker

6hv...UserPubkey,My Validator
F9a...AnotherId,Another Validator

## Installation
```bash
python3 --version   # 3.x
pip install requests
```
## Usage
Place your solana_validators_filter.csv at FILTER_FILENAME, then run:

```bash
./marinade_exporter.py
```

Output is printed to stdout. Example (truncated):

```influxdb
marinade_validator,identity=pubkey...,vote_account=voteacc...,dc_full_city=EU/Germany/Frankfurt,moniker=Validator marinade_stake=55.623,cpmpe=0.0,max_stake_wanted=0.0,updated_at="2025-08-10T12:34:56Z",epoch=675,funded_amount=0.0,effective_amount=0.0,remaining_witdraw_request_amount=0.0,remainining_settlement_claim_amount=0.0,marinadeSamTargetSol=10.5,effectiveBid=7.25,blacklist_code="NO"
```

If SAM scores for the current epoch are not available, the script tries epoch-1 and prints a notice to stderr:

`Info: SAM scores not available for epoch 676, fell back to epoch 675.`

## Ingesting to InfluxDB (example)
```bash
./marinade_exporter.py > out.lp
curl -i -XPOST "http://influxdb:8086/write?db=metrics" --data-binary @out.lp
```

## Field notes
 - Units
   - `marinade_stake`, bond amounts (`funded_amount`, `effective_amount`, etc.): SOL (script converts lamports → SOL).
   - `marinadeSamTargetSol`, `effectiveBid`: as returned by the SAM API (interpreted as SOL).
 - Blacklist
   - `blacklist_code` is `"NO"` if the vote account isn’t blacklisted; otherwise the blacklist code string.

## Troubleshooting
 - No SAM fields in output: If both current and previous epochs lack SAM scores, you’ll see a warning on stderr and both marinadeSamTargetSol and effectiveBid will be 0.0.
 - Network / API errors: The script exits with a non-zero status; check stderr for the failing URL.
 - Influx ingestion: Capture stdout for writes (stderr contains informational logs).
