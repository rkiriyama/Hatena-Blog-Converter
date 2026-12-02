"""Shared HTTP session used for every network request the application makes.

Why this module exists
----------------------
``requests`` normally verifies HTTPS certificates against its own bundled
list of certificate authorities (the ``certifi`` package), ignoring the
Windows certificate store. Antivirus products that scan HTTPS traffic
(Norton, Kaspersky, ...) and corporate proxies re-sign every website's
certificate with their own root certificate, which they install only into
the Windows store. On such machines ``requests`` fails with
``CERTIFICATE_VERIFY_FAILED`` even though browsers work fine.

``truststore`` makes Python verify certificates with the operating
system's store instead, so we behave exactly like the user's browser.
Certificate verification stays fully enabled.
"""

import ssl

import requests
import truststore
from requests.adapters import HTTPAdapter

# A generic identifier for our client. It deliberately contains no personal
# information about the user.
USER_AGENT = "HatenaBlogConverter/1.0 (+offline archiving tool)"

# Seconds to wait for the connection to be established / for data to arrive.
DEFAULT_TIMEOUT = (10, 30)


class _SystemTrustAdapter(HTTPAdapter):
    """An HTTPAdapter that verifies certificates with the Windows trust store."""

    def init_poolmanager(self, *args, **kwargs):
        kwargs["ssl_context"] = truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        super().init_poolmanager(*args, **kwargs)


def create_session() -> requests.Session:
    """Return a ``requests.Session`` configured for this application."""
    session = requests.Session()
    session.headers["User-Agent"] = USER_AGENT
    session.mount("https://", _SystemTrustAdapter())
    return session
