const state = { token: sessionStorage.getItem("token"), username: "", editingId: null, openId: null };
const $ = (id) => document.getElementById(id);

function el(tag, text, className) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;   // только textContent, без innerHTML
  if (className) node.className = className;
  return node;
}

function showError(message) {
  $("error").textContent = message || "";
}

async function run(action) {
  showError("");
  try {
    await action();
  } catch (e) {
    showError(e.message);
  }
}

function errorText(status, data) {
  if (status === 400) {
    const field = data && data.field ? " (поле " + data.field + ")" : "";
    return "Неверные данные" + field + ": " + (data && data.error ? data.error : "");
  }
  if (status === 401) return "Нужно войти, либо неверный логин или пароль";
  if (status === 403) return "Нельзя: это чужая запись";
  if (status === 404) return "Не найдено";
  if (status === 409 || status === 429) return (data && data.detail) || "Конфликт";
  return "Ошибка сервера (" + status + ")";
}

async function api(path, method = "GET", body) {
  const headers = {};
  if (body !== undefined) headers["Content-Type"] = "application/json";
  if (state.token) headers["Authorization"] = "Bearer " + state.token;
  let response;
  try {
    response = await fetch(path, { method, headers, body: body === undefined ? undefined : JSON.stringify(body) });
  } catch (e) {
    throw new Error("Нет связи с сервером");
  }
  if (response.status === 204) return null;
  let data = null;
  try { data = await response.json(); } catch (e) { /* пустое тело */ }
  if (!response.ok) throw new Error(errorText(response.status, data));
  return data;
}

// ---------- Вход ----------

function renderAuth() {
  const logged = Boolean(state.token);
  $("login-form").hidden = logged;
  $("user-box").hidden = !logged;
  $("username-label").textContent = state.username;
  $("category-form").hidden = !logged;
  $("expense-form").hidden = !logged;
}

async function login(username, password) {
  const data = await api("/auth/login", "POST", { username, password });
  state.token = data.access_token;
  state.username = username;
  sessionStorage.setItem("token", state.token);
  renderAuth();
  await loadCategories();
}

function logout() {
  state.token = null;
  state.username = "";
  sessionStorage.removeItem("token");
  stopEdit();
  renderAuth();
  loadCategories().catch(() => {});
}

$("login-form").addEventListener("submit", (e) => {
  e.preventDefault();
  run(() => login($("login-username").value, $("login-password").value));
});

$("register-btn").addEventListener("click", () => {
  run(async () => {
    const username = $("login-username").value;
    const password = $("login-password").value;
    await api("/auth/register", "POST", { username, password });
    await login(username, password);
  });
});

$("logout-btn").addEventListener("click", logout);

// ---------- Категории ----------

async function loadCategories() {
  const items = await api("/api/categories?limit=100");
  const list = $("categories");
  list.replaceChildren();
  for (const c of items) {
    const li = el("li");
    li.append(el("strong", c.name), el("span", " — лимит " + c.monthly_limit));
    if (c.note) li.append(el("em", " (" + c.note + ")"));

    const open = el("button", "Открыть");
    open.onclick = () => run(() => openCategory(c.id));
    li.append(" ", open);

    if (state.token) {
      const edit = el("button", "Изменить");
      edit.onclick = () => startEdit(c);
      const del = el("button", "Удалить");
      del.onclick = () => run(async () => {
        if (!confirm("Удалить категорию вместе с тратами?")) return;
        await api("/api/categories/" + c.id, "DELETE");
        if (state.openId === c.id) closeDetail();
        await loadCategories();
      });
      li.append(" ", edit, " ", del);
    }
    list.append(li);
  }
}

function startEdit(c) {
  state.editingId = c.id;
  $("cat-name").value = c.name;
  $("cat-limit").value = c.monthly_limit;
  $("cat-note").value = c.note;
  $("cat-submit").textContent = "Сохранить";
  $("cat-cancel").hidden = false;
}

function stopEdit() {
  state.editingId = null;
  $("category-form").reset();
  $("cat-submit").textContent = "Добавить";
  $("cat-cancel").hidden = true;
}

$("cat-cancel").addEventListener("click", stopEdit);

$("category-form").addEventListener("submit", (e) => {
  e.preventDefault();
  run(async () => {
    const body = { name: $("cat-name").value, monthly_limit: $("cat-limit").value, note: $("cat-note").value };
    if (state.editingId) {
      await api("/api/categories/" + state.editingId, "PATCH", body);
    } else {
      await api("/api/categories", "POST", body);
    }
    stopEdit();
    await loadCategories();
  });
});

// ---------- Страница категории: траты ----------

async function openCategory(id) {
  const category = await api("/api/categories/" + id);
  const expenses = await api("/api/categories/" + id + "/expenses");
  state.openId = id;
  $("detail").hidden = false;
  $("detail-title").textContent = category.name + " — лимит " + category.monthly_limit;
  const list = $("expenses");
  list.replaceChildren();
  for (const x of expenses) {
    list.append(el("li", x.date + ": " + x.amount + " — " + x.comment));
  }
}

function closeDetail() {
  state.openId = null;
  $("detail").hidden = true;
}

$("expense-form").addEventListener("submit", (e) => {
  e.preventDefault();
  run(async () => {
    await api("/api/categories/" + state.openId + "/expenses", "POST", {
      amount: $("exp-amount").value,
      date: $("exp-date").value,
      comment: $("exp-comment").value,
    });
    $("expense-form").reset();
    await openCategory(state.openId);
  });
});


async function init() {
  if (state.token) {
    try {
      state.username = (await api("/auth/me")).username;
    } catch (e) {
      logout();
    }
  }
  renderAuth();
  await loadCategories();
}

run(init);