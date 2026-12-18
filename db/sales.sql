CREATE TABLE пульс (код int PRIMARY KEY, время timestamptz NOT NULL);
CREATE TABLE клиенты (код uuid PRIMARY KEY, имя text NOT NULL, телефон text NOT NULL, почта text UNIQUE NOT NULL);
CREATE TABLE заказы (
 заказ uuid PRIMARY KEY, клиент uuid NOT NULL REFERENCES клиенты, создан timestamptz NOT NULL DEFAULT now(),
 менеджер int, редакция int NOT NULL DEFAULT 1 CHECK(редакция>0), аванс int CHECK(аванс BETWEEN 30 AND 50)
);
CREATE INDEX заказы_клиента ON заказы(клиент,создан DESC);
CREATE TABLE позиции (
 заказ uuid REFERENCES заказы, номер int CHECK(номер>0), модель int NOT NULL, материал int NOT NULL, цвет int NOT NULL,
 количество int NOT NULL CHECK(количество BETWEEN 1 AND 1000), цена numeric(12,2) CHECK(цена>0), примечание text, ширина int NOT NULL CHECK(ширина BETWEEN 100 AND 5000), глубина int NOT NULL CHECK(глубина BETWEEN 100 AND 5000), высота int NOT NULL CHECK(высота BETWEEN 100 AND 5000),
 PRIMARY KEY(заказ,номер)
);
CREATE TABLE отправки (заказ uuid PRIMARY KEY, версия bigint NOT NULL, данные jsonb NOT NULL, время timestamptz NOT NULL DEFAULT now());
CREATE TABLE решения (заказ uuid PRIMARY KEY, решение text NOT NULL, данные jsonb NOT NULL, причина text);
CREATE TABLE состояние_заказа (
 заказ uuid PRIMARY KEY REFERENCES заказы, состояние text NOT NULL, поколение bigint NOT NULL DEFAULT 1,
 версия bigint NOT NULL DEFAULT 1, расчет timestamptz DEFAULT now(), сверка timestamptz
);
CREATE TABLE статусы (заказ uuid, поколение bigint, версия bigint, состояние text NOT NULL, расчет timestamptz NOT NULL, сверка timestamptz, PRIMARY KEY(заказ,поколение,версия));
