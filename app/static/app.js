const productForm = document.getElementById("productForm");
const productIdInput = document.getElementById("productId");
const queryButton = document.getElementById("queryButton");
const queryButtonText = document.getElementById("queryButtonText");
const resultPanel = document.getElementById("resultPanel");
const eventList = document.getElementById("eventList");
let refreshTimer;

function setSystemStatus(state, message) {
    const status = document.getElementById("systemStatus");
    status.dataset.state = state;
    document.getElementById("systemStatusText").textContent = message;
}

async function fetchJson(url) {
    const response = await fetch(url, {
        headers: { Accept: "application/json" },
    });

    let data;
    try {
        data = await response.json();
    } catch {
        throw new Error("The server returned an invalid response.");
    }

    return { response, data };
}

const SERVICE_NAMES = { redis: "Redis", database: "PostgreSQL" };

// Shows the INVALIDATE_ON_WRITE setting (from /health). OFF = the stale-data experiment.
function updateInvalidationMode(config) {
    const chip = document.getElementById("invalidationMode");
    if (!config || typeof config.invalidate_on_write !== "boolean") {
        chip.dataset.state = "unknown";
        chip.textContent = "Invalidate on write: ?";
        return;
    }
    const on = config.invalidate_on_write;
    chip.dataset.state = on ? "on" : "off";
    chip.textContent = `Invalidate on write: ${on ? "ON" : "OFF (stale reads possible)"}`;
}

async function refreshHealth() {
    try {
        const { response, data } = await fetchJson("/health");
        const unavailable = Object.entries(data.services || {})
            .filter(([, state]) => state !== "available")
            .map(([service]) => service);

        updateInvalidationMode(data.config);

        if (response.ok && data.status === "healthy") {
            setSystemStatus("healthy", "All services operational");
        } else if (unavailable.length) {
            const names = unavailable.map((service) => SERVICE_NAMES[service] || service);
            setSystemStatus("degraded", `Degraded: ${names.join(" + ")} unavailable`);
        } else {
            setSystemStatus("degraded", "Service health degraded");
        }
    } catch {
        setSystemStatus("offline", "API connection lost");
    }
}

function updateMetrics(stats) {
    const hitRate = Number(stats.hit_rate) || 0;
    document.getElementById("hitRateValue").textContent = `${hitRate.toFixed(1)}%`;
    document.getElementById("cacheHitsValue").textContent = Number(stats.cache_hits || 0).toLocaleString();
    document.getElementById("cacheMissesValue").textContent = Number(stats.cache_misses || 0).toLocaleString();
    document.getElementById("totalRequestsValue").textContent = Number(stats.total_requests || 0).toLocaleString();
    document.getElementById("hitRateBar").style.width = `${Math.min(100, Math.max(0, hitRate))}%`;
    document.getElementById("hitRateMeter").setAttribute("aria-valuenow", String(Math.min(100, Math.max(0, hitRate))));
}

function showMetricsUnavailable() {
    for (const id of ["hitRateValue", "cacheHitsValue", "cacheMissesValue", "totalRequestsValue"]) {
        document.getElementById(id).textContent = "n/a";
    }
    document.getElementById("hitRateBar").style.width = "0%";
    document.getElementById("hitRateMeter").setAttribute("aria-valuenow", "0");
}

function renderEventsUnavailable() {
    const item = document.createElement("li");
    item.className = "activity-empty";
    item.textContent = "Event log unavailable (Redis is not reachable).";
    eventList.replaceChildren(item);
}

function eventKind(message) {
    if (message.includes("INVALIDATED") || message.includes("INVALIDATION SKIPPED")) {
        return { kind: "invalid", marker: "×" };
    }
    if (message.includes("CACHE HIT")) {
        return { kind: "hit", marker: "✓" };
    }
    if (message.includes("MISS")) {
        return { kind: "miss", marker: "↓" };
    }
    if (message.includes("FAILED") || message.includes("UNAVAILABLE")) {
        return { kind: "error", marker: "!" };
    }
    if (message.includes("INVALID")) {
        return { kind: "invalid", marker: "!" };
    }
    return { kind: "stored", marker: "+" };
}

