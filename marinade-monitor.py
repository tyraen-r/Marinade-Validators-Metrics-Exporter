#!/usr/bin/env python3
import csv
import requests
import sys


# ================== CONFIG ==================
FILTER_FILENAME = '/home/graf/monitor/solana_validators_filter.csv'

VALIDATORS_URL = "https://validators-api.marinade.finance/validators?epochs=1&limit=1000000"
BONDS_URL = "https://validator-bonds-api.marinade.finance/bonds"
BLACKLIST_URL = "https://raw.githubusercontent.com/marinade-finance/delegation-strategy-2/master/blacklist.csv"

# SAM scoring API (for SAM Target / effectiveBid)
SCORING_API_BASE = "https://scoring.marinade.finance"

# Public Solana RPC to get the current epoch
SOLANA_RPC_URL = "https://api.mainnet-beta.solana.com"

# HTTP request timeouts (seconds)
REQUEST_TIMEOUT = 10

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
    """GET JSON with hard failure on error (exits the program)."""
    try:
        resp = requests.get(url, timeout=REQUEST_TIMEOUT)
        resp.raise_for_status()
        return resp.json()
    except Exception as e:
        print(f"Error fetching {url}: {e}", file=sys.stderr)
        sys.exit(1)


def fetch_json_soft(url):
    """GET JSON with soft failure: returns (data, ok: bool) instead of exiting."""
    try:
        resp = requests.get(url, timeout=REQUEST_TIMEOUT)
        resp.raise_for_status()
        return resp.json(), True
    except Exception as e:
        print(f"Warn: failed to fetch {url}: {e}", file=sys.stderr)
        return None, False


def post_json(url, payload):
    """POST JSON with hard failure on error (exits the program)."""
    try:
        resp = requests.post(url, json=payload, timeout=REQUEST_TIMEOUT)
        resp.raise_for_status()
        return resp.json()
    except Exception as e:
        print(f"Error POST {url}: {e}", file=sys.stderr)
        sys.exit(1)


def fetch_csv(url_or_path, from_url=True):
    """Load CSV either from URL or local file path."""
    try:
        if from_url:
            resp = requests.get(url_or_path, timeout=REQUEST_TIMEOUT)
            resp.raise_for_status()
            content = resp.text.splitlines()
        else:
            with open(url_or_path, 'r') as f:
                content = f.read().splitlines()
        return list(csv.reader(content))
    except Exception as e:
        print(f"Error fetching CSV {url_or_path}: {e}", file=sys.stderr)
        sys.exit(1)


def get_current_epoch(rpc_url: str) -> int:
    """Get the current Solana epoch via JSON-RPC."""
    data = post_json(rpc_url, {"jsonrpc": "2.0", "id": 1, "method": "getEpochInfo"})
    try:
        return int(data["result"]["epoch"])
    except Exception:
        print(f"Unexpected getEpochInfo response: {data}", file=sys.stderr)
        sys.exit(1)


def _extract_sam_items(raw):
    """Normalize SAM API response to a list of items."""
    if isinstance(raw, list):
        return raw
    if isinstance(raw, dict):
        return (
            raw.get("scores")
            or raw.get("data")
            or raw.get("items")
            or raw.get("validators")
            or raw.get("result")
            or []
        )
    return []


def _build_sam_map(items):
    """Build a map: vote_account -> {marinadeSamTargetSol, effectiveBid} from response items."""
    def pick(obj, *names, default=None):
        for n in names:
            if n in obj:
                return obj[n]
        # soft key lookup by lowercase
        low_keys = {k.lower(): k for k in obj.keys()}
        for n in names:
            nn = n.lower()
            if nn in low_keys:
                return obj[low_keys[nn]]
        return default

    sam_map = {}
    for it in items:
        vote = pick(it, "voteAccount", "vote_account", "vote", "votePubkey", "vote_pubkey")
        if not vote:
            continue
        target_sol = pick(it, "marinadeSamTargetSol", "samTargetSol", "targetSol", "target", default=0.0)
        effective_bid = pick(it, "effectiveBid", "effective_bid", "bidEffective", "bid", default=0.0)
        try:
            target_sol = float(target_sol)
        except Exception:
            target_sol = 0.0
        try:
            effective_bid = float(effective_bid)
        except Exception:
            effective_bid = 0.0
        sam_map[str(vote)] = {
            "marinadeSamTargetSol": target_sol,
            "effectiveBid": effective_bid,
        }
    return sam_map


def load_sam_scores_map_with_fallback(epoch: int):
    """
    Try to load SAM scores for the current epoch.
    If no data is available, fall back to (epoch - 1).
    Returns (sam_map: dict, used_epoch: int).
    """
    url_now = f"{SCORING_API_BASE}/api/v1/scores/sam?epoch={epoch}"
    raw, ok = fetch_json_soft(url_now)
    items = _extract_sam_items(raw) if ok else []
    sam_map = _build_sam_map(items) if items else {}

    if sam_map:
        return sam_map, epoch

    # fallback: epoch-1
    prev_epoch = max(epoch - 1, 0)
    if prev_epoch != epoch:
        url_prev = f"{SCORING_API_BASE}/api/v1/scores/sam?epoch={prev_epoch}"
        raw2, ok2 = fetch_json_soft(url_prev)
        items2 = _extract_sam_items(raw2) if ok2 else []
        sam_map2 = _build_sam_map(items2) if items2 else {}
        if sam_map2:
            print(f"Info: SAM scores not available for epoch {epoch}, fell back to epoch {prev_epoch}.", file=sys.stderr)
            return sam_map2, prev_epoch

    # neither epoch returned data
    print(f"Warn: SAM scores unavailable for epochs {epoch} and {prev_epoch}. Proceeding without SAM fields.", file=sys.stderr)
    return {}, epoch


