// Resumable uploads: the file goes up in chunks. After a network error the browser asks the
// server how much has arrived and continues from there, so a 2 GB log doesn't start over.

import { ApiError, api, graphApi, type GraphVersion, type Upload, type UploadPart } from "./api";

const RETRIES = 6;

function wait(ms: number) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

export interface UploadProgress {
  sent: number;
  size: number;
}

/** ``parts``: what the file consists of, when it is a split zip (splitZip.ts). */
export async function uploadFile(
  projectKey: string,
  file: File,
  onProgress: (p: UploadProgress) => void,
  isCancelled: () => boolean = () => false,
  parts?: UploadPart[],
): Promise<Upload> {
  let upload = await api.createUpload(projectKey, file.name, file.size, parts);
  const chunk = upload.chunk_size;
  let offset = 0;
  let failures = 0;
  onProgress({ sent: 0, size: file.size });
  while (offset < file.size) {
    if (isCancelled()) throw new Error("Cancelled");
    try {
      upload = await api.putChunk(upload.id, offset, file.slice(offset, offset + chunk));
      offset = upload.received;
      failures = 0;
      onProgress({ sent: offset, size: file.size });
    } catch (err) {
      const conflict = err instanceof ApiError && err.status === 409;
      const network = err instanceof TypeError;
      if (!(conflict || network) || ++failures > RETRIES) throw err;
      if (network) await wait(Math.min(30_000, 1000 * 2 ** failures));
      // Ask where to continue: some bytes may have arrived before the error.
      upload = await api.upload(upload.id);
      offset = upload.received;
    }
  }
  return api.completeUpload(upload.id);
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
  let version = start;
  let offset = version.received;
  let failures = 0;
  onProgress({ sent: offset, size: file.size });
  while (offset < file.size) {
    if (isCancelled()) throw new Error("Cancelled");
    try {
      version = await graphApi.putChunk(
        projectKey,
        version.id,
        offset,
        file.slice(offset, offset + chunk),
      );
      offset = version.received;
      failures = 0;
      onProgress({ sent: offset, size: file.size });
    } catch (err) {
      const conflict = err instanceof ApiError && err.status === 409;
      const network = err instanceof TypeError;
      if (!(conflict || network) || ++failures > RETRIES) throw err;
      if (network) await wait(Math.min(30_000, 1000 * 2 ** failures));
      version = await graphApi.version(projectKey, version.id);
      offset = version.received;
    }
  }
  return graphApi.complete(projectKey, version.id);
}
