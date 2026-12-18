CREATE TABLE обращения(
 код uuid PRIMARY KEY DEFAULT gen_random_uuid(), заказ uuid NOT NULL, редакция int NOT NULL,
 вид text NOT NULL CHECK(вид in ('Вопрос','Условия')), текст text NOT NULL,
 данные jsonb NOT NULL, создано timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE TABLE отклики(
 код uuid PRIMARY KEY REFERENCES обращения, клиент uuid NOT NULL REFERENCES клиенты,
 ответ text NOT NULL, принято boolean NOT NULL, создано timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX вопросы_заказа ON обращения(заказ,создано);
ALTER TABLE статусы ADD COLUMN итоги jsonb;

