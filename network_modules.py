"""The one list of what could reach the network. Sidenote uses none of it: the tests refuse any import of it, the whole program is
run with it unimportable, the packed program is built without it and the packed program is asked whether any got loaded."""

# Python's own network and async libraries, and the common third-party ones (names as imported)
PYTHON = (
    "socket", "ssl", "http", "urllib", "urllib3", "requests", "ftplib", "smtplib", "poplib", "imaplib", "telnetlib", "xmlrpc",
    "webbrowser", "asyncio", "aiohttp", "websockets", "httpx", "selectors", "socketserver", "wsgiref", "email", "multiprocessing",  # (multiprocessing talks over sockets and pipes)
)
# Qt modules that talk to the network, show web pages or load code by address (names as PySide6 spells them)
QT = (
    "QtNetwork", "QtNetworkAuth", "QtWebEngineCore", "QtWebEngineWidgets", "QtWebChannel", "QtWebSockets", "QtHttpServer", "QtQml",
    "QtQuick", "QtWebView",
)
# What the packed program checks for in its own loaded modules (the few that nothing else may pull in)
LOADED_PROBE = ("socket", "ssl", "http", "urllib")


def pyinstaller_excludes():
    """Everything above, as PyInstaller module names (plus the C modules behind them)."""
    return list(PYTHON) + ["_socket", "_ssl"] + ["PySide6." + q for q in QT]
