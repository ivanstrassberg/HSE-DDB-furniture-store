function keepCart() {
  try {
    localStorage.setItem(
      "forma6." + person.client,
      JSON.stringify({ basket, ticket }),
    );
  } catch {
    notice("Браузер не разрешил сохранить корзину", true);
  }
}
function restoreCart() {
  try {
    const saved = JSON.parse(localStorage.getItem("forma6." + person.client));
    if (
      saved &&
      Array.isArray(saved.basket) &&
      saved.basket.every((x) =>
        [...fields, "модель", "количество", "цвет", "материал"].every((k) =>
          Number.isInteger(x[k]),
        ),
      )
    ) {
      basket = saved.basket;
      ticket = saved.ticket;
    }
  } catch {}
}
function popup(title, body, save, label = "Сохранить") {
  const box = document.createElement("dialog");
  box.className = "sheet";
  box.innerHTML = `<form><div class="between"><h2>${esc(title)}</h2><button type="button" aria-label="Закрыть" onclick="this.closest('dialog').close()">×</button></div>${body}<div class="error" role="alert"></div>${save ? `<button class="primary" id="commit">${label}</button>` : ""}</form>`;
  document.body.append(box);
  box.onclose = () => box.remove();
  box.querySelector("form").onsubmit = async (e) => {
    e.preventDefault();
    if (!save) return;
    const btn = box.querySelector("#commit");
    btn.disabled = true;
    try {
      await save(Object.fromEntries(new FormData(e.target)), box);
      box.close();
    } catch (err) {
      box.querySelector(".error").textContent = err.message;
      btn.disabled = false;
    }
  };
  box.showModal();
  return box;
}
function field(name, title, v = "", type = "text", optional = false) {
  return `<label>${title}<input id="f_${name}" name="${name}" type="${type}" value="${esc(v)}" ${optional ? "" : "required"} ${type === "number" ? 'step="any" min="0"' : ""}></label>`;
}
async function accountApi(path, payload) {
  const r = await fetch(path, {
    method: payload ? "POST" : "GET",
    headers: {
      "X-Forma": "local",
      "X-Session": person.session,
      "Content-Type": "application/json",
    },
    body: JSON.stringify(payload),
  });
  const res = await r.json();
  if (!r.ok) throw Error(res.detail || "Не удалось сохранить");
  return res;
}
function profileBox() {
  const x = data.profile;
  popup(
    "Профиль",
    (x
      ? field("name", "Имя", x.имя) +
        field("email", "Почта для входа", x.почта, "email") +
        field("phone", "Телефон", x.телефон, "tel")
      : "") +
      field("current", "Текущий пароль", "", "password") +
      field(
        "password",
        "Новый пароль, если хотите сменить",
        "",
        "password",
        true,
      ),
    async (b) => {
      await accountApi("/auth/profile", b);
      location.reload();
    },
  );
}
function fallback(m) {
  return "/static/item" + (m.категория <= 5 ? m.категория : 1) + ".svg";
}
function product(code) {
  const m = data.models.find((x) => x.код === code);
  popup(
    m.название,
    `<div class="gallery">${(m.photos.length ? m.photos : [{ ссылка: fallback(m) }]).map((x) => `<figure><img src="${esc(x.ссылка)}" alt="${esc(m.название)}"><figcaption>${esc(x.подпись)}</figcaption></figure>`).join("")}</div><b>${esc(m.артикул)} · ${money(m.цена)}</b><div>${esc(m.описание)}</div><div>${dimensions(m)} · ${m.масса} кг · Гарантия ${m.гарантия} мес.</div><div>${data.materials
      .filter((x) => m.материалы.includes(x.код))
      .map(
        (x) =>
          esc(x.название) +
          " · " +
          esc(data.types.find((t) => t.код === x.тип)?.название),
      )
      .join("<br>")}</div>`,
  );
}
function totalOf(a) {
  return a.reduce((s, x) => s + x.количество * x.цена, 0);
}
function itemsTable(items, prices = true) {
  return `<table><thead><tr><th>Изделие</th><th>Кол-во</th>${prices ? "<th>Цена</th><th>Сумма</th>" : ""}</tr></thead><tbody>${items.map((x) => `<tr><td>${x.номер ? x.номер + ". " : ""}${esc(x.название)}<small>${esc(x.артикул)} · ${esc(x.материал_текст)} · ${esc(x.цвет_текст)}<br>${dimensions(x)}${x.примечание ? "<br>" + esc(x.примечание) : ""}</small></td><td>${x.количество}</td>${prices ? `<td>${money(x.цена)}</td><td>${money(x.количество * x.цена)}</td>` : ""}</tr>`).join("")}</tbody></table>`;
}
function printDocument(i) {
  const invoice = data.invoices?.[i];
  const body = invoice
    ? `<h2>Счёт · ${invoice.вид}</h2><p>${date(invoice.выставлен)} МСК · ${esc(data.selected.имя)}</p>${itemsTable(data.lines)}<p>Стоимость заказа ${money(totalOf(data.lines))} · Сумма счёта ${money(invoice.сумма)}</p><b>К оплате ${money(data.debts.find((x) => x.вид === invoice.вид).долг)}</b>`
    : `<h2>Спецификация · ${roles[role]} · Редакция ${data.selected.редакция}</h2>${itemsTable(data.lines, false)}`;
  const sheet = document.createElement("article");
  sheet.id = "printSheet";
  sheet.innerHTML = `<h1>Форма · ${short(id)}</h1>${id}${body}`;
  document.body.append(sheet);
  window.print();
  sheet.remove();
}
function thread() {
  return data.messages
    .map((m, i) => {
      const offer = m.вид === "Условия",
        x = m.данные;
      if (x.отзыв) return `<p>${date(m.создано)} · ${esc(m.текст)}</p>`;
      const withdrawn = data.messages.some((y) => y.данные.отзыв === m.код);
      const pending =
        role === "client" &&
        !i &&
        !m.ответ &&
        data.selected.состояние ===
          (offer ? "На согласовании у покупателя" : "На уточнении");
      return `<div class="line"><small>${date(m.создано)} · Редакция ${m.редакция}</small><b>${esc(m.текст)}</b>${offer ? `<details ${pending ? "open" : ""}><summary>${money(totalOf(x.позиции))} · Аванс ${x.аванс} % · Цех ${x.цех}</summary>${itemsTable(x.позиции)}</details>` : ""}${pending ? `<div class="row end"><label>${offer ? "Комментарий при отказе" : "Ответ менеджеру"}<input maxlength="500" id="response"></label><button id="reply" onclick="send('reply',{key:'${m.код}',yes:false,reason:$('response').value})">${offer ? "Запросить правки" : "Отправить ответ"}</button>${offer ? `<button id="consent" class="primary" onclick="send('reply',{key:'${m.код}',yes:true})">Подтвердить условия</button>` : ""}</div>` : withdrawn ? "<p>Предложение отозвано</p>" : m.ответ ? `<p>Ответ · ${esc(m.ответ)}</p>` : i || !["На уточнении", "На согласовании у покупателя"].includes(data.selected.состояние) ? "<p>Обращение закрыто</p>" : "<p>Ответ пока не поступил</p>"}</div>`;
    })
    .join("");
}
function lines() {
  const r = data.selected;
  return (
    (data.contact
      ? `<p class="contact">${esc(data.contact.телефон)} · ${esc(data.contact.почта)}</p>`
      : "") +
    (r.причина ? `<div class="info">${esc(r.причина)}</div>` : "") +
    itemsTable(data.lines) +
    `<div class="between total">${role === "client" ? (data.advance ? "Согласовано с менеджером" : "Сумма при отправке") : "Итого"}<b class="price">${money(totalOf(data.lines))}</b></div>` +
    (role !== "finance"
      ? data.debts
          .map(
            (x) =>
              `<div class="info">${x.вид} · ${money(x.сумма)} · Оплачено ${money(x.сумма - x.долг)} · К оплате ${money(x.долг)}</div>`,
          )
          .join("")
      : "") +
    (data.original
      ? `<details id="original"><summary>Исходная заявка</summary>${itemsTable(data.original)}</details>`
      : "") +
    (data.messages.length
      ? `<details id="thread" ${["На уточнении", "На согласовании у покупателя", "Согласование"].includes(r.состояние) ? "open" : ""}><summary>Переписка и условия · ${data.messages.length}</summary>${thread()}</details>`
      : "") +
    (data.revisions?.length
      ? `<details><summary>Редакции заказа · ${data.revisions.length}</summary>${data.revisions.map((x) => `<p>Редакция ${x.редакция} · ${date(x.время)}</p>${itemsTable(x.состав)}`).join("")}</details>`
      : "") +
    `<details id="timeline"><summary>История статусов</summary>${data.history.map((x) => `<p>${date(x.расчет)} · ${esc(x.состояние)}</p>`).join("") || "Заявка отправлена в офис"}</details>`
  );
}
const drafts = new Map();
function proposalDraft() {
  const b = {
    shop: +$("shopId").value,
    percent: +$("advance").value,
    revision: data.selected.редакция,
  };
  drafts.set(id, b);
  return b;
}
function changed() {
  dirty = true;
  for (const key of ["approve", "cancel", "clarify", "offer"])
    $(key).disabled = true;
  notice("Сохраните изменения перед согласованием.");
}
function shopOptions(sel) {
  return data.shops
    .map(
      (x) =>
        `<option value="${x.код}" ${x.код === sel ? "selected" : ""}>№ ${x.код} · ${esc(x.название)}</option>`,
    )
    .join("");
}
function assignment() {
  const r = data.selected;
  if (
    r.состояние === "На согласовании у покупателя" &&
    data.messages[0] &&
    !data.messages[0].ответ
  )
    return `<div class="row end"><label>Причина отзыва<input maxlength="500" id="withdrawReason"></label><button id="withdraw" onclick="send('withdraw',{reason:$('withdrawReason').value,key:'${data.messages[0].код}'})">Отозвать условия</button></div>`;
  if (r.состояние === "Отклонён цехом")
    return `<div class="info">${esc(data.events.find((x) => x.вид.startsWith("Отказ"))?.вид)}</div><div class="row end"><label>Решение менеджера<input id="reason"></label><button onclick="send('retry',{reason:$('reason').value})">Повторить приёмку в цехе ${r.цех}</button></div>`;
  if (!["Ожидает аванса", "Согласование"].includes(r.состояние)) return "";
  return (
    `<div class="info">${data.loads.map((x) => `Цех ${x.код} · ${x.действует ? `заказов ${x.активных}, позиций ${x.позиций}` : "закрыт для назначения"}`).join("<br>")}</div>` +
    (r.состояние === "Ожидает аванса"
      ? `<div class="row end"><label>Другой цех<select id="dest">${shopOptions(r.цех)}</select></label><label>Основание<input id="reason"></label><button onclick="send('reroute',{shop:+$('dest').value,reason:$('reason').value})">Переназначить</button></div>`
      : "")
  );
}
function manager() {
  const m = data.messages.find(
    (x) => x.вид === "Условия" && !x.данные.отзыв,
  )?.данные;
  const b = drafts.get(id) || { shop: m?.цех, percent: m?.аванс ?? 40 };
  return (
    (data.changed_since_order
      ? `<div class="info" id="diffNote">Состав отличается от исходной заявки. Проверьте изменения и получите согласие покупателя.</div>`
      : "") +
    `<details id="editor"><summary>Изменить состав и цены</summary><div id="edit" oninput="if(event.target.tagName==='INPUT')changed()">${editor()}</div></details><div class="row end"><label>Цех<select id="shopId" onchange="proposalDraft()">${shopOptions(b.shop)}</select></label><label>Аванс, %<input type="number" min="30" max="50" value="${b.percent}" id="advance" oninput="proposalDraft()"></label><button id="offer" onclick="send('offer',proposalDraft(),'Условия отправлены покупателю')">Отправить условия</button><button class="primary" id="approve" onclick="send('approve',proposalDraft())">Согласовать</button></div><small>После изменения состава отправьте условия покупателю и дождитесь подтверждения.</small><div class="row end"><label>Вопрос покупателю<input id="question" maxlength="500"></label><button id="clarify" onclick="send('clarify',{revision:data.selected.редакция,reason:$('question').value})">На уточнение</button><button class="danger" id="cancel" onclick="if(confirm('Отменить заказ?'))send('cancel',{revision:data.selected.редакция})">Отменить заказ</button></div>`
  );
}
function arrears() {
  return `<details><summary>Неоплаченные счета · ${data.unpaid.length}</summary>${data.unpaid.map((x) => `<button class="block" onclick="go('${x.заказ}',true)">${short(x.заказ)} · ${esc(x.имя)}<small>${x.вид} · ${money(x.долг)}</small></button>`).join("")}</details>`;
}
function availableRefund(x) {
  return +(
    x.сумма -
    data.refunds
      .filter((y) => y.операция === x.операция)
      .reduce((s, y) => s + Number(y.сумма), 0)
  ).toFixed(2);
}
function refundBox(i) {
  const x = data.paid[i];
  const available = availableRefund(x);
  popup(
    "Возврат по операции " + x.операция,
    field("amount", "К возврату до " + money(available), available, "number") +
      field("reason", "Основание") +
      field("ref", "Номер возврата", crypto.randomUUID().slice(-10)),
    async (b) => {
      await request("/refund", { id, source: x.операция, ...b });
      await load();
    },
    "Зарегистрировать возврат",
  );
}
function finance() {
  let n = 0;
  return (
    "<h2>Расчёты</h2>" +
    (data.debts
      .map((x) => {
        const key = +x.долг && n++ ? "2" : "";
        return `<div class="line"><div class="between"><b>${x.вид} · ${money(x.сумма)}</b><span class="tag">К оплате ${money(x.долг)}</span><button onclick="printDocument(${data.invoices.findIndex((y) => y.вид === x.вид)})">Печать счёта</button></div><small>Оплачено ${money(x.сумма - x.долг)} · Аванс ${data.selected.аванс} %</small>${+x.долг ? `<div class="row end"><label>Номер операции<input id="ref${key}" value="${crypto.randomUUID().slice(-10)}"></label><label>Сумма, ₽<input id="amount${key}" type="number" value="${x.долг}"></label><button class="primary" id="pay${key}" onclick="send('pay',{kind:'${x.вид}',amount:$('amount${key}').value,ref:$('ref${key}').value})">Внести платёж</button></div>` : ""}</div>`;
      })
      .join("") || "<p>Счета ещё не выставлены</p>") +
    data.paid
      .map(
        (x, i) =>
          `<div class="between"><p>${date(x.поступил)} · ${esc(x.операция)} · ${x.вид} · ${money(x.сумма)}</p>${availableRefund(x) > 0 ? `<button onclick="refundBox(${i})">Возврат</button>` : "<small>Возвращено полностью</small>"}</div>`,
      )
      .join("") +
    data.refunds
      .map(
        (x) =>
          `<p>Возврат ${esc(x.код)} по ${esc(x.операция)} · ${money(x.сумма)} · ${esc(x.основание)}</p>`,
      )
      .join("")
  );
}
function unitPanel(x) {
  const key = x.номер + (x.единица ? "_" + x.единица : "");
  const stages = {
    Принято: ["Начато"],
    Начато: ["Готово", "Пауза"],
    Пауза: ["Продолжено"],
    Продолжено: ["Готово", "Пауза"],
    Готово: ["Передано", "Повреждено"],
  };
  return `<div class="row end"><div><b>${x.единица ? "Шт. " + x.единица + " · " : ""}${x.вид}</b><small>Попытка ${x.попытка} · ${esc(x.пояснение || x.основание)}</small></div>${(stages[x.вид] || []).map((v) => `<button class="${v === "Повреждено" ? "danger" : "primary"}" id="step${key}${v}" onclick="advanceUnit(${x.номер},${x.единица},${x.попытка},'${v}')">${v}</button>`).join("")}</div>`;
}
function advanceUnit(num, unit, attempt, step) {
  const b = { id, num, unit, attempt, step };
  if (["Пауза", "Повреждено"].includes(step))
    popup(
      step,
      field(
        "reason",
        step === "Пауза" ? "Причина остановки" : "Описание дефекта",
      ),
      async (x) => {
        await request("/stage", { ...b, ...x });
        await load();
      },
      "Подтвердить",
    );
  else send("stage", b);
}
function shop() {
  const r = data.review;
  return (
    `<div class="between"><h3>Спецификация · Редакция ${data.selected.редакция}</h3><button id="printSpec" onclick="printDocument()">Печать / PDF</button></div>` +
    (data.can_accept
      ? `<div class="info">Проверьте спецификации перед началом работ. ${esc(r.причина)}</div><div class="row">${data.lines.some((x) => x.количество > 1) ? '<label class="inline"><input id="individual" type="checkbox">Поштучный учёт</label>' : ""}<button id="accept" class="primary" onclick="send('accept',{individual:!!$('individual')?.checked},'Заказ принят в работу')">Принять заказ</button><button class="danger" id="refuse" ${r.код ? "" : "disabled"} onclick="refuseBox()">Отклонить</button></div>`
      : "") +
    data.lines
      .map(
        (x) =>
          `<div class="line"><div class="between"><h3>${x.номер}. ${esc(x.название)} · ${x.количество} шт.</h3><span class="sku">${esc(x.артикул)}</span></div><div>${dimensions(x)} · ${esc(x.материал_текст)} · ${esc(x.цвет_текст)}</div>${x.примечание ? `<div class="info">${esc(x.примечание)}</div>` : ""}${data.units
            .filter((y) => y.номер === x.номер)
            .map(unitPanel)
            .join("")}</div>`,
      )
      .join("") +
    `<details><summary>Попытки и сверка</summary>${data.attempts.map((x) => `<p>Позиция ${x.номер} · ${x.единица ? "Шт. " + x.единица + " · " : ""}Попытка ${x.попытка} · ${esc(x.основание)}</p>`).join("")}<small>${esc(r.код)} · ${esc(r.причина)} · ${esc(r.решение || "Ожидание")}</small></details>`
  );
}
function refuseBox() {
  popup(
    "Отклонить приёмку",
    field("reason", "Причина"),
    async (b) => {
      await request("/refuse", { id, ...b });
      await load();
    },
    "Передать менеджеру",
  );
}
