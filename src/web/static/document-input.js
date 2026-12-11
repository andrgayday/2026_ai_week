export async function responseJson(response) {
    const body = await response.json().catch(() => null);
    if (!response.ok) {
        const detail = body?.detail;
        const message = typeof detail === "string" ? detail : detail?.[0]?.msg;
        throw new Error(message || "Сервер не смог обработать запрос.");
    }
    return body;
}

async function readDocument(file, contentType, extension, maxMegabytes) {
    if (file.size > maxMegabytes * 1024 * 1024) {
        throw new Error(`Файл ${extension} превышает ${maxMegabytes} МБ.`);
    }
    const response = await fetch("/v1/assessment/document", {
        method: "POST",
        headers: { "Content-Type": contentType },
        body: file,
    });
    return responseJson(response);
}

export async function readBroadcastPdf(file) {
    return readDocument(file, "application/pdf", ".pdf", 20);
}

export async function readProjectFile(file) {
    const name = file.name.toLowerCase();
    if (name.endsWith(".docx")) {
        const document = await readDocument(
            file, "application/vnd.openxmlformats-officedocument.wordprocessingml.document", ".docx", 5,
        );
        return document.text;
    }
    if (!/\.(txt|md|markdown)$/.test(name)) {
        throw new Error("Выберите файл .txt, .md или .docx.");
    }
    if (file.size > 256 * 1024) {
        throw new Error("Текстовый файл слишком большой. Лимит текста — 24 000 символов.");
    }

    const bytes = new Uint8Array(await file.arrayBuffer());
    if (bytes[0] === 255 && bytes[1] === 254) {
        return new TextDecoder("utf-16le").decode(bytes);
    }
    if (bytes[0] === 254 && bytes[1] === 255) {
        return new TextDecoder("utf-16be").decode(bytes);
    }
    try {
        return new TextDecoder("utf-8", { fatal: true }).decode(bytes);
    } catch {
        return new TextDecoder("windows-1251").decode(bytes);
    }
}
