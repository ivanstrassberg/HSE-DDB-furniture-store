CREATE TABLE редакции(заказ uuid REFERENCES заказы, редакция int, состав jsonb NOT NULL, время timestamptz default clock_timestamp(), PRIMARY KEY(заказ,редакция));
CREATE TABLE возвраты(код text PRIMARY KEY, операция text REFERENCES платежи, сумма numeric(16,2) NOT NULL CHECK (сумма>0 AND сумма<>'NaN'::numeric), основание text NOT NULL, время timestamptz DEFAULT now());
CREATE OR REPLACE VIEW долги AS
 SELECT с.заказ,с.вид,с.сумма,с.сумма-coalesce(sum(п.сумма-coalesce(в.итого,0)),0) AS долг
 FROM счета с LEFT JOIN платежи п USING(заказ,вид)
 LEFT JOIN (select операция,sum(сумма) итого from возвраты group by операция) в on в.операция=п.операция
 GROUP BY с.заказ,с.вид;
CREATE FUNCTION баланс(ключ uuid) RETURNS jsonb LANGUAGE SQL STABLE AS $$
 SELECT coalesce(jsonb_agg(jsonb_build_object('вид',вид,'сумма',сумма,'долг',долг) order by вид),'[]'::jsonb) FROM долги WHERE заказ=ключ
$$;
CREATE FUNCTION заполнить_итоги() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 NEW.итоги=баланс(NEW.заказ);
 RETURN NEW;
END $$;
CREATE TRIGGER при_статусе BEFORE INSERT ON статусы FOR EACH ROW EXECUTE FUNCTION заполнить_итоги();
CREATE FUNCTION обновить_итоги() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE ключ uuid;
BEGIN
 SELECT заказ INTO ключ FROM платежи WHERE операция=NEW.операция;
 UPDATE статусы с SET итоги=баланс(ключ) FROM состояние_заказа т WHERE с.заказ=ключ AND (с.заказ,с.поколение,с.версия)=(т.заказ,т.поколение,т.версия);
 RETURN NEW;
END $$;
CREATE TRIGGER при_платеже AFTER INSERT ON платежи FOR EACH ROW EXECUTE FUNCTION обновить_итоги();
CREATE TRIGGER при_возврате AFTER INSERT ON возвраты FOR EACH ROW EXECUTE FUNCTION обновить_итоги();
ALTER TABLE конфликты ADD COLUMN решено text;
