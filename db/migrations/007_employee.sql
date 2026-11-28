ALTER TABLE core.app_users DROP CONSTRAINT app_users_role_code_check,
 ADD CHECK (role_code IN ('admin','engineer','observer','employee'));
ALTER TABLE core.service_requests ALTER COLUMN priority DROP NOT NULL;
CREATE INDEX request_author ON core.service_requests(created_by,id);

-- The runtime login is shared. Bind each read and write to an authenticated
-- application session instead of trusting an actor ID supplied by the client.
DROP FUNCTION api.authenticate(text);
CREATE TABLE core.login_sessions (
 token_hash bytea PRIMARY KEY, user_id bigint NOT NULL REFERENCES core.app_users,
 expires_at timestamptz NOT NULL
);
CREATE INDEX login_sessions_user ON core.login_sessions(user_id);
CREATE FUNCTION api.login_parameters(login text) RETURNS TABLE(method text,salt text)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
 SELECT split_part(password_hash,'$',1),split_part(password_hash,'$',2)
 FROM core.app_users WHERE lower(btrim(username))=lower(btrim(login)) AND is_active
$$;
CREATE FUNCTION api.sign_in(login text, verifier text) RETURNS uuid
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE uid bigint; token uuid := gen_random_uuid();
BEGIN
 SELECT id INTO uid FROM core.app_users WHERE lower(btrim(username))=lower(btrim(login))
   AND is_active AND sha256(convert_to(split_part(password_hash,'$',3),'UTF8'))=sha256(convert_to(verifier,'UTF8'))
   FOR SHARE;
 IF NOT FOUND THEN RETURN NULL; END IF;
 DELETE FROM core.login_sessions WHERE expires_at<=now();
 INSERT INTO core.login_sessions VALUES(sha256(convert_to(token::text,'UTF8')),uid,now()+interval '12 hours');
 RETURN token;
END $$;
CREATE FUNCTION api.session_user_info() RETURNS TABLE(id bigint,username text,full_name text,role_code text,is_active boolean)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
 SELECT u.id,u.username::text,u.full_name::text,u.role_code,u.is_active
 FROM core.login_sessions s JOIN core.app_users u ON u.id=s.user_id
 WHERE s.token_hash=sha256(convert_to(current_setting('netinfra.session_token',true),'UTF8'))
   AND s.expires_at>now() AND u.is_active
$$;
CREATE FUNCTION api.sign_out() RETURNS void
LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
 DELETE FROM core.login_sessions WHERE token_hash=sha256(convert_to(current_setting('netinfra.session_token',true),'UTF8'))
$$;
CREATE FUNCTION core.revoke_sessions() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 DELETE FROM core.login_sessions WHERE user_id=NEW.id;
 RETURN NULL;
END $$;
CREATE TRIGGER revoke_sessions AFTER UPDATE ON core.app_users FOR EACH ROW
 WHEN (OLD.password_hash IS DISTINCT FROM NEW.password_hash OR OLD.role_code<>NEW.role_code OR OLD.is_active<>NEW.is_active)
 EXECUTE FUNCTION core.revoke_sessions();
GRANT EXECUTE ON FUNCTION api.login_parameters(text),api.sign_in(text,text),api.session_user_info(),api.sign_out() TO netinfra_runtime;

