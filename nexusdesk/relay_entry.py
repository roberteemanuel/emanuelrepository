import runpy
import sys
from pathlib import Path


def main() -> None:
    root = Path(__file__).resolve().parent
    match = next(root.rglob("relay_server.py"), None)
    if match is None:
        raise FileNotFoundError("Arquivo relay_server.py não encontrado no projeto.")
    sys.path.insert(0, str(match.parent.parent))
    runpy.run_path(str(match), run_name="__main__")


if __name__ == "__main__":
    main()
