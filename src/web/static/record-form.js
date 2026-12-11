import { months } from "./criteria.js";
import { readBroadcastPdf, readProjectFile, responseJson } from "./document-input.js";

export function initializeRecordForm(endpoint, nextUrl, project = null) {
    const dialog = document.querySelector("#record-dialog");
    const form = document.querySelector("#record-form");
    const status = document.querySelector("#form-status");
    const close = document.querySelector("#close-dialog");
    const cancel = document.querySelector("#cancel-dialog");
    const save = document.querySelector("#submit-record");
    const file = document.querySelector("#source-file");
    const { name, year, month, note_title: noteTitle, text } = form.elements;
    let busy = false;

    document.querySelector("#dialog-title").textContent = project
        ? `Новая эфирная записка · ${project.year}`
        : "Новый проект";
    document.querySelector("#name-label").textContent = "Название проекта";
    document.querySelector("#project-fields").hidden = Boolean(project);
    document.querySelector("#note-fields").hidden = !project;
    document.querySelector("#file-label").textContent = project
        ? "Файл эфирной записки (.docx, .pdf, .txt, .md)"
        : "Файл с описанием проекта (.docx, .txt, .md)";
    document.querySelector("#source-label").textContent = project ? "Текст эфирной записки" : "Описание проекта";
    save.textContent = project ? "Проверить и сохранить" : "Создать проект";
    if (project) {
        file.accept += ",.pdf";
        const placeholder = new Option("Выберите месяц", "", true, true);
        placeholder.disabled = true;
        month.replaceChildren(placeholder, ...months.map((label) => new Option(label, label)));
    }

    function message(value, problem = false) {
        status.textContent = value;
        status.classList.toggle("error", problem);
    }

    function setBusy(value) {
        busy = value;
        close.disabled = cancel.disabled = file.disabled = save.disabled = value;
        name.disabled = year.disabled = value || Boolean(project);
        month.disabled = noteTitle.disabled = value || !project;
        text.readOnly = value;
    }

    close.addEventListener("click", () => dialog.close());
    cancel.addEventListener("click", () => dialog.close());
    dialog.addEventListener("cancel", (event) => {
        if (busy) event.preventDefault();
    });

    file.addEventListener("change", async () => {
        const selected = file.files[0];
        if (!selected) return;
        const isPdf = project && selected.name.toLowerCase().endsWith(".pdf");
        setBusy(true);
        message(isPdf ? "Восстанавливаем таблицу из PDF…" : "Читаем файл…");
        try {
            const result = isPdf ? await readBroadcastPdf(selected) : { text: await readProjectFile(selected) };
            const loaded = result.text.trim();
            if (!loaded || loaded.length > text.maxLength) {
                throw new Error("В файле должен быть текст длиной до 24 000 символов.");
            }
            text.value = loaded;
            if (!project) {
                if (!name.value.trim()) name.value = selected.name.replace(/\.[^.]+$/, "").slice(0, 160);
                if (!year.value) year.value = /месяц\s+(\d{4})\s+года/iu.exec(loaded)?.[1] ?? "";
            }
            if (isPdf) {
                const warnings = result.warnings ?? [];
                message(
                    ["Таблица восстановлена. Сверьте её со сканом перед сохранением.", ...warnings].join(" "),
                    Boolean(warnings.length),
                );
            } else {
                message(`Текст загружен из файла «${selected.name}».`);
            }
        } catch (error) {
            message(error.message, true);
        } finally {
            file.value = "";
            setBusy(false);
        }
    });

    form.addEventListener("submit", async (event) => {
        event.preventDefault();
        if (busy) return;
        const noteName = project
            ? [`${month.value} ${project.year}`, noteTitle.value.trim()].filter(Boolean).join(" · ")
            : "";
        const payload = {
            name: project ? noteName : name.value.trim(),
            text: text.value.trim(),
            ...(project ? { requirements_id: project.id } : { year: Number(year.value) }),
        };
        if (!payload.name || !payload.text || (project && !month.value)) {
            message(project ? "Укажите месяц и добавьте текст записки." : "Заполните название и описание проекта.", true);
            return;
        }
        setBusy(true);
        message(project ? "Проверяем хронометраж и тему сюжетов…" : "Извлекаем требования, цели и задачи…");
        try {
            const record = await responseJson(await fetch(endpoint, {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify(payload),
            }));
            dialog.close();
            location.assign(nextUrl(record));
        } catch (error) {
            message(error instanceof TypeError ? "Не удалось связаться с сервером." : error.message, true);
        } finally {
            setBusy(false);
        }
    });

    return () => {
        form.reset();
        message("");
        setBusy(false);
        dialog.showModal();
        (project ? month : name).focus();
    };
}
