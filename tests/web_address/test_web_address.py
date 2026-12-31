"""The address of an API: its zone, its CloudFront distribution and its records."""

import re
from pathlib import Path

import pytest
from aws_cdk import App, Fn, Stack
from aws_cdk import aws_certificatemanager as acm
from aws_cdk import aws_route53 as route53
from aws_cdk import aws_cloudfront as cloudfront
from aws_cdk import aws_ssm as ssm
from aws_cdk.assertions import Template

from cdk_auto_platform.packages.web_address import CALLER_ADDRESS_HEADER, AddressZone, ApiAddress, api_behaviour

ADDRESS = "shop-dev.example.com"
CERT_ARN = "arn:aws:acm:us-east-1:111111111111:certificate/11111111-2222-3333-4444-555555555555"
API_DOMAIN = "abc123.execute-api.eu-west-1.amazonaws.com"


def build(stack, **overrides):
    args = {
        "api_domain": API_DOMAIN,
        "origin_secret": ssm.StringParameter.value_for_string_parameter(stack, "/acme/origin-verify"),
        "certificate": acm.Certificate.from_certificate_arn(stack, "Cert", CERT_ARN),
        "hosted_zone": route53.HostedZone.from_hosted_zone_attributes(
            stack, "Z", hosted_zone_id="Z1", zone_name=ADDRESS
        ),
        "domain_names": [ADDRESS],
    }
    args.update(overrides)
    return ApiAddress(stack, "Address", **args)


def _config(stack):
    (resource,) = Template.from_stack(stack).find_resources("AWS::CloudFront::Distribution").values()
    return resource["Properties"]["DistributionConfig"]


def test_the_api_is_never_cached_and_takes_every_method_over_https_only(stack):
    build(stack)
    behaviour = _config(stack)["DefaultCacheBehavior"]
    assert behaviour["ViewerProtocolPolicy"] == "https-only"
    assert set(behaviour["AllowedMethods"]) == {"GET", "HEAD", "OPTIONS", "PUT", "PATCH", "POST", "DELETE"}
    assert behaviour["CachePolicyId"] == "4135ea2d-6df8-44a3-9df3-4b5a84be39ad"  # CachingDisabled
    assert behaviour["OriginRequestPolicyId"] == "b689b0a8-53d0-40ab-baf2-68738e2966ac"  # AllViewerExceptHostHeader


def test_the_origin_is_the_api_with_the_secret_as_a_reference(stack):
    build(stack)
    (origin,) = _config(stack)["Origins"]
    assert origin["DomainName"] == API_DOMAIN and origin["CustomOriginConfig"]["OriginProtocolPolicy"] == "https-only"
    (header,) = origin["OriginCustomHeaders"]
    assert header["HeaderName"] == "x-origin-verify" and "Ref" in header["HeaderValue"]


def test_the_api_receives_the_address_of_the_caller_whatever_the_caller_writes(stack):
    build(stack)
    ((name, function),) = Template.from_stack(stack).find_resources("AWS::CloudFront::Function").items()
    assert (
        f"headers['{CALLER_ADDRESS_HEADER}'] = {{ value: event.viewer.ip }};" in function["Properties"]["FunctionCode"]
    )
    (association,) = _config(stack)["DefaultCacheBehavior"]["FunctionAssociations"]
    assert association == {"EventType": "viewer-request", "FunctionARN": {"Fn::GetAtt": [name, "FunctionARN"]}}


def test_two_apis_of_one_scope_share_the_function_that_names_the_caller(stack):
    secret = Fn.ref("Secret")
    first, second = (
        api_behaviour(stack, api_domain=f"{name}.example.com", origin_secret=secret) for name in ("a", "b")
    )
    assert first.function_associations[0].function.node.path == second.function_associations[0].function.node.path
    assert first.origin is not second.origin


def test_the_minimum_tls_is_1_2_unless_the_consumer_raises_it():
    chosen = {
        "TLSv1.2_2021": {},
        "TLSv1.3_2025": {"minimum_protocol_version": cloudfront.SecurityPolicyProtocol.TLS_V1_3_2025},
    }
    for expected, overrides in chosen.items():
        stack = Stack(App(), "S")
        build(stack, **overrides)
        assert _config(stack)["ViewerCertificate"]["MinimumProtocolVersion"] == expected


def test_the_address_has_its_certificate_and_both_records(stack):
    build(stack)
    config = _config(stack)
    assert config["Aliases"] == [ADDRESS]
    assert config["ViewerCertificate"]["AcmCertificateArn"] == CERT_ARN
    records = Template.from_stack(stack).find_resources("AWS::Route53::RecordSet").values()
    assert {(r["Properties"]["Type"], r["Properties"]["Name"]) for r in records} == {
        ("A", f"{ADDRESS}."),
        ("AAAA", f"{ADDRESS}."),
    }


@pytest.mark.parametrize(
    "overrides, message",
    [
        ({"certificate": None}, "certificate"),
        ({"hosted_zone": None}, "hosted_zone"),
        ({"domain_names": []}, "domain_names"),
        ({"domain_names": ["other.example.com"]}, "not inside the hosted zone"),
        ({"api_domain": ""}, "api_domain"),
        ({"origin_secret": ""}, "origin_secret"),
        ({"origin_secret": "a-literal"}, "never a literal"),
    ],
)
def test_what_is_missing_or_unsafe_is_refused_by_name(stack, overrides, message):
    with pytest.raises(ValueError, match=message):
        build(stack, **overrides)
    assert stack.node.try_find_child("Address") is None


def test_a_refused_secret_is_not_repeated_in_the_error(stack):
    with pytest.raises(ValueError) as err:
        api_behaviour(stack, api_domain=API_DOMAIN, origin_secret="hunter2hunter2")
    assert "hunter2" not in str(err.value)


def test_the_zone_is_retained_and_gives_the_name_servers_to_delegate(stack):
    zone = AddressZone(stack, "Address", address=ADDRESS)
    template = Template.from_stack(stack)
    template.has_resource(
        "AWS::Route53::HostedZone", {"DeletionPolicy": "Retain", "Properties": {"Name": f"{ADDRESS}."}}
    )
    assert len(template.find_outputs("*")) == 2
    assert zone.zone.zone_name == ADDRESS


@pytest.mark.parametrize("address", ["", "*.example.com", "https://example.com"])
def test_an_address_that_is_not_a_host_name_is_refused(stack, address):
    with pytest.raises(ValueError):
        AddressZone(stack, "Address", address=address)


def test_each_environment_has_its_own_address_and_prod_the_plain_one(tenant):
    assert tenant.address == "demo-dev.example.com"
    assert tenant.uat().address == "demo-uat.example.com"
    assert tenant.prod().address == "demo.example.com"


def test_a_secret_may_be_any_reference_resolved_at_deploy(stack):
    assert api_behaviour(stack, api_domain=API_DOMAIN, origin_secret=Fn.ref("Secret")).origin is not None


def test_the_documented_example_synthesises_and_shares_nothing_by_export():
    doc = (Path(__file__).resolve().parents[2] / "docs" / "web-address.md").read_text(encoding="utf-8")
    scope = {}
    exec(compile(re.search(r"```python\n(.*?)```", doc, re.S).group(1), "web-address.md", "exec"), scope)
    for name in ("zone_stack", "certificate_stack", "address_stack"):
        outputs = Template.from_stack(scope[name]).to_json().get("Outputs", {})
        assert not [o for o in outputs.values() if "Export" in o]
