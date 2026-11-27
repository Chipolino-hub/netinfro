CREATE PROCEDURE api.register_device(actor bigint, data jsonb, INOUT object_id bigint)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE
 role_name text := core.begin_action(actor,false,data->>'reason');
BEGIN
 IF data->>'lifecycle_status'='retired' THEN RAISE EXCEPTION 'Новое устройство нельзя сразу списать.'; END IF;
 INSERT INTO core.devices(inventory_number, serial_number, name, model_id, location_id, responsible_user_id, lifecycle_status, technical_condition, purchase_date, commissioned_date)
 VALUES (data->>'inventory_number', data->>'serial_number', data->>'name', (data->>'model_id')::bigint, (data->>'location_id')::bigint, (data->>'responsible_user_id')::bigint, data->>'lifecycle_status', data->>'technical_condition', (data->>'purchase_date')::date, (data->>'commissioned_date')::date) RETURNING id INTO object_id;
END $$;
GRANT EXECUTE ON PROCEDURE api.register_device(bigint,jsonb,bigint) TO netinfra_runtime;

CREATE PROCEDURE api.update_device(actor bigint, data jsonb, INOUT object_id bigint)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE
 role_name text := core.begin_action(actor,false,data->>'reason');
BEGIN
 PERFORM core.checked_version((SELECT row_version FROM core.devices WHERE id=object_id FOR UPDATE),(data->>'expected_version')::bigint);
 UPDATE core.devices SET inventory_number=data->>'inventory_number',
   serial_number=data->>'serial_number',
   name=data->>'name',
   model_id=(data->>'model_id')::bigint,
   responsible_user_id=(data->>'responsible_user_id')::bigint,
   purchase_date=(data->>'purchase_date')::date,
   commissioned_date=(data->>'commissioned_date')::date WHERE id=object_id;
 IF NOT FOUND THEN RAISE EXCEPTION 'Запись не найдена.'; END IF;
END $$;
GRANT EXECUTE ON PROCEDURE api.update_device(bigint,jsonb,bigint) TO netinfra_runtime;

CREATE PROCEDURE api.move_device(actor bigint, data jsonb, INOUT object_id bigint)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE
 role_name text := core.begin_action(actor,false,data->>'reason');
BEGIN
 PERFORM core.checked_version((SELECT row_version FROM core.devices WHERE id=object_id FOR UPDATE),(data->>'expected_version')::bigint);
 UPDATE core.devices SET location_id=(data->>'location_id')::bigint WHERE id=object_id;
 IF NOT FOUND THEN RAISE EXCEPTION 'Запись не найдена.'; END IF;
END $$;
GRANT EXECUTE ON PROCEDURE api.move_device(bigint,jsonb,bigint) TO netinfra_runtime;

CREATE PROCEDURE api.set_device_condition(actor bigint, data jsonb, INOUT object_id bigint)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE
 role_name text := core.begin_action(actor,false,data->>'reason');
BEGIN
 PERFORM core.checked_version((SELECT row_version FROM core.devices WHERE id=object_id FOR UPDATE),(data->>'expected_version')::bigint);
 UPDATE core.devices SET technical_condition=data->>'technical_condition' WHERE id=object_id;
 IF NOT FOUND THEN RAISE EXCEPTION 'Запись не найдена.'; END IF;
END $$;
GRANT EXECUTE ON PROCEDURE api.set_device_condition(bigint,jsonb,bigint) TO netinfra_runtime;

CREATE PROCEDURE api.set_device_lifecycle(actor bigint, data jsonb, INOUT object_id bigint)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE
 role_name text := core.begin_action(actor,false,data->>'reason');
BEGIN
 PERFORM core.checked_version((SELECT row_version FROM core.devices WHERE id=object_id FOR UPDATE),(data->>'expected_version')::bigint);
 IF data->>'lifecycle_status'='retired' THEN RAISE EXCEPTION 'Используйте операцию списания.'; END IF;
 UPDATE core.devices SET lifecycle_status=data->>'lifecycle_status' WHERE id=object_id;
 IF NOT FOUND THEN RAISE EXCEPTION 'Запись не найдена.'; END IF;
