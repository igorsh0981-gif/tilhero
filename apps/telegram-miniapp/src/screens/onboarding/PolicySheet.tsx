import type { PolicyDocument } from "@tilhero/contracts/bff";
import { useI18n } from "../../i18n";
import { Sheet } from "../../ui/overlays";

/** The text of a policy document (onboarding consent, Privacy, the guardian invitation). */
export function PolicySheet({ doc, onClose }: { doc: PolicyDocument; onClose: () => void }) {
  const { t } = useI18n();
  // plain text: the document is shown as paragraphs, never as HTML
  const paras = doc.text.split(/\n{2,}/).map((p) => p.replace(/^#+\s*/, "").trim()).filter(Boolean);
  return (
    <Sheet title={t("ob.consent.docTitle", { v: doc.version })} onClose={onClose} testId="policy-sheet">
      <div className="stack">
        {paras.map((p, i) => (
          <p key={i} className="sub ink">{p}</p>
        ))}
      </div>
    </Sheet>
  );
}
