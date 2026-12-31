import pathlib
import re

import pytest
from aws_cdk import App, Environment, Names, Stack
from aws_cdk import aws_apigateway as apigw
from aws_cdk import aws_lambda as lambda_
from aws_cdk import aws_sns as sns
from aws_cdk.assertions import Match, Template

import cdk_auto_platform.packages.rest_api as rest_api_pkg
from cdk_auto_platform.models.auth import AuthSpec, Throttle
from cdk_auto_platform.packages.rest_api import ApiAlarms, RestApiPackage
from tests.models.auth.test_no_product_strings import find_product_strings
from tests.rest_api.conftest import ORIGIN, StubAuthorization, _protected

REPO = pathlib.Path(__file__).resolve().parents[2]


def build(stack, strategy, throttle, **kwargs):
    kwargs.setdefault("stage_name", "prod")
    kwargs.setdefault("stage_throttle", throttle)
    kwargs.setdefault("authorization", strategy)
    kwargs.setdefault("allow_origin", ORIGIN)
    return RestApiPackage(stack, "Rest", **kwargs)


def methods(stack):
    return Template.from_stack(stack).find_resources("AWS::ApiGateway::Method")


def synth_error(stack):
    with pytest.raises(Exception) as err:
        Template.from_stack(stack)
    return str(err.value)


# Requirement: Authorization is required
def test_no_strategy_raises_and_says_the_api_is_refused(stack, throttle):
    with pytest.raises(ValueError, match="no authorization"):
        RestApiPackage(
            stack, "Rest", stage_name="prod", stage_throttle=throttle, authorization=None, allow_origin=ORIGIN
        )


def test_an_object_that_is_not_a_strategy_is_refused(stack, throttle):
    with pytest.raises(ValueError, match="RouteAuthorization"):
        build(stack, object(), throttle)


def test_every_protected_method_carries_the_strategy_authorization(stack, strategy, throttle, fn):
    pkg = build(stack, strategy, throttle)
    pkg.enrol_feature("orders", domain="shop", commands=fn, queries=fn)
    found = methods(stack)
    assert len(found) == 10
    for method in found.values():
        assert method["Properties"]["AuthorizationType"] == "AWS_IAM"
    assert strategy.seen == ["people"] * 10


# Requirement: The URL is /v1/<domain>/<feature> and the method picks the function
def _routes(stack):
    """{(method, path): logical id of the function that answers}, read from the template."""
    resources = Template.from_stack(stack).to_json()["Resources"]

    def path(ref):
        if "Fn::GetAtt" in ref:
            return ""
        props = resources[ref["Ref"]]["Properties"]
        return f"{path(props['ParentId'])}/{props['PathPart']}"

    def answers(props):
        return next(
            part["Fn::GetAtt"][0] for part in props["Integration"]["Uri"]["Fn::Join"][1] if "Fn::GetAtt" in part
        )

    found = [r["Properties"] for r in resources.values() if r["Type"] == "AWS::ApiGateway::Method"]
    return {(p["HttpMethod"], path(p["ResourceId"])): answers(p) for p in found}


def test_the_method_picks_the_function_and_the_url_never_names_it(stack, strategy, throttle):
    build(stack, strategy, throttle).enrol_feature(
        "orders", domain="shop", commands=_function_in(stack, "Writes"), queries=_function_in(stack, "Reads")
    )
    sides = {"GET": "Reads", "POST": "Writes", "PUT": "Writes", "PATCH": "Writes", "DELETE": "Writes"}
    expected = {
        (verb, path): side for path in ("/v1/shop/orders", "/v1/shop/orders/{proxy+}") for verb, side in sides.items()
    }
    assert {route: fn.rstrip("0123456789ABCDEF") for route, fn in _routes(stack).items()} == expected


