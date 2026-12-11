import { renderReview } from "./assessment.js";
import { months, renderRequirements } from "./criteria.js";
import { responseJson } from "./document-input.js";
import { initializeMaterials } from "./materials.js";
import { displayDate, element } from "./record-ui.js";
import { initializeRecordForm } from "./record-form.js";

const projectsPath = "/projects";
const projectsApi = "/v1/requirements";
const notesApi = "/v1/broadcast-reviews";
const projectPath = (id) => `${projectsPath}/${id}`;
const notePath = (projectId, noteId, view) => `${projectPath(projectId)}/notes/${noteId}/${view}`;
const get = (url) => fetch(url).then(responseJson);
const monthPattern = new RegExp(`(?:^|[^а-яё])(${months.join("|")})(?=$|[^а-яё])`, "iu");
const plural = new Intl.PluralRules("ru");

const detail = document.querySelector("#record-detail");
const status = document.querySelector("#page-status");
const navigation = document.querySelector("#note-navigation");
const breadcrumbs = document.querySelector("#breadcrumbs");

function link(text, href, className) {
    const node = element("a", text, className);
    node.href = href;
    return node;
}

function countLabel(count, words) {
    return `${count} ${words[plural.select(count)]}`;
}

function noteCount(count) {
    return countLabel(count, { one: "эфирная записка", few: "эфирные записки", many: "эфирных записок" });
}

function materialCount(count) {
    return countLabel(count, { one: "сюжет", few: "сюжета", many: "сюжетов" });
}

function monthIndex(name) {
    const month = monthPattern.exec(name)?.[1];
    return months.findIndex((entry) => entry.toLowerCase() === month?.toLowerCase());
}

function showHeading(title, { description, actions = [], trail = [] } = {}) {
    document.title = `${title} · Проверка видео`;
    document.querySelector("#page-title").textContent = title;
    const subtitle = document.querySelector("#page-description");
    subtitle.textContent = description ?? "";
    subtitle.hidden = !description;
    document.querySelector("#page-actions").replaceChildren(...actions);
    document.querySelector("#page-heading").hidden = false;

    const items = trail.map(([label, url]) => {
        const item = element("li");
        if (url) {
            item.append(link(label, url));
        } else {
            const current = element("span", label);
            current.setAttribute("aria-current", "page");
            item.append(current);
        }
        return item;
    });
    breadcrumbs.querySelector("ol").replaceChildren(...items);
    breadcrumbs.hidden = !items.length;
}

function showDetail(content, padded = false) {
    detail.className = padded ? "card content-panel" : "";
    detail.replaceChildren(content);
    detail.hidden = false;
}

function addButton(label, openForm) {
    const button = element("button", label, "button primary");
    button.type = "button";
    button.addEventListener("click", openForm);
    return button;
}

async function showProjects() {
    showHeading("Проекты");
    const [projects, notes] = await Promise.all([get(projectsApi), get(notesApi)]);
    const create = addButton("Добавить проект", initializeRecordForm(projectsApi, (record) => projectPath(record.id)));
    showHeading("Проекты", { actions: [create] });
    if (!projects.length) {
        const empty = element("section", undefined, "card empty-view");
        empty.append(element("h2", "Пока нет проектов"), element("p", "Добавьте описание годового проекта, чтобы загружать эфирные записки."));
        showDetail(empty);
        return;
    }

    const counts = new Map();
    for (const note of notes) {
        const id = note.requirements.id;
        counts.set(id, (counts.get(id) ?? 0) + 1);
    }
    const grid = element("ul", undefined, "project-grid");
    for (const project of projects) {
        const item = element("li");
        const card = link(undefined, projectPath(project.id), "card project-card");
        const year = element("span", `${project.year} год`, "project-year");
        const footer = element("div", undefined, "project-card-footer");
        const arrow = element("span", "→", "card-arrow");
        arrow.setAttribute("aria-hidden", "true");
        footer.append(element("span", noteCount(counts.get(project.id) ?? 0)), arrow);
        card.append(year, element("h2", project.name), footer);
        item.append(card);
        grid.append(item);
    }
    showDetail(grid);
}

