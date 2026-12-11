import argparse
import os
import sys
from pathlib import Path

import psycopg

from backend.data_loaders.database import install_pack
from backend.data_loaders.pack import PackError, read_pack


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate or install a versioned game data pack")
    parser.add_argument("directory", type=Path, help="directory containing manifest.json")
    parser.add_argument(
        "--apply", action="store_true", help="install using VELVET_INGEST_DATABASE_URL"
    )
    args = parser.parse_args()

    try:
        pack = read_pack(args.directory)
        status = "validated"
        if args.apply:
            dsn = os.environ.get("VELVET_INGEST_DATABASE_URL")
            if not dsn:
                raise PackError("set VELVET_INGEST_DATABASE_URL to install a pack")
            with psycopg.connect(
                dsn, autocommit=True, connect_timeout=10, prepare_threshold=None
            ) as connection:
                status = install_pack(connection, pack)
    except (OSError, ValueError) as exc:
        print(f"Data pack rejected: {exc}", file=sys.stderr)
        return 1
    except psycopg.OperationalError:
        print(
            "Database operation failed. Check the server and ingestion credentials.",
            file=sys.stderr,
        )
        return 1
    except psycopg.Error as exc:
        detail = exc.diag.message_primary or "the database rejected the data pack"
        print(f"Database rejected the pack: {detail}", file=sys.stderr)
        return 1

    print(f"{pack.manifest.game_id} revision {pack.manifest.revision}: {status}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
