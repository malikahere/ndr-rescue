"""NDR events from the TMS into our database, by polling. The webhook is only a hint to poll sooner."""
from datetime import datetime

from .. import crypto
from ..models import BrandConfig, Shipment
from . import timeline


def upsert(tenant, row):
    """Insert or refresh one NDR row. Returns (shipment, is_new_failure)."""
    customer, items = row.get("customer") or {}, row.get("items") or []
    phone = customer.get("phone") or ""
    known = Shipment.objects.filter(tenant=tenant, awb=row["awb"]).first()
    if known and known.ndr_id == row["ndr_id"] and known.attempt_no == row.get("attempt_no", 1):
        return known, False
    language = (customer.get("preferred_language") or "").lower()
    shipment, _ = Shipment.objects.update_or_create(
        tenant=tenant,
        awb=row["awb"],
        defaults={
            "ndr_id": row["ndr_id"],
            "brand": row.get("brand") or "Unknown",
            "reason_code": row.get("reason_code") or "CUSTOMER_NOT_REACHABLE",
            "courier_remark": row.get("courier_remark") or "",
            "attempt_no": row.get("attempt_no") or 1,
            "attempted_at": datetime.fromisoformat(row["attempted_at"].replace("Z", "+00:00")),
            "payment_mode": row.get("payment_mode") or "COD",
            "cod_amount": row.get("cod_amount") or 0,
            "item": items[0].get("name", "") if items else "",
            "customer_name": customer.get("name") or "",
            "phone_encrypted": crypto.encrypt(phone),
            "phone_hash": crypto.fingerprint(phone) if phone else "",
            "preferred_language": language if language in ("en", "hi", "hinglish", "ta") else "",
            "address": row.get("address") or {},
            # a new failure cancels whatever was planned before it
            "tms_status": "NDR", "next_attempt_date": None, "next_attempt_slot": "",
        },
    )
    if known:
        shipment.conversations.filter(outcome__in=["reattempt", "address", "prepaid"]).update(failed_again=True)
    BrandConfig.for_brand(shipment.brand)
    timeline.record(shipment, "NDR_RECEIVED", f"{shipment.reason_label}, attempt {shipment.attempt_no}", actor="TMS")
    return shipment, True


def poll(client, full):
    """full: walk every page. Otherwise look at the first and last page, where new events appear;
    a complete sweep of 2,000 events costs 40 of our 30-a-minute calls, so it runs hourly."""
    new = []
    if full:
        pages = client.ndr_pages()
    else:
        first = client.ndr_page(1)
        last_page = max(1, -(-first["total"] // first["per_page"]))
        pages = [first["data"]] + ([client.ndr_page(last_page)["data"]] if last_page > 1 else [])
    for rows in pages:
        for row in rows:
            shipment, is_new = upsert(client.tenant, row)
            if is_new:
                new.append(shipment)
    return new
