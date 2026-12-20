const tokenInput = document.querySelector("#token");
const message = document.querySelector("#message");
const typeInput = document.querySelector("#type");
const targetInput = document.querySelector("#target");
const targetHints = {
  http: "https://example.com/health",
  tcp: "example.com:443",
  dns: "example.com",
  ssl: "example.com or https://example.com:443",
};
typeInput.onchange = () => {
  targetInput.placeholder = targetHints[typeInput.value];
  targetInput.type = typeInput.value === "http" ? "url" : "text";
};
typeInput.onchange();
tokenInput.value = localStorage.getItem("admin_token") || "";

function headers() {
  return {
    Authorization: `Bearer ${tokenInput.value}`,
    "Content-Type": "application/json",
  };
}

async function loadMonitors() {
  const response = await fetch("/api/monitors", { headers: headers() });
  if (!response.ok) {
    message.textContent = "Authentication failed or API unavailable.";
    return;
  }
  const monitors = await response.json();
  const list = document.querySelector("#monitors");
  list.replaceChildren();
  for (const monitor of monitors) {
    const item = document.createElement("li");
    const label = document.createElement("span");
    label.textContent = `${monitor.name} — ${monitor.target} (${monitor.interval_seconds}s) `;
    item.append(label);

    const edit = document.createElement("button");
    edit.textContent = "Edit";
    edit.onclick = async () => {
      const name = prompt("Monitor name", monitor.name);
      if (name === null) return;
      const type = prompt("Type: http, tcp, dns, or ssl", monitor.type);
      if (type === null) return;
      const target = prompt("Target", monitor.target);
      if (target === null) return;
      const interval = Number(prompt("Interval in seconds", monitor.interval_seconds));
      if (!interval) return;
      const response = await fetch(`/api/monitors/${monitor.id}`, {
        method: "PATCH",
        headers: headers(),
        body: JSON.stringify({ name, type, target, interval_seconds: interval }),
      });
      if (!response.ok) message.textContent = (await response.json()).detail || "Update failed.";
      await loadMonitors();
    };
    item.append(edit);

    const toggle = document.createElement("button");
    toggle.textContent = monitor.is_active ? "Disable" : "Enable";
    toggle.onclick = async () => {
      await fetch(`/api/monitors/${monitor.id}`, {
        method: "PATCH",
        headers: headers(),
        body: JSON.stringify({ is_active: !monitor.is_active }),
      });
      await loadMonitors();
    };
    item.append(toggle);

    const remove = document.createElement("button");
    remove.textContent = "Delete";
    remove.onclick = async () => {
      await fetch(`/api/monitors/${monitor.id}`, { method: "DELETE", headers: headers() });
      await loadMonitors();
    };
    item.append(remove);
    list.append(item);
  }
}

document.querySelector("#save").onclick = () => {
  localStorage.setItem("admin_token", tokenInput.value);
  loadMonitors();
};

document.querySelector("#form").onsubmit = async (event) => {
  event.preventDefault();
  const formData = new FormData(event.target);
  const body = Object.fromEntries(formData);
  body.interval_seconds = Number(body.interval_seconds);
  const response = await fetch("/api/monitors", {
    method: "POST",
    headers: headers(),
    body: JSON.stringify(body),
  });
  if (response.ok) {
    message.textContent = "Monitor added.";
    event.target.reset();
    await loadMonitors();
  } else {
    const result = await response.json();
    message.textContent = result.detail || "Request failed.";
  }
};

if (tokenInput.value) loadMonitors();
