WITH office AS MATERIALIZED (
 SELECT 0 AS ord, 'выпуск' AS таблица, x.цех AS узел, to_jsonb(x) AS запись FROM выпуск x
 UNION ALL
 SELECT 1 AS ord, 'задания' AS таблица, x.цех AS узел, to_jsonb(x) AS запись FROM задания x
 UNION ALL
 SELECT 2 AS ord, 'спецификации' AS таблица, x.цех AS узел, to_jsonb(x) AS запись FROM спецификации x
 UNION ALL
 SELECT 3 AS ord, 'итог_выпуска' AS таблица, x.цех AS узел, to_jsonb(x) AS запись FROM итог_выпуска x
 UNION ALL
 SELECT 4 AS ord, 'запрос_сверки' AS таблица, x.цех AS узел, to_jsonb(x) AS запись FROM запрос_сверки x
 UNION ALL
 SELECT 5 AS ord, 'попытки' AS таблица, в.цех AS узел, to_jsonb(x) AS запись FROM попытки x LEFT JOIN выпуск в USING(заказ)
 UNION ALL
 SELECT 6 AS ord, 'этапы' AS таблица, в.цех AS узел, to_jsonb(x) AS запись FROM этапы x LEFT JOIN выпуск в USING(заказ)
 UNION ALL
 SELECT 7 AS ord, 'ответ_цеха' AS таблица, в.цех AS узел, to_jsonb(x) AS запись FROM ответ_цеха x LEFT JOIN запрос_сверки з USING(код) LEFT JOIN выпуск в USING(заказ)
), shops AS MATERIALIZED (
 SELECT 0 AS ord, 'выпуск' AS таблица, 1 AS узел, to_jsonb(x) AS запись FROM remote.выпуск x
 UNION ALL
 SELECT 1 AS ord, 'задания' AS таблица, 1 AS узел, to_jsonb(x) AS запись FROM remote.задания x
 UNION ALL
 SELECT 2 AS ord, 'спецификации' AS таблица, 1 AS узел, to_jsonb(x) AS запись FROM remote.спецификации x
 UNION ALL
 SELECT 3 AS ord, 'итог_выпуска' AS таблица, 1 AS узел, to_jsonb(x) AS запись FROM remote.итог_выпуска x
 UNION ALL
 SELECT 4 AS ord, 'запрос_сверки' AS таблица, 1 AS узел, to_jsonb(x) AS запись FROM remote.запрос_сверки x
 UNION ALL
 SELECT 5 AS ord, 'попытки' AS таблица, 1 AS узел, to_jsonb(x) AS запись FROM remote.попытки x
 UNION ALL
 SELECT 6 AS ord, 'этапы' AS таблица, 1 AS узел, to_jsonb(x) AS запись FROM remote.этапы x
 UNION ALL
 SELECT 7 AS ord, 'ответ_цеха' AS таблица, 1 AS узел, to_jsonb(x) AS запись FROM remote.ответ_цеха x
 UNION ALL
 SELECT 0 AS ord, 'выпуск' AS таблица, 2 AS узел, to_jsonb(x) AS запись FROM remote2.выпуск x
 UNION ALL
 SELECT 1 AS ord, 'задания' AS таблица, 2 AS узел, to_jsonb(x) AS запись FROM remote2.задания x
 UNION ALL
 SELECT 2 AS ord, 'спецификации' AS таблица, 2 AS узел, to_jsonb(x) AS запись FROM remote2.спецификации x
 UNION ALL
 SELECT 3 AS ord, 'итог_выпуска' AS таблица, 2 AS узел, to_jsonb(x) AS запись FROM remote2.итог_выпуска x
 UNION ALL
 SELECT 4 AS ord, 'запрос_сверки' AS таблица, 2 AS узел, to_jsonb(x) AS запись FROM remote2.запрос_сверки x
 UNION ALL
 SELECT 5 AS ord, 'попытки' AS таблица, 2 AS узел, to_jsonb(x) AS запись FROM remote2.попытки x
 UNION ALL
 SELECT 6 AS ord, 'этапы' AS таблица, 2 AS узел, to_jsonb(x) AS запись FROM remote2.этапы x
 UNION ALL
 SELECT 7 AS ord, 'ответ_цеха' AS таблица, 2 AS узел, to_jsonb(x) AS запись FROM remote2.ответ_цеха x
), diff AS (
 (SELECT * FROM office EXCEPT ALL SELECT * FROM shops)
 UNION ALL
 (SELECT * FROM shops EXCEPT ALL SELECT * FROM office)
), counts AS (
 SELECT ord,таблица,0 AS центр,0 AS первый,0 AS второй,0 AS ошибки FROM (VALUES (0,'выпуск'), (1,'задания'), (2,'спецификации'), (3,'итог_выпуска'), (4,'запрос_сверки'), (5,'попытки'), (6,'этапы'), (7,'ответ_цеха')) t(ord,таблица)
 UNION ALL
 SELECT ord,таблица,count(*) AS центр,0 AS первый,0 AS второй,0 AS ошибки FROM office GROUP BY 1,2
 UNION ALL
 SELECT ord,таблица,0,count(*) FILTER (WHERE узел=1), count(*) FILTER (WHERE узел=2),0 FROM shops GROUP BY 1,2
 UNION ALL
 SELECT ord,таблица,0,0,0,count(*) FROM diff GROUP BY 1,2
)
SELECT таблица,sum(центр)::int AS офис,sum(первый)::int AS цех1,sum(второй)::int AS цех2,sum(ошибки)::int AS расхождения
FROM counts GROUP BY ord,таблица ORDER BY ord;