def test_two_domains_may_have_a_feature_of_the_same_name(stack, strategy, throttle, fn):
    api = build(stack, StubAuthorization(AuthSpec(groups=(_protected("all", "ANY /v1/*"),))), throttle)
    api.enrol_feature("orders", domain="shop", queries=fn)
    api.enrol_feature("orders", domain="wholesale", queries=fn)
    assert ("GET", "/v1/shop/orders") in _routes(stack) and ("GET", "/v1/wholesale/orders") in _routes(stack)


# Requirement: CloudFront is the only edge
def test_the_endpoint_is_regional_and_its_host_is_the_origin(stack, strategy, throttle, fn):
    api = build(stack, strategy, throttle)
    api.enrol_feature("orders", domain="shop", queries=fn)
    Template.from_stack(stack).has_resource_properties(
        "AWS::ApiGateway::RestApi", {"EndpointConfiguration": {"Types": ["REGIONAL"]}}
    )
    host = stack.resolve(api.domain_name)["Fn::Join"][1]
    assert host[0]["Ref"].startswith("RestApi") and host[1] == ".execute-api.eu-west-1."


# Requirement: Throttles are required
@pytest.mark.parametrize("missing", ["stage_throttle", "stage_name", "allow_origin"])
def test_a_missing_required_argument_raises_and_names_it(stack, strategy, throttle, missing):
    args = {"stage_name": "prod", "stage_throttle": throttle, "authorization": strategy, "allow_origin": ORIGIN}
    args[missing] = None
    with pytest.raises(ValueError, match=missing):
        RestApiPackage(stack, "Rest", **args)


def test_a_throttle_that_is_not_a_throttle_is_refused(stack, strategy, throttle):
    with pytest.raises(ValueError, match="stage_throttle"):
        build(stack, strategy, throttle, stage_throttle={"rate": 1})


def test_stage_throttle_and_route_override_reach_the_template(stack, strategy, throttle, fn):
    override = Throttle(rate_limit=5, burst_limit=10)
    pkg = build(stack, strategy, throttle, route_throttles={"POST /v1/shop/orders/{proxy+}": override})
    pkg.enrol_feature("orders", domain="shop", commands=fn)
    t = Template.from_stack(stack)
    settings = next(iter(t.find_resources("AWS::ApiGateway::Stage").values()))["Properties"]["MethodSettings"]
    by_path = {s["ResourcePath"]: s for s in settings}
    assert by_path["/*"]["ThrottlingRateLimit"] == 100 and by_path["/*"]["ThrottlingBurstLimit"] == 200
    route = by_path["/~1v1~1shop~1orders~1{proxy+}"]
    assert (route["ThrottlingRateLimit"], route["ThrottlingBurstLimit"], route["HttpMethod"]) == (5, 10, "POST")


def test_an_override_for_a_route_that_does_not_exist_fails_synth(stack, strategy, throttle, fn):
    pkg = build(stack, strategy, throttle, route_throttles={"POST /v1/shop/ghost/{proxy+}": Throttle(1, 1)})
    pkg.enrol_feature("orders", domain="shop", commands=fn)
    assert "POST /v1/shop/ghost/{proxy+}" in synth_error(stack)


# Requirement: Unprotected methods fail synth
def test_a_forgotten_method_fails_synth_and_is_named(stack, strategy, throttle, fn):
    pkg = build(stack, strategy, throttle)
    pkg.enrol_feature("orders", domain="shop", commands=fn)
    pkg.api.root.add_resource("forgotten").add_method("GET", apigw.LambdaIntegration(fn))
    message = synth_error(stack)
    assert "GET /forgotten" in message and "public" in message


def test_the_same_method_passes_when_declared_public(stack, strategy, throttle, fn):
    pkg = build(stack, strategy, throttle, public_routes=["GET /legacy"])
    pkg.enrol_feature("orders", domain="shop", commands=fn)
    pkg.api.root.add_resource("legacy").add_method("GET", apigw.LambdaIntegration(fn))
    assert len(methods(stack)) == 9


