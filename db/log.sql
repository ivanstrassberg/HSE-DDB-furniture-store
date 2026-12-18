CREATE TABLE журнал_событий (
 заказ uuid REFERENCES заказы, источник text, событие int CHECK(событие>0), вид text NOT NULL,
 время timestamptz NOT NULL DEFAULT clock_timestamp(), номер int, попытка int, единица int DEFAULT 0, пояснение text,
 PRIMARY KEY(заказ,источник,событие), CHECK((номер IS NULL)=(попытка IS NULL))
);
