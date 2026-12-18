ALTER TABLE позиции RENAME TO п2;
ALTER TABLE п2 DROP COLUMN цена;
CREATE TABLE п1 (
 заказ uuid, номер int, цена numeric(12,2) NOT NULL CHECK(цена>0 AND цена<>'NaN'::numeric),
 PRIMARY KEY(заказ,номер),
 FOREIGN KEY(заказ,номер) REFERENCES п2 DEFERRABLE INITIALLY DEFERRED
);
ALTER TABLE п2 ADD FOREIGN KEY(заказ,номер) REFERENCES п1 DEFERRABLE INITIALLY DEFERRED;
CREATE VIEW позиции AS
 SELECT заказ,номер,модель,материал,цвет,количество,цена,примечание,ширина,глубина,высота
 FROM п2 JOIN п1 USING(заказ,номер);
CREATE FUNCTION записать_позицию() RETURNS trigger LANGUAGE plpgsql
 SECURITY DEFINER SET search_path=pg_catalog,public,pg_temp AS $$
BEGIN
 IF TG_OP='DELETE' THEN
  DELETE FROM п1 WHERE (заказ,номер)=(OLD.заказ,OLD.номер);
  DELETE FROM п2 WHERE (заказ,номер)=(OLD.заказ,OLD.номер);
  RETURN OLD;
 ELSIF TG_OP='INSERT' THEN
  INSERT INTO п2 VALUES(NEW.заказ,NEW.номер,NEW.модель,NEW.материал,NEW.цвет,NEW.количество,NEW.примечание,NEW.ширина,NEW.глубина,NEW.высота);
  INSERT INTO п1 VALUES(NEW.заказ,NEW.номер,NEW.цена);
 ELSE
  IF (NEW.заказ,NEW.номер) IS DISTINCT FROM (OLD.заказ,OLD.номер) THEN
   RAISE EXCEPTION 'Перенос позиции запрещён' USING ERRCODE='23514';
  END IF;
  UPDATE п2 SET модель=NEW.модель,материал=NEW.материал,цвет=NEW.цвет,количество=NEW.количество,
    примечание=NEW.примечание,ширина=NEW.ширина,глубина=NEW.глубина,высота=NEW.высота
    WHERE (заказ,номер)=(OLD.заказ,OLD.номер);
  UPDATE п1 SET цена=NEW.цена WHERE (заказ,номер)=(OLD.заказ,OLD.номер);
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER запись_позиции INSTEAD OF INSERT OR UPDATE OR DELETE ON позиции
 FOR EACH ROW EXECUTE FUNCTION записать_позицию();
CREATE VIEW состав_редакции AS
 SELECT з.заказ,x.* FROM заказы з JOIN редакции р USING(заказ,редакция)
 CROSS JOIN LATERAL jsonb_to_recordset(р.состав)
 x(номер int,модель int,материал int,цвет int,количество int,цена numeric,примечание text,ширина int,глубина int,высота int);
CREATE VIEW отклонения_позиций AS
 SELECT заказ,номер FROM состав_редакции э FULL JOIN (
 SELECT заказ,номер,модель,материал,цвет,количество,цена,примечание,ширина,глубина,высота
 FROM п2 FULL JOIN п1 USING(заказ,номер)
 ) п USING(заказ,номер)
 WHERE to_jsonb(э) IS DISTINCT FROM to_jsonb(п);
