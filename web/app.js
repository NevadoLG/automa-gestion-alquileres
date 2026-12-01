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