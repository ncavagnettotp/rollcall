-- Uploaded invoice PDFs and the stays they were attached to. See
-- openspec/changes/add-pdf-prefill/design.md, decision 2. The file itself is kept on disk under
-- DATA_DIR/invoices/ by its sha256 (decision 4); this row is what was read from it.

-- Similar customer names (decision 6). A trusted extension: the database owner may create it.
CREATE EXTENSION IF NOT EXISTS pg_trgm;

CREATE TABLE invoices (
    id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    sha256      text NOT NULL UNIQUE CHECK (sha256 ~ '^[0-9a-f]{64}$'),
    filename    text NOT NULL CHECK (filename <> '' AND char_length(filename) <= 200),
    size_bytes  integer NOT NULL CHECK (size_bytes > 0),
    pages       integer NOT NULL CHECK (pages BETWEEN 1 AND 50),
    read_values jsonb NOT NULL,             -- what reading.py found
    reader      integer NOT NULL,           -- version of reading.py that produced read_values
    uploaded_at timestamptz NOT NULL DEFAULT now(),
    uploaded_by bigint NOT NULL REFERENCES staff_accounts (id)  -- the first uploader
);

-- One invoice can be attached to several stays (two sets from one visit, or "Save anyway").
ALTER TABLE stays ADD COLUMN invoice_id bigint REFERENCES invoices (id);
CREATE INDEX stays_invoice_id ON stays (invoice_id) WHERE invoice_id IS NOT NULL;
