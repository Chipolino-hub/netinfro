-- required_text used to reject only strings trimmed of ordinary spaces.
ALTER DOMAIN core.required_text ADD CONSTRAINT required_text_has_content
 CHECK (VALUE ~ '[^[:space:]]');

CREATE FUNCTION api.bind_session(token text) RETURNS void LANGUAGE plpgsql
SET search_path=pg_catalog,pg_temp AS $$
BEGIN
 PERFORM set_config('netinfra.session_token',token,true);
 IF NOT EXISTS(SELECT FROM api.session_user_info()) THEN
   RAISE EXCEPTION 'Сеанс завершён. Войдите снова.' USING ERRCODE='28000';
 END IF;
END $$;
GRANT EXECUTE ON FUNCTION api.bind_session(text) TO netinfra_runtime;

-- A retry must compare the original submission, even after triage or retirement.
-- The insert audit contains the original optional deadline and priority.
CREATE FUNCTION core.submit_request(actor bigint, data jsonb, kind text, initial_priority text,
                                    deadline timestamptz) RETURNS bigint LANGUAGE plpgsql AS $$
DECLARE
 submission uuid := (data->>'submission_key')::uuid;
 device bigint := (data->>'device_id')::bigint;
 previous core.service_requests;
 original_priority text;
 original_due timestamptz;
 result bigint;
BEGIN
 SELECT * INTO previous FROM core.service_requests WHERE submission_key=submission;
 IF FOUND THEN
   SELECT p.new_value,d.new_value::timestamptz INTO original_priority,original_due
   FROM audit.events e
   LEFT JOIN audit.changes p ON p.event_id=e.id AND p.field_name='priority'
   LEFT JOIN audit.changes d ON d.event_id=e.id AND d.field_name='due_at'
   WHERE e.entity_type='service_requests' AND e.entity_id=previous.id AND e.action='INSERT';
   IF FOUND AND previous.created_by=actor AND previous.device_id=device AND previous.request_type=kind
      AND previous.title=data->>'title' AND previous.description=data->>'description'
      AND original_priority IS NOT DISTINCT FROM initial_priority AND original_due IS NOT DISTINCT FROM deadline THEN
     RETURN previous.id;
   END IF;
   RAISE EXCEPTION 'Ключ отправки уже использован для другой заявки.';
 END IF;
 INSERT INTO core.service_requests(device_id,request_type,title,description,priority,due_at,submission_key,created_by)
 VALUES(device,kind,data->>'title',data->>'description',initial_priority,deadline,submission,actor)
 ON CONFLICT(submission_key) DO NOTHING RETURNING id INTO result;
 IF result IS NULL THEN
   RAISE EXCEPTION 'Повторите транзакцию регистрации заявки.' USING ERRCODE='40001';
 END IF;
 RETURN result;
END $$;

CREATE OR REPLACE PROCEDURE api.create_request(actor bigint,data jsonb,INOUT object_id bigint)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
 PERFORM core.begin_action(actor,false,data->>'reason');
 IF data->>'priority' IS NULL THEN RAISE EXCEPTION 'Укажите приоритет заявки.'; END IF;
 object_id := core.submit_request(actor,data,data->>'request_type',data->>'priority',(data->>'due_at')::timestamptz);
END $$;

CREATE OR REPLACE PROCEDURE api.report_fault(actor bigint,data jsonb,INOUT object_id bigint)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
 IF NOT EXISTS(SELECT FROM api.session_user_info() WHERE id=actor AND role_code='employee') THEN
   RAISE EXCEPTION 'Недостаточно прав.' USING ERRCODE='42501';
 END IF;
 IF current_setting('transaction_isolation')<>'serializable' THEN RAISE EXCEPTION 'Для изменения требуется SERIALIZABLE.'; END IF;
 PERFORM set_config('netinfra.actor',actor::text,true),set_config('netinfra.operation',gen_random_uuid()::text,true),
         set_config('netinfra.comment','',true);
 object_id := core.submit_request(actor,data,'fault',NULL,NULL);
END $$;

-- Once a plan is launched its original responsible person is historical.
-- The linked open request, if any, has its own current assignee.
CREATE OR REPLACE FUNCTION core.check_user() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF NOT EXISTS (SELECT FROM core.app_users WHERE is_active AND role_code='admin') THEN
   RAISE EXCEPTION 'Нужен хотя бы один активный администратор.';
 END IF;
 IF NOT core.is_staff(NEW.id) AND (
   EXISTS(SELECT FROM core.service_requests WHERE assigned_to=NEW.id AND status IN ('new','waiting','in_progress')) OR
   EXISTS(SELECT FROM core.maintenance_tasks t WHERE t.responsible_user_id=NEW.id AND t.cancelled_at IS NULL
          AND NOT EXISTS(SELECT FROM core.maintenance_requests m WHERE m.task_id=t.id))
 ) THEN RAISE EXCEPTION 'Сначала передайте незавершённые заявки и планы другому исполнителю.'; END IF;
 IF NOT NEW.is_active AND EXISTS(SELECT FROM core.devices WHERE responsible_user_id=NEW.id AND lifecycle_status<>'retired') THEN
   RAISE EXCEPTION 'Сначала передайте оборудование другому ответственному.';
 END IF;
 RETURN NULL;
END $$;

CREATE OR REPLACE VIEW core.v_work AS
 SELECT w.*,r.device_id,d.inventory_number,u.full_name AS performer,r.row_version,
        r.status AS request_status,r.assigned_to
 FROM core.work_logs w JOIN core.service_requests r ON r.id=w.request_id
 JOIN core.devices d ON d.id=r.device_id JOIN core.app_users u ON u.id=w.performed_by;
CREATE OR REPLACE VIEW report.v_work WITH (security_barrier=true) AS
 SELECT * FROM core.v_work WHERE session_user IN ('netinfra_migrator','postgres')
 OR EXISTS(SELECT FROM api.session_user_info() WHERE role_code IN ('admin','engineer','observer'));
