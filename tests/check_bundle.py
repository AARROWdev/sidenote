"""Fails (exit 1) when a built Sidenote folder holds anything that can reach the network: Qt's network, web, QML or Quick modules
(and the plugins that load them), OpenSSL's TLS, or Python's ssl and socket modules.

usage: python tests/check_bundle.py build/dist/Sidenote
"""
import re
import sys
from pathlib import Path

FORBIDDEN = re.compile(
    r"(qt6?network|qt6?web|qt6?qml|qt6?quick|qt6?pdf|qpdf|qt6?svg|qsvg|qt6?multimedia|qt6?opengl|qt6?sql|libssl|_ssl\.|_socket|_asyncio"
    r"|[\\/]tls[\\/]|networkinformation|[\\/]ssl\.pyc|[\\/]http[\\/]|[\\/]urllib[\\/]|[\\/]xmlrpc[\\/])",
    re.I,
)


def offenders(folder):
    root = Path(folder)
    return sorted(str(p.relative_to(root)) for p in root.rglob("*") if p.is_file() and FORBIDDEN.search(str(p.relative_to(root))))


def main(argv):
    if len(argv) != 2 or not Path(argv[1]).is_dir():
        print(__doc__)
        return 2
    bad = offenders(argv[1])
    for b in bad:
        print("FORBIDDEN", b)
    print("clean" if not bad else f"{len(bad)} forbidden file(s)")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
