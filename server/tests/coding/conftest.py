import tempfile
from collections.abc import Iterator
from pathlib import Path

import pytest


@pytest.fixture
def home_tmp() -> Iterator[Path]:
    # macOS puts pytest's default temporary directory under the protected /private tree.
    with tempfile.TemporaryDirectory(dir=Path.home(), prefix="enzo-test-") as directory:
        yield Path(directory).resolve()
