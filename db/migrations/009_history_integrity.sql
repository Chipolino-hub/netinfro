CREATE OR REPLACE FUNCTION core.check_request() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF EXISTS(SELECT FROM core.devices WHERE id=NEW.device_id AND lifecycle_status='retired') THEN RAISE EXCEPTION 'Устройство списано.'; END IF;
 IF NEW.assigned_to IS NOT NULL AND NOT core.is_staff(NEW.assigned_to) THEN RAISE EXCEPTION 'Выберите действующего исполнителя.'; END IF;
 IF TG_OP='INSERT' THEN
   IF NEW.status<>'new' THEN RAISE EXCEPTION 'Начальный статус заявки — новая.'; END IF;
 ELSE
   IF NEW.device_id<>OLD.device_id OR OLD.status IN ('closed','cancelled') THEN RAISE EXCEPTION 'Заявка недоступна для этого изменения.'; END IF;
   IF NEW.status<>OLD.status AND NOT ((OLD.status='new' AND NEW.status IN ('in_progress','cancelled'))
     OR (OLD.status='in_progress' AND NEW.status IN ('waiting','closed','cancelled'))
     OR (OLD.status='waiting' AND NEW.status IN ('in_progress','cancelled'))) THEN RAISE EXCEPTION 'Недопустимый переход статуса заявки.'; END IF;
   IF NEW.status='waiting' AND OLD.status<>'waiting'
      AND coalesce(current_setting('netinfra.comment',true),'') !~ '[^[:space:]]' THEN
     RAISE EXCEPTION 'Укажите причину ожидания.';
   END IF;
   NEW.row_version=OLD.row_version+1;
 END IF;
 IF NEW.status IN ('in_progress','waiting') AND NEW.assigned_to IS NULL THEN RAISE EXCEPTION 'Сначала назначьте исполнителя.'; END IF;
 IF NEW.status='closed' AND NOT EXISTS(SELECT FROM core.work_logs WHERE request_id=NEW.id) THEN RAISE EXCEPTION 'Для закрытия нужна запись выполненной работы.'; END IF;
 RETURN NEW;
END $$;

CREATE OR REPLACE VIEW core.v_device_history AS
 SELECT h.*,h.entity_id AS device_id FROM core.v_history h WHERE h.entity_type='devices'
 UNION ALL SELECT h.*,i.device_id FROM core.v_history h JOIN core.interfaces i ON h.entity_type='interfaces' AND i.id=h.entity_id
 UNION ALL SELECT h.*,r.device_id FROM core.v_history h JOIN core.service_requests r ON h.entity_type='service_requests' AND r.id=h.entity_id
 UNION ALL SELECT h.*,r.device_id FROM core.v_history h JOIN core.work_logs w ON h.entity_type='work_logs' AND w.id=h.entity_id JOIN core.service_requests r ON r.id=w.request_id
 -- A plan can move before launch. Its history belongs to the device at the time of each event.
 UNION ALL SELECT h.*,at_event.device_id FROM core.v_history h
 CROSS JOIN LATERAL (
   SELECT c.new_value::bigint AS device_id FROM audit.events e
   JOIN audit.changes c ON c.event_id=e.id AND c.field_name='device_id'
   WHERE e.entity_type='maintenance_tasks' AND e.entity_id=h.entity_id AND e.id<=h.id
   ORDER BY e.id DESC LIMIT 1
 ) at_event WHERE h.entity_type IN ('maintenance_tasks','maintenance_requests')
 -- The transfer itself is visible on both device cards.
 UNION ALL SELECT h.*,(h.changes->'device_id'->>0)::bigint FROM core.v_history h
 WHERE h.entity_type='maintenance_tasks' AND h.changes->'device_id'->>0 IS NOT NULL
 UNION ALL SELECT h.*,i.device_id FROM core.v_history h JOIN core.interfaces i ON
    (h.entity_type='network_links' AND i.id IN (coalesce(h.changes->'port_1'->>1,h.changes->'port_1'->>0)::bigint,coalesce(h.changes->'port_2'->>1,h.changes->'port_2'->>0)::bigint))
 OR (h.entity_type='ip_assignments' AND i.id=coalesce(h.changes->'interface_id'->>1,h.changes->'interface_id'->>0)::bigint);
