ALTER TABLE заказы ADD FOREIGN KEY (менеджер) REFERENCES сотрудники;
ALTER TABLE позиции ADD FOREIGN KEY(модель,материал) REFERENCES материалы_модели;
ALTER TABLE позиции ADD FOREIGN KEY(модель,цвет) REFERENCES цвета_модели;
CREATE TABLE согласования (заказ uuid PRIMARY KEY REFERENCES заказы, подтверждение timestamptz NOT NULL DEFAULT now(), редакция int NOT NULL, способ text NOT NULL, цех int NOT NULL REFERENCES цеха, UNIQUE(заказ,цех));
ALTER TABLE выпуск ADD FOREIGN KEY(заказ,цех) REFERENCES согласования(заказ,цех);
CREATE TABLE счета (
 заказ uuid REFERENCES согласования, вид text CHECK(вид IN ('Аванс','Остаток')), сумма numeric(16,2) NOT NULL CHECK(сумма>0),
 выставлен timestamptz NOT NULL DEFAULT now(), PRIMARY KEY(заказ,вид)
);
CREATE TABLE платежи (
 операция text PRIMARY KEY, заказ uuid NOT NULL, вид text NOT NULL, сумма numeric(16,2) NOT NULL CHECK(сумма>0),
 поступил timestamptz NOT NULL DEFAULT now(), FOREIGN KEY(заказ,вид) REFERENCES счета
);
CREATE INDEX платежи_счета ON платежи(заказ,вид);
CREATE VIEW долги AS
 SELECT с.заказ,с.вид,с.сумма,с.сумма-coalesce(sum(п.сумма),0) AS долг
 FROM счета с LEFT JOIN платежи п USING(заказ,вид) GROUP BY с.заказ,с.вид;
CREATE TABLE эталон (LIKE спецификации INCLUDING ALL, FOREIGN KEY(заказ,номер) REFERENCES позиции);
ALTER TABLE выпуск ADD FOREIGN KEY(заказ) REFERENCES заказы;
ALTER TABLE выпуск ADD FOREIGN KEY(цех) REFERENCES цеха;
ALTER TABLE задания ADD FOREIGN KEY(заказ,номер) REFERENCES позиции;
CREATE VIEW эталон_цеха AS SELECT э.* FROM эталон э JOIN выпуск USING(заказ) WHERE цех=CASE current_user WHEN 'reader' THEN 1 WHEN 'reader2' THEN 2 END;
CREATE TABLE конфликты (заказ uuid, данные jsonb, время timestamptz DEFAULT now());