def test_a_preflight_mock_is_allowed(stack, strategy, throttle, fn):
    pkg = build(stack, strategy, throttle)
    pkg.enrol_feature("orders", domain="shop", commands=fn)
    pkg.api.root.resource_for_path("/v1/shop/orders").add_cors_preflight(allow_origins=[ORIGIN])
    assert len(methods(stack)) == 9


def test_an_open_options_with_a_function_fails_synth(stack, strategy, throttle, fn):
    pkg = build(stack, strategy, throttle)
    pkg.enrol_feature("orders", domain="shop", commands=fn)
    pkg.api.root.add_resource("sneaky").add_method("OPTIONS", apigw.LambdaIntegration(fn))
    assert "OPTIONS /sneaky" in synth_error(stack)


# Requirement: Unlisted features are protected
def test_a_feature_absent_from_the_lists_is_behind_the_authorization(stack, strategy, throttle, fn):
    pkg = build(stack, strategy, throttle)
    pkg.enrol_feature("billing", domain="shop", commands=fn, queries=fn)
    for method in methods(stack).values():
        assert method["Properties"]["AuthorizationType"] == "AWS_IAM"


def test_a_listed_feature_is_open_on_that_side_only(stack, strategy, throttle, fn):
    pkg = build(stack, strategy, throttle, public_queries=["shop/catalog"])
    pkg.enrol_feature("catalog", domain="shop", commands=fn, queries=fn)
    kinds = {m["Properties"]["HttpMethod"]: m["Properties"]["AuthorizationType"] for m in methods(stack).values()}
    assert kinds == {"GET": "NONE", "POST": "AWS_IAM", "PUT": "AWS_IAM", "PATCH": "AWS_IAM", "DELETE": "AWS_IAM"}


@pytest.mark.parametrize(
    "feature, public, match",
    [
        ("payments", {}, "POST /v1/shop/payments "),  # no group covers the route (A2)
        ("orders", {"public_commands": ["shop/orders"]}, "orders"),  # listed public but the spec protects it
    ],
)
def test_a_feature_the_spec_cannot_place_raises_and_names_it(stack, strategy, throttle, fn, feature, public, match):
    pkg = build(stack, strategy, throttle, **public)
    with pytest.raises(ValueError, match=match):
        pkg.enrol_feature(feature, domain="shop", commands=fn)


def test_a_feature_enrolled_twice_or_with_no_function_raises(stack, strategy, throttle, fn):
    pkg = build(stack, strategy, throttle)
    pkg.enrol_feature("orders", domain="shop", commands=fn)
    with pytest.raises(ValueError, match="already enrolled"):
        pkg.enrol_feature("orders", domain="shop", queries=fn)
    with pytest.raises(ValueError, match="at least one"):
        pkg.enrol_feature("billing", domain="shop")


def test_an_unsafe_domain_name_raises_and_a_missing_one_is_named(stack, strategy, throttle, fn):
    api = build(stack, strategy, throttle)
    with pytest.raises(ValueError, match="domain"):
        api.enrol_feature("orders", domain="a/b", commands=fn)
    with pytest.raises(TypeError, match="domain"):
        api.enrol_feature("orders", commands=fn)


@pytest.mark.parametrize("feature", ["", "a/b", "a b", "{x}", "../x", "x*", "orders\n"])
def test_an_unsafe_feature_name_raises(stack, strategy, throttle, fn, feature):
    with pytest.raises(ValueError, match="feature"):
        build(stack, strategy, throttle).enrol_feature(feature, domain="shop", commands=fn)


@pytest.mark.parametrize("name", ["", "catalog", "shop/", "shop/a/b", "shop/bad name", "shop/orders\n"])
def test_a_public_list_naming_an_invalid_feature_is_refused(stack, strategy, throttle, name):
    with pytest.raises(ValueError, match="public"):
        build(stack, strategy, throttle, public_queries=[name])


