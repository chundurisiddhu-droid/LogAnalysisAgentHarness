import { useEffect, useState, type FormEvent } from "react";
import { contactApi, type Contact, type ContactPerson } from "../../api";
import { ContactDialog } from "../../components/Contact";
import { Icon } from "../../components/Icon";
import { useAsync } from "../../useAsync";

const NOBODY: ContactPerson = { name: "", about: "", email: "", phone: "" };
const FIELDS: { key: keyof ContactPerson; name: string; max: number }[] = [
  { key: "name", name: "Name", max: 120 },
  { key: "about", name: "Ask them about", max: 200 },
  { key: "email", name: "E-mail", max: 200 },
  { key: "phone", name: "Phone or chat", max: 80 },
];

/** /admin/contact: the names behind the button Contact, which everyone sees. */
export function AdminContact() {
  const saved = useAsync(contactApi.get);
  const [people, setPeople] = useState<ContactPerson[]>([]);
  const [text, setText] = useState("");
  const [look, setLook] = useState(false);
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(false);
  const [error, setError] = useState<string | null>(null);

  function show(c: Contact) {
    setPeople(c.people.length ? c.people : [NOBODY]);
    setText(c.text);
  }
  useEffect(() => {
    if (saved.data) show(saved.data);
  }, [saved.data]);

  function change(next: ContactPerson[]) {
    setPeople(next);
    setDone(false);
  }

  async function save(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    setDone(false);
    try {
      show(await contactApi.save({ people, text }));
      setDone(true);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <div className="adm-head">
        <div>
          <h1>Contact</h1>
          <p>What people see when they click Contact at the bottom left. Everyone who can open LUMINA can read it.</p>
        </div>
      </div>
      {saved.error && <div className="error">{saved.error}</div>}
      {saved.data && (
        <form className="adm-scroll" onSubmit={(e) => void save(e)}>
          <section className="card" aria-labelledby="ct-people">
            <h2 id="ct-people">People</h2>
            <div className="ct-rows">
              <div className="ct-row ct-row-h" aria-hidden="true">
                {FIELDS.map((f) => (
                  <span key={f.key}>{f.name}</span>
                ))}
              </div>
              {people.map((p, i) => (
                <div className="ct-row field" key={i} role="group" aria-label={`Person ${i + 1}`}>
                  {FIELDS.map((f) => (
                    <input
                      key={f.key}
                      aria-label={f.name}
                      maxLength={f.max}
                      value={p[f.key]}
                      onChange={(e) => change(people.map((x, j) => (j === i ? { ...x, [f.key]: e.target.value } : x)))}
                    />
                  ))}
                  <button
                    type="button"
                    className="lk"
                    aria-label={`Remove ${p.name || `person ${i + 1}`}`}
                    title="Remove"
                    onClick={() => change(people.filter((_, j) => j !== i))}
                  >
                    <Icon name="trash" size={17} />
                  </button>
                </div>
              ))}
            </div>
            <div>
              <button type="button" className="btn" onClick={() => change([...people, NOBODY])}>
                <Icon name="plus" size={15} />
                Add a person
              </button>
            </div>
          </section>
          <section className="card">
            <label className="field">
              Other information
              <textarea
                rows={5}
                maxLength={4000}
                value={text}
                onChange={(e) => {
                  setText(e.target.value);
                  setDone(false);
                }}
              />
              <span className="hint">For example a team mailbox, a chat channel or a wiki page. Addresses that begin with https:// become links.</span>
            </label>
          </section>
          {error && (
            <div className="error" role="alert">
              {error}
            </div>
          )}
          <div className="ct-acts">
            <button className="btn pri" disabled={busy}>
              {busy ? "Saving…" : "Save"}
            </button>
            <button type="button" className="btn" onClick={() => setLook(true)}>
              Preview
            </button>
            {done && <span role="status">Saved.</span>}
          </div>
        </form>
      )}
      {look && <ContactDialog contact={{ people: people.filter((p) => p.name.trim()), text: text.trim() }} onClose={() => setLook(false)} />}
    </>
  );
}
