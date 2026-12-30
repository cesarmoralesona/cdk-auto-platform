# REST API package

`cdk_auto_platform.packages.rest_api.RestApiPackage` builds one API Gateway REST API with a stage, required throttles,
CORS headers on gateway errors and the routes of each feature. It is regional: CloudFront goes in front of it with
`web-address.md`, and the default of API Gateway would add a second one. It owns no authentication mechanism: authorization is a
strategy the caller passes, and the package refuses to build without one.

## Usage

```python
api = RestApiPackage(
    stack, "Rest",
    stage_name="api",                                            # the first part of the public URL, see below
    stage_throttle=Throttle(rate_limit=..., burst_limit=...),   # required, no default
    authorization=strategy,                                      # required, a RouteAuthorization
    allow_origin="https://app.example.com",                      # required, the origin of the gateway error responses
    public_queries=["shop/catalog"],                             # <domain>/<feature>, explicit; the rest is protected
    route_throttles={"POST /v1/shop/orders": Throttle(...), "POST /v1/shop/orders/{proxy+}": Throttle(...)},
    invoke_permissions="per_function",                           # or "per_route": two statements per route
    api_logical_id="...", stage_logical_id="...", authorizer_logical_id="...",   # keep ids already deployed
)
api.enrol_feature("orders", domain="shop", commands=orders_command_fn, queries=orders_query_fn)
```

## Routes

Each enrolled feature gets `/v1/<domain>/<feature>` and `/v1/<domain>/<feature>/{proxy+}`, because a proxy resource does
not answer its bare path. The method picks the function and the URL never names it: `GET` goes to the queries function,
`POST`, `PUT`, `PATCH` and `DELETE` to the commands function. A side with no function has no route.

- With the stage called `api` the public URL is `https://<address>/api/v1/<domain>/<feature>`, with no rewrite.
- The function receives the path without the stage: `/v1/<domain>/<feature>/...`. With Powertools the resolver is
  `APIGatewayRestResolver(strip_prefixes=["/v1/<domain>/<feature>"])`.
- A route group covers a feature with `ANY /v1/<domain>/<feature>/*`, which also matches the bare path. When the queries
  are public and the commands are not, write one entry for each of the four command methods: `ANY` would overlap the
  public `GET` and is refused.
- A route throttle names one route, so limiting a method of a feature takes two entries: the bare path and the proxy.

## What it refuses

| Situation | Result |
| --- | --- |
| No `authorization`, or an object that is not a `RouteAuthorization` | Construction raises: an API with no authorization is refused |
| `stage_name`, `stage_throttle` or `allow_origin` missing | Construction raises and names the argument |
| A feature in no public list | Enrolled behind the authorization; the route group of the `AuthSpec` must cover it (A2) |
| A route that is public in the `AuthSpec` but in no public list, or listed public but protected in the `AuthSpec` | Raises and names the route: the two declarations must agree |
| A method with no authorization that is not in the public lists | Synth fails and names the method |
| A public list or a route throttle that names something never enrolled | Synth fails and names the entry |

The only open method allowed without being listed is a CORS preflight `OPTIONS` that is a mock integration (it calls nothing).

## The authorization strategy

`RouteAuthorization` has `auth_spec` (an `AuthSpec`), `authorizer` (the API Gateway authorizer it builds, or `None`)
and `method_options(group)` (what every method of a route group carries). The package asks the strategy for every
protected method. Cognito, the request authorizer and usage plans are strategies added by their own changes.

## Logical ids

`api_logical_id`, `stage_logical_id` and `authorizer_logical_id` override the CloudFormation logical id of the API, the
stage and the authorizer, so an adopter keeps the ids it deployed and the diff stays empty. The deployment resource
keeps the CDK id, which changes with its content on every deploy by design.

## Alarms

`alarms=ApiAlarms(server_error_threshold, client_error_threshold, evaluation_periods, topic=None)` adds a `5XXError`
and a `4XXError` alarm on the stage. Every number is yours. REST APIs publish no separate 429 metric: throttled requests are counted
inside `4XXError`, so the client error alarm is the one that sees throttling, together with every other 4xx.

