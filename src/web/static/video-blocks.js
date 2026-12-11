const SAMPLE_INTERVAL = 0.5;
const MAX_SAMPLES = 720;
const MIN_BLOCK_DURATION = 1.25;
const MEDIA_TIMEOUT = 15000;
const GRID_SIZE = 8;

function waitForMedia(video, event, signal, start) {
    signal.throwIfAborted();
    return new Promise((resolve, reject) => {
        function finish(error) {
            clearTimeout(timeout);
            video.removeEventListener(event, ready);
            video.removeEventListener("error", failed);
            signal.removeEventListener("abort", aborted);
            if (error) reject(error);
            else resolve();
        }

        const ready = () => finish();
        const failed = () => finish(new Error("Браузер не смог прочитать кадры. Попробуйте MP4 с видео H.264."));
        const aborted = () => finish(signal.reason);
        const timeout = setTimeout(() => finish(new Error("Истекло время ожидания кадра.")), MEDIA_TIMEOUT);
        video.addEventListener(event, ready);
        video.addEventListener("error", failed);
        signal.addEventListener("abort", aborted);
        try {
            start();
        } catch (error) {
            finish(error);
        }
    });
}

async function readVideo(file, signal, process) {
    const video = document.createElement("video");
    video.muted = true;
    video.playsInline = true;
    video.preload = "auto";
    const url = URL.createObjectURL(file);
    try {
        await waitForMedia(video, "loadeddata", signal, () => { video.src = url; });
        if (!video.videoWidth || !Number.isFinite(video.duration) || video.duration <= 0) {
            throw new Error("В файле нет видеодорожки с доступной длительностью.");
        }
        return await process(video);
    } finally {
        video.removeAttribute("src");
        video.load();
        URL.revokeObjectURL(url);
    }
}

async function seek(video, time, signal) {
    signal.throwIfAborted();
    if (video.currentTime === time && !video.seeking && video.readyState >= 2) return;
    await waitForMedia(video, "seeked", signal, () => { video.currentTime = time; });
}

function scaledCanvas(video, maxSide) {
    const canvas = document.createElement("canvas");
    const scale = Math.min(1, maxSide / Math.max(video.videoWidth, video.videoHeight));
    canvas.width = Math.max(1, Math.round(video.videoWidth * scale));
    canvas.height = Math.max(1, Math.round(video.videoHeight * scale));
    return canvas;
}

function sampleFrame(video, canvas, context, time) {
    const { width, height } = canvas;
    context.drawImage(video, 0, 0, width, height);
    const { data } = context.getImageData(0, 0, width, height);
    const luminance = new Float32Array(width * height);
    const cells = new Float32Array(GRID_SIZE * GRID_SIZE * 3);
    const counts = new Uint16Array(GRID_SIZE * GRID_SIZE);
    const histogram = new Float32Array(64);
    let sharpness = 0;
    let brightness = 0;

    for (let y = 0; y < height; y++) {
        for (let x = 0; x < width; x++) {
            const pixel = y * width + x;
            const red = data[pixel * 4];
            const green = data[pixel * 4 + 1];
            const blue = data[pixel * 4 + 2];
            const gray = 0.2126 * red + 0.7152 * green + 0.0722 * blue;
            const cell = Math.floor(y * GRID_SIZE / height) * GRID_SIZE + Math.floor(x * GRID_SIZE / width);
            cells[cell * 3] += red;
            cells[cell * 3 + 1] += green;
            cells[cell * 3 + 2] += blue;
            counts[cell]++;
            histogram[(red >> 6) * 16 + (green >> 6) * 4 + (blue >> 6)]++;
            luminance[pixel] = gray;
            brightness += gray;
            if (x > 0) sharpness += Math.abs(gray - luminance[pixel - 1]);
            if (y > 0) sharpness += Math.abs(gray - luminance[pixel - width]);
        }
    }

    for (let index = 0; index < cells.length; index++) {
        cells[index] /= 255 * (counts[Math.floor(index / 3)] || 1);
    }
    for (let index = 0; index < histogram.length; index++) histogram[index] /= luminance.length;
    const meanBrightness = brightness / luminance.length;
    const usable = meanBrightness > 12 && meanBrightness < 246;
    return { time, cells, histogram, quality: usable ? Math.min(sharpness / luminance.length / 45, 1) : -1 };
}