def test_a_public_list_given_as_a_string_is_refused(stack, strategy, throttle):
    with pytest.raises(ValueError, match="public_queries"):
        build(stack, strategy, throttle, public_queries="catalog")


def test_a_public_list_entry_never_enrolled_fails_synth(stack, strategy, throttle, fn):
    pkg = build(stack, strategy, throttle, public_queries=["shop/catalogue"])
    pkg.enrol_feature("orders", domain="shop", commands=fn)
    assert "catalogue" in synth_error(stack)


# Requirement: Gateway errors carry CORS
def test_401_and_429_gateway_responses_carry_the_allow_origin_header(stack, strategy, throttle, fn):
    build(stack, strategy, throttle).enrol_feature("orders", domain="shop", commands=fn)
    t = Template.from_stack(stack)
    for response_type, status in (("UNAUTHORIZED", "401"), ("THROTTLED", "429"), ("ACCESS_DENIED", "403")):
        t.has_resource_properties(
            "AWS::ApiGateway::GatewayResponse",
            {
                "ResponseType": response_type,
                "StatusCode": status,
                "ResponseParameters": {"gatewayresponse.header.Access-Control-Allow-Origin": f"'{ORIGIN}'"},
            },
        )


def test_every_gateway_error_response_carries_the_header(stack, strategy, throttle, fn):
    build(stack, strategy, throttle).enrol_feature("orders", domain="shop", commands=fn)
    Template.from_stack(stack).all_resources_properties(
        "AWS::ApiGateway::GatewayResponse",
        Match.object_like(
            {
                "ResponseParameters": Match.object_like(
                    {"gatewayresponse.header.Access-Control-Allow-Origin": Match.any_value()}
                )
            }
        ),
    )


@pytest.mark.parametrize("origin", ["", "  ", "it's", "a\nb", "a b", "x,y"])
def test_an_unsafe_origin_is_refused(stack, strategy, throttle, origin):
    with pytest.raises(ValueError, match="allow_origin"):
        build(stack, strategy, throttle, allow_origin=origin)


# Nothing outside the API: the account wide log role is not created
def test_the_package_adds_only_api_gateway_and_invoke_permission_resources(stack, strategy, throttle, fn):
    build(stack, strategy, throttle).enrol_feature("orders", domain="shop", commands=fn, queries=fn)
    types = {r["Type"] for r in Template.from_stack(stack).to_json()["Resources"].values()}
    assert types - {"AWS::Lambda::Function", "AWS::IAM::Role"} == {
        "AWS::ApiGateway::RestApi",
        "AWS::ApiGateway::Resource",
        "AWS::ApiGateway::Method",
        "AWS::ApiGateway::Deployment",
        "AWS::ApiGateway::Stage",
        "AWS::ApiGateway::GatewayResponse",
        "AWS::Lambda::Permission",
    }
    Template.from_stack(stack).resource_count_is("AWS::IAM::Role", 1)  # the test function's own role only


# Requirement: One permission per function by default: ten routes of two statements each would fill the policy of a
# function
def _two_features(stack, strategy, throttle, **kwargs):
    one = lambda_.Function(
        stack, "One", runtime=lambda_.Runtime.PYTHON_3_12, handler="index.handler", code=lambda_.Code.from_inline("x")
    )
    two = lambda_.Function(
        stack, "Two", runtime=lambda_.Runtime.PYTHON_3_12, handler="index.handler", code=lambda_.Code.from_inline("x")
    )
    api = build(stack, strategy, throttle, **kwargs)
    api.enrol_feature("orders", domain="shop", commands=one, queries=one)
    api.enrol_feature("billing", domain="shop", commands=two, queries=two)
    return api


def _permissions(stack):
    return Template.from_stack(stack).find_resources("AWS::Lambda::Permission")


