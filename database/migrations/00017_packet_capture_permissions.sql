-- +goose Up
ALTER TABLE luminor.audit_events ADD COLUMN packet_capture_id text
    CHECK (packet_capture_id ~ '^[a-f0-9]{32}$');

INSERT INTO luminor.role_permissions (role_name, permission) VALUES
    ('admin', 'packetcapture:read'),
    ('admin', 'packetcapture:start'),
    ('admin', 'packetcapture:stop'),
    ('admin', 'packetcapture:download'),
    ('admin', 'packetcapture:delete');

-- +goose Down
DELETE FROM luminor.role_permissions
WHERE permission IN (
    'packetcapture:read', 'packetcapture:start', 'packetcapture:stop',
    'packetcapture:download', 'packetcapture:delete', 'packetcapture:full'
);
ALTER TABLE luminor.audit_events DROP COLUMN packet_capture_id;
