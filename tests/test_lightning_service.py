import pytest

from src.lnd import lightning_pb2 as ln
from src.models import BoostInvoice, PodcastValue, PodcastValueDestination
from src.providers.lightning_provider import LightningProvider
from src.services.lightning_service import LightningService


class FakeRouterStub:
    def __init__(self, payments):
        self.payments = list(payments)
        self.requests = []

    def SendPaymentV2(self, request):
        self.requests.append(request)
        payment = self.payments.pop(0)
        yield payment


@pytest.fixture
def boost_invoice():
    podcast_value = PodcastValue(
        destinations=[
            PodcastValueDestination(
                split=100,
                address="03" + "ab" * 32,
                name="DuhLaurien",
            ),
        ]
    )
    return BoostInvoice.create(
        podcast_value=podcast_value,
        amount=8_008_000,
        message="BONGS!",
        sender_name="ajoint",
        sender_app_name="BoostCLI",
        pubkey=None,
    )


def succeeded_payment():
    route = ln.Route(total_fees_msat=80, total_amt_msat=8_008_000, hops=[ln.Hop(), ln.Hop()])
    return ln.Payment(
        status=ln.Payment.SUCCEEDED,
        htlcs=[ln.HTLCAttempt(status=ln.HTLCAttempt.SUCCEEDED, route=route)],
    )


def failed_payment():
    return ln.Payment(
        status=ln.Payment.FAILED,
        failure_reason=ln.FAILURE_REASON_NO_ROUTE,
    )


def test_pay_boost_invoice_uses_send_payment_v2(boost_invoice):
    router_stub = FakeRouterStub([succeeded_payment()])
    service = LightningService(
        provider=LightningProvider(lightning_stub=None, router_stub=router_stub)
    )

    results = list(service.pay_boost_invoice(boost_invoice))

    assert len(results) == 1
    assert router_stub.requests[0].dest == bytes.fromhex(
        boost_invoice.payments[0].receiver_address
    )
    assert results[0].payment_error == ""
    assert results[0].payment_route.total_fees_msat == 80
    assert len(results[0].payment_route.hops) == 2


def test_pay_boost_invoice_reports_failure(boost_invoice):
    router_stub = FakeRouterStub([failed_payment()])
    service = LightningService(
        provider=LightningProvider(lightning_stub=None, router_stub=router_stub)
    )

    results = list(service.pay_boost_invoice(boost_invoice))

    assert len(results) == 1
    assert results[0].payment_error == "FAILURE_REASON_NO_ROUTE"
    assert results[0].payment_route.total_fees_msat == 0
