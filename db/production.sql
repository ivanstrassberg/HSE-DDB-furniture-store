CREATE TABLE выпуск (
 заказ uuid PRIMARY KEY, цех int NOT NULL CHECK(цех IN (1,2)), редакция int NOT NULL,
 число int NOT NULL CHECK(число>0), хеш bytea NOT NULL
);
CREATE TABLE задания (заказ uuid REFERENCES выпуск, номер int, PRIMARY KEY(заказ,номер));
CREATE TABLE спецификации (
 заказ uuid, номер int, модель int NOT NULL, артикул text NOT NULL, название text NOT NULL,
 ширина int NOT NULL, глубина int NOT NULL, высота int NOT NULL, материал int NOT NULL,
 материал_текст text NOT NULL, цвет int NOT NULL, цвет_текст text NOT NULL,
 количество int NOT NULL CHECK(количество>0), примечание text,
 PRIMARY KEY(заказ,номер), FOREIGN KEY(заказ,номер) REFERENCES задания
);
CREATE TABLE попытки (
 заказ uuid, номер int, попытка int CHECK(попытка>0), основание text NOT NULL, единица int NOT NULL DEFAULT 0,
 PRIMARY KEY(заказ,номер,попытка,единица), FOREIGN KEY(заказ,номер) REFERENCES задания
);
CREATE TABLE этапы (
 заказ uuid, источник text CHECK(источник IN ('Цех 1','Цех 2')), событие int CHECK(событие>0),
 вид text NOT NULL CHECK(вид IN ('Принято','Начато','Готово','Повреждено','Передано','Пауза','Продолжено')),
 время timestamptz NOT NULL DEFAULT clock_timestamp(), номер int NOT NULL, попытка int NOT NULL,
 единица int NOT NULL DEFAULT 0, пояснение text, PRIMARY KEY(заказ,источник,событие),
 FOREIGN KEY(заказ,номер,попытка,единица) REFERENCES попытки
);
CREATE TABLE итог_выпуска (
 заказ uuid PRIMARY KEY REFERENCES выпуск, поколение bigint NOT NULL DEFAULT 1, версия bigint NOT NULL DEFAULT 1,
 учтено int NOT NULL, решение text NOT NULL, расчет timestamptz DEFAULT now(), сверка timestamptz
);
CREATE TABLE запрос_сверки (код uuid PRIMARY KEY DEFAULT gen_random_uuid(), заказ uuid NOT NULL REFERENCES выпуск, начало int NOT NULL, конец int, причина text NOT NULL, создан timestamptz DEFAULT now());
CREATE INDEX запросы_заказа ON запрос_сверки(заказ,создан DESC);
CREATE TABLE ответ_цеха (код uuid PRIMARY KEY REFERENCES запрос_сверки, последний int NOT NULL, решение text NOT NULL, проверен timestamptz DEFAULT now());
