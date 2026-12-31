# SPDX-License-Identifier: GPL-3.0-only
"""Pinned file transport. No CLI, publication, credentials or retry."""
from contextlib import closing, contextmanager
import hashlib
from http import client
import re
import ssl
from urllib.parse import quote, urljoin, urlsplit

from . import frozen_plan
from .schema import require
from .transfer_shards import check_selection

LIMIT = 10_000_000
HOSTS = ("us.aws.cdn.hf.co", "us.gcp.cdn.hf.co",
         "huggingface.co", "cas-bridge.xethub.hf.co", "cdn-lfs.huggingface.co",
         "cdn-lfs.hf.co", "cdn-lfs-us-1.hf.co", "cdn-lfs-eu-1.hf.co")


class TransferError(ValueError):
    """Only static codes, validated request hosts and numeric status are public."""


def _target(frozen):
    plan = frozen.review()["plan"]
    require(plan["kind"] == "models" and plan["provider"] == "huggingface"
            and len(plan["files"]) == 1, "Expected one public model file")
    item = plan["files"][0]
    check_selection([item["path"]])
    require(0 < item["size_bytes"] == plan["total_bytes"] < LIMIT
            and re.fullmatch("[a-f0-9]{64}", item["sha256"] or ""),
            "Pilot requires a SHA-256 and fewer than ten million bytes")
    return _file_url(plan, item), item


def _file_url(plan, item):
    repo, commit = plan["repository"], plan["commit"]
    require(re.fullmatch(r"[A-Za-z0-9_-][A-Za-z0-9_.-]*/[A-Za-z0-9_-][A-Za-z0-9_.-]*", repo)
            and re.fullmatch("[a-f0-9]{40}", commit), "Invalid pinned repository")
    return f"https://huggingface.co/{repo}/resolve/{commit}/" + quote(item["path"], safe="/")


def transfer_id(frozen):
    _target(frozen)
    return hashlib.sha256(b"arm-live-hf-get-v1\0" + frozen.canonical).hexdigest()


def _validate_url(url):
    require(url.isascii() and len(url) <= 16384 and all(32 < ord(c) < 127 for c in url)
            and "#" not in url and "\\" not in url, "Invalid transfer URL")
    parts = urlsplit(url)
    require(parts.scheme == "https" and parts.netloc in HOSTS and parts.path.startswith("/")
            and not parts.path.startswith("//"), "Unapproved transfer origin")
    return parts.netloc, parts.path + ("?" + parts.query if parts.query else "")


def _redirect(url, location):
    require(location and location.isascii() and all(32 < ord(c) < 127 for c in location)
            and location.startswith(("https://", "/")) and not location.startswith("//")
            and "#" not in location and "\\" not in location, "Invalid transfer redirect")
    new = urljoin(url, location)
    _validate_url(new)
    return new


def _validate_body(response, size):
    headers = response.headers
    require(response.status == 200 and "Content-Range" not in headers
            and headers.get("Content-Encoding", "identity").lower() == "identity"
            and headers.get_content_type() not in ("text/html", "application/json"),
            "Expected complete binary response")
    length = headers.get("Content-Length")
    transfer = headers.get("Transfer-Encoding")
    if transfer is None:
        require(length == str(size) and not response.chunked, "Unexpected transfer length")
    else:
        require(length is None and transfer.lower() == "chunked" and response.chunked,
                "Invalid transfer framing")


class _Reader:
    def __init__(self, response, item):
        self.response = response
        self.left = item["size_bytes"]
        self.expected = item["sha256"]
        self.digest = hashlib.sha256()
        self.verified = False

    def read(self, n):
        require(type(n) is int and n > 0, "Bounded reads required")
        if self.verified:
            return b""
        limit = min(n, 8 * 1024 * 1024, self.left or 1)
        try:
            data = self.response.read(limit)
        except (OSError, client.HTTPException):
            raise TransferError("stage=read code=interrupted") from None
        require(type(data) is bytes and len(data) <= min(limit, self.left), "Excess data")
        if data:
            self.digest.update(data)
            self.left -= len(data)
        else:
            require(self.left == 0 and self.digest.hexdigest() == self.expected,
                    "Truncated transfer or SHA-256 mismatch")
            self.verified = True
        return data


@contextmanager
def open_pilot(*, approval=None, allow_download=False, **inputs):
    """Require a freshly rebuilt plan and explicit, transfer-specific consent."""
    require(allow_download is True and type(approval) is str and approval,
            "Explicit download approval required")
    frozen = frozen_plan.build(**inputs)
    require(approval == transfer_id(frozen), "Incorrect download approval")
    with _open_frozen(frozen) as reader:
        yield reader


def _open_frozen(frozen):
    """Internal transport for a plan already rebuilt and explicitly approved."""
    return _open_item(*_target(frozen))


@contextmanager
def _response(url, request_headers):
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    tls.load_default_certs()
    require(tls.check_hostname and tls.verify_mode == ssl.CERT_REQUIRED, "TLS required")
    seen = set()
    for hop in range(5):
        host, target = _validate_url(url)
        require(url not in seen, "Redirect loop")
        seen.add(url)
        with closing(client.HTTPSConnection(host, timeout=20, context=tls)) as conn:
            try:
                conn.request("GET", target, headers=request_headers)
                response = conn.getresponse()
            except (client.HTTPException, OSError, ValueError):
                raise TransferError(f"stage=request host={host} hop={hop} code=request_failed") from None
            with response:
                context = f"host={host} hop={hop} status={int(response.status)}"
                headers = response.headers
                if headers.defects or any(len(headers.get_all(k, [])) > 1 for k in
                        ("Location", "Content-Length", "Transfer-Encoding", "Content-Encoding",
                         "Content-Type")):
                    raise TransferError(f"stage=headers {context} code=invalid_headers")
                if response.status in (301, 302, 303, 307, 308):
                    if hop >= 4:
                        raise TransferError(f"stage=redirect {context} code=limit")
                    try:
                        url = _redirect(url, headers.get("Location"))
                    except ValueError:
                        raise TransferError(f"stage=redirect {context} code=target_rejected") from None
                    continue
                yield response, context
                return


@contextmanager
def _open_item(url, item):
    headers = {"Accept-Encoding": "identity", "Accept": "application/octet-stream"}
    with _response(url, headers) as (response, context):
        try:
            _validate_body(response, item["size_bytes"])
        except ValueError:
            raise TransferError(f"stage=headers {context} code=body_policy") from None
        reader = _Reader(response, item)
        yield reader
        require(reader.verified, "Read through verified EOF before accepting transfer")
