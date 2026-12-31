import { useState } from "react";
import { api, type MemoryRow } from "../api";
import { toProblem, useText } from "../strings";
import { Problem, type ProblemInfo } from "../ui";

/** Edits one saved translation. The service rejects a text that lost a variable or tag. */
export function TargetEditor(props: {
  id: number;
  target: string;
  onSaved: (row: MemoryRow) => void;
  onCancel: () => void;
}) {
  const { t } = useText();
  const [value, setValue] = useState(props.target);
  const [problem, setProblem] = useState<ProblemInfo | null>(null);

  async function save() {
    try {
      props.onSaved(await api<MemoryRow>("PATCH", `/memory/${props.id}`, { target: value.trim() }));
    } catch (error) {
      setProblem(toProblem(error));
    }
  }

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        void save();
      }}
      onKeyDown={(e) => e.key === "Escape" && props.onCancel()}
    >
      <textarea
        dir="rtl"
        lang="ar"
        rows={3}
        autoFocus
        aria-label={t("term_target")}
        value={value}
        onChange={(e) => setValue(e.target.value)}
      />
      <Problem value={problem} />
      <div className="actions">
        <button className="primary" disabled={!value.trim()}>{t("save")}</button>
        <button type="button" className="quiet" onClick={props.onCancel}>{t("cancel")}</button>
      </div>
    </form>
  );
}
