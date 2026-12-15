from io import BytesIO

from botocore.response import StreamingBody
from botocore.stub import Stubber

from ledger.config import Settings
from ledger.storage import Originals


def test_s3_bucket_initialization_and_round_trip():
    store = Originals(Settings(s3_bucket="ledger-test", aws_region="us-east-1"))
    expected = {"Bucket": "ledger-test", "Key": "originals/abc"}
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
        store.put("abc", b"receipt", "text/plain")
        assert store.get("abc") == b"receipt"
        stubber.assert_no_pending_responses()

    store.close()
