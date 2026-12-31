# SPDX-License-Identifier: GPL-3.0-only
"""Offline Linux checks. Run with python3 -I -B -S test_transfer_offline.py."""
import hashlib
import io
import os
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

def offline(event, args):
    if event.startswith("socket."):
        raise RuntimeError("Network disabled")

def blocked(action):
    try:
        action()
    except ValueError:
        return
    raise AssertionError("Expected operation to be refused")

def test(home):
    from ai_resource_manager import destination, transfer_records, hf_transfer
    from ai_resource_manager.desktop_transfer import Selection
    from ai_resource_manager.desktop_recovery import RecoveryJob
    assert destination.CHECKOUT == Path(__file__).resolve().parent
    payload = b"offline example"
    name = "sample.gguf"
    def selection(target):
        rules = dict(provider="huggingface", kind="models", repository="example/sample",
                     hashes={name: hashlib.sha256(payload).hexdigest()})
        return Selection((rules, "a"*40, {name: len(payload)}), [name], str(target), 0)
    target = home/"models/new"
    target.mkdir(parents=True)
    empty = home/"Downloads/ARM"
    empty.mkdir(parents=True)
    for app in [empty, home/"Downloads/deeper/ARM"]:
        app.mkdir(parents=True, exist_ok=True)
        with patch.object(destination, "CHECKOUT", app):
            selection(target).preview()
            for area in (home, app, app.parent, home/".arm-verification", home/".arm-desktop"):
                area.mkdir(mode=0o700,exist_ok=True)
                assert destination.preview(dict(known_declared_bytes=1, unknown_sizes=0),area)["status"]=="protected"
                child = area/"reserved"
                child.mkdir(exist_ok=True)
                if area not in (home,app.parent):
                    blocked(selection(child).preview)
    (home/"alias").symlink_to(target)
    blocked(selection(home/"alias").preview)
    job = selection(target)
    view = job.preview()
    def run(key):
        return job.execute(view, approval=key, cancel=None, notify=lambda event: None)
    with patch.object(hf_transfer,"_open_item", side_effect=lambda *args:io.BytesIO(payload)) as transport:
        blocked(lambda: run("bad"))
        marker = target/"existing"
        marker.write_bytes(b"keep")
        blocked(lambda: run(view["approval_fingerprint"]))
        assert marker.read_bytes()==b"keep" and not transport.called
        target.rename(home/"occupied")
        target.mkdir()
        blocked(lambda: run(view["approval_fingerprint"]))
        assert not transport.called
        view = job.preview()
        run(view["approval_fingerprint"])
        assert transport.call_count == 1
        assert transfer_records.inspect(target,verify=True)["status"]=="no_reference"
        blocked(job.preview)
        assert (target/"completed/payload"/name).read_bytes()==payload
        saved = home/"saved"
        saved.mkdir()
        job = selection(saved)
        view = job.preview()
        transfer_records.save(view)
        run(view["approval_fingerprint"])
        assert transfer_records.inspect(saved,verify=True)["contents_verified"]
    print("OFFLINE_TRANSFER_AND_RECORDS=PASS")
    from contextlib import contextmanager
    from email.message import Message
    source = home/"partial"
    source.mkdir()
    files = {"first.gguf": b"sample one", "second.gguf": b"sample two"}
    rules = dict(provider="huggingface", kind="models", repository="example/sample",
                 hashes={k:hashlib.sha256(v).hexdigest() for k,v in files.items()})
    job = Selection((rules, "b"*40, {k:len(v) for k,v in files.items()}),sorted(files),str(source),0)
    view = job.preview()
    transfer_records.save(view, job.listing_sizes)
    with patch.object(hf_transfer, "_open_item", side_effect=[io.BytesIO(files["first.gguf"]),io.BytesIO(b"sam")]):
        blocked(lambda: run(view["approval_fingerprint"]))
    fragment, = source.glob(".arm-*.partial/payload/second.gguf")
    assert fragment.read_bytes() == b"sam"
    with patch.object(destination, "CHECKOUT", empty):
        for guard in (home/".arm-desktop",home/".arm-verification",empty):
            blocked(RecoveryJob(str(source),str(guard/"reserved")).preview)
    new = home/"models/recovered"
    new.mkdir()
    job = RecoveryJob(str(source),str(new))
    view = job.preview()
    @contextmanager
    def suffix(url,headers):
        assert headers["Range"]=="bytes=3-9"
        response=io.BytesIO(files["second.gguf"][3:])
        response.status=206
        response.chunked=False
        response.headers=Message()
        response.headers["Content-Length"]="7"
        response.headers["Content-Range"]="bytes 3-9/10"
        response.headers["Content-Type"]="application/octet-stream"
        yield response, "offline"
    with patch.object(hf_transfer, "_response", suffix):
        blocked(lambda:run("bad"))
        assert run(view["approval_fingerprint"])["contents_verified"]
    assert fragment.read_bytes()==b"sam"
    assert all((new/"completed/payload"/k).read_bytes()==v for k,v in files.items())
    print("OFFLINE_RECOVERY=PASS")

if __name__=="__main__":
    if not __debug__:
        sys.exit("Run without optimization")
    sys.addaudithook(offline)
    sys.path.insert(0,str(Path(__file__).resolve().parent/"src"))
    with tempfile.TemporaryDirectory() as directory:
        os.environ["HOME"]=directory
        test(Path(directory))
