import { Guide } from "../guides/Guide";
import { readGuide } from "../guides/read";
import text from "../guides/users.md?raw";

const guide = readGuide(text);

/** /guide: how to use LUMINA, with pictures, for everyone who investigates bugs. */
export function UserGuidePage() {
  return (
    <div className="page gd-page">
      <Guide guide={guide} />
    </div>
  );
}
