WITH pairs AS (
 SELECT номер, to_jsonb(e) AS эталон,(to_jsonb(s)-'цех') AS цех
 FROM (SELECT * FROM remote.эталон_цеха WHERE заказ=%(id)s) e
 FULL JOIN (SELECT * FROM спецификации WHERE заказ=%(id)s) s USING(номер)
)
SELECT номер, k AS поле,эталон->k AS ожидалось,цех->k AS получено
FROM pairs, LATERAL jsonb_object_keys(coalesce(эталон,цех)) k
WHERE эталон->k IS DISTINCT FROM цех->k ORDER BY 1,2;
