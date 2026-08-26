from dataclasses import dataclass
from typing import Callable, Optional

import requests


@dataclass(frozen=True)
class LnurlError(Exception):
    message: str


@dataclass(frozen=True)
class LnurlPayParams:
    callback: str
    min_sendable: int
    max_sendable: int
    comment_allowed: int


@dataclass(frozen=True)
class LnurlProvider:

    requester: Callable = requests.request
    timeout: int = 25

    def pay_params(self, address: str) -> LnurlPayParams:
        user, _, domain = address.partition("@")
        if not user or not domain:
            raise LnurlError(f"'{address}' is not a valid lightning address")

        url = f"https://{domain}/.well-known/lnurlp/{user}"
        response = self.requester("GET", url, timeout=self.timeout)
        if response.status_code != requests.status_codes.codes.ok:
            raise LnurlError(f"Failed to resolve lightning address '{address}'")

        payload = response.json()
        if payload.get("tag") != "payRequest" or "callback" not in payload:
            raise LnurlError(f"'{address}' does not support LNURL-pay")

        return LnurlPayParams(
            callback=payload["callback"],
            min_sendable=int(payload.get("minSendable", 0)),
            max_sendable=int(payload.get("maxSendable", 0)),
            comment_allowed=int(payload.get("commentAllowed", 0)),
        )

    def invoice_for(
        self, callback: str, amount_msats: int, comment: Optional[str] = None
    ) -> str:
        params = {"amount": amount_msats}
        if comment:
            params["comment"] = comment

        response = self.requester("GET", callback, params=params, timeout=self.timeout)

        try:
            payload = response.json()
        except ValueError:
            payload = {}

        # Servers disagree on the error shape: LUD-06 says
        # {"status": "ERROR", "reason": ...}, but some (e.g. getalby.com) send
        # {"error": true, "message": ...} instead, sometimes with a non-200
        # status code. Surface whichever message is present.
        error_message = payload.get("reason")
        if not error_message and payload.get("error"):
            error_message = payload.get("message")
        if error_message:
            raise LnurlError(error_message)

        if response.status_code != requests.status_codes.codes.ok:
            raise LnurlError("Failed to fetch invoice from lightning address callback")

        payment_request = payload.get("pr")
        if not payment_request:
            raise LnurlError(
                "Lightning address callback did not return a payment request"
            )

        return payment_request
