import { downloadText, element, scrollTable, tableHeading } from "./record-ui.js";

const labels = {
    match: "Соответствует",
    mismatch: "Не соответствует",
    theme_unconfirmed: "Тема не подтверждена",
    partial: "Частично подтверждено",
    insufficient: "Недостаточно данных",
};
const checkGroups = {
    match: "Выполнено",
    mismatch: "Не выполнено",
    insufficient: "Недостаточно данных",
};
const checkNames = {
    duration: "Хронометраж",
    theme: "Тема и цели проекта",
};

function checkTitle(check) {
    const ids = check.references.map((reference) => reference.id);
    return [checkNames[check.kind], ...ids].join(" · ");
}

function renderChecks(checks) {
    const result = document.createDocumentFragment();
    for (const [status, label] of Object.entries(checkGroups)) {
        const group = checks.filter((check) => check.status === status);
        if (group.length === 0) {
            continue;
        }
        const container = document.createElement("section");
        const heading = document.createElement("strong");
        const list = document.createElement("ul");
        container.classList.add("review-check-group", status);
        heading.textContent = label;
        for (const check of group) {
            const item = document.createElement("li");
            const title = document.createElement("strong");
            const reason = document.createElement("p");
            title.textContent = checkTitle(check);
            reason.textContent = check.reason;
            item.append(title, reason);
            if (check.evidence) {
                const quote = document.createElement("blockquote");
                quote.textContent = check.evidence;
                item.append(quote);
            }
            if (check.references.length) {
                const details = document.createElement("details");
                const summary = document.createElement("summary");
                const references = document.createElement("ul");
                summary.textContent = "Пункты проекта";
                for (const reference of check.references) {
                    const entry = document.createElement("li");
                    entry.textContent = `${reference.id} · ${reference.text}`;
                    references.append(entry);
                }
                details.append(summary, references);
                item.append(details);
            }
            list.append(item);
        }
        container.append(heading, list);
        result.append(container);
    }
    return result;
}

function renderRow(finding) {
    const row = document.createElement("tr");
    const material = document.createElement("th");
    const id = document.createElement("strong");
    const description = document.createElement("p");
    const metadata = document.createElement("td");
    const status = document.createElement("td");
    const badge = document.createElement("span");
    const explanation = document.createElement("td");

    material.scope = "row";
    id.textContent = `№ ${finding.material.number}`;
    description.textContent = finding.material.description || "Описание отсутствует";
    material.append(id, description);
    metadata.className = "material-meta";
    const date = document.createElement("p");
    date.textContent = finding.material.broadcast_date || "Дата не указана";
    const duration = document.createElement("p");
    duration.textContent = finding.material.duration || "Хронометраж не указан";
    metadata.append(date, duration);
    badge.classList.add("review-status", finding.status);
    badge.textContent = labels[finding.status];
    status.append(badge);
    explanation.append(renderChecks(finding.checks));
    if (finding.material.evidence) {
        const details = document.createElement("details");
        const summary = document.createElement("summary");
        const quote = document.createElement("blockquote");
        summary.textContent = "Строка справки";
        quote.textContent = finding.material.evidence;
        details.append(summary, quote);
        explanation.append(details);
    }
    row.append(material, metadata, status, explanation);
    return row;
}

function csvCell(value) {
    const safeValue = /^[\s]*[=+@-]/.test(value) || /^[\t\r\n]/.test(value) ? "'" + value : value;
    return '"' + safeValue.replaceAll('"', '""') + '"';
}

function csvChecks(checks, status) {
    return checks.filter((check) => check.status === status).map((check) => {
        const references = check.references.map((item) => `${item.id} · ${item.text}`).join("\n");
        return [checkTitle(check), check.reason, check.evidence, references].filter(Boolean).join("\n");
    }).join("\n\n");
}

function downloadReview(review, id) {
    const rows = [
        [
            "№", "Видеоматериал", "Дата", "Хронометраж", "Статус",
            ...Object.values(checkGroups), "Строка справки",
        ],
        ...review.rows.map((row) => [
            row.material.number, row.material.description, row.material.broadcast_date,
            row.material.duration, labels[row.status],
            ...Object.keys(checkGroups).map((status) => csvChecks(row.checks, status)),
            row.material.evidence,
        ]),
    ];
    const csv = rows.map((row) => row.map(csvCell).join(";")).join("\r\n");
    downloadText("\uFEFF" + csv + "\r\n", "text/csv;charset=utf-8", `broadcast-review-${id}.csv`);
}

export function renderReview(record) {
    const result = record.result;
    const view = document.createDocumentFragment();
    const download = element("button", "Скачать CSV", "button");
    download.type = "button";
    download.addEventListener("click", () => downloadReview(result, record.id));

    const summary = element("section", undefined, "detail-section");
    summary.append(element("h3", `Проверено материалов — ${result.rows.length}`));
    const statuses = Object.entries(labels).flatMap(([status, label]) => {
        const count = result.rows.filter((row) => row.status === status).length;
        return count ? [`${label} — ${count}`] : [];
    });
    summary.append(element("p", statuses.join(" · "), "muted"));
    if (result.omitted_criteria_count) {
        summary.append(element("p",
            `При извлечении требований пропущено пунктов — ${result.omitted_criteria_count}.`, "muted"));
    }

    const table = element("table", undefined, "report-table");
    table.append(tableHeading(["Видеоматериал", "Дата и хронометраж", "Статус", "Проверки по пунктам"]));
    const body = element("tbody");
    body.append(...result.rows.map(renderRow));
    table.append(body);
    view.append(summary, scrollTable(table, "Результаты по видеоматериалам"));
    return { view, actions: [download] };
}
