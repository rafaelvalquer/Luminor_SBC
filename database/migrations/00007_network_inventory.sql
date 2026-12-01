-- +goose Up
INSERT INTO luminor.role_permissions (role_name, permission) VALUES
    ('admin', 'network:read'),
    ('operator', 'network:read');

-- +goose Down
DELETE FROM luminor.role_permissions
WHERE role_name IN ('admin', 'operator') AND permission = 'network:read';
