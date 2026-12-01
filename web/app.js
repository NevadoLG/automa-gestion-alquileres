const form = document.getElementById("query-form");
const messages = document.getElementById("messages");
const input = document.getElementById("unit");
const button = document.getElementById("send");
const status = document.getElementById("status");
const info = document.getElementById("execution-info");

async function checkHealth() {
    try {
        const response = await fetch("/api/health");

        if (!response.ok) {
            throw new Error("Backend no disponible");
        }

        status.textContent = "Backend conectado";
        status.className = "online";
    } catch {
        status.textContent = "Backend desconectado";
        status.className = "offline";
    }
}

function addMessage(text, type) {
    const message = document.createElement("div");
    message.className = "message " + type;
    message.textContent = text;
    messages.appendChild(message);
    messages.scrollTop = messages.scrollHeight;
    return message;
}

form.addEventListener("submit", async (event) => {
    event.preventDefault();

    const unit = input.value.trim().toUpperCase();

    if (!unit) return;

    addMessage("¿Qué debe la unidad " + unit + "?", "user");

    const loading = addMessage(
        "Consultando al sistema multiagente...",
        "agent"
    );

    button.disabled = true;
    info.textContent = "";

    const start = performance.now();

    try {
        const response = await fetch("/api/consulta", {
            method: "POST",
            headers: {
                "Content-Type": "application/json"
            },
            body: JSON.stringify({
                unidad_id: unit
            })
        });

        const data = await response.json();

        if (!response.ok) {
            throw new Error("No se pudo completar la consulta.");
        }

        loading.textContent = data.respuesta;

        const seconds = (
            (performance.now() - start) / 1000
        ).toFixed(2);

        info.textContent =
            "Ruta: " + (data.ruta || "No informada") +
            " | Tiempo: " + seconds + " s";

    } catch (error) {
        loading.textContent =
            "Error: " + error.message;
    } finally {
        button.disabled = false;
        messages.scrollTop = messages.scrollHeight;
    }
});

checkHealth();

// ALQUIGEST N8N DEMO
(() => {
    const buttons = document.querySelectorAll("[data-flujo]");
    const result = document.getElementById("n8n-result");
    const meta = document.getElementById("n8n-meta");
    const scenario = document.getElementById("n8n-scenario");
    buttons.forEach(button => button.addEventListener("click", async () => {
        buttons.forEach(b => b.disabled = true); scenario.disabled = true;
        const flow = button.dataset.flujo, start = performance.now();
        meta.textContent = "Ejecutando " + flow.toUpperCase() + " en n8n...";
        result.textContent = "Procesando escenario de demostración.";
        try {
            const r = await fetch("/api/n8n/" + flow, {
                method:"POST", headers:{"Content-Type":"application/json"},
                body:JSON.stringify({escenario:scenario.value})
            });
            const data = await r.json();
            if (!r.ok) throw new Error(typeof data.detail === "string" ? data.detail : "Error de integración");
            const seconds = ((performance.now()-start)/1000).toFixed(2);
            meta.textContent = data.workflow + " · HTTP " + data.http_n8n + " · " + seconds + " s · DEMO";
            result.textContent = JSON.stringify(data.resultado, null, 2);
        } catch(e) { meta.textContent = "No se completó la ejecución"; result.textContent = e.message; }
        finally { buttons.forEach(b => b.disabled = false); scenario.disabled = false; }
    }));
})();
