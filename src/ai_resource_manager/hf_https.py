# SPDX-License-Identifier: GPL-3.0-only
"""Public model metadata transport. Only invoked for an explicit live request."""
from contextlib import closing, contextmanager
from http import client
import re
import ssl
from types import SimpleNamespace

from .hf_request import exchange, model_url
from .schema import require

HOST = "huggingface.co"
PILOT = "openai-community/gpt2"



def _adapt(response, url):
    result = SimpleNamespace(status=response.status, url=url, read=response.read)
    if response.status != 200:
        return result
    headers = response.headers
    require(not headers.defects, "Invalid metadata headers")
    for name in ("Content-Type", "Content-Encoding", "Content-Length", "Transfer-Encoding"):
        require(len(headers.get_all(name, [])) <= 1, "Duplicate metadata header")
    size = headers.get("Content-Length")
    transfer = headers.get("Transfer-Encoding")
    require(transfer is None or (transfer.lower() == "chunked" and response.chunked
                                and size is None), "Invalid metadata transfer")
    require(size is None or re.fullmatch("[0-9]{1,19}", size), "Invalid metadata length")
    result.length = int(size) if size is not None else None
    result.media_type = headers.get_content_type()
    result.encoding = headers.get("Content-Encoding", "identity").lower()
    result.partial = any(key in headers for key in
                         ("Content-Range", "Link", "X-Next-Page", "X-Next-Cursor"))
    return result


def pilot_metadata(*, allow_metadata=False):
    """Return a private listing from one fixed public model, with explicit consent."""
    return public_metadata(PILOT, "main", allow_metadata=allow_metadata)


def public_metadata(repository, revision, *, allow_metadata=False, with_hashes=False):
    require(allow_metadata is True, "Explicit metadata consent required")
    origin = "https://" + HOST
    target = model_url(repository, revision).removeprefix(origin)
    require(target.startswith("/api/models/"), "Unexpected metadata path")

    @contextmanager
    def transport(method, url, *, headers, timeout, follow_redirects):
        require(method == "GET" and url == origin + target
                and headers == {"Accept": "application/json", "Accept-Encoding": "identity"}
                and timeout == 10 and follow_redirects is False, "Unexpected metadata request")
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.load_default_certs()
        require(context.check_hostname and context.verify_mode == ssl.CERT_REQUIRED,
                "TLS verification required")
        try:
            with closing(client.HTTPSConnection(HOST, timeout=timeout, context=context)) as conn:
                conn.request("GET", target, headers=headers)
                with conn.getresponse() as response:
                    yield _adapt(response, url)
        except client.HTTPException:
            raise ValueError("Invalid metadata transport response") from None

    return exchange(repository, revision, allow_metadata=allow_metadata, transport=transport, with_hashes=with_hashes)
