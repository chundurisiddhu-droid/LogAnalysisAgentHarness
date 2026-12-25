// Only for the tests.
import type { Login } from "./identity";

/** Someone who signed in with an ID and a password: a LUMINA Admin, unless ``over`` says otherwise. */
export const aLogin = (over: Partial<Login> = {}): Login => ({
  token: "t",
  name: "Bench tester",
  login_id: "bench",
  shared: false,
  admin: true,
  roles: [],
  ...over,
});
