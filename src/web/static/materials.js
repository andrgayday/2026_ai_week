import { responseJson } from "./document-input.js";
import { initializeMaterialBatch } from "./material-batch.js";
import {
    describeVideoFrames, materialEndpoint, saveVideoCheck, speechFragments, transcribeVideo, verdicts,
} from "./material-video.js";
import { displayDate, element, formatTimestamp, scrollTable, tableHeading } from "./record-ui.js";
import { analyzeVisualBlocks, captureVideoFrame } from "./video-blocks.js";
import { createVideoPreview } from "./video-preview.js";

function showStatus(node, text, error = false) {
    node.textContent = text;
    node.classList.toggle("error", error);
}

function speechRows(items) {
    return items.map(({ start, end, text }) => {
        const row = element("li");
        const range = element("span", `${formatTimestamp(start)} – ${formatTimestamp(end)}`, "speech-time");
        row.append(range, element("span", text));
        return row;
    });
}

export function initializeMaterials() {
    const query = (selector) => document.querySelector(selector);
    const dialog = query("#material-dialog");
    const form = query("#material-form");
    const description = query("#material-choice-description");
    const file = query("#material-file");
    const submit = query("#process-material");
    const close = query("#close-material-dialog");
    const resultPanel = query("#material-result");
    const resultTitle = query("#material-result-title");
    const resultSource = query("#material-result-source");
    const blockSection = query("#visual-blocks");
    const transcriptSection = query("#material-transcript");
    const mode = query("#transcript-mode");
    const transcript = query("#transcript-list");
    const transcriptOptions = query("#transcript-options");
    const transcriptStatus = query("#transcript-status");
    const compare = query("#compare-material");
    const reset = query("#reset-material-check");
    const verdict = query("#material-comparison");
    const compareStatus = query("#material-comparison-status");
    const resultContainer = query("#result-video-preview");
    const blockList = query("#visual-blocks-list");
    const blockStatus = query("#visual-blocks-status");
    const blockProgress = query("#visual-blocks-progress");
    const frameStatus = query("#visual-frame-status");
    const videoDescription = query("#video-description");
    const describe = query("#describe-video");
    const descriptionSource = query("#video-description-source");
    const descriptionStatus = query("#video-description-status");
    const descriptionText = query("#video-description-text");
    const dialogPreview = createVideoPreview(query("#dialog-video-preview"));
    const resultPreview = createVideoPreview(resultContainer);
    const openBatch = initializeMaterialBatch();
    let selection = null;
    let job = null;
    let resetting = false;

    function clearVideo() {
        job?.controller.abort();
        job = null;
        resultPreview.clear();
        dialogPreview.clear();
    }

    function showSaved(check, withVideo) {
        resultPanel.hidden = false;
        resultSource.textContent = `${check.video_name} · Сохранено ${displayDate(check.checked_at)}`;
        reset.hidden = false;
        showComparison(check.comparison, withVideo);
    }

    function openDialog(context) {
        clearVideo();
        selection = context;
        const { record, row } = context;
        form.reset();
        form.hidden = false;
        submit.disabled = true;
        close.disabled = false;
        description.textContent = row.material.description || "Описание в записке отсутствует.";
        query("#material-dialog-title").textContent = `Сюжет № ${row.material.number} · ${record.name}`;
        compare.hidden = reset.hidden = true;
        reset.disabled = false;
        blockSection.hidden = transcriptSection.hidden = videoDescription.hidden = true;
        verdict.hidden = resultPanel.hidden = true;
        showStatus(compareStatus, "");
        dialog.showModal();
        if (row.check) showSaved(row.check, false);
    }

    file.addEventListener("change", () => {
        const selected = file.files[0];
        if (selected) {
            dialogPreview.show(selected);
        } else {
            dialogPreview.clear();
        }
        submit.disabled = !selected;
    });
    close.addEventListener("click", () => dialog.close());
    dialog.addEventListener("close", () => {
        if (dialog.open) return;
        clearVideo();
        selection = null;
        form.reset();
    });
    dialog.addEventListener("cancel", (event) => {
        if (job?.saving || resetting) event.preventDefault();
    });

    function showTranscript() {
        const segments = job.segments;
        const byWord = mode.value === "words";
        const rows = byWord
            ? segments.flatMap((segment) => segment.words.length ? segment.words : [segment])
            : segments;
        transcript.replaceChildren(...speechRows(rows));
        transcriptOptions.hidden = !segments.some((segment) => segment.words.length);
    }

    mode.addEventListener("change", showTranscript);

    function renderBlock(current, block, index) {
        const { start, end, time, preview } = block;
        const row = element("li");
        const open = element("button", undefined, "visual-block-open");
        open.type = "button";
        const image = element("img");
        image.src = preview;
        image.alt = "";
        image.loading = "lazy";
        const range = `${formatTimestamp(start)} – ${formatTimestamp(end)}`;
        const frameTime = formatTimestamp(time);
        open.append(image, element("strong", range), element("small", `Кадр ${frameTime}`));
        open.setAttribute("aria-label", `Перейти к кадру ${frameTime}, блок ${range}`);
        open.addEventListener("click", () => resultPreview.seekTo(time));

        const download = element("button", "Скачать кадр", "button visual-block-download");
        download.type = "button";
        download.setAttribute("aria-label", `Скачать кадр ${frameTime}`);
        download.addEventListener("click", async () => {
            download.disabled = true;
            showStatus(frameStatus, "");
            try {
                const blob = await captureVideoFrame(current.video, time, current.controller.signal);
                if (job !== current) return;
                const url = URL.createObjectURL(blob);
                const link = element("a");
                link.href = url;
                link.download = `block-${index + 1}-${frameTime.replaceAll(":", "-")}.png`;
                link.click();
                setTimeout(() => URL.revokeObjectURL(url), 1000);
            } catch (error) {
                if (job === current) showStatus(frameStatus, error.message, true);
            } finally {
                download.disabled = false;
            }
        });
        const caption = element("p", undefined, "visual-block-caption");
        caption.hidden = true;
        block.caption = caption;
        row.append(open, caption, download);
        return row;
    }

    async function findBlocks(current) {
        blockProgress.value = 0;
        blockProgress.hidden = false;
        showStatus(blockStatus, "Ищем визуальные переходы…");
        try {
            const blocks = await analyzeVisualBlocks(current.video, current.controller.signal, (progress) => {
                const percent = Math.floor(progress * 100);
                if (job === current && blockProgress.value !== percent) blockProgress.value = percent;
            });
            if (job !== current) return;
            current.blocks = blocks;
            blockList.replaceChildren(...blocks.map((block, index) => renderBlock(current, block, index)));
            blockList.hidden = false;
            videoDescription.hidden = !blocks.length;
            showStatus(blockStatus, "");
        } catch (error) {
            if (job === current) showStatus(blockStatus, error.message, true);
        } finally {
            if (job === current) blockProgress.hidden = true;
        }
    }

    async function transcribe(current) {
        const { video } = current;
        showStatus(transcriptStatus, "Загружаем видео и распознаём речь. Это может занять несколько минут…");
        try {
            const segments = await transcribeVideo(current.endpoint, video, current.controller.signal);
            if (job !== current) return;
            current.segments = segments;
            showTranscript();
            resultPreview.setSpeech(current.segments);
            showStatus(transcriptStatus, current.segments.length ? "" : "Речь не распознана.");
        } catch (error) {
            if (job === current) {
                showStatus(transcriptStatus, error instanceof TypeError ? "Не удалось связаться с сервером." : error.message, true);
            }
        }
    }

    function updateActions(current) {
        if (job !== current) return;
        const working = resetting || current?.comparing || current?.describing || false;
        compare.disabled = working || !current?.ready || (!current.blocks.length && !current.segments.length);
        describe.disabled = working;
        reset.disabled = working;
    }

    async function describeFrames(current, progress) {
        const { blocks, observations, endpoint, controller: { signal } } = current;
        await describeVideoFrames(
            endpoint, blocks, observations, signal,
            (index, total) => showStatus(progress, `Описываем кадр ${index} из ${total}…`),
            (block, text) => {
                block.caption.textContent = text;
                block.caption.hidden = false;
            },
        );
    }

    describe.addEventListener("click", async () => {
        const current = job;
        const { observations, endpoint, controller: { signal } } = current;
        current.describing = true;
        updateActions(current);
        try {
            await describeFrames(current, descriptionStatus);
            if (job !== current) return;
            if (!current.transcriptionReady) showStatus(descriptionStatus, "Ждём окончания расшифровки…");
            await current.transcription;
            if (job !== current) return;
            showStatus(descriptionStatus, "Составляем общее описание видео…");
            const segments = speechFragments(current.segments);
            const { text } = await responseJson(await fetch(`${endpoint}/video-description`, {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ frames: observations, segments }),
                signal,
            }));
            if (job !== current) return;
            descriptionText.textContent = text;
            descriptionText.hidden = false;
            describe.hidden = descriptionSource.hidden = true;
            showStatus(descriptionStatus, segments.length ? "" : "Описание составлено по кадрам.");
        } catch (error) {
            if (job === current) {
                showStatus(descriptionStatus, error instanceof TypeError ? "Не удалось связаться с сервером." : error.message, true);
                describe.textContent = "Повторить";
            }
        } finally {
            current.describing = false;
            updateActions(current);
        }
    });

    form.addEventListener("submit", (event) => {
        event.preventDefault();
        const video = file.files[0];
        if (submit.disabled || !selection || !video) return;

        const { record, row } = selection;
        const current = {
            endpoint: materialEndpoint(record.id, row.material.id),
            controller: new AbortController(),
            segments: [],
            blocks: [],
            observations: [],
            video,
        };
        job = current;
        form.hidden = true;
        dialogPreview.clear();
        resultSource.textContent = video.name;
        verdict.hidden = reset.hidden = true;
        compare.hidden = false;
        compare.disabled = true;
        showStatus(compareStatus, "");
        mode.value = "segments";
        showTranscript();
        resultPreview.show(video);
        blockList.replaceChildren();
        blockList.hidden = true;
        showStatus(frameStatus, "");
        videoDescription.hidden = descriptionText.hidden = true;
        describe.hidden = describe.disabled = descriptionSource.hidden = false;
        describe.textContent = "Получить описание";
        descriptionText.textContent = "";
        showStatus(descriptionStatus, "");
        blockSection.hidden = transcriptSection.hidden = false;
        resultPanel.hidden = false;
        resultTitle.focus();
        const blocksReady = findBlocks(current);
        current.transcription = transcribe(current).finally(() => { current.transcriptionReady = true; });
        Promise.all([blocksReady, current.transcription]).then(() => {
            current.ready = true;
            updateActions(current);
        });
    });

    function showSourceCheck(title, check, items, timestamp, withVideo) {
        const section = element("section", undefined, "comparison-source");
        const heading = element("div", undefined, "transcript-heading");
        heading.append(
            element("h3", title),
            element("span", verdicts[check.status], `review-status ${check.status}`),
        );
        section.append(heading, element("p", check.reason));
        verdict.append(section);
        if (!items.length) return;
        const list = element("ol", undefined, "speech-list");
        for (const item of items) {
            const { time, label } = timestamp(item);
            const row = element("li");
            const marker = element(withVideo ? "button" : "span", label, "speech-time");
            if (withVideo) {
                marker.classList.add("evidence-time");
                marker.type = "button";
                marker.setAttribute("aria-label", `Перейти к моменту ${formatTimestamp(time)}`);
                marker.addEventListener("click", () => {
                    resultPreview.seekTo(time);
                    resultContainer.scrollIntoView({ block: "nearest" });
                });
            }
            row.append(marker, element("span", item.text));
            list.append(row);
        }
        section.append(list);
    }

    function showComparison(result, withVideo) {
        verdict.replaceChildren(
            element("strong", verdicts[result.status], `review-status ${result.status}`),
            element("p", result.reason),
        );
        if (result.suggestion) {
            const suggestion = result.suggestion;
            const { focusRow } = selection;
            const hint = element("aside", undefined, "material-suggestion");
            const target = element("button", `Показать сюжет № ${suggestion.number}`, "button");
            target.type = "button";
            target.addEventListener("click", () => {
                dialog.addEventListener("close", () => focusRow(suggestion.material_id), { once: true });
                dialog.close();
            });
            hint.append(
                element("strong", `Возможно, видео относится к сюжету № ${suggestion.number}`),
                element("p", suggestion.reason),
                target,
            );
            verdict.append(hint);
        }
        if (result.visual_check) {
            showSourceCheck("Видеоряд", result.visual_check, result.visual_evidence, ({ time }) => ({
                time,
                label: formatTimestamp(time),
            }), withVideo);
        }
        if (result.speech_check) {
            showSourceCheck("Речь", result.speech_check, result.evidence, ({ start, end }) => ({
                time: start,
                label: `${formatTimestamp(start)} – ${formatTimestamp(end)}`,
            }), withVideo);
        }
        verdict.hidden = false;
    }

    compare.addEventListener("click", async () => {
        const current = job;
        current.comparing = true;
        updateActions(current);
        verdict.hidden = true;
        try {
            await describeFrames(current, compareStatus);
            if (job !== current) return;
            current.saving = true;
            close.disabled = true;
            showStatus(compareStatus, "Сверяем материал с эфирной запиской и сохраняем результат…");
            const check = await saveVideoCheck(
                current.endpoint, current.video, current.segments, current.observations, current.controller.signal,
            );
            if (job !== current) return;
            selection.applyCheck(check);
            showSaved(check, !resultContainer.hidden);
            showStatus(compareStatus, "");
        } catch (error) {
            if (job === current) {
                showStatus(compareStatus, error instanceof TypeError ? "Не удалось связаться с сервером." : error.message, true);
            }
        } finally {
            current.comparing = false;
            current.saving = false;
            if (job === current) close.disabled = false;
            updateActions(current);
        }
    });

    reset.addEventListener("click", async () => {
        const current = selection;
        const check = current?.row.check;
        if (!check || reset.disabled) return;
        const { record, row } = current;
        if (!window.confirm(`Удалить сохранённый результат проверки сюжета № ${row.material.number}?`)) return;

        resetting = true;
        close.disabled = file.disabled = submit.disabled = true;
        updateActions(job);
        showStatus(compareStatus, "Сбрасываем результат…");
        try {
            const endpoint = materialEndpoint(record.id, row.material.id);
            const params = new URLSearchParams({ checked_at: check.checked_at });
            await responseJson(await fetch(`${endpoint}/video-check?${params}`, { method: "DELETE" }));
            current.applyCheck(null);
            verdict.replaceChildren();
            verdict.hidden = reset.hidden = true;
            resultSource.textContent = job?.video.name ?? "";
            showStatus(compareStatus, "Результат проверки сброшен.");
            resultTitle.focus();
        } catch (error) {
            showStatus(compareStatus, error instanceof TypeError ? "Не удалось связаться с сервером." : error.message, true);
        } finally {
            resetting = false;
            close.disabled = file.disabled = false;
            submit.disabled = !file.files.length;
            updateActions(job);
        }
    });

    return function renderMaterialReview(record) {
        const view = document.createDocumentFragment();
        const materialRows = new Map();
        const batch = element("button", "Загрузить несколько видео", "button primary");
        batch.type = "button";
        const download = element("a", "Скачать Excel", "button");
        download.href = `/v1/materials/${record.id}/export.xlsx`;

        function focusRow(id) {
            const target = materialRows.get(id)?.tr;
            if (!target?.isConnected) return;
            target.focus({ preventScroll: true });
            target.scrollIntoView({ block: "nearest", inline: "nearest" });
        }

        function refreshSuggestions() {
            const targets = new Set();
            for (const { row } of materialRows.values()) {
                const suggestion = row.check?.comparison.suggestion;
                if (suggestion) targets.add(suggestion.material_id);
            }
            for (const [id, { tr, marker }] of materialRows) {
                const suggested = targets.has(id);
                tr.classList.toggle("suggested-row", suggested);
                marker.hidden = !suggested;
            }
        }

        function applyCheck(materialId, check) {
            const { row, refreshCheck } = materialRows.get(materialId);
            row.check = check;
            refreshCheck();
            refreshSuggestions();
        }

        for (const { headers, rows } of record.tables) {
            const table = element("table", undefined, "material-review-table");
            const body = element("tbody");
            for (const row of rows) {
                const tr = element("tr");
                if (row.span > 1) {
                    const summary = element("td", row.cells[0]);
                    summary.colSpan = row.span;
                    tr.append(summary);
                } else {
                    tr.append(...row.cells.map((value) => element("td", value)));
                }
                const actions = element("td");
                if (row.material) {
                    tr.tabIndex = -1;
                    const upload = element("button", "Загрузить видео", "button");
                    const saved = element("button");
                    const suggested = element("button", undefined, "material-suggestion-link");
                    const marker = element("p", "Возможное совпадение", "material-suggestion-marker");
                    upload.type = saved.type = suggested.type = "button";
                    upload.setAttribute("aria-label", `Загрузить видео для сюжета № ${row.material.number}`);
                    function refreshCheck() {
                        const result = row.check?.comparison;
                        const status = result?.status;
                        saved.hidden = !status;
                        suggested.hidden = !result?.suggestion;
                        if (result?.suggestion) {
                            suggested.textContent = `Похоже на сюжет № ${result.suggestion.number}`;
                        }
                        if (!status) return;
                        saved.className = `review-status material-row-result ${status}`;
                        saved.textContent = verdicts[status];
                        saved.setAttribute("aria-label", `Открыть результат сюжета № ${row.material.number}. ${verdicts[status]}`);
                    }
                    refreshCheck();
                    materialRows.set(row.material.id, { row, tr, marker, refreshCheck });
                    const context = {
                        record, row, focusRow,
                        applyCheck: (check) => applyCheck(row.material.id, check),
                    };
                    upload.addEventListener("click", () => openDialog(context));
                    saved.addEventListener("click", () => openDialog(context));
                    suggested.addEventListener("click", () => {
                        const suggestion = row.check?.comparison.suggestion;
                        if (suggestion) focusRow(suggestion.material_id);
                    });
                    actions.append(upload, saved, suggested, marker);
                }
                tr.append(actions);
                body.append(tr);
            }
            table.append(tableHeading([...headers, "Проверка видео"]), body);
            view.append(scrollTable(table, "Таблица эфирной записки"));
        }
        refreshSuggestions();
        batch.disabled = !materialRows.size;
        batch.addEventListener("click", () => {
            openBatch(
                record, Array.from(materialRows.values(), ({ row }) => row),
                (check) => applyCheck(check.material_id, check),
            );
        });
        return { view, actions: [batch, download] };
    };
}
