"""Link the classifier decision to its exact coupon and isolation round.

The colorimeter carries a stated error, so each coupon is scored at both ends
of its delta interval. Only when both ends agree does screening settle; a split
interval sends the original coupon to a second instrument instead of guessing.
"""
from core.errors import DomainError
from domain.changeover_book import find_changeover
from domain.grade_policy import CONTAMINATION_THRESHOLD, Phase
from domain.risk_model import score_bounds

COUPON_QUERY = """
    SELECT c.*, i.purge_seconds, v.previous_color, v.target_color
    FROM check_coupons c JOIN powder_isolations i ON (i.changeover_code,i.round)=(c.changeover_code,c.round)
    JOIN color_changeovers v ON v.code=c.changeover_code
    WHERE c.serial=%s
"""
HISTORY_QUERY = """
    SELECT sample_id,previous_color,target_color,purge_seconds,specks,color_delta,residue_mg,contaminated
    FROM pigment_history ORDER BY sample_id
"""


def classify(probability_low, probability_high, threshold=CONTAMINATION_THRESHOLD):
    """Both ends at the line -> rewash; both ends below -> first article; else retest."""
    if min(probability_low, probability_high) >= threshold:
        return "hold"
    if max(probability_low, probability_high) < threshold:
        return "inspect"
    return "retest"


def load_coupon(conn, serial):
    coupon = conn.execute(COUPON_QUERY, (serial,)).fetchone()
    if coupon is None:
        raise DomainError(404, "Coupon not found")
    return coupon


def history(conn):
    return conn.execute(HISTORY_QUERY).fetchall()


def screen(conn, serial):
    coupon = load_coupon(conn, serial)
    change = find_changeover(conn, coupon["changeover_code"], lock=True)
    # A retried worker job finds its verdict already recorded and leaves it untouched.
    existing = conn.execute(
        "SELECT * FROM contamination_screens WHERE coupon_serial=%s", (serial,),
    ).fetchone()
    if existing is not None:
        return existing
    if change["cleanout_round"] != coupon["round"]:
        raise DomainError(409, "Coupon belongs to a round that is no longer screening")
    if change["phase"] != Phase.SCREENING:
        raise DomainError(409, "The coupon is no longer awaiting first screening")
    rows = history(conn)
    error = coupon["color_delta_error"]
    try:
        bounds = score_bounds(rows, coupon, error)
    except DomainError as failure:
        # Preserve the failed coupon and let the next cleanout round proceed.
        conn.execute("UPDATE color_changeovers SET phase='held' WHERE code=%s", (change["code"],))
        return {"coupon_serial": serial, "decision": "hold", "reason": failure.detail}
    decision = classify(bounds["probability_low"], bounds["probability_high"])
    verdict = conn.execute(
        """
        INSERT INTO contamination_screens(coupon_serial,probability,threshold,decision,training_count,
            training_digest,reading_delta,color_delta_error,delta_low,delta_high,
            probability_low,probability_high)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
        RETURNING *
        """,
        (serial, bounds["probability"], CONTAMINATION_THRESHOLD, decision, len(rows),
         bounds["training_digest"], coupon["color_delta"], error,
         bounds["delta_low"], bounds["delta_high"], bounds["probability_low"], bounds["probability_high"]),
    ).fetchone()
    conn.execute(
        "UPDATE color_changeovers SET phase=%s WHERE code=%s",
        ({"hold": Phase.HELD, "inspect": Phase.RELEASE_READY, "retest": Phase.RETEST}[decision], change["code"]),
    )
    return verdict