-- Keep the original joins for internal use. Expose only gated, read-only views.
DO $$
DECLARE v text;
BEGIN
 FOR v IN SELECT viewname FROM pg_views WHERE schemaname='report' LOOP
   EXECUTE format('ALTER VIEW report.%I SET SCHEMA core',v);
   EXECUTE format('REVOKE ALL ON core.%I FROM netinfra_runtime',v);
   EXECUTE format('CREATE VIEW report.%1$I WITH (security_barrier=true) AS
     SELECT * FROM core.%1$I WHERE session_user IN (''netinfra_migrator'',''postgres'')
       OR EXISTS(SELECT FROM api.session_user_info() WHERE role_code IN (''admin'',''engineer'',''observer''))',v);
 END LOOP;
END $$;
CREATE VIEW report.v_employee_devices WITH (security_barrier=true) AS
 SELECT id,inventory_number,name FROM core.devices WHERE lifecycle_status<>'retired'
 AND EXISTS(SELECT FROM api.session_user_info() WHERE role_code='employee');
CREATE VIEW report.v_my_requests WITH (security_barrier=true) AS
 SELECT r.id,d.inventory_number,r.title,r.description,r.status,r.created_at
 FROM core.service_requests r JOIN core.devices d ON d.id=r.device_id
 WHERE r.created_by=(SELECT id FROM api.session_user_info() WHERE role_code='employee');
GRANT SELECT ON ALL TABLES IN SCHEMA report TO netinfra_runtime;

CREATE OR REPLACE FUNCTION core.begin_action(actor bigint,admin_only boolean,note text) RETURNS text LANGUAGE plpgsql AS $$
DECLARE role_name text;
BEGIN
 IF current_setting('transaction_isolation')<>'serializable' THEN RAISE EXCEPTION 'Для изменения требуется SERIALIZABLE.'; END IF;
 IF session_user NOT IN ('postgres','netinfra_migrator') AND actor IS DISTINCT FROM (SELECT id FROM api.session_user_info()) THEN
   RAISE EXCEPTION 'Требуется вход в систему.' USING ERRCODE='42501';
 END IF;
 SELECT role_code INTO role_name FROM core.app_users WHERE id=actor AND is_active;
 IF role_name IS NULL OR role_name NOT IN ('admin','engineer') OR (admin_only AND role_name<>'admin') THEN
   RAISE EXCEPTION 'Недостаточно прав.' USING ERRCODE='42501';
 END IF;
 PERFORM set_config('netinfra.actor',actor::text,true),set_config('netinfra.operation',gen_random_uuid()::text,true),
         set_config('netinfra.comment',coalesce(note,''),true);
 RETURN role_name;
END $$;
CREATE PROCEDURE api.report_fault(actor bigint,data jsonb,INOUT object_id bigint)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
BEGIN
 IF NOT EXISTS(SELECT FROM api.session_user_info() WHERE id=actor AND role_code='employee') THEN
   RAISE EXCEPTION 'Недостаточно прав.' USING ERRCODE='42501';
 END IF;
 IF current_setting('transaction_isolation')<>'serializable' THEN RAISE EXCEPTION 'Для изменения требуется SERIALIZABLE.'; END IF;
 PERFORM set_config('netinfra.actor',actor::text,true),set_config('netinfra.operation',gen_random_uuid()::text,true),
         set_config('netinfra.comment','',true);
 INSERT INTO core.service_requests(device_id,request_type,title,description,created_by,submission_key)
 VALUES((data->>'device_id')::bigint,'fault',data->>'title',data->>'description',actor,(data->>'submission_key')::uuid)
 ON CONFLICT(submission_key) DO NOTHING RETURNING id INTO object_id;
 IF NOT FOUND THEN
   SELECT id INTO object_id FROM core.service_requests WHERE created_by=actor AND submission_key=(data->>'submission_key')::uuid
     AND device_id=(data->>'device_id')::bigint AND title=data->>'title' AND description=data->>'description';
   IF NOT FOUND THEN RAISE EXCEPTION 'Ключ отправки уже использован.'; END IF;
 END IF;
END $$;
CREATE PROCEDURE api.triage_request(actor bigint,data jsonb,INOUT object_id bigint)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE role_name text := core.begin_action(actor,false,NULL); r core.service_requests;
BEGIN
 SELECT * INTO r FROM core.service_requests WHERE id=object_id FOR UPDATE;
 PERFORM core.checked_version(r.row_version,(data->>'expected_version')::bigint);
 IF role_name<>'admin' AND r.assigned_to IS DISTINCT FROM actor THEN
   RAISE EXCEPTION 'Сначала возьмите заявку себе.' USING ERRCODE='42501';
 END IF;
 IF data->>'priority' IS NULL THEN RAISE EXCEPTION 'Выберите приоритет.'; END IF;
 UPDATE core.service_requests SET priority=data->>'priority',due_at=(data->>'due_at')::timestamptz WHERE id=object_id;
END $$;
GRANT EXECUTE ON PROCEDURE api.report_fault(bigint,jsonb,bigint),api.triage_request(bigint,jsonb,bigint) TO netinfra_runtime;