function renderEvents(events) {
    eventList.replaceChildren();

    if (!events.length) {
        const empty = document.createElement("li");
        empty.className = "activity-empty";
        empty.textContent = "No cache events yet. Run a product query to get started.";
        eventList.append(empty);
        return;
    }

    for (const message of events.slice(-6).reverse()) {
        const { kind, marker } = eventKind(message);
        const item = document.createElement("li");
        const icon = document.createElement("span");
        const text = document.createElement("span");

        item.className = "activity-item";
        item.dataset.kind = kind;
        icon.className = "activity-icon";
        icon.setAttribute("aria-hidden", "true");
        icon.textContent = marker;
        text.className = "activity-message";
        text.textContent = message;

        item.append(icon, text);
        eventList.append(item);
    }
}

async function refreshDashboard() {
    refreshHealth();
    const results = await Promise.allSettled([fetchJson("/stats"), fetchJson("/events")]);

    const statsResult = results[0];
    const statsOk = statsResult.status === "fulfilled" && statsResult.value.response.ok;
    // Stats and events live in Redis. If Redis is down, /stats returns 503.
    document.getElementById("statsNotice").hidden = statsOk;
    if (statsOk) {
        updateMetrics(statsResult.value.data);
    } else {
        showMetricsUnavailable();
    }

    const eventsResult = results[1];
    if (eventsResult.status === "fulfilled" && eventsResult.value.response.ok && Array.isArray(eventsResult.value.data)) {
        renderEvents(eventsResult.value.data);
    } else {
        renderEventsUnavailable();
    }

    window.clearTimeout(refreshTimer);
    refreshTimer = window.setTimeout(refreshDashboard, 5000);
}

function appendProductDetail(container, label, value) {
    const detail = document.createElement("div");
    const detailLabel = document.createElement("span");
    const detailValue = document.createElement("strong");

    detail.className = "product-detail";
    detailLabel.textContent = label;
    detailValue.textContent = value;
    detail.append(detailLabel, detailValue);
    container.append(detail);
}

function renderProduct(data, roundTripMs) {
    const { product } = data;
    const heading = document.createElement("div");
    const productName = document.createElement("div");
    const name = document.createElement("h3");
    const category = document.createElement("p");
    const source = document.createElement("span");
    const details = document.createElement("div");
    const timing = document.createElement("div");
    const timingLabel = document.createElement("span");
    const timingValue = document.createElement("strong");
    const roundTripLabel = document.createElement("span");
    const roundTripValue = document.createElement("strong");

    heading.className = "result-heading";
    productName.className = "result-product-name";
    name.textContent = product.name;
    category.className = "result-category";
    category.textContent = product.category;
    productName.append(name, category);

    const fromCache = data.source === "redis";
    source.className = `source-badge${fromCache ? "" : " database"}`;
    source.textContent = fromCache ? "Redis cache" : "PostgreSQL";
    // Backend time next to the source: a hit takes a few ms, a miss pays DB_DELAY_MS.
    const sourceBox = document.createElement("div");
    const latency = document.createElement("strong");
    sourceBox.className = "result-source";
    latency.className = `result-latency${fromCache ? "" : " database"}`;
    latency.textContent = `${Number(data.response_time_ms).toFixed(1)} ms`;
    latency.title = "Backend response time (response_time_ms)";
    // Which app replica answered (container hostname). Alternates behind Traefik.
    const instance = document.createElement("span");
    instance.className = "result-instance";
    instance.textContent = `instance ${data.instance || "unknown"}`;
    sourceBox.append(source, latency, instance);
    // Remaining cache lifetime: after it runs out, the next lookup is a miss again.
    if (data.ttl_seconds !== null && data.ttl_seconds !== undefined) {
        const ttl = document.createElement("span");
        ttl.className = "result-instance";
        ttl.textContent = fromCache
            ? `expires in ${data.ttl_seconds} s`
            : `cached for ${data.ttl_seconds} s`;
        sourceBox.append(ttl);
    }
    heading.append(productName, sourceBox);

    details.className = "product-details";
    appendProductDetail(details, "Product ID", String(product.id));
    appendProductDetail(details, "Price", new Intl.NumberFormat("en-IE", {
        style: "currency",
        currency: "EUR",
    }).format(product.price));
    appendProductDetail(details, "In stock", Number(product.stock).toLocaleString());

    timing.className = "result-timing";
    timingLabel.textContent = "Backend";
    timingValue.textContent = `${Number(data.response_time_ms).toFixed(2)} ms`;
    roundTripLabel.textContent = "Round trip";
    roundTripValue.textContent = `${roundTripMs.toFixed(2)} ms`;
    timing.append(timingLabel, timingValue, roundTripLabel, roundTripValue);

    resultPanel.replaceChildren(heading, details, timing);
    resultPanel.dataset.state = "success";
}