## Limits to design for

| Limit | Value | Source |
| --- | --- | --- |
| Integration timeout, Regional REST API | 50 ms to 29 seconds; raising it may reduce the Region throttle quota. An operation longer than 29 seconds must be asynchronous | [REST API quotas](https://docs.aws.amazon.com/apigateway/latest/developerguide/api-gateway-execution-service-limits-table.html) |
| Payload | 10 MB, not adjustable | [API Gateway quotas](https://docs.aws.amazon.com/general/latest/gr/apigateway.html) |
| Account throttle per Region | 10,000 requests per second steady with a burst of 5,000; the rate is adjustable, the burst is not. Some newer Regions start lower, at 2,500 and 1,250, so check the Region before choosing a stage throttle | [API Gateway quotas](https://docs.aws.amazon.com/general/latest/gr/apigateway.html) |

The figures are those read for `docs/discovery/composable-reference-architectures/02-nonfunctional.md` on 2026-12-10. The stage and route throttles you pass cannot raise the account limit: the lowest one applies.

## Grants and how to check them

`invoke_permissions="per_route"` adds two Lambda resource policy statements per route: one that lets API Gateway invoke
the function (`lambda:InvokeFunction`, principal `apigateway.amazonaws.com`, source ARN of that method and stage only)
and one for the console test invoke. That is 16 for a commands function and 20 for a function that serves both sides of
a feature, and the resource policy of a function holds 20 KB, so it suits functions that serve one or two features. It
was the default before 3.0.0. Neither mode adds an IAM role: the account wide API Gateway log role is not created.

The default, `invoke_permissions="per_function"`, renders one statement for each distinct function, with the source ARN
`arn:<partition>:execute-api:<region>:<account>:<api id>/*/*/*`: this API only, any stage (the test invoke included),
method and path. The API reaches a function only through an integration that names it, so the enrolled routes are the
only way in; a route you add by hand to the same API for the same function is allowed without a statement of its own.
The statements sit under the package with an id built from the function's node id, in the stack of the API. An unknown
value raises at construction. An imported function that cannot take a statement gets none in either mode.

### When the functions come from another stack

A function whose ARN is an unresolved token (for example `Function.from_function_attributes(function_arn=<an SSM
parameter value>, skip_permissions=True)`) gets no statement in either mode, because the integration cannot grant it (the token ARN alone does this; `skip_permissions` only silences a warning), so
the template holds no `AWS::Lambda::Permission` and the two modes render equal templates. An adopter that keeps the invoke
grant in the stack that owns the functions (for example with `grant_invoke_account_scoped`) therefore needs neither mode.
Measured on the synthesised API stack of a deployed product on 2026-12-11 (aws-cdk-lib 2.253.0, library 2.7.0): 0
permissions in the API stack, in dev and prod. Pinned by `tests/rest_api/test_adoption_shape.py`. A function with a literal
ARN in the stack's account does get statements: two per route in `per_route` (the stage and the test invoke stage); one per function in `per_function`.

Switching a deployed stack from `"per_route"` to `"per_function"` replaces the permission resources and nothing else:
CloudFormation creates the new statement and deletes the old ones in the same update. This replacement order was not
exercised against an account when the option was written, so read the change set before the first deploy.

The owner runs these checks after a deploy. They were not run when this package was written. Replace the angle brackets.

```bash
# Allowed: the policy holds one API Gateway statement for the method, with the exact source ARN
aws lambda get-policy --function-name <function> --query Policy --output text \
  | jq '.Statement[] | select(.Principal.Service == "apigateway.amazonaws.com") | {Action, Condition}'

# Denied: an unrelated principal gets implicitDeny on the same function (expected EvalDecision: implicitDeny)
aws iam simulate-custom-policy --policy-input-list '{"Version":"2012-10-17","Statement":[]}' \
  --action-names lambda:InvokeFunction --resource-arns <function-arn> \
  --caller-arn arn:aws:iam::<account>:role/<unrelated-role> \
  --resource-policy "$(aws lambda get-policy --function-name <function> --query Policy --output text)" \
  --query 'EvaluationResults[].EvalDecision'
```
