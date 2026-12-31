from collections.abc import Sequence
from typing import Optional

from aws_cdk import aws_certificatemanager as acm
from aws_cdk import aws_cloudfront as cloudfront
from aws_cdk import aws_route53 as route53
from constructs import Construct

from cdk_auto_platform.packages.static_site.domains import (
    add_alias_records,
    normalise_domain_names,
    require_inside_zone,
)
from cdk_auto_platform.packages.web_address.api_behaviour import api_behaviour, require_origin


class ApiAddress(Construct):
    """The CloudFront distribution and the alias records of an API with no pages.

    An API whose pages have the same address goes in the distribution of the pages:
    ``StaticSite(api=api_behaviour(...))``.
    ``minimum_protocol_version`` is TLS 1.2 by default; pass ``TLS_V1_3_2025`` when every caller speaks TLS 1.3.
    """

    def __init__(
        self,
        scope: Construct,
        id: str,
        *,
        api_domain: str,
        origin_secret: str,
        certificate: Optional[acm.ICertificate] = None,
        hosted_zone: Optional[route53.IHostedZone] = None,
        domain_names: Sequence[str] = (),
        minimum_protocol_version: cloudfront.SecurityPolicyProtocol = cloudfront.SecurityPolicyProtocol.TLS_V1_2_2021,
    ) -> None:
        if certificate is None:
            raise ValueError("certificate is required: an API is never served without TLS on its own domain.")
        if hosted_zone is None:
            raise ValueError("hosted_zone is required: every domain name needs its alias record.")
        names = normalise_domain_names(domain_names)
        require_inside_zone(names, hosted_zone.zone_name)
        require_origin(api_domain, origin_secret)
        super().__init__(scope, id)
        self.domain_names = names
        self.distribution = cloudfront.Distribution(
            self,
            "Distribution",
            default_behavior=api_behaviour(self, api_domain=api_domain, origin_secret=origin_secret),
            certificate=certificate,
            domain_names=list(names),
            minimum_protocol_version=minimum_protocol_version,
            http_version=cloudfront.HttpVersion.HTTP2_AND_3,
        )
        add_alias_records(self, hosted_zone, names, self.distribution)