END $$;
GRANT EXECUTE ON PROCEDURE api.set_device_lifecycle(bigint,jsonb,bigint) TO netinfra_runtime;

CREATE PROCEDURE api.retire_device(actor bigint, data jsonb, INOUT object_id bigint)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE
 role_name text := core.begin_action(actor,true,data->>'reason');
BEGIN
 PERFORM core.checked_version((SELECT row_version FROM core.devices WHERE id=object_id FOR UPDATE),(data->>'expected_version')::bigint);
 UPDATE core.devices SET lifecycle_status='retired' WHERE id=object_id;
 IF NOT FOUND THEN RAISE EXCEPTION 'Запись не найдена.'; END IF;
END $$;
GRANT EXECUTE ON PROCEDURE api.retire_device(bigint,jsonb,bigint) TO netinfra_runtime;

CREATE PROCEDURE api.add_interface(actor bigint, data jsonb, INOUT object_id bigint)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE
 role_name text := core.begin_action(actor,false,data->>'reason');
BEGIN
 INSERT INTO core.interfaces(device_id, name, kind, connector_type, mac_address, speed_mbps)
 VALUES ((data->>'device_id')::bigint, data->>'name', data->>'kind', data->>'connector_type', (data->>'mac_address')::macaddr, (data->>'speed_mbps')::integer) RETURNING id INTO object_id;
END $$;
GRANT EXECUTE ON PROCEDURE api.add_interface(bigint,jsonb,bigint) TO netinfra_runtime;

CREATE PROCEDURE api.update_interface(actor bigint, data jsonb, INOUT object_id bigint)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE
 role_name text := core.begin_action(actor,false,data->>'reason');
BEGIN
 UPDATE core.interfaces SET name=data->>'name',
   kind=data->>'kind',
   connector_type=data->>'connector_type',
   mac_address=(data->>'mac_address')::macaddr,
   speed_mbps=(data->>'speed_mbps')::integer WHERE id=object_id;
 IF NOT FOUND THEN RAISE EXCEPTION 'Запись не найдена.'; END IF;
END $$;
GRANT EXECUTE ON PROCEDURE api.update_interface(bigint,jsonb,bigint) TO netinfra_runtime;

CREATE PROCEDURE api.archive_interface(actor bigint, data jsonb, INOUT object_id bigint)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE
 role_name text := core.begin_action(actor,false,data->>'reason');
BEGIN
 UPDATE core.interfaces SET is_archived=true WHERE id=object_id;
 IF NOT FOUND THEN RAISE EXCEPTION 'Запись не найдена.'; END IF;
END $$;
GRANT EXECUTE ON PROCEDURE api.archive_interface(bigint,jsonb,bigint) TO netinfra_runtime;

CREATE PROCEDURE api.connect_ports(actor bigint, data jsonb, INOUT object_id bigint)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE
 role_name text := core.begin_action(actor,false,data->>'reason');
BEGIN
 INSERT INTO core.network_links(label, medium, comment, created_by)
 VALUES (data->>'label', data->>'medium', data->>'comment', actor) RETURNING id INTO object_id;
 INSERT INTO core.link_ports(interface_id,link_id,side) VALUES ((data->>'port_a')::bigint,object_id,1),((data->>'port_b')::bigint,object_id,2);
 PERFORM audit.record('network_links',object_id,'INSERT','{}',core.link_snapshot(object_id));
END $$;
GRANT EXECUTE ON PROCEDURE api.connect_ports(bigint,jsonb,bigint) TO netinfra_runtime;

CREATE PROCEDURE api.disconnect_link(actor bigint, data jsonb, INOUT object_id bigint)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE
 role_name text := core.begin_action(actor,false,data->>'reason');
BEGIN
 IF NOT EXISTS(SELECT FROM core.network_links WHERE id=object_id FOR UPDATE) THEN RAISE EXCEPTION 'Соединение не найдено.'; END IF;
 PERFORM audit.record('network_links',object_id,'DELETE',core.link_snapshot(object_id),'{}');
 DELETE FROM core.network_links WHERE id=object_id;
