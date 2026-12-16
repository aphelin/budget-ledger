import importlib.util
import sys
from io import BytesIO
from pathlib import Path
from uuid import UUID

from botocore.response import StreamingBody
from botocore.stub import Stubber

from ledger.config import Settings
from ledger.storage import Originals

USER_ID = UUID("0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d")


def test_s3_bucket_initialization_and_round_trip():
    store = Originals(Settings(s3_bucket="ledger-test", aws_region="us-east-1"))
    expected = {"Bucket": "ledger-test", "Key": f"originals/{USER_ID}/abc"}
    with Stubber(store.client) as stubber:
        stubber.add_client_error("head_bucket", "404", expected_params={"Bucket": "ledger-test"})
        stubber.add_response("create_bucket", {}, {"Bucket": "ledger-test"})
        stubber.add_response(
            "put_object", {}, {**expected, "Body": b"receipt", "ContentType": "text/plain"}
        )
        stubber.add_response(
            "get_object", {"Body": StreamingBody(BytesIO(b"receipt"), 7)}, expected
        )
        store.ensure_bucket()
        store.put("abc", b"receipt", "text/plain", user_id=USER_ID)
        assert store.get("abc", user_id=USER_ID) == b"receipt"
        stubber.assert_no_pending_responses()

    store.close()


def test_originals_stored_before_keys_named_their_owner_are_still_found_and_deleted():
    store = Originals(Settings(s3_bucket="ledger-test", aws_region="us-east-1"))
    owned = {"Bucket": "ledger-test", "Key": f"originals/{USER_ID}/abc"}
    legacy = {"Bucket": "ledger-test", "Key": "originals/abc"}
    with Stubber(store.client) as stubber:
        stubber.add_client_error("get_object", "NoSuchKey", expected_params=owned)
        stubber.add_response("get_object", {"Body": StreamingBody(BytesIO(b"old"), 3)}, legacy)
        stubber.add_response("delete_object", {}, owned)
        stubber.add_response("delete_object", {}, legacy)
        assert store.get("abc", user_id=USER_ID) == b"old"
        store.delete("abc", user_id=USER_ID, delete_legacy=True)
        stubber.assert_no_pending_responses()

    store.close()


def test_the_demo_seed_stores_originals_under_their_owner(monkeypatch):
    path = Path(__file__).resolve().parents[3] / "scripts" / "seed_demo_data.py"
    spec = importlib.util.spec_from_file_location("seed_demo_data", path)
    seed = importlib.util.module_from_spec(spec)
    # Its dataclasses look their module up in sys.modules while the script loads.
    monkeypatch.setitem(sys.modules, spec.name, seed)
    spec.loader.exec_module(seed)
    s3 = seed.SeedS3("http://127.0.0.1:4566", "ledger-test", "us-east-1", "test", "test")
    expected = {
        "Bucket": "ledger-test",
        "Key": f"originals/{USER_ID}/abc",
        "Body": b"receipt",
        "ContentType": "text/plain",
    }
    with Stubber(s3.client) as stubber:
        stubber.add_response("put_object", {}, expected)
        s3.put("abc", b"receipt", "text/plain", user_id=USER_ID)
        stubber.assert_no_pending_responses()

    s3.close()
