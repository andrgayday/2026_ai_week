export function element(tag, text, className) {
    const node = document.createElement(tag);
    if (text !== undefined) node.textContent = text;
    if (className) node.className = className;
    return node;
}

const dates = new Intl.DateTimeFormat("ru-RU", { dateStyle: "medium" });

export function displayDate(value) {
    return dates.format(new Date(value));
}

export function formatTimestamp(seconds, withMilliseconds = true) {
    const milliseconds = withMilliseconds ? Math.round(seconds * 1000) : Math.floor(seconds) * 1000;
    const total = Math.floor(milliseconds / 1000);
    const hours = Math.floor(total / 3600);
    const minutes = Math.floor(total / 60) % 60;
    const units = hours ? [hours, minutes, total % 60] : [minutes, total % 60];
    const time = units.map((value) => String(value).padStart(2, "0")).join(":");
    const fraction = String(milliseconds % 1000).padStart(3, "0");
    return withMilliseconds ? `${time}.${fraction}` : time;
}

export function scrollTable(table, label) {
    const wrapper = element("div", undefined, "table-scroll");
    wrapper.setAttribute("role", "region");
    wrapper.setAttribute("aria-label", label);
    wrapper.tabIndex = 0;
    wrapper.append(table);
    return wrapper;
}

export function tableHeading(labels) {
    const head = element("thead");
    const row = element("tr");
    for (const label of labels) {
        const cell = element("th", label);
        cell.scope = "col";
        row.append(cell);
    }
    head.append(row);
    return head;
}

export function downloadText(text, format, filename) {
    const url = URL.createObjectURL(new Blob([text], { type: format }));
    const link = element("a");
    link.href = url;
    link.download = filename;
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
}
