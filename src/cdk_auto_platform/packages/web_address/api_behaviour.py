from aws_cdk import Token
from aws_cdk import aws_cloudfront as cloudfront
from aws_cdk import aws_cloudfront_origins as origins

ORIGIN_VERIFY_HEADER = "x-origin-verify"


def api_behaviour(*, api_domain: str, origin_secret: str) -> cloudfront.BehaviorOptions:
    """How CloudFront answers for an API: never cached, HTTPS only, every method, and with the origin secret.

    The secret proves to the API that a request came through CloudFront. It must be a reference resolved at deploy, such
    as the value of an SSM parameter: a literal would be written in the template and in the repository.
    """
    if not api_domain:
        raise ValueError("api_domain is required: the execute-api host of the API, RestApiPackage.domain_name.")
    if not origin_secret or not Token.is_unresolved(origin_secret):
        raise ValueError("origin_secret must be a reference resolved at deploy (for example an SSM parameter value), never a literal.")
    return cloudfront.BehaviorOptions(
        origin=origins.HttpOrigin(
            api_domain,
            protocol_policy=cloudfront.OriginProtocolPolicy.HTTPS_ONLY,
            # CloudFront replaces a header of the same name sent by the caller.
            custom_headers={ORIGIN_VERIFY_HEADER: origin_secret},
        ),
        # Not a redirect: a client that starts in clear has already sent its credentials.
        viewer_protocol_policy=cloudfront.ViewerProtocolPolicy.HTTPS_ONLY,
        allowed_methods=cloudfront.AllowedMethods.ALLOW_ALL,
        cache_policy=cloudfront.CachePolicy.CACHING_DISABLED,
        # Authorization and the API key reach the API. The Host of the viewer does not: API Gateway refuses it.
        origin_request_policy=cloudfront.OriginRequestPolicy.ALL_VIEWER_EXCEPT_HOST_HEADER,
    )
