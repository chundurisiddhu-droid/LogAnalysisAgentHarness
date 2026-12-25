import { useCallback, useEffect, useState } from "react";
import { setupApi, type SetupPage, type SetupScope } from "../../api";
import { setLogin, useLogin } from "../../identity";

/** The skills and instructions of a project, or those for all projects, and whether whoever asks may
 * see them. */
export function useSetupPage(scope: SetupScope) {
  const login = useLogin();
  const [page, setPage] = useState<SetupPage | null>(null);
  const [error, setError] = useState<string | null>(null);
  const load = useCallback(() => {
    setupApi.page(scope).then(
      (p) => {
        // A sign-in the server no longer knows (it ended, or the password changed): forget it.
        if (!p.access && !p.signed_in_as) setLogin(null);
        setPage(p);
        setError(null);
      },
      (e: Error) => setError(e.message),
    );
  }, [scope]);
  useEffect(() => {
    load();
  }, [load, login]);
  return { page, setPage, error, load };
}
