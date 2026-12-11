import { formatTimestamp } from "./record-ui.js";

export function createVideoPreview(container) {
    const template = document.querySelector("#video-preview-template");
    container.append(template.content.cloneNode(true));
    const video = container.querySelector("video");
    const slider = container.querySelector('input[type="range"]');
    const toggle = container.querySelector("button");
    const clock = container.querySelector(".video-preview-time");
    const caption = container.querySelector(".video-preview-caption");
    const status = container.querySelector('[role="status"]');
    let source = null;
    let segments = [];

    function showPosition(seconds, duration) {
        const position = formatTimestamp(seconds, false);
        const end = formatTimestamp(duration, false);
        clock.textContent = `${position} / ${end}`;
        slider.setAttribute("aria-valuetext", `${position} из ${end}`);
        const fragment = segments.find(({ start, end }) => start <= seconds && seconds < end);
        const text = fragment?.text ?? "";
        if (caption.textContent !== text) caption.textContent = text;
    }

    function showPlaybackState() {
        toggle.textContent = video.paused || video.ended ? "Воспроизвести" : "Пауза";
    }

    function syncTimeline() {
        slider.value = String(video.currentTime);
        showPosition(video.currentTime, video.duration);
    }

    function updateDuration() {
        if (!source || !Number.isFinite(video.duration) || video.duration <= 0) return;
        slider.max = String(video.duration);
        slider.disabled = toggle.disabled = false;
        status.textContent = "";
        syncTimeline();
    }

    video.addEventListener("loadedmetadata", updateDuration);
    video.addEventListener("durationchange", updateDuration);
    video.addEventListener("timeupdate", () => {
        if (!slider.disabled && !video.paused && !video.seeking) syncTimeline();
    });
    video.addEventListener("ended", () => {
        showPlaybackState();
        if (!slider.disabled) syncTimeline();
    });
    video.addEventListener("play", showPlaybackState);
    video.addEventListener("pause", showPlaybackState);
    video.addEventListener("error", () => {
        if (!source) return;
        slider.disabled = toggle.disabled = true;
        caption.textContent = "";
        status.textContent = "Браузер не может показать это видео. Для предпросмотра подойдёт MP4 с видео H.264.";
    });

    function seekTo(position) {
        if (slider.disabled) return;
        video.pause();
        video.currentTime = position;
        slider.value = String(position);
        showPosition(position, video.duration);
    }

    slider.addEventListener("pointerdown", () => video.pause());
    slider.addEventListener("input", () => seekTo(slider.valueAsNumber));
    toggle.addEventListener("click", async () => {
        if (!video.paused && !video.ended) {
            video.pause();
            return;
        }
        const playing = source;
        try {
            await video.play();
        } catch (error) {
            if (source === playing && error.name !== "AbortError" && !video.error) {
                status.textContent = "Не удалось запустить воспроизведение.";
            }
        }
    });

    function clear() {
        container.hidden = true;
        if (!source) return;
        const previous = source;
        source = null;
        segments = [];
        caption.hidden = true;
        caption.textContent = "";
        video.pause();
        video.removeAttribute("src");
        video.load();
        URL.revokeObjectURL(previous);
    }

    function setSpeech(speech) {
        segments = speech;
        caption.hidden = !segments.length;
        showPosition(video.currentTime, Number.isFinite(video.duration) ? video.duration : 0);
    }

    function show(file) {
        clear();
        source = URL.createObjectURL(file);
        slider.disabled = toggle.disabled = true;
        slider.max = slider.value = "0";
        showPosition(0, 0);
        showPlaybackState();
        status.textContent = "Открываем предпросмотр…";
        container.hidden = false;
        video.src = source;
    }

    return { show, clear, setSpeech, seekTo, pause: () => video.pause() };
}