function renderError(message) {
    const error = document.createElement("div");
    const icon = document.createElement("span");
    const content = document.createElement("div");
    const title = document.createElement("strong");
    const description = document.createElement("p");

    error.className = "result-error";
    icon.className = "error-mark";
    icon.setAttribute("aria-hidden", "true");
    icon.textContent = "!";
    title.textContent = "Request could not be completed";
    description.textContent = message;
    content.append(title, description);
    error.append(icon, content);
    resultPanel.replaceChildren(error);
    resultPanel.dataset.state = "error";
}

async function loadProduct(productId) {
    const startedAt = performance.now();
    queryButton.disabled = true;
    queryButtonText.textContent = "Querying…";

    try {
        const { response, data } = await fetchJson(`/product/${encodeURIComponent(productId)}`);
        const roundTripMs = performance.now() - startedAt;

        if (!response.ok) {
            throw new Error(data.error || `Request failed with status ${response.status}.`);
        }

        if (!data.product || !data.source) {
            throw new Error("The server response did not include product details.");
        }

        renderProduct(data, roundTripMs);
    } catch (error) {
        renderError(error instanceof Error ? error.message : "An unexpected error occurred.");
    } finally {
        queryButton.disabled = false;
        queryButtonText.textContent = "Run query";
        await refreshDashboard();
    }
}

const updateForm = document.getElementById("updateForm");
const updateButton = document.getElementById("updateButton");
const updateResult = document.getElementById("updateResult");

function showUpdateResult(state, message) {
    updateResult.dataset.state = state;
    updateResult.textContent = message;
}

async function updateProduct(productId, changes) {
    updateButton.disabled = true;
    try {
        const response = await fetch(`/product/${encodeURIComponent(productId)}`, {
            method: "PUT",
            headers: { "Content-Type": "application/json", Accept: "application/json" },
            body: JSON.stringify(changes),
        });
        const data = await response.json().catch(() => ({}));

        if (!response.ok) {
            throw new Error(data.error || `Update failed with status ${response.status}.`);
        }

        const { product } = data;
        const summary = `Saved #${product.id} ${product.name}: price ${product.price}, stock ${product.stock}.`;
        if (data.warning) {
            showUpdateResult("warning", `${summary} ${data.warning}`);
        } else {
            showUpdateResult("success", `${summary} Cache entry deleted, the next lookup reads PostgreSQL.`);
        }
    } catch (error) {
        showUpdateResult("error", error instanceof Error ? error.message : "An unexpected error occurred.");
    } finally {
        updateButton.disabled = false;
        await refreshDashboard();
    }
}

updateForm.addEventListener("submit", (event) => {
    event.preventDefault();
    if (!updateForm.reportValidity()) {
        return;
    }

    const productId = Number(document.getElementById("updateId").value);
    const priceInput = document.getElementById("updatePrice").value;
    const stockInput = document.getElementById("updateStock").value;
    const changes = {};
    if (priceInput !== "") {
        changes.price = Number(priceInput);
    }
    if (stockInput !== "") {
        changes.stock = Number(stockInput);
    }

    if (!Object.keys(changes).length) {
        showUpdateResult("error", "Enter a new price and/or stock.");
        return;
    }

    updateProduct(productId, changes);
});

productForm.addEventListener("submit", (event) => {
    event.preventDefault();
    if (!productForm.reportValidity()) {
        return;
    }

    const productId = Number(productIdInput.value);
    if (!Number.isSafeInteger(productId) || productId < 1) {
        renderError("Enter a valid product ID greater than zero.");
        return;
    }

    loadProduct(productId);
});

document.querySelectorAll(".quick-query").forEach((button) => {
    button.addEventListener("click", () => {
        productIdInput.value = button.dataset.productId;
        loadProduct(Number(button.dataset.productId));
    });
});

// The Traefik dashboard runs on port 8080 of the same host. In GitHub Codespaces the
// port is part of the host name (<name>-8000.app.github.dev), so replace it there.
function setTraefikLink() {
    const link = document.getElementById("traefikLink");
    const { protocol, hostname } = window.location;
    const codespace = hostname.match(/^(.*)-\d+(\.app\.github\.dev)$/);
    link.href = codespace
        ? `${protocol}//${codespace[1]}-8080${codespace[2]}/`
        : `${protocol}//${hostname}:8080/`;
}

setTraefikLink();
refreshDashboard();
