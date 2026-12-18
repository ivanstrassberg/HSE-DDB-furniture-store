WITH local_log AS (SELECT * FROM журнал_событий WHERE заказ=%(id)s AND источник=(select 'Цех '||цех from выпуск where заказ=%(id)s)),
origin AS MATERIALIZED (SELECT * FROM remote.этапы WHERE заказ=%(id)s),
reply AS (
 SELECT последний FROM запрос_сверки JOIN ответ_цеха USING(код)
 WHERE заказ=%(id)s AND решение='Проверено' ORDER BY создан DESC LIMIT 1
), numbers AS (
 SELECT generate_series(1,greatest((SELECT max(событие) FROM origin),(SELECT последний FROM reply),(SELECT max(событие) FROM local_log))) AS событие
)
SELECT событие, o.вид AS цех, l.вид AS офис, (SELECT последний FROM reply) AS подтверждено
FROM numbers LEFT JOIN origin o USING(событие) LEFT JOIN local_log l USING(событие)
WHERE o.событие IS NULL OR l.событие IS NULL OR to_jsonb(o) IS DISTINCT FROM to_jsonb(l)
   OR (событие=(SELECT max(событие) FROM origin) AND событие>coalesce((SELECT последний FROM reply),0))
ORDER BY 1;
