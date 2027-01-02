// Resumable uploads: the file goes up in chunks. After a network error the browser asks the
// server how much has arrived and continues from there, so a 2 GB log doesn't start over.

import { ApiError, api, graphApi, type GraphVersion, type Upload, type UploadPart } from "./api";

const RETRIES = 6;

function wait(ms: number) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

/** The line broke, or a proxy in between had no answer from LUMINA, for example while it restarts. */
const passes = (err: unknown) =>
  err instanceof TypeError || (err instanceof ApiError && [502, 503, 504].includes(err.status));

const pause = (failures: number) => wait(Math.min(30_000, 1000 * 2 ** failures));

/** Ask until there is an answer: the line can stay away longer than one pause. */
async function patiently<T>(ask: () => Promise<T>): Promise<T> {
  for (let failures = 1; ; failures++) {
    try {
      return await ask();
    } catch (err) {
      if (!passes(err) || failures > RETRIES) throw err;
      await pause(failures);
    }
  }
}

export interface UploadProgress {
  sent: number;
  size: number;
}

/** Send the rest of ``file``, chunk after chunk, and say how far it is. */
async function sendRest<T extends { received: number }>(
  file: File,
  chunk: number,
  from: number,
  put: (offset: number, data: Blob) => Promise<T>,
  ask: () => Promise<T>,
  onProgress: (p: UploadProgress) => void,
  isCancelled: () => boolean,
) {
  let offset = from;
  let failures = 0;
  onProgress({ sent: offset, size: file.size });
  while (offset < file.size) {
    if (isCancelled()) throw new Error("Cancelled");
    try {
      offset = (await put(offset, file.slice(offset, offset + chunk))).received;
      failures = 0;
    } catch (err) {
      const conflict = err instanceof ApiError && err.status === 409;
      if (!(conflict || passes(err)) || ++failures > RETRIES) throw err;
      if (!conflict) await pause(failures);
      // Ask where to continue: some bytes may have arrived before the error.
      offset = (await patiently(ask)).received;
    }
    onProgress({ sent: offset, size: file.size });
  }
  if (isCancelled()) throw new Error("Cancelled");
}

/** ``parts``: what the file consists of, when it is a split zip (splitZip.ts). One that is cancelled
 * is taken away from the server too. */
export async function uploadFile(
  projectKey: string,
  file: File,
  onProgress: (p: UploadProgress) => void,
  isCancelled: () => boolean = () => false,
  parts?: UploadPart[],
): Promise<Upload> {
  const { id, chunk_size } = await api.createUpload(projectKey, file.name, file.size, parts);
  try {
    await sendRest(file, chunk_size, 0, (at, data) => api.putChunk(id, at, data), () => api.upload(id), onProgress, isCancelled);
    return await patiently(() => api.completeUpload(id));
  } catch (err) {
    if (isCancelled()) api.removeUpload(id).catch(() => undefined);
    throw err;
  }
}

/** Send a code graph (zip or graph.json) for a version that was just created, or continue
 * one that stopped part way: it carries on from what the server already has. */
export async function uploadGraph(
  projectKey: string,
  start: GraphVersion,
  file: File,
  chunk: number,
  onProgress: (p: UploadProgress) => void,
  isCancelled: () => boolean = () => false,
): Promise<GraphVersion> {
  const { id } = start;
  await sendRest(
    file,
    chunk,
    start.received,
    (at, data) => graphApi.putChunk(projectKey, id, at, data),
    () => graphApi.version(projectKey, id),
    onProgress,
    isCancelled,
  );
  return patiently(() => graphApi.complete(projectKey, id));
}
