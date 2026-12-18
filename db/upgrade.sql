ALTER TABLE позиции ALTER COLUMN цена SET NOT NULL;
ALTER TABLE позиции ADD CONSTRAINT конечная_цена CHECK (цена <> 'NaN'::numeric);
ALTER TABLE модели ADD CONSTRAINT конечная_цена CHECK (цена <> 'NaN'::numeric);
ALTER TABLE статусы ADD COLUMN условия jsonb;
CREATE VIEW полученное_состояние AS SELECT DISTINCT ON (заказ) заказ,поколение,версия,состояние,расчет,сверка FROM статусы ORDER BY заказ,поколение DESC,версия DESC;
