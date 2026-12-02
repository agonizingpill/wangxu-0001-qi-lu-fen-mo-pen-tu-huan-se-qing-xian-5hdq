"""Re-measure a boundary coupon on a second instrument before any release.

When screening's delta interval straddles the risk line, the original coupon is
kept in its quarantine bin and read again on another instrument. Only the first
accepted retest counts; a later concurrent submission is rejected outright.
"""
from pydantic import BaseModel, Field

from core.errors import DomainError
from domain.changeover_book import find_changeover
from domain.coupon_screening import classify, history, load_coupon
from domain.grade_policy import CONTAMINATION_THRESHOLD, Phase, ShopCode
from domain.risk_model import score_bounds


class RetestReading(BaseModel):
    coupon_serial: ShopCode
    instrument: ShopCode
    reading_delta: float = Field(ge=0, le=20)
    color_delta_error: float = Field(ge=0, le=5)


def retest(conn, code, body, actor):
    coupon = load_coupon(conn, body.coupon_serial)
    change = find_changeover(conn, code, lock=True)
    if coupon["changeover_code"] != code:
        raise DomainError(409, "The retest coupon belongs to another changeover")
    # Locking the coupon serializes simultaneous submissions for the same original coupon.
    conn.execute("SELECT serial FROM check_coupons WHERE serial=%s FOR UPDATE", (body.coupon_serial,))
    # Only the first accepted reading and error count; a later or concurrent submission is refused.
    if conn.execute("SELECT 1 FROM coupon_retests WHERE coupon_serial=%s", (body.coupon_serial,)).fetchone():
        raise DomainError(409, "A second-instrument reading was already accepted for this coupon")
    if change["phase"] != Phase.RETEST or change["cleanout_round"] != coupon["round"]:
        raise DomainError(409, "Only the coupon awaiting a second instrument may be retested")
    rows = history(conn)
    # The second instrument re-reads the original coupon at the submitted delta and error.
    bounds = score_bounds(rows, coupon, body.color_delta_error, body.reading_delta)
    decision = classify(bounds["probability_low"], bounds["probability_high"])
    # The second instrument is the last check: if its interval still straddles the line, rewash.
    if decision == "retest":
        decision = "hold"
    # Re-measuring the original coupon adds no cleanout round; the quarantine bin stays sealed as-is.
    record = conn.execute(
        """
        INSERT INTO coupon_retests(coupon_serial,changeover_code,instrument,reading_delta,color_delta_error,
            delta_low,delta_high,probability,probability_low,probability_high,threshold,decision,
            training_count,training_digest,retested_by)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
        RETURNING *
        """,
        (body.coupon_serial, code, body.instrument, body.reading_delta, body.color_delta_error,
         bounds["delta_low"], bounds["delta_high"], bounds["probability"], bounds["probability_low"],
         bounds["probability_high"], CONTAMINATION_THRESHOLD, decision, len(rows),
         bounds["training_digest"], actor),
    ).fetchone()
    conn.execute(
        "UPDATE color_changeovers SET phase=%s WHERE code=%s",
        (Phase.HELD if decision == "hold" else Phase.RELEASE_READY, code),
    )
    return {"decision": decision, "retest": record}
