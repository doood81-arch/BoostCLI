import pytest
import requests

from src.lnd import lightning_pb2 as ln
from src.models import BoostInvoice, PodcastValue, PodcastValueDestination
from src.providers.lightning_provider import LightningProvider
from src.providers.lnurl_provider import LnurlPayParams
from src.services.lightning_service import LightningService


class FakeRouterStub:
    def __init__(self, payments):
        self.payments = list(payments)
        self.requests = []

    def SendPaymentV2(self, request):
        self.requests.append(request)
        payment = self.payments.pop(0)
        yield payment


class FakeLnurlProvider:
    def __init__(self, pay_params, invoice="lnbc1...", raise_on_pay_params=None):
        self.pay_params_return = pay_params
        self.invoice = invoice
        self.raise_on_pay_params = raise_on_pay_params
        self.pay_params_calls = []
        self.invoice_for_calls = []

    def pay_params(self, address):
        self.pay_params_calls.append(address)
        if self.raise_on_pay_params:
            raise self.raise_on_pay_params
        return self.pay_params_return

    def invoice_for(self, callback, amount_msats, comment=None):
        self.invoice_for_calls.append((callback, amount_msats, comment))
        return self.invoice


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


@pytest.fixture
def lnaddress_boost_invoice():
    podcast_value = PodcastValue(
        destinations=[
            PodcastValueDestination(
                split=100,
                address="dave@getalby.com",
                name="Dave",
                address_type="lnaddress",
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


def test_pay_boost_invoice_pays_lnaddress_via_lnurl(lnaddress_boost_invoice):
    router_stub = FakeRouterStub([succeeded_payment()])
    lnurl_provider = FakeLnurlProvider(
        pay_params=LnurlPayParams(
            callback="https://getalby.com/lnurlp/dave/callback",
            min_sendable=1000,
            max_sendable=100_000_000,
            comment_allowed=255,
        ),
        invoice="lnbc80080n1...",
    )
    service = LightningService(
        provider=LightningProvider(lightning_stub=None, router_stub=router_stub),
        lnurl_provider=lnurl_provider,
    )

    results = list(service.pay_boost_invoice(lnaddress_boost_invoice))

    assert len(results) == 1
    assert lnurl_provider.pay_params_calls == ["dave@getalby.com"]
    callback, amount_msats, comment = lnurl_provider.invoice_for_calls[0]
    assert callback == "https://getalby.com/lnurlp/dave/callback"
    assert amount_msats == lnaddress_boost_invoice.payments[0].amount_msats
    assert comment == "ajoint: BONGS!"
    assert router_stub.requests[0].payment_request == "lnbc80080n1..."
    assert router_stub.requests[0].dest == b""
    assert results[0].payment_error == ""


def test_resolve_lnaddress_payment_request_rounds_to_whole_sat():
    router_stub = FakeRouterStub([])
    lnurl_provider = FakeLnurlProvider(
        pay_params=LnurlPayParams(
            callback="https://api.fountain.fm/v1/lnurlp/dave/pay",
            min_sendable=1000,
            max_sendable=100_000_000,
            comment_allowed=500,
        ),
        invoice="lnbc207n1...",
    )
    service = LightningService(
        provider=LightningProvider(lightning_stub=None, router_stub=router_stub),
        lnurl_provider=lnurl_provider,
    )

    service.resolve_lnaddress_payment_request(
        address="dave@fountain.fm", amount_msats=20_790
    )

    callback, amount_msats, comment = lnurl_provider.invoice_for_calls[0]
    assert amount_msats == 21_000


def test_pay_boost_invoice_lnaddress_out_of_range_reports_failure(lnaddress_boost_invoice):
    router_stub = FakeRouterStub([succeeded_payment()])
    lnurl_provider = FakeLnurlProvider(
        pay_params=LnurlPayParams(
            callback="https://getalby.com/lnurlp/dave/callback",
            min_sendable=1000,
            max_sendable=1_000,
            comment_allowed=0,
        ),
    )
    service = LightningService(
        provider=LightningProvider(lightning_stub=None, router_stub=router_stub),
        lnurl_provider=lnurl_provider,
    )

    results = list(service.pay_boost_invoice(lnaddress_boost_invoice))

    assert len(results) == 1
    assert results[0].payment_error
    assert router_stub.requests == []


def test_pay_boost_invoice_lnaddress_network_error_reports_failure(
    lnaddress_boost_invoice,
):
    router_stub = FakeRouterStub([succeeded_payment()])
    lnurl_provider = FakeLnurlProvider(
        pay_params=None,
        raise_on_pay_params=requests.exceptions.ReadTimeout("timed out"),
    )
    service = LightningService(
        provider=LightningProvider(lightning_stub=None, router_stub=router_stub),
        lnurl_provider=lnurl_provider,
    )

    results = list(service.pay_boost_invoice(lnaddress_boost_invoice))

    assert len(results) == 1
    assert results[0].payment_error
    assert router_stub.requests == []
