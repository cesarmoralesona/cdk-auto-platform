from aws_cdk import CfnOutput, Fn, RemovalPolicy
from aws_cdk import aws_route53 as route53
from constructs import Construct

from cdk_auto_platform.packages.static_site.domains import normalise_domain_names


class AddressZone(Construct):
    """The public hosted zone of one address, with the name servers a person writes once in the parent zone.

    Nothing under the address resolves, and no certificate for it is issued, until that NS record exists. The zone is
    retained: if it were deleted while the parent still pointed at it, somebody else could claim the address.
    """

    def __init__(self, scope: Construct, id: str, *, address: str) -> None:
        super().__init__(scope, id)
        (name,) = normalise_domain_names([address])
        self.zone = route53.PublicHostedZone(self, "Zone", zone_name=name)
        self.zone.apply_removal_policy(RemovalPolicy.RETAIN)
        CfnOutput(self, "ZoneId", value=self.zone.hosted_zone_id)
        CfnOutput(self, "NameServers", value=Fn.join(" ", self.zone.hosted_zone_name_servers))
