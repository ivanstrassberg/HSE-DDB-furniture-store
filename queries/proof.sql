SELECT pubname AS публикация, tablename AS таблица, rowfilter AS фильтр
FROM pg_publication_tables
WHERE pubname IN ('pub_office_shop', 'pub_office_shop2')
ORDER BY 1,2;

SELECT subname AS подписка, pid IS NOT NULL AS работает, received_lsn AS позиция
FROM pg_stat_subscription
ORDER BY 1;

WITH факты AS (
    SELECT заказ, 1 AS узел FROM remote.выпуск
    UNION ALL
    SELECT заказ, 2 AS узел FROM remote2.выпуск
), заказы_цехов AS (
    SELECT заказ, count(*) AS копий, min(узел) AS узел
    FROM факты GROUP BY заказ
)
SELECT count(в.заказ) AS выпусков_цо,
       (SELECT count(*) FROM факты WHERE узел=1) AS в_цехе_1,
       (SELECT count(*) FROM факты WHERE узел=2) AS в_цехе_2,
       count(*) FILTER (WHERE ф.копий>1) AS в_обоих,
       count(*) FILTER (WHERE в.заказ IS NULL) AS без_выпуска_цо,
       count(*) FILTER (WHERE ф.заказ IS NULL) AS без_исполнителя,
       count(*) FILTER (WHERE ф.узел<>в.цех OR ф.копий>1) AS неверный_цех
FROM выпуск в FULL JOIN заказы_цехов ф USING(заказ);

WITH задания_цехов AS (
    SELECT заказ, номер, 1 AS узел FROM remote.задания
    UNION ALL
    SELECT заказ, номер, 2 AS узел FROM remote2.задания
)
SELECT в.заказ, в.цех AS назначен, в.число AS ожидается,
       count(з.номер) FILTER (WHERE з.узел=1) AS заданий_1,
       count(з.номер) FILTER (WHERE з.узел=2) AS заданий_2,
       и.учтено AS событий_цо, и.решение
FROM выпуск в
LEFT JOIN задания_цехов з USING(заказ)
LEFT JOIN итог_выпуска и USING(заказ)
GROUP BY в.заказ, в.цех, в.число, и.учтено, и.решение
ORDER BY в.цех,в.заказ;

SELECT источник, count(*) AS событий, count(DISTINCT заказ) AS заказов
FROM журнал_событий GROUP BY источник ORDER BY источник;
