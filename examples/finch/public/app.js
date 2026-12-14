const $ = (selector) => document.querySelector(selector);
const rail = $("#rail");
const dialog = $("dialog");
const form = $("form");
const clock = new Intl.DateTimeFormat("en-US", { hour: "numeric", minute: "2-digit" });
let tickets = [];
let loaded = false;
let busy = false;
const current = () => location.hash === "#ready" ? "ready" : "queued";

function render() {
  const status = current();
  for (const key of ["queued", "ready"]) {
    const count = $(`#${key}`);
    count.textContent = tickets.filter((order) => order.status === key).length;
    count.parentElement.setAttribute("aria-current", String(key === status));
  }
  if (!loaded) return;
  const visible = tickets.filter((order) => order.status === status);
  rail.replaceChildren();
  $("#state").hidden = visible.length > 0;
  $("#state").textContent = status === "queued"
    ? "All caught up. Use New order for the next drink."
    : "No drinks ready yet. Mark a ticket ready from the queue.";
  for (const ticket of visible) {
    const card = $("template").content.firstElementChild.cloneNode(true);
    card.className = ticket.style.toLowerCase();
    card.querySelector("b").textContent = `#${String(ticket.id).padStart(3, "0")}`;
    card.querySelector("time").textContent = clock.format(ticket.created);
    card.querySelector("h2").textContent = ticket.name;
    card.querySelector("strong").textContent = `${ticket.style} ${ticket.drink.toLowerCase()}`;
    card.querySelector("p").textContent = ticket.note;
    const button = card.querySelector("button");
    button.textContent = status === "queued" ? "Mark ready" : "Return to queue";
    button.setAttribute("aria-label", `${button.textContent} · ${ticket.name}`);
    button.disabled = busy;
    button.onclick = () => change(ticket, button);
    rail.append(card);
  }
}

async function request(path = "", method = "GET", body) {
  const response = await fetch(`/api/orders${path}`, {
    method, headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body), signal: AbortSignal.timeout(8000),
  });
  const result = await response.json();
  if (!response.ok) throw new Error(result.error);
  return result;
}

async function perform(button, action) {
  if (busy) return;
  busy = true;
  const notice = dialog.open ? $("#form-error") : $("#notice");
  notice.hidden = true;
  button.setAttribute("aria-busy", "true");
  document.querySelectorAll("button").forEach((el) => { el.disabled = true; });
  try {
    await action();
    render();
  } catch (error) {
    if (!loaded) $("#state").hidden = true;
    notice.textContent = error instanceof TypeError || error instanceof DOMException
      ? "Couldn’t reach the counter. Check the connection and retry."
      : error.message;
    notice.hidden = false;
  } finally {
    busy = false;
    button.removeAttribute("aria-busy");
    document.querySelectorAll("button").forEach((el) => { el.disabled = false; });
    $("#add").disabled = !loaded;
  }
}

function refresh() {
  return perform($("#refresh"), async () => {
    const { orders, drinks } = await request();
    tickets = orders;
    $("select").replaceChildren(...drinks.map((drink) => new Option(drink, drink)));
    loaded = true;
  });
}

async function change(ticket, button) {
  const index = tickets.indexOf(ticket);
  const position = [...rail.querySelectorAll("button")].indexOf(button);
  await perform(button, async () => {
    tickets[index] = await request(`/${ticket.id}`, "PATCH", {
      version: ticket.version, status: ticket.status === "queued" ? "ready" : "queued",
    });
  });
  const buttons = rail.querySelectorAll("button");
  (buttons[position] ?? buttons[buttons.length - 1] ?? $("#add")).focus({ preventScroll: true });
}

$("#add").onclick = () => {
  $("#form-error").hidden = true;
  dialog.showModal();
};
$("#cancel").onclick = () => dialog.close();
dialog.oncancel = (event) => { if (busy) event.preventDefault(); };
form.onsubmit = (event) => {
  event.preventDefault();
  perform($("[type=submit]"), async () => {
    tickets.push(await request("", "POST", Object.fromEntries(new FormData(form))));
    form.reset();
    dialog.close();
    location.hash = "queued";
  });
};
function tick() {
  const date = new Date();
  $("#clock").textContent = `${date.toLocaleDateString("en-US", { weekday: "short", month: "short", day: "numeric" })} · ${clock.format(date)}`;
}
window.onhashchange = render;
$("#refresh").onclick = refresh;
tick();
setInterval(tick, 15000);
refresh();
