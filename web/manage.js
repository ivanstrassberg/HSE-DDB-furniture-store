let adminTab = 0,
  accounts = [],
  refTable = "категории";
const priceDrafts = new Map();
const references = {
  категории: "Категории",
  материалы: "Материалы",
  типы_материалов: "Типы материалов",
  цвета: "Цвета",
  подразделения: "Подразделения",
  должности: "Должности",
  цеха: "Цеха",
};
function admin() {
  if (adminTab === 3) setTimeout(loadAccounts, 0);
  return `<div class="row tabs">${["Каталог", "Справочники", "Сотрудники", "Учётные записи", "Конфликты"].map((x, i) => `<button class="${adminTab === i ? "primary" : ""}" onclick="adminTab=${i};load()">${x}</button>`).join("")}</div><div class="grid admin"><section>${[priceTable, refList, staffTable, () => '<div id="accounts">Загрузка…</div>', conflicts][adminTab]()}</section><div><section><h2>Демонстрационная панель</h2><p>Проверьте доставку данных между узлами и разделение заказов по цехам.</p><a class="launch" id="demo" href="/demo">Открыть панель РБД →</a></section><section><h2>Публикация</h2><p>Сохраните изменения каталога, затем отправьте их на сайт.</p><div class="row"><button class="primary" id="publish" onclick="publishCatalog(false)">Опубликовать</button><button onclick="publishCatalog(true)">Полный снимок</button></div><p class="meta">Полный снимок обновит весь каталог на сайте.</p></section></div></div>`;
}
function publishCatalog(full) {
  if (priceDrafts.size)
    return notice("Сохраните или сбросьте черновики цен.", true);
  send("publish", { full }, "Изменения опубликованы");
}
function priceTable() {
  return `<div class="between"><h2>Модели</h2><button onclick="modelBox()">Новая модель</button></div><div class="row"><button id="saveAll" onclick="savePrices()">Сохранить все</button><button onclick="priceDrafts.clear();load()">Сбросить цены</button><small id="draftCount">Черновиков · ${priceDrafts.size}</small></div><table><tr><th>Модель</th><th>Цена, ₽</th><th>На сайте</th><th></th></tr>${data.models
    .map((m) => {
      const k = m.код,
        b = priceDrafts.get(k);
      return `<tr><td><button class="link" id="model${k}" onclick="modelBox(${k})">${esc(m.название)}</button><small>${esc(m.артикул)}</small></td><td><input class="amount" type="number" id="p${k}" value="${esc(b?.price ?? m.цена)}" oninput="draftPrice(${k})"></td><td><input type="checkbox" id="a${k}" ${(b?.active ?? m.доступна) ? "checked" : ""} onchange="draftPrice(${k})"></td><td><button id="save${k}" onclick="savePrices(${k})">Сохранить</button></td></tr>`;
    })
    .join("")}</table>`;
}
function draftPrice(code) {
  const m = data.models.find((x) => x.код === code);
  const x = priceDrafts.get(code) || { code, before: m.цена, was: m.доступна };
  Object.assign(x, {
    price: $("p" + code).value,
    active: $("a" + code).checked,
  });
  if (+x.price === +x.before && x.active === x.was) priceDrafts.delete(code);
  else priceDrafts.set(code, x);
  $("draftCount").textContent = "Черновиков · " + priceDrafts.size;
}
async function savePrices(code) {
  if (busy) return;
  const changes = [...priceDrafts.values()]
    .filter((x) => !code || x.code === code)
    .map((x) => ({ ...x }));
  if (!changes.length) return notice("Нет изменений");
  busy = true;
  try {
    await request("/prices", { changes });
    for (const x of changes) {
      const cur = priceDrafts.get(x.code);
      if (cur?.price === x.price && cur.active === x.active)
        priceDrafts.delete(x.code);
      else if (cur) Object.assign(cur, { before: x.price, was: x.active });
    }
    await load();
    notice("Изменения сохранены");
  } catch (e) {
    notice(e.message, true);
  } finally {
    busy = false;
  }
}
window.addEventListener("beforeunload", (e) => {
  if (priceDrafts.size || dirty) {
    e.preventDefault();
    e.returnValue = true;
  }
});
function selectRef(k, label, items, v) {
  return `<label>${label}<select name="${k}" id="f_${k}">${options(
    items,
    items.map((x) => x.код),
    v,
  )}</select></label>`;
}
function checkbox(k, label, checked) {
  return `<label class="inline"><input name="${k}" type="checkbox" ${checked ? "checked" : ""}>${esc(label)}</label>`;
}
async function change(action, b) {
  await request("/" + action, b);
  await load();
  notice("Изменения сохранены");
}
function refList() {
  return (
    `<div class="between"><select id="refTable" onchange="refTable=this.value;load()">${Object.entries(
      references,
    )
      .map(
        ([k, v]) =>
          `<option value="${k}" ${refTable === k ? "selected" : ""}>${v}</option>`,
      )
      .join(
        "",
      )}</select>${refTable === "цеха" ? "" : '<button onclick="refBox()">Добавить</button>'}</div>` +
    data[refTable]
      .map(
        (x) =>
          `<div class="line between"><div>${x.код} · ${esc(x.название)}${x.архив ? " · Архив" : x.действует === false ? " · Недоступен" : ""}<small>${esc(data.types.find((y) => y.код === x.тип)?.название)}</small></div><button onclick="refBox(${x.код})">Изменить</button></div>`,
      )
      .join("")
  );
}
function refBox(code) {
  const table = refTable,
    x = data[table].find((y) => y.код === code) || {};
  popup(
    references[table],
    field("name", "Название", x.название) +
      (table === "материалы"
        ? selectRef("type", "Тип", data.types, x.тип)
        : "") +
      (table === "цеха"
        ? checkbox("active", "Доступен для новых заказов", x.действует)
        : ["подразделения", "должности"].includes(table)
          ? ""
          : checkbox("archive", "В архиве", x.архив)),
    (b) =>
      change(table === "цеха" ? "workshop" : "reference", {
        table,
        code,
        expected: x.etag,
        name: b.name,
        type: +b.type,
        archive: !!b.archive,
        active: !!b.active,
      }),
  );
}
async function jpeg(file) {
  const img = await createImageBitmap(file),
    canvas = document.createElement("canvas");
  const scale = Math.min(1, 720 / Math.max(img.height, img.width));
  canvas.height = img.height * scale;
  canvas.width = img.width * scale;
  const ctx = canvas.getContext("2d");
  ctx.fillStyle = "white";
  ctx.fillRect(0, 0, canvas.width, canvas.height);
  ctx.drawImage(img, 0, 0, canvas.width, canvas.height);
  img.close();
  return {
    ссылка: canvas.toDataURL("image/jpeg", 0.82),
    подпись: file.name.slice(0, 120),
  };
}
function modelBox(code) {
  if (priceDrafts.has(code))
    return notice("Сначала сохраните цену этой строки.", true);
  const x = data.models.find((y) => y.код === code) || {
    доступна: true,
    photos: [],
    материалы: [],
    цвета: [],
  };
  const keys = ["ширина", "глубина", "высота", "масса", "гарантия", "цена"];
  const body =
    field("название", "Название", x.название) +
    field("артикул", "Артикул", x.артикул) +
    selectRef("категория", "Категория", data.категории, x.категория) +
    field("описание", "Описание", x.описание) +
    `<div class="sizes">${keys.map((k, i) => field(k, ["Ширина, мм", "Глубина, мм", "Высота, мм", "Масса, кг", "Гарантия, мес.", "Цена, ₽"][i], x[k], "number")).join("")}</div>` +
    checkbox("доступна", "В продаже", x.доступна) +
    ["материалы", "цвета"]
      .map(
        (k) =>
          `<b>${references[k]}</b><div class="row">${data[k].map((y) => checkbox(k + y.код, y.название + (y.архив ? " · Архив" : ""), x[k].includes(y.код))).join("")}</div>`,
      )
      .join("") +
    `<b>Фотографии</b>` +
    x.photos
      .map(
        (v, i) =>
          `<div class="row"><img alt="" width="58" src="${esc(v.ссылка)}">${field("caption" + i, "Подпись", v.подпись, "text", true)}${checkbox("remove" + i, "Убрать", false)}</div>`,
      )
      .join("") +
    '<label>Добавить файлы, всего до 5<input type="file" id="photos" accept="image/*" multiple></label>';
  popup(code ? "Карточка модели" : "Новая модель", body, async (b) => {
    const m = {
      код: code,
      название: b.название,
      артикул: b.артикул,
      описание: b.описание,
      категория: +b.категория,
      доступна: !!b.доступна,
    };
    keys.forEach((k) => (m[k] = +b[k]));
    for (const k of ["цвета", "материалы"])
      m[k] = data[k].filter((y) => b[k + y.код]).map((y) => y.код);
    m.photos = x.photos.flatMap((v, i) =>
      b["remove" + i] ? [] : [{ ...v, подпись: b["caption" + i] }],
    );
    if (m.photos.length + $("photos").files.length > 5)
      throw Error("Допустимо до пяти фотографий");
    for (const file of $("photos").files) m.photos.push(await jpeg(file));
    await change("model", { model: m, expected: x.etag });
  });
}
function staffTable() {
  return (
    `<div class="between"><h2>Персонал</h2><button onclick="staffBox()">Добавить</button></div>` +
    data.staff
      .map(
        (x) =>
          `<div class="line between"><div>${x.табельный} · ${esc(x.фио)}<small>${esc(data.должности.find((y) => y.код === x.должность)?.название)} · ${esc(data.подразделения.find((y) => y.код === x.подразделение)?.название)}</small></div><button onclick="staffBox(${x.табельный})">Карточка</button></div>`,
      )
      .join("")
  );
}
function staffBox(code) {
  const x = data.staff.find((y) => y.табельный === code) || {};
  popup(
    "Карточка сотрудника",
    field("name", "ФИО", x.фио) +
      selectRef(
        "department",
        "Подразделение",
        data.подразделения,
        x.подразделение,
      ) +
      selectRef("job", "Должность", data.должности, x.должность) +
      field("birth", "Дата рождения", x.рождение, "date", true) +
      field("address", "Адрес", x.адрес, "text", true) +
      field("phone", "Телефон", x.телефон, "tel", true),
    (b) =>
      change("employee", {
        code,
        expected: x.etag,
        name: b.name,
        job: +b.job,
        department: +b.department,
        card: b,
      }),
  );
}
function conflicts() {
  return (
    "<h2>Конфликты заявок</h2>" +
    (data.conflicts
      .map(
        (x, i) =>
          `<details><summary>${short(x.заказ)} · ${date(x.время)}</summary><pre>${esc(JSON.stringify(x.данные, null, 2))}</pre>${x.решено ? esc(x.решено) : `<button onclick="resolveBox(${i})">Отметить решение</button>`}</details>`,
      )
      .join("") || "Конфликтов нет")
  );
}
function resolveBox(i) {
  popup("Решение", field("note", "Комментарий"), (b) =>
    change("resolve", {
      ...b,
      order: data.conflicts[i].заказ,
      at: data.conflicts[i].время,
    }),
  );
}
async function loadAccounts() {
  const el = $("accounts");
  if (!el) return;
  try {
    const res = await accountApi("/staff/accounts");
    accounts = res.accounts;
    el.innerHTML =
      `<div class="between"><h2>Доступ</h2><button id="newAccount" onclick="accountBox()">Добавить</button></div>${res.down.length ? "Недоступны " + res.down.map((n) => nodes[n]).join(", ") : ""}` +
      accounts
        .map(
          (x, i) =>
            `<div class="line between"><div>${esc(x.логин)} · ${esc(x.имя)}<small>${nodes[x.узел]} · ${roles[x.роль] || "Мастер"} · ${x.активна ? "Активна" : "Заблокирована"}</small></div>${[person.login, "admin"].includes(x.логин) ? "" : `<button onclick="accountBox(${i})">Изменить</button>`}</div>`,
        )
        .join("");
  } catch (e) {
    el.textContent = e.message;
  }
}
function accountBox(i) {
  const x = accounts[i];
  const rolesList = !x
    ? ["manager", "finance", "admin", "master"]
    : ["manager", "finance"].includes(x.роль)
      ? ["manager", "finance"]
      : [x.роль];
  const body = x
    ? checkbox("active", "Разрешить вход", x.активна)
    : `<label>Узел и начало логина<select name="node"><option value="office">ЦО · of.</option><option value="shop">Цех 1 · m1.</option><option value="shop2">Цех 2 · m2.</option></select></label>` +
      field("login", "Логин с префиксом") +
      field("name", "Имя администратора или мастера", "", "text", true) +
      selectRef(
        "employee",
        "Сотрудник для менеджера или бухгалтера",
        data.staff.map((y) => ({
          код: y.табельный,
          название:
            y.фио +
            " · " +
            data.должности.find((z) => z.код === y.должность)?.название,
        })),
      );
  popup(
    x?.логин || "Новая учётная запись",
    body +
      `<label>Роль<select name="role">${rolesList.map((k) => `<option value="${k}" ${k === x?.роль ? "selected" : ""}>${roles[k] || "Мастер"}</option>`).join("")}</select></label>` +
      field(
        "password",
        x ? "Новый пароль, если нужно" : "Пароль",
        "",
        "password",
        !!x,
      ),
    async (b) => {
      await accountApi("/staff/accounts", {
        ...b,
        login: x?.логин || b.login,
        node: x?.узел || b.node,
        create: !x,
        expected: x?.etag,
        active: !!b.active,
        employee: +b.employee,
      });
      await load();
    },
  );
}
