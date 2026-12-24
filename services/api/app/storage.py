from contextlib import suppress
from typing import BinaryIO
from urllib.parse import quote

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

from app.config import settings


def _client(endpoint: str):
    return boto3.client(
        "s3",
        endpoint_url=endpoint,
        region_name=settings.s3_region,
        aws_access_key_id=settings.s3_access_key,
        aws_secret_access_key=settings.s3_secret_key,
        config=Config(
            signature_version="s3v4",
            s3={"addressing_style": "path"},
            connect_timeout=5,
            # Newer optional checksums aren't supported by every S3-compatible service.
            request_checksum_calculation="when_required",
            response_checksum_validation="when_required",
        ),
    )


_s3 = _client(settings.s3_endpoint_url)
# The host is part of a link's signature, so links are signed for the address browsers will use.
_public = _client(settings.s3_public_url)


def ensure_bucket() -> None:
    try:
        _s3.head_bucket(Bucket=settings.s3_bucket)
    except ClientError:
        with suppress(_s3.exceptions.BucketAlreadyOwnedByYou):  # another API server got there first
            _s3.create_bucket(Bucket=settings.s3_bucket)


def check() -> None:
    _s3.head_bucket(Bucket=settings.s3_bucket)


def put(key: str, file: BinaryIO, size: int, content_type: str) -> None:
    _s3.put_object(
        Bucket=settings.s3_bucket, Key=key, Body=file, ContentLength=size, ContentType=content_type
    )


def get(key: str):
    """A file's content, to be read once. It has read() and iter_chunks()."""
    return _s3.get_object(Bucket=settings.s3_bucket, Key=key)["Body"]


def delete(key: str) -> None:
    _s3.delete_object(Bucket=settings.s3_bucket, Key=key)


def download_link(key: str, filename: str) -> str:
    return _public.generate_presigned_url(
        "get_object",
        Params={
            "Bucket": settings.s3_bucket,
            "Key": key,
            "ResponseContentDisposition": f"attachment; filename*=UTF-8''{quote(filename, safe='')}",
        },
        ExpiresIn=settings.download_link_seconds,
    )
