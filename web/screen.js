const $ = (id) => document.getElementById(id);
const titles = {
  client: "Каталог мебели",
  manager: "Согласование заказов",
  finance: "Счета и платежи",
  shop: "Задания цеха № 1",
  shop2: "Задания цеха № 2",
  admin: "Администрирование",
};
const roles = {
  client: "Покупатель",
  manager: "Менеджер",
  finance: "Бухгалтерия",
  shop: "Мастер цеха 1",
  shop2: "Мастер цеха 2",
  admin: "Администратор",
};
const nodes = {
  site: "Сайт",
  office: "Центральный офис",
  shop: "Цех № 1",
  shop2: "Цех № 2",
};
let role = "client",
  person,
  id = null,
  data,
  basket = [],
  edit = [],
  historyMode = false;
let dirty = false,
  busy = false,
  timer;
let ticket = crypto.randomUUID(),
  viewVersion = 0;
const money = (v) => Number(v).toLocaleString("ru-RU") + " ₽";
const short = (v) => "№ " + v.slice(-8).toUpperCase();
const esc = (v) =>
  String(v ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
const date = (v) =>
  v
    ? new Date(v).toLocaleString("ru-RU", { timeZone: "Europe/Moscow" })
    : "Ожидается";
function notice(t = "", error = false) {
  $("msg").textContent = t;
  $("msg").className = error ? "error" : "";
}
async function request(path, b) {
  const res = await fetch(
    "/api/" + role + path,
    b
      ? {
          method: "POST",
          headers: {
            "X-Forma": "local",
            "X-Session": person.session,
            "Content-Type": "application/json",
          },
          body: JSON.stringify(b),
        }
      : { headers: { "X-Session": person.session } },
  );
  if (res.status === 401 || res.status === 403 || res.status === 412)
    location.replace("/");
  const result = await res.json();
  if (!res.ok) throw Error(result.detail || "Ошибка запроса");
  return result;
}
function go(order = null, history = false) {
  if (busy) return;
  if (
    dirty &&
    !confirm("Изменения заказа не сохранены. Продолжить без сохранения?")
  )
    return;
  dirty = false;
  $("screen").replaceChildren();
  $("actions").replaceChildren();
  id = order;
  historyMode = history;
  notice();
  load();
}
async function load() {
  clearTimeout(timer);
  if (dirty) return notice("Сохраните изменения или сбросьте правки.", true);
  const current = role,
    requestVersion = ++viewVersion;
  try {
    const r = await request(id ? "?id=" + id : "");
    if (current !== role || requestVersion !== viewVersion) return;
    data = r;
    id = r.selected?.заказ || null;
    $("title").textContent =
      role === "client" && historyMode ? "Мои заказы" : titles[role];
    $("node").textContent =
      nodes[r.node] + (r.version ? "   /   Витрина " + r.version : "");
    $("actions").innerHTML =
      (role === "client"
        ? `<button onclick="go(null,${!historyMode})">${historyMode ? "К каталогу" : "Мои заказы"}</button>`
        : "") +
      '<button id="profile" onclick="profileBox()">Профиль</button><button onclick="notice();load()">Обновить</button>';
    $("screen").innerHTML =
      role === "client" && !historyMode
        ? catalog()
        : role === "admin"
          ? admin()
          : orders();
    if (
      role === "client" &&
      historyMode &&
      !["Закрыт", "Отказ", "Отменён"].includes(r.selected?.состояние)
    )
      timer = setTimeout(function poll() {
        if (
          !busy &&
          requestVersion === viewVersion &&
          !$("lookup")?.value &&
          !document.querySelector("dialog[open], #response") &&
          !document.querySelector("details[open]:not(#thread)")
        )
          load();
        else if (requestVersion === viewVersion) timer = setTimeout(poll, 3000);
      }, 3000);
    if ($("msg").textContent.startsWith("Статус давно")) notice();
    if (r.catalog_lag && !historyMode)
      notice(
        "Витрина обновляется. При долгой задержке администратор может опубликовать полный снимок.",
        true,
      );
    if (
      r.stale ||
      (role === "client" &&
        historyMode &&
        ["В работе", "Принят цехом", "Задания выданы", "Приостановлен"].includes(
          r.selected?.состояние,
        ) &&
        Date.now() - Date.parse(r.selected.сверка || r.selected.расчет) > 30000)
    )
      notice(
        "Статус давно не подтверждался. Отображаются последние полученные данные.",
        true,
      );
  } catch (e) {
    if (requestVersion !== viewVersion) return;
    $("actions").innerHTML = '<button onclick="load()">Повторить</button>';
    $("screen").replaceChildren();
    notice(e.message, true);
  }
}
async function send(action, b = {}, msg = "Изменения сохранены") {
  if (busy) return;
  if (dirty && action !== "edit")
    return notice("Сначала сохраните состав заказа.", true);
  busy = true;
  const submittedRole = role;
  try {
    await request("/" + action, { id, ...b });
    if (submittedRole !== role) return;
    if (action === "order") {
      window.scrollTo(0, 0);
      id = b.id;
      basket = [];
      keepCart();
      historyMode = true;
      ticket = crypto.randomUUID();
    }
    dirty = false;
    notice(msg);
    await load();
  } catch (e) {
    notice(e.message, true);
  } finally {
    busy = false;
  }
}
function options(list, keys, sel) {
  return list
    .filter((x) => keys.includes(x.код))
    .map(
      (x) =>
        `<option value="${x.код}" ${x.код === sel ? "selected" : ""}>${esc(x.название)}</option>`,
    )
    .join("");
}
const fields = ["ширина", "глубина", "высота"];
const dimensions = (x) => fields.map((k) => x[k]).join(" × ") + " мм";
function inputs(x, prefix, i = null) {
  return `<div class="sizes">${fields.map((k, j) => `<label>${["Ширина", "Глубина", "Высота"][j]}, мм<input type="number" min="100" max="5000" value="${x[k]}" id="${prefix}${j}" ${i === null ? "" : `oninput="edit[${i}].${k}=+this.value"`}></label>`).join("")}</div><label class="note">Комментарий для мастера<input id="${prefix}note" maxlength="500" placeholder="Например, скруглить углы" value="${esc(x.примечание)}" ${i === null ? "" : `oninput="edit[${i}].примечание=this.value"`}></label>`;
}
function picker(m) {
  return `<div class="line"><div class="between"><div class="row"><img class="thumb" alt="${esc(m.название)}" width="96" height="80" src="${esc(m.photos[0]?.ссылка || fallback(m))}" onclick="product(${m.код})"><div><span class="sku">${esc(m.артикул)}</span><h3>${esc(m.название)}</h3><small>${m.ширина} × ${m.глубина} × ${m.высота} мм</small><button class="link" onclick="product(${m.код})">Описание и фото</button></div></div><div class="price">${money(m.цена)}</div></div>
 <div class="row end"><label>Материал<select id="m${m.код}">${options(data.materials, m.материалы)}</select></label><label>Цвет<select id="c${m.код}">${options(data.colors, m.цвета)}</select></label><label>Штук<input id="q${m.код}" type="number" min="1" value="1"></label>
 <button class="primary" id="add${m.код}" onclick="add(${m.код})">Добавить</button></div>
 <details class="custom" id="custom${m.код}"><summary>Свои размеры и комментарий</summary>${inputs(m, "d" + m.код + "_")}</details></div>`;
}
function catalog() {
  return `<div class="grid"><section><div class="between"><h2>Коллекция</h2><select aria-label="Категория" onchange="filterModels(this.value)"><option value="">Все категории</option>${options(
    data.categories,
    data.categories.map((x) => x.код),
  )}</select></div><div id="products">${data.models.map(picker).join("")}</div></section><section id="cart">${cart()}</section></div>`;
}
function filterModels(v) {
  $("products").innerHTML = data.models
    .filter((m) => !v || m.категория === +v)
    .map(picker)
    .join("");
}
function add(code) {
  const qty = +$("q" + code).value;
  if (!Number.isInteger(qty) || qty < 1 || qty > 1000)
    return notice("Проверьте количество", true);
  const dimensions = Object.fromEntries(
    fields.map((k, j) => [k, +$("d" + code + "_" + j).value]),
  );
  if (
    Object.values(dimensions).some(
      (x) => !Number.isInteger(x) || x < 100 || x > 5000,
    )
  )
    return notice("Размеры от 100 до 5000 мм, целыми числами.", true);
  notice();
  basket.push({
    ...dimensions,
    примечание: $("d" + code + "_note").value.trim(),
    модель: code,
    цена: data.models.find((m) => m.код === code).цена,
    материал: +$("m" + code).value,
    цвет: +$("c" + code).value,
    количество: qty,
  });
  ticket = crypto.randomUUID();
  $("cart").innerHTML = cart();
  if (innerWidth < 851) $("cart").scrollIntoView({ behavior: "smooth" });
}
function revise(i) {
  const x = basket[i],
    m = data.models.find((v) => v.код === x.модель);
  if (!m) return notice("Модель недоступна", true);
  const box = document.createElement("dialog");
  box.innerHTML = `<form><h2>${esc(m.название)}</h2><div class="row end"><label>Материал<select id="changeMat">${options(data.materials, m.материалы, x.материал)}</select></label><label>Цвет<select id="changeCol">${options(data.colors, m.цвета, x.цвет)}</select></label><label>Штук<input id="changeQty" type="number" min="1" max="1000" required value="${x.количество}"></label></div>${inputs(x, "change")}<div class="row"><button id="applyEdit" class="primary">Сохранить</button><button type="button" id="discard">Отмена</button></div></form>`;
  document.body.appendChild(box);
  box
    .querySelectorAll("input[type=number]")
    .forEach((el) => (el.required = true));
  box.onclose = () => box.remove();
  $("discard").onclick = () => box.close();
  box.querySelector("form").onsubmit = (e) => {
    e.preventDefault();
    Object.assign(x, {
      цена: m.цена,
      цвет: +$("changeCol").value,
      материал: +$("changeMat").value,
      количество: +$("changeQty").value,
      примечание: $("changenote").value.trim(),
    });
    fields.forEach((k, j) => (x[k] = +$("change" + j).value));
    ticket = crypto.randomUUID();
    $("cart").innerHTML = cart();
    box.close();
  };
  box.showModal();
}
function cart() {
  keepCart();
  return (
    "<h2>Ваш заказ</h2>" +
    (basket.length
      ? basket
          .map((x, i) => {
            const m = data.models.find((v) => v.код === x.модель);
            return `<div class="line"><div class="between"><strong>${esc(m?.название || "Модель снята")}</strong><div class="row"><button onclick="revise(${i})">Изменить</button><button onclick="basket.splice(${i},1);ticket=crypto.randomUUID();$('cart').innerHTML=cart()">Убрать</button></div></div><small>${esc(data.materials.find((y) => y.код === x.материал)?.название || "Недоступно")} · ${esc(data.colors.find((y) => y.код === x.цвет)?.название || "Недоступно")} · ${esc(dimensions(x))}</small>${x.примечание ? `<small>${esc(x.примечание)}</small>` : ""}<div>${esc(x.количество)} × ${money(x.цена)}</div></div>`;
          })
          .join("") +
        `<div class="between total">Итого <b class="price">${money(basket.reduce((s, x) => s + x.количество * x.цена, 0))}</b></div><button id="submit" class="block warm" onclick="send('order',{items:basket,id:ticket},'Заказ отправлен')">Отправить заказ</button>`
      : '<p class="meta">Выберите мебель и укажите количество изделий.</p>')
  );
}
function orders() {
  const r = data.selected;
  if (!r) return "<section>Пока нет заказов</section>";
  edit = data.lines.map((x) => ({ ...x }));
  return `<div class="grid orders"><div>${role === "finance" ? arrears() : ""}<input id="lookup" aria-label="Поиск заказа" placeholder="Номер или статус" oninput="document.querySelectorAll('aside button').forEach(el=>el.hidden=!el.textContent.toLowerCase().includes(this.value.toLowerCase().trim()))"><aside>${data.orders.map((x) => `<button class="${x.заказ === id ? "current" : ""}" onclick="go('${x.заказ}',true)">${short(x.заказ)}<small>${esc(x.состояние)}</small></button>`).join("")}</aside></div><div><section>
 <div class="between"><h2>Заказ ${short(id)}</h2><span class="tag">${esc(r.состояние)}</span></div>
 <p class="meta">${["shop", "shop2"].includes(role) ? "ЦО учёл событий: " + (r.учтено || 0) : esc(r.имя) + " · " + date(r.создан) + " · " + (role === "client" ? "Статус на " + date(r.расчет) + (r.сверка ? " · Сверка с цехом " + date(r.сверка) : "") : "Редакция " + r.редакция + (r.цех ? " · Цех № " + r.цех : ""))}</p>
 ${["shop", "shop2"].includes(role) ? shop() : lines()}
 ${role === "manager" ? assignment() : ""}
 ${role === "manager" && r.состояние === "Согласование" ? manager() : ""}
 ${role === "manager" && r.состояние === "На уточнении" ? `<button class="primary" id="resume" onclick="send('resume',{revision:data.selected.редакция})">Вернуть на согласование</button>` : ""}
 ${role === "manager" && r.состояние === "Ожидает аванса" ? `<div class="info">Цех ${r.цех} получит заказ после внесения аванса. Осталось внести ${money(data.debts.find((x) => x.вид === "Аванс")?.долг)}.</div>` : ""}
 ${role === "finance" ? finance() : ""}</section>${journal()}</div></div>`;
}
function choices(x, i) {
  const m = data.models.find((v) => v.код === x.модель);
  if (!m) return "";
  return `<label>Материал<select onchange="edit[${i}].материал=+this.value;changed()">${options(data.materials, m.материалы, x.материал)}</select></label><label>Цвет<select onchange="edit[${i}].цвет=+this.value;changed()">${options(data.colors, m.цвета, x.цвет)}</select></label>`;
}
function editor() {
  return (
    edit
      .map(
        (x, i) =>
          `<div class="row end line-edit"><label>${esc(x.название)}<input type="number" value="${x.количество}" oninput="edit[${i}].количество=+this.value"></label><label>Цена, ₽<input type="number" value="${x.цена}" oninput="edit[${i}].цена=+this.value"></label>${choices(x, i)}${inputs(x, "edit" + i + "_", i)}<button onclick="changed();edit.splice(${i},1);$('edit').innerHTML=editor()">Удалить</button></div>`,
      )
      .join("") +
    `<div class="row total"><select id="extra">${data.models
      .filter((x) => x.доступна)
      .map((x) => `<option value="${x.код}">${esc(x.название)}</option>`)
      .join(
        "",
      )}</select><button onclick="extraItem()">Добавить</button><button onclick="send('edit',{items:edit,revision:data.selected.редакция})">Сохранить</button><button onclick="dirty=false; notice();load()">Сбросить</button></div>`
  );
}
function extraItem() {
  if (!$("extra").value) return;
  changed();
  const m = data.models.find((x) => x.код === +$("extra").value);
  edit.push({
    ширина: m.ширина,
    глубина: m.глубина,
    высота: m.высота,
    модель: m.код,
    материал: m.материалы[0],
    цвет: m.цвета[0],
    название: m.название,
    количество: 1,
    цена: m.цена,
  });
  $("edit").innerHTML = editor();
}
function journal() {
  return data.events
    ? `<section><h2>Журнал событий</h2><table>${data.events.map((x) => `<tr><td>${date(x.время)}</td><td>${x.источник} · ${x.событие}</td><td>${esc(x.вид)}<small>${esc(x.пояснение)}</small></td><td>${x.номер ? "Позиция " + x.номер + " / " + x.попытка + (x.единица ? " · шт. " + x.единица : "") : ""}</td></tr>`).join("")}</table></section>`
    : "";
}
async function init() {
  const r = await fetch("/auth/me");
  if (!r.ok) {
    location.replace("/login");
    return;
  }
  person = await r.json();
  role =
    person.role === "master"
      ? person.shop === 1
        ? "shop"
        : "shop2"
      : person.role;
  if (location.pathname !== person.home) {
    location.replace(person.home);
    return;
  }
  $("person").innerHTML = `${esc(person.name)}<small>${roles[role]}</small>`;
  $("nav").innerHTML = role === "admin" ? '<a href="/demo">Демо РБД →</a>' : "";
  if (role === "client") restoreCart();
  document.title = titles[role] + " · Форма";
  load();
}
init();