function distance(first, second) {
    let layout = 0;
    let colors = 0;
    for (let index = 0; index < first.cells.length; index++) {
        layout += Math.abs(first.cells[index] - second.cells[index]);
    }
    for (let index = 0; index < first.histogram.length; index++) {
        colors += Math.abs(first.histogram[index] - second.histogram[index]);
    }
    return 0.75 * layout / first.cells.length + 0.25 * colors / 2;
}

function representative(samples, start, end) {
    const span = end - start;
    const margin = span >= 5 ? Math.max(1, Math.floor(span * 0.1)) : 0;
    const count = Math.min(12, span - 2 * margin);
    const candidates = Array.from({ length: count }, (_, index) => (
        samples[start + margin + Math.floor((index + 0.5) * (span - 2 * margin) / count)]
    ));
    const center = (samples[start].time + samples[end - 1].time) / 2;
    let best = candidates[0];
    let bestScore = Infinity;
    for (const candidate of candidates) {
        const meanDistance = candidates.reduce((sum, other) => sum + distance(candidate, other), 0) / count;
        const score = meanDistance - 0.12 * candidate.quality
            + 0.03 * Math.abs(candidate.time - center) / (samples[end - 1].time - samples[start].time || 1);
        if (score < bestScore) {
            bestScore = score;
            best = candidate;
        }
    }
    return best.time;
}

function groupFrames(samples, interval, duration) {
    const starts = [0];
    const minimum = Math.max(1, Math.ceil(MIN_BLOCK_DURATION / interval));
    const changes = samples.slice(1).map((sample, index) => distance(samples[index], sample));

    for (let index = minimum; index <= samples.length - minimum; index++) {
        if (index - starts.at(-1) < minimum) continue;
        const change = changes[index - 1];
        const nearby = changes.slice(Math.max(0, index - 3), index - 1).concat(changes.slice(index, index + 2));
        const baseline = nearby.reduce((sum, value) => sum + value, 0) / (nearby.length || 1);
        const before = samples[Math.max(0, index - 2)];
        const after = samples[Math.min(samples.length - 1, index + 1)];
        // A brief flash can look like two cuts while the surrounding frames remain similar.
        if (change >= Math.max(0.13, 1.65 * baseline) && distance(before, after) >= 0.11) {
            starts.push(index);
        }
    }

    return starts.map((start, index) => {
        const end = starts[index + 1] ?? samples.length;
        return {
            start: start * interval,
            end: end === samples.length ? duration : end * interval,
            time: representative(samples, start, end),
        };
    });
}

export function analyzeVisualBlocks(file, signal, onProgress) {
    return readVideo(file, signal, async (video) => {
        const { duration } = video;
        const count = Math.min(MAX_SAMPLES, Math.ceil(duration / SAMPLE_INTERVAL));
        const interval = duration / count;
        const small = scaledCanvas(video, 96);
        const context = small.getContext("2d", { willReadFrequently: true });
        const samples = [];
        for (let index = 0; index < count; index++) {
            const time = (index + 0.5) * interval;
            await seek(video, time, signal);
            samples.push(sampleFrame(video, small, context, time));
            onProgress((index + 1) / count * 0.9);
        }

        const blocks = groupFrames(samples, interval, duration);
        const thumbnail = scaledCanvas(video, 640);
        const preview = thumbnail.getContext("2d");
        for (const [index, block] of blocks.entries()) {
            await seek(video, block.time, signal);
            preview.drawImage(video, 0, 0, thumbnail.width, thumbnail.height);
            block.preview = thumbnail.toDataURL("image/jpeg", 0.8);
            onProgress(0.9 + (index + 1) / blocks.length * 0.1);
        }
        return blocks;
    });
}

export function captureVideoFrame(file, time, signal) {
    return readVideo(file, signal, async (video) => {
        await seek(video, time, signal);
        const canvas = scaledCanvas(video, Infinity);
        canvas.getContext("2d").drawImage(video, 0, 0);
        return new Promise((resolve, reject) => canvas.toBlob((blob) => {
            if (blob) resolve(blob);
            else reject(new Error("Не удалось сохранить кадр."));
        }, "image/png"));
    });
}
