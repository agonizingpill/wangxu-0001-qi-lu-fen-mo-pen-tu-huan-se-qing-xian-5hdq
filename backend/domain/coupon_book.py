"""Capture one check coupon per witnessed isolation round and schedule screening."""
from pydantic import BaseModel, Field

from core.errors import DomainError
from core.jobs import enqueue
from domain.changeover_book import find_changeover
from domain.grade_policy import COLOR_DELTA_ERROR, Phase, ShopCode


class CouponReading(BaseModel):
    serial: ShopCode
    specks: int = Field(ge=0, le=60)
    color_delta: float = Field(ge=0, le=20)
    color_delta_error: float = Field(default=COLOR_DELTA_ERROR, ge=0, le=5)
    residue_mg: float = Field(ge=0, le=1000)


def record_coupon(conn, code, body, actor):
    change = find_changeover(conn, code, lock=True)
    if change["phase"] != Phase.ISOLATED:
        raise DomainError(409, "A sealed quarantine witness for the current round is required")
    queued = enqueue(conn, "screen_coupon", {"serial": body.serial})
    coupon = conn.execute(
        """
        INSERT INTO check_coupons(serial,changeover_code,round,specks,color_delta,color_delta_error,
            residue_mg,taken_by,job_id)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)
        RETURNING *
        """,
        (body.serial, code, change["cleanout_round"], body.specks, body.color_delta, body.color_delta_error,
         body.residue_mg, actor, queued["id"]),
    ).fetchone()
    conn.execute("UPDATE color_changeovers SET phase='screening' WHERE code=%s", (code,))
    return {"coupon": coupon, "job": queued}


def evidence(conn, code):
    find_changeover(conn, code)
    return conn.execute(
        """
        SELECT i.round,i.quarantine_bin,i.recovered_grams,i.purge_seconds,i.wiped_by,
            c.serial AS coupon_serial,c.specks,c.color_delta,c.residue_mg,
            c.job_id,s.probability,s.threshold,s.decision,
            s.reading_delta,s.color_delta_error,s.delta_low,s.delta_high,
            s.probability_low,s.probability_high,
            r.instrument AS retest_instrument,r.reading_delta AS retest_reading_delta,
            r.color_delta_error AS retest_delta_error,r.delta_low AS retest_delta_low,
            r.delta_high AS retest_delta_high,r.probability AS retest_probability,
            r.probability_low AS retest_probability_low,r.probability_high AS retest_probability_high,
            r.decision AS retest_decision,r.retested_by
        FROM powder_isolations i LEFT JOIN check_coupons c
            ON c.changeover_code=i.changeover_code AND c.round=i.round
        LEFT JOIN contamination_screens s ON s.coupon_serial=c.serial
        LEFT JOIN coupon_retests r ON r.coupon_serial=c.serial
        WHERE i.changeover_code=%s ORDER BY i.round
        """,
        (code,),
    ).fetchall()
