const $ = (id) => document.getElementById(id);
let signup = false;
function mode(register) {
  signup = register;
  $("loginTab").classList.toggle("sel", !signup);
  $("registerTab").classList.toggle("sel", signup);
  $("heading").textContent = signup ? "Новый покупатель" : "Личный кабинет";
  $("lead").textContent = signup
    ? "Создайте аккаунт для оформления заказов."
    : "Войдите с почтой покупателя или логином сотрудника.";
  $("more").hidden = !signup;
  $("phone").required = $("name").required = signup;
  $("who").textContent = signup ? "Электронная почта" : "Почта или логин";
  $("login").type = signup ? "email" : "text";
  $("password").autocomplete = signup ? "new-password" : "current-password";
  $("password").minLength = signup ? 8 : 1;
  $("password").value = "";
  $("alert").textContent = "";
  $("submit").textContent = signup ? "Зарегистрироваться" : "Войти";
  $("hint").textContent = signup
    ? "Для пароля используйте не менее 8 символов."
    : "Для первого заказа создайте аккаунт покупателя.";
}
$("loginTab").onclick = () => mode(false);
$("registerTab").onclick = () => mode(true);
$("access").onsubmit = async (e) => {
  e.preventDefault();
  const b = { login: $("login").value, password: $("password").value };
  if (signup)
    Object.assign(b, { name: $("name").value, phone: $("phone").value });
  $("submit").disabled = true;
  try {
    const r = await fetch("/auth/" + (signup ? "register" : "login"), {
      method: "POST",
      headers: { "X-Forma": "local", "Content-Type": "application/json" },
      body: JSON.stringify(b),
    });
    const d = await r.json();
    if (!r.ok)
      throw Error(
        typeof d.detail === "string" ? d.detail : "Проверьте введённые данные",
      );
    location.replace(
      d.role === "admin" && location.hash === "#demo" ? "/demo" : d.home,
    );
  } catch (e) {
    $("alert").textContent = e.message;
  } finally {
    $("submit").disabled = false;
  }
};
if (location.hash === "#register") mode(true);
