from __future__ import annotations

import re
from collections.abc import Iterable

from aws_cdk import Token
from aws_cdk import aws_cloudfront as cloudfront
from aws_cdk import aws_route53 as route53
from aws_cdk import aws_route53_targets as targets
from constructs import Construct

_LABEL = re.compile(r"^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$")
_MAX_NAME = 253


def _valid_name(name: object) -> bool:
    if not isinstance(name, str) or not name or len(name) > _MAX_NAME:
        return False
    return all(_LABEL.match(label) for label in name.split("."))


def normalise_domain_names(names: object) -> tuple[str, ...]:
    """Return the lower case names or raise ValueError naming `domain_names`.

    Wildcards, trailing dots, paths, blanks and duplicates are refused: each name becomes one alias on the
    distribution and one pair of DNS records, so an ambiguous entry would point traffic somewhere unintended.
    """
    if isinstance(names, (str, bytes)) or not isinstance(names, Iterable):
        raise ValueError("domain_names must be a non empty list of host names.")
    cleaned = [n.lower() if isinstance(n, str) else n for n in names]
    if not cleaned:
        raise ValueError("domain_names must contain at least one host name.")
    for name in cleaned:
        if not _valid_name(name):
            raise ValueError(f"domain_names entry {name!r} is not a plain host name (no wildcard, dot or blank).")
    if len(set(cleaned)) != len(cleaned):
        raise ValueError("domain_names must not repeat a host name.")
    return tuple(cleaned)


def require_inside_zone(names: Iterable[str], zone_name: str) -> None:
    """Refuse a name the hosted zone cannot serve. A token zone name is resolved only at deploy, so it is skipped."""
    if Token.is_unresolved(zone_name):
        return
    zone = zone_name.rstrip(".").lower()
    for name in names:
        if name != zone and not name.endswith("." + zone):
            raise ValueError(f"domain_names entry {name!r} is not inside the hosted zone {zone!r}.")


def record_id(name: str) -> str:
    """A construct id that depends only on the name, so reordering the list keeps every logical id."""
    return name.replace("-", "Dash").replace(".", "Dot")


def add_alias_records(
    scope: Construct, zone: route53.IHostedZone, names: Iterable[str], distribution: cloudfront.IDistribution
) -> None:
    """One A and one AAAA record per name, pointing at the distribution."""
    target = route53.RecordTarget.from_alias(targets.CloudFrontTarget(distribution))
    for name in names:
        route53.ARecord(scope, f"Alias{record_id(name)}", zone=zone, record_name=name, target=target)
        route53.AaaaRecord(scope, f"AliasV6{record_id(name)}", zone=zone, record_name=name, target=target)
