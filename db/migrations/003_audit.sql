CREATE FUNCTION core.begin_action(actor bigint, admin_only boolean, note text) RETURNS text LANGUAGE plpgsql AS $$
DECLARE role_name text;
BEGIN
 IF current_setting('transaction_isolation')<>'serializable' THEN RAISE EXCEPTION 'Для изменения требуется SERIALIZABLE.'; END IF;
 SELECT role_code INTO role_name FROM core.app_users WHERE id=actor AND is_active;
 IF role_name IS NULL OR role_name='observer' OR (admin_only AND role_name<>'admin') THEN
   RAISE EXCEPTION 'Недостаточно прав.' USING ERRCODE='42501';
 END IF;
 PERFORM set_config('netinfra.actor',actor::text,true),set_config('netinfra.operation',gen_random_uuid()::text,true),
         set_config('netinfra.comment',coalesce(note,''),true);
 RETURN role_name;
END $$;
CREATE FUNCTION audit.record(kind text, object_id bigint, verb text, prior jsonb, later jsonb) RETURNS void LANGUAGE plpgsql AS $$
DECLARE eid bigint; op uuid := current_setting('netinfra.operation')::uuid;
BEGIN
 INSERT INTO audit.operations VALUES(op,current_setting('netinfra.actor')::bigint) ON CONFLICT DO NOTHING;
 INSERT INTO audit.events(operation_id,entity_type,entity_id,action,comment)
 VALUES(op,kind,object_id,verb,nullif(current_setting('netinfra.comment',true),'')) RETURNING id INTO eid;
 INSERT INTO audit.changes(event_id,field_name,old_value,new_value)
 SELECT eid,k,prior->>k,later->>k FROM jsonb_object_keys(prior||later) AS k
 WHERE prior->>k IS DISTINCT FROM later->>k;
END $$;
CREATE FUNCTION audit.capture() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE prior jsonb := '{}'; later jsonb := '{}'; key_name text := coalesce(TG_ARGV[0],'id');
BEGIN
 IF TG_OP<>'INSERT' THEN prior=to_jsonb(OLD)-'password_hash'; END IF;
 IF TG_OP<>'DELETE' THEN later=to_jsonb(NEW)-'password_hash'; END IF;
 PERFORM audit.record(TG_TABLE_NAME,coalesce(later->>key_name,prior->>key_name)::bigint,TG_OP,prior,later);
 RETURN NULL;
END $$;
DO $$
DECLARE tbl text;
BEGIN
 FOREACH tbl IN ARRAY ARRAY['app_users','locations','manufacturers','device_types','device_models','devices','interfaces',
 'subnets','ip_assignments','service_requests','maintenance_tasks','work_logs'] LOOP
   EXECUTE format('CREATE TRIGGER log_change AFTER INSERT OR UPDATE OR DELETE ON core.%I FOR EACH ROW EXECUTE FUNCTION audit.capture()',tbl);
 END LOOP;
END $$;
CREATE TRIGGER log_mapping AFTER INSERT ON core.maintenance_requests FOR EACH ROW EXECUTE FUNCTION audit.capture('task_id');
CREATE FUNCTION audit.immutable() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN RAISE EXCEPTION 'История доступна только для добавления.'; END $$;
CREATE TRIGGER immutable BEFORE UPDATE OR DELETE OR TRUNCATE ON audit.operations FOR EACH STATEMENT EXECUTE FUNCTION audit.immutable();
CREATE TRIGGER immutable BEFORE UPDATE OR DELETE OR TRUNCATE ON audit.events FOR EACH STATEMENT EXECUTE FUNCTION audit.immutable();
CREATE TRIGGER immutable BEFORE UPDATE OR DELETE OR TRUNCATE ON audit.changes FOR EACH STATEMENT EXECUTE FUNCTION audit.immutable();
CREATE FUNCTION core.checked_version(actual bigint, expected bigint) RETURNS void LANGUAGE plpgsql AS $$
BEGIN
 IF actual IS NULL THEN RAISE EXCEPTION 'Запись не найдена.'; END IF;
 IF actual IS DISTINCT FROM expected THEN RAISE EXCEPTION 'Запись уже изменена. Перечитайте карточку.'; END IF;
END $$;
CREATE FUNCTION core.link_snapshot(link bigint) RETURNS jsonb LANGUAGE sql STABLE AS $$
 SELECT to_jsonb(l)||jsonb_object_agg('port_'||p.side,p.interface_id) FROM core.network_links l JOIN core.link_ports p ON p.link_id=l.id
 WHERE l.id=link GROUP BY l.id
$$;
CREATE FUNCTION api.authenticate(login text) RETURNS TABLE(id bigint,password_hash text) LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
 SELECT u.id,u.password_hash::text FROM core.app_users u WHERE lower(btrim(u.username))=lower(btrim(login)) AND u.is_active
$$;
GRANT EXECUTE ON FUNCTION api.authenticate(text) TO netinfra_runtime;
