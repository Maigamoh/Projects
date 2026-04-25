
const button = document.getElementById("checkBtn");
const input = document.getElementById("productUrl");
const result = document.getElementById("result");

button.addEventListener("click", async () => {
    const url = input.value.trim();
    if (!url) {
        showResult("please enter a URL", "error", "...")
        return;
    }

    try {
        const response = await fetch("http://127.0.0.1:8000/analyze", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ url })
        });

        const data = await response.json();

        if (!response.ok) {

            showResult("An error occurred", "error", "...");
            return;
        }

        interpretResult(data);

    } catch (error) {
        showResult("An error occurred", "error", "Could not reach the server. Please try again later.");
    }
});

function interpretResult(data) {
    if (!data.asin) {
        showResult(
            "RISKY",
            "This product has no reliable review history yet. Consider alternatives.",
            "red"
        );
        return;
    }

    showResult(
        "CAUTION",
        "This product exists but reviews signals are limited. Be careful before purchasing.",
        "yellow"
    );
}

function showResult(status, message, color) {
    const colors = {
        red: "bg-red-100 text-red-800",
        yellow: "bg-yellow-100 text-yellow-800",
        green: "bg-green-100 text-green-800",
        gray: "bg-gray-100 text-gray-800"
    };

    result.className = `mt-6 p-4 rounded-lg ${colors[color]}`;
    result.innerHTML = `
    <h2 class="font-bold mb-2">${status}</h2>
    <p>${message}</p>
  `;
    result.classList.remove("hidden");
}