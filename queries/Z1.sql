WITH expected AS (SELECT номер FROM позиции WHERE заказ=%(id)s),
tasks AS (SELECT номер FROM remote.задания WHERE заказ=%(id)s),
specs AS (SELECT номер FROM remote.спецификации WHERE заказ=%(id)s)
SELECT номер, e.номер IS NOT NULL AS позиция, t.номер IS NOT NULL AS задание, s.номер IS NOT NULL AS спецификация
FROM expected e FULL JOIN tasks t USING(номер) FULL JOIN specs s USING(номер)
WHERE e.номер IS NULL OR t.номер IS NULL OR s.номер IS NULL ORDER BY 1;
