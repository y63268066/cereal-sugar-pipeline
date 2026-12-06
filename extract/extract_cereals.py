"""
Pull US breakfast cereals from the Open Food Facts search API and save each
page of results as a JSON file in data/raw/.

Open Food Facts asks for a custom User-Agent and allows 10 search requests per
minute, so the script sleeps between calls and backs off when a call fails.

Usage:
    python extract/extract_cereals.py               # 5 pages x 100 products
    python extract/extract_cereals.py --pages 3
"""

import argparse
import json
import logging
import os
import shutil
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import requests
from dotenv import load_dotenv

load_dotenv()

BASE_URL = "https://world.openfoodfacts.org/api/v2/search"
PROJECT_ROOT = Path(__file__).resolve().parents[1]
RAW_DIR = PROJECT_ROOT / "data" / "raw"

# Only the fields the dbt models use. Asking for fewer fields keeps the
# responses small and the requests fast.
FIELDS = [
    "code",
    "product_name",
    "brands",
    "nutriscore_grade",
    "nova_group",
    "nutriments",
    "countries_tags",
    "last_modified_t",
]

PAGE_SIZE = 100
SECONDS_BETWEEN_CALLS = 7  # 10 searches/min limit -> stay under it
MAX_RETRIES = 6

log = logging.getLogger("extract")


def build_session() -> requests.Session:
    contact = os.getenv("OFF_CONTACT_EMAIL", "student@example.com")
    session = requests.Session()
    session.headers["User-Agent"] = f"MLDS430-CerealSugarProject/1.0 ({contact})"
    return session


def fetch_page(session: requests.Session, page: int) -> dict:
    params = {
        "categories_tags_en": "breakfast-cereals",
        "countries_tags_en": "united-states",
        "fields": ",".join(FIELDS),
        "page_size": PAGE_SIZE,
        "page": page,
        "sort_by": "unique_scans_n",  # most scanned first = products people actually buy
    }

    for attempt in range(1, MAX_RETRIES + 1):
        try:
            resp = session.get(BASE_URL, params=params, timeout=30)
            if resp.status_code == 429 or resp.status_code >= 500:
                raise requests.HTTPError(f"HTTP {resp.status_code}", response=resp)
            resp.raise_for_status()
            return resp.json()
        except (requests.RequestException, ValueError) as err:
            if attempt == MAX_RETRIES:
                raise
            
            wait = min(SECONDS_BETWEEN_CALLS * 2 ** attempt, 120)
            log.warning("page %s attempt %s failed (%s), retrying in %ss", page, attempt, err, wait)
            time.sleep(wait)

    raise RuntimeError("unreachable")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--pages", type=int, default=int(os.getenv("OFF_PAGES", 5)))
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    # Start from an empty folder so an old run never mixes with a new one.
    if RAW_DIR.exists():
        shutil.rmtree(RAW_DIR)
    RAW_DIR.mkdir(parents=True)

    session = build_session()
    extracted_at = datetime.now(timezone.utc).isoformat()
    total = 0

    for page in range(1, args.pages + 1):
        data = fetch_page(session, page)
        products = data.get("products", [])
        if not products:
            log.info("page %s came back empty, stopping", page)
            break

        out = RAW_DIR / f"page_{page:03d}.json"
        out.write_text(json.dumps({"page": page, "extracted_at": extracted_at, **data}))
        total += len(products)
        log.info("page %s: %s products -> %s", page, len(products), out.name)

        if page < args.pages:
            time.sleep(SECONDS_BETWEEN_CALLS)

    manifest = {"extracted_at": extracted_at, "pages": page, "products": total}
    (RAW_DIR / "_manifest.json").write_text(json.dumps(manifest, indent=2))
    log.info("done: %s products in %s pages", total, page)

    return 0 if total > 0 else 1


if __name__ == "__main__":
    sys.exit(main())