END $$;
GRANT EXECUTE ON PROCEDURE api.disconnect_link(bigint,jsonb,bigint) TO netinfra_runtime;

CREATE PROCEDURE api.create_subnet(actor bigint, data jsonb, INOUT object_id bigint)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE
 role_name text := core.begin_action(actor,false,data->>'reason');
BEGIN
 INSERT INTO core.subnets(name, network, purpose)
 VALUES (data->>'name', (data->>'network')::cidr, data->>'purpose') RETURNING id INTO object_id;
END $$;
GRANT EXECUTE ON PROCEDURE api.create_subnet(bigint,jsonb,bigint) TO netinfra_runtime;

CREATE PROCEDURE api.update_subnet(actor bigint, data jsonb, INOUT object_id bigint)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE
 role_name text := core.begin_action(actor,false,data->>'reason');
BEGIN
 UPDATE core.subnets SET name=data->>'name',
   network=(data->>'network')::cidr,
   purpose=data->>'purpose' WHERE id=object_id;
 IF NOT FOUND THEN RAISE EXCEPTION 'Запись не найдена.'; END IF;
END $$;
GRANT EXECUTE ON PROCEDURE api.update_subnet(bigint,jsonb,bigint) TO netinfra_runtime;

CREATE PROCEDURE api.deactivate_subnet(actor bigint, data jsonb, INOUT object_id bigint)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE
 role_name text := core.begin_action(actor,false,data->>'reason');
BEGIN
 UPDATE core.subnets SET is_active=false WHERE id=object_id;
 IF NOT FOUND THEN RAISE EXCEPTION 'Запись не найдена.'; END IF;
END $$;
GRANT EXECUTE ON PROCEDURE api.deactivate_subnet(bigint,jsonb,bigint) TO netinfra_runtime;

CREATE PROCEDURE api.assign_ip(actor bigint, data jsonb, INOUT object_id bigint)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE
 role_name text := core.begin_action(actor,false,data->>'reason');
BEGIN
 INSERT INTO core.ip_assignments(address, subnet_id, interface_id, comment, assigned_by)
 VALUES ((data->>'address')::inet, (data->>'subnet_id')::bigint, (data->>'interface_id')::bigint, data->>'comment', actor) RETURNING id INTO object_id;
END $$;
GRANT EXECUTE ON PROCEDURE api.assign_ip(bigint,jsonb,bigint) TO netinfra_runtime;

CREATE PROCEDURE api.release_ip(actor bigint, data jsonb, INOUT object_id bigint)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE
 role_name text := core.begin_action(actor,false,data->>'reason');
BEGIN
 DELETE FROM core.ip_assignments WHERE id=object_id;
 IF NOT FOUND THEN RAISE EXCEPTION 'Назначение не найдено.'; END IF;
END $$;
GRANT EXECUTE ON PROCEDURE api.release_ip(bigint,jsonb,bigint) TO netinfra_runtime;

CREATE PROCEDURE api.create_request(actor bigint, data jsonb, INOUT object_id bigint)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE
 role_name text := core.begin_action(actor,false,data->>'reason');
BEGIN
 INSERT INTO core.service_requests(device_id, request_type, title, description, priority, due_at, submission_key, created_by)
 VALUES ((data->>'device_id')::bigint, data->>'request_type', data->>'title', data->>'description', data->>'priority', (data->>'due_at')::timestamptz, (data->>'submission_key')::uuid, actor) ON CONFLICT(submission_key) DO NOTHING RETURNING id INTO object_id;
 IF object_id IS NULL THEN
   SELECT id INTO object_id FROM core.service_requests WHERE submission_key=(data->>'submission_key')::uuid
    AND created_by=actor AND device_id=(data->>'device_id')::bigint AND request_type=data->>'request_type'
    AND title=data->>'title' AND description=data->>'description' AND priority=data->>'priority'
    AND due_at IS NOT DISTINCT FROM (data->>'due_at')::timestamptz;
   IF NOT FOUND THEN RAISE EXCEPTION 'Ключ формы уже использован с другими параметрами.'; END IF;
 END IF;
