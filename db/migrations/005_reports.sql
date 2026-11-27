CREATE VIEW report.v_users AS SELECT id,username,full_name,role_code,is_active FROM core.app_users;
CREATE VIEW report.v_manufacturers AS SELECT * FROM core.manufacturers;
CREATE VIEW report.v_device_types AS SELECT * FROM core.device_types;
CREATE VIEW report.v_models AS SELECT m.*,f.name AS manufacturer,t.name AS device_type FROM core.device_models m
 JOIN core.manufacturers f ON f.id=m.manufacturer_id JOIN core.device_types t ON t.id=m.device_type_id;
CREATE VIEW report.v_device_inventory AS
 SELECT d.*, l.path AS location,l.ancestors,m.name AS model,m.manufacturer,m.device_type,m.device_type_id,u.full_name AS responsible
 FROM core.devices d JOIN report.v_locations l ON l.id=d.location_id JOIN report.v_models m ON m.id=d.model_id
 JOIN core.app_users u ON u.id=d.responsible_user_id;
CREATE VIEW report.v_interfaces AS
 SELECT i.*,d.inventory_number,d.lifecycle_status, concat(d.inventory_number,' · ',i.name) AS port_name,
   p.interface_id IS NULL AND i.kind='physical' AND NOT i.is_archived AND d.lifecycle_status IN ('in_service','maintenance') AS is_free
 FROM core.interfaces i JOIN core.devices d ON d.id=i.device_id LEFT JOIN core.link_ports p ON p.interface_id=i.id;
CREATE VIEW report.v_active_connections AS
 SELECT l.*,a.id AS port_a,b.id AS port_b,a.port_name AS endpoint_a,b.port_name AS endpoint_b,a.device_id AS device_a,b.device_id AS device_b
 FROM core.network_links l JOIN core.link_ports pa ON pa.link_id=l.id AND pa.side=1 JOIN core.link_ports pb ON pb.link_id=l.id AND pb.side=2
 JOIN report.v_interfaces a ON a.id=pa.interface_id JOIN report.v_interfaces b ON b.id=pb.interface_id;
CREATE VIEW report.v_subnets AS SELECT * FROM core.subnets;
CREATE VIEW report.v_ip_assignments AS
 SELECT a.*,s.network,s.name AS subnet,i.device_id,i.port_name FROM core.ip_assignments a JOIN core.subnets s ON s.id=a.subnet_id JOIN report.v_interfaces i ON i.id=a.interface_id;
CREATE VIEW report.v_request_list AS
 SELECT r.*,d.inventory_number,u.full_name AS assignee, r.status IN ('new','waiting','in_progress') AS is_open,
 coalesce(r.due_at<now() AND r.status IN ('new','waiting','in_progress'),false) AS overdue,
 r.closed_at-r.created_at AS closing_time,coalesce(w.minutes,0) AS minutes
 FROM core.service_requests r JOIN core.devices d ON d.id=r.device_id LEFT JOIN core.app_users u ON u.id=r.assigned_to
 LEFT JOIN (SELECT request_id,sum(duration_minutes) AS minutes FROM core.work_logs GROUP BY request_id) w ON w.request_id=r.id;
CREATE VIEW report.v_work AS
 SELECT w.*,r.device_id,d.inventory_number,u.full_name AS performer,r.row_version FROM core.work_logs w
 JOIN core.service_requests r ON r.id=w.request_id JOIN core.devices d ON d.id=r.device_id JOIN core.app_users u ON u.id=w.performed_by;
CREATE VIEW report.v_maintenance_schedule AS
 SELECT t.*,m.request_id,d.inventory_number,u.full_name AS responsible,
 CASE WHEN t.cancelled_at IS NOT NULL THEN 'cancelled' ELSE coalesce(r.status,'planned') END AS status,r.closed_at AS completed_at,
 (t.cancelled_at IS NULL AND t.planned_at<now() AND coalesce(r.status,'new') NOT IN ('closed','cancelled')) AS overdue
 FROM core.maintenance_tasks t JOIN core.devices d ON d.id=t.device_id JOIN core.app_users u ON u.id=t.responsible_user_id
 LEFT JOIN core.maintenance_requests m ON m.task_id=t.id LEFT JOIN core.service_requests r ON r.id=m.request_id;
CREATE VIEW report.v_device_service_summary AS
 SELECT d.id AS device_id,d.inventory_number,count(r.id) AS request_count,count(*) FILTER(WHERE r.is_open) AS open_count,
 count(*) FILTER(WHERE r.status='cancelled') AS cancelled_count, coalesce(sum(r.minutes),0) AS minutes
 FROM core.devices d LEFT JOIN report.v_request_list r ON r.device_id=d.id GROUP BY d.id;
CREATE VIEW report.v_history AS
 SELECT e.*,o.actor_id,u.full_name AS actor,coalesce(x.changes,'{}'::jsonb) AS changes FROM audit.events e
 JOIN audit.operations o USING(operation_id) JOIN core.app_users u ON u.id=o.actor_id
 LEFT JOIN (SELECT event_id,jsonb_object_agg(field_name,jsonb_build_array(old_value,new_value)) AS changes FROM audit.changes GROUP BY event_id) x ON x.event_id=e.id;
CREATE VIEW report.v_request_history AS
 SELECT h.*,r.id AS request_id FROM report.v_history h JOIN core.service_requests r ON h.entity_type='service_requests' AND h.entity_id=r.id
 UNION ALL SELECT h.*,w.request_id FROM report.v_history h JOIN core.work_logs w ON h.entity_type='work_logs' AND h.entity_id=w.id
 UNION ALL SELECT h.*,m.request_id FROM report.v_history h JOIN core.maintenance_requests m ON h.entity_type='maintenance_requests' AND m.task_id=h.entity_id;
CREATE VIEW report.v_device_history AS
 SELECT h.*,h.entity_id AS device_id FROM report.v_history h WHERE h.entity_type='devices'
 UNION ALL SELECT h.*,i.device_id FROM report.v_history h JOIN core.interfaces i ON h.entity_type='interfaces' AND i.id=h.entity_id
 UNION ALL SELECT h.*,r.device_id FROM report.v_history h JOIN core.service_requests r ON h.entity_type='service_requests' AND r.id=h.entity_id
 UNION ALL SELECT h.*,r.device_id FROM report.v_history h JOIN core.work_logs w ON h.entity_type='work_logs' AND w.id=h.entity_id JOIN core.service_requests r ON r.id=w.request_id
 UNION ALL SELECT h.*,t.device_id FROM report.v_history h JOIN core.maintenance_tasks t ON h.entity_type IN ('maintenance_tasks','maintenance_requests') AND t.id=h.entity_id
 UNION ALL SELECT h.*,i.device_id FROM report.v_history h JOIN core.interfaces i ON
    (h.entity_type='network_links' AND i.id IN (coalesce(h.changes->'port_1'->>1,h.changes->'port_1'->>0)::bigint,coalesce(h.changes->'port_2'->>1,h.changes->'port_2'->>0)::bigint))
 OR (h.entity_type='ip_assignments' AND i.id=coalesce(h.changes->'interface_id'->>1,h.changes->'interface_id'->>0)::bigint);
REVOKE ALL ON SCHEMA core, audit, api, report FROM PUBLIC;
GRANT USAGE ON SCHEMA api,report TO netinfra_runtime;
GRANT SELECT ON ALL TABLES IN SCHEMA report TO netinfra_runtime;
