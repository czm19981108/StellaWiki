"""Show recent M2 scan task state without printing credentials or source."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend" / "src"))

from stellawiki.task_status import main


if __name__ == "__main__":
    main()
