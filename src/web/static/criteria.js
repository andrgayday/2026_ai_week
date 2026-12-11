import { downloadText, element, scrollTable, tableHeading } from "./record-ui.js";

export const months = [
    "Январь", "Февраль", "Март", "Апрель", "Май", "Июнь",
    "Июль", "Август", "Сентябрь", "Октябрь", "Ноябрь", "Декабрь",
];

const targets = {
    material: "Отдельный материал",
    batch: "Совокупность материалов",
    schedule: "Сроки и график",
    document: "Документы",
    project: "Проект",
    other: "Прочее",
};

function showPlan(plan, year) {
    const section = element("section", undefined, "detail-section");
    section.append(element("h3", `Помесячный план · ${year}`));
    if (!plan.length) {
        section.append(element("p", "В документе не найден помесячный план.", "muted"));
        return section;
    }
    section.append(element("p", "Количество материалов без учёта повторов", "details-description"));
    const table = element("table", undefined, "plan-table");
    const fields = ["expanded", "news", "rubrics", "total"];
    table.append(tableHeading([
        "Месяц", "Расширенные", "Информационные", "Рубрики", "Всего",
    ]));
    const body = element("tbody");
    for (const entry of plan) {
        const row = element("tr");
        const month = element("th", months[entry.month - 1]);
        month.scope = "row";
        row.append(month, ...fields.map((field) => element("td", entry[field])));
        body.append(row);
    }
    const foot = element("tfoot");
    const totals = element("tr");
    const label = element("th", "Итого по строкам");
    label.scope = "row";
    totals.append(label, ...fields.map((field) => element(
        "td", plan.reduce((sum, entry) => sum + entry[field], 0),
    )));
    foot.append(totals);
    table.append(body, foot);
    section.append(scrollTable(table, "Таблица помесячного плана"));
    return section;
}

function showEntries(title, entries, open = false) {
    const section = element("details", undefined, "detail-section");
    section.open = open;
    const heading = element("summary", title);
    heading.append(element("span", entries.length, "section-count"));
    section.append(heading);
    if (!entries.length) {
        section.append(element("p", "В документе не найдено.", "muted"));
        return section;
    }
    const list = element("ul", undefined, "project-list");
    for (const entry of entries) {
        const item = element("li");
        const excerpt = element("details");
        excerpt.append(element("summary", "Цитата из проекта"), element("blockquote", entry.source_quote));
        item.append(
            element("small", [entry.id, targets[entry.target]].filter(Boolean).join(" · ")),
            element("p", entry.requirement ?? entry.text),
            excerpt,
        );
        list.append(item);
    }
    section.append(list);
    return section;
}

export function renderRequirements(record) {
    const view = document.createDocumentFragment();
    const download = element("button", "Скачать JSON", "button");
    download.type = "button";
    download.addEventListener("click", () => downloadText(
        JSON.stringify({ ...record.contents, name: record.name, year: record.year, monthly_plan: record.monthly_plan }, null, 2) + "\n",
        "application/json;charset=utf-8",
        `requirements-${record.year}.json`,
    ));
    const { criteria, goals, tasks, omitted_count: omitted } = record.contents;
    view.append(showPlan(record.monthly_plan, record.year));
    if (omitted) {
        view.append(element("p", `Пропущено пунктов без подтверждённых цитат — ${omitted}.`, "muted"));
    }
    view.append(
        showEntries("Оценочные критерии", criteria, true),
        showEntries("Цели проекта", goals),
        showEntries("Задачи проекта", tasks),
    );
    return { view, actions: [download] };
}
