"""Import a YAML/CSV repository list and create M2 scan tasks."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend" / "src"))

from stellawiki.batch_import import main


if __name__ == "__main__":
    main()
