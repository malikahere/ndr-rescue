"""In-memory stand-in for the TMS sandbox, for tests and the offline eval.

Copies the behaviour measured on the real sandbox, including the unpleasant parts: tenant-wide
idempotency keys, replays that ignore the new payload, and (switchable) lost responses.
"""
import json
import random
from contextlib import contextmanager
from datetime import date, timedelta
from unittest import mock

import requests
from django.test import override_settings

from .. import clock
from ..agent.llm import GROQ_URL

SERVED = {"560", "400", "110", "226", "500", "600", "641", "411", "302", "800"}


class FakeTms:
    def __init__(self, fail_before=0.0, lose_after=0.0, seed=7):
        self.fail_before = fail_before  # chance of a 500 before anything happens
        self.lose_after = lose_after  # chance that a write succeeds and the response is lost
        self.random = random.Random(seed)
        self.shipments, self.ndrs, self.keys = {}, [], {}
        self.script = []  # forced outcomes for the next writes: "fail", "lose", "ok", "429"
        self.requests, self.notes = [], []

    def add(self, awb, reason="CUSTOMER_NOT_REACHABLE", language=None, city="Pune", brand="boAt", name="Asha Rao",
            phone="9812345678", amount=799, attempted_at=None):
        address = {"line1": "12, Old Road", "city": city, "pincode": "411012"}
        ndr = {
            "ndr_id": f"NDR{awb}", "awb": awb, "brand": brand, "reason_code": reason, "courier_remark": "", "attempt_no": 1,
            "attempted_at": (attempted_at or clock.now()).isoformat(), "payment_mode": "COD", "cod_amount": amount,
            "customer": {"name": name, "phone": phone, "preferred_language": language}, "address": address,
            "items": [{"sku": "S1", "name": "Kurta", "qty": 1}],
        }
        self.ndrs.append(ndr)
        self.shipments[awb] = {
            "awb": awb, "status": "NDR", "next_attempt": None, "address": dict(address), "payment_mode": "COD",
            "payment_link": None, "opted_out": False, "timeline": [{"event": "DELIVERY_FAILED", "detail": reason}],
        }
        return ndr

    def fail_again(self, awb):
        """The booked re-attempt failed too: the same parcel comes back as a new NDR."""
        old = next(n for n in self.ndrs if n["awb"] == awb)
        self.ndrs.append({**old, "ndr_id": old["ndr_id"] + "-2", "attempt_no": old["attempt_no"] + 1, "attempted_at": clock.now().isoformat()})
        self.shipments[awb].update(status="NDR", next_attempt=None)

    def events(self, awb, name):
        return [e for e in self.shipments[awb]["timeline"] if e["event"] == name]

    # --- HTTP surface: same signature as requests.Session.request ---

    def request(self, method, url, headers=None, timeout=None, params=None, json=None):
        path = url.split("/v1", 1)[1]
        self.requests.append((method, path))
        forced = self.script.pop(0) if self.script and method == "POST" else None
        if forced == "429":
            return _response(429, _error("RATE_LIMITED"), {"Retry-After": "0"})
        if forced == "fail" or (forced is None and self.random.random() < self.fail_before):
            return _response(500, _error("INTERNAL"))
        response = self._handle(method, path, params or {}, json or {}, (headers or {}).get("Idempotency-Key"))
        if method == "POST" and (forced == "lose" or (forced is None and self.random.random() < self.lose_after)):
            raise requests.ConnectionError("response lost")
        return response

    def _handle(self, method, path, params, body, key):
        parts = path.strip("/").split("/")
        if method == "GET" and parts[0] == "ndr":
            return self._list(params)
        if method == "GET" and parts[0] == "pincodes":
            valid = len(parts[1]) == 6
            return _response(200, {"pincode": parts[1], "valid": valid, "serviceable": valid and parts[1][:3] in SERVED})
        shipment = self.shipments.get(parts[1]) if len(parts) > 1 else None
        if not shipment:
            return _response(404, _error("NOT_FOUND"))
        if method == "GET":
            return _response(200, shipment)
        if key and key in self.keys:
            return _response(200, self.keys[key], {"Idempotent-Replay": "true"})
        error = self._apply(shipment, parts[2], body)
        if error:
            return _response(409 if error == "OPTED_OUT" else 422, _error(error))
        snapshot = {k: v for k, v in shipment.items() if k != "timeline"}
        if key:
            self.keys[key] = json.loads(json.dumps(snapshot))
        return _response(200, snapshot)

    def _list(self, params):
        rows = [n for n in self.ndrs if not params.get("awb") or n["awb"] == params["awb"]]
        if params.get("status") == "open":
            rows = [n for n in rows if self.shipments[n["awb"]]["status"] == "NDR"]
        page, size = int(params.get("page", 1)), min(50, int(params.get("per_page", 50)))
        chunk = rows[(page - 1) * size : page * size]
        more = page * size < len(rows)
        return _response(200, {"data": chunk, "page": page, "per_page": size, "total": len(rows), "next_page": page + 1 if more else None})

    def _apply(self, shipment, action, body):
        if shipment["opted_out"]:
            return "OPTED_OUT"
        log = shipment["timeline"].append
        if action == "reattempt":
            day, today = date.fromisoformat(body["date"]), clock.ist_today()
            if not today <= day <= today + timedelta(days=3):
                return "BAD_DATE"
            if day.weekday() == 6:
                return "SUNDAY"
            if body["slot"] not in ("morning", "afternoon", "evening"):
                return "BAD_SLOT"
            shipment.update(status="REATTEMPT_SCHEDULED", next_attempt={"date": body["date"], "slot": body["slot"]})
            self.notes.append(body.get("note", ""))
            log({"event": "REATTEMPT_SCHEDULED", "detail": f"{body['date']} {body['slot']}"})
        elif action == "address":
            if len(body["pincode"]) != 6:
                return "BAD_PINCODE"
            if body["pincode"][:3] not in SERVED:
                return "NOT_SERVICEABLE"
            shipment["address"] = {k: body.get(k) for k in ("line1", "landmark", "city", "pincode")}
            log({"event": "ADDRESS_UPDATED", "detail": body["pincode"]})
        elif action == "payment-mode":
            shipment.update(payment_mode="PREPAID_PENDING", payment_link=f"https://pay.dellivery.example/{shipment['awb']}")
            log({"event": "PAYMENT_LINK_SENT", "detail": ""})
        elif action == "rto":
            shipment.update(status="RTO_CONFIRMED", next_attempt=None)
            log({"event": "RTO_CONFIRMED", "detail": body.get("reason", "")})
        elif action == "opt-out":
            shipment["opted_out"] = True
            log({"event": "CUSTOMER_OPTED_OUT", "detail": ""})
        return None

    @contextmanager
    def installed(self):
        """Route every TmsClient to this object, without real waiting or rate limits."""
        real = requests.Session.request

        def send(session, method, url, **kwargs):
            if url == GROQ_URL:  # only reached with a key, see run_eval --llm and check_llm
                return real(session, method, url, **kwargs)
            return self.request(method, url, **kwargs)

        with (
            mock.patch.object(requests.Session, "request", send),
            mock.patch("rescue.tms.TmsClient.BACKOFF", [0]),
            override_settings(TMS_RATE_PER_MINUTE=10**6, TMS_BACKGROUND_RATE=10**6),
        ):
            yield self


def _error(code):
    return {"error": {"code": code, "message": code}}


def _response(status, body, headers=None):
    response = requests.Response()
    response.status_code = status
    response._content = json.dumps(body).encode()
    response.headers.update(headers or {})
    return response
