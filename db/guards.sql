CREATE OR REPLACE FUNCTION закрепить_позиции() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    ключ uuid;
BEGIN
    IF TG_OP='UPDATE' AND NEW.заказ IS DISTINCT FROM OLD.заказ THEN
        RAISE EXCEPTION 'Перенос позиции запрещён' USING ERRCODE='23514';
    END IF;
    ключ := CASE WHEN TG_OP='DELETE' THEN OLD.заказ ELSE NEW.заказ END;
    PERFORM 1 FROM заказы WHERE заказ=ключ FOR UPDATE;
    IF EXISTS (SELECT 1 FROM согласования WHERE заказ=ключ)
       OR EXISTS (SELECT 1 FROM состояние_заказа WHERE заказ=ключ AND состояние<>'Согласование') THEN
        RAISE EXCEPTION 'Состав заказа закреплён' USING ERRCODE='23514';
    END IF;
    IF TG_OP='DELETE' THEN RETURN OLD; END IF;
    RETURN NEW;
END $$;
CREATE OR REPLACE TRIGGER защита_позиций BEFORE INSERT OR UPDATE OR DELETE ON п2
FOR EACH ROW EXECUTE FUNCTION закрепить_позиции();
REVOKE UPDATE,DELETE ON журнал_событий,решения,эталон,согласования,счета,платежи,выпуск,задания,спецификации,запрос_сверки FROM operator;
ALTER TABLE счета ADD CONSTRAINT сумма_счета CHECK (сумма <> 'NaN'::numeric);
ALTER TABLE платежи ADD CONSTRAINT сумма_платежа CHECK (сумма <> 'NaN'::numeric);
CREATE TRIGGER защита_позиций BEFORE INSERT OR UPDATE OR DELETE ON п1
FOR EACH ROW EXECUTE FUNCTION закрепить_позиции();
REVOKE INSERT,UPDATE,DELETE ON п1,п2,состав_редакции,отклонения_позиций FROM operator;
