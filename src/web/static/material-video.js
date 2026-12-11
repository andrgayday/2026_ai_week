import { responseJson } from "./document-input.js";

export const verdicts = {
    match: "Соответствует описанию",
    mismatch: "Не соответствует описанию",
    insufficient: "Недостаточно данных",
};

export function materialEndpoint(reviewId, materialId) {
    return `/v1/materials/${reviewId}/${encodeURIComponent(materialId)}`;
}

export function speechFragments(segments) {
    return segments.map(({ start, end, text }) => ({ start, end, text }));
}

export async function transcribeVideo(endpoint, video, signal) {
    const result = await responseJson(await fetch(`${endpoint}/transcription`, {
        method: "POST",
        headers: { "Content-Type": video.type.startsWith("video/") ? video.type : "application/octet-stream" },
        body: video,
        signal,
    }));
    return result.segments;
}

export async function describeVideoFrames(
    endpoint, blocks, observations, signal, onProgress, onFrame = () => {},
) {
    for (let index = observations.length; index < blocks.length; index++) {
        const block = blocks[index];
        onProgress(index + 1, blocks.length);
        const jpeg = await (await fetch(block.preview, { signal })).blob();
        const { text } = await responseJson(await fetch(`${endpoint}/frame-description`, {
            method: "POST",
            headers: { "Content-Type": "image/jpeg" },
            body: jpeg,
            signal,
        }));
        signal.throwIfAborted();
        observations.push({ time: block.time, text });
        onFrame(block, text);
    }
}

export async function saveVideoCheck(endpoint, video, segments, frames, signal) {
    return responseJson(await fetch(`${endpoint}/video-check`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ segments: speechFragments(segments), frames, video_name: video.name }),
        signal,
    }));
}