END $$;
GRANT EXECUTE ON PROCEDURE api.create_request(bigint,jsonb,bigint) TO netinfra_runtime;

CREATE PROCEDURE api.assign_request(actor bigint, data jsonb, INOUT object_id bigint)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE
 role_name text := core.begin_action(actor,true,data->>'reason');
 r core.service_requests;
BEGIN
 SELECT * INTO r FROM core.service_requests WHERE id=object_id FOR UPDATE;
 PERFORM core.checked_version(r.row_version,(data->>'expected_version')::bigint);
 UPDATE core.service_requests SET assigned_to=(data->>'assigned_to')::bigint WHERE id=object_id;
 IF NOT FOUND THEN RAISE EXCEPTION 'Запись не найдена.'; END IF;
END $$;
GRANT EXECUTE ON PROCEDURE api.assign_request(bigint,jsonb,bigint) TO netinfra_runtime;

CREATE PROCEDURE api.claim_request(actor bigint, data jsonb, INOUT object_id bigint)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE
 role_name text := core.begin_action(actor,false,data->>'reason');
 r core.service_requests;
BEGIN
 SELECT * INTO r FROM core.service_requests WHERE id=object_id FOR UPDATE;
 PERFORM core.checked_version(r.row_version,(data->>'expected_version')::bigint);
 IF r.assigned_to IS NOT NULL THEN RAISE EXCEPTION 'У заявки уже есть исполнитель.'; END IF;
 UPDATE core.service_requests SET assigned_to=actor WHERE id=object_id;
 IF NOT FOUND THEN RAISE EXCEPTION 'Запись не найдена.'; END IF;
END $$;
GRANT EXECUTE ON PROCEDURE api.claim_request(bigint,jsonb,bigint) TO netinfra_runtime;

CREATE PROCEDURE api.start_request(actor bigint, data jsonb, INOUT object_id bigint)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE
 role_name text := core.begin_action(actor,false,data->>'reason');
 r core.service_requests;
BEGIN
 SELECT * INTO r FROM core.service_requests WHERE id=object_id FOR UPDATE;
 PERFORM core.checked_version(r.row_version,(data->>'expected_version')::bigint);
 IF role_name<>'admin' AND r.assigned_to IS DISTINCT FROM actor THEN RAISE EXCEPTION 'Заявка назначена другому исполнителю.' USING ERRCODE='42501'; END IF;
 IF r.status<>'new' THEN RAISE EXCEPTION 'Недопустимый исходный статус заявки.'; END IF;
 UPDATE core.service_requests SET status='in_progress' WHERE id=object_id;
 IF NOT FOUND THEN RAISE EXCEPTION 'Запись не найдена.'; END IF;
END $$;
GRANT EXECUTE ON PROCEDURE api.start_request(bigint,jsonb,bigint) TO netinfra_runtime;

CREATE PROCEDURE api.pause_request(actor bigint, data jsonb, INOUT object_id bigint)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE
 role_name text := core.begin_action(actor,false,data->>'reason');
 r core.service_requests;
BEGIN
 SELECT * INTO r FROM core.service_requests WHERE id=object_id FOR UPDATE;
 PERFORM core.checked_version(r.row_version,(data->>'expected_version')::bigint);
 IF role_name<>'admin' AND r.assigned_to IS DISTINCT FROM actor THEN RAISE EXCEPTION 'Заявка назначена другому исполнителю.' USING ERRCODE='42501'; END IF;
 IF r.status<>'in_progress' THEN RAISE EXCEPTION 'Недопустимый исходный статус заявки.'; END IF;
 UPDATE core.service_requests SET status='waiting' WHERE id=object_id;
 IF NOT FOUND THEN RAISE EXCEPTION 'Запись не найдена.'; END IF;
END $$;
GRANT EXECUTE ON PROCEDURE api.pause_request(bigint,jsonb,bigint) TO netinfra_runtime;

CREATE PROCEDURE api.resume_request(actor bigint, data jsonb, INOUT object_id bigint)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE
 role_name text := core.begin_action(actor,false,data->>'reason');
 r core.service_requests;
