CREATE FUNCTION core.check_account_input() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF TG_OP='INSERT' OR OLD.username IS DISTINCT FROM NEW.username THEN
   NEW.username=btrim(NEW.username);
   IF NEW.username COLLATE "C" !~ '^[A-Za-z0-9][A-Za-z0-9_.-]{2,31}$' THEN
     RAISE EXCEPTION 'Логин: от 3 до 32 знаков. Используйте латинские буквы, цифры, точку, дефис или подчёркивание.';
   END IF;
 END IF;
 IF TG_OP='INSERT' OR OLD.full_name IS DISTINCT FROM NEW.full_name THEN
   NEW.full_name=btrim(NEW.full_name);
   IF length(NEW.full_name) NOT BETWEEN 2 AND 100 OR NEW.full_name !~ '[[:alpha:]]'
      OR NEW.full_name !~ '^[[:alpha:] .’''-]+$' THEN
     RAISE EXCEPTION 'Проверьте имя: от 2 до 100 знаков, буквы, пробел, точка, дефис или апостроф.';
   END IF;
 END IF;
 IF TG_OP='INSERT' OR OLD.password_hash IS DISTINCT FROM NEW.password_hash THEN
   IF NEW.password_hash COLLATE "C" !~ '^scrypt:32768:8:1[$][a-zA-Z0-9]{16}[$][0-9a-f]{128}$' THEN
     RAISE EXCEPTION 'Некорректный формат записи пароля.';
   END IF;
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER account_input BEFORE INSERT OR UPDATE OF username,full_name,password_hash
 ON core.app_users FOR EACH ROW EXECUTE FUNCTION core.check_account_input();

CREATE FUNCTION api.register_employee(login text, person text, verifier text) RETURNS bigint
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE uid bigint := nextval(pg_get_serial_sequence('core.app_users','id'));
BEGIN
 PERFORM set_config('netinfra.actor',uid::text,true),set_config('netinfra.operation',gen_random_uuid()::text,true),
         set_config('netinfra.comment','Самостоятельная регистрация',true);
 INSERT INTO core.app_users(id,username,full_name,role_code,password_hash)
 VALUES(uid,login,person,'employee',verifier);
 RETURN uid;
END $$;

-- A database-level setting is shared by the demo and the administrator's working database.
-- Read its catalog entry. Per-connection settings cannot override access.
CREATE FUNCTION core.demo_database() RETURNS name LANGUAGE sql STABLE AS $$
 SELECT CASE current_database() WHEN 'netinfra_test' THEN 'netinfra_test'::name
        WHEN 'netinfra_demo' THEN 'netinfra_demo'::name WHEN 'netinfra_dev' THEN 'netinfra_demo'::name END
$$;
CREATE FUNCTION core.demo_generation() RETURNS text LANGUAGE sql STABLE AS $$
 SELECT nullif(split_part(entry,'=',2),'off')
 FROM pg_catalog.pg_db_role_setting s JOIN pg_catalog.pg_database d ON d.oid=s.setdatabase,
      unnest(s.setconfig) entry
 WHERE d.datname=core.demo_database() AND s.setrole=0 AND split_part(entry,'=',1)='netinfra.demo_login'
$$;
CREATE FUNCTION api.demo_login_enabled() RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER
SET search_path=pg_catalog,pg_temp AS $$ SELECT core.demo_generation() IS NOT NULL $$;

CREATE PROCEDURE api.set_demo_login(actor bigint,data jsonb,INOUT object_id bigint)
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
DECLARE target name := core.demo_database(); enabled boolean;
BEGIN
 PERFORM core.begin_action(actor,true,NULL);
 IF jsonb_typeof(data->'enabled') IS DISTINCT FROM 'boolean' THEN RAISE EXCEPTION 'Выберите режим входа.'; END IF;
 IF NOT EXISTS(SELECT FROM pg_database WHERE datname=target) THEN RAISE EXCEPTION 'Подготовьте демонстрационную базу.'; END IF;
 enabled := (data->>'enabled')::boolean;
 IF enabled IS DISTINCT FROM api.demo_login_enabled() THEN
   EXECUTE format('ALTER DATABASE %I SET netinfra.demo_login = %L',target,
                  CASE WHEN enabled THEN gen_random_uuid()::text ELSE 'off' END);
 END IF;
END $$;

CREATE FUNCTION api.demo_sign_in(profile text) RETURNS uuid LANGUAGE plpgsql SECURITY DEFINER
SET search_path=pg_catalog,pg_temp AS $$
DECLARE generation text := core.demo_generation(); uid bigint; token uuid := gen_random_uuid();
BEGIN
 IF current_database() IS DISTINCT FROM core.demo_database() OR generation IS NULL THEN
   RAISE EXCEPTION 'Быстрый вход недоступен.';
 END IF;
 SELECT id INTO uid FROM core.app_users WHERE is_active AND role_code=profile
 AND username=CASE profile WHEN 'admin' THEN 'admin' WHEN 'engineer' THEN 'engineer'
      WHEN 'observer' THEN 'observer' WHEN 'employee' THEN 'demo_employee' END FOR SHARE;
 IF NOT FOUND THEN RAISE EXCEPTION 'Демонстрационная учётная запись недоступна.'; END IF;
 DELETE FROM core.login_sessions WHERE expires_at<=now();
 INSERT INTO core.login_sessions VALUES(sha256(convert_to(token::text||':'||generation,'UTF8')),uid,now()+interval '12 hours');
 RETURN token;
END $$;

-- Rotating the generation revokes all quick sessions, including after a later re-enable.
CREATE FUNCTION core.session_hashes() RETURNS bytea[] LANGUAGE sql STABLE AS $$
 SELECT ARRAY[sha256(convert_to(token,'UTF8')), CASE WHEN current_database()=core.demo_database()
  THEN sha256(convert_to(token||':'||core.demo_generation(),'UTF8')) END]
 FROM (SELECT current_setting('netinfra.session_token',true) AS token) s
$$;
CREATE OR REPLACE FUNCTION api.session_user_info() RETURNS TABLE(id bigint,username text,full_name text,role_code text,is_active boolean)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
 SELECT u.id,u.username::text,u.full_name::text,u.role_code,u.is_active
 FROM core.login_sessions s JOIN core.app_users u ON u.id=s.user_id
 WHERE s.token_hash=ANY(core.session_hashes()) AND s.expires_at>now() AND u.is_active
$$;
CREATE OR REPLACE FUNCTION api.sign_out() RETURNS void LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog,pg_temp AS $$
 DELETE FROM core.login_sessions WHERE token_hash=ANY(core.session_hashes())
$$;

GRANT EXECUTE ON FUNCTION api.register_employee(text,text,text),api.demo_login_enabled(),api.demo_sign_in(text) TO netinfra_runtime;
GRANT EXECUTE ON PROCEDURE api.set_demo_login(bigint,jsonb,bigint) TO netinfra_runtime;
DO $$
BEGIN
 IF current_database()=core.demo_database() THEN
   EXECUTE format('ALTER DATABASE %I SET netinfra.demo_login = %L',current_database(),gen_random_uuid()::text);
 END IF;
END $$;
