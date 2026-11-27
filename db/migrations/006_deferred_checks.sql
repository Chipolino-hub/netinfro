-- Deferred cable checks execute during COMMIT, after the public procedure has returned.
ALTER FUNCTION core.check_link_trigger() SECURITY DEFINER;
ALTER FUNCTION core.check_link_trigger() SET search_path=pg_catalog,pg_temp;

-- Updating the plan row makes simultaneous launches serialize on the same version.
CREATE OR REPLACE PROCEDURE api.start_maintenance_task(actor bigint, data jsonb, INOUT object_id bigint)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE
 role_name text := core.begin_action(actor,false,data->>'reason');
 task core.maintenance_tasks;
BEGIN
 SELECT * INTO STRICT task FROM core.maintenance_tasks WHERE id=object_id FOR UPDATE;
 IF role_name<>'admin' AND task.responsible_user_id<>actor THEN
   RAISE EXCEPTION 'Задача назначена другому исполнителю.' USING ERRCODE='42501';
 END IF;
 SELECT request_id INTO object_id FROM core.maintenance_requests WHERE task_id=task.id;
 IF FOUND THEN RETURN; END IF;
 PERFORM core.checked_version(task.row_version,(data->>'expected_version')::bigint);
 IF task.cancelled_at IS NOT NULL THEN RAISE EXCEPTION 'Задача отменена.'; END IF;
 UPDATE core.maintenance_tasks SET row_version=row_version+1 WHERE id=task.id;
 INSERT INTO core.service_requests(device_id,request_type,title,description,priority,created_by,assigned_to,due_at,submission_key)
 VALUES(task.device_id,'maintenance',task.work_type,task.description,'normal',actor,task.responsible_user_id,task.planned_at,gen_random_uuid())
 RETURNING id INTO object_id;
 INSERT INTO core.maintenance_requests(task_id,request_id) VALUES(task.id,object_id);
END $$;
