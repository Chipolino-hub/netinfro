-- Список для форм. При переносе устройства подпись меняется вместе с местом.
-- Показываем помещение или здание, без номера стойки, адресов и серийного номера.
CREATE VIEW report.v_device_choices WITH (security_barrier=true) AS
 SELECT d.id, d.inventory_number,
        concat(d.name, ' ', d.manufacturer, ' ', d.model, ' — ', room.name)::core.required_text AS name
 FROM core.v_device_inventory d
 JOIN core.locations room ON room.id = coalesce(d.ancestors[2], d.ancestors[1])
 WHERE d.lifecycle_status <> 'retired'
   AND (session_user IN ('netinfra_migrator', 'postgres') OR EXISTS (SELECT FROM api.session_user_info()));

CREATE OR REPLACE VIEW report.v_employee_devices WITH (security_barrier=true) AS
 SELECT id, inventory_number, name FROM report.v_device_choices
 WHERE EXISTS (SELECT FROM api.session_user_info() WHERE role_code='employee');

GRANT SELECT ON report.v_device_choices TO netinfra_runtime;
