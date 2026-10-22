(() => {
    "use strict";
    const config = JSON.parse(document.getElementById("crm-config").textContent);
    const $ = selector => document.querySelector(selector);
    const $$ = selector => [...document.querySelectorAll(selector)];
    const esc = value => String(value ?? "").replace(/[&<>"']/g, char => ({"&":"&amp;", "<":"&lt;", ">":"&gt;", '"':"&quot;", "'":"&#39;"})[char]);
    const text = (selector, value) => { const el = $(selector); if (el) el.textContent = value ?? "—"; };
    const html = (selector, value) => { const el = $(selector); if (el) el.innerHTML = value; };
    const date = value => value ? new Date(value).toLocaleString("ru-RU") : "Не задано";
    const money = value => value == null ? "По запросу" : new Intl.NumberFormat("ru-RU", {style:"currency", currency:"RUB"}).format(Number(value));
    const leadUrl = id => config.urls.lead_detail.replace("/0/", `/${encodeURIComponent(String(id))}/`);
    const query = values => new URLSearchParams(Object.entries(values).filter(([,v]) => v !== "" && v != null)).toString();
    const listUrl = values => `${config.urls.lead_list}?${query(values)}`;
    const csrfToken = () => document.cookie.split(";").map(v => v.trim()).find(v => v.startsWith("csrftoken="))?.slice(10) || $("[name=csrfmiddlewaretoken]").value;
    let me, dictionaries, detailLead, activeTab = "history", sessionExpired = false, initialized = false;
    const loaders = new Map();
    const run = fn => Promise.resolve().then(fn).catch(() => {});
    const register = (key, fn) => { loaders.set(key, fn); return fn; };
    const label = (group, value) => dictionaries?.[group]?.find(item => item.value === value)?.label || value || "—";
    const employeeName = item => [item.first_name, item.last_name].filter(Boolean).join(" ") || item.username;
    const csrfClient = CRMHttp.createClient({baseUrl: config.api_base, csrfToken, onAuthenticationRequired: expireSession});
    const request = (...args) => csrfClient.request(...args);
    let toastTimer;
    function toast(message) {
        text("#toast", message); $("#toast").hidden = false;
        clearTimeout(toastTimer); toastTimer = setTimeout(() => { $("#toast").hidden = true; }, 6000);
    }
    function expireSession() {
        sessionExpired = true;
        $("#session-login").hidden = false;
        pageError("Сессия истекла. Войдите в новой вкладке, затем повторите загрузку здесь. Введённый текст сохранён на странице.");
        $("#crm-page-content").inert = true;
    }
    function pageError(message) {
        text("#page-error-text", message); $("#page-error").hidden = false;
    }
    function clearPageError() { $("#page-error").hidden = true; $("#session-login").hidden = true; }
    function errorText(error) {
        if (error.status === 409) return "Заявка уже изменена другим сотрудником. Обновите данные и проверьте действие перед повторной отправкой.";
        const fields = flattenErrors(error.details).filter(([key]) => key !== "authentication_required");
        return error.message + (fields.length ? " " + fields.map(([key,value]) => `${key}: ${value}`).join("; ") : "");
    }
    function flattenErrors(value, prefix = "") {
        if (Array.isArray(value)) return [[prefix, value.join(" ")]];
        if (value && typeof value === "object") return Object.entries(value).flatMap(([key,item]) => flattenErrors(item, prefix ? `${prefix}.${key}` : key));
        return prefix ? [[prefix, String(value)]] : [];
    }
    function formError(form, selector, error, refresh) {
        form.querySelectorAll(".field-error").forEach(el => el.remove());
        form.querySelectorAll("[aria-invalid]").forEach(el => { el.removeAttribute("aria-invalid"); el.removeAttribute("aria-describedby"); });
        const target = $(selector); target.replaceChildren(); target.hidden = false;
        target.append(document.createTextNode(errorText(error)));
        for (const [name, message] of flattenErrors(error.details)) {
            const field = form.elements.namedItem(name);
            if (!field || !field.insertAdjacentElement) continue;
            const note = document.createElement("span"); note.className = "field-error text-sm text-red-700";
            note.id = `${field.id || name}-error`; note.textContent = message;
            field.setAttribute("aria-invalid", "true"); field.setAttribute("aria-describedby", note.id);
            field.insertAdjacentElement("afterend", note);
        }
        if (sessionExpired) {
            const login = document.createElement("a");
            login.href = config.login_url; login.target = "_blank"; login.rel = "noopener";
            login.className = "text-link block mt-3"; login.textContent = "Войти снова в новой вкладке";
            const resume = document.createElement("button"); resume.type = "button";
            resume.className = "text-link block mt-3"; resume.textContent = "Продолжить после входа";
            resume.onclick = () => run(async () => {
                resume.disabled = true;
                try {
                    await boot();
                    if (!sessionExpired) target.textContent = "Вход выполнен. Введённый текст сохранён; повторите отправку.";
                } finally { resume.disabled = false; }
            });
            target.append(login, resume);
        }
        if (error.status === 409 && refresh) {
            const button = document.createElement("button"); button.type = "button";
            button.className = "text-link block mt-3"; button.textContent = "Обновить данные заявки";
            button.onclick = () => run(async () => {
                button.disabled = true;
                try { await refresh(); target.textContent = "Данные обновлены. Проверьте действие и отправьте форму повторно."; }
                catch (e) { target.textContent = errorText(e); }
            });
            target.append(button);
        }
    }
    function lockFields(form, disabled) { form.querySelectorAll("input, textarea, select").forEach(el => { el.disabled = disabled; }); }
    const statusBadge = lead => `<span class="badge badge-${({completed:"green",canceled:"red",in_progress:"blue",contacted:"green",qualified:"green",assigned:"amber"})[lead.status] || "neutral"}">${esc(label("statuses", lead.status))}</span>`;
    function priorityBadge(priority) {
        return `<span class="badge badge-${({high:"red",medium:"amber",low:"neutral"})[priority] || "neutral"}">${esc(priority ? label("priorities", priority) : "Не определён")}</span>`;
    }
    const scoringStates = {missing:"Нет результата",pending:"Ожидается расчёт",ready:"Рассчитано",error:"Ошибка расчёта"};
    function scoreLabel(lead) {
        const value = lead.score_summary?.score ?? lead.score?.score;
        const state = lead.scoring?.state === "pending" && lead.scoring?.next_attempt_at
            ? `Повтор расчёта после ${date(lead.scoring.next_attempt_at)}`
            : scoringStates[lead.scoring?.state] || "Нет результата";
        return value == null ? state : `${value} / 100${lead.scoring?.is_stale ? ` · ${state}, сохранена предыдущая оценка` : ""}`;
    }
    const deadlineStates = {not_configured:"Срок не настроен",not_scheduled:"Не запланировано",pending:"В пределах срока",warning:"Приближается срок",overdue:"Просрочено",met:"Выполнено вовремя",breached:"Срок нарушен",closed:"Цикл закрыт"};
    function deadline(value) {
        if (!value) return '<span class="text-xs text-muted">Срок не настроен</span>';
        const color = ["overdue","breached"].includes(value.state) ? "text-red-700" : value.state === "warning" ? "text-amber-700" : "text-muted";
        return `<span class="text-xs ${color}">${esc(deadlineStates[value.state] || value.state)}${value.due_at ? `<br>${esc(date(value.due_at))}` : ""}${value.fulfilled_at ? `<br>Выполнено: ${esc(date(value.fulfilled_at))}` : ""}</span>`;
    }
    function initShell() {
        const current = config.page === "lead_detail" ? "lead_list" : config.page;
        const active = $(`[data-nav="${current}"]`); active?.classList.add("is-active"); active?.setAttribute("aria-current", "page");
        const menu = open => {
            $("#crm-sidebar").classList.toggle("is-open", open); $("#sidebar-overlay").hidden = !open;
            $("#sidebar-open").setAttribute("aria-expanded", String(open));
        };
        $("#sidebar-open").onclick = () => menu(true); $("#sidebar-close").onclick = () => menu(false);
        $("#sidebar-overlay").onclick = () => menu(false);
        document.addEventListener("keydown", event => { if (event.key === "Escape") menu(false); });
        matchMedia("(min-width: 768px)").addEventListener("change", event => { if (event.matches) menu(false); });
        $$("[data-refresh]").forEach(button => { button.onclick = () => run(async () => {
            button.disabled = true;
            try {
                const results = await Promise.allSettled([...loaders.values()].map(load => load()));
                const failed = results.find(result => result.status === "rejected");
                if (failed) pageError(errorText(failed.reason));
                else if (!sessionExpired) clearPageError();
                await updateUnread();
            } catch(error) { pageError(errorText(error)); }
            finally { button.disabled = false; }
        }); });
    }
    async function updateUnread() {
        const response = await request("notifications/?unread=true&page_size=1");
        text("#header-unread", response.count); $("#header-unread").hidden = !response.count;
        text("#notifications-count", `${response.count} новых`);
        if ($("#read-all")) $("#read-all").disabled = !response.count;
    }
    async function allPages(path) {
        let page = 1, rows = [], response;
        do { response = await request(`${path}?page_size=100&page=${page++}`); rows.push(...response.results); } while (response.next);
        return rows;
    }
    function debounce(fn, delay = 300) { let timer; return () => { clearTimeout(timer); timer = setTimeout(() => run(fn), delay); }; }
    function listController({key, path, params, render, pager = `${key}-pager`, size = 20, initialPage = 1}) {
        let page = initialPage, sequence = 0, abort;
        const controls = $(`#${pager}`);
        const status = document.createElement("div"); status.className = "notice mb-3"; status.setAttribute("role", "status");
        controls.before(status);
        const previous = controls.querySelector("[data-page-prev]"), next = controls.querySelector("[data-page-next]");
        async function load() {
            const current = ++sequence; abort?.abort(); abort = new AbortController();
            status.textContent = "Загрузка…"; status.hidden = false; previous.disabled = next.disabled = true;
            const panel = controls.closest(".panel");
            panel?.setAttribute("aria-busy", "true");
            panel?.querySelectorAll("[data-claim], [data-queue-assign]").forEach(button => { button.disabled = true; });
            try {
                const values = {...params(), page, page_size: typeof size === "function" ? size() : size};
                const response = await request(`${path}?${query(values)}`, {signal: abort.signal});
                if (sequence !== current) return;
                render(response);
                const offset = (page - 1) * values.page_size;
                controls.querySelector("[data-page-summary]").textContent = response.count ? `${offset + 1}–${offset + response.results.length} из ${response.count}` : "0 результатов";
                controls.querySelector("[data-page-number]").textContent = `${page} / ${Math.max(1, Math.ceil(response.count / values.page_size))}`;
                previous.disabled = !response.previous; next.disabled = !response.next; status.hidden = true;
                panel?.setAttribute("aria-busy", "false");
            } catch (error) {
                if (sequence !== current) return;
                status.replaceChildren(document.createTextNode(errorText(error)));
                const retry = document.createElement("button"); retry.type = "button"; retry.className = "text-link block mt-2"; retry.textContent = "Повторить загрузку";
                retry.onclick = () => { if (error.status === 404 && page > 1) page = 1; run(load); };
                status.append(retry);
                throw error;
            }
        }
        previous.onclick = () => { page--; run(load); }; next.onclick = () => { page++; run(load); };
        register(key, load);
        return {load, reset: () => { page = 1; return load(); }};
    }
    function initDashboard() {
        register("dashboard", async () => {
            const data = await request("dashboard/");
            text("#current-date", new Date(data.generated_at).toLocaleDateString("ru-RU"));
            text("#kpi-open", data.leads.open); text("#kpi-pending", data.leads.awaiting_response);
            text("#kpi-overdue", data.leads.sla_overdue); text("#kpi-actions", data.leads.next_actions_today);
        });
        listController({key:"attention", path:"leads/", size:5, params:() => ({attention:true}), render: data => {
            html("#dashboard-rows", data.results.map(lead => `<tr><td><a class="text-link" href="${leadUrl(lead.id)}">№${esc(lead.id)}</a><p class="font-semibold mt-1">${esc(lead.fullname)}</p></td><td>${statusBadge(lead)}</td><td>${priorityBadge(lead.score_summary?.priority)}</td><td>${deadline(lead.sla?.response)}</td></tr>`).join(""));
            $("#dashboard-empty").hidden = data.count > 0;
        }});
        listController({key:"actions", path:"leads/", size:5, params:() => ({closed:false,next_action_today:true,ordering:"next_action_at"}), render:data => {
            html("#dashboard-actions", data.results.map(lead => `<a href="${leadUrl(lead.id)}" class="info-box block"><div class="flex justify-between gap-2 text-xs"><strong class="text-primary">${esc(date(lead.next_action_at))}</strong><span class="text-muted">№${esc(lead.id)}</span></div><p class="font-semibold text-sm mt-2">${esc(lead.fullname)}</p><p class="text-xs text-muted mt-2">${esc(lead.next_action)}</p></a>`).join("") || '<p class="empty-state">На сегодня действий нет.</p>');
        }});
    }
    function initLeadList() {
        const initial = new URLSearchParams(location.search), quick = new Set();
        let tab = initial.get("closed") === "true" ? "closed" : me.permissions.view_team ? "all" : "mine";
        const selectors = {search:"lead-search",status:"lead-status",priority:"lead-priority",assignee_id:"lead-assignee",source:"lead-source",ordering:"lead-ordering"};
        html("#lead-status", '<option value="">Все статусы</option>' + dictionaries.statuses.map(item => `<option value="${esc(item.value)}">${esc(item.label)}</option>`).join(""));
        for (const [key,id] of Object.entries(selectors)) if (initial.has(key)) $(`#${id}`).value = initial.get(key);
        if (initial.get("overdue") === "true") quick.add("overdue");
        if (initial.get("priority") === "high") quick.add("high");
        if (initial.get("next_action_today") === "true") quick.add("today");
        const extras = {};
        for (const key of ["awaiting_response","attention"]) if (initial.has(key)) extras[key] = initial.get(key);
        $("#lead-assignee").closest("div").hidden = !me.permissions.view_team;
        if (me.permissions.view_team) run(async () => {
            try {
                const employees = await allPages("team/");
                html("#lead-assignee", '<option value="">Все сотрудники</option>' + employees.map(item => `<option value="${esc(item.user_id)}">${esc(employeeName(item))}</option>`).join(""));
                $("#lead-assignee").value = initial.get("assignee_id") || "";
            } catch (error) { toast(errorText(error)); }
        });
        const footer = $("#lead-prev").closest(".table-footer"); footer.id = "leads-pager";
        $("#lead-prev").setAttribute("data-page-prev", ""); $("#lead-next").setAttribute("data-page-next", "");
        $("#lead-summary").setAttribute("data-page-summary", ""); $("#lead-page").setAttribute("data-page-number", "");
        const controller = listController({key:"leads", path:"leads/", initialPage:Number(initial.get("page")) || 1, size:() => Number($("#lead-page-size").value), params:() => {
            const values = {...extras, closed:tab === "closed"};
            for (const [key,id] of Object.entries(selectors)) values[key] = $(`#${id}`).value;
            if (!values.assignee_id && initial.has("assignee_id")) values.assignee_id = initial.get("assignee_id");
            if (tab === "mine") values.assignee_id = me.user_id;
            if (quick.has("overdue")) values.overdue = true;
            if (quick.has("high")) values.priority = "high";
            if (quick.has("today")) values.next_action_today = true;
            if ($("#lead-date-from").value) values.created_from = new Date(`${$("#lead-date-from").value}T00:00:00`).toISOString();
            if ($("#lead-date-to").value) values.created_to = new Date(`${$("#lead-date-to").value}T23:59:59.999`).toISOString();
            return values;
        }, render:data => {
            text("#lead-count", data.count); $("#lead-empty").hidden = data.count > 0;
            html("#lead-rows", data.results.map(lead => `<tr><td class="whitespace-nowrap"><a class="text-link" href="${leadUrl(lead.id)}">№${esc(lead.id)}</a><p class="text-xs text-muted mt-1">${esc(date(lead.created_at))}</p></td><td><p class="font-semibold">${esc(lead.fullname)}</p><p class="text-xs text-muted mt-1">${esc(lead.email)}</p></td><td>${statusBadge(lead)}</td><td>${priorityBadge(lead.score_summary?.priority)}<p class="text-xs text-muted mt-1">${esc(scoreLabel(lead))}</p></td><td class="whitespace-nowrap">${esc(money(lead.total_amount))}</td><td>${deadline(lead.sla?.response)}</td><td>${esc(lead.assignee_name || "Не назначен")}</td></tr>`).join(""));
            html("#lead-mobile", data.results.map(lead => `<article class="mobile-card"><div class="flex justify-between gap-2"><a class="text-link" href="${leadUrl(lead.id)}">№${esc(lead.id)}</a>${priorityBadge(lead.score_summary?.priority)}</div><p class="font-semibold text-sm mt-3">${esc(lead.fullname)}</p><div class="flex justify-between flex-wrap gap-2 mt-3">${statusBadge(lead)}${deadline(lead.sla?.response)}</div></article>`).join(""));
        }});
        const reflect = () => {
            $$("[data-list-tab]").forEach(button => { button.classList.toggle("is-active", button.dataset.listTab === tab); button.hidden = button.dataset.listTab === "all" && !me.permissions.view_team; });
            $$("[data-quick]").forEach(button => { const active = quick.has(button.dataset.quick); button.classList.toggle("is-active", active); button.setAttribute("aria-pressed", String(active)); });
        };
        for (const id of [...Object.values(selectors),"lead-date-from","lead-date-to","lead-page-size"]) {
            $(`#${id}`).addEventListener(id === "lead-search" ? "input" : "change", debounce(() => { if (id === "lead-assignee") initial.delete("assignee_id"); return controller.reset(); }));
        }
        $$("[data-list-tab]").forEach(button => { button.onclick = () => { tab = button.dataset.listTab; reflect(); run(controller.reset); }; });
        $$("[data-quick]").forEach(button => { button.onclick = () => { const key = button.dataset.quick; quick.has(key) ? quick.delete(key) : quick.add(key); reflect(); run(controller.reset); }; });
        $("#lead-reset").onclick = () => {
            Object.values(selectors).forEach(id => { $(`#${id}`).value = ""; }); $("#lead-ordering").value = "-created_at";
            $("#lead-date-from").value = $("#lead-date-to").value = "";
            Object.keys(extras).forEach(key => delete extras[key]); initial.delete("assignee_id"); quick.clear(); reflect(); run(controller.reset);
        };
        reflect();
    }
    const queueRows = new Map(), claimMutations = new Map();
    function queueButtons(lead) {
        return `${lead.available_actions.claim ? `<button type="button" class="btn btn-primary" data-claim="${esc(lead.id)}">Взять</button>` : ""}${lead.available_actions.assign ? `<button type="button" class="btn btn-secondary" data-queue-assign="${esc(lead.id)}">Назначить</button>` : ""}${!lead.available_actions.claim && !lead.available_actions.assign ? '<span class="text-xs text-muted">Назначение недоступно</span>' : ""}`;
    }
    function initQueue() {
        const controller = listController({key:"queue",path:"queue/",params:() => ({search:$("#queue-search").value,sla_priority:$("#queue-priority").value,source:$("#queue-source").value}),render:data => {
            queueRows.clear(); data.results.forEach(lead => queueRows.set(String(lead.id),lead));
            text("#queue-count", `${data.count} неназначенных`); $("#queue-empty").hidden = data.count > 0;
            const restricted = '<span class="text-xs text-muted">После назначения</span>';
            html("#queue-rows", data.results.map(lead => `<tr><td><strong>№${esc(lead.id)}</strong><p class="text-xs text-muted mt-1">${esc(date(lead.created_at))}</p></td><td>${restricted}</td><td>${esc(label("sources",lead.source))}</td><td>${restricted}</td><td>${priorityBadge(lead.sla?.priority)}</td><td>${deadline(lead.sla?.response)}</td><td>${queueButtons(lead)}</td></tr>`).join(""));
            html("#queue-mobile", data.results.map(lead => `<article class="mobile-card"><div class="flex justify-between gap-2"><strong>№${esc(lead.id)}</strong>${priorityBadge(lead.sla?.priority)}</div><p class="text-xs text-muted mt-3">${esc(label("sources",lead.source))}</p><div class="flex flex-wrap justify-between items-center gap-3 mt-4">${deadline(lead.sla?.response)}${queueButtons(lead)}</div></article>`).join(""));
            for (const [id, mutation] of claimMutations) if (mutation.inFlight) $$(`[data-claim="${id}"]`).forEach(button => { button.disabled = true; });
        }});
        ["#queue-search","#queue-priority","#queue-source"].forEach(selector => $(selector).addEventListener("input",debounce(controller.reset)));
        document.addEventListener("click", event => {
            const button = event.target.closest("[data-claim]"); if (!button) return;
            const id = button.dataset.claim, lead = queueRows.get(id); if (!lead || sessionExpired) return;
            const mutation = claimMutations.get(id) || new CRMHttp.Mutation(csrfClient); claimMutations.set(id,mutation);
            if (mutation.inFlight) return;
            $$(`[data-claim="${id}"]`).forEach(el => { el.disabled = true; });
            const submitClaim = async () => {
                if (mutation.inFlight || sessionExpired) return;
                $$(`[data-claim="${id}"]`).forEach(el => { el.disabled = true; });
                try {
                    const result = await (mutation.pending ? mutation.retry() : mutation.send(`leads/${id}/claim/`,{expected_version:lead.version}));
                    location.assign(leadUrl(result.lead_id));
                } catch (error) {
                    pageError(errorText(error));
                    if (mutation.pending) {
                        const retry = document.createElement("button"); retry.type = "button";
                        retry.className = "text-link block mt-3"; retry.textContent = `Повторить отправку: заявка №${id}`;
                        retry.onclick = () => { retry.disabled = true; run(submitClaim); };
                        $("#page-error-text").append(retry);
                    }
                    if (error.status === 409 || error.status === 404) await controller.reset();
                } finally { $$(`[data-claim="${id}"]`).forEach(el => { el.disabled = false; el.textContent = mutation.pending ? "Повторить отправку" : "Взять"; }); }
            };
            run(submitClaim);
        });
    }
    function initTeam() {
        const controller = listController({key:"team",path:"team/",params:() => ({search:$("#team-search").value,assignable:$("#team-status").value === "" ? "" : $("#team-status").value === "available"}),render:data => {
            const available = item => item.is_available && item.is_active && item.user_is_active;
            const badge = item => `<span class="badge badge-${available(item) ? "green" : "neutral"}">${available(item) ? "Принимает заявки" : "Недоступен"}</span>`;
            html("#team-rows", data.results.map(item => `<tr><td class="font-semibold">${esc(employeeName(item))}<p class="text-xs text-muted">${esc(label("roles",item.role))}</p></td><td>${badge(item)}</td><td><p class="text-xs mb-2">${item.open_count} из ${item.assigned_count} назначенных</p><div class="progress-track"><div class="progress-fill" style="width:${item.assigned_count ? Math.min(100,item.open_count/item.assigned_count*100) : 0}%"></div></div></td><td>${item.overdue_count}</td><td>${item.due_today_count}</td><td><a class="text-link" href="${esc(listUrl({assignee_id:item.user_id}))}">Заявки сотрудника</a></td></tr>`).join(""));
            html("#team-mobile", data.results.map(item => `<article class="mobile-card"><p class="font-semibold text-sm mb-2">${esc(employeeName(item))}</p>${badge(item)}<p class="text-xs text-muted mt-3">Открыто: ${item.open_count} · Просрочено: ${item.overdue_count} · Действий сегодня: ${item.due_today_count}</p><a class="text-link inline-block mt-3" href="${esc(listUrl({assignee_id:item.user_id}))}">Заявки сотрудника</a></article>`).join(""));
            $("#team-empty").hidden = data.count > 0;
        }});
        $("#team-search").addEventListener("input",debounce(controller.reset)); $("#team-status").addEventListener("change",() => run(controller.reset));
    }
    function renderDetail() {
        const lead = detailLead, actions = lead.available_actions;
        text("#detail-title",`Заявка №${lead.id}`); html("#detail-status",statusBadge(lead));
        text("#detail-meta",`${date(lead.created_at)} · ${label("sources",lead.source)} · Версия ${lead.version}`);
        text("#detail-company",lead.fullname); text("#detail-person",""); text("#detail-phone",lead.phone_number); text("#detail-email",lead.email);
        text("#detail-request",lead.comment || "Комментарий клиента не указан"); text("#detail-total",money(lead.total_amount)); text("#detail-assignee",lead.assignee_name || "Не назначен");
        html("#detail-items",lead.items.map(item => `<tr><td>${esc(item.product_name)}</td><td>${esc(money(item.product_price))}</td><td>${esc(item.quantity)}</td><td>${esc(money(item.line_total))}</td></tr>`).join(""));
        $("#detail-items-empty").hidden = lead.items.length > 0;
        html("#detail-priority",priorityBadge(lead.score?.priority)); text("#detail-score",scoreLabel(lead));
        $("#detail-score-bar").style.width = `${Math.max(0,Math.min(100,Number(lead.score?.score) || 0))}%`;
        text("#detail-score-meta",lead.score ? `Версия правил ${lead.score.model_version} · ${date(lead.score.predicted_at)}${lead.scoring.is_stale ? " · Ожидается актуальная оценка" : ""}` : scoreLabel(lead));
        $("#detail-score-factors").hidden = !lead.score;
        html("#detail-factors",(lead.score?.explanation?.reasons || []).map(reason => `<li>${esc(reason.label)}: ${esc(reason.points)} баллов</li>`).join("") || '<li>Факторы не сохранены.</li>');
        html("#detail-features",Object.entries(lead.score?.features || {}).map(([key,value]) => `<div><dt class="font-semibold">${esc(key)}</dt><dd>${esc(typeof value === "object" ? JSON.stringify(value) : value)}</dd></div>`).join(""));
        html("#detail-reaction",deadline(lead.sla?.response)); html("#detail-resolution",deadline(lead.sla?.resolution));
        html("#detail-next-action",`${esc(lead.next_action || "Не запланировано")}<br>${deadline(lead.next_action_reminder)}`);
        $("#detail-closed").hidden = !actions.reopen;
        text("#detail-closed",`Заявка закрыта. Дата: ${date(lead.processed_at)}. Результат сохранён в истории.`);
        $("#next-action-button").hidden = !actions.set_next_action; $("#assignee-button").hidden = !actions.assign;
        $("#assignee-button").dataset.dialog = "assign"; text("#assignee-button",lead.assignee_id ? "Переназначить" : "Назначить");
        $("#interaction-add-button").hidden = !actions.register_interaction;
        $("#comment-form").hidden = !actions.add_comment && !$("#comment-body").value;
        $("#comment-form button[type=submit]").disabled = !actions.add_comment;
        const buttons = [];
        if (actions.claim) buttons.push('<button class="btn btn-primary" type="button" data-dialog="claim">Взять в работу</button>');
        if (actions.assign) buttons.push('<button class="btn btn-secondary" type="button" data-dialog="assign">Назначить</button>');
        if (actions.register_interaction) buttons.push('<button class="btn btn-secondary" type="button" data-dialog="interaction">Зарегистрировать контакт</button>');
        lead.available_transitions.forEach(transition => buttons.push(`<button class="btn btn-secondary" type="button" data-dialog="transition" data-status="${esc(transition.status)}">${esc(transition.label)}</button>`));
        if (actions.reopen) buttons.push('<button class="btn btn-primary" type="button" data-dialog="reopen">Открыть повторно</button>');
        html("#detail-actions",buttons.join(""));
    }
    const detailLists = new Map();
    function initDetail() {
        const loadCard = register("card",async () => {
            try { detailLead = await request(`leads/${config.lead_id}/`); renderDetail(); clearPageError(); $("#crm-page-content").inert = false; }
            catch(error) { detailLead = null; pageError(errorText(error)); $("#crm-page-content").inert = true; throw error; }
        });
        const defs = {
            history:["timeline/","#detail-timeline",item => `<div class="timeline-event"><p class="text-xs text-muted">${esc(date(item.created_at))} · ${item.actor_id ? `Сотрудник №${esc(item.actor_id)}` : "Система"}</p><p class="text-sm font-semibold mt-2">${esc(label("event_kinds",item.kind))}</p><p class="text-sm whitespace-pre-wrap">${esc(item.comment?.text || item.interaction?.description || item.data.result || item.data.reason || item.data.next_action || "")}</p>${item.kind === "change_status" || item.kind === "close" ? `<p class="text-xs">${esc(label("statuses",item.data.to_status))}</p>` : ""}</div>`],
            comments:["comments/","#detail-comments",item => `<article class="info-box"><div class="flex justify-between gap-2 text-xs mb-3"><strong>Сотрудник №${esc(item.author_id || "—")}</strong><span class="text-muted">${esc(date(item.created_at))}</span></div><p class="text-sm whitespace-pre-wrap">${esc(item.text)}</p></article>`],
            interactions:["interactions/","#detail-interactions",item => `<article class="info-box"><p class="font-semibold text-sm">${esc(label("channels",item.channel))} · ${esc(label("directions",item.direction))} · ${esc(label("interaction_results",item.result))}</p><p class="text-xs text-muted mt-1">${esc(date(item.occurred_at))}</p><p class="text-sm mt-3 whitespace-pre-wrap">${esc(item.description)}</p></article>`],
            behavior:["behavior/","#detail-behavior",item => `<article class="info-box text-sm"><p>${esc(label("behavior_kinds",item.kind))}</p><p>${esc(item.product_name || item.route_name || "")}</p><p class="text-xs text-muted mt-2">${esc(date(item.occurred_at))} · ${esc(({lead:"Связано с заявкой",profile:"История профиля",visitor:"История посетителя"})[item.association])}</p></article>`],
        };
        for (const [key,[path,target,renderer]] of Object.entries(defs)) {
            const controller = listController({key,path:`leads/${config.lead_id}/${path}`,params:() => ({}),render:data => html(target,data.results.map(renderer).join("") || '<p class="text-sm text-muted">Записей пока нет.</p>')});
            detailLists.set(key,controller); if (key !== "history") loaders.delete(key);
        }
        text("#behavior-source","Прямые события заявки и доступная история профиля или посетителя за 30 дней до обращения.");
        $$("[data-detail-tab]").forEach(button => { button.onclick = () => {
            activeTab = button.dataset.detailTab;
            $$("[data-detail-tab]").forEach(el => el.classList.toggle("is-active",el === button));
            $$("[data-detail-panel]").forEach(el => { el.hidden = el.dataset.detailPanel !== activeTab; });
            run(detailLists.get(activeTab).load);
        }; });
        $("#copy-phone").onclick = () => copy(detailLead?.phone_number); $("#copy-email").onclick = () => copy(detailLead?.email);
        const form = $("#comment-form"), mutation = new CRMHttp.Mutation(csrfClient); let version;
        $("#comment-body").addEventListener("input", () => { text("#comment-counter",`${$("#comment-body").value.length} / 10000`); if (version == null) version = detailLead?.version; });
        form.onsubmit = event => {
            event.preventDefault(); if (mutation.inFlight || sessionExpired || !detailLead) return;
            const body = {expected_version:version ?? detailLead.version,text:$("#comment-body").value};
            const button = form.querySelector("button[type=submit]"); button.disabled = true; lockFields(form,true); $("#comment-error").hidden = true;
            run(async () => {
                let saved = false;
                try {
                    await (mutation.pending ? mutation.retry() : mutation.send(`leads/${config.lead_id}/comments/`,body));
                    saved = true;
                    $("#comment-body").value = ""; text("#comment-counter","0 / 10000"); version = undefined; toast("Комментарий сохранён.");
                    await refreshDetail();
                } catch (error) {
                    if (saved) pageError("Комментарий сохранён, но данные не обновились. " + errorText(error));
                    else formError(form,"#comment-error",error,async () => { await loadCard(); version = detailLead.version; });
                }
                finally { lockFields(form,Boolean(mutation.pending)); button.disabled = !detailLead?.available_actions.add_comment; button.textContent = mutation.pending ? "Повторить отправку" : "Добавить"; }
            });
        };
    }
    async function refreshDetail() {
        await loaders.get("card")();
        await Promise.allSettled([detailLists.get(activeTab).reset(),updateUnread()]);
    }
    async function copy(value) { try { await navigator.clipboard.writeText(value || ""); toast("Скопировано."); } catch { toast("Не удалось скопировать. Выделите текст вручную."); } }
    function initNotifications() {
        let filter = "all"; const busy = new Set();
        const controller = listController({key:"notifications",path:"notifications/",params:() => ({unread:filter === "unread" ? true : ""}),render:data => {
            $("#notifications-empty").hidden = data.count > 0;
            html("#notifications-list",data.results.map(item => `<article class="notification-row ${item.read_at ? "" : "is-unread"}"><div class="min-w-0"><p class="text-sm font-semibold">${esc(label("event_kinds",item.kind))}</p><p class="text-xs text-muted mt-2">${esc(date(item.created_at))}</p><a class="text-link inline-block mt-3" href="${leadUrl(item.lead_id)}">Заявка №${esc(item.lead_id)}</a></div>${item.read_at ? '<span class="text-xs text-muted">Прочитано</span>' : `<button class="text-link" type="button" data-read="${esc(item.id)}">Прочитать</button>`}</article>`).join(""));
        }});
        $$("[data-notification-filter]").forEach(button => { button.onclick = () => { filter = button.dataset.notificationFilter; $$("[data-notification-filter]").forEach(el => el.classList.toggle("is-active",el === button)); run(controller.reset); }; });
        const read = async (id, button) => {
            if (busy.has(id) || sessionExpired) return; busy.add(id); button.disabled = true;
            try { await request(id === "all" ? "notifications/read-all/" : `notifications/${id}/read/`,{method:"POST",body:{}}); await Promise.all([controller.reset(),updateUnread()]); }
            catch(error) { pageError(errorText(error)); }
            finally { busy.delete(id); button.disabled = id === "all" && Number($("#header-unread").textContent) === 0; }
        };
        $("#read-all").onclick = () => run(() => read("all",$("#read-all")));
        document.addEventListener("click",event => { const button = event.target.closest("[data-read]"); if (button) run(() => read(button.dataset.read,button)); });
    }
    function initSLA() {
        let policy, saving = false, dirty = false, uncertain = false;
        const form = $("#sla-form"), button = form.querySelector("button[type=submit]");
        const fill = () => {
            $("#sla-base-response").value = policy.response_minutes;
            for (const priority of ["high","medium","low"]) {
                $(`#sla-${priority}`).value = policy.priority_overrides[priority]?.response_minutes ?? policy.response_minutes;
                $(`#sla-resolution-${priority}`).value = policy.priority_overrides[priority]?.resolution_minutes ?? policy.resolution_minutes;
            }
            $("#sla-resolution").value = policy.resolution_minutes; $("#sla-warning").value = policy.warning_percent;
            $("#sla-default-priority").value = policy.default_priority; text("#sla-version",`Версия ${policy.version} · ${date(policy.created_at)}`);
        };
        const load = register("sla",async () => {
            const current = await request("sla-policies/current/");
            if (!dirty && !uncertain) { policy = current; fill(); }
            else if (policy && current.version !== policy.version) text("#sla-version",`На сервере версия ${current.version}; ваши значения сохранены в форме.`);
        });
        form.addEventListener("input",() => { dirty = true; });
        $("#sla-reset").onclick = () => run(async () => {
            if (saving) return;
            try {
                policy = await request("sla-policies/current/"); dirty = uncertain = false; lockFields(form,false); button.disabled = false; fill(); $("#sla-error").hidden = true;
            } catch(error) { formError(form,"#sla-error",error); }
        });
        form.onsubmit = event => {
            event.preventDefault(); if (saving || uncertain || sessionExpired || !policy) return;
            const body = {response_minutes:Number($("#sla-base-response").value),resolution_minutes:Number($("#sla-resolution").value),warning_percent:Number($("#sla-warning").value),default_priority:$("#sla-default-priority").value,priority_overrides:{}};
            for (const key of ["high","medium","low"]) body.priority_overrides[key] = {response_minutes:Number($(`#sla-${key}`).value),resolution_minutes:Number($(`#sla-resolution-${key}`).value)};
            saving = true; button.disabled = true; lockFields(form,true); $("#sla-error").hidden = true;
            run(async () => {
                try { policy = await request("sla-policies/",{method:"POST",body}); dirty = false; fill(); toast("Новая политика SLA сохранена."); }
                catch(error) {
                    uncertain = error.uncertain; formError(form,"#sla-error",error);
                    if (uncertain) {
                        const verify = document.createElement("button"); verify.type = "button";
                        verify.className = "text-link block mt-3"; verify.textContent = "Проверить сохранение";
                        verify.onclick = () => run(async () => {
                            verify.disabled = true;
                            try {
                                const current = await request("sla-policies/current/");
                                const same = ["response_minutes","resolution_minutes","warning_percent","default_priority"].every(key => current[key] === body[key]) &&
                                    ["high","medium","low"].every(priority => ["response_minutes","resolution_minutes"].every(key => current.priority_overrides[priority]?.[key] === body.priority_overrides[priority][key]));
                                if (same && current.version > policy.version) {
                                    policy = current; dirty = uncertain = false; lockFields(form,false); button.disabled = false; fill();
                                    $("#sla-error").hidden = true; toast("На сервере сохранена политика с этими значениями.");
                                } else {
                                    text("#sla-version",`На сервере версия ${current.version}. Значения отличаются; ваши данные оставлены в форме.`);
                                    toast("Проверьте сохранение позже или загрузите текущую политику кнопкой «Отменить изменения».");
                                }
                            } catch(e) { toast(errorText(e)); }
                            finally { verify.disabled = false; }
                        });
                        $("#sla-error").append(document.createTextNode(" Результат сохранения неизвестен. Проверьте текущую политику перед новой отправкой."),verify);
                    }
                }
                finally { saving = false; lockFields(form,uncertain); button.disabled = uncertain; }
            });
        };
    }
    const dialog = $("#action-dialog"), actionForm = $("#action-form");
    let draft = null, opening = false;
    const select = (name,title,options) => `<div><label class="field-label" for="dialog-${name}">${esc(title)}</label><select class="field" name="${name}" id="dialog-${name}" required>${options.map(([value,label]) => `<option value="${esc(value)}">${esc(label)}</option>`).join("")}</select></div>`;
    const textarea = (name,title) => `<div><label class="field-label" for="dialog-${name}">${esc(title)}</label><textarea class="field" name="${name}" id="dialog-${name}" rows="4" maxlength="10000" required></textarea></div>`;
    const dateInput = name => `<div><label class="field-label" for="dialog-${name}">Дата и время${name === "occurred_at" ? " (по умолчанию — время отправки)" : ""}</label><input class="field" name="${name}" id="dialog-${name}" type="datetime-local" step="1" ${name === "occurred_at" ? "" : "required"}></div>`;
    const choicePairs = group => dictionaries[group].map(item => [item.value,item.label]);
    function closeDialog() {
        if (draft?.mutation.inFlight) return;
        if (draft?.mutation.pending) { toast("Результат отправки неизвестен. Повторите исходный запрос с тем же ключом."); return; }
        dialog.close(); draft = null;
    }
    function actionAllowed(context, action, target) {
        if (action === "transition") return context.available_transitions?.some(item => item.status === target);
        return context.available_actions?.[({assign:"assign",claim:"claim",interaction:"register_interaction",next_action:"set_next_action",reopen:"reopen"})[action]];
    }
    async function openDialog(action, context, target, fromQueue = false) {
        if (opening || draft || sessionExpired || !actionAllowed(context,action,target)) return;
        opening = true;
        try {
            let title, fields = "", hint = "Изменение будет сохранено в истории заявки.";
            if (action === "assign") {
                const employees = await allPages("employees/assignable/");
                title = context.assignee_id ? "Переназначить заявку" : "Назначить ответственного";
                fields = select("assignee_id","Ответственный",[["","Выберите сотрудника"],...employees.map(item => [item.user_id,employeeName(item)])]);
                hint = employees.length ? "Текущие сроки обработки сохранятся." : "Нет доступных сотрудников. Настройте доступность сотрудника перед назначением.";
            } else if (action === "interaction") {
                title = "Зарегистрировать контакт";
                fields = select("channel","Канал",choicePairs("channels")) + select("direction","Направление",[["outbound",label("directions","outbound")],["inbound",label("directions","inbound")]]) + select("result","Результат",choicePairs("interaction_results")) + dateInput("occurred_at") + textarea("description","Описание контакта");
                hint = "Контакт регистрируется вручную. Статус меняется отдельным действием после успешного контакта.";
            } else if (action === "next_action") {
                title = "Следующее действие"; fields = textarea("next_action","Что сделать") + dateInput("next_action_at");
                hint = "Укажите будущее время. Сроки SLA не изменятся.";
            } else if (action === "reopen") { title = "Открыть повторно"; fields = textarea("reason","Причина повторного открытия"); hint = "Будет открыт новый цикл обработки с новой SLA-политикой. Ответственный сохранится."; }
            else if (action === "claim") title = "Взять заявку в работу";
            else {
                const transition = context.available_transitions.find(item => item.status === target);
                title = transition.label; if (transition.requires_result) fields = textarea("result",target === "completed" ? "Итог обработки" : "Причина закрытия");
            }
            draft = {action,target,fromQueue,id:context.id,version:context.version,mutation:new CRMHttp.Mutation(csrfClient)};
            text("#dialog-title",title); html("#dialog-fields",fields); text("#dialog-hint",hint); $("#dialog-error").hidden = true;
            $("#dialog-submit").disabled = false; text("#dialog-submit","Сохранить");
            if (action === "next_action") actionForm.elements.next_action.value = context.next_action || "";
            dialog.showModal(); actionForm.querySelector("input,select,textarea")?.focus();
        } catch(error) { pageError(errorText(error)); }
        finally { opening = false; }
    }
    function initDialogs() {
        $$('[data-dialog-close]').forEach(button => { button.onclick = closeDialog; });
        dialog.addEventListener("cancel",event => { event.preventDefault(); closeDialog(); });
        document.addEventListener("click",event => {
            const assign = event.target.closest("[data-queue-assign]");
            if (assign) { const lead = queueRows.get(assign.dataset.queueAssign); if (lead) run(() => openDialog("assign",lead,null,true)); return; }
            const button = event.target.closest("[data-dialog]");
            if (button && detailLead) run(() => openDialog(button.dataset.dialog,detailLead,button.dataset.status));
        });
        actionForm.onsubmit = event => {
            event.preventDefault(); if (!draft || draft.mutation.inFlight || sessionExpired) return;
            const current = draft, mutation = current.mutation, body = {expected_version:current.version};
            for (const element of actionForm.querySelectorAll("input,select,textarea")) {
                if (element.name === "occurred_at" && !element.value) continue;
                body[element.name] = element.type === "datetime-local" ? new Date(element.value).toISOString() : element.value;
            }
            if (body.assignee_id) body.assignee_id = Number(body.assignee_id);
            if (current.action === "transition") body.status = current.target;
            const path = ({assign:"assign/",claim:"claim/",interaction:"interactions/",next_action:"next-action/",transition:"transition/",reopen:"reopen/"})[current.action];
            $("#dialog-submit").disabled = true; lockFields(actionForm,true); $("#dialog-error").hidden = true;
            run(async () => {
                try {
                    await (mutation.pending ? mutation.retry() : mutation.send(`leads/${current.id}/${path}`,body,current.action === "next_action" ? "PATCH" : "POST"));
                    dialog.close(); draft = null; toast("Изменения сохранены.");
                    if (current.fromQueue) await loaders.get("queue")(); else await refreshDetail();
                } catch(error) {
                    if (!draft) { pageError("Изменение сохранено, но данные не обновились. " + errorText(error)); return; }
                    formError(actionForm,"#dialog-error",error,async () => {
                        let context;
                        if (current.fromQueue) { await loaders.get("queue")(); context = queueRows.get(String(current.id)); }
                        else { await loaders.get("card")(); context = detailLead; }
                        if (!context || !actionAllowed(context,current.action,current.target)) {
                            $("#dialog-submit").disabled = true;
                            throw new CRMHttp.APIError("Действие больше недоступно. Введённый текст сохранён; закройте диалог после проверки.",409);
                        }
                        current.version = context.version; $("#dialog-submit").disabled = false;
                    });
                } finally {
                    lockFields(actionForm,Boolean(mutation.pending)); $("#dialog-submit").disabled = false;
                    text("#dialog-submit",mutation.pending ? "Повторить отправку" : "Сохранить");
                }
            });
        };
    }
    async function boot() {
        text("#page-status","Загрузка…"); $("#page-status").hidden = false; $("#page-retry").disabled = true;
        try {
            [me,dictionaries] = await Promise.all([request("me/"),request("dictionaries/")]);
            sessionExpired = false; clearPageError(); text("#shell-name",employeeName(me)); text("#shell-role",label("roles",me.role));
            text("#header-role",label("roles",me.role));
            if ($('[data-nav="team"]')) $('[data-nav="team"]').hidden = !me.permissions.view_team;
            if ($('[data-nav="sla_settings"]')) $('[data-nav="sla_settings"]').hidden = !me.permissions.manage_sla;
            if (!initialized) {
                initShell(); initDialogs();
                ({dashboard:initDashboard,lead_list:initLeadList,queue:initQueue,team:initTeam,lead_detail:initDetail,notifications:initNotifications,sla_settings:initSLA})[config.page]();
                initialized = true;
            }
            const results = await Promise.allSettled([...loaders.values()].map(load => load()));
            const failed = results.find(result => result.status === "rejected");
            if (failed) pageError(errorText(failed.reason));
            $("#crm-page-content").inert = sessionExpired || (config.page === "lead_detail" && !detailLead) || (config.page === "sla_settings" && Boolean(failed));
            $("#crm-page-content").setAttribute("aria-busy","false");
            await updateUnread();
        } catch(error) { pageError(errorText(error)); }
        finally { $("#page-status").hidden = true; $("#page-retry").disabled = false; }
    }
    $("#page-retry").onclick = () => run(boot);
    run(boot);
})();
