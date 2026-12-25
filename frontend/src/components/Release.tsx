import { api } from "../api";
import { useAsync } from "../useAsync";

let asked: ReturnType<typeof api.health> | undefined;

/** Asked once per page load, so that a menu shows it as soon as it opens. */
function health() {
  asked ??= api.health().catch((e) => {
    asked = undefined;
    throw e;
  });
  return asked;
}

/** Which release this LUMINA server runs. People name it when they report a problem. */
export function Release({ short = false }: { short?: boolean }) {
  const { data } = useAsync(health);
  if (!data?.version) return null;
  return (
    <span className="rel" title="Name this release when you report a problem">
      {short ? "Release" : "LUMINA release"} {data.version}
    </span>
  );
}
