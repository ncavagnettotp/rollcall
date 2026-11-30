-- Staff accounts, sessions, failed sign-ins, the shop's setting and the history of account and
-- setting changes. See openspec/changes/add-accounts/design.md, decision 2.
-- Times come from the database clock and are stored with their zone (shown in the shop's zone).

CREATE TABLE staff_accounts (
    id                   bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    -- Shown beside every change the person makes. Trimmed, 1 to 80 characters.
    name                 text NOT NULL
                         CHECK (name = btrim(name) AND char_length(name) BETWEEN 1 AND 80),
    -- Lowercase: letters, digits, dots and dashes, starting with a letter or digit, 2 to 40.
    -- Stored lowercase, so the unique constraint also refuses names differing only in case.
    username             text NOT NULL UNIQUE
                         CHECK (username ~ '^[a-z0-9][a-z0-9.-]{1,39}$'),
    password_hash        text NOT NULL,  -- argon2id; never the password itself
    is_admin             boolean NOT NULL,
    active               boolean NOT NULL DEFAULT true,  -- false: turned off, can't sign in
    must_change_password boolean NOT NULL,  -- still on a temporary password
    version              integer NOT NULL DEFAULT 1 CHECK (version >= 1),
    created_at           timestamptz NOT NULL DEFAULT now(),
    changed_at           timestamptz NOT NULL DEFAULT now(),
    -- Who last changed the account; null for the first admin, who made their own on setup.
    changed_by           bigint REFERENCES staff_accounts (id),
    last_signed_in_at    timestamptz
);

-- One row per signed-in browser. The cookie holds a random token; only its SHA-256 is kept.
CREATE TABLE sessions (
    token_hash   bytea PRIMARY KEY CHECK (octet_length(token_hash) = 32),
    account_id   bigint NOT NULL REFERENCES staff_accounts (id),
    created_at   timestamptz NOT NULL DEFAULT now(),
    flash        jsonb,  -- a message shown once on the next page, then cleared
    -- Set when an admin ends the session; the browser is told why on its next request.
    ended_reason text CHECK (ended_reason IN ('turned-off', 'password-reset'))
);
CREATE INDEX sessions_account_id ON sessions (account_id);

-- Failed sign-ins by username as typed (lowercased), whether or not the account exists.
CREATE TABLE sign_in_failures (
    id       bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    username text NOT NULL,
    at       timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX sign_in_failures_username_at ON sign_in_failures (username, at);

-- The shop's settings: exactly one row.
CREATE TABLE shop_settings (
    id              integer PRIMARY KEY DEFAULT 1 CHECK (id = 1),
    -- A set in the shop longer than this many months is "in too long".
    too_long_months integer NOT NULL DEFAULT 6 CHECK (too_long_months BETWEEN 1 AND 36),
    version         integer NOT NULL DEFAULT 1 CHECK (version >= 1),
    changed_at      timestamptz NOT NULL DEFAULT now(),
    changed_by      bigint REFERENCES staff_accounts (id)  -- null until an admin first saves
);
INSERT INTO shop_settings DEFAULT VALUES;

-- Every account and setting change: what, to which account, by whom, when. Append-only.
CREATE TABLE admin_history (
    id            bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    at            timestamptz NOT NULL DEFAULT now(),
    by_account_id bigint NOT NULL REFERENCES staff_accounts (id),
    account_id    bigint REFERENCES staff_accounts (id),  -- null for a setting change
    action        text NOT NULL CHECK (action IN (
                      'first_admin', 'account_created', 'password_reset', 'password_chosen',
                      'made_admin', 'made_staff', 'turned_off', 'turned_on', 'setting_changed')),
    detail        jsonb NOT NULL DEFAULT '{}',  -- e.g. {"from": 6, "to": 8}
    CHECK ((action = 'setting_changed') = (account_id IS NULL))
);
CREATE INDEX admin_history_account_id ON admin_history (account_id);

CREATE FUNCTION admin_history_append_only() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'admin_history is append-only: records can not be changed or deleted';
END;
$$;

CREATE TRIGGER admin_history_no_update_or_delete
    BEFORE UPDATE OR DELETE ON admin_history
    FOR EACH ROW EXECUTE FUNCTION admin_history_append_only();

CREATE TRIGGER admin_history_no_truncate
    BEFORE TRUNCATE ON admin_history
    FOR EACH STATEMENT EXECUTE FUNCTION admin_history_append_only();
