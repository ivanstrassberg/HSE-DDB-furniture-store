CREATE TABLE учётные_записи (
    логин text PRIMARY KEY CHECK(логин=lower(логин)),
    хеш text NOT NULL,
    роль text NOT NULL CHECK(роль IN ('client','manager','finance','master','admin')),
    имя text NOT NULL,
    клиент uuid UNIQUE,
    табельный int UNIQUE,
    цех int CHECK(цех IN (1,2)),
    CHECK((роль='client')=(клиент IS NOT NULL)),
    CHECK((роль='master')=(цех IS NOT NULL)),
    CHECK((роль IN ('manager','finance'))=(табельный IS NOT NULL))
);
ALTER TABLE учётные_записи ADD активна boolean NOT NULL DEFAULT true;
