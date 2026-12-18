const $ = (id) => document.getElementById(id);
const titles = {
  site: "Сайт",
  office: "Центральный офис",
  shop: "Цех 1",
  shop2: "Цех 2",
};
const names = { ...titles, office: "ЦО" };
const esc = (s) =>
  String(s ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
const pill = (v, ok = true) =>
  `<span class="pill ${ok ? "" : "bad"}">${esc(v)}</span>`;
const text = (id, v) => ($(id).textContent = v);
async function api(url, post = false) {
  const r = await fetch("/ops/" + url, {
    method: post ? "POST" : "GET",
    headers: { "X-Forma": "local" },
    cache: "no-store",
  });
  if (r.status === 401 || r.status === 403) location.replace("/");
  const d = await r.json();
  if (!r.ok) throw Error(d.detail || "Ошибка запроса");
  return d;
}
function table(items) {
  return `<table class="matrix"><thead><tr><th>Таблица</th><th>ЦО</th><th>Цех 1</th><th>Цех 2</th><th>Δ</th></tr></thead><tbody>${items.map((x) => `<tr><td>${esc(x.таблица)}</td><td>${x.офис}</td><td>${x.цех1}</td><td>${x.цех2}</td><td>${x.расхождения}</td></tr>`).join("")}</tbody></table>`;
}
let seq = 0,
  retry;
async function refresh(message = "") {
  clearTimeout(retry);
  const ticket = ++seq;
  $("refresh").disabled = true;
  try {
    const { nodes, orders, selected, vertical, matrix, copies, applied } =
      await api(
        "nodes" + ($("order").value ? "?order=" + $("order").value : ""),
      );
    if (ticket !== seq) return;
    text(
      "applied",
      `Витрина сайта · ${nodes[0].catalog?.version ?? "—"} / ЦО · ${nodes[1].catalog?.version ?? "—"} · ${applied ? "Все 8 таблиц соответствуют публикации" : "Применение не подтверждено"}`,
    );
    const issues = nodes.flatMap((x) =>
      x.online ? x.issues : [x.node + " · нет связи"],
    );
    const filters = nodes.reduce((n, x) => n + (x.filters || 0), 0);
    text(
      "topology",
      issues.length
        ? issues.join(" · ")
        : "Состав публикаций и подписок проверен. Фильтры цехов · " +
            filters +
            " из 10",
    );
    text(
      "pending",
      "Ожидают обработки · статусы сайта " +
        (nodes[0].pending ?? "—") +
        " · заявки в ЦО " +
        (nodes[1].pending ?? "—"),
    );
    const lag =
      !vertical ||
      issues.length ||
      filters !== 10 ||
      nodes.some((x) => x.pending) ||
      !applied ||
      copies.length !== 8 ||
      copies.some((x) => !x.same) ||
      vertical?.расхождения > 0 ||
      !matrix?.length ||
      matrix.some((r) => r.расхождения) ||
      nodes.some((x) => !x.online) ||
      nodes.flatMap((x) => x.subs).filter((x) => x.active).length !== 6;
    if (lag)
      retry = setTimeout(() => {
        if (!$("live").hidden) refresh();
      }, 3000);
    text(
      "notice",
      [
        message,
        lag
          ? "Ожидаем согласования данных. Автоматическая сверка через 3 с."
          : "",
      ]
        .filter(Boolean)
        .join("  "),
    );
    text("asof", "Обновлено в " + new Date().toLocaleTimeString("ru-RU"));
    $("nodes").innerHTML = nodes
      .map(
        ({ node: n, online, total }) =>
          `<section><div class="between"><h3>${titles[n]}</h3>${pill(online ? "В сети" : "Сбой", online)}</div><p><strong>${total ?? "—"}</strong><small>${(n.startsWith("shop") ? ["выпуск", "выпуска", "выпусков"] : ["заказ", "заказа", "заказов"])[total % 100 >= 11 && total % 100 <= 14 ? 2 : total % 10 === 1 ? 0 : total % 10 >= 2 && total % 10 <= 4 ? 1 : 2]}</small></p><div class="row"><small>${esc(n)}</small><button data-node="${n}" ${online ? "" : "disabled"}>Обработать</button></div></section>`,
      )
      .join("");
    $("order").innerHTML = orders
      .map(
        (x) =>
          `<option value="${x.заказ}" ${x.заказ === selected ? "selected" : ""}>№ ${x.заказ.slice(-8).toUpperCase()} · ${esc(x.состояние)}${x.цех ? " · Цех " + x.цех : ""}</option>`,
      )
      .join("");
    $("trace").innerHTML = orders.length
      ? nodes
          .map(
            (x) =>
              `<div class="${x.trace ? "" : "none"}"><small>${titles[x.node]}</small><b>${x.online ? esc(x.trace || "Нет записи") : "Нет связи"}</b></div>`,
          )
          .join("")
      : "Список заказов ЦО недоступен или пуст";
    $("copies").innerHTML = copies.length
      ? `<table class="matrix"><thead><tr><th>Таблица</th><th>Сайт</th><th>ЦО</th><th>Данные</th></tr></thead><tbody>${copies.map((x) => `<tr><td>${esc(x.name)}</td><td>${x.site}</td><td>${x.office}</td><td>${pill(x.same ? "Совпадают" : "Различие", x.same)}</td></tr>`).join("")}</tbody></table>`
      : "Сверка недоступна";
    $("audit").disabled = !orders.find((x) => x.заказ === selected)?.цех;
    const subs = nodes.flatMap((x) => x.subs);
    text("active", subs.filter((x) => x.active).length + " из 6 активны");
    $("subs").innerHTML =
      subs
        .map((x) => {
          const [, src, dest] = x.subname.split("_");
          return `<div><span>${names[src]} → ${names[dest]}</span><code>${esc(x.lsn || "—")}</code>${pill(x.active ? "Активна" : "Пауза", x.active)}</div>`;
        })
        .join("") || "Нет данных";
    if (matrix?.length) {
      const diff = matrix.reduce((s, x) => s + x.расхождения, 0);
      $("diff").innerHTML = pill(
        diff ? "Различий · " + diff : "Расхождений нет",
        !diff,
      );
      const { цех1: a, цех2: b } = matrix[0],
        pct = (n) => (100 * n) / Math.max(a + b, 1) + "%";
      $("parts").innerHTML =
        `<div><span style="width:${pct(a)}"></span><span style="width:${pct(b)}"></span></div><div class="between"><b>Цех 1 · ${a}</b><small>Выпуски</small><b>Цех 2 · ${b}</b></div>`;
      $("matrix").innerHTML = table(matrix);
    } else {
      text("diff", "");
      text("parts", "");
      text("matrix", "Сверка требует связи с ЦО и обоими цехами.");
    }
    text(
      "vertical",
      vertical
        ? `П1 · ${vertical.цен} цен, П2 · ${vertical.описаний} описаний. По архиву редакций восстановлено ${vertical.восстановлено} из ${vertical.позиций} позиций. Расхождения · ${vertical.расхождения}.`
        : "",
    );
  } catch (e) {
    text("notice", "Не удалось обновить данные. " + e.message);
  } finally {
    if (ticket === seq) $("refresh").disabled = false;
  }
}
$("nodes").onclick = async (e) => {
  const node = e.target.dataset.node;
  if (!node) return;
  e.target.disabled = true;
  try {
    const r = await api("tick/" + node, true);
    await refresh(
      titles[node] +
        (r.done
          ? " · Локальная обработка завершена"
          : " · Фоновая обработка уже выполняется"),
    );
  } catch (err) {
    await refresh(err.message);
  }
};
$("refresh").onclick = $("order").onchange = () => {
  text("result", "");
  refresh();
};
$("audit").onclick = async () => {
  const id = $("order").value;
  text("result", "Сверка…");
  try {
    const r = await fetch("/api/admin/audit", {
      method: "POST",
      headers: { "X-Forma": "local", "Content-Type": "application/json" },
      body: JSON.stringify({ id }),
    });
    const d = await r.json();
    if (id !== $("order").value) return;
    if (!r.ok) throw Error(d.detail);
    $("result").innerHTML = Object.entries(d)
      .map(([k, v], i) =>
        pill(
          ["Комплектность", "Спецификации", "Журнал"][i] +
            " · " +
            (v.length ? "различий " + v.length : "совпадает"),
          !v.length,
        ),
      )
      .join(" ");
    for (const v of Object.values(d))
      if (v.length)
        $("result").append(document.createTextNode(JSON.stringify(v)));
  } catch (e) {
    if (id === $("order").value) text("result", e.message);
  }
};
let timer,
  version = 0;
async function check() {
  clearTimeout(timer);
  const t = ++version;
  try {
    const { phase, log, clean, matrix } = await api("tests");
    if (t !== version) return;
    const tests = log.filter((x) => x.startsWith("PASS "));
    const running = phase === "running";
    $("run").disabled = running;
    $("download").hidden = phase !== "passed";
    $("progress").value = tests.length;
    if (phase !== "idle") {
      text(
        "score",
        phase === "failed"
          ? "Проверка прервана"
          : `${tests.length} из 60 · ${phase === "passed" ? "все проверки пройдены" : "идёт проверка"}`,
      );
      text(
        "explain",
        clean
          ? "Временные базы удалены. Результаты относятся к отдельному стенду."
          : running
            ? [...log].reverse().find((x) => !x.startsWith("PASS ")) ||
              "Подготовка"
            : "Очистка не подтверждена. Проверьте журнал сервера.",
      );
    }
    text(
      "error",
      phase === "failed"
        ? "Подробности ошибки в журнале приложения. Проверьте доступность PostgreSQL 16."
        : "",
    );
    $("log").innerHTML = tests.length
      ? [...tests]
          .reverse()
          .map((s) => {
            const i = s.indexOf(" · ");
            return `<div><b>✓ ${esc(s.slice(5, i))}</b><small>${esc(s.slice(i + 3))}</small></div>`;
          })
          .join("")
      : "Здесь появятся пройденные проверки.";
    $("labMatrix").innerHTML = matrix
      ? table(matrix)
      : "Результаты появятся после завершения.";
    $("focus").innerHTML = [
      "Остановка второго цеха",
      "Задержка обратного канала",
      "Подмена ширины на 1 мм",
      "Ошибочный фильтр публикации",
      "Подмена цены в П1",
      "Два разрыва связи",
    ]
      .map(
        (s, i) =>
          `<p>${s}<small>${esc(
            tests
              .find((x) => x.startsWith("PASS " + [23, 25, 30, 55, 56, 59][i] + ". "))
              ?.split(" · ")
              .slice(1)
              .join(" · ") || "Проверка № " + [23, 25, 30, 55, 56, 59][i],
          )}</small></p>`,
      )
      .join("");
    if (running) timer = setTimeout(check, 750);
  } catch (e) {
    text("error", "Нет связи с приложением. Повторяем запрос…");
    timer = setTimeout(check, 2500);
  }
}
function switchTab(lab) {
  $("live").hidden = lab;
  $("lab").hidden = !lab;
  $("liveBtn").classList.toggle("active", !lab);
  $("labBtn").classList.toggle("active", lab);
  if (lab) check();
  else refresh();
}
$("run").onclick = async () => {
  $("run").disabled = true;
  try {
    await api("tests", true);
  } catch (e) {
    text("error", e.message);
    $("run").disabled = false;
    return;
  }
  check();
};
$("testLink").onclick = $("labBtn").onclick = () => switchTab(true);
$("liveBtn").onclick = () => switchTab(false);
switchTab(location.hash === "#tests");