def _template_for(mode_kwargs, strategy_factory, throttle):
    app = App()
    stack = Stack(app, "TestStack", env=Environment(account="111111111111", region="eu-west-1"))
    _two_features(stack, strategy_factory(), throttle, **mode_kwargs)
    return Template.from_stack(stack).to_json()


def test_the_default_is_one_permission_per_function(throttle, spec):
    default = _template_for({}, lambda: StubAuthorization(spec), throttle)
    explicit = _template_for({"invoke_permissions": "per_function"}, lambda: StubAuthorization(spec), throttle)
    assert explicit == default


def test_one_function_serving_both_sides_of_two_features_gets_one_permission(stack, strategy, throttle, fn):
    api = build(stack, strategy, throttle, invoke_permissions="per_function")
    api.enrol_feature("orders", domain="shop", commands=fn, queries=fn)
    api.enrol_feature("billing", domain="shop", commands=fn, queries=fn)
    found = list(_permissions(stack).values())
    assert len(found) == 1
    props = found[0]["Properties"]
    assert props["Action"] == "lambda:InvokeFunction"
    assert props["Principal"] == "apigateway.amazonaws.com"
    assert props["FunctionName"] == stack.resolve(fn.function_arn)
    parts = props["SourceArn"]["Fn::Join"][1]
    assert parts[-1] == "/*/*/*"
    assert parts[-2]["Ref"].startswith("RestApi")
    assert parts[2] == ":execute-api:eu-west-1:111111111111:"


def test_distinct_functions_each_get_their_own_permission(stack, strategy, throttle):
    _two_features(stack, strategy, throttle, invoke_permissions="per_function")
    names = [r["Properties"]["FunctionName"]["Fn::GetAtt"][0] for r in _permissions(stack).values()]
    assert len(names) == 2 and len(set(names)) == 2


def test_nothing_but_permissions_differs_between_the_modes(throttle, spec):
    per_route = _template_for({"invoke_permissions": "per_route"}, lambda: StubAuthorization(spec), throttle)[
        "Resources"
    ]
    collapsed = _template_for({"invoke_permissions": "per_function"}, lambda: StubAuthorization(spec), throttle)[
        "Resources"
    ]

    def others(resources):
        return {k: v for k, v in resources.items() if v["Type"] != "AWS::Lambda::Permission"}

    assert others(collapsed) == others(per_route)
    assert len(per_route) - len(others(per_route)) == 40
    assert len(collapsed) - len(others(collapsed)) == 2


def test_the_per_function_permission_is_scoped_to_the_api_account_and_region(stack, strategy, throttle, fn):
    api = build(stack, strategy, throttle, invoke_permissions="per_function")
    api.enrol_feature("orders", domain="shop", commands=fn)
    rendered = str(next(iter(_permissions(stack).values()))["Properties"]["SourceArn"])
    assert "111111111111" in rendered and "eu-west-1" in rendered and "execute-api:*" not in rendered
    assert "test-invoke-stage" not in rendered


def test_a_function_enrolled_after_another_keeps_one_permission_each_across_calls(stack, strategy, throttle, fn):
    api = build(stack, strategy, throttle, invoke_permissions="per_function")
    api.enrol_feature("orders", domain="shop", commands=fn)
    api.enrol_feature("billing", domain="shop", queries=fn)
    assert len(_permissions(stack)) == 1


def _flat(arn, api_id) -> str:
    """An ARN template rendered as text, the API as <api> and the other references as <ref>."""
    if isinstance(arn, str):
        return arn
    if "Ref" in arn:
        return "<api>" if arn["Ref"] == api_id else "<ref>"
    return "".join(_flat(part, api_id) for part in arn["Fn::Join"][1])


def _glob(pattern: str, text: str) -> bool:
    return re.fullmatch(".*".join(map(re.escape, pattern.split("*"))), text) is not None


def _source_arns(stack):
    template = Template.from_stack(stack)
    (api_id,) = template.find_resources("AWS::ApiGateway::RestApi")
    return {
        k: _flat(v["Properties"]["SourceArn"], api_id)
        for k, v in template.find_resources("AWS::Lambda::Permission").items()
    }