BEGIN
 SELECT * INTO r FROM core.service_requests WHERE id=object_id FOR UPDATE;
 PERFORM core.checked_version(r.row_version,(data->>'expected_version')::bigint);
 IF role_name<>'admin' AND r.assigned_to IS DISTINCT FROM actor THEN RAISE EXCEPTION 'Заявка назначена другому исполнителю.' USING ERRCODE='42501'; END IF;
 IF r.status<>'waiting' THEN RAISE EXCEPTION 'Недопустимый исходный статус заявки.'; END IF;
 UPDATE core.service_requests SET status='in_progress' WHERE id=object_id;
 IF NOT FOUND THEN RAISE EXCEPTION 'Запись не найдена.'; END IF;
END $$;
GRANT EXECUTE ON PROCEDURE api.resume_request(bigint,jsonb,bigint) TO netinfra_runtime;

CREATE PROCEDURE api.close_request(actor bigint, data jsonb, INOUT object_id bigint)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE
 role_name text := core.begin_action(actor,false,data->>'reason');
 r core.service_requests;
BEGIN
 SELECT * INTO r FROM core.service_requests WHERE id=object_id FOR UPDATE;
 PERFORM core.checked_version(r.row_version,(data->>'expected_version')::bigint);
 IF role_name<>'admin' AND r.assigned_to IS DISTINCT FROM actor THEN RAISE EXCEPTION 'Заявка назначена другому исполнителю.' USING ERRCODE='42501'; END IF;
 IF r.status<>'in_progress' THEN RAISE EXCEPTION 'Недопустимый исходный статус заявки.'; END IF;
 UPDATE core.service_requests SET status='closed',
   closed_at=now(),
   resolution=data->>'resolution' WHERE id=object_id;
 IF NOT FOUND THEN RAISE EXCEPTION 'Запись не найдена.'; END IF;
END $$;
GRANT EXECUTE ON PROCEDURE api.close_request(bigint,jsonb,bigint) TO netinfra_runtime;

CREATE PROCEDURE api.cancel_request(actor bigint, data jsonb, INOUT object_id bigint)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE
 role_name text := core.begin_action(actor,false,data->>'reason');
 r core.service_requests;
BEGIN
 SELECT * INTO r FROM core.service_requests WHERE id=object_id FOR UPDATE;
 PERFORM core.checked_version(r.row_version,(data->>'expected_version')::bigint);
 IF role_name<>'admin' AND r.assigned_to IS DISTINCT FROM actor THEN RAISE EXCEPTION 'Заявка назначена другому исполнителю.' USING ERRCODE='42501'; END IF;
 UPDATE core.service_requests SET status='cancelled',
   cancellation_reason=data->>'reason' WHERE id=object_id;
 IF NOT FOUND THEN RAISE EXCEPTION 'Запись не найдена.'; END IF;
END $$;
GRANT EXECUTE ON PROCEDURE api.cancel_request(bigint,jsonb,bigint) TO netinfra_runtime;

CREATE PROCEDURE api.add_work_log(actor bigint, data jsonb, INOUT object_id bigint)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE
 role_name text := core.begin_action(actor,false,data->>'reason');
 r core.service_requests;
BEGIN
 SELECT * INTO r FROM core.service_requests WHERE id=(data->>'request_id')::bigint FOR UPDATE;
 PERFORM core.checked_version(r.row_version,(data->>'expected_version')::bigint);
 IF role_name<>'admin' AND r.assigned_to IS DISTINCT FROM actor THEN RAISE EXCEPTION 'Заявка назначена другому исполнителю.' USING ERRCODE='42501'; END IF;
 INSERT INTO core.work_logs(duration_minutes, description, result, request_id, performed_by)
 VALUES ((data->>'duration_minutes')::integer, data->>'description', data->>'result', r.id, actor) RETURNING id INTO object_id;
 UPDATE core.service_requests SET row_version=row_version+1 WHERE id=r.id;
END $$;
GRANT EXECUTE ON PROCEDURE api.add_work_log(bigint,jsonb,bigint) TO netinfra_runtime;

