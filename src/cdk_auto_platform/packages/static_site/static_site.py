from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Optional

from aws_cdk import Duration, RemovalPolicy
from aws_cdk import aws_certificatemanager as acm
from aws_cdk import aws_cloudfront as cloudfront
from aws_cdk import aws_cloudfront_origins as origins
from aws_cdk import aws_route53 as route53
from aws_cdk import aws_s3 as s3
from constructs import Construct

from cdk_auto_platform.packages.static_site.domains import (
    add_alias_records,
    normalise_domain_names,
    require_inside_zone,
)

_SPA_ERROR_CODES = (403, 404)
_SPA_ERROR_CACHE = Duration.seconds(10)
# The paths of an API whose stage is called `api`: they reach it with no rewrite.
_API_PATHS = "api/*"
# An address with no extension is a page of the application. /.well-known/ passes: its files often have none.
_SPA_FALLBACK = """function handler(event) {
    var request = event.request;
    var uri = request.uri;
    if (uri.indexOf('/.well-known/') !== 0 && uri.lastIndexOf('.') <= uri.lastIndexOf('/')) {
        request.uri = %s;
    }
    return request;
}
"""


class StaticSite(Construct):
    """A private bucket served only through a CloudFront distribution, with alias records.

    Fail closed: the bucket blocks every kind of public access, refuses plain HTTP and is encrypted; the only
    reader is the distribution, through an origin access control scoped to its ARN. HTTP is redirected to HTTPS.
    A certificate, a hosted zone and at least one domain name are required: there is no default domain mode.
    Every name, id and account is a parameter. Publishing the built assets is the consumer's job.
    ``api`` (from ``api_behaviour``) serves the API of the pages under ``/api/`` of the same address, so no call needs
    CORS.
    """

    def __init__(
        self,
        scope: Construct,
        construct_id: str,
        *,
        certificate: Optional[acm.ICertificate] = None,
        hosted_zone: Optional[route53.IHostedZone] = None,
        domain_names: Optional[Sequence[str]] = None,
        spa: bool = False,
        default_root_object: str = "index.html",
        bucket_name: Optional[str] = None,
        removal_policy: RemovalPolicy = RemovalPolicy.RETAIN,
        cache_policy: Optional[cloudfront.ICachePolicy] = None,
        response_headers_policy: Optional[cloudfront.IResponseHeadersPolicy] = None,
        api: Optional[cloudfront.BehaviorOptions] = None,
    ) -> None:
        super().__init__(scope, construct_id)
        names = self._check(certificate, hosted_zone, domain_names, spa, default_root_object)
        self.domain_names = names
        self.bucket = self._bucket(bucket_name, removal_policy)
        self.distribution = self._distribution(
            certificate, names, spa, default_root_object, cache_policy, response_headers_policy, api
        )
        add_alias_records(self, hosted_zone, names, self.distribution)

    @staticmethod
    def _check(certificate, hosted_zone, domain_names, spa, default_root_object) -> tuple[str, ...]:
        if certificate is None:
            raise ValueError("certificate is required: a site is never served without TLS on its own domain.")
        if hosted_zone is None:
            raise ValueError("hosted_zone is required: every domain name needs its alias record.")
        if not isinstance(spa, bool):
            raise ValueError(f"spa must be True or False, got {spa!r}.")
        if not default_root_object or "/" in default_root_object:
            raise ValueError("default_root_object must be a file name with no slash.")
        names = normalise_domain_names(domain_names if domain_names is not None else [])
        require_inside_zone(names, hosted_zone.zone_name)
        return names

    def _bucket(self, bucket_name: Optional[str], removal_policy: RemovalPolicy) -> s3.Bucket:
        return s3.Bucket(
            self,
            "Bucket",
            bucket_name=bucket_name,
            block_public_access=s3.BlockPublicAccess.BLOCK_ALL,
            encryption=s3.BucketEncryption.S3_MANAGED,
            enforce_ssl=True,
            object_ownership=s3.ObjectOwnership.BUCKET_OWNER_ENFORCED,
            removal_policy=removal_policy,
        )

    def _distribution(
        self, certificate, names, spa, root_object, cache_policy, response_headers_policy, api
    ) -> cloudfront.Distribution:
        behaviour = cloudfront.BehaviorOptions(
            origin=origins.S3BucketOrigin.with_origin_access_control(self.bucket),
            viewer_protocol_policy=cloudfront.ViewerProtocolPolicy.REDIRECT_TO_HTTPS,
            cache_policy=cache_policy,
            response_headers_policy=response_headers_policy,
            # The error responses of a distribution also apply to the API: its 403 and 404 would become the page with
            # 200.
            function_associations=[self._spa_fallback(root_object)] if spa and api else None,
        )
        return cloudfront.Distribution(
            self,
            "Distribution",
            default_behavior=behaviour,
            additional_behaviors={_API_PATHS: api} if api else None,
            default_root_object=root_object,
            certificate=certificate,
            domain_names=list(names),
            minimum_protocol_version=cloudfront.SecurityPolicyProtocol.TLS_V1_2_2021,
            http_version=cloudfront.HttpVersion.HTTP2_AND_3,
            error_responses=self._spa_responses(root_object) if spa and not api else None,
        )

    def _spa_fallback(self, root_object: str) -> cloudfront.FunctionAssociation:
        function = cloudfront.Function(
            self,
            "SpaFallback",
            runtime=cloudfront.FunctionRuntime.JS_2_0,
            code=cloudfront.FunctionCode.from_inline(_SPA_FALLBACK % json.dumps("/" + root_object)),
        )
        return cloudfront.FunctionAssociation(function=function, event_type=cloudfront.FunctionEventType.VIEWER_REQUEST)

    @staticmethod
    def _spa_responses(root_object: str) -> list[cloudfront.ErrorResponse]:
        return [
            cloudfront.ErrorResponse(
                http_status=code,
                response_http_status=200,
                response_page_path="/" + root_object,
                ttl=_SPA_ERROR_CACHE,
            )
            for code in _SPA_ERROR_CODES
        ]
