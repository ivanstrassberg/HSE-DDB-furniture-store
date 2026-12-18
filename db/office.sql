CREATE TABLE подразделения (код int PRIMARY KEY, название text NOT NULL UNIQUE);
CREATE TABLE должности (код int PRIMARY KEY, название text NOT NULL UNIQUE);
CREATE TABLE сотрудники (
 табельный int PRIMARY KEY, фио text NOT NULL, подразделение int NOT NULL REFERENCES подразделения,
 должность int NOT NULL REFERENCES должности
);
CREATE TABLE личные_карточки (табельный int PRIMARY KEY REFERENCES сотрудники, рождение date, адрес text, телефон text);
CREATE TABLE цеха (код int PRIMARY KEY, название text UNIQUE NOT NULL, действует boolean NOT NULL);
INSERT INTO цеха VALUES (1,'Основной цех',true),(2,'Второй цех',true);
INSERT INTO подразделения VALUES(1,'Продажи'),(2,'Бухгалтерия'),(3,'Кадры');
INSERT INTO должности VALUES(1,'Менеджер'),(2,'Бухгалтер'),(3,'Специалист');
INSERT INTO сотрудники SELECT i, 'Сотрудник '||i,1+(i-1)%3,1+(i-1)%3 FROM generate_series(1,30) i;
INSERT INTO личные_карточки SELECT i, date '1990-01-01'+i,'Учебная улица, '||i,'000-'||i FROM generate_series(1,30) i;
