SELECT (SELECT count(*) FROM состав_редакции) AS позиций,
       (SELECT count(*) FROM п1) AS цен,
       (SELECT count(*) FROM п2) AS описаний,
       (SELECT count(*) FROM позиции) AS восстановлено,
       (SELECT count(*) FROM отклонения_позиций) AS расхождения;