CREATE PROCEDURE api.update_work_log(actor bigint, data jsonb, INOUT object_id bigint)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE
 role_name text := core.begin_action(actor,false,data->>'reason');
 r core.service_requests;
BEGIN
 SELECT * INTO r FROM core.service_requests WHERE id=(SELECT request_id FROM core.work_logs WHERE id=object_id) FOR UPDATE;
 PERFORM core.checked_version(r.row_version,(data->>'expected_version')::bigint);
 IF role_name<>'admin' AND r.assigned_to IS DISTINCT FROM actor THEN RAISE EXCEPTION 'Заявка назначена другому исполнителю.' USING ERRCODE='42501'; END IF;
 UPDATE core.work_logs SET duration_minutes=(data->>'duration_minutes')::integer,
   description=data->>'description',
   result=data->>'result' WHERE id=object_id;
 IF NOT FOUND THEN RAISE EXCEPTION 'Запись не найдена.'; END IF;
 UPDATE core.service_requests SET row_version=row_version+1 WHERE id=r.id;
END $$;
GRANT EXECUTE ON PROCEDURE api.update_work_log(bigint,jsonb,bigint) TO netinfra_runtime;

CREATE PROCEDURE api.create_maintenance_task(actor bigint, data jsonb, INOUT object_id bigint)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE
 role_name text := core.begin_action(actor,false,data->>'reason');
BEGIN
 IF role_name<>'admin' AND (data->>'responsible_user_id')::bigint IS DISTINCT FROM actor THEN RAISE EXCEPTION 'Инженер планирует обслуживание для себя.' USING ERRCODE='42501'; END IF;
 INSERT INTO core.maintenance_tasks(device_id, work_type, description, planned_at, responsible_user_id, created_by)
 VALUES ((data->>'device_id')::bigint, data->>'work_type', data->>'description', (data->>'planned_at')::timestamptz, (data->>'responsible_user_id')::bigint, actor) RETURNING id INTO object_id;
END $$;
GRANT EXECUTE ON PROCEDURE api.create_maintenance_task(bigint,jsonb,bigint) TO netinfra_runtime;

CREATE PROCEDURE api.update_maintenance_task(actor bigint, data jsonb, INOUT object_id bigint)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE
 role_name text := core.begin_action(actor,false,data->>'reason');
 t core.maintenance_tasks;
BEGIN
 SELECT * INTO STRICT t FROM core.maintenance_tasks WHERE id=object_id FOR UPDATE;
 IF role_name<>'admin' AND t.responsible_user_id<>actor THEN RAISE EXCEPTION 'Задача назначена другому исполнителю.' USING ERRCODE='42501'; END IF;
 PERFORM core.checked_version((SELECT row_version FROM core.maintenance_tasks WHERE id=object_id FOR UPDATE),(data->>'expected_version')::bigint);
 IF role_name<>'admin' AND (data->>'responsible_user_id')::bigint IS DISTINCT FROM actor THEN RAISE EXCEPTION 'Инженер планирует обслуживание для себя.' USING ERRCODE='42501'; END IF;
 UPDATE core.maintenance_tasks SET device_id=(data->>'device_id')::bigint,
   work_type=data->>'work_type',
   description=data->>'description',
   planned_at=(data->>'planned_at')::timestamptz,
   responsible_user_id=(data->>'responsible_user_id')::bigint WHERE id=object_id;
 IF NOT FOUND THEN RAISE EXCEPTION 'Запись не найдена.'; END IF;
END $$;
GRANT EXECUTE ON PROCEDURE api.update_maintenance_task(bigint,jsonb,bigint) TO netinfra_runtime;

CREATE PROCEDURE api.cancel_maintenance_task(actor bigint, data jsonb, INOUT object_id bigint)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE
 role_name text := core.begin_action(actor,false,data->>'reason');
 t core.maintenance_tasks;
