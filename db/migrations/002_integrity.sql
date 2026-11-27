CREATE VIEW report.v_locations AS
WITH RECURSIVE tree AS (
 SELECT id,parent_id,name,is_active,1 AS depth,name::text AS path,ARRAY[id] AS ancestors FROM core.locations WHERE parent_id IS NULL
 UNION ALL
 SELECT l.id,l.parent_id,l.name,l.is_active,t.depth+1,t.path||' / '||l.name,t.ancestors||l.id
 FROM core.locations l JOIN tree t ON t.id=l.parent_id
) SELECT *, (ARRAY['building','room','rack'])[depth] AS kind FROM tree;

CREATE FUNCTION core.check_location() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF EXISTS (SELECT 1 FROM core.locations l LEFT JOIN report.v_locations v USING(id) WHERE v.id IS NULL OR v.depth>3) THEN
   RAISE EXCEPTION 'Допустимы три уровня без циклов: здание, помещение, шкаф.';
 END IF;
 RETURN NULL;
END $$;
CREATE TRIGGER location_tree AFTER INSERT OR UPDATE ON core.locations FOR EACH ROW EXECUTE FUNCTION core.check_location();

CREATE FUNCTION core.is_staff(uid bigint) RETURNS boolean LANGUAGE sql STABLE AS $$
 SELECT EXISTS(SELECT FROM core.app_users WHERE id=uid AND is_active AND role_code IN ('admin','engineer'))
$$;
CREATE FUNCTION core.check_user() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF NOT EXISTS (SELECT FROM core.app_users WHERE is_active AND role_code='admin') THEN RAISE EXCEPTION 'Нужен хотя бы один активный администратор.'; END IF;
 IF NOT core.is_staff(NEW.id) AND (
   EXISTS(SELECT FROM core.service_requests WHERE assigned_to=NEW.id AND status IN ('new','waiting','in_progress')) OR
   EXISTS(SELECT FROM core.maintenance_tasks t LEFT JOIN core.maintenance_requests m ON m.task_id=t.id LEFT JOIN core.service_requests r ON r.id=m.request_id
          WHERE t.responsible_user_id=NEW.id AND t.cancelled_at IS NULL AND coalesce(r.status,'new') NOT IN ('closed','cancelled'))
 ) THEN RAISE EXCEPTION 'Сначала передайте незавершённые заявки и планы другому исполнителю.'; END IF;
 IF NOT NEW.is_active AND EXISTS(SELECT FROM core.devices WHERE responsible_user_id=NEW.id AND lifecycle_status<>'retired') THEN
   RAISE EXCEPTION 'Сначала передайте оборудование другому ответственному.';
 END IF;
 RETURN NULL;
END $$;
CREATE TRIGGER user_assignments AFTER UPDATE ON core.app_users FOR EACH ROW EXECUTE FUNCTION core.check_user();

CREATE FUNCTION core.check_device() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF TG_OP='INSERT' OR NEW.model_id<>OLD.model_id THEN
   IF NOT EXISTS(SELECT FROM core.device_models m JOIN core.manufacturers f ON f.id=m.manufacturer_id JOIN core.device_types t ON t.id=m.device_type_id
                 WHERE m.id=NEW.model_id AND m.is_active AND f.is_active AND t.is_active) THEN RAISE EXCEPTION 'Выберите действующую модель.'; END IF;
 END IF;
 IF TG_OP='INSERT' OR NEW.location_id<>OLD.location_id THEN
   IF NOT EXISTS(SELECT FROM core.locations WHERE id=NEW.location_id AND is_active) THEN RAISE EXCEPTION 'Выберите действующее место.'; END IF;
 END IF;
 IF TG_OP='INSERT' OR NEW.responsible_user_id<>OLD.responsible_user_id THEN
   IF NOT EXISTS(SELECT FROM core.app_users WHERE id=NEW.responsible_user_id AND is_active) THEN RAISE EXCEPTION 'Выберите действующего ответственного.'; END IF;
 END IF;
 IF TG_OP='UPDATE' THEN
   IF OLD.lifecycle_status='retired' THEN RAISE EXCEPTION 'Списанное устройство доступно только для чтения.'; END IF;
   IF (NEW.location_id<>OLD.location_id OR NEW.lifecycle_status IN ('stock','retired')) AND EXISTS(
     SELECT FROM core.interfaces i JOIN core.link_ports p ON p.interface_id=i.id WHERE i.device_id=NEW.id
   ) THEN RAISE EXCEPTION 'Сначала отключите кабели.'; END IF;
   IF NEW.lifecycle_status IN ('stock','retired') AND EXISTS(
     SELECT FROM core.interfaces i JOIN core.ip_assignments a ON a.interface_id=i.id WHERE i.device_id=NEW.id
   ) THEN RAISE EXCEPTION 'Сначала освободите IP-адреса.'; END IF;
   IF NEW.lifecycle_status='retired' AND (EXISTS(SELECT FROM core.service_requests WHERE device_id=NEW.id AND status NOT IN ('closed','cancelled'))
     OR EXISTS(SELECT FROM core.maintenance_tasks t LEFT JOIN core.maintenance_requests m ON m.task_id=t.id LEFT JOIN core.service_requests r ON r.id=m.request_id
               WHERE t.device_id=NEW.id AND t.cancelled_at IS NULL AND coalesce(r.status,'new') NOT IN ('closed','cancelled'))) THEN
     RAISE EXCEPTION 'Завершите открытые заявки и планы.';
   END IF;
   NEW.row_version=OLD.row_version+1; NEW.updated_at=now();
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER device_rules BEFORE INSERT OR UPDATE ON core.devices FOR EACH ROW EXECUTE FUNCTION core.check_device();

