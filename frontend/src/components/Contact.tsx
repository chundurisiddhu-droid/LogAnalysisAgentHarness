// Whom to ask about LUMINA (F-60): the button at the bottom of the sidebar, and what it opens. LUMINA
// Admins enter it on the page Contact (pages/admin/AdminContact.tsx).

import { useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { contactApi, type Contact } from "../api";
import { useIsAdmin } from "../identity";
import { useAsync } from "../useAsync";
import { Dialog } from "./Dialog";
import { Icon } from "./Icon";
import { Release } from "./Release";

/** The addresses of web pages in a text become links; everything else stays text. */
function withLinks(text: string): ReactNode[] {
  return text.split(/(https?:\/\/[^\s<>"]*[^\s<>".,;:!?)])/).map((part, i) =>
    i % 2 ? (
      <a key={i} href={part} target="_blank" rel="noreferrer">
        {part}
      </a>
    ) : (
      part
    ),
  );
}

function ContactInfo({ contact }: { contact: Contact }) {
  return (
    <>
      {contact.people.length > 0 && (
        <ul className="ct-people">
          {contact.people.map((p, i) => (
            <li key={i}>
              <span>
                <b>{p.name}</b>
                {p.about && <small>{p.about}</small>}
              </span>
              {(p.email || p.phone) && (
                <span className="ct-how">
                  {p.email && <a href={`mailto:${p.email}`}>{p.email}</a>}
                  {p.phone && <span>{p.phone}</span>}
                </span>
              )}
            </li>
          ))}
        </ul>
      )}
      {contact.text && <p className="ct-text">{withLinks(contact.text)}</p>}
    </>
  );
}

/** ``contact``: a preview of it, before it is saved. */
export function ContactDialog({ contact, onClose }: { contact?: Contact; onClose: () => void }) {
  const admin = useIsAdmin();
  const asked = useAsync(() => (contact ? Promise.resolve(null) : contactApi.get()), []);
  const c = contact ?? asked.data;
  return (
    <Dialog title="Contact" className="ct-dlg" onClose={onClose}>
      {asked.error && <div className="error">{asked.error}</div>}
      {c && <ContactInfo contact={c} />}
      {c && !c.people.length && !c.text && (
        <p className="muted">
          No contacts yet. {admin ? <Link to="/admin/contact">Enter them in LUMINA Admin</Link> : "A LUMINA Admin enters them in LUMINA Admin"}.
        </p>
      )}
      <div className="ct-foot">
        <Release />
        <button type="button" className="ebtn" onClick={onClose}>
          Close
        </button>
      </div>
    </Dialog>
  );
}

export function ContactButton() {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button type="button" className="ct-btn" onClick={() => setOpen(true)}>
        <Icon name="info" size={15} />
        Contact
      </button>
      {open && <ContactDialog onClose={() => setOpen(false)} />}
    </>
  );
}