def main():
    # 1. Read filter CSV (identity -> moniker)
    validators_filter = {}
    try:
        for row in fetch_csv(FILTER_FILENAME, from_url=False):
            if len(row) >= 2:
                validators_filter[row[0].strip()] = row[1].strip()
    except Exception as e:
        print(f"Error reading file {FILTER_FILENAME}: {e}", file=sys.stderr)
        sys.exit(1)

    # 2. Fetch datasets
    validators_list = fetch_json(VALIDATORS_URL).get("validators", [])
    bonds_list = fetch_json(BONDS_URL).get("bonds", [])

    # 2.a Current epoch + SAM map (with fallback)
    current_epoch = get_current_epoch(SOLANA_RPC_URL)
    sam_map, sam_epoch_used = load_sam_scores_map_with_fallback(current_epoch)

    # Build bonds map for quick lookup
    bonds_map = {b.get("vote_account"): b for b in bonds_list if b.get("vote_account")}

    # 3. Blacklist map: vote_account -> code
    blacklist_map = {}
    blacklist_rows = fetch_csv(BLACKLIST_URL)
    for row in blacklist_rows:
        if len(row) >= 2 and row[0].lower() != "vote_account":
            blacklist_map[row[0].strip()] = row[1].strip()

    # 4. Keep only validators present in the filter CSV
    filtered_validators = [v for v in validators_list if v.get("identity") in validators_filter]

    influx_lines = []
    for v in filtered_validators:
        identity = v.get("identity", "")
        vote_account = v.get("vote_account", "")
        dc_full_city = v.get("dc_full_city", "")
        moniker = validators_filter.get(identity, "")

        # Sum marinade_stake + marinade_native_stake (lamports -> SOL)
        try:
            marinade_total = (
                int(v.get("marinade_stake", 0)) +
                int(v.get("marinade_native_stake", 0))
            ) / LAMPORTS_PER_SOL
        except Exception:
            marinade_total = 0.0

        # Bond info (lamports -> SOL where applicable)
        bond = bonds_map.get(vote_account, {})
        cpmpe = float(bond.get("cpmpe", 0.0)) / LAMPORTS_PER_SOL
        max_stake_wanted = float(bond.get("max_stake_wanted", 0.0)) / LAMPORTS_PER_SOL
        updated_at = bond.get("updated_at", "")
        bond_epoch = bond.get("epoch", 0)

        funded_amount = float(bond.get("funded_amount", 0.0)) / LAMPORTS_PER_SOL
        effective_amount = float(bond.get("effective_amount", 0.0)) / LAMPORTS_PER_SOL
        remaining_witdraw_request_amount = float(bond.get("remaining_witdraw_request_amount", 0.0)) / LAMPORTS_PER_SOL
        remainining_settlement_claim_amount = float(bond.get("remainining_settlement_claim_amount", 0.0)) / LAMPORTS_PER_SOL

        # SAM fields (may be zeros if no data even after fallback)
        sam = sam_map.get(vote_account, {})
        marinadeSamTargetSol = float(sam.get("marinadeSamTargetSol", 0.0))
        effectiveBid = float(sam.get("effectiveBid", 0.0))

        # Blacklist field (string value, or "NO" if not blacklisted)
        blacklist_code = blacklist_map.get(vote_account, "")
        blacklist_field = "NO" if not blacklist_code else blacklist_code

        # Tags & fields for InfluxDB line protocol
        tags = (
            f"identity={escape_tag(identity)},"
            f"vote_account={escape_tag(vote_account)},"
            f"dc_full_city={escape_tag(dc_full_city)},"
            f"moniker={escape_tag(moniker)}"
        )

        fields = (
            f"marinade_stake={marinade_total},"
            f"cpmpe={cpmpe},"
            f"max_stake_wanted={max_stake_wanted},"
            f"updated_at={escape_field_string(updated_at)},"
            f"epoch={int(bond_epoch)},"
            f"funded_amount={funded_amount},"
            f"effective_amount={effective_amount},"
            f"remaining_witdraw_request_amount={remaining_witdraw_request_amount},"
            f"remainining_settlement_claim_amount={remainining_settlement_claim_amount},"
            f"marinadeSamTargetSol={marinadeSamTargetSol},"
            f"effectiveBid={effectiveBid},"
            f"blacklist_code={escape_field_string(blacklist_field)}"
        )

        influx_lines.append(f"marinade_validator,{tags} {fields}")

    # Output as InfluxDB line protocol (one line per validator)
    print("\n".join(influx_lines))


if __name__ == '__main__':
    main()