def test_every_route_arn_is_covered_by_the_collapsed_arn_and_the_authorizer_arn_is_not(throttle, spec):
    def arns(mode):
        app = App()
        stack = Stack(app, "TestStack", env=Environment(account="111111111111", region="eu-west-1"))
        authorizer = apigw.RequestAuthorizer(
            stack,
            "Auth",
            handler=lambda_.Function(
                stack, "AuthFn", runtime=lambda_.Runtime.PYTHON_3_12, handler="i.h", code=lambda_.Code.from_inline("x")
            ),
            identity_sources=[apigw.IdentitySource.header("x")],
        )
        _two_features(stack, StubAuthorization(spec, authorizer=authorizer), throttle, invoke_permissions=mode)
        return list(_source_arns(stack).values())

    (collapsed,) = {a for a in arns("per_function") if a.endswith("/*/*/*")}
    per_route = [a for a in arns("per_route") if "/authorizers/" not in a]
    assert collapsed == "arn:<ref>:execute-api:eu-west-1:111111111111:<api>/*/*/*"
    assert len(per_route) == 40 and any("/test-invoke-stage/" in a for a in per_route)
    assert all(_glob(collapsed, a) for a in per_route)
    authorizer_arn = [a for a in arns("per_route") if "/authorizers/" in a]
    assert authorizer_arn and not any(_glob(collapsed, a) for a in authorizer_arn)


def _with_authorizer(stack, spec, throttle, mode, *, enrolled):
    handler = lambda_.Function(
        stack, "AuthFn", runtime=lambda_.Runtime.PYTHON_3_12, handler="i.h", code=lambda_.Code.from_inline("x")
    )
    authorizer = apigw.RequestAuthorizer(
        stack, "Auth", handler=handler, identity_sources=[apigw.IdentitySource.header("x")]
    )
    other = lambda_.Function(
        stack, "Other", runtime=lambda_.Runtime.PYTHON_3_12, handler="i.h", code=lambda_.Code.from_inline("x")
    )
    api = build(stack, StubAuthorization(spec, authorizer=authorizer), throttle, invoke_permissions=mode)
    api.enrol_feature("orders", domain="shop", commands=handler if enrolled else other)
    return _source_arns(stack)


@pytest.mark.parametrize("enrolled", [False, True])
def test_the_authorizer_statement_survives_per_function_and_stays_separate_from_the_collapsed_one(
    stack, spec, throttle, enrolled
):
    found = _with_authorizer(stack, spec, throttle, "per_function", enrolled=enrolled)
    authorizer = [k for k, a in found.items() if "/authorizers/" in a]
    collapsed = [k for k, a in found.items() if a.endswith("<api>/*/*/*")]
    assert len(authorizer) == 1 and authorizer[0].startswith("AuthFn")
    assert len(collapsed) == 1 and collapsed[0].startswith("RestInvokeFrom")
    assert len(found) == 2


def _function_in(stack, id):
    return lambda_.Function(
        stack, id, runtime=lambda_.Runtime.PYTHON_3_12, handler="i.h", code=lambda_.Code.from_inline("x")
    )


def test_a_function_from_another_stack_gets_one_permission_in_the_api_stack_and_synthesizes(strategy, throttle):
    app = App()
    env = Environment(account="111111111111", region="eu-west-1")
    api_stack, other_stack = Stack(app, "ApiStack", env=env), Stack(app, "OtherStack", env=env)
    fn = _function_in(other_stack, "Remote")
    api = build(api_stack, strategy, throttle, invoke_permissions="per_function")
    api.enrol_feature("orders", domain="shop", commands=fn, queries=fn)
    app.synth()
    found = Template.from_stack(api_stack).find_resources("AWS::Lambda::Permission")
    assert len(found) == 1
    assert "Fn::ImportValue" in next(iter(found.values()))["Properties"]["FunctionName"]
    Template.from_stack(other_stack).resource_count_is("AWS::Lambda::Permission", 0)


