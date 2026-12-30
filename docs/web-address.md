# Web address

Every API and every page is reached through CloudFront, at an address of its own in each environment. For pages that is
`StaticSite` (`static-site.md`). `cdk_auto_platform.packages.web_address` adds the rest:

| Piece | What it does |
| --- | --- |
| `tenant.address` | `<product>-<environment>.<domain>`, and `<product>.<domain>` in production |
| `AddressZone` | The public hosted zone of that address, retained, with its name servers as an output |
| `ApiAddress` | CloudFront in front of an API with no pages, with its certificate and its A and AAAA records |
| `api_behaviour(scope, ...)` | The same behaviour for `StaticSite(api=...)`, when pages and API share the address |

## Example

```python
from aws_cdk import App, CfnOutput, Environment, Stack
from aws_cdk import aws_certificatemanager as acm
from aws_cdk import aws_route53 as route53
from aws_cdk import aws_ssm as ssm

from cdk_auto_platform.packages.web_address import AddressZone, ApiAddress

ADDRESS = "shop-dev.example.com"  # tenant.address
ZONE_ID = "Z0000000EXAMPLE"  # output of the zone stack
CERTIFICATE_ARN = "arn:aws:acm:us-east-1:111111111111:certificate/example"  # output of the certificate stack
app = App()
region = Environment(account="111111111111", region="eu-west-1")

zone_stack = Stack(app, "acme-shop-dev-zone", env=region)
AddressZone(zone_stack, "Address", address=ADDRESS)


def zone_of(stack):
    return route53.PublicHostedZone.from_public_hosted_zone_attributes(stack, "Zone", hosted_zone_id=ZONE_ID, zone_name=ADDRESS)


# CloudFront only takes a certificate of us-east-1, wherever the API is.
certificate_stack = Stack(app, "acme-shop-dev-certificate", env=Environment(account="111111111111", region="us-east-1"))
certificate = acm.Certificate(
    certificate_stack, "Certificate", domain_name=ADDRESS, validation=acm.CertificateValidation.from_dns(zone_of(certificate_stack))
)
CfnOutput(certificate_stack, "CertificateArn", value=certificate.certificate_arn)

# In the region of the API, where the two parameters are. The API stack writes the first with rest.domain_name.
address_stack = Stack(app, "acme-shop-dev-address", env=region)
ApiAddress(
    address_stack,
    "Address",
    api_domain=ssm.StringParameter.value_for_string_parameter(address_stack, "/acme/shop/dev/api-domain/rest"),
    origin_secret=ssm.StringParameter.value_for_string_parameter(address_stack, "/acme/shop/dev/origin-verify/header"),
    certificate=acm.Certificate.from_certificate_arn(address_stack, "Certificate", CERTIFICATE_ARN),
    hosted_zone=zone_of(address_stack),
    domain_names=[ADDRESS],
)
```

The example is run by `tests/web_address/test_web_address.py`.

## Order, once per environment

1. Deploy the zone stack and write its `ZoneId` in the configuration.
2. A person adds its `NameServers` as an NS record for the address in the parent zone, usually in the production account.
   Until then nothing under the address resolves and the certificate is not issued.
3. Deploy the certificate stack, which waits for that record, and write its `CertificateArn` in the configuration.
4. A person writes the origin secret in its parameter, outside CloudFormation.
5. Deploy the API stack and then the address stack.

To remove an address, delete the NS record of the parent zone **first**: a delegation that points at a deleted zone lets
somebody else claim the address. That is why the zone is retained. Creating it again gives other name servers, so the NS
record has to be written again.

## The origin check belongs to the API

The execute-api address stays public, because it is the origin of CloudFront. `api_behaviour` sends the header
`x-origin-verify` (`ORIGIN_VERIFY_HEADER`) with the secret, and replaces the one a caller sends. **The construct does not
refuse anything by itself**: the function (or its authorizer) has to compare the header, in constant time, and answer 403
without it. Until it does, a caller that knows the execute-api address skips CloudFront.

- Give the function the name of a parameter with the accepted values and `ssm:GetParameter` on that parameter alone.
- Accept two values, the current and the previous one, so the secret can be rotated without an outage.
- The header proves the path of a request and not who sends it: the authorization of the API stays as it is.
- The value reaches the template as a parameter reference, never as a literal (a literal is refused). Whoever can
  describe the stack or the distribution can read it, so it is not a credential of a caller.

## The address of the caller

Behind CloudFront the API sees the address of CloudFront: `$context.identity.sourceIp` and a WAF rule that counts by IP
would take every caller for the same one. A CloudFront function writes the real one in `x-caller-address`
(`CALLER_ADDRESS_HEADER`) and replaces the header a caller sends.

- In a WAF rate rule, use `aggregate_key_type="FORWARDED_IP"` with that header name and `fallback_behavior="MATCH"`.
- Not `x-forwarded-for`: its first address is the one the caller wrote, so each request could claim a new one.
- Trust it only after the origin check: on the execute-api address the caller writes the header itself. In a WAF, the
  rule that checks `x-origin-verify` goes first.

## Minimum TLS

`ApiAddress` accepts TLS 1.2 and later. When every caller speaks TLS 1.3, pass
`minimum_protocol_version=cloudfront.SecurityPolicyProtocol.TLS_V1_3_2025`.

## What it refuses

| Situation | Result |
| --- | --- |
| No certificate, hosted zone, domain name, API domain or origin secret | Raises and names the argument, before any resource |
| An origin secret written as a literal | Raises, without repeating the value |
| A domain name outside the hosted zone, a wildcard or a URL | Raises and names it |
| A certificate of another region | CDK raises: CloudFront needs `us-east-1` |

## Verification (the owner runs these)

Nothing here was run against an account when it was written. Replace the angle brackets.

```bash
dig +short NS <address>                                              # expect the four name servers of the output
curl -s -o /dev/null -w '%{http_code}\n' https://<address>/api/v1/<domain>/<feature>       # expect the answer of the API
curl -s -o /dev/null -w '%{http_code}\n' https://<api-domain>/api/v1/<domain>/<feature>    # expect 403 once the API checks the header
```
