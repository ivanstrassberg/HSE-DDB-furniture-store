CREATE TABLE категории (код int PRIMARY KEY, название text UNIQUE NOT NULL);
CREATE TABLE модели (
 код int PRIMARY KEY, артикул text UNIQUE NOT NULL, категория int NOT NULL REFERENCES категории,
 название text NOT NULL, описание text NOT NULL, ширина int NOT NULL CHECK(ширина>0),
 глубина int NOT NULL CHECK(глубина>0), высота int NOT NULL CHECK(высота>0),
 масса numeric NOT NULL CHECK(масса>0), гарантия int NOT NULL CHECK(гарантия>=0),
 цена numeric(12,2) NOT NULL CHECK(цена>0), доступна boolean NOT NULL
);
CREATE TABLE фотографии (модель int REFERENCES модели, номер int, ссылка text NOT NULL, подпись text, PRIMARY KEY(модель,номер));
CREATE TABLE типы_материалов (код int PRIMARY KEY, название text UNIQUE NOT NULL);
CREATE TABLE материалы (код int PRIMARY KEY, тип int NOT NULL REFERENCES типы_материалов, название text NOT NULL);
CREATE TABLE цвета (код int PRIMARY KEY, название text UNIQUE NOT NULL);
CREATE TABLE материалы_модели (модель int REFERENCES модели, материал int REFERENCES материалы, доступна boolean NOT NULL, PRIMARY KEY(модель,материал));
CREATE TABLE цвета_модели (модель int REFERENCES модели, цвет int REFERENCES цвета, доступна boolean NOT NULL, PRIMARY KEY(модель,цвет));
CREATE TABLE снимки (версия bigint PRIMARY KEY, база bigint NOT NULL, полный boolean NOT NULL, данные jsonb NOT NULL, время timestamptz DEFAULT now());
CREATE TABLE версия_витрины (код int PRIMARY KEY CHECK(код=1), версия bigint NOT NULL, данные jsonb NOT NULL);
INSERT INTO версия_витрины VALUES(1,0,'{}');
ALTER TABLE категории ADD COLUMN архив boolean NOT NULL DEFAULT false;
ALTER TABLE материалы ADD COLUMN архив boolean NOT NULL DEFAULT false;
ALTER TABLE цвета ADD COLUMN архив boolean NOT NULL DEFAULT false;
ALTER TABLE типы_материалов ADD COLUMN архив boolean NOT NULL DEFAULT false;
