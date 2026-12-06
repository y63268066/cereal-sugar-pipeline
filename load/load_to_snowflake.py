"""
Load the JSON pages from data/raw/ into CEREAL_DB.RAW.CEREAL_PRODUCTS.

Steps:
  1. Flatten every page into one newline-delimited JSON file (one product per line).
  2. PUT that file to the internal stage RAW.CEREAL_STAGE.
  3. In one transaction: delete the old rows, COPY the new file in, write a
     row to RAW.LOAD_LOG.

Because the delete and the copy commit together, rerunning the script never
creates duplicates and the table is never left half empty.

Usage:
    python load/load_to_snowflake.py
"""

import json
import logging
import sys
import uuid
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from snowflake_conn import get_connection  # noqa: E402

RAW_DIR = PROJECT_ROOT / "data" / "raw"
STAGED_FILE = PROJECT_ROOT / "data" / "staged" / "cereal_products.ndjson"

log = logging.getLogger("load")


def build_ndjson() -> tuple[int, str]:
    pages = sorted(RAW_DIR.glob("page_*.json"))
    if not pages:
        raise FileNotFoundError(f"No page files in {RAW_DIR}. Run extract/extract_cereals.py first.")

    manifest = json.loads((RAW_DIR / "_manifest.json").read_text())
    STAGED_FILE.parent.mkdir(parents=True, exist_ok=True)

    count = 0
    with STAGED_FILE.open("w") as out:
        for page_file in pages:
            for product in json.loads(page_file.read_text()).get("products", []):
                out.write(json.dumps(product) + "\n")
                count += 1

    log.info("wrote %s products to %s", count, STAGED_FILE.relative_to(PROJECT_ROOT))
    return count, manifest["extracted_at"]


def load(expected_rows: int, extracted_at: str) -> int:
    run_id = str(uuid.uuid4())
    conn = get_connection(schema="RAW")
    cur = conn.cursor()
    try:
        cur.execute("remove @cereal_stage")
        cur.execute(
            f"put 'file://{STAGED_FILE.as_posix()}' @cereal_stage auto_compress = true overwrite = true"
        )

        cur.execute("begin")
        cur.execute("delete from cereal_products")
        cur.execute(
            """
            copy into cereal_products (raw_json, source_file, extracted_at)
            from (
                select $1, metadata$filename, %s::timestamp_tz
                from @cereal_stage
            )
            file_format = (format_name = 'ndjson_format')
            force = true
            on_error = 'abort_statement'
            """,
            (extracted_at,),
        )
        cur.execute("select count(*) from cereal_products")
        loaded = cur.fetchone()[0]

        if loaded != expected_rows:
            raise RuntimeError(f"expected {expected_rows} rows but table has {loaded}")

        cur.execute(
            "insert into load_log (run_id, extracted_at, rows_loaded) values (%s, %s::timestamp_tz, %s)",
            (run_id, extracted_at, loaded),
        )
        cur.execute("commit")
        log.info("loaded %s rows into RAW.CEREAL_PRODUCTS (run %s)", loaded, run_id)
        return loaded
    except Exception:
        cur.execute("rollback")
        raise
    finally:
        cur.close()
        conn.close()


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("snowflake").setLevel(logging.WARNING)
    rows, extracted_at = build_ndjson()
    load(rows, extracted_at)
    return 0


if __name__ == "__main__":
    sys.exit(main())
