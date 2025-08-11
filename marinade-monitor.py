#!/usr/bin/env python3
import csv
import requests
import sys


# ================== CONFIG ==================
FILTER_FILENAME = '/home/graf/monitor/solana_validators_filter.csv'
VALIDATORS_URL = "https://validators-api.marinade.finance/validators?epochs=1&limit=1000000"
BONDS_URL = "https://validator-bonds-api.marinade.finance/bonds"
BLACKLIST_URL = "https://raw.githubusercontent.com/marinade-finance/delegation-strategy-2/master/blacklist.csv"
LAMPORTS_PER_SOL = 1_000_000_000
# ============================================


def escape_tag(value):
    """Escape special characters for InfluxDB tags."""
    if isinstance(value, str):
        return value.replace(" ", r"\ ").replace(",", r"\,").replace("=", r"\=")
    return value


def escape_field_string(value):
    """Escape string field values for InfluxDB fields."""
    if isinstance(value, str):
        return '"' + value.replace('"', r'\"') + '"'
    return value


def fetch_json(url):
    resp = requests.get(url)
    if resp.status_code != 200:
        print(f"Error fetching {url}", file=sys.stderr)
        sys.exit(1)
    return resp.json()


def fetch_csv(url_or_path, from_url=True):
    if from_url:
        resp = requests.get(url_or_path)
        if resp.status_code != 200:
            print(f"Error fetching {url_or_path}", file=sys.stderr)
            sys.exit(1)
        content = resp.text.splitlines()
    else:
        with open(url_or_path, 'r') as f:
            content = f.read().splitlines()
    return list(csv.reader(content))


def main():
    # 1. Read filter CSV
    validators_filter = {}
    try:
        for row in fetch_csv(FILTER_FILENAME, from_url=False):
            if len(row) >= 2:
                validators_filter[row[0].strip()] = row[1].strip()
    except Exception as e:
        print(f"Error reading file {FILTER_FILENAME}: {e}", file=sys.stderr)
        sys.exit(1)

    # 2. Fetch data
    validators_list = fetch_json(VALIDATORS_URL).get("validators", [])
    bonds_list = fetch_json(BONDS_URL).get("bonds", [])

    # Build bonds map
    bonds_map = {b.get("vote_account"): b for b in bonds_list if b.get("vote_account")}

    # 3. Blacklist
    blacklist_map = {}
    blacklist_rows = fetch_csv(BLACKLIST_URL)
    for row in blacklist_rows:
        if len(row) >= 2 and row[0].lower() != "vote_account":
            blacklist_map[row[0].strip()] = row[1].strip()

    # 4. Filter validators
    filtered_validators = [v for v in validators_list if v.get("identity") in validators_filter]

    influx_lines = []
    for v in filtered_validators:
        identity = v.get("identity", "")
        vote_account = v.get("vote_account", "")
        dc_full_city = v.get("dc_full_city", "")
        moniker = validators_filter.get(identity, "")

        # ✅ Суммируем marinade_stake + marinade_native_stake
        try:
            marinade_total = (
                int(v.get("marinade_stake", 0)) +
                int(v.get("marinade_native_stake", 0))
            ) / LAMPORTS_PER_SOL
        except ValueError:
            marinade_total = 0.0

        # Bond info
        bond = bonds_map.get(vote_account, {})
        cpmpe = float(bond.get("cpmpe", 0.0)) / LAMPORTS_PER_SOL
        max_stake_wanted = float(bond.get("max_stake_wanted", 0.0)) / LAMPORTS_PER_SOL
        updated_at = bond.get("updated_at", "")
        bond_epoch = bond.get("epoch", 0)

        funded_amount = float(bond.get("funded_amount", 0.0)) / LAMPORTS_PER_SOL
        effective_amount = float(bond.get("effective_amount", 0.0)) / LAMPORTS_PER_SOL
        remaining_witdraw_request_amount = float(bond.get("remaining_witdraw_request_amount", 0.0)) / LAMPORTS_PER_SOL
        remainining_settlement_claim_amount = float(bond.get("remainining_settlement_claim_amount", 0.0)) / LAMPORTS_PER_SOL

        # Blacklist
        blacklist_code = blacklist_map.get(vote_account, "")
        blacklist_field = "NO" if not blacklist_code else escape_field_string(blacklist_code)

        # Tags & fields
        tags = (
            f"identity={escape_tag(identity)},"
            f"vote_account={escape_tag(vote_account)},"
            f"dc_full_city={escape_tag(dc_full_city)},"
            f"moniker={escape_tag(moniker)}"
        )

        fields = (
            f"marinade_stake={marinade_total},"  # Теперь тут сумма
            f"cpmpe={cpmpe},"
            f"max_stake_wanted={max_stake_wanted},"
            f"updated_at={escape_field_string(updated_at)},"
            f"epoch={int(bond_epoch)},"
            f"funded_amount={funded_amount},"
            f"effective_amount={effective_amount},"
            f"remaining_witdraw_request_amount={remaining_witdraw_request_amount},"
            f"remainining_settlement_claim_amount={remainining_settlement_claim_amount},"
            f"blacklist_code=\"{blacklist_field}\""
        )

        influx_lines.append(f"marinade_validator,{tags} {fields}")

    # Output
    print("\n".join(influx_lines))


if __name__ == '__main__':
    main()