async function showProject(id) {
    const [project, notes] = await Promise.all([get(`${projectsApi}/${id}`), get(notesApi)]);
    const entries = notes.filter((note) => note.requirements.id === project.id)
        .sort((a, b) => monthIndex(b.name) - monthIndex(a.name) || b.id - a.id);
    const openForm = initializeRecordForm(
        notesApi, (record) => notePath(project.id, record.id, "compliance"), project,
    );
    showHeading(project.name, {
        description: `${project.year} год · ${noteCount(entries.length)}`,
        actions: [
            link("Описание проекта", `${projectPath(project.id)}/description`, "button"),
            addButton("Добавить записку", openForm),
        ],
        trail: [["Проекты", projectsPath], [project.name]],
    });

    const section = element("section", undefined, "card notes-panel");
    const heading = element("h2", "Эфирные записки");
    heading.id = "notes-title";
    section.setAttribute("aria-labelledby", heading.id);
    section.append(heading);
    if (!entries.length) {
        section.append(element("p", "Здесь появятся записки по месяцам проекта.", "notes-empty"));
    } else {
        const list = element("ul", undefined, "note-list");
        for (const note of entries) {
            const row = element("li", undefined, "note-row");
            const info = element("div", undefined, "note-row-info");
            info.append(element("h3", note.name), element("p", materialCount(note.material_count)));
            const controls = element("div", undefined, "note-row-actions");
            const compliance = link("Соответствие проекту", notePath(id, note.id, "compliance"), "button");
            const materials = link("Открыть записку", notePath(id, note.id, "materials"), "button button-tint");
            compliance.setAttribute("aria-label", `Соответствие проекту · ${note.name}`);
            materials.setAttribute("aria-label", `Открыть записку · ${note.name}`);
            controls.append(compliance, materials);
            row.append(info, controls);
            list.append(row);
        }
        section.append(list);
    }
    showDetail(section);
}

async function showDescription(id) {
    const project = await get(`${projectsApi}/${id}`);
    const { view, actions } = renderRequirements(project);
    showHeading("Описание проекта", {
        actions,
        trail: [["Проекты", projectsPath], [project.name, projectPath(id)], ["Описание проекта"]],
    });
    showDetail(view, true);
}

async function showNote(projectId, id, mode) {
    const isMaterials = mode === "materials";
    const note = await get(`/v1/${isMaterials ? "materials" : "broadcast-reviews"}/${id}`);
    const project = note.requirements;
    if (Number(projectId) !== project.id) {
        throw new Error("Эта эфирная записка не найдена в проекте.");
    }
    const render = isMaterials ? initializeMaterials() : renderReview;
    const { view, actions } = render(note);
    showHeading(note.name, {
        description: isMaterials
            ? materialCount(note.material_count)
            : `${materialCount(note.material_count)} · Проверено ${displayDate(note.created_at)}`,
        actions,
        trail: [["Проекты", projectsPath], [project.name, projectPath(projectId)], [note.name]],
    });
    navigation.replaceChildren(
        link("Материалы", notePath(projectId, id, "materials")),
        link("Соответствие проекту", notePath(projectId, id, "compliance")),
    );
    navigation.children[isMaterials ? 0 : 1].setAttribute("aria-current", "page");
    navigation.hidden = false;
    showDetail(view, true);
}

async function openWorkspace() {
    const path = location.pathname;
    if (path === projectsPath) {
        await showProjects();
        return;
    }
    const route = /^\/projects\/(\d+)(?:\/(description)|\/notes\/(\d+)\/(materials|compliance))?$/.exec(path);
    if (route) {
        const [, projectId, description, noteId, mode] = route;
        if (noteId) await showNote(projectId, noteId, mode);
        else if (description) await showDescription(projectId);
        else await showProject(projectId);
        return;
    }

    const id = Number(new URLSearchParams(location.search).get("id"));
    if (!Number.isSafeInteger(id) || id < 1) {
        location.replace(projectsPath);
    } else if (path === "/requirements") {
        location.replace(projectPath(id) + "/description");
    } else {
        const note = await get(`${notesApi}/${id}`);
        location.replace(notePath(note.requirements.id, id, path === "/materials" ? "materials" : "compliance"));
    }
}

status.textContent = "Загружаем…";
try {
    await openWorkspace();
    status.textContent = "";
} catch (error) {
    showHeading("Не удалось открыть страницу", { trail: [["Проекты", projectsPath]] });
    status.classList.add("error");
    status.textContent = error instanceof TypeError ? "Не удалось связаться с сервером." : error.message;
}
