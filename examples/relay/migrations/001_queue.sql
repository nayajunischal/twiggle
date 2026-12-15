CREATE TABLE tickets (
    id integer GENERATED ALWAYS AS IDENTITY (START WITH 4101) PRIMARY KEY,
    customer text NOT NULL CHECK (length(trim(customer)) BETWEEN 1 AND 64),
    subject text NOT NULL CHECK (length(trim(subject)) BETWEEN 1 AND 140),
    urgent boolean NOT NULL DEFAULT false,
    resolved boolean NOT NULL DEFAULT false,
    version integer NOT NULL DEFAULT 1
);

INSERT INTO tickets (customer, subject, urgent) VALUES
    ('Atlas Books', 'Invoice still shows the previous address', false),
    ('Paper Lane', 'Add a second billing contact', false),
    ('North Pier', 'New teammates cannot accept invites', true),
    ('Parkside Studio', 'Export last month’s activity', false),
    ('Forma Supply', 'Weekly report arrived twice', false),
    ('Kite Workshop', 'Checkout freezes after payment', true);

UPDATE tickets SET resolved = true WHERE customer = 'Paper Lane';