BEGIN
 SELECT * INTO STRICT t FROM core.maintenance_tasks WHERE id=object_id FOR UPDATE;
 IF role_name<>'admin' AND t.responsible_user_id<>actor THEN RAISE EXCEPTION 'Задача назначена другому исполнителю.' USING ERRCODE='42501'; END IF;
 PERFORM core.checked_version((SELECT row_version FROM core.maintenance_tasks WHERE id=object_id FOR UPDATE),(data->>'expected_version')::bigint);
 UPDATE core.maintenance_tasks SET cancelled_at=now(),
   cancellation_reason=data->>'reason' WHERE id=object_id;
 IF NOT FOUND THEN RAISE EXCEPTION 'Запись не найдена.'; END IF;
END $$;
GRANT EXECUTE ON PROCEDURE api.cancel_maintenance_task(bigint,jsonb,bigint) TO netinfra_runtime;

CREATE PROCEDURE api.start_maintenance_task(actor bigint, data jsonb, INOUT object_id bigint)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE
 role_name text := core.begin_action(actor,false,data->>'reason');
 t core.maintenance_tasks;
BEGIN
 SELECT * INTO STRICT t FROM core.maintenance_tasks WHERE id=object_id FOR UPDATE;
 IF role_name<>'admin' AND t.responsible_user_id<>actor THEN RAISE EXCEPTION 'Задача назначена другому исполнителю.' USING ERRCODE='42501'; END IF;
 SELECT request_id INTO object_id FROM core.maintenance_requests WHERE task_id=t.id;
 IF FOUND THEN RETURN; END IF;
 PERFORM core.checked_version(t.row_version,(data->>'expected_version')::bigint);
 IF t.cancelled_at IS NOT NULL THEN RAISE EXCEPTION 'Задача отменена.'; END IF;
 INSERT INTO core.service_requests(device_id,request_type,title,description,priority,created_by,assigned_to,due_at,submission_key)
 VALUES(t.device_id,'maintenance',t.work_type,t.description,'normal',actor,t.responsible_user_id,t.planned_at,gen_random_uuid()) RETURNING id INTO object_id;
 INSERT INTO core.maintenance_requests VALUES(t.id,object_id);
END $$;
GRANT EXECUTE ON PROCEDURE api.start_maintenance_task(bigint,jsonb,bigint) TO netinfra_runtime;

CREATE PROCEDURE api.create_manufacturer(actor bigint, data jsonb, INOUT object_id bigint)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE
 role_name text := core.begin_action(actor,true,data->>'reason');
BEGIN
 INSERT INTO core.manufacturers(name)
 VALUES (data->>'name') RETURNING id INTO object_id;
END $$;
GRANT EXECUTE ON PROCEDURE api.create_manufacturer(bigint,jsonb,bigint) TO netinfra_runtime;

CREATE PROCEDURE api.update_manufacturer(actor bigint, data jsonb, INOUT object_id bigint)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE
 role_name text := core.begin_action(actor,true,data->>'reason');
BEGIN
 UPDATE core.manufacturers SET name=data->>'name',
   is_active=(data->>'is_active')::boolean WHERE id=object_id;
 IF NOT FOUND THEN RAISE EXCEPTION 'Запись не найдена.'; END IF;
END $$;
GRANT EXECUTE ON PROCEDURE api.update_manufacturer(bigint,jsonb,bigint) TO netinfra_runtime;

CREATE PROCEDURE api.create_device_type(actor bigint, data jsonb, INOUT object_id bigint)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE
 role_name text := core.begin_action(actor,true,data->>'reason');
BEGIN
 INSERT INTO core.device_types(name)
 VALUES (data->>'name') RETURNING id INTO object_id;
END $$;
GRANT EXECUTE ON PROCEDURE api.create_device_type(bigint,jsonb,bigint) TO netinfra_runtime;

CREATE PROCEDURE api.update_device_type(actor bigint, data jsonb, INOUT object_id bigint)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE
 role_name text := core.begin_action(actor,true,data->>'reason');
BEGIN
 UPDATE core.device_types SET name=data->>'name',
   is_active=(data->>'is_active')::boolean WHERE id=object_id;
 IF NOT FOUND THEN RAISE EXCEPTION 'Запись не найдена.'; END IF;
END $$;
GRANT EXECUTE ON PROCEDURE api.update_device_type(bigint,jsonb,bigint) TO netinfra_runtime;