CREATE FUNCTION core.check_interface() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF EXISTS(SELECT FROM core.devices WHERE id=NEW.device_id AND lifecycle_status='retired') THEN RAISE EXCEPTION 'Устройство списано.'; END IF;
 IF TG_OP='UPDATE' THEN
   IF NEW.device_id<>OLD.device_id THEN RAISE EXCEPTION 'Нельзя перенести интерфейс на другое устройство.'; END IF;
   IF (NEW.is_archived OR NEW.kind<>OLD.kind) AND (EXISTS(SELECT FROM core.link_ports WHERE interface_id=NEW.id)
       OR EXISTS(SELECT FROM core.ip_assignments WHERE interface_id=NEW.id)) THEN RAISE EXCEPTION 'Сначала освободите интерфейс.'; END IF;
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER interface_rules BEFORE INSERT OR UPDATE ON core.interfaces FOR EACH ROW EXECUTE FUNCTION core.check_interface();

CREATE FUNCTION core.check_link(link bigint) RETURNS void LANGUAGE plpgsql AS $$
BEGIN
 IF EXISTS(SELECT FROM core.network_links WHERE id=link) AND NOT (
   SELECT count(*)=2 AND count(DISTINCT i.device_id)=2 AND bool_and(i.kind='physical' AND NOT i.is_archived AND d.lifecycle_status IN ('maintenance','in_service'))
   FROM core.link_ports p JOIN core.interfaces i ON i.id=p.interface_id JOIN core.devices d ON d.id=i.device_id WHERE p.link_id=link
 ) THEN RAISE EXCEPTION 'Соединение требует двух свободных физических портов разных действующих устройств.'; END IF;
END $$;
CREATE FUNCTION core.check_link_trigger() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF TG_TABLE_NAME='network_links' THEN PERFORM core.check_link(NEW.id);
 ELSE
   IF TG_OP<>'INSERT' THEN PERFORM core.check_link(OLD.link_id); END IF;
   IF TG_OP<>'DELETE' THEN PERFORM core.check_link(NEW.link_id); END IF;
 END IF;
 RETURN NULL;
END $$;
CREATE CONSTRAINT TRIGGER link_complete AFTER INSERT OR UPDATE ON core.network_links DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION core.check_link_trigger();
CREATE CONSTRAINT TRIGGER ends_complete AFTER INSERT OR UPDATE OR DELETE ON core.link_ports DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION core.check_link_trigger();

CREATE FUNCTION core.check_ip() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF NOT EXISTS (SELECT FROM core.subnets s JOIN core.interfaces i ON i.id=NEW.interface_id JOIN core.devices d ON d.id=i.device_id
  WHERE s.id=NEW.subnet_id AND s.is_active AND NEW.address << s.network AND host(NEW.address) NOT IN (host(s.network),host(broadcast(s.network)))
  AND NOT i.is_archived AND d.lifecycle_status IN ('in_service','maintenance')) THEN RAISE EXCEPTION 'Проверьте подсеть, адрес хоста и состояние интерфейса.'; END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER valid_ip BEFORE INSERT OR UPDATE ON core.ip_assignments FOR EACH ROW EXECUTE FUNCTION core.check_ip();
