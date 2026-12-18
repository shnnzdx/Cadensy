"""Run pytest with non-loopback network connections and DNS blocked."""
import sys

from .pa05e21_graph import network_fence


def main():
    import pytest
    with network_fence() as blocked:
        code = pytest.main(sys.argv[1:])
    print(f"External connection attempts blocked: {len(blocked)}")
    return int(code) if code else int(bool(blocked))


if __name__ == "__main__":
    raise SystemExit(main())