CREATE PROCEDURE api.create_model(actor bigint, data jsonb, INOUT object_id bigint)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE
 role_name text := core.begin_action(actor,true,data->>'reason');
BEGIN
 INSERT INTO core.device_models(manufacturer_id, device_type_id, name, description)
 VALUES ((data->>'manufacturer_id')::bigint, (data->>'device_type_id')::bigint, data->>'name', data->>'description') RETURNING id INTO object_id;
END $$;
GRANT EXECUTE ON PROCEDURE api.create_model(bigint,jsonb,bigint) TO netinfra_runtime;

CREATE PROCEDURE api.update_model(actor bigint, data jsonb, INOUT object_id bigint)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE
 role_name text := core.begin_action(actor,true,data->>'reason');
BEGIN
 UPDATE core.device_models SET manufacturer_id=(data->>'manufacturer_id')::bigint,
   device_type_id=(data->>'device_type_id')::bigint,
   name=data->>'name',
   description=data->>'description',
   is_active=(data->>'is_active')::boolean WHERE id=object_id;
 IF NOT FOUND THEN RAISE EXCEPTION 'Запись не найдена.'; END IF;
END $$;
GRANT EXECUTE ON PROCEDURE api.update_model(bigint,jsonb,bigint) TO netinfra_runtime;

CREATE PROCEDURE api.create_location(actor bigint, data jsonb, INOUT object_id bigint)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE
 role_name text := core.begin_action(actor,true,data->>'reason');
BEGIN
 INSERT INTO core.locations(parent_id, name)
 VALUES ((data->>'parent_id')::bigint, data->>'name') RETURNING id INTO object_id;
END $$;
GRANT EXECUTE ON PROCEDURE api.create_location(bigint,jsonb,bigint) TO netinfra_runtime;

CREATE PROCEDURE api.update_location(actor bigint, data jsonb, INOUT object_id bigint)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE
 role_name text := core.begin_action(actor,true,data->>'reason');
BEGIN
 UPDATE core.locations SET parent_id=(data->>'parent_id')::bigint,
   name=data->>'name',
   is_active=(data->>'is_active')::boolean WHERE id=object_id;
 IF NOT FOUND THEN RAISE EXCEPTION 'Запись не найдена.'; END IF;
END $$;
GRANT EXECUTE ON PROCEDURE api.update_location(bigint,jsonb,bigint) TO netinfra_runtime;

CREATE PROCEDURE api.create_user(actor bigint, data jsonb, INOUT object_id bigint)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE
 role_name text := core.begin_action(actor,true,data->>'reason');
BEGIN
 INSERT INTO core.app_users(username, full_name, role_code, password_hash)
 VALUES (data->>'username', data->>'full_name', data->>'role_code', data->>'password_hash') RETURNING id INTO object_id;
END $$;
GRANT EXECUTE ON PROCEDURE api.create_user(bigint,jsonb,bigint) TO netinfra_runtime;

CREATE PROCEDURE api.update_user(actor bigint, data jsonb, INOUT object_id bigint)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE
 role_name text := core.begin_action(actor,true,data->>'reason');
BEGIN
 UPDATE core.app_users SET username=data->>'username',
   full_name=data->>'full_name',
   role_code=data->>'role_code',
   is_active=(data->>'is_active')::boolean WHERE id=object_id;
 IF NOT FOUND THEN RAISE EXCEPTION 'Запись не найдена.'; END IF;
END $$;
GRANT EXECUTE ON PROCEDURE api.update_user(bigint,jsonb,bigint) TO netinfra_runtime;

CREATE PROCEDURE api.change_password(actor bigint, data jsonb, INOUT object_id bigint)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE
 role_name text := core.begin_action(actor,true,data->>'reason');
BEGIN
 UPDATE core.app_users SET password_hash=data->>'password_hash' WHERE id=object_id;
 IF NOT FOUND THEN RAISE EXCEPTION 'Запись не найдена.'; END IF;
END $$;
GRANT EXECUTE ON PROCEDURE api.change_password(bigint,jsonb,bigint) TO netinfra_runtime;
