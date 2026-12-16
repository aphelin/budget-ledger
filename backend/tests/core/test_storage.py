from io import BytesIO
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
