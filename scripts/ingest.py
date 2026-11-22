"""Standalone ingestion script - run to populate Qdrant with regulatory data."""

import asyncio
import sys
from pathlib import Path

# Add project root to path
sys.path.insert(0, str(Path(__file__).parent.parent))

from backend.ingestion.pipeline import run_ingestion
from backend.utils.logger import setup_logging


async def main() -> None:
    """Run the ingestion pipeline."""
    setup_logging()
    force = "--force" in sys.argv
    if force:
        print("Force re-ingestion enabled - will overwrite existing data.")

    print("Starting LEXAURA document ingestion pipeline...")
    stats = await run_ingestion(force=force)

    print("\n=== Ingestion Results ===")
    for key, value in stats.items():
        print(f"  {key}: {value}")

    if stats.get("status") == "completed":
        print(f"\nIndexed {stats['chunks_indexed']} chunks from {stats['documents_processed']} documents")
    elif stats.get("status") == "skipped":
        print(f"\nSkipped - collection already has {stats['existing_points']} points. Use --force to re-ingest.")
    else:
        print("\nIngestion encountered errors. Check logs for details.")


if __name__ == "__main__":
    asyncio.run(main())