CREATE FUNCTION core.check_subnet() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF (NEW.network<>OLD.network OR NOT NEW.is_active) AND EXISTS(SELECT FROM core.ip_assignments WHERE subnet_id=NEW.id) THEN
   RAISE EXCEPTION 'Сначала освободите адреса подсети.';
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER subnet_in_use BEFORE UPDATE ON core.subnets FOR EACH ROW EXECUTE FUNCTION core.check_subnet();

CREATE FUNCTION core.check_request() RETURNS trigger LANGUAGE plpgsql AS $$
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
   NEW.row_version=OLD.row_version+1;
 END IF;
 IF NEW.status IN ('in_progress','waiting') AND NEW.assigned_to IS NULL THEN RAISE EXCEPTION 'Сначала назначьте исполнителя.'; END IF;
 IF NEW.status='closed' AND NOT EXISTS(SELECT FROM core.work_logs WHERE request_id=NEW.id) THEN RAISE EXCEPTION 'Для закрытия нужна запись выполненной работы.'; END IF;
 IF NEW.status='waiting' AND OLD.status IS DISTINCT FROM 'waiting' AND nullif(btrim(current_setting('netinfra.comment',true)),'') IS NULL THEN RAISE EXCEPTION 'Укажите причину ожидания.'; END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER request_rules BEFORE INSERT OR UPDATE ON core.service_requests FOR EACH ROW EXECUTE FUNCTION core.check_request();

CREATE FUNCTION core.check_work() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE r core.service_requests; actor bigint := current_setting('netinfra.actor')::bigint;
BEGIN
 SELECT * INTO STRICT r FROM core.service_requests WHERE id=NEW.request_id;
 IF r.status IN ('closed','cancelled') OR (TG_OP='INSERT' AND r.status<>'in_progress') THEN RAISE EXCEPTION 'Статус заявки не допускает запись работы.'; END IF;
 IF TG_OP='UPDATE' AND (NEW.request_id<>OLD.request_id OR NEW.performed_by<>OLD.performed_by) THEN RAISE EXCEPTION 'Нельзя перенести запись работы.'; END IF;
 IF TG_OP='INSERT' AND NEW.performed_by<>actor THEN RAISE EXCEPTION 'Неверный автор работы.'; END IF;
 IF NOT EXISTS(SELECT FROM core.app_users WHERE id=actor AND is_active AND (role_code='admin' OR
     (role_code='engineer' AND r.assigned_to=actor AND NEW.performed_by=actor))) THEN RAISE EXCEPTION 'Нет прав на запись работы.'; END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER work_rules BEFORE INSERT OR UPDATE ON core.work_logs FOR EACH ROW EXECUTE FUNCTION core.check_work();

CREATE FUNCTION core.check_task() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF NOT core.is_staff(NEW.responsible_user_id) THEN RAISE EXCEPTION 'Выберите действующего исполнителя.'; END IF;
 IF EXISTS(SELECT FROM core.devices WHERE id=NEW.device_id AND lifecycle_status='retired') THEN RAISE EXCEPTION 'Устройство списано.'; END IF;
 IF TG_OP='UPDATE' THEN
   IF OLD.cancelled_at IS NOT NULL OR EXISTS(SELECT FROM core.maintenance_requests WHERE task_id=NEW.id) THEN RAISE EXCEPTION 'Изменение запущенного или отменённого плана запрещено.'; END IF;
   NEW.row_version=OLD.row_version+1;
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER task_rules BEFORE INSERT OR UPDATE ON core.maintenance_tasks FOR EACH ROW EXECUTE FUNCTION core.check_task();
CREATE FUNCTION core.check_task_request() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF NOT EXISTS(SELECT FROM core.maintenance_tasks t JOIN core.service_requests r ON r.device_id=t.device_id
   WHERE t.id=NEW.task_id AND r.id=NEW.request_id AND r.request_type='maintenance' AND t.cancelled_at IS NULL) THEN RAISE EXCEPTION 'Заявка и план должны относиться к одному устройству и обслуживанию.'; END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER plan_request_rules BEFORE INSERT OR UPDATE ON core.maintenance_requests FOR EACH ROW EXECUTE FUNCTION core.check_task_request();
