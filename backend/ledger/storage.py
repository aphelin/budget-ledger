"""Store originals in S3 and read them back for review."""

import logging
from uuid import UUID

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from ledger.config import Settings

logger = logging.getLogger(__name__)
_NOT_FOUND_CODES = frozenset({"NoSuchKey", "404", "NotFound"})


class Originals:
    def __init__(self, settings: Settings):
        self.bucket = settings.s3_bucket
        self.region = settings.aws_region
        self.client = boto3.client(
            "s3",
            endpoint_url=str(settings.s3_endpoint_url).rstrip("/"),
            aws_access_key_id=settings.aws_access_key_id,
            aws_secret_access_key=settings.aws_secret_access_key,
            region_name=self.region,
            config=Config(
                connect_timeout=3,
                read_timeout=8,
                retries={"total_max_attempts": 2},
                s3={"addressing_style": "path"},
            ),
        )

    def ensure_bucket(self) -> None:
        try:
            self.client.head_bucket(Bucket=self.bucket)
        except ClientError as exc:
            if exc.response["Error"]["Code"] not in {"404", "NotFound", "NoSuchBucket"}:
                raise
            options = {}
            if self.region != "us-east-1":
                options["CreateBucketConfiguration"] = {"LocationConstraint": self.region}
            try:
                self.client.create_bucket(Bucket=self.bucket, **options)
            except ClientError as creation_error:
                if creation_error.response["Error"]["Code"] != "BucketAlreadyOwnedByYou":
                    raise

    @staticmethod
    def key_for(digest: str, user_id: UUID | str | None = None) -> str:
        if user_id is not None:
            return f"originals/{user_id}/{digest}"
        return f"originals/{digest}"

    @staticmethod
    def key(digest: str, user_id: UUID | str | None = None) -> str:
        return Originals.key_for(digest, user_id=user_id)

    def put(
        self,
        digest: str,
        contents: bytes,
        media_type: str,
        *,
        user_id: UUID | str | None = None,
    ) -> None:
        self.client.put_object(
            Bucket=self.bucket,
            Key=self.key_for(digest, user_id=user_id),
            Body=contents,
            ContentType=media_type,
        )

    def get(self, digest: str, *, user_id: UUID | str | None = None) -> bytes:
        try:
            response = self.client.get_object(
                Bucket=self.bucket, Key=self.key_for(digest, user_id=user_id)
            )
        except ClientError as exc:
            code = exc.response.get("Error", {}).get("Code")
            if user_id is None or code not in _NOT_FOUND_CODES:
                raise
            # Seamless fallback to legacy flat keys created before tenant prefixing.
            response = self.client.get_object(
                Bucket=self.bucket, Key=self.key_for(digest, user_id=None)
            )
        with response["Body"] as body:
            return body.read()

    def delete(
        self,
        digest: str,
        *,
        user_id: UUID | str | None = None,
        delete_legacy: bool = False,
    ) -> None:
        keys = [self.key_for(digest, user_id=user_id)]
        if delete_legacy and user_id is not None:
            keys.append(self.key_for(digest, user_id=None))
        for key in keys:
            try:
                self.client.delete_object(Bucket=self.bucket, Key=key)
            except (BotoCoreError, ClientError) as exc:
                logger.warning("Could not delete original %s from S3: %s", key, exc)

    def close(self) -> None:
        self.client.close()
