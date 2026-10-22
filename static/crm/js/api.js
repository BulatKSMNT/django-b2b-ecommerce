/* Shared HTTP and idempotent mutation transport. No browser storage or demo fallback. */
(() => {
    "use strict";
    class APIError extends Error {
        constructor(message, status = 0, details = {}) {
            super(message);
            this.name = "APIError";
            this.status = status;
            this.details = details;
        }
        get uncertain() { return this.status === 0 || this.status >= 500; }
    }

    function createClient({baseUrl, csrfToken, onAuthenticationRequired = () => {}, fetchImpl = globalThis.fetch, timeout = 20000}) {
        async function request(path, {method = "GET", body, key, signal} = {}) {
            const controller = new AbortController();
            const abort = () => controller.abort();
            if (signal?.aborted) abort();
            signal?.addEventListener("abort", abort, {once: true});
            const timer = setTimeout(abort, timeout);
            const headers = {Accept: "application/json"};
            if (method !== "GET") {
                headers["Content-Type"] = "application/json";
                headers["X-CSRFToken"] = csrfToken();
            }
            if (key) headers["Idempotency-Key"] = key;
            try {
                const response = await fetchImpl(baseUrl + path, {
                    method, headers, credentials: "same-origin", cache: "no-store",
                    body: body === undefined ? undefined : JSON.stringify(body), signal: controller.signal,
                    redirect: "error",
                });
                let payload;
                try { payload = await response.json(); }
                catch { throw new APIError("Сервер вернул некорректный ответ. Повторите запрос."); }
                if (!response.ok) {
                    const details = payload.error?.details || {};
                    if (response.status === 401 || details.authentication_required) onAuthenticationRequired();
                    throw new APIError(payload.error?.message || "Не удалось выполнить запрос.", response.status, details);
                }
                return payload;
            } catch (error) {
                if (error instanceof APIError) throw error;
                if (signal?.aborted) throw error;
                throw new APIError(controller.signal.aborted
                    ? "Сервер не ответил вовремя. Результат отправки пока неизвестен."
                    : "Нет связи с сервером. Проверьте соединение и повторите запрос.");
            } finally {
                clearTimeout(timer);
                signal?.removeEventListener("abort", abort);
            }
        }
        return {request};
    }

    class Mutation {
        constructor(client, makeKey = () => globalThis.crypto.randomUUID?.() || [...globalThis.crypto.getRandomValues(new Uint8Array(16))].map(value => value.toString(16).padStart(2,"0")).join("")) {
            this.client = client;
            this.makeKey = makeKey;
            this.pending = null;
            this.inFlight = null;
        }
        send(path, body, method = "POST") {
            if (this.inFlight) return this.inFlight;
            if (this.pending) throw new APIError("Сначала повторите исходный запрос: результат его отправки неизвестен.");
            this.pending = {path, body: JSON.parse(JSON.stringify(body)), method, key: this.makeKey()};
            return this.retry();
        }
        retry() {
            if (this.inFlight) return this.inFlight;
            if (!this.pending) throw new Error("No pending mutation");
            const current = this.pending;
            this.inFlight = this.client.request(current.path, current).then(result => {
                this.pending = null;
                return result;
            }).catch(error => {
                if (!error.uncertain) this.pending = null;
                throw error;
            }).finally(() => { this.inFlight = null; });
            return this.inFlight;
        }
    }
    const exported = {APIError, createClient, Mutation};
    if (typeof module !== "undefined" && module.exports) module.exports = exported;
    else globalThis.CRMHttp = exported;
})();
