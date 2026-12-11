import { describeVideoFrames, materialEndpoint, saveVideoCheck, transcribeVideo, verdicts } from "./material-video.js";
import { element } from "./record-ui.js";
import { analyzeVisualBlocks } from "./video-blocks.js";

function normalizeNumber(number) {
    return number.replace(/^0+(?=\d)/, "");
}

function materialsByNumber(rows) {
    const numbers = new Map();
    for (const { material } of rows) {
        const match = /^(?:№\s*)?(\d+)[.)]?$/.exec(material.number.trim());
        if (!match) continue;
        const number = normalizeNumber(match[1]);
        const ids = numbers.get(number) ?? [];
        ids.push(material.id);
        numbers.set(number, ids);
    }
    return numbers;
}

function materialFromFilename(filename, materials) {
    const name = filename.replace(/\.[^.]+$/, "");
    const explicit = [...name.matchAll(
        /(?:^|[^\p{L}\d])(?:(?:сюжет|строка|материал)[\s_.-]*[№#]?[\s_.-]*|[№#][\s_.-]*)(\d+)/giu,
    )].map((match) => normalizeNumber(match[1]));
    const withoutDates = name.replace(
        /(?<!\d)(?:\d{4}[._-]\d{1,2}[._-]\d{1,2}|\d{1,2}[._-]\d{1,2}[._-]\d{4})(?!\d)/g, " ",
    );
    const leading = /^\s*(\d+)(?=$|[\s._()[\]-])/.exec(withoutDates);
    const possibleNumbers = explicit.length ? explicit : leading ? [normalizeNumber(leading[1])]
        : [...withoutDates.matchAll(/(?<![\p{L}\d])\d+(?![\p{L}\d])/gu)]
            .map((match) => normalizeNumber(match[0]))
            .filter((number) => materials.has(number));
    const distinct = new Set(possibleNumbers);
    if (distinct.size !== 1) return "";
    const matching = materials.get(possibleNumbers[0]);
    return matching?.length === 1 ? matching[0] : "";
}

function assignmentCounts(entries) {
    const counts = new Map();
    for (const { select } of entries) {
        if (select.value) counts.set(select.value, (counts.get(select.value) ?? 0) + 1);
    }
    return counts;
}

function setEntryStatus(entry, text, error = false) {
    entry.status.textContent = text;
    entry.status.classList.toggle("error", error);
}

function errorText(error) {
    return error instanceof TypeError ? "Не удалось связаться с сервером." : error.message;
}

async function checkEntry(entry, reviewId, signal) {
    const endpoint = materialEndpoint(reviewId, entry.select.value);
    if (!entry.prepared) {
        setEntryStatus(entry, "Выделяем кадры и распознаём речь…");
        const [speech, visuals] = await Promise.allSettled([
            transcribeVideo(endpoint, entry.video, signal),
            analyzeVisualBlocks(entry.video, signal, () => {}),
        ]);
        const segments = speech.status === "fulfilled" ? speech.value : [];
        const blocks = visuals.status === "fulfilled" ? visuals.value : [];
        if (!segments.length && !blocks.length) {
            const failed = [visuals, speech].find((item) => item.status === "rejected");
            throw failed ? failed.reason : new Error("Не удалось получить кадры или расшифровку.");
        }
        entry.prepared = { segments, blocks, observations: [] };
        entry.warnings = [
            visuals.status === "rejected" && "Кадры недоступны.",
            speech.status === "rejected" && "Расшифровка недоступна.",
        ].filter(Boolean);
    }

    const { segments, blocks, observations } = entry.prepared;
    await describeVideoFrames(endpoint, blocks, observations, signal, (index, total) => {
        setEntryStatus(entry, `Описываем кадр ${index} из ${total}…`);
    });
    setEntryStatus(entry, "Сверяем с запиской и сохраняем…");
    return saveVideoCheck(endpoint, entry.video, segments, observations, signal);
}

export function initializeMaterialBatch() {
    const dialog = document.querySelector("#material-batch-dialog");
    const form = document.querySelector("#material-batch-form");
    const files = document.querySelector("#material-batch-files");
    const table = document.querySelector("#material-batch-list");
    const list = document.querySelector("#material-batch-table tbody");
    const status = document.querySelector("#material-batch-status");
    const submit = document.querySelector("#material-batch-submit");
    const close = document.querySelector("#material-batch-close");
    const stop = document.querySelector("#material-batch-stop");
    let session = null;

    function refresh() {
        const { entries, running } = session;
        const counts = assignmentCounts(entries);
        let ready = 0;
        let done = 0;
        let unresolved = 0;
        for (const entry of entries) {
            const { select, result, warnings, error } = entry;
            select.disabled = running || Boolean(result);
            if (result) {
                done++;
                setEntryStatus(entry, [verdicts[result.comparison.status], ...warnings].join(" · "));
            } else if (!select.value) {
                unresolved++;
                setEntryStatus(entry, "Выберите строку вручную.");
            } else if (counts.get(select.value) > 1) {
                unresolved++;
                setEntryStatus(entry, "К этой строке привязано несколько файлов.", true);
            } else {
                ready++;
                setEntryStatus(entry, error || "Готово к проверке", Boolean(error));
            }
        }
        files.disabled = close.disabled = running;
        stop.hidden = !running;
        stop.disabled = session.stopping;
        submit.disabled = running || !ready;
        submit.textContent = done ? "Продолжить проверку" : "Проверить видео";
        const stats = [`Проверено ${done} из ${entries.length}`];
        if (unresolved) stats.push(`Требуют привязки ${unresolved}`);
        if (entries.some((entry) => entry.error)) stats.push("Файлы с ошибками можно проверить повторно");
        status.textContent = entries.length ? stats.join(" · ") : "";
    }

    files.addEventListener("change", () => {
        const numbers = materialsByNumber(session.rows);
        session.entries = Array.from(files.files, (video) => {
            const select = element("select");
            select.setAttribute("aria-label", `Сюжет для ${video.name}`);
            select.append(new Option("Выберите строку", ""));
            for (const { material, check } of session.rows) {
                const title = material.description.slice(0, 100);
                const suffix = check ? " · уже проверено" : "";
                select.append(new Option(`№ ${material.number} · ${title}${suffix}`, material.id));
            }
            select.value = materialFromFilename(video.name, numbers);
            const entry = { video, select, status: element("td") };
            select.addEventListener("change", () => {
                entry.error = "";
                refresh();
            });
            const row = element("tr");
            const target = element("td");
            target.append(select);
            row.append(element("td", video.name), target, entry.status);
            entry.row = row;
            return entry;
        });
        list.replaceChildren(...session.entries.map((entry) => entry.row));
        table.hidden = !session.entries.length;
        refresh();
    });

    form.addEventListener("submit", async (event) => {
        event.preventDefault();
        if (submit.disabled) return;
        const current = session;
        const counts = assignmentCounts(current.entries);
        const pending = current.entries.filter(
            ({ result, select }) => !result && counts.get(select.value) === 1,
        );
        current.running = true;
        current.stopping = false;
        refresh();
        for (const [index, entry] of pending.entries()) {
            if (current.stopping) break;
            status.textContent = `Проверяем файл ${index + 1} из ${pending.length} · ${entry.video.name}`;
            entry.error = "";
            try {
                entry.result = await checkEntry(entry, current.record.id, current.controller.signal);
                entry.prepared = null;
                current.onSaved(entry.result);
                setEntryStatus(entry, [verdicts[entry.result.comparison.status], ...entry.warnings].join(" · "));
            } catch (error) {
                entry.error = errorText(error);
                setEntryStatus(entry, entry.error, true);
            }
        }
        current.running = false;
        refresh();
    });

    stop.addEventListener("click", () => {
        session.stopping = true;
        stop.disabled = true;
        status.textContent = "Останавливаем очередь после текущего видео…";
    });
    close.addEventListener("click", () => dialog.close());
    dialog.addEventListener("cancel", (event) => {
        if (session?.running) event.preventDefault();
    });
    dialog.addEventListener("close", () => {
        if (dialog.open) return;
        session?.controller.abort();
        session = null;
        form.reset();
        list.replaceChildren();
    });

    return function open(record, rows, onSaved) {
        form.reset();
        session = { record, rows, onSaved, entries: [], controller: new AbortController() };
        document.querySelector("#material-batch-title").textContent = `Загрузка видео · ${record.name}`;
        list.replaceChildren();
        table.hidden = true;
        refresh();
        dialog.showModal();
    };
}