def test_an_alias_gets_one_permission_naming_the_alias_not_the_function(stack, strategy, throttle):
    alias = lambda_.Alias(stack, "Live", alias_name="live", version=_function_in(stack, "Versioned").current_version)
    build(stack, strategy, throttle, invoke_permissions="per_function").enrol_feature(
        "orders", domain="shop", commands=alias, queries=alias
    )
    (permission,) = _permissions(stack).values()
    assert permission["Properties"]["FunctionName"] == {
        "Ref": next(iter(Template.from_stack(stack).find_resources("AWS::Lambda::Alias")))
    }


@pytest.mark.parametrize("mode, count", [("per_route", 20), ("per_function", 1)])
def test_a_same_account_imported_function_is_granted_in_both_modes(stack, strategy, throttle, mode, count):
    arn = "arn:aws:lambda:eu-west-1:111111111111:function:elsewhere"
    imported = lambda_.Function.from_function_arn(stack, "Imported", arn)
    build(stack, strategy, throttle, invoke_permissions=mode).enrol_feature(
        "orders", domain="shop", commands=imported, queries=imported
    )
    found = _permissions(stack).values()
    assert len(found) == count
    assert {r["Properties"]["FunctionName"] for r in found} == {arn}


def test_a_collapsed_permission_id_is_invoke_from_plus_the_function_node_unique_id(stack, strategy, throttle, fn):
    api = build(stack, strategy, throttle, invoke_permissions="per_function")
    api.enrol_feature("orders", domain="shop", commands=fn)
    child = api.node.try_find_child(f"InvokeFrom{Names.node_unique_id(fn.node)}")
    assert isinstance(child, lambda_.CfnPermission)
    assert list(_permissions(stack)) == [stack.get_logical_id(child)]
    assert list(_permissions(stack))[0].startswith("RestInvokeFromTestStackHandler")


# Requirement: The mode is validated
@pytest.mark.parametrize("value", ["per-function", "", None, True, "PER_ROUTE", 1])
def test_an_unknown_invoke_permissions_value_is_refused_and_names_the_choices(stack, strategy, throttle, value):
    with pytest.raises(ValueError, match="invoke_permissions.*per_route.*per_function"):
        build(stack, strategy, throttle, invoke_permissions=value)


# Requirement: A function the integration cannot grant gets no statement
@pytest.mark.parametrize("mode", ["per_route", "per_function"])
def test_an_imported_function_gets_no_permission_in_either_mode(stack, strategy, throttle, mode):
    imported = lambda_.Function.from_function_arn(
        stack, "Imported", "arn:aws:lambda:eu-west-1:999999999999:function:elsewhere"
    )
    build(stack, strategy, throttle, invoke_permissions=mode).enrol_feature("orders", domain="shop", commands=imported)
    Template.from_stack(stack).resource_count_is("AWS::Lambda::Permission", 0)


# Requirement: Logical ids are stable
def test_the_ids_of_the_api_stage_and_authorizer_are_the_parameters(stack, throttle, spec, fn):
    authorizer = apigw.RequestAuthorizer(stack, "Auth", handler=fn, identity_sources=[apigw.IdentitySource.header("x")])
    strategy = StubAuthorization(spec, authorizer=authorizer)
    pkg = build(
        stack,
        strategy,
        throttle,
        api_logical_id="LegacyApi123",
        stage_logical_id="LegacyStage456",
        authorizer_logical_id="LegacyAuth789",
    )
    pkg.enrol_feature("orders", domain="shop", commands=fn)
    t = Template.from_stack(stack)
    assert list(t.find_resources("AWS::ApiGateway::RestApi")) == ["LegacyApi123"]
    assert list(t.find_resources("AWS::ApiGateway::Stage")) == ["LegacyStage456"]
    assert list(t.find_resources("AWS::ApiGateway::Authorizer")) == ["LegacyAuth789"]
    method = next(iter(t.find_resources("AWS::ApiGateway::Method").values()))["Properties"]
    assert method["AuthorizerId"] == {"Ref": "LegacyAuth789"}


