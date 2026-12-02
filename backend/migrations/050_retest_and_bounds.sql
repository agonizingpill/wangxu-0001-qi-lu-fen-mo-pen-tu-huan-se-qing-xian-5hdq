ALTER TABLE color_changeovers DROP CONSTRAINT color_changeovers_phase_check;
ALTER TABLE color_changeovers ADD CONSTRAINT color_changeovers_phase_check
    CHECK (phase IN ('planned', 'isolated', 'screening', 'retest', 'held', 'release_ready', 'released'));

-- Record the error of the instrument that produced each coupon reading.
ALTER TABLE check_coupons ADD COLUMN color_delta_error double precision NOT NULL DEFAULT 0.10
    CHECK (color_delta_error BETWEEN 0 AND 5);

ALTER TABLE contamination_screens ADD COLUMN reading_delta double precision
    CHECK (reading_delta IS NULL OR reading_delta BETWEEN 0 AND 20);
ALTER TABLE contamination_screens ADD COLUMN color_delta_error double precision
    CHECK (color_delta_error IS NULL OR color_delta_error >= 0);
ALTER TABLE contamination_screens ADD COLUMN delta_low double precision
    CHECK (delta_low IS NULL OR delta_low >= 0);
ALTER TABLE contamination_screens ADD COLUMN delta_high double precision
    CHECK (delta_high IS NULL OR delta_high >= 0);
ALTER TABLE contamination_screens ADD COLUMN probability_low double precision
    CHECK (probability_low IS NULL OR probability_low BETWEEN 0 AND 1);
ALTER TABLE contamination_screens ADD COLUMN probability_high double precision
    CHECK (probability_high IS NULL OR probability_high BETWEEN 0 AND 1);
ALTER TABLE contamination_screens DROP CONSTRAINT contamination_screens_decision_check;
ALTER TABLE contamination_screens ADD CONSTRAINT contamination_screens_decision_check
    CHECK (decision IN ('hold', 'inspect', 'retest'));

-- One retest per coupon. The same original coupon is re-measured on a second
-- instrument; no new round or isolation bin is created.
CREATE TABLE coupon_retests (
    coupon_serial text PRIMARY KEY REFERENCES check_coupons(serial),
    changeover_code text NOT NULL,
    instrument text NOT NULL CHECK (length(btrim(instrument)) BETWEEN 2 AND 80),
    reading_delta double precision NOT NULL CHECK (reading_delta BETWEEN 0 AND 20),
    color_delta_error double precision NOT NULL CHECK (color_delta_error BETWEEN 0 AND 5),
    delta_low double precision NOT NULL CHECK (delta_low >= 0),
    delta_high double precision NOT NULL CHECK (delta_high >= 0),
    probability double precision NOT NULL CHECK (probability BETWEEN 0 AND 1),
    probability_low double precision NOT NULL CHECK (probability_low BETWEEN 0 AND 1),
    probability_high double precision NOT NULL CHECK (probability_high BETWEEN 0 AND 1),
    threshold double precision NOT NULL CHECK (threshold BETWEEN 0 AND 1),
    decision text NOT NULL CHECK (decision IN ('hold', 'inspect')),
    training_count integer NOT NULL CHECK (training_count >= 24),
    training_digest text NOT NULL CHECK (length(training_digest) = 64),
    retested_by text NOT NULL,
    retested_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (coupon_serial, changeover_code) REFERENCES check_coupons(serial, changeover_code)
);
CREATE INDEX coupon_retests_changeover ON coupon_retests(changeover_code);
