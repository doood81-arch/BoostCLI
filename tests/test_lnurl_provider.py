from unittest.mock import Mock

import pytest
import requests

from src.providers.lnurl_provider import LnurlError, LnurlPayParams, LnurlProvider


@pytest.fixture
def requester_mock():
    return Mock(spec=requests.request, spec_set=True)


@pytest.fixture
def provider(requester_mock):
    return LnurlProvider(requester=requester_mock)


def test_pay_params(requester_mock, provider):
    requester_mock.return_value.status_code = requests.status_codes.codes.ok
    requester_mock.return_value.json.return_value = {
        "tag": "payRequest",
        "callback": "https://getalby.com/lnurlp/dave/callback",
        "minSendable": 1000,
        "maxSendable": 100_000_000,
        "commentAllowed": 255,
    }

    params = provider.pay_params("dave@getalby.com")

    requester_mock.assert_called_once_with(
        "GET",
        "https://getalby.com/.well-known/lnurlp/dave",
        timeout=provider.timeout,
    )
    assert params == LnurlPayParams(
        callback="https://getalby.com/lnurlp/dave/callback",
        min_sendable=1000,
        max_sendable=100_000_000,
        comment_allowed=255,
    )


def test_pay_params_invalid_address(provider):
    with pytest.raises(LnurlError):
        provider.pay_params("not-an-address")


def test_pay_params_http_error(requester_mock, provider):
    requester_mock.return_value.status_code = requests.status_codes.codes.not_found
    with pytest.raises(LnurlError):
        provider.pay_params("dave@getalby.com")


def test_pay_params_not_pay_request(requester_mock, provider):
    requester_mock.return_value.status_code = requests.status_codes.codes.ok
    requester_mock.return_value.json.return_value = {"tag": "withdrawRequest"}
    with pytest.raises(LnurlError):
        provider.pay_params("dave@getalby.com")


def test_invoice_for(requester_mock, provider):
    requester_mock.return_value.status_code = requests.status_codes.codes.ok
    requester_mock.return_value.json.return_value = {"pr": "lnbc80080n1..."}

    invoice = provider.invoice_for(
        "https://getalby.com/lnurlp/dave/callback", 8_008_000, comment="BONGS!"
    )

    requester_mock.assert_called_once_with(
        "GET",
        "https://getalby.com/lnurlp/dave/callback",
        params={"amount": 8_008_000, "comment": "BONGS!"},
        timeout=provider.timeout,
    )
    assert invoice == "lnbc80080n1..."


def test_invoice_for_error_status(requester_mock, provider):
    requester_mock.return_value.status_code = requests.status_codes.codes.ok
    requester_mock.return_value.json.return_value = {
        "status": "ERROR",
        "reason": "amount out of range",
    }

    with pytest.raises(LnurlError):
        provider.invoice_for("https://getalby.com/lnurlp/dave/callback", 8_008_000)


def test_invoice_for_missing_payment_request(requester_mock, provider):
    requester_mock.return_value.status_code = requests.status_codes.codes.ok
    requester_mock.return_value.json.return_value = {}

    with pytest.raises(LnurlError):
        provider.invoice_for("https://getalby.com/lnurlp/dave/callback", 8_008_000)


def test_invoice_for_nonstandard_error_shape(requester_mock, provider):
    # getalby.com returns {"error": true, "message": ...} with a non-200
    # status instead of the LUD-06 {"status": "ERROR", "reason": ...} shape.
    requester_mock.return_value.status_code = requests.status_codes.codes.bad_request
    requester_mock.return_value.json.return_value = {
        "error": True,
        "message": "Recipient wallet error. Please contact the recipient.",
    }

    with pytest.raises(LnurlError, match="Recipient wallet error"):
        provider.invoice_for("https://getalby.com/lnurlp/dave/callback", 8_008_000)