def test_without_id_parameters_the_ids_are_the_cdk_defaults_and_stable(stack, strategy, throttle, fn):
    build(stack, strategy, throttle).enrol_feature("orders", domain="shop", commands=fn)
    first = sorted(Template.from_stack(stack).find_resources("AWS::ApiGateway::RestApi"))
    assert first and first[0].startswith("Rest")


def test_an_empty_logical_id_is_refused(stack, strategy, throttle):
    with pytest.raises(ValueError, match="api_logical_id"):
        build(stack, strategy, throttle, api_logical_id=" ")


def test_an_authorizer_id_without_an_authorizer_is_refused(stack, strategy, throttle):
    with pytest.raises(ValueError, match="authorizer_logical_id"):
        build(stack, strategy, throttle, authorizer_logical_id="Auth1")


# Optional alarms
def test_no_alarms_unless_requested(stack, strategy, throttle, fn):
    build(stack, strategy, throttle).enrol_feature("orders", domain="shop", commands=fn)
    Template.from_stack(stack).resource_count_is("AWS::CloudWatch::Alarm", 0)


def test_alarms_for_5xx_and_4xx_with_an_optional_topic(stack, strategy, throttle, fn):
    topic = sns.Topic(stack, "Topic")
    alarms = ApiAlarms(server_error_threshold=3, client_error_threshold=50, evaluation_periods=2, topic=topic)
    build(stack, strategy, throttle, alarms=alarms).enrol_feature("orders", domain="shop", commands=fn)
    t = Template.from_stack(stack)
    t.resource_count_is("AWS::CloudWatch::Alarm", 2)
    t.has_resource_properties(
        "AWS::CloudWatch::Alarm", {"MetricName": "5XXError", "Threshold": 3, "EvaluationPeriods": 2}
    )
    t.has_resource_properties(
        "AWS::CloudWatch::Alarm",
        {"MetricName": "4XXError", "Threshold": 50, "AlarmActions": Match.any_value()},
    )


def test_alarms_without_a_topic_have_no_actions(stack, strategy, throttle, fn):
    alarms = ApiAlarms(server_error_threshold=1, client_error_threshold=1, evaluation_periods=1)
    build(stack, strategy, throttle, alarms=alarms).enrol_feature("orders", domain="shop", commands=fn)
    Template.from_stack(stack).all_resources_properties(
        "AWS::CloudWatch::Alarm", Match.not_(Match.object_like({"AlarmActions": Match.any_value()}))
    )


@pytest.mark.parametrize(
    "kwargs",
    [
        {"server_error_threshold": 0, "client_error_threshold": 1, "evaluation_periods": 1},
        {"server_error_threshold": 1, "client_error_threshold": -1, "evaluation_periods": 1},
        {"server_error_threshold": 1, "client_error_threshold": 1, "evaluation_periods": 0},
        {"server_error_threshold": True, "client_error_threshold": 1, "evaluation_periods": 1},
    ],
)
def test_alarm_numbers_must_be_positive_integers(kwargs):
    with pytest.raises(ValueError):
        ApiAlarms(**kwargs)


# Library rules
def test_package_carries_no_product_string_and_no_default_numbers():
    assert find_product_strings(pathlib.Path(rest_api_pkg.__file__).parent) == []


def test_docs_state_the_limits_with_their_sources():
    doc = (REPO / "docs" / "rest-api.md").read_text(encoding="utf-8")
    for figure in ("29 seconds", "10 MB", "Region"):
        assert figure in doc
    assert doc.count("https://docs.aws.amazon.com/") >= 3
