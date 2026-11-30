-- Customers, their tire sets, each set's stays in the shop, and the history of every change to
-- them. See openspec/changes/add-customers-and-tire-inventory/design.md, decisions 2 and 3.
-- A set's status is not stored: archived when archived_at is set, in the shop while it has an
-- open stay, otherwise out.

-- One guard for every history table: history is append-only.
CREATE FUNCTION history_append_only() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION '% is append-only: records can not be changed or deleted', TG_TABLE_NAME;
END;
$$;

-- admin_history (0001) now uses the shared guard; its own function goes.
DROP TRIGGER admin_history_no_update_or_delete ON admin_history;
DROP TRIGGER admin_history_no_truncate ON admin_history;
DROP FUNCTION admin_history_append_only();
CREATE TRIGGER admin_history_no_update_or_delete
    BEFORE UPDATE OR DELETE ON admin_history
    FOR EACH ROW EXECUTE FUNCTION history_append_only();
CREATE TRIGGER admin_history_no_truncate
    BEFORE TRUNCATE ON admin_history
    FOR EACH STATEMENT EXECUTE FUNCTION history_append_only();

CREATE TABLE customers (
    id           bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    -- Trimmed, 1 to 80 characters.
    first_name   text NOT NULL
                 CHECK (first_name = btrim(first_name) AND char_length(first_name) BETWEEN 1 AND 80),
    last_name    text NOT NULL
                 CHECK (last_name = btrim(last_name) AND char_length(last_name) BETWEEN 1 AND 80),
    -- At least one, each as shown: (555) 014-2271.
    phones       text[] NOT NULL CHECK (cardinality(phones) >= 1),
    -- The digits of every phone, space-separated, written with each save: for search.
    phone_digits text NOT NULL,
    email        text CHECK (email <> ''),  -- null when not given
    notes        text CHECK (notes <> '' AND char_length(notes) <= 2000),
    archived_at  timestamptz,
    version      integer NOT NULL DEFAULT 1 CHECK (version >= 1),
    created_at   timestamptz NOT NULL DEFAULT now(),
    created_by   bigint NOT NULL REFERENCES staff_accounts (id),
    changed_at   timestamptz NOT NULL DEFAULT now(),
    changed_by   bigint NOT NULL REFERENCES staff_accounts (id)
);

CREATE TABLE tire_sets (
    id                bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    customer_id       bigint NOT NULL REFERENCES customers (id),
    -- Standard forms: 225/60R17, LT265/70R17, 35x12.50R20. Rear only when staggered.
    front_size        text NOT NULL CHECK (front_size <> ''),
    rear_size         text CHECK (rear_size <> ''),
    -- The digits of both sizes, space-separated, written with each save: for search.
    size_digits       text NOT NULL,
    brand_model       text CHECK (brand_model <> ''),
    on_wheels         boolean NOT NULL,  -- false: tires only
    wheel_description text CHECK (wheel_description <> ''),
    season            text CHECK (season IN ('summer', 'winter', 'all_season')),
    -- Unknown is its own answer, never "no".
    lug_nuts          text NOT NULL DEFAULT 'unknown' CHECK (lug_nuts IN ('unknown', 'yes', 'no')),
    center_caps       text NOT NULL DEFAULT 'unknown'
                      CHECK (center_caps IN ('unknown', 'yes', 'no')),
    centering_rings   text NOT NULL DEFAULT 'unknown'
                      CHECK (centering_rings IN ('unknown', 'yes', 'no')),
    tpms_sensors      text NOT NULL DEFAULT 'unknown'
                      CHECK (tpms_sensors IN ('unknown', 'yes', 'no')),
    vehicle           text CHECK (vehicle <> ''),  -- year make model, as text
    vin               text CHECK (vin ~ '^[A-Z0-9]{17}$'),
    plate             text CHECK (plate <> ''),
    notes             text CHECK (notes <> '' AND char_length(notes) <= 2000),
    archived_at       timestamptz,
    version           integer NOT NULL DEFAULT 1 CHECK (version >= 1),
    created_at        timestamptz NOT NULL DEFAULT now(),
    created_by        bigint NOT NULL REFERENCES staff_accounts (id),
    changed_at        timestamptz NOT NULL DEFAULT now(),
    changed_by        bigint NOT NULL REFERENCES staff_accounts (id)
);
CREATE INDEX tire_sets_customer_id ON tire_sets (customer_id);

-- One visit to the shop: checked in, and checked out unless it is the current stay.
CREATE TABLE stays (
    id             bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    tire_set_id    bigint NOT NULL REFERENCES tire_sets (id),
    checked_in_on  date NOT NULL,
    ro_number      text CHECK (ro_number <> ''),
    location       text CHECK (location <> ''),
    checked_out_on date CHECK (checked_out_on >= checked_in_on),  -- null while in the shop
    checked_in_at  timestamptz NOT NULL DEFAULT now(),
    checked_in_by  bigint NOT NULL REFERENCES staff_accounts (id),
    checked_out_at timestamptz,
    checked_out_by bigint REFERENCES staff_accounts (id),
    CHECK ((checked_out_on IS NULL) = (checked_out_at IS NULL)
           AND (checked_out_on IS NULL) = (checked_out_by IS NULL))
);
-- A set is never in the shop twice at once, whatever the code does.
CREATE UNIQUE INDEX stays_one_open_per_set ON stays (tire_set_id) WHERE checked_out_on IS NULL;
CREATE INDEX stays_tire_set_id ON stays (tire_set_id);

-- Every change to a customer or tire set: what, by whom, when. Append-only.
CREATE TABLE inventory_history (
    id            bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    at            timestamptz NOT NULL DEFAULT now(),
    by_account_id bigint NOT NULL REFERENCES staff_accounts (id),
    customer_id   bigint NOT NULL REFERENCES customers (id),
    tire_set_id   bigint REFERENCES tire_sets (id),  -- null for a change to the customer
    action        text NOT NULL CHECK (action IN (
                      'customer_added', 'customer_changed', 'customer_archived',
                      'customer_restored', 'set_added', 'set_changed', 'checked_in',
                      'checked_out', 'set_archived', 'set_restored')),
    -- e.g. {"field": "phones", "from": [...], "to": [...]} or {"location": "Rack B3"}
    detail        jsonb NOT NULL DEFAULT '{}',
    CHECK ((action LIKE 'customer\_%') = (tire_set_id IS NULL))
);
CREATE INDEX inventory_history_customer_at ON inventory_history (customer_id, at DESC);
CREATE INDEX inventory_history_tire_set_at ON inventory_history (tire_set_id, at DESC);

CREATE TRIGGER inventory_history_no_update_or_delete
    BEFORE UPDATE OR DELETE ON inventory_history
    FOR EACH ROW EXECUTE FUNCTION history_append_only();
CREATE TRIGGER inventory_history_no_truncate
    BEFORE TRUNCATE ON inventory_history
    FOR EACH STATEMENT EXECUTE FUNCTION history_append_only();
